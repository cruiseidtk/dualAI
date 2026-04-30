package agent

import (
	"context"
	"fmt"
	"reflect"
	"sort"
	"time"

	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

type LocalLoop struct {
	Task        protocol.Task
	LLM         llm.Client
	PlannerLLM  llm.Client
	ExecutorLLM llm.Client
	Tools       tools.Router
	Sink        EventSink
}

func (l LocalLoop) Run(ctx context.Context) protocol.RunResult {
	task := l.Task.WithDefaults()
	costs := newCostTracker(task.Constraints.MaxCostUSD)
	start := time.Now()
	step := 0
	observation := l.Tools.Observe(step)
	toolRing := []protocol.ToolOutput{}
	recentSigs := []string{}
	recentOKs := []bool{}
	consecutiveErrors := 0

	abort := func(reason string) protocol.RunResult {
		l.publish(map[string]any{"type": "aborted", "reason": reason, "step": step})
		return protocol.RunResult{Status: "aborted", Reason: reason, Steps: step, CostUSD: costs.totalUSD(), FinalObservation: &observation}
	}

	for {
		if time.Since(start) > time.Duration(task.Constraints.TimeoutSec)*time.Second {
			return abort("timeout")
		}
		decision, plannerUsage, err := l.planner().CompletePlanner(ctx, task.Goal, observation)
		if err != nil {
			return abort("planner_fault: " + err.Error())
		}
		if err := costs.add(plannerUsage); err != nil {
			return abort("cost_cap")
		}
		l.publish(map[string]any{
			"type":       "planner",
			"step":       step,
			"thought":    decision.Thought,
			"next_goal":  decision.NextGoal,
			"done":       decision.Done,
			"tokens_in":  plannerUsage.InputTokens,
			"tokens_out": plannerUsage.OutputTokens,
		})
		if decision.Done {
			l.publish(map[string]any{"type": "done", "step": step, "result": decision.Result})
			return protocol.RunResult{Status: "done", Result: decision.Result, Steps: step, CostUSD: costs.totalUSD(), FinalObservation: &observation}
		}
		if step >= task.Constraints.MaxSteps {
			return abort("max_steps")
		}
		action, usage, err := l.executor().CompleteExecutor(ctx, decision.NextGoal, observation)
		if err != nil {
			return abort("executor_fault: " + err.Error())
		}
		if err := costs.add(usage); err != nil {
			return abort("cost_cap")
		}
		l.publish(map[string]any{
			"type":       "executor",
			"step":       step,
			"action":     toMap(action),
			"tokens_in":  usage.InputTokens,
			"tokens_out": usage.OutputTokens,
		})
		result := l.executeLocal(ctx, step, action)
		l.publish(actionResultEvent(step, result))
		if action.Action != "noop" && !isBrowserAction(action.Action) {
			toolRing = pushToolOutput(toolRing, tools.MakeToolOutput(result))
		}
		recentSigs = append(recentSigs, actionSignature(action))
		recentOKs = append(recentOKs, result.OK)
		if len(recentSigs) > 3 {
			recentSigs = recentSigs[1:]
			recentOKs = recentOKs[1:]
		}
		if actionLoop(recentSigs, recentOKs, 3) {
			return abort("action_loop")
		}
		if result.OK {
			consecutiveErrors = 0
		} else {
			consecutiveErrors++
			if consecutiveErrors >= 3 {
				return abort("error_loop")
			}
		}
		step++
		observation = l.Tools.Observe(step)
		observation.LastActionResult = &result
		observation.ToolOutputs = toolRing
	}
}

func (l LocalLoop) planner() llm.Client {
	if l.PlannerLLM != nil {
		return l.PlannerLLM
	}
	return l.LLM
}

func (l LocalLoop) executor() llm.Client {
	if l.ExecutorLLM != nil {
		return l.ExecutorLLM
	}
	return l.LLM
}

func (l LocalLoop) executeLocal(ctx context.Context, step int, action protocol.Action) protocol.ActionResult {
	reason := approvalReason(action)
	if reason == "" {
		return l.Tools.Execute(ctx, action)
	}
	l.publish(map[string]any{"type": "approval_request", "step": step, "action": toMap(action), "reason": reason})
	return tools.Fail(action.Action, "approval denied: approval required but run is not interactive")
}

func (l LocalLoop) publish(event map[string]any) {
	if l.Sink != nil {
		l.Sink(event)
	}
}

func actionSignature(action protocol.Action) string {
	values := toMap(action)
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	out := ""
	for _, key := range keys {
		out += fmt.Sprintf("%s=%v;", key, values[key])
	}
	return out
}

func actionLoop(sigs []string, oks []bool, repeat int) bool {
	if len(sigs) < repeat {
		return false
	}
	tail := sigs[len(sigs)-repeat:]
	for _, sig := range tail[1:] {
		if sig != tail[0] {
			return false
		}
	}
	for _, ok := range oks[len(oks)-repeat:] {
		if ok {
			return false
		}
	}
	return true
}

func isBrowserAction(action string) bool {
	return reflect.ValueOf(map[string]bool{
		"goto": true, "click": true, "type": true, "wait": true, "scroll": true, "extract": true,
	}).MapIndex(reflect.ValueOf(action)).IsValid()
}
