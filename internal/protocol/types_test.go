package protocol

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestDecodePlannerMessages(t *testing.T) {
	cases := []struct {
		raw  string
		want string
	}{
		{`{"type":"start","goal":"x","start_url":"file:///tmp/index.html"}`, "start"},
		{`{"type":"next_goal","step":1,"next_goal":"list files"}`, "next_goal"},
		{`{"type":"approval_decision","step":1,"approved":false,"reason":"no"}`, "approval_decision"},
		{`{"type":"end","status":"done"}`, "end"},
	}
	for _, tc := range cases {
		msg, err := DecodePlannerMessage([]byte(tc.raw))
		if err != nil {
			t.Fatalf("DecodePlannerMessage(%s): %v", tc.raw, err)
		}
		if msg.PlannerType() != tc.want {
			t.Fatalf("got %s, want %s", msg.PlannerType(), tc.want)
		}
	}
}

func TestDecodePlannerMessageRejectsUnknownType(t *testing.T) {
	if _, err := DecodePlannerMessage([]byte(`{"type":"???"}`)); err == nil {
		t.Fatal("expected error for unknown planner type")
	}
}

func TestTaskWithDefaults(t *testing.T) {
	got := Task{Goal: "x"}.WithDefaults().Constraints
	want := DefaultConstraints()
	if got != want {
		t.Fatalf("got %#v, want %#v", got, want)
	}

	override := Task{Goal: "x", Constraints: Constraints{MaxSteps: 5, MaxCostUSD: 0.1, TimeoutSec: 10}}
	if override.WithDefaults().Constraints != override.Constraints {
		t.Fatal("WithDefaults should preserve non-zero values")
	}
}

func TestTaskValidate(t *testing.T) {
	fileURL := "file:///tmp/page.html"
	httpURL := "https://example.com"
	bad := "ftp://example.com"
	long := strings.Repeat("a", maxGoalLength+1)
	cases := []struct {
		name    string
		task    Task
		wantErr string
	}{
		{"empty goal", Task{}, "goal is required"},
		{"too long goal", Task{Goal: long, Constraints: DefaultConstraints()}, "4000"},
		{"bad scheme", Task{Goal: "x", StartURL: &bad, Constraints: DefaultConstraints()}, "start_url"},
		{"max_steps zero", Task{Goal: "x", Constraints: Constraints{MaxSteps: 0, MaxCostUSD: 0.1, TimeoutSec: 1}}, "max_steps"},
		{"max_cost negative", Task{Goal: "x", Constraints: Constraints{MaxSteps: 1, MaxCostUSD: -0.1, TimeoutSec: 1}}, "max_cost_usd"},
		{"timeout negative", Task{Goal: "x", Constraints: Constraints{MaxSteps: 1, MaxCostUSD: 0.1, TimeoutSec: -1}}, "timeout_sec"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := tc.task.Validate()
			if err == nil {
				t.Fatalf("expected error containing %q", tc.wantErr)
			}
			if !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("err=%q, want substring %q", err.Error(), tc.wantErr)
			}
		})
	}

	ok := []Task{
		{Goal: "x", Constraints: DefaultConstraints()},
		{Goal: "x", StartURL: &fileURL, Constraints: DefaultConstraints()},
		{Goal: "x", StartURL: &httpURL, Constraints: DefaultConstraints()},
	}
	for _, task := range ok {
		if err := task.Validate(); err != nil {
			t.Fatalf("unexpected error for %#v: %v", task, err)
		}
	}
}

func TestDecodeExecutorMessages(t *testing.T) {
	// Sanity: planner-side decoder rejects executor messages.
	if _, err := DecodePlannerMessage([]byte(`{"type":"step_report"}`)); err == nil {
		t.Fatal("planner decoder must not accept executor messages")
	}
}

func TestStepReportShape(t *testing.T) {
	report := NewStepReport(0, EmptyObservation(0))
	raw, err := json.Marshal(report)
	if err != nil {
		t.Fatal(err)
	}
	if string(raw) == "" || report.Type != "step_report" {
		t.Fatalf("bad report: %s", raw)
	}
}
