package observe

import (
	"strings"
	"testing"
)

func TestRenderPlanner(t *testing.T) {
	got := Render(map[string]any{
		"type":      "planner",
		"step":      2,
		"next_goal": "click login",
	})
	if !strings.Contains(got, "planner") || !strings.Contains(got, "click login") || !strings.Contains(got, "[step 2]") {
		t.Fatalf("planner render missing fields: %q", got)
	}
}

func TestRenderExecutor(t *testing.T) {
	got := Render(map[string]any{
		"type": "executor",
		"step": 3,
		"action": map[string]any{
			"action":  "bash",
			"command": "ls",
		},
	})
	if !strings.Contains(got, "executor") || !strings.Contains(got, "bash") || !strings.Contains(got, "command=ls") {
		t.Fatalf("executor render missing fields: %q", got)
	}
}

func TestRenderActionResultOK(t *testing.T) {
	got := Render(map[string]any{
		"type": "action_result",
		"step": 1,
		"ok":   true,
		"text": "hello\nworld",
	})
	if !strings.Contains(got, "ok") {
		t.Fatalf("expected ok marker: %q", got)
	}
	if !strings.Contains(got, "    hello") || !strings.Contains(got, "    world") {
		t.Fatalf("expected indented text body: %q", got)
	}
}

func TestRenderActionResultOKEmptyText(t *testing.T) {
	got := Render(map[string]any{
		"type": "action_result",
		"step": 1,
		"ok":   true,
		"text": "",
	})
	if !strings.Contains(got, "ok") {
		t.Fatalf("expected ok marker: %q", got)
	}
	if strings.Count(got, "\n") != 0 {
		t.Fatalf("empty-text result should be single line: %q", got)
	}
}

func TestRenderActionResultFailure(t *testing.T) {
	got := Render(map[string]any{
		"type":  "action_result",
		"step":  4,
		"ok":    false,
		"error": "boom",
		"text":  "trace",
	})
	if !strings.Contains(got, "fail") || !strings.Contains(got, "boom") {
		t.Fatalf("failure render missing fields: %q", got)
	}
	if !strings.Contains(got, "    trace") {
		t.Fatalf("failure render missing indented body: %q", got)
	}
}

func TestRenderExecutorRecvVariants(t *testing.T) {
	start := Render(map[string]any{"type": "executor_recv_start", "goal": "hello"})
	if !strings.Contains(start, "start") || !strings.Contains(start, "hello") {
		t.Fatalf("executor_recv_start: %q", start)
	}
	goal := Render(map[string]any{"type": "executor_recv_goal", "step": 5, "next_goal": "click"})
	if !strings.Contains(goal, "recv next_goal") || !strings.Contains(goal, "click") {
		t.Fatalf("executor_recv_goal: %q", goal)
	}
	endStatus := Render(map[string]any{"type": "executor_recv_end", "step": 6, "status": "done"})
	if !strings.Contains(endStatus, "end") || !strings.Contains(endStatus, "done") {
		t.Fatalf("executor_recv_end status: %q", endStatus)
	}
	endReason := Render(map[string]any{"type": "executor_recv_end", "step": 7, "reason": "max_steps"})
	if !strings.Contains(endReason, "max_steps") {
		t.Fatalf("executor_recv_end reason fallback: %q", endReason)
	}
	endBare := Render(map[string]any{"type": "executor_recv_end", "step": 8})
	if !strings.Contains(endBare, "end") || strings.Contains(endBare, "(") {
		t.Fatalf("executor_recv_end bare should omit parens: %q", endBare)
	}
}

func TestRenderExecutorFault(t *testing.T) {
	got := Render(map[string]any{"type": "executor_fault", "step": 9, "error": "boom"})
	if !strings.Contains(got, "executor fault") || !strings.Contains(got, "boom") {
		t.Fatalf("executor_fault: %q", got)
	}
}

func TestRenderApprovalRequest(t *testing.T) {
	got := Render(map[string]any{
		"type":   "approval_request",
		"step":   2,
		"action": map[string]any{"action": "bash"},
		"reason": "risky",
	})
	if !strings.Contains(got, "approval") || !strings.Contains(got, "bash") || !strings.Contains(got, "risky") {
		t.Fatalf("approval_request: %q", got)
	}
}

func TestRenderApprovalDecision(t *testing.T) {
	approved := Render(map[string]any{"type": "approval_decision", "step": 2, "approved": true})
	if !strings.Contains(approved, "approved") {
		t.Fatalf("approved render: %q", approved)
	}
	denied := Render(map[string]any{"type": "approval_decision", "step": 2, "approved": false, "reason": "no"})
	if !strings.Contains(denied, "denied") || !strings.Contains(denied, "no") {
		t.Fatalf("denied render: %q", denied)
	}
	deniedBare := Render(map[string]any{"type": "approval_decision", "step": 2, "approved": false})
	if !strings.Contains(deniedBare, "denied") || strings.Contains(deniedBare, "(") {
		t.Fatalf("denied bare: %q", deniedBare)
	}
}

func TestRenderTerminal(t *testing.T) {
	if !strings.Contains(Render(map[string]any{"type": "done"}), "done") {
		t.Fatal("done render missing")
	}
	got := Render(map[string]any{"type": "aborted", "reason": "timeout"})
	if !strings.Contains(got, "aborted") || !strings.Contains(got, "timeout") {
		t.Fatalf("aborted render: %q", got)
	}
}

func TestRenderUnknownReturnsEmpty(t *testing.T) {
	if Render(map[string]any{"type": "unknown_type"}) != "" {
		t.Fatal("unknown event type should produce empty string")
	}
	if Render(map[string]any{}) != "" {
		t.Fatal("missing type should produce empty string")
	}
}

func TestFormatActionWithoutName(t *testing.T) {
	if formatAction(map[string]any{}) != "?" {
		t.Fatal("formatAction without action key should return '?'")
	}
}

func TestStepFallback(t *testing.T) {
	if step(map[string]any{}) != "?" {
		t.Fatal("step without key should fall back to '?'")
	}
	if step(map[string]any{"step": 7}) != "7" {
		t.Fatal("step should stringify integer")
	}
}

func TestStringValueAndBoolValue(t *testing.T) {
	if stringValue(nil) != "" {
		t.Fatal("nil should stringify to empty")
	}
	if stringValue("hi") != "hi" {
		t.Fatal("string passthrough broken")
	}
	if stringValue(42) != "42" {
		t.Fatal("non-string stringification broken")
	}
	if boolValue(nil) {
		t.Fatal("nil should be false")
	}
	if !boolValue(true) {
		t.Fatal("true passthrough broken")
	}
	if boolValue("true") {
		t.Fatal("non-bool string must not coerce to true")
	}
}
