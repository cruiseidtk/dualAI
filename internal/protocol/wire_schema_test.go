package protocol

import (
	"bytes"
	"encoding/json"
	"path/filepath"
	"testing"

	"github.com/santhosh-tekuri/jsonschema/v6"
)

// loadSchema compiles WireSchema once per test invocation. Two child
// schemas — one validating the planner-side message union, one the
// executor-side — are returned for direct use against goldens.
func loadSchema(t *testing.T) (planner, executor *jsonschema.Schema) {
	t.Helper()
	c := jsonschema.NewCompiler()
	doc, err := jsonschema.UnmarshalJSON(bytes.NewReader(WireSchema))
	if err != nil {
		t.Fatalf("parse schema: %v", err)
	}
	if err := c.AddResource("wire.json", doc); err != nil {
		t.Fatalf("add schema resource: %v", err)
	}
	planner, err = c.Compile("wire.json#/$defs/PlannerMessage")
	if err != nil {
		t.Fatalf("compile PlannerMessage: %v", err)
	}
	executor, err = c.Compile("wire.json#/$defs/ExecutorMessage")
	if err != nil {
		t.Fatalf("compile ExecutorMessage: %v", err)
	}
	return planner, executor
}

func validateLines(t *testing.T, schema *jsonschema.Schema, path string) {
	t.Helper()
	lines := readJSONL(t, path)
	if len(lines) == 0 {
		t.Fatalf("%s: no lines", path)
	}
	for i, raw := range lines {
		var v any
		if err := json.Unmarshal(raw, &v); err != nil {
			t.Fatalf("line %d not JSON: %v\n  raw: %s", i, err, raw)
		}
		if err := schema.Validate(v); err != nil {
			t.Fatalf("line %d failed schema validation:\n  raw: %s\n  err: %v", i, raw, err)
		}
	}
}

// TestSchemaValidatesGoPlannerGoldens replaces the deleted Python
// reverse-direction test (tests/crossruntime/test_python_accepts_go_*).
// It proves Go-emitted bytes still match the wire spec the Python
// runtime used to enforce, with no Python dependency.
func TestSchemaValidatesGoPlannerGoldens(t *testing.T) {
	planner, _ := loadSchema(t)
	validateLines(t, planner, filepath.Join("testdata", "go_planner_messages.jsonl"))
}

func TestSchemaValidatesGoExecutorGoldens(t *testing.T) {
	_, executor := loadSchema(t)
	validateLines(t, executor, filepath.Join("testdata", "go_executor_messages.jsonl"))
}

// TestSchemaValidatesPythonPlannerGoldens / Executor lock the Pydantic
// historical bytes to the same spec. If either fails after the schema
// is hand-edited, the spec drifted from what Pydantic would have
// produced — review the change carefully.
func TestSchemaValidatesPythonPlannerGoldens(t *testing.T) {
	planner, _ := loadSchema(t)
	validateLines(t, planner, filepath.Join("testdata", "python_planner_messages.jsonl"))
}

func TestSchemaValidatesPythonExecutorGoldens(t *testing.T) {
	_, executor := loadSchema(t)
	validateLines(t, executor, filepath.Join("testdata", "python_executor_messages.jsonl"))
}

// TestSchemaRejectsKnownInvalidShapes is a sanity check: the schema
// must REJECT obviously-broken payloads. Without this, the validator
// could be silently permissive (e.g., a bad $ref) and every golden
// would falsely pass.
func TestSchemaRejectsKnownInvalidShapes(t *testing.T) {
	planner, executor := loadSchema(t)
	cases := []struct {
		name   string
		schema *jsonschema.Schema
		raw    string
	}{
		{"unknown planner type", planner, `{"type":"???"}`},
		{"start missing goal", planner, `{"type":"start"}`},
		{"empty goal", planner, `{"type":"start","goal":""}`},
		{"goal too long", planner, `{"type":"start","goal":"` + repeatString("a", 4001) + `"}`},
		{"start_url bad scheme", planner, `{"type":"start","goal":"x","start_url":"ftp://x"}`},
		{"next_goal negative step", planner, `{"type":"next_goal","step":-1,"next_goal":"x"}`},
		{"next_goal empty", planner, `{"type":"next_goal","step":0,"next_goal":""}`},
		{"end bad status", planner, `{"type":"end","status":"weird"}`},
		{"step_report missing observation", executor, `{"type":"step_report","step":0}`},
		{"approval_request missing reason", executor, `{"type":"approval_request","step":0,"action":{"action":"bash","command":"ls"}}`},
		{"executor_fault missing error", executor, `{"type":"executor_fault","step":0}`},
		{"action with unknown verb", executor, `{"type":"approval_request","step":0,"action":{"action":"fly"},"reason":"x"}`},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var v any
			if err := json.Unmarshal([]byte(tc.raw), &v); err != nil {
				t.Fatalf("test fixture not JSON: %v", err)
			}
			if err := tc.schema.Validate(v); err == nil {
				t.Fatalf("schema unexpectedly accepted %q", tc.raw)
			}
		})
	}
}

func repeatString(s string, n int) string {
	out := make([]byte, 0, len(s)*n)
	for i := 0; i < n; i++ {
		out = append(out, s...)
	}
	return string(out)
}
