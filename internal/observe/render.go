package observe

import (
	"fmt"
	"strings"
)

const (
	dim     = "\033[2m"
	reset   = "\033[0m"
	cyan    = "\033[36m"
	yellow  = "\033[33m"
	green   = "\033[32m"
	red     = "\033[31m"
	magenta = "\033[35m"
)

func Render(event map[string]any) string {
	switch stringValue(event["type"]) {
	case "planner":
		return fmt.Sprintf("%s[step %s]%s %splanner%s  %s", cyan, step(event), reset, magenta, reset, stringValue(event["next_goal"]))
	case "executor":
		action := mapValue(event["action"])
		return fmt.Sprintf("%s[step %s]%s %sexecutor%s  %s", cyan, step(event), reset, yellow, reset, formatAction(action))
	case "action_result":
		return renderActionResult(event)
	case "executor_recv_start":
		return fmt.Sprintf("%s[step 0]%s %sstart%s  %s", cyan, reset, yellow, reset, stringValue(event["goal"]))
	case "executor_recv_goal":
		return fmt.Sprintf("%s[step %s]%s %srecv next_goal%s  %s", cyan, step(event), reset, yellow, reset, stringValue(event["next_goal"]))
	case "executor_recv_end":
		status := stringValue(event["status"])
		if status == "" {
			status = stringValue(event["reason"])
		}
		if status != "" {
			status = "  " + dim + "(" + status + ")" + reset
		}
		return fmt.Sprintf("%s[step %s]%s %send%s%s", cyan, step(event), reset, yellow, reset, status)
	case "executor_fault":
		return fmt.Sprintf("%s[step %s]%s %sexecutor fault%s  %s", cyan, step(event), reset, red, reset, stringValue(event["error"]))
	case "approval_request":
		action := mapValue(event["action"])
		return fmt.Sprintf("%s[step %s]%s %sapproval%s  %s: %s", cyan, step(event), reset, magenta, reset, stringValue(action["action"]), stringValue(event["reason"]))
	case "approval_decision":
		if boolValue(event["approved"]) {
			return fmt.Sprintf("%s[step %s]%s %sapproval approved%s", cyan, step(event), reset, green, reset)
		}
		reason := stringValue(event["reason"])
		if reason != "" {
			reason = "  " + dim + "(" + reason + ")" + reset
		}
		return fmt.Sprintf("%s[step %s]%s %sapproval denied%s%s", cyan, step(event), reset, red, reset, reason)
	case "done":
		return fmt.Sprintf("%s══ done%s", green, reset)
	case "aborted":
		return fmt.Sprintf("%s══ aborted: %s%s", red, stringValue(event["reason"]), reset)
	default:
		return ""
	}
}

func renderActionResult(event map[string]any) string {
	head := fmt.Sprintf("%s[step %s]%s", cyan, step(event), reset)
	text := strings.TrimRight(stringValue(event["text"]), "\n")
	if boolValue(event["ok"]) {
		if text == "" {
			return head + " " + dim + "   -> ok" + reset
		}
		return head + " " + dim + "   -> ok" + reset + "\n" + indent(text)
	}
	body := head + " " + red + "   -> fail" + reset + "  " + stringValue(event["error"])
	if text != "" {
		body += "\n" + indent(text)
	}
	return body
}

func formatAction(action map[string]any) string {
	name := stringValue(action["action"])
	if name == "" {
		return "?"
	}
	parts := []string{name}
	for key, value := range action {
		if key == "action" {
			continue
		}
		parts = append(parts, fmt.Sprintf("%s=%v", key, value))
	}
	return strings.Join(parts, " ")
}

func indent(text string) string {
	lines := strings.Split(text, "\n")
	for i, line := range lines {
		lines[i] = "    " + line
	}
	return strings.Join(lines, "\n")
}

func step(event map[string]any) string {
	if value, ok := event["step"]; ok {
		return fmt.Sprint(value)
	}
	return "?"
}

func stringValue(value any) string {
	if value == nil {
		return ""
	}
	if s, ok := value.(string); ok {
		return s
	}
	return fmt.Sprint(value)
}

func boolValue(value any) bool {
	if b, ok := value.(bool); ok {
		return b
	}
	return false
}

func mapValue(value any) map[string]any {
	if m, ok := value.(map[string]any); ok {
		return m
	}
	return map[string]any{}
}
