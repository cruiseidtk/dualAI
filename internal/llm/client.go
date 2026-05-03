package llm

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"strings"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

const defaultExecutorModel = "claude-sonnet-4-6"
const defaultPlannerModel = "claude-haiku-4-5-20251001"

type Usage struct {
	Model        string
	InputTokens  int
	OutputTokens int
}

type Client interface {
	Preflight(ctx context.Context) error
	CompleteExecutor(ctx context.Context, nextGoal string, obs protocol.Observation) (protocol.Action, Usage, error)
	CompletePlanner(ctx context.Context, goal string, obs protocol.Observation) (protocol.PlannerDecision, Usage, error)
}

// KnownCLIBackends lists the CLI-based backends recognized by NewForRole.
// It is the single source of truth used by both Preflight wiring and the
// `dualai doctor` subcommand so they cannot drift apart.
var KnownCLIBackends = []string{"claude", "codex", "gemini"}

// PreflightRoles verifies that the planner and executor backends are usable
// before any expensive work (browser launch, control listener, HTTP serve)
// begins. Errors are wrapped with the role name so the operator can tell
// which backend is broken.
func PreflightRoles(ctx context.Context, planner, executor Client) error {
	if err := planner.Preflight(ctx); err != nil {
		return fmt.Errorf("planner unavailable: %w", err)
	}
	if err := executor.Preflight(ctx); err != nil {
		return fmt.Errorf("executor unavailable: %w", err)
	}
	return nil
}

func New(backend string) (Client, error) {
	return NewForRole("executor", backend)
}

func NewForRole(role, backend string) (Client, error) {
	if backend == "" {
		backend = os.Getenv("DUALAI_" + strings.ToUpper(role) + "_CLI")
	}
	if backend == "" {
		backend = "api"
	}
	model := defaultExecutorModel
	if role == "planner" {
		model = defaultPlannerModel
	}
	switch backend {
	case "api":
		key := os.Getenv("ANTHROPIC_API_KEY")
		if key == "" {
			return nil, errors.New("ANTHROPIC_API_KEY is required for api backend")
		}
		return AnthropicClient{APIKey: key, Model: model}, nil
	case "claude":
		return CLIClient{Cmd: []string{"claude", "-p", "--output-format", "json"}, Model: "claude-code", StripEnv: map[string]bool{"ANTHROPIC_API_KEY": true}}, nil
	case "codex":
		return CLIClient{Cmd: []string{"codex", "exec", "--skip-git-repo-check"}, Model: "codex-cli"}, nil
	case "gemini":
		return CLIClient{Cmd: []string{"gemini", "-p"}, Model: "gemini-cli"}, nil
	default:
		return nil, fmt.Errorf("unknown executor backend %q", backend)
	}
}

type envelope struct {
	ActionPayload protocol.Action `json:"action_payload"`
}

type plannerEnvelope protocol.PlannerDecision

func parseActionJSON(raw string) (protocol.Action, error) {
	block, err := extractJSONBlock(raw)
	if err != nil {
		return protocol.Action{}, err
	}
	var env envelope
	if err := json.Unmarshal([]byte(block), &env); err != nil {
		return protocol.Action{}, err
	}
	if env.ActionPayload.Action == "" {
		return protocol.Action{}, errors.New("missing action_payload.action")
	}
	fillDefaults(&env.ActionPayload)
	return env.ActionPayload, nil
}

func parsePlannerJSON(raw string) (protocol.PlannerDecision, error) {
	block, err := extractJSONBlock(raw)
	if err != nil {
		return protocol.PlannerDecision{}, err
	}
	var decision protocol.PlannerDecision
	if err := json.Unmarshal([]byte(block), &decision); err != nil {
		return protocol.PlannerDecision{}, err
	}
	if decision.Done && decision.Result == nil {
		return protocol.PlannerDecision{}, errors.New("done decision must include result")
	}
	if !decision.Done && decision.NextGoal == "" {
		return protocol.PlannerDecision{}, errors.New("in-progress decision must include next_goal")
	}
	return decision, nil
}

func fillDefaults(action *protocol.Action) {
	if action.Action == "bash" && action.TimeoutSec == 0 {
		action.TimeoutSec = 30
	}
	if action.Action == "wait" && action.For == "" {
		action.For = "load"
	}
	if action.Action == "wait" && action.TimeoutMS == 0 {
		action.TimeoutMS = 5000
	}
	if action.Action == "scroll" && action.Direction == "" {
		action.Direction = "down"
	}
	if action.Action == "scroll" && action.Amount == 0 {
		action.Amount = 500
	}
	if action.Action == "extract" && action.Attr == "" {
		action.Attr = "href"
	}
}

type CLIClient struct {
	Cmd      []string
	Model    string
	StripEnv map[string]bool
}

func (c CLIClient) Preflight(_ context.Context) error {
	if len(c.Cmd) == 0 || c.Cmd[0] == "" {
		return errors.New("CLI command is empty")
	}
	if _, err := exec.LookPath(c.Cmd[0]); err != nil {
		return fmt.Errorf("%s not found in PATH: %w", c.Cmd[0], err)
	}
	return nil
}

func (c CLIClient) CompleteExecutor(ctx context.Context, nextGoal string, obs protocol.Observation) (protocol.Action, Usage, error) {
	prompt := buildPrompt(executorSystem(), executorUser(nextGoal, obs), executorSchemaJSON)
	var lastErr error
	var lastText string
	for range 2 {
		raw, err := c.invoke(ctx, prompt)
		if err != nil {
			return protocol.Action{}, Usage{}, err
		}
		text := c.extractText(raw)
		action, err := parseActionJSON(text)
		if err == nil {
			return action, Usage{
				Model:        c.Model,
				InputTokens:  estimateTokens(prompt),
				OutputTokens: estimateTokens(text),
			}, nil
		}
		lastErr = err
		lastText = text
	}
	return protocol.Action{}, Usage{}, fmt.Errorf("%s CLI failed to produce valid JSON after 2 attempts: %w | last response: %s", c.Model, lastErr, snippet(lastText))
}

func (c CLIClient) CompletePlanner(ctx context.Context, goal string, obs protocol.Observation) (protocol.PlannerDecision, Usage, error) {
	prompt := buildPrompt(plannerSystem(), plannerUser(goal, obs), plannerSchemaJSON)
	var lastErr error
	var lastText string
	for range 2 {
		raw, err := c.invoke(ctx, prompt)
		if err != nil {
			return protocol.PlannerDecision{}, Usage{}, err
		}
		text := c.extractText(raw)
		decision, err := parsePlannerJSON(text)
		if err == nil {
			return decision, Usage{
				Model:        c.Model,
				InputTokens:  estimateTokens(prompt),
				OutputTokens: estimateTokens(text),
			}, nil
		}
		lastErr = err
		lastText = text
	}
	return protocol.PlannerDecision{}, Usage{}, fmt.Errorf("%s CLI failed to produce valid planner JSON after 2 attempts: %w | last response: %s", c.Model, lastErr, snippet(lastText))
}

func snippet(s string) string {
	s = strings.TrimSpace(s)
	const max = 400
	if len(s) > max {
		return s[:max] + "...(truncated)"
	}
	return s
}

func (c CLIClient) invoke(ctx context.Context, prompt string) (string, error) {
	args := append([]string{}, c.Cmd[1:]...)
	args = append(args, prompt)
	cmd := exec.CommandContext(ctx, c.Cmd[0], args...)
	cmd.Env = c.env()
	out, err := cmd.CombinedOutput()
	if err != nil {
		detail := strings.TrimSpace(string(out))
		if detail == "" {
			detail = err.Error()
		}
		return "", fmt.Errorf("%s exited with error: %.1000s", c.Cmd[0], detail)
	}
	return string(out), nil
}

func (c CLIClient) env() []string {
	env := make([]string, 0, len(os.Environ()))
	for _, item := range os.Environ() {
		key, _, _ := strings.Cut(item, "=")
		if c.StripEnv[key] {
			continue
		}
		env = append(env, item)
	}
	return env
}

func (c CLIClient) extractText(raw string) string {
	if c.Model != "claude-code" {
		return raw
	}
	var env struct {
		Result string `json:"result"`
	}
	if err := json.Unmarshal([]byte(raw), &env); err == nil && env.Result != "" {
		return env.Result
	}
	return raw
}

type AnthropicClient struct {
	APIKey string
	Model  string
}

func (c AnthropicClient) Preflight(_ context.Context) error {
	if c.APIKey == "" {
		return errors.New("ANTHROPIC_API_KEY is not set")
	}
	return nil
}

func (c AnthropicClient) CompleteExecutor(ctx context.Context, nextGoal string, obs protocol.Observation) (protocol.Action, Usage, error) {
	reqBody := anthropicRequest{
		Model:     c.Model,
		System:    executorSystem(),
		MaxTokens: 256,
		Tools: []anthropicTool{{
			Name:        "emit",
			Description: "Emit structured JSON output.",
			InputSchema: json.RawMessage(executorSchemaJSON),
		}},
		ToolChoice: map[string]string{"type": "tool", "name": "emit"},
		Messages: []anthropicMessage{{
			Role:    "user",
			Content: executorUser(nextGoal, obs),
		}},
	}
	raw, err := json.Marshal(reqBody)
	if err != nil {
		return protocol.Action{}, Usage{}, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "https://api.anthropic.com/v1/messages", bytes.NewReader(raw))
	if err != nil {
		return protocol.Action{}, Usage{}, err
	}
	req.Header.Set("content-type", "application/json")
	req.Header.Set("x-api-key", c.APIKey)
	req.Header.Set("anthropic-version", "2023-06-01")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return protocol.Action{}, Usage{}, err
	}
	defer resp.Body.Close()
	var out anthropicResponse
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return protocol.Action{}, Usage{}, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return protocol.Action{}, Usage{}, fmt.Errorf("anthropic API returned %s: %s", resp.Status, out.Error.Message)
	}
	for _, block := range out.Content {
		if block.Type == "tool_use" && block.Name == "emit" {
			var env envelope
			if err := json.Unmarshal(block.Input, &env); err != nil {
				return protocol.Action{}, Usage{}, err
			}
			fillDefaults(&env.ActionPayload)
			return env.ActionPayload, Usage{
				Model:        c.Model,
				InputTokens:  out.Usage.InputTokens,
				OutputTokens: out.Usage.OutputTokens,
			}, nil
		}
	}
	return protocol.Action{}, Usage{}, errors.New("model did not emit structured output")
}

func (c AnthropicClient) CompletePlanner(ctx context.Context, goal string, obs protocol.Observation) (protocol.PlannerDecision, Usage, error) {
	reqBody := anthropicRequest{
		Model:     c.Model,
		System:    plannerSystem(),
		MaxTokens: 512,
		Tools: []anthropicTool{{
			Name:        "emit",
			Description: "Emit structured JSON output.",
			InputSchema: json.RawMessage(plannerSchemaJSON),
		}},
		ToolChoice: map[string]string{"type": "tool", "name": "emit"},
		Messages: []anthropicMessage{{
			Role:    "user",
			Content: plannerUser(goal, obs),
		}},
	}
	raw, err := json.Marshal(reqBody)
	if err != nil {
		return protocol.PlannerDecision{}, Usage{}, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "https://api.anthropic.com/v1/messages", bytes.NewReader(raw))
	if err != nil {
		return protocol.PlannerDecision{}, Usage{}, err
	}
	req.Header.Set("content-type", "application/json")
	req.Header.Set("x-api-key", c.APIKey)
	req.Header.Set("anthropic-version", "2023-06-01")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return protocol.PlannerDecision{}, Usage{}, err
	}
	defer resp.Body.Close()
	var out anthropicResponse
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return protocol.PlannerDecision{}, Usage{}, err
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return protocol.PlannerDecision{}, Usage{}, fmt.Errorf("anthropic API returned %s: %s", resp.Status, out.Error.Message)
	}
	for _, block := range out.Content {
		if block.Type == "tool_use" && block.Name == "emit" {
			var decision protocol.PlannerDecision
			if err := json.Unmarshal(block.Input, &decision); err != nil {
				return protocol.PlannerDecision{}, Usage{}, err
			}
			return decision, Usage{
				Model:        c.Model,
				InputTokens:  out.Usage.InputTokens,
				OutputTokens: out.Usage.OutputTokens,
			}, nil
		}
	}
	return protocol.PlannerDecision{}, Usage{}, errors.New("model did not emit structured output")
}

type anthropicRequest struct {
	Model      string             `json:"model"`
	System     string             `json:"system"`
	MaxTokens  int                `json:"max_tokens"`
	Tools      []anthropicTool    `json:"tools"`
	ToolChoice map[string]string  `json:"tool_choice"`
	Messages   []anthropicMessage `json:"messages"`
}

type anthropicTool struct {
	Name        string          `json:"name"`
	Description string          `json:"description"`
	InputSchema json.RawMessage `json:"input_schema"`
}

type anthropicMessage struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

type anthropicResponse struct {
	Content []struct {
		Type  string          `json:"type"`
		Name  string          `json:"name"`
		Input json.RawMessage `json:"input"`
	} `json:"content"`
	Usage struct {
		InputTokens  int `json:"input_tokens"`
		OutputTokens int `json:"output_tokens"`
	} `json:"usage"`
	Error struct {
		Message string `json:"message"`
	} `json:"error"`
}
