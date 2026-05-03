package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRenderDotEnvWithAPIKey(t *testing.T) {
	got := renderDotEnv(dotEnvValues{Planner: "api", Executor: "claude", APIKey: "sk-test"})
	mustContain(t, got, "DUALAI_PLANNER_CLI=api")
	mustContain(t, got, "DUALAI_EXECUTOR_CLI=claude")
	mustContain(t, got, "ANTHROPIC_API_KEY=sk-test")
	if strings.Contains(got, "# ANTHROPIC_API_KEY=sk-...") {
		t.Errorf("expected uncommented key when APIKey set, got:\n%s", got)
	}
}

func TestRenderDotEnvWithoutAPIKey(t *testing.T) {
	got := renderDotEnv(dotEnvValues{Planner: "claude", Executor: "claude"})
	mustContain(t, got, "DUALAI_PLANNER_CLI=claude")
	mustContain(t, got, "DUALAI_EXECUTOR_CLI=claude")
	mustContain(t, got, "# ANTHROPIC_API_KEY=sk-...")
	if strings.Contains(got, "ANTHROPIC_API_KEY=sk-test") {
		t.Errorf("unexpected key in output:\n%s", got)
	}
}

func TestPromptDotEnvValuesUsesDefaults(t *testing.T) {
	in := strings.NewReader("\n\n")
	var out bytes.Buffer
	got, err := promptDotEnvValues(in, &out)
	if err != nil {
		t.Fatal(err)
	}
	if got.Planner != "claude" || got.Executor != "claude" {
		t.Fatalf("defaults not applied: %+v", got)
	}
	if got.APIKey != "" {
		t.Fatalf("APIKey should be empty when no api backend chosen, got %q", got.APIKey)
	}
}

func TestPromptDotEnvValuesAPIBackendPromptsForKey(t *testing.T) {
	in := strings.NewReader("api\nclaude\nsk-from-prompt\n")
	var out bytes.Buffer
	got, err := promptDotEnvValues(in, &out)
	if err != nil {
		t.Fatal(err)
	}
	if got.Planner != "api" || got.Executor != "claude" || got.APIKey != "sk-from-prompt" {
		t.Fatalf("unexpected: %+v", got)
	}
}

func TestPromptDotEnvValuesRejectsInvalidThenAccepts(t *testing.T) {
	in := strings.NewReader("nope\nclaude\ngemini\n")
	var out bytes.Buffer
	got, err := promptDotEnvValues(in, &out)
	if err != nil {
		t.Fatal(err)
	}
	if got.Planner != "claude" || got.Executor != "gemini" {
		t.Fatalf("unexpected: %+v", got)
	}
	if !strings.Contains(out.String(), `invalid value "nope"`) {
		t.Errorf("missing invalid-value warning in output:\n%s", out.String())
	}
}

func TestEnsureDotEnvLoadsExistingFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, ".env")
	if err := os.WriteFile(path, []byte("DUALAI_TEST_KEY=from-file\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	t.Setenv("DUALAI_TEST_KEY", "")
	if err := ensureDotEnvWith(dir, strings.NewReader(""), &bytes.Buffer{}, false); err != nil {
		t.Fatalf("unexpected: %v", err)
	}
	if got := os.Getenv("DUALAI_TEST_KEY"); got != "from-file" {
		t.Fatalf("env not loaded: got %q", got)
	}
}

func TestEnsureDotEnvNonInteractiveWritesTemplate(t *testing.T) {
	dir := t.TempDir()
	err := ensureDotEnvWith(dir, strings.NewReader(""), &bytes.Buffer{}, false)
	if err == nil {
		t.Fatal("expected error directing user to edit template")
	}
	if !strings.Contains(err.Error(), "edit it and re-run") {
		t.Errorf("unexpected message: %v", err)
	}
	raw, readErr := os.ReadFile(filepath.Join(dir, ".env"))
	if readErr != nil {
		t.Fatal(readErr)
	}
	mustContain(t, string(raw), "DUALAI_PLANNER_CLI=claude")
	mustContain(t, string(raw), "# ANTHROPIC_API_KEY=sk-...")
}

func TestEnsureDotEnvInteractiveWritesAndLoads(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("DUALAI_PLANNER_CLI", "")
	t.Setenv("DUALAI_EXECUTOR_CLI", "")
	in := strings.NewReader("codex\ngemini\n")
	var out bytes.Buffer
	if err := ensureDotEnvWith(dir, in, &out, true); err != nil {
		t.Fatalf("unexpected: %v", err)
	}
	if got := os.Getenv("DUALAI_PLANNER_CLI"); got != "codex" {
		t.Fatalf("planner not loaded: %q", got)
	}
	if got := os.Getenv("DUALAI_EXECUTOR_CLI"); got != "gemini" {
		t.Fatalf("executor not loaded: %q", got)
	}
	raw, err := os.ReadFile(filepath.Join(dir, ".env"))
	if err != nil {
		t.Fatal(err)
	}
	mustContain(t, string(raw), "DUALAI_PLANNER_CLI=codex")
	mustContain(t, string(raw), "DUALAI_EXECUTOR_CLI=gemini")
}

func mustContain(t *testing.T, haystack, needle string) {
	t.Helper()
	if !strings.Contains(haystack, needle) {
		t.Errorf("missing %q in:\n%s", needle, haystack)
	}
}
