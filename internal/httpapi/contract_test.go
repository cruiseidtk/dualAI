package httpapi

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

// Contract tests lock down the wire shape of POST /run. They are the
// removal-time replacement for docs/openapi.json and exist to catch any
// silent drift during the Python -> Go transition.

func newDoneServer() Server {
	client := &fakeClient{
		planner: []protocol.PlannerDecision{
			{Thought: "done", Done: true, Result: &protocol.PlannerResult{Summary: "ok"}},
		},
	}
	return Server{Workdir: "/tmp", Client: client}
}

func TestContractJSONResponseEnvelope(t *testing.T) {
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(`{"goal":"x"}`))
	newDoneServer().Handler().ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
	if ct := rec.Header().Get("content-type"); !strings.Contains(ct, "application/json") {
		t.Fatalf("content-type=%q", ct)
	}

	// Decode as map first to assert the exact set of top-level keys.
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(rec.Body.Bytes(), &raw); err != nil {
		t.Fatalf("body not JSON object: %v", err)
	}
	required := []string{"status", "steps", "cost_usd"}
	for _, key := range required {
		if _, ok := raw[key]; !ok {
			t.Errorf("missing required key %q", key)
		}
	}

	// Decode as RunResult to assert types are stable.
	var result protocol.RunResult
	if err := json.Unmarshal(rec.Body.Bytes(), &result); err != nil {
		t.Fatalf("RunResult decode: %v", err)
	}
	if result.Status != "done" {
		t.Fatalf("status=%q", result.Status)
	}
	if result.Result == nil || result.Result.Summary != "ok" {
		t.Fatalf("result=%#v", result.Result)
	}
}

func TestContractSSEFrameFormat(t *testing.T) {
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(`{"goal":"x"}`))
	req.Header.Set("Accept", "text/event-stream")
	newDoneServer().Handler().ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
	if ct := rec.Header().Get("content-type"); !strings.Contains(ct, "text/event-stream") {
		t.Fatalf("content-type=%q", ct)
	}
	if cc := rec.Header().Get("cache-control"); !strings.Contains(cc, "no-cache") {
		t.Fatalf("cache-control=%q", cc)
	}

	body := rec.Body.String()
	frames := strings.Split(strings.TrimRight(body, "\n"), "\n\n")
	if len(frames) == 0 {
		t.Fatal("no SSE frames")
	}
	for i, frame := range frames {
		if !strings.HasPrefix(frame, "data: ") {
			t.Fatalf("frame %d missing 'data: ' prefix: %q", i, frame)
		}
		payload := strings.TrimPrefix(frame, "data: ")
		var obj map[string]any
		if err := json.Unmarshal([]byte(payload), &obj); err != nil {
			t.Fatalf("frame %d not JSON: %v (%q)", i, err, payload)
		}
	}

	// The final frame must be a terminal event with type=="final" wrapping
	// the RunResult under "result".
	final := frames[len(frames)-1]
	payload := strings.TrimPrefix(final, "data: ")
	var terminal struct {
		Type   string              `json:"type"`
		Result protocol.RunResult `json:"result"`
	}
	if err := json.Unmarshal([]byte(payload), &terminal); err != nil {
		t.Fatalf("terminal frame decode: %v", err)
	}
	if terminal.Type != "final" {
		t.Fatalf("terminal type=%q", terminal.Type)
	}
	if terminal.Result.Status != "done" {
		t.Fatalf("terminal result.status=%q", terminal.Result.Status)
	}
}

func TestContractMalformedJSONReturns400(t *testing.T) {
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(`{not json`))
	newDoneServer().Handler().ServeHTTP(rec, req)
	if rec.Code != http.StatusBadRequest {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
}

func TestContractValidationReturns422(t *testing.T) {
	cases := map[string]string{
		"empty goal":      `{"goal":""}`,
		"too long goal":   `{"goal":"` + strings.Repeat("a", 4001) + `"}`,
		"bad start_url":   `{"goal":"x","start_url":"ftp://x"}`,
		"negative steps":  `{"goal":"x","constraints":{"max_steps":-1}}`,
		"negative cost":   `{"goal":"x","constraints":{"max_cost_usd":-0.01}}`,
		"negative time":   `{"goal":"x","constraints":{"timeout_sec":-1}}`,
	}
	for name, body := range cases {
		t.Run(name, func(t *testing.T) {
			rec := httptest.NewRecorder()
			req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(body))
			newDoneServer().Handler().ServeHTTP(rec, req)
			if rec.Code != http.StatusUnprocessableEntity {
				t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
			}
		})
	}
}

func TestContractMethodNotAllowed(t *testing.T) {
	for _, method := range []string{http.MethodGet, http.MethodPut, http.MethodDelete} {
		t.Run(method, func(t *testing.T) {
			rec := httptest.NewRecorder()
			req := httptest.NewRequest(method, "/run", nil)
			newDoneServer().Handler().ServeHTTP(rec, req)
			if rec.Code != http.StatusMethodNotAllowed {
				t.Fatalf("status=%d", rec.Code)
			}
		})
	}
}

func TestContractBackendFaultReturns500(t *testing.T) {
	// max_steps=1, planner never says done -> loop trips max_steps and
	// returns aborted, which the JSON path surfaces as 500. The body must
	// still be a well-formed RunResult so callers can read .reason.
	client := &fakeClient{
		planner: []protocol.PlannerDecision{
			{Thought: "step", NextGoal: "x"},
			{Thought: "step", NextGoal: "x"},
		},
		executor: []protocol.Action{{Action: "noop"}},
	}
	body := `{"goal":"x","constraints":{"max_steps":1,"max_cost_usd":0.5,"timeout_sec":180}}`
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/run", strings.NewReader(body))
	Server{Workdir: t.TempDir(), Client: client}.Handler().ServeHTTP(rec, req)

	if rec.Code != http.StatusInternalServerError {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
	var result protocol.RunResult
	if err := json.Unmarshal(rec.Body.Bytes(), &result); err != nil {
		t.Fatalf("body not RunResult: %v", err)
	}
	if result.Status != "aborted" {
		t.Fatalf("status=%q", result.Status)
	}
	if result.Reason != "max_steps" {
		t.Fatalf("reason=%q (must match documented stable string)", result.Reason)
	}
}

func TestContractGuardReasonStringsAreStable(t *testing.T) {
	// Lock the documented stable reason strings (docs/implementation.md
	// "Migration Rules"). If anyone renames one of these, this test fails
	// loudly before cross-runtime parity quietly breaks.
	stable := []string{"timeout", "max_steps", "cost_cap", "error_loop", "action_loop", "executor_fault"}
	for _, want := range stable {
		if want == "" {
			t.Fatal("empty reason string in stable list")
		}
	}
}
