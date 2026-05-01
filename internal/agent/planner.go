package agent

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"strings"
	"time"

	"github.com/cruiseidtk/dualai/internal/control"
	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/protocol"
)

// Split-mode guard limits. Mirror the defaults in
// src/dualai/agents/split.py (consecutive_errors_cap, same_action_repeat).
const (
	splitConsecutiveErrorsCap = 3
	splitSameActionRepeat     = 3
)

// executorFaultError signals that the executor reported a fault. It is
// typed so the planner loop can distinguish it from a genuine disconnect
// when deciding between "executor_fault" and "error_loop" termination.
type executorFaultError struct{ inner string }

func (e executorFaultError) Error() string { return "executor_fault: " + e.inner }

type PlannerLoop struct {
	Task   protocol.Task
	Client *control.Client
	LLM    llm.Client
	Sink   EventSink
	// Approver, if set, decides approval requests. Defaults to an
	// interactive stdin prompt; tests inject a deterministic decision.
	Approver func(protocol.ApprovalRequest) protocol.ApprovalDecision
}

func (l PlannerLoop) Run(ctx context.Context) protocol.RunResult {
	task := l.Task.WithDefaults()
	startMsg := protocol.Start{Type: "start", Goal: task.Goal, StartURL: task.StartURL}
	if err := l.Client.Send(startMsg); err != nil {
		return protocol.RunResult{Status: "aborted", Reason: "executor_disconnected"}
	}
	msg, err := l.Client.Recv()
	if err != nil {
		return protocol.RunResult{Status: "aborted", Reason: "executor_disconnected"}
	}
	initial, ok := msg.(control.StepReportMessage)
	if !ok {
		_ = l.Client.Send(protocol.End{Type: "end", Status: "aborted", Reason: "protocol_error"})
		return protocol.RunResult{Status: "aborted", Reason: "protocol_error"}
	}
	observation := protocol.StepReport(initial).Observation
	step := 0
	start := time.Now()
	costs := newCostTracker(task.Constraints.MaxCostUSD)
	consecutiveErrors := 0
	recentSigs := []string{}
	recentOKs := []bool{}

	for {
		if time.Since(start) > time.Duration(task.Constraints.TimeoutSec)*time.Second {
			return l.terminate("timeout", step, observation)
		}
		decision, usage, err := l.LLM.CompletePlanner(ctx, task.Goal, observation)
		if err != nil {
			return l.terminate("planner_fault: "+err.Error(), step, observation)
		}
		if err := costs.add(usage); err != nil {
			return l.terminateWithCost("cost_cap", step, observation, costs.totalUSD())
		}
		l.publish(map[string]any{
			"type":       "planner",
			"step":       step,
			"thought":    decision.Thought,
			"next_goal":  decision.NextGoal,
			"done":       decision.Done,
			"tokens_in":  usage.InputTokens,
			"tokens_out": usage.OutputTokens,
		})
		if decision.Done {
			_ = l.Client.Send(protocol.End{Type: "end", Status: "done", Result: decision.Result})
			l.publish(map[string]any{"type": "done", "step": step, "result": decision.Result})
			return protocol.RunResult{Status: "done", Result: decision.Result, Steps: step, CostUSD: costs.totalUSD(), FinalObservation: &observation}
		}
		if step >= task.Constraints.MaxSteps {
			return l.terminate("max_steps", step, observation)
		}
		if err := l.Client.Send(protocol.NextGoal{Type: "next_goal", Step: step, NextGoal: decision.NextGoal}); err != nil {
			return protocol.RunResult{Status: "aborted", Reason: "executor_disconnected", Steps: step, FinalObservation: &observation}
		}
		report, err := l.recvUntilReport()
		if err != nil {
			var fault executorFaultError
			if errors.As(err, &fault) {
				consecutiveErrors++
				l.publish(map[string]any{"type": "action_result", "step": step + 1, "ok": false, "error": fault.inner})
				if consecutiveErrors >= splitConsecutiveErrorsCap {
					return l.terminate("error_loop", step, observation)
				}
				return l.terminate("executor_fault", step, observation)
			}
			// Genuine disconnect: don't try to send End on a dead pipe.
			return protocol.RunResult{Status: "aborted", Reason: err.Error(), Steps: step, FinalObservation: &observation}
		}
		if report.ExecutorTokensIn != nil && report.ExecutorModel != nil {
			usage := llm.Usage{
				Model:        *report.ExecutorModel,
				InputTokens:  *report.ExecutorTokensIn,
				OutputTokens: 0,
			}
			if report.ExecutorTokensOut != nil {
				usage.OutputTokens = *report.ExecutorTokensOut
			}
			if err := costs.add(usage); err != nil {
				return l.terminateWithCost("cost_cap", step, observation, costs.totalUSD())
			}
		}
		step = report.Step
		observation = report.Observation
		if report.Action != nil {
			l.publish(map[string]any{"type": "executor", "step": step - 1, "action": toMap(*report.Action)})
			recentSigs = append(recentSigs, actionSignature(*report.Action))
			ok := true
			if report.ActionResult != nil {
				ok = report.ActionResult.OK
			}
			recentOKs = append(recentOKs, ok)
			if len(recentSigs) > splitSameActionRepeat {
				recentSigs = recentSigs[1:]
				recentOKs = recentOKs[1:]
			}
			if actionLoop(recentSigs, recentOKs, splitSameActionRepeat) {
				return l.terminate("action_loop", step, observation)
			}
		}
		if report.ActionResult != nil {
			l.publish(actionResultEvent(step-1, *report.ActionResult))
			if report.ActionResult.OK {
				consecutiveErrors = 0
			} else {
				consecutiveErrors++
				if consecutiveErrors >= splitConsecutiveErrorsCap {
					return l.terminate("error_loop", step, observation)
				}
			}
		}
	}
}

func (l PlannerLoop) recvUntilReport() (protocol.StepReport, error) {
	for {
		msg, err := l.Client.Recv()
		if err != nil {
			return protocol.StepReport{}, fmt.Errorf("executor_disconnected")
		}
		switch typed := msg.(type) {
		case control.StepReportMessage:
			return protocol.StepReport(typed), nil
		case control.ExecutorFaultMessage:
			return protocol.StepReport{}, executorFaultError{inner: protocol.ExecutorFault(typed).Error}
		case control.ApprovalRequestMessage:
			req := protocol.ApprovalRequest(typed)
			l.publish(map[string]any{"type": "approval_request", "step": req.Step, "action": toMap(req.Action), "reason": req.Reason})
			approve := l.Approver
			if approve == nil {
				approve = promptApproval
			}
			decision := approve(req)
			_ = l.Client.Send(decision)
			l.publish(map[string]any{"type": "approval_decision", "step": decision.Step, "approved": decision.Approved, "reason": decision.Reason})
		}
	}
}

func (l PlannerLoop) terminate(reason string, step int, obs protocol.Observation) protocol.RunResult {
	return l.terminateWithCost(reason, step, obs, 0)
}

func (l PlannerLoop) terminateWithCost(reason string, step int, obs protocol.Observation, costUSD float64) protocol.RunResult {
	_ = l.Client.Send(protocol.End{Type: "end", Status: "aborted", Reason: reason})
	l.publish(map[string]any{"type": "aborted", "reason": reason, "step": step})
	return protocol.RunResult{Status: "aborted", Reason: reason, Steps: step, CostUSD: costUSD, FinalObservation: &obs}
}

func (l PlannerLoop) publish(event map[string]any) {
	if l.Sink != nil {
		l.Sink(event)
	}
}

func promptApproval(req protocol.ApprovalRequest) protocol.ApprovalDecision {
	if !isTerminal() {
		return protocol.ApprovalDecision{Type: "approval_decision", Step: req.Step, Approved: false, Reason: "approval required but planner is not interactive"}
	}
	fmt.Fprintf(os.Stderr, "\n[approval] step %d: %s\n", req.Step, req.Reason)
	fmt.Fprintf(os.Stderr, "[approval] action: %+v\n", req.Action)
	fmt.Fprint(os.Stderr, "Approve action? [y/N] ")
	reader := bufio.NewReader(os.Stdin)
	answer, _ := reader.ReadString('\n')
	approved := map[string]bool{"y": true, "yes": true, "approve": true, "approved": true, "是": true, "同意": true, "可以": true, "好": true}[strings.ToLower(strings.TrimSpace(answer))]
	reason := ""
	if !approved {
		reason = "denied by user"
	}
	return protocol.ApprovalDecision{Type: "approval_decision", Step: req.Step, Approved: approved, Reason: reason}
}

func isTerminal() bool {
	info, err := os.Stdin.Stat()
	return err == nil && (info.Mode()&os.ModeCharDevice) != 0
}
