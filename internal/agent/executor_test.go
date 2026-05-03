package agent

import (
	"context"
	"testing"

	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

type fakeServer struct {
	in   []protocol.PlannerMessage
	sent []any
}

func (s *fakeServer) Send(msg any) error {
	s.sent = append(s.sent, msg)
	return nil
}

func (s *fakeServer) Recv() (protocol.PlannerMessage, error) {
	msg := s.in[0]
	s.in = s.in[1:]
	return msg, nil
}

type fakeLLM struct {
	action protocol.Action
}

func (f fakeLLM) Preflight(context.Context) error { return nil }

func (f fakeLLM) CompleteExecutor(context.Context, string, protocol.Observation) (protocol.Action, llm.Usage, error) {
	return f.action, llm.Usage{Model: "fake", InputTokens: 1, OutputTokens: 1}, nil
}

func (f fakeLLM) CompletePlanner(context.Context, string, protocol.Observation) (protocol.PlannerDecision, llm.Usage, error) {
	return protocol.PlannerDecision{}, llm.Usage{Model: "fake"}, nil
}

func TestExecutorLoopDeniesRiskyShellBeforeExecution(t *testing.T) {
	server := &fakeServer{in: []protocol.PlannerMessage{
		protocol.Start{Type: "start", Goal: "push"},
		protocol.NextGoal{Type: "next_goal", Step: 0, NextGoal: "push"},
		protocol.ApprovalDecision{Type: "approval_decision", Step: 0, Approved: false, Reason: "no"},
		protocol.End{Type: "end", Status: "done"},
	}}
	var events []map[string]any
	loop := ExecutorLoop{
		Server: server,
		LLM: fakeLLM{action: protocol.Action{
			Action:     "bash",
			Command:    "git push origin main",
			TimeoutSec: 30,
		}},
		Tools: tools.NewRouter(t.TempDir()),
		Sink: func(event map[string]any) {
			events = append(events, event)
		},
	}
	if err := loop.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if _, ok := server.sent[1].(protocol.ApprovalRequest); !ok {
		t.Fatalf("expected approval request, got %#v", server.sent)
	}
	report, ok := server.sent[2].(protocol.StepReport)
	if !ok {
		t.Fatalf("expected step report, got %#v", server.sent[2])
	}
	if report.ActionResult == nil || report.ActionResult.OK {
		t.Fatalf("expected denied action result: %#v", report.ActionResult)
	}
	if report.ActionResult.Error == nil || *report.ActionResult.Error != "approval denied: no" {
		t.Fatalf("bad denial: %#v", report.ActionResult)
	}
	if len(events) == 0 {
		t.Fatal("expected events")
	}
}

func TestApprovalReason(t *testing.T) {
	reason := approvalReason(protocol.Action{Action: "bash", Command: "sudo rm -rf /tmp/x"})
	if reason == "" {
		t.Fatal("expected approval reason")
	}
}
