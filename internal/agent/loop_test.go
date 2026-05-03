package agent

import (
	"context"
	"testing"

	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

type scriptedLLM struct {
	planner       []protocol.PlannerDecision
	executor      []protocol.Action
	plannerCalls  int
	executorCalls int
	plannerUsage  llm.Usage
	executorUsage llm.Usage
}

func (s *scriptedLLM) Preflight(context.Context) error { return nil }

func (s *scriptedLLM) CompletePlanner(context.Context, string, protocol.Observation) (protocol.PlannerDecision, llm.Usage, error) {
	s.plannerCalls++
	head := s.planner[0]
	s.planner = s.planner[1:]
	usage := s.plannerUsage
	if usage.Model == "" {
		usage = llm.Usage{Model: "fake", InputTokens: 1, OutputTokens: 1}
	}
	return head, usage, nil
}

func (s *scriptedLLM) CompleteExecutor(context.Context, string, protocol.Observation) (protocol.Action, llm.Usage, error) {
	s.executorCalls++
	head := s.executor[0]
	s.executor = s.executor[1:]
	usage := s.executorUsage
	if usage.Model == "" {
		usage = llm.Usage{Model: "fake", InputTokens: 1, OutputTokens: 1}
	}
	return head, usage, nil
}

func TestLocalLoopUsesSeparatePlannerAndExecutorClients(t *testing.T) {
	planner := &scriptedLLM{
		planner: []protocol.PlannerDecision{
			{Thought: "list", NextGoal: "list"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
	}
	executor := &scriptedLLM{
		executor: []protocol.Action{{Action: "list_dir", Path: "."}},
	}
	result := LocalLoop{
		Task:        protocol.Task{Goal: "x", Constraints: protocol.DefaultConstraints()},
		PlannerLLM:  planner,
		ExecutorLLM: executor,
		Tools:       tools.NewRouter(t.TempDir()),
	}.Run(context.Background())
	if result.Status != "done" {
		t.Fatalf("status=%s reason=%s", result.Status, result.Reason)
	}
	if planner.plannerCalls != 2 || executor.executorCalls != 1 {
		t.Fatalf("planner=%d executor=%d", planner.plannerCalls, executor.executorCalls)
	}
}

func TestLocalLoopCompletesCodeTask(t *testing.T) {
	fake := &scriptedLLM{
		planner: []protocol.PlannerDecision{
			{Thought: "list", NextGoal: "list files"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "listed files"}},
		},
		executor: []protocol.Action{{Action: "list_dir", Path: "."}},
	}
	result := LocalLoop{
		Task: protocol.Task{
			Goal:        "list files",
			Constraints: protocol.DefaultConstraints(),
		},
		LLM:   fake,
		Tools: tools.NewRouter(t.TempDir()),
	}.Run(context.Background())
	if result.Status != "done" {
		t.Fatalf("status=%s reason=%s", result.Status, result.Reason)
	}
	if result.Steps != 1 {
		t.Fatalf("steps=%d", result.Steps)
	}
	if result.Result == nil || result.Result.Summary != "listed files" {
		t.Fatalf("bad result: %#v", result.Result)
	}
}

func TestLocalLoopDeniesRiskyShell(t *testing.T) {
	fake := &scriptedLLM{
		planner: []protocol.PlannerDecision{
			{Thought: "push", NextGoal: "push remote"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "stopped"}},
		},
		executor: []protocol.Action{{Action: "bash", Command: "git push origin main"}},
	}
	var events []map[string]any
	result := LocalLoop{
		Task:  protocol.Task{Goal: "push", Constraints: protocol.DefaultConstraints()},
		LLM:   fake,
		Tools: tools.NewRouter(t.TempDir()),
		Sink: func(event map[string]any) {
			events = append(events, event)
		},
	}.Run(context.Background())
	if result.Status != "done" {
		t.Fatalf("status=%s reason=%s", result.Status, result.Reason)
	}
	if len(events) < 3 {
		t.Fatalf("expected approval/action events, got %#v", events)
	}
	var sawApproval bool
	for _, event := range events {
		if event["type"] == "approval_request" {
			sawApproval = true
		}
	}
	if !sawApproval {
		t.Fatalf("expected approval_request: %#v", events)
	}
}

func TestLocalLoopAbortsOnCostCap(t *testing.T) {
	fake := &scriptedLLM{
		planner: []protocol.PlannerDecision{
			{Thought: "expensive", NextGoal: "list"},
		},
		plannerUsage: llm.Usage{
			Model:        "claude-sonnet-4-6",
			InputTokens:  1_000_000,
			OutputTokens: 1_000_000,
		},
	}
	result := LocalLoop{
		Task: protocol.Task{
			Goal: "x",
			Constraints: protocol.Constraints{
				MaxSteps:   20,
				MaxCostUSD: 0.01,
				TimeoutSec: 180,
			},
		},
		LLM:   fake,
		Tools: tools.NewRouter(t.TempDir()),
	}.Run(context.Background())
	if result.Status != "aborted" || result.Reason != "cost_cap" {
		t.Fatalf("result=%+v", result)
	}
	if result.CostUSD <= 0 {
		t.Fatalf("expected cost > 0")
	}
}
