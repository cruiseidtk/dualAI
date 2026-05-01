package llm

import (
	"strings"
	"testing"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

func TestNewForRoleBackendPrecedence(t *testing.T) {
	t.Setenv("ANTHROPIC_API_KEY", "sk-test")
	t.Setenv("DUALAI_PLANNER_CLI", "")
	t.Setenv("DUALAI_EXECUTOR_CLI", "")

	cases := []struct {
		name    string
		role    string
		backend string
		envKey  string
		envVal  string
		wantCmd string // for CLIClient backends; "" means AnthropicClient expected
	}{
		{name: "explicit api beats env", role: "executor", backend: "api", envKey: "DUALAI_EXECUTOR_CLI", envVal: "claude"},
		{name: "explicit claude", role: "executor", backend: "claude", wantCmd: "claude"},
		{name: "explicit codex", role: "executor", backend: "codex", wantCmd: "codex"},
		{name: "explicit gemini", role: "executor", backend: "gemini", wantCmd: "gemini"},
		{name: "env fallback for executor", role: "executor", backend: "", envKey: "DUALAI_EXECUTOR_CLI", envVal: "claude", wantCmd: "claude"},
		{name: "env fallback for planner", role: "planner", backend: "", envKey: "DUALAI_PLANNER_CLI", envVal: "codex", wantCmd: "codex"},
		{name: "default is api", role: "executor", backend: ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if tc.envKey != "" {
				t.Setenv(tc.envKey, tc.envVal)
			} else {
				t.Setenv("DUALAI_EXECUTOR_CLI", "")
				t.Setenv("DUALAI_PLANNER_CLI", "")
			}
			client, err := NewForRole(tc.role, tc.backend)
			if err != nil {
				t.Fatalf("err=%v", err)
			}
			if tc.wantCmd == "" {
				if _, ok := client.(AnthropicClient); !ok {
					t.Fatalf("got %T, want AnthropicClient", client)
				}
				return
			}
			cli, ok := client.(CLIClient)
			if !ok {
				t.Fatalf("got %T, want CLIClient", client)
			}
			if len(cli.Cmd) == 0 || cli.Cmd[0] != tc.wantCmd {
				t.Fatalf("Cmd=%v, want first arg %q", cli.Cmd, tc.wantCmd)
			}
		})
	}
}

func TestNewForRoleAPIWithoutKeyFails(t *testing.T) {
	t.Setenv("ANTHROPIC_API_KEY", "")
	t.Setenv("DUALAI_EXECUTOR_CLI", "")
	if _, err := NewForRole("executor", "api"); err == nil {
		t.Fatal("expected error when ANTHROPIC_API_KEY is unset")
	}
}

func TestNewForRoleUnknownBackend(t *testing.T) {
	t.Setenv("DUALAI_EXECUTOR_CLI", "")
	if _, err := NewForRole("executor", "openai"); err == nil {
		t.Fatal("expected error for unknown backend")
	} else if !strings.Contains(err.Error(), "openai") {
		t.Fatalf("error should mention backend name: %v", err)
	}
}

func TestNewForRoleSelectsModelByRole(t *testing.T) {
	t.Setenv("ANTHROPIC_API_KEY", "sk-test")
	planner, err := NewForRole("planner", "api")
	if err != nil {
		t.Fatal(err)
	}
	executor, err := NewForRole("executor", "api")
	if err != nil {
		t.Fatal(err)
	}
	pa := planner.(AnthropicClient)
	ex := executor.(AnthropicClient)
	if pa.Model == ex.Model {
		t.Fatalf("planner and executor must use different default models, both got %q", pa.Model)
	}
	if !strings.Contains(pa.Model, "haiku") {
		t.Fatalf("planner model should be haiku-class, got %q", pa.Model)
	}
	if !strings.Contains(ex.Model, "sonnet") {
		t.Fatalf("executor model should be sonnet-class, got %q", ex.Model)
	}
}

func TestParseActionJSONHappyPath(t *testing.T) {
	raw := `here is your action: {"action_payload":{"action":"bash","command":"ls"}}`
	action, err := parseActionJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	if action.Action != "bash" || action.Command != "ls" {
		t.Fatalf("got %#v", action)
	}
	if action.TimeoutSec != 30 {
		t.Fatalf("fillDefaults should set bash timeout to 30, got %d", action.TimeoutSec)
	}
}

func TestParseActionJSONMissingDiscriminator(t *testing.T) {
	if _, err := parseActionJSON(`{"action_payload":{}}`); err == nil {
		t.Fatal("expected error for missing action discriminator")
	}
}

func TestParseActionJSONNotJSON(t *testing.T) {
	if _, err := parseActionJSON("definitely not json at all"); err == nil {
		t.Fatal("expected error when no JSON block extractable")
	}
}

func TestParsePlannerJSONHappyPath(t *testing.T) {
	raw := `Thought: ok. {"thought":"go","next_goal":"open issue","done":false}`
	decision, err := parsePlannerJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	if decision.Done || decision.NextGoal != "open issue" {
		t.Fatalf("got %#v", decision)
	}
}

func TestParsePlannerJSONDoneRequiresResult(t *testing.T) {
	if _, err := parsePlannerJSON(`{"done":true,"thought":"ok"}`); err == nil {
		t.Fatal("done=true without result must fail")
	}
}

func TestParsePlannerJSONInProgressRequiresNextGoal(t *testing.T) {
	if _, err := parsePlannerJSON(`{"done":false,"thought":"ok"}`); err == nil {
		t.Fatal("done=false without next_goal must fail")
	}
}

func TestFillDefaultsTable(t *testing.T) {
	cases := []struct {
		name   string
		in     protocol.Action
		assert func(t *testing.T, out protocol.Action)
	}{
		{
			name: "bash gets default timeout",
			in:   protocol.Action{Action: "bash", Command: "ls"},
			assert: func(t *testing.T, out protocol.Action) {
				if out.TimeoutSec != 30 {
					t.Fatalf("timeout=%d", out.TimeoutSec)
				}
			},
		},
		{
			name: "wait gets default for=load",
			in:   protocol.Action{Action: "wait"},
			assert: func(t *testing.T, out protocol.Action) {
				if out.For != "load" || out.TimeoutMS != 5000 {
					t.Fatalf("for=%q timeout_ms=%d", out.For, out.TimeoutMS)
				}
			},
		},
		{
			name: "scroll defaults to down 500",
			in:   protocol.Action{Action: "scroll"},
			assert: func(t *testing.T, out protocol.Action) {
				if out.Direction != "down" || out.Amount != 500 {
					t.Fatalf("dir=%q amount=%d", out.Direction, out.Amount)
				}
			},
		},
		{
			name: "extract defaults attr=href",
			in:   protocol.Action{Action: "extract"},
			assert: func(t *testing.T, out protocol.Action) {
				if out.Attr != "href" {
					t.Fatalf("attr=%q", out.Attr)
				}
			},
		},
		{
			name: "non-default kept",
			in:   protocol.Action{Action: "bash", Command: "ls", TimeoutSec: 60},
			assert: func(t *testing.T, out protocol.Action) {
				if out.TimeoutSec != 60 {
					t.Fatalf("explicit timeout overwritten: %d", out.TimeoutSec)
				}
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			a := tc.in
			fillDefaults(&a)
			tc.assert(t, a)
		})
	}
}

func TestCLIClientExtractTextClaudeCodeUnwrap(t *testing.T) {
	c := CLIClient{Model: "claude-code"}
	got := c.extractText(`{"result":"the inner payload","other":"junk"}`)
	if got != "the inner payload" {
		t.Fatalf("got %q", got)
	}
}

func TestCLIClientExtractTextClaudeCodeMalformedFallsThrough(t *testing.T) {
	c := CLIClient{Model: "claude-code"}
	raw := "not JSON at all"
	if got := c.extractText(raw); got != raw {
		t.Fatalf("malformed envelope should pass through, got %q", got)
	}
}

func TestCLIClientExtractTextNonClaudePassesThrough(t *testing.T) {
	c := CLIClient{Model: "codex-cli"}
	raw := `{"result":"would be unwrapped if claude-code"}`
	if got := c.extractText(raw); got != raw {
		t.Fatalf("non-claude-code should not unwrap, got %q", got)
	}
}
