package protocol

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
)

type Action struct {
	Action     string `json:"action"`
	URL        string `json:"url,omitempty"`
	Index      *int   `json:"index,omitempty"`
	Text       string `json:"text,omitempty"`
	PressEnter bool   `json:"press_enter,omitempty"`
	For        string `json:"for,omitempty"`
	Value      string `json:"value,omitempty"`
	TimeoutMS  int    `json:"timeout_ms,omitempty"`
	Direction  string `json:"direction,omitempty"`
	Amount     int    `json:"amount,omitempty"`
	Attr       string `json:"attr,omitempty"`
	Command    string `json:"command,omitempty"`
	TimeoutSec int    `json:"timeout_sec,omitempty"`
	Path       string `json:"path,omitempty"`
	Offset     int    `json:"offset,omitempty"`
	Limit      *int   `json:"limit,omitempty"`
	Content    string `json:"content,omitempty"`
	OldString  string `json:"old_string,omitempty"`
	NewString  string `json:"new_string,omitempty"`
	ReplaceAll bool   `json:"replace_all,omitempty"`
	Reason     string `json:"reason,omitempty"`
}

type ActionResult struct {
	OK             bool    `json:"ok"`
	Action         string  `json:"action"`
	Error          *string `json:"error,omitempty"`
	ExtractedValue *string `json:"extracted_value,omitempty"`
	Text           *string `json:"text,omitempty"`
	ExitCode       *int    `json:"exit_code,omitempty"`
	Truncated      bool    `json:"truncated"`
}

type ToolOutput struct {
	Action    string  `json:"action"`
	OK        bool    `json:"ok"`
	Text      string  `json:"text"`
	Error     *string `json:"error,omitempty"`
	Truncated bool    `json:"truncated"`
}

type Interactable struct {
	Index int     `json:"index"`
	Role  string  `json:"role"`
	Name  string  `json:"name"`
	Value *string `json:"value,omitempty"`
}

type WtermError struct {
	Type        string `json:"type"`
	Message     string `json:"message"`
	Recoverable bool   `json:"recoverable"`
}

type Observation struct {
	Step             int            `json:"step"`
	URL              string         `json:"url"`
	Title            string         `json:"title"`
	AriaSnapshot     string         `json:"aria_snapshot"`
	Interactables    []Interactable `json:"interactables"`
	LastActionResult *ActionResult  `json:"last_action_result,omitempty"`
	Errors           []WtermError   `json:"errors"`
	ToolOutputs      []ToolOutput   `json:"tool_outputs"`
}

type PlannerResult struct {
	IssueURL string `json:"issue_url,omitempty"`
	Summary  string `json:"summary,omitempty"`
	Artifact string `json:"artifact,omitempty"`
}

type PlannerDecision struct {
	Thought  string         `json:"thought"`
	NextGoal string         `json:"next_goal,omitempty"`
	Done     bool           `json:"done"`
	Result   *PlannerResult `json:"result,omitempty"`
}

type Constraints struct {
	MaxSteps   int     `json:"max_steps"`
	MaxCostUSD float64 `json:"max_cost_usd"`
	TimeoutSec int     `json:"timeout_sec"`
}

type Task struct {
	Goal        string      `json:"goal"`
	StartURL    *string     `json:"start_url,omitempty"`
	Constraints Constraints `json:"constraints"`
}

type RunResult struct {
	Status           string         `json:"status"`
	Reason           string         `json:"reason,omitempty"`
	Result           *PlannerResult `json:"result,omitempty"`
	Steps            int            `json:"steps"`
	CostUSD          float64        `json:"cost_usd"`
	FinalObservation *Observation   `json:"final_observation,omitempty"`
}

func DefaultConstraints() Constraints {
	return Constraints{MaxSteps: 20, MaxCostUSD: 0.50, TimeoutSec: 180}
}

func (t Task) WithDefaults() Task {
	if t.Constraints.MaxSteps == 0 {
		t.Constraints.MaxSteps = 20
	}
	if t.Constraints.MaxCostUSD == 0 {
		t.Constraints.MaxCostUSD = 0.50
	}
	if t.Constraints.TimeoutSec == 0 {
		t.Constraints.TimeoutSec = 180
	}
	return t
}

const maxGoalLength = 4000

// Validate enforces the same shape constraints as the Python pydantic
// schema. Call after WithDefaults so omitted constraint fields take their
// defaults; explicit non-positive values still fail here.
func (t Task) Validate() error {
	if t.Goal == "" {
		return errors.New("goal is required")
	}
	if len(t.Goal) > maxGoalLength {
		return fmt.Errorf("goal must be at most %d characters", maxGoalLength)
	}
	if t.StartURL != nil {
		u := strings.ToLower(*t.StartURL)
		if u == "" {
			return errors.New("start_url must be a non-empty string")
		}
		if !strings.HasPrefix(u, "http://") && !strings.HasPrefix(u, "https://") && !strings.HasPrefix(u, "file://") {
			return errors.New("start_url must start with http://, https://, or file://")
		}
	}
	if t.Constraints.MaxSteps <= 0 {
		return errors.New("constraints.max_steps must be greater than 0")
	}
	if t.Constraints.MaxCostUSD <= 0 {
		return errors.New("constraints.max_cost_usd must be greater than 0")
	}
	if t.Constraints.TimeoutSec <= 0 {
		return errors.New("constraints.timeout_sec must be greater than 0")
	}
	return nil
}

type PlannerMessage interface {
	PlannerType() string
}

type Start struct {
	Type     string  `json:"type"`
	Goal     string  `json:"goal"`
	StartURL *string `json:"start_url,omitempty"`
}

func (Start) PlannerType() string { return "start" }

type NextGoal struct {
	Type     string `json:"type"`
	Step     int    `json:"step"`
	NextGoal string `json:"next_goal"`
}

func (NextGoal) PlannerType() string { return "next_goal" }

type ApprovalDecision struct {
	Type     string `json:"type"`
	Step     int    `json:"step"`
	Approved bool   `json:"approved"`
	Reason   string `json:"reason"`
}

func (ApprovalDecision) PlannerType() string { return "approval_decision" }

type End struct {
	Type   string         `json:"type"`
	Status string         `json:"status"`
	Reason string         `json:"reason,omitempty"`
	Result *PlannerResult `json:"result,omitempty"`
}

func (End) PlannerType() string { return "end" }

type StepReport struct {
	Type              string        `json:"type"`
	Step              int           `json:"step"`
	Observation       Observation   `json:"observation"`
	Action            *Action       `json:"action,omitempty"`
	ActionResult      *ActionResult `json:"action_result,omitempty"`
	ExecutorTokensIn  *int          `json:"executor_tokens_in,omitempty"`
	ExecutorTokensOut *int          `json:"executor_tokens_out,omitempty"`
	ExecutorModel     *string       `json:"executor_model,omitempty"`
}

type ApprovalRequest struct {
	Type   string `json:"type"`
	Step   int    `json:"step"`
	Action Action `json:"action"`
	Reason string `json:"reason"`
}

type ExecutorFault struct {
	Type  string `json:"type"`
	Step  int    `json:"step"`
	Error string `json:"error"`
}

func DecodePlannerMessage(raw []byte) (PlannerMessage, error) {
	var head struct {
		Type string `json:"type"`
	}
	if err := json.Unmarshal(raw, &head); err != nil {
		return nil, err
	}
	switch head.Type {
	case "start":
		var msg Start
		return msg, json.Unmarshal(raw, &msg)
	case "next_goal":
		var msg NextGoal
		return msg, json.Unmarshal(raw, &msg)
	case "approval_decision":
		var msg ApprovalDecision
		return msg, json.Unmarshal(raw, &msg)
	case "end":
		var msg End
		return msg, json.Unmarshal(raw, &msg)
	default:
		return nil, fmt.Errorf("unknown planner message type %q", head.Type)
	}
}

func EmptyObservation(step int) Observation {
	return Observation{
		Step:          step,
		URL:           "",
		Title:         "(browser not yet started)",
		AriaSnapshot:  "",
		Interactables: []Interactable{},
		Errors:        []WtermError{},
		ToolOutputs:   []ToolOutput{},
	}
}

func NewStepReport(step int, obs Observation) StepReport {
	return StepReport{Type: "step_report", Step: step, Observation: obs}
}

func NewApprovalRequest(step int, action Action, reason string) ApprovalRequest {
	return ApprovalRequest{Type: "approval_request", Step: step, Action: action, Reason: reason}
}

func NewExecutorFault(step int, err error) ExecutorFault {
	return ExecutorFault{Type: "executor_fault", Step: step, Error: err.Error()}
}
