package agent

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"regexp"

	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/observe"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

type EventSink func(map[string]any)

type ExecutorLoop struct {
	Server controlServer
	LLM    llm.Client
	Tools  tools.Router
	Sink   EventSink
}

type controlServer interface {
	Send(any) error
	Recv() (protocol.PlannerMessage, error)
}

func (l ExecutorLoop) Run(ctx context.Context) error {
	msg, err := l.Server.Recv()
	if err != nil {
		return err
	}
	start, ok := msg.(protocol.Start)
	if !ok {
		return fmt.Errorf("executor: expected Start, got %T", msg)
	}
	l.publish(map[string]any{
		"type":      "executor_recv_start",
		"step":      0,
		"goal":      start.Goal,
		"start_url": start.StartURL,
	})
	l.Tools.SetStartURL(start.StartURL)

	step := 0
	toolRing := []protocol.ToolOutput{}
	observation := protocol.EmptyObservation(step)
	if err := l.Server.Send(protocol.NewStepReport(step, observation)); err != nil {
		return err
	}

	for {
		msg, err := l.Server.Recv()
		if err != nil {
			l.publish(map[string]any{"type": "executor_recv_end", "step": step, "reason": "planner_disconnected"})
			return nil
		}
		switch typed := msg.(type) {
		case protocol.End:
			l.publish(map[string]any{"type": "executor_recv_end", "step": step, "status": typed.Status, "reason": typed.Reason})
			return nil
		case protocol.NextGoal:
			l.publish(map[string]any{"type": "executor_recv_goal", "step": typed.Step, "next_goal": typed.NextGoal})
			action, usage, err := l.LLM.CompleteExecutor(ctx, typed.NextGoal, observation)
			if err != nil {
				l.publish(map[string]any{"type": "action_result", "step": step + 1, "ok": false, "error": err.Error()})
				l.publish(map[string]any{"type": "executor_fault", "step": step + 1, "error": err.Error()})
				_ = l.Server.Send(protocol.NewExecutorFault(step+1, err))
				continue
			}
			l.publish(map[string]any{
				"type":       "executor",
				"step":       step,
				"action":     toMap(action),
				"tokens_in":  usage.InputTokens,
				"tokens_out": usage.OutputTokens,
			})
			result := l.executeWithApproval(ctx, step, action)
			l.publish(actionResultEvent(step, result))
			toolRing = pushToolOutput(toolRing, tools.MakeToolOutput(result))
			step++
			observation = protocol.EmptyObservation(step)
			observation.LastActionResult = &result
			observation.ToolOutputs = toolRing
			inTokens, outTokens, model := usage.InputTokens, usage.OutputTokens, usage.Model
			report := protocol.NewStepReport(step, observation)
			report.Action = &action
			report.ActionResult = &result
			report.ExecutorTokensIn = &inTokens
			report.ExecutorTokensOut = &outTokens
			report.ExecutorModel = &model
			if err := l.Server.Send(report); err != nil {
				return err
			}
		default:
			return fmt.Errorf("executor: expected NextGoal or End, got %T", msg)
		}
	}
}

func (l ExecutorLoop) executeWithApproval(ctx context.Context, step int, action protocol.Action) protocol.ActionResult {
	reason := approvalReason(action)
	if reason == "" {
		return l.Tools.Execute(ctx, action)
	}
	req := protocol.NewApprovalRequest(step, action, reason)
	l.publish(map[string]any{"type": "approval_request", "step": step, "action": toMap(action), "reason": reason})
	if err := l.Server.Send(req); err != nil {
		return tools.Fail(action.Action, err.Error())
	}
	msg, err := l.Server.Recv()
	if err != nil {
		return tools.Fail(action.Action, "planner disconnected during approval")
	}
	decision, ok := msg.(protocol.ApprovalDecision)
	if !ok {
		return tools.Fail(action.Action, fmt.Sprintf("protocol_error: expected ApprovalDecision, got %T", msg))
	}
	l.publish(map[string]any{"type": "approval_decision", "step": step, "approved": decision.Approved, "reason": decision.Reason})
	if !decision.Approved {
		reason := decision.Reason
		if reason == "" {
			reason = "approval denied"
		}
		return tools.Fail(action.Action, "approval denied: "+reason)
	}
	return l.Tools.Execute(ctx, action)
}

func (l ExecutorLoop) publish(event map[string]any) {
	if l.Sink != nil {
		l.Sink(event)
	}
}

func actionResultEvent(step int, result protocol.ActionResult) map[string]any {
	return map[string]any{
		"type":      "action_result",
		"step":      step,
		"ok":        result.OK,
		"error":     result.Error,
		"extracted": result.ExtractedValue,
		"text":      result.Text,
		"exit_code": result.ExitCode,
		"truncated": result.Truncated,
	}
}

func toMap(value any) map[string]any {
	raw, _ := json.Marshal(value)
	var out map[string]any
	_ = json.Unmarshal(raw, &out)
	return out
}

func pushToolOutput(ring []protocol.ToolOutput, output protocol.ToolOutput) []protocol.ToolOutput {
	ring = append(ring, output)
	if len(ring) > 3 {
		return ring[len(ring)-3:]
	}
	return ring
}

type approvalPattern struct {
	reason string
	re     *regexp.Regexp
}

var approvalPatterns = []approvalPattern{
	{"uses sudo", regexp.MustCompile(`(?i)(?:^|[;&|]\s*)sudo\b`)},
	{"force removes files recursively", regexp.MustCompile(`(?i)\brm\s+-[^\s]*r[^\s]*f\b|\brm\s+-[^\s]*f[^\s]*r\b`)},
	{"pushes changes to a remote repository", regexp.MustCompile(`(?i)\bgit\s+push\b`)},
	{"resets tracked files destructively", regexp.MustCompile(`(?i)\bgit\s+reset\s+--hard\b`)},
	{"removes untracked files", regexp.MustCompile(`(?i)\bgit\s+clean\b`)},
	{"pipes downloaded code into a shell", regexp.MustCompile(`(?i)\b(?:curl|wget)\b.*\|\s*(?:sudo\s+)?(?:sh|bash)\b`)},
	{"changes permissions recursively", regexp.MustCompile(`(?i)\b(?:chmod|chown)\s+-[^\s]*R\b`)},
	{"can modify disks or filesystems", regexp.MustCompile(`(?i)\b(?:dd|mkfs|diskutil)\b`)},
	{"changes system packages", regexp.MustCompile(`(?i)\bbrew\s+(?:install|uninstall|upgrade)\b`)},
	{"installs Python packages", regexp.MustCompile(`(?i)\b(?:pip|pip3)\s+install\b|\buv\s+pip\s+install\b`)},
}

func approvalReason(action protocol.Action) string {
	if action.Action != "bash" {
		return ""
	}
	for _, pattern := range approvalPatterns {
		if pattern.re.MatchString(action.Command) {
			return pattern.reason
		}
	}
	return ""
}

func LocalSink(event map[string]any) {
	if line := observe.Render(event); line != "" {
		fmt.Fprintln(os.Stderr, line)
	}
}
