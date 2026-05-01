package agent

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/cruiseidtk/dualai/internal/control"
	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/llm/llmtest"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

// connectControl pairs a control Server (executor side) with a control
// Client (planner side) over a real loopback TCP socket. Both halves are
// torn down via t.Cleanup.
func connectControl(t *testing.T) (*control.Server, *control.Client) {
	t.Helper()
	server, port, err := control.Listen(0)
	if err != nil {
		t.Fatalf("Listen: %v", err)
	}
	t.Cleanup(func() { _ = server.Close() })

	accepted := make(chan error, 1)
	go func() { accepted <- server.Accept() }()

	client, err := control.Dial("127.0.0.1", port)
	if err != nil {
		t.Fatalf("Dial: %v", err)
	}
	t.Cleanup(func() { _ = client.Close() })

	select {
	case err := <-accepted:
		if err != nil {
			t.Fatalf("Accept: %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("Accept timeout")
	}
	return server, client
}

type recordedSink struct {
	mu     sync.Mutex
	events []map[string]any
}

func (r *recordedSink) push(e map[string]any) {
	r.mu.Lock()
	r.events = append(r.events, e)
	r.mu.Unlock()
}

func (r *recordedSink) snapshot() []map[string]any {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := make([]map[string]any, len(r.events))
	copy(out, r.events)
	return out
}

func (r *recordedSink) hasType(typ string) bool {
	for _, e := range r.snapshot() {
		if e["type"] == typ {
			return true
		}
	}
	return false
}

// runSplit spins up an ExecutorLoop and a PlannerLoop on an in-memory
// control pair, then waits for both to terminate (with a generous test
// deadline). Returns the planner result plus recorded events from both
// halves.
type splitOutcome struct {
	plannerResult protocol.RunResult
	executorErr   error
	plannerEvents []map[string]any
	execEvents    []map[string]any
}

func runSplit(t *testing.T, task protocol.Task, plannerLLM, executorLLM llm.Client, approver func(protocol.ApprovalRequest) protocol.ApprovalDecision) splitOutcome {
	t.Helper()
	server, client := connectControl(t)

	plannerSink := &recordedSink{}
	executorSink := &recordedSink{}

	executorErrCh := make(chan error, 1)
	go func() {
		executorErrCh <- ExecutorLoop{
			Server: server,
			LLM:    executorLLM,
			Tools:  tools.NewRouter(t.TempDir()),
			Sink:   executorSink.push,
		}.Run(context.Background())
	}()

	plannerResultCh := make(chan protocol.RunResult, 1)
	go func() {
		plannerResultCh <- PlannerLoop{
			Task:     task,
			Client:   client,
			LLM:      plannerLLM,
			Sink:     plannerSink.push,
			Approver: approver,
		}.Run(context.Background())
	}()

	out := splitOutcome{}
	select {
	case out.plannerResult = <-plannerResultCh:
	case <-time.After(5 * time.Second):
		t.Fatal("planner did not terminate in time")
	}
	// Match main.go's `defer conn.Close()` after PlannerLoop.Run: closing
	// the client unblocks the executor when the planner aborted via a path
	// that did not send an End frame (e.g., executor_fault).
	_ = client.Close()
	select {
	case out.executorErr = <-executorErrCh:
	case <-time.After(2 * time.Second):
		t.Fatal("executor did not terminate after planner")
	}
	out.plannerEvents = plannerSink.snapshot()
	out.execEvents = executorSink.snapshot()
	return out
}

func defaultTask() protocol.Task {
	return protocol.Task{
		Goal:        "test goal",
		Constraints: protocol.DefaultConstraints(),
	}
}

// --- Scenarios ---

func TestSplitHappyPath(t *testing.T) {
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "do work", NextGoal: "noop"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
	}
	executorLLM := &llmtest.Scripted{
		ExecutorActions: []protocol.Action{{Action: "noop"}},
	}
	out := runSplit(t, defaultTask(), plannerLLM, executorLLM, nil)
	if out.plannerResult.Status != "done" {
		t.Fatalf("status=%q reason=%q", out.plannerResult.Status, out.plannerResult.Reason)
	}
	if out.plannerResult.Result == nil || out.plannerResult.Result.Summary != "ok" {
		t.Fatalf("result=%#v", out.plannerResult.Result)
	}
	if out.executorErr != nil {
		t.Fatalf("executor err: %v", out.executorErr)
	}
	if !executorReceivedEnd(out.execEvents, "done") {
		t.Fatal("executor did not record executor_recv_end status=done")
	}
}

func TestSplitApprovalApproved(t *testing.T) {
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "push", NextGoal: "push code"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
	}
	// Command is detected as risky by approvalReason() because it contains
	// "git push", but `echo` is a no-op for the actual shell run.
	executorLLM := &llmtest.Scripted{
		ExecutorActions: []protocol.Action{{
			Action:     "bash",
			Command:    `echo "git push origin main"`,
			TimeoutSec: 5,
		}},
	}
	approver := func(req protocol.ApprovalRequest) protocol.ApprovalDecision {
		return protocol.ApprovalDecision{Type: "approval_decision", Step: req.Step, Approved: true}
	}
	out := runSplit(t, defaultTask(), plannerLLM, executorLLM, approver)
	if out.plannerResult.Status != "done" {
		t.Fatalf("status=%q reason=%q", out.plannerResult.Status, out.plannerResult.Reason)
	}
	if !sinkContainsApproval(out.plannerEvents, true) {
		t.Fatal("planner did not record approval_decision approved=true")
	}
	if !sinkContainsType(out.execEvents, "approval_request") {
		t.Fatal("executor did not record approval_request")
	}
}

func TestSplitApprovalDenied(t *testing.T) {
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "push", NextGoal: "push code"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "denied path"}},
		},
	}
	executorLLM := &llmtest.Scripted{
		ExecutorActions: []protocol.Action{{
			Action:     "bash",
			Command:    `echo "git push origin main"`,
			TimeoutSec: 5,
		}},
	}
	approver := func(req protocol.ApprovalRequest) protocol.ApprovalDecision {
		return protocol.ApprovalDecision{Type: "approval_decision", Step: req.Step, Approved: false, Reason: "test denial"}
	}
	out := runSplit(t, defaultTask(), plannerLLM, executorLLM, approver)
	if out.plannerResult.Status != "done" {
		t.Fatalf("status=%q", out.plannerResult.Status)
	}
	// The denied action result must surface as ok=false.
	deniedSeen := false
	for _, e := range out.plannerEvents {
		if e["type"] == "action_result" {
			if ok, _ := e["ok"].(bool); !ok {
				deniedSeen = true
				break
			}
		}
	}
	if !deniedSeen {
		t.Fatal("planner did not surface a failed action_result for the denied bash action")
	}
}

func TestSplitExecutorFault(t *testing.T) {
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "do work", NextGoal: "x"},
		},
	}
	// Executor LLM returns an error on first call: ExecutorLoop publishes
	// executor_fault and sends an ExecutorFault frame back to the planner.
	executorLLM := &llmtest.Scripted{
		ExecutorErrors: []error{errors.New("backend exploded")},
	}
	out := runSplit(t, defaultTask(), plannerLLM, executorLLM, nil)
	if out.plannerResult.Status != "aborted" {
		t.Fatalf("status=%q", out.plannerResult.Status)
	}
	if got := out.plannerResult.Reason; !startsWith(got, "executor_fault") {
		t.Fatalf("reason=%q (must start with documented stable string 'executor_fault')", got)
	}
}

func TestSplitMaxSteps(t *testing.T) {
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "go", NextGoal: "x"},
			{Thought: "still going", NextGoal: "x"},
		},
	}
	executorLLM := &llmtest.Scripted{
		ExecutorActions: []protocol.Action{{Action: "noop"}},
	}
	task := protocol.Task{
		Goal: "test",
		Constraints: protocol.Constraints{
			MaxSteps:   1,
			MaxCostUSD: 0.5,
			TimeoutSec: 10,
		},
	}
	out := runSplit(t, task, plannerLLM, executorLLM, nil)
	if out.plannerResult.Status != "aborted" || out.plannerResult.Reason != "max_steps" {
		t.Fatalf("status=%q reason=%q", out.plannerResult.Status, out.plannerResult.Reason)
	}
}

func TestSplitCostCap(t *testing.T) {
	bigUsage := llm.Usage{Model: "claude-haiku-4-5-20251001", InputTokens: 1_000_000}
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "expensive", NextGoal: "x"},
		},
		PlannerUsages: []llm.Usage{bigUsage},
	}
	executorLLM := &llmtest.Scripted{
		ExecutorActions: []protocol.Action{{Action: "noop"}},
	}
	task := protocol.Task{
		Goal: "test",
		Constraints: protocol.Constraints{
			MaxSteps:   10,
			MaxCostUSD: 0.10, // 1M input * $1/Mtok = $1, exceeds cap
			TimeoutSec: 10,
		},
	}
	out := runSplit(t, task, plannerLLM, executorLLM, nil)
	if out.plannerResult.Status != "aborted" || out.plannerResult.Reason != "cost_cap" {
		t.Fatalf("status=%q reason=%q", out.plannerResult.Status, out.plannerResult.Reason)
	}
}

func TestSplitActionLoop(t *testing.T) {
	// Three identical, failing actions in a row trip the action_loop guard.
	// read_file on a missing path is a deterministic failure.
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "try again", NextGoal: "read"},
			{Thought: "try again", NextGoal: "read"},
			{Thought: "try again", NextGoal: "read"},
		},
	}
	executorLLM := &llmtest.Scripted{
		ExecutorActions: []protocol.Action{
			{Action: "read_file", Path: "missing-file-1234.txt"},
			{Action: "read_file", Path: "missing-file-1234.txt"},
			{Action: "read_file", Path: "missing-file-1234.txt"},
		},
	}
	task := protocol.Task{
		Goal: "test",
		Constraints: protocol.Constraints{
			MaxSteps: 10, MaxCostUSD: 0.5, TimeoutSec: 10,
		},
	}
	out := runSplit(t, task, plannerLLM, executorLLM, nil)
	if out.plannerResult.Status != "aborted" {
		t.Fatalf("status=%q", out.plannerResult.Status)
	}
	// Either action_loop or error_loop is acceptable per the Python
	// reference: both guards count the same failures, and whichever
	// triggers first wins. Python typically hits action_loop because the
	// signature check fires before the per-result error counter increments.
	if r := out.plannerResult.Reason; r != "action_loop" && r != "error_loop" {
		t.Fatalf("reason=%q (want action_loop or error_loop)", r)
	}
}

func TestSplitErrorLoop(t *testing.T) {
	// Three DIFFERENT failing actions: action_loop won't fire (signatures
	// differ) but consecutive_errors hits the cap -> error_loop.
	plannerLLM := &llmtest.Scripted{
		PlannerDecisions: []protocol.PlannerDecision{
			{Thought: "a", NextGoal: "a"},
			{Thought: "b", NextGoal: "b"},
			{Thought: "c", NextGoal: "c"},
		},
	}
	executorLLM := &llmtest.Scripted{
		ExecutorActions: []protocol.Action{
			{Action: "read_file", Path: "missing-a.txt"},
			{Action: "read_file", Path: "missing-b.txt"},
			{Action: "read_file", Path: "missing-c.txt"},
		},
	}
	task := protocol.Task{
		Goal: "test",
		Constraints: protocol.Constraints{
			MaxSteps: 10, MaxCostUSD: 0.5, TimeoutSec: 10,
		},
	}
	out := runSplit(t, task, plannerLLM, executorLLM, nil)
	if out.plannerResult.Status != "aborted" || out.plannerResult.Reason != "error_loop" {
		t.Fatalf("status=%q reason=%q", out.plannerResult.Status, out.plannerResult.Reason)
	}
}

func TestSplitPlannerDisconnect(t *testing.T) {
	// Don't run a real PlannerLoop. Manually drive the planner side just
	// far enough to receive the initial step_report, then close the client.
	// The executor must publish executor_recv_end with reason
	// "planner_disconnected" and exit cleanly.
	server, client := connectControl(t)

	executorSink := &recordedSink{}
	executorErrCh := make(chan error, 1)
	go func() {
		executorErrCh <- ExecutorLoop{
			Server: server,
			LLM:    &llmtest.Scripted{},
			Tools:  tools.NewRouter(t.TempDir()),
			Sink:   executorSink.push,
		}.Run(context.Background())
	}()

	if err := client.Send(protocol.Start{Type: "start", Goal: "hi"}); err != nil {
		t.Fatalf("Send Start: %v", err)
	}
	msg, err := client.Recv()
	if err != nil {
		t.Fatalf("Recv initial: %v", err)
	}
	if _, ok := msg.(control.StepReportMessage); !ok {
		t.Fatalf("expected initial step_report, got %T", msg)
	}
	if err := client.Close(); err != nil {
		t.Fatalf("Close client: %v", err)
	}

	select {
	case err := <-executorErrCh:
		if err != nil {
			t.Fatalf("executor returned error on planner disconnect: %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("executor did not exit after planner disconnect")
	}
	if !disconnectRecorded(executorSink.snapshot()) {
		t.Fatalf("executor did not publish executor_recv_end reason=planner_disconnected: %v", executorSink.snapshot())
	}
}

// --- helpers ---

func executorReceivedEnd(events []map[string]any, status string) bool {
	for _, e := range events {
		if e["type"] == "executor_recv_end" && e["status"] == status {
			return true
		}
	}
	return false
}

func sinkContainsType(events []map[string]any, typ string) bool {
	for _, e := range events {
		if e["type"] == typ {
			return true
		}
	}
	return false
}

func sinkContainsApproval(events []map[string]any, approved bool) bool {
	for _, e := range events {
		if e["type"] != "approval_decision" {
			continue
		}
		got, _ := e["approved"].(bool)
		if got == approved {
			return true
		}
	}
	return false
}

func disconnectRecorded(events []map[string]any) bool {
	for _, e := range events {
		if e["type"] == "executor_recv_end" && e["reason"] == "planner_disconnected" {
			return true
		}
	}
	return false
}

func startsWith(s, prefix string) bool {
	return len(s) >= len(prefix) && s[:len(prefix)] == prefix
}
