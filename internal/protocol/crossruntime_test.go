package protocol

import (
	"bufio"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Wire-compatibility tests.
//
// Forward direction (this file): Pydantic (Python) -> Go decoder.
//   The fixtures under testdata/python_*.jsonl are historical bytes
//   captured from the original Pydantic schemas at the moment the
//   Python runtime was deleted. They lock the wire-shape vocabulary
//   the Go runtime inherited.
//
// Reverse direction: wire_schema_test.go validates Go-emitted bytes
// against the authored JSON Schema (internal/protocol/schemas/wire.json)
// that historically reflected the Pydantic spec.

func readJSONL(t *testing.T, path string) [][]byte {
	t.Helper()
	f, err := os.Open(path)
	if err != nil {
		t.Fatalf("open %s: %v", path, err)
	}
	defer f.Close()
	var lines [][]byte
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 0, 64*1024), 1024*1024)
	for scanner.Scan() {
		line := scanner.Bytes()
		if len(strings.TrimSpace(string(line))) == 0 {
			continue
		}
		// scanner reuses its buffer; copy so we can keep the slice.
		dup := make([]byte, len(line))
		copy(dup, line)
		lines = append(lines, dup)
	}
	if err := scanner.Err(); err != nil {
		t.Fatalf("scan %s: %v", path, err)
	}
	return lines
}

func TestGoDecodesPythonPlannerMessages(t *testing.T) {
	lines := readJSONL(t, filepath.Join("testdata", "python_planner_messages.jsonl"))
	if len(lines) == 0 {
		t.Fatal("no python planner goldens")
	}
	wantTypes := map[string]int{
		"start":              0,
		"next_goal":          0,
		"approval_decision":  0,
		"end":                0,
	}
	for i, raw := range lines {
		msg, err := DecodePlannerMessage(raw)
		if err != nil {
			t.Fatalf("line %d decode failed: %v\n  raw: %s", i, err, raw)
		}
		typ := msg.PlannerType()
		if _, ok := wantTypes[typ]; !ok {
			t.Errorf("line %d: unexpected type %q", i, typ)
			continue
		}
		wantTypes[typ]++
	}
	for typ, count := range wantTypes {
		if count == 0 {
			t.Errorf("python planner goldens missing message type %q", typ)
		}
	}
}

func TestGoDecodesPythonExecutorMessages(t *testing.T) {
	lines := readJSONL(t, filepath.Join("testdata", "python_executor_messages.jsonl"))
	if len(lines) == 0 {
		t.Fatal("no python executor goldens")
	}
	wantTypes := map[string]int{
		"step_report":      0,
		"approval_request": 0,
		"executor_fault":   0,
	}

	// Use a discriminator-style decode so we can inspect the typed payload.
	for i, raw := range lines {
		var head struct {
			Type string `json:"type"`
		}
		if err := json.Unmarshal(raw, &head); err != nil {
			t.Fatalf("line %d head: %v", i, err)
		}
		if _, ok := wantTypes[head.Type]; !ok {
			t.Errorf("line %d: unexpected type %q", i, head.Type)
			continue
		}
		wantTypes[head.Type]++

		switch head.Type {
		case "step_report":
			var msg StepReport
			if err := json.Unmarshal(raw, &msg); err != nil {
				t.Fatalf("line %d StepReport decode: %v", i, err)
			}
			if msg.Type != "step_report" {
				t.Errorf("line %d: type field=%q", i, msg.Type)
			}
		case "approval_request":
			var msg ApprovalRequest
			if err := json.Unmarshal(raw, &msg); err != nil {
				t.Fatalf("line %d ApprovalRequest decode: %v", i, err)
			}
			if msg.Action.Action == "" {
				t.Errorf("line %d: empty action discriminator", i)
			}
			if msg.Reason == "" {
				t.Errorf("line %d: empty reason", i)
			}
		case "executor_fault":
			var msg ExecutorFault
			if err := json.Unmarshal(raw, &msg); err != nil {
				t.Fatalf("line %d ExecutorFault decode: %v", i, err)
			}
			if msg.Error == "" {
				t.Errorf("line %d: empty error", i)
			}
		}
	}

	for typ, count := range wantTypes {
		if count == 0 {
			t.Errorf("python executor goldens missing message type %q", typ)
		}
	}
}

// TestRegenerateGoGoldens emits Go-side wire bytes for every message
// type. Run with `UPDATE_GOLDENS=1 go test -run TestRegenerateGoGoldens`
// to rewrite the golden files in testdata/. Without that env var the
// test only asserts that the existing files are byte-identical to what
// Go would emit today (so a wire-shape change shows up as a test
// failure with a readable diff).
func TestRegenerateGoGoldens(t *testing.T) {
	plannerMsgs := goPlannerGoldens()
	executorMsgs := goExecutorGoldens()
	plannerPath := filepath.Join("testdata", "go_planner_messages.jsonl")
	executorPath := filepath.Join("testdata", "go_executor_messages.jsonl")

	checkOrUpdateGolden(t, plannerPath, plannerMsgs)
	checkOrUpdateGolden(t, executorPath, executorMsgs)
}

func checkOrUpdateGolden(t *testing.T, path string, msgs []any) {
	t.Helper()
	var buf strings.Builder
	for _, msg := range msgs {
		raw, err := json.Marshal(msg)
		if err != nil {
			t.Fatalf("marshal %T: %v", msg, err)
		}
		buf.Write(raw)
		buf.WriteByte('\n')
	}
	want := buf.String()

	if os.Getenv("UPDATE_GOLDENS") == "1" {
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatalf("mkdir: %v", err)
		}
		if err := os.WriteFile(path, []byte(want), 0o644); err != nil {
			t.Fatalf("write %s: %v", path, err)
		}
		t.Logf("wrote %d messages to %s", len(msgs), path)
		return
	}

	got, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read %s: %v (run `UPDATE_GOLDENS=1 go test -run TestRegenerateGoGoldens ./internal/protocol/`)", path, err)
	}
	if string(got) != want {
		t.Fatalf("golden drift at %s.\nRun:\n  UPDATE_GOLDENS=1 go test -run TestRegenerateGoGoldens ./internal/protocol/\nto refresh, then update internal/protocol/schemas/wire.json to match if the wire shape changed deliberately.\n--- got (file) ---\n%s\n--- want (Go marshal) ---\n%s", path, got, want)
	}
}

// Go-side goldens — these define the exact wire bytes Go emits today
// for every message type. They are committed and validated against the
// authored JSON Schema by wire_schema_test.go.

func intP(v int) *int       { return &v }
func strP(v string) *string { return &v }

func goPlannerGoldens() []any {
	startURL := "https://example.com"
	summary := "all good"
	result := PlannerResult{Summary: summary}
	return []any{
		Start{Type: "start", Goal: "summarise README.md", StartURL: &startURL},
		Start{Type: "start", Goal: "pure-shell task"},
		NextGoal{Type: "next_goal", Step: 0, NextGoal: "open the issues page"},
		ApprovalDecision{Type: "approval_decision", Step: 2, Approved: true},
		ApprovalDecision{Type: "approval_decision", Step: 2, Approved: false, Reason: "denied by user"},
		End{Type: "end", Status: "done", Result: &result},
		End{Type: "end", Status: "aborted", Reason: "max_steps"},
	}
}

func goExecutorGoldens() []any {
	obsEmpty := EmptyObservation(0)
	obsFull := Observation{
		Step:         3,
		URL:          "https://example.com/issues",
		Title:        "Issues",
		AriaSnapshot: "- main\n  - link 'New issue'",
		Interactables: []Interactable{
			{Index: 0, Role: "link", Name: "New issue"},
			{Index: 1, Role: "textbox", Name: "Search", Value: strP("")},
		},
		Errors: []WtermError{
			{Type: "selector_not_found", Message: "missing #foo", Recoverable: true},
		},
		ToolOutputs: []ToolOutput{
			{Action: "bash", OK: true, Text: "hello\n"},
		},
	}
	tokensIn := 42
	tokensOut := 8
	model := "claude-sonnet-4-6"
	gotoAction := Action{Action: "goto", URL: "https://example.com/issues"}
	gotoResult := ActionResult{OK: true, Action: "goto"}
	clickAction := Action{Action: "click", Index: intP(0)}
	clickErr := "not found"
	clickResult := ActionResult{OK: false, Action: "click", Error: &clickErr}
	step1 := NewStepReport(1, obsFull)
	step1.Action = &gotoAction
	step1.ActionResult = &gotoResult
	step1.ExecutorTokensIn = &tokensIn
	step1.ExecutorTokensOut = &tokensOut
	step1.ExecutorModel = &model

	step2 := NewStepReport(2, obsFull)
	step2.Action = &clickAction
	step2.ActionResult = &clickResult
	tIn2, tOut2 := 10, 4
	step2.ExecutorTokensIn = &tIn2
	step2.ExecutorTokensOut = &tOut2
	step2.ExecutorModel = &model

	approvalReq := NewApprovalRequest(3, Action{
		Action:     "bash",
		Command:    "git push origin main",
		TimeoutSec: 30,
	}, "pushes changes to a remote repository")
	fault := ExecutorFault{Type: "executor_fault", Step: 4, Error: "anthropic 429: rate limited"}

	return []any{
		NewStepReport(0, obsEmpty),
		step1,
		step2,
		approvalReq,
		fault,
	}
}
