package httpapi

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/cruiseidtk/dualai/internal/llm"
	"github.com/cruiseidtk/dualai/internal/protocol"
)

type fakeClient struct {
	planner       []protocol.PlannerDecision
	executor      []protocol.Action
	plannerCalls  int
	executorCalls int
}

func (f *fakeClient) Preflight(context.Context) error { return nil }

func (f *fakeClient) CompletePlanner(context.Context, string, protocol.Observation) (protocol.PlannerDecision, llm.Usage, error) {
	f.plannerCalls++
	head := f.planner[0]
	f.planner = f.planner[1:]
	return head, llm.Usage{Model: "fake", InputTokens: 1, OutputTokens: 1}, nil
}

func (f *fakeClient) CompleteExecutor(context.Context, string, protocol.Observation) (protocol.Action, llm.Usage, error) {
	f.executorCalls++
	head := f.executor[0]
	f.executor = f.executor[1:]
	return head, llm.Usage{Model: "fake", InputTokens: 1, OutputTokens: 1}, nil
}

func TestRunUsesSeparatePlannerAndExecutorClients(t *testing.T) {
	planner := &fakeClient{
		planner: []protocol.PlannerDecision{
			{Thought: "list", NextGoal: "list"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
	}
	executor := &fakeClient{executor: []protocol.Action{{Action: "list_dir", Path: "."}}}
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(`{"goal":"list files"}`))
	rec := httptest.NewRecorder()
	Server{Workdir: t.TempDir(), PlannerClient: planner, ExecutorClient: executor}.Handler().ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
	if planner.plannerCalls != 2 || executor.executorCalls != 1 {
		t.Fatalf("planner=%d executor=%d", planner.plannerCalls, executor.executorCalls)
	}
}

func TestRunJSON(t *testing.T) {
	client := &fakeClient{
		planner: []protocol.PlannerDecision{
			{Thought: "list", NextGoal: "list"},
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
		executor: []protocol.Action{{Action: "list_dir", Path: "."}},
	}
	body := bytes.NewBufferString(`{"goal":"list files"}`)
	req := httptest.NewRequest(http.MethodPost, "/run", body)
	rec := httptest.NewRecorder()
	Server{Workdir: t.TempDir(), Client: client}.Handler().ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
	var result protocol.RunResult
	if err := json.Unmarshal(rec.Body.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result.Status != "done" || result.Result == nil || result.Result.Summary != "ok" {
		t.Fatalf("bad result: %#v", result)
	}
}

func TestRunSSE(t *testing.T) {
	client := &fakeClient{
		planner: []protocol.PlannerDecision{
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
	}
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(`{"goal":"done"}`))
	req.Header.Set("Accept", "text/event-stream")
	rec := httptest.NewRecorder()
	Server{Workdir: t.TempDir(), Client: client}.Handler().ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
	if !strings.Contains(rec.Body.String(), `"type":"final"`) {
		t.Fatalf("missing final event: %s", rec.Body.String())
	}
}

func TestRunRejectsEmptyGoal(t *testing.T) {
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(`{"goal":""}`))
	rec := httptest.NewRecorder()
	Server{Workdir: t.TempDir(), Client: &fakeClient{}}.Handler().ServeHTTP(rec, req)
	if rec.Code != http.StatusUnprocessableEntity {
		t.Fatalf("status=%d", rec.Code)
	}
}

func TestRunRejectsInvalidConstraints(t *testing.T) {
	cases := []struct {
		name string
		body string
		want string
	}{
		{
			name: "negative max_steps",
			body: `{"goal":"x","constraints":{"max_steps":-1}}`,
			want: "max_steps",
		},
		{
			name: "negative max_cost_usd",
			body: `{"goal":"x","constraints":{"max_cost_usd":-0.01}}`,
			want: "max_cost_usd",
		},
		{
			name: "negative timeout_sec",
			body: `{"goal":"x","constraints":{"timeout_sec":-1}}`,
			want: "timeout_sec",
		},
		{
			name: "bad start_url scheme",
			body: `{"goal":"x","start_url":"ftp://example.com"}`,
			want: "start_url",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(tc.body))
			rec := httptest.NewRecorder()
			Server{Workdir: t.TempDir(), Client: &fakeClient{}}.Handler().ServeHTTP(rec, req)
			if rec.Code != http.StatusUnprocessableEntity {
				t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
			}
			if !strings.Contains(rec.Body.String(), tc.want) {
				t.Fatalf("expected error to mention %q, got %q", tc.want, rec.Body.String())
			}
		})
	}
}

func TestRunAcceptsFileStartURL(t *testing.T) {
	client := &fakeClient{
		planner: []protocol.PlannerDecision{
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
	}
	body := `{"goal":"read","start_url":"file:///tmp/page.html"}`
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(body))
	rec := httptest.NewRecorder()
	Server{Workdir: t.TempDir(), Client: client}.Handler().ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
}
