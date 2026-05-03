package llm

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

func TestCLIClientPreflight(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name    string
		cmd     []string
		wantErr bool
	}{
		{"binary present", []string{"sh"}, false},
		{"binary missing", []string{"definitely-not-a-real-binary-xyz-9f2c1"}, true},
		{"empty cmd slice", nil, true},
		{"empty first entry", []string{""}, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			err := CLIClient{Cmd: tc.cmd}.Preflight(context.Background())
			if tc.wantErr && err == nil {
				t.Fatalf("expected error, got nil")
			}
			if !tc.wantErr && err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
		})
	}
}

func TestAnthropicClientPreflight(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name    string
		key     string
		wantErr bool
	}{
		{"key present", "sk-test-xxx", false},
		{"key empty", "", true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			err := AnthropicClient{APIKey: tc.key}.Preflight(context.Background())
			if tc.wantErr && err == nil {
				t.Fatalf("expected error, got nil")
			}
			if !tc.wantErr && err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
		})
	}
}

type fakeClient struct {
	preflightErr error
}

func (f fakeClient) Preflight(_ context.Context) error { return f.preflightErr }
func (f fakeClient) CompleteExecutor(_ context.Context, _ string, _ protocol.Observation) (protocol.Action, Usage, error) {
	return protocol.Action{}, Usage{}, nil
}
func (f fakeClient) CompletePlanner(_ context.Context, _ string, _ protocol.Observation) (protocol.PlannerDecision, Usage, error) {
	return protocol.PlannerDecision{}, Usage{}, nil
}

func TestPreflightRoles(t *testing.T) {
	t.Parallel()
	sentinel := errors.New("backend exploded")
	cases := []struct {
		name     string
		planner  fakeClient
		executor fakeClient
		wantErr  bool
		wantSub  string
	}{
		{"both ok", fakeClient{}, fakeClient{}, false, ""},
		{"planner broken", fakeClient{preflightErr: sentinel}, fakeClient{}, true, "planner unavailable"},
		{"executor broken", fakeClient{}, fakeClient{preflightErr: sentinel}, true, "executor unavailable"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			err := PreflightRoles(context.Background(), tc.planner, tc.executor)
			if tc.wantErr {
				if err == nil {
					t.Fatalf("expected error, got nil")
				}
				if !strings.Contains(err.Error(), tc.wantSub) {
					t.Fatalf("expected error to contain %q, got %q", tc.wantSub, err.Error())
				}
				if !errors.Is(err, sentinel) {
					t.Fatalf("expected wrapped sentinel, got %v", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
		})
	}
}

func TestKnownCLIBackendsContainsExpected(t *testing.T) {
	t.Parallel()
	want := map[string]bool{"claude": false, "codex": false, "gemini": false}
	for _, name := range KnownCLIBackends {
		if _, ok := want[name]; ok {
			want[name] = true
		}
	}
	for name, seen := range want {
		if !seen {
			t.Errorf("KnownCLIBackends missing %q", name)
		}
	}
}
