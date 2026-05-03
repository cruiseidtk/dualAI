// Package llmtest provides deterministic LLM clients for tests. It is
// only meant to be imported from _test.go files but is a regular package
// so it can be reused across internal packages.
package llmtest

import (
	"context"
	"errors"
	"sync"

	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/protocol"
)

// Scripted is a deterministic llm.Client. It returns queued planner
// decisions and executor actions in order. To inject a transient backend
// failure, set the same index in PlannerErrors / ExecutorErrors — a non-
// nil error there overrides the queued response. Usages default to
// DefaultUsage; per-call overrides come from PlannerUsages / ExecutorUsages.
//
// The receiver methods are safe for concurrent use; the planner and
// executor loops run in separate goroutines in split-mode tests.
type Scripted struct {
	PlannerDecisions []protocol.PlannerDecision
	ExecutorActions  []protocol.Action
	PlannerErrors    []error
	ExecutorErrors   []error
	PlannerUsages    []llm.Usage
	ExecutorUsages   []llm.Usage
	DefaultUsage     llm.Usage

	mu       sync.Mutex
	plannerN int
	execN    int
}

// PlannerCalls reports how many CompletePlanner invocations have been served.
func (s *Scripted) PlannerCalls() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.plannerN
}

// ExecutorCalls reports how many CompleteExecutor invocations have been served.
func (s *Scripted) ExecutorCalls() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.execN
}

// Preflight always succeeds for the scripted fake; tests that need to
// simulate a missing backend should construct a different stub.
func (s *Scripted) Preflight(_ context.Context) error { return nil }

func (s *Scripted) CompletePlanner(_ context.Context, _ string, _ protocol.Observation) (protocol.PlannerDecision, llm.Usage, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	i := s.plannerN
	s.plannerN++
	if i < len(s.PlannerErrors) && s.PlannerErrors[i] != nil {
		return protocol.PlannerDecision{}, llm.Usage{}, s.PlannerErrors[i]
	}
	if i >= len(s.PlannerDecisions) {
		return protocol.PlannerDecision{}, llm.Usage{}, errors.New("scripted planner: ran out of decisions")
	}
	return s.PlannerDecisions[i], s.usageFor(s.PlannerUsages, i), nil
}

func (s *Scripted) CompleteExecutor(_ context.Context, _ string, _ protocol.Observation) (protocol.Action, llm.Usage, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	i := s.execN
	s.execN++
	if i < len(s.ExecutorErrors) && s.ExecutorErrors[i] != nil {
		return protocol.Action{}, llm.Usage{}, s.ExecutorErrors[i]
	}
	if i >= len(s.ExecutorActions) {
		return protocol.Action{}, llm.Usage{}, errors.New("scripted executor: ran out of actions")
	}
	return s.ExecutorActions[i], s.usageFor(s.ExecutorUsages, i), nil
}

func (s *Scripted) usageFor(table []llm.Usage, i int) llm.Usage {
	if i < len(table) {
		return table[i]
	}
	return s.DefaultUsage
}
