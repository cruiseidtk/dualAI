package llm

import (
	"errors"
	"strings"
)

func estimateTokens(text string) int {
	n := len(text) / 4
	if n < 1 {
		return 1
	}
	return n
}

func extractJSONBlock(text string) (string, error) {
	text = strings.TrimSpace(text)
	if text == "" {
		return "", errors.New("empty response")
	}
	if fenced, ok := extractFence(text); ok {
		return fenced, nil
	}
	start := strings.IndexByte(text, '{')
	if start == -1 {
		return "", errors.New("no '{' found in response")
	}
	depth := 0
	inString := false
	escape := false
	for i := start; i < len(text); i++ {
		ch := text[i]
		if escape {
			escape = false
			continue
		}
		if ch == '\\' && inString {
			escape = true
			continue
		}
		if ch == '"' {
			inString = !inString
			continue
		}
		if inString {
			continue
		}
		switch ch {
		case '{':
			depth++
		case '}':
			depth--
			if depth == 0 {
				return text[start : i+1], nil
			}
		}
	}
	return "", errors.New("unbalanced braces in JSON candidate")
}

func extractFence(text string) (string, bool) {
	start := strings.Index(text, "```")
	if start == -1 {
		return "", false
	}
	after := text[start+3:]
	if strings.HasPrefix(after, "json") {
		after = after[4:]
	}
	after = strings.TrimLeft(after, " \t\r\n")
	end := strings.Index(after, "```")
	if end == -1 {
		return "", false
	}
	return strings.TrimSpace(after[:end]), true
}

const executorSchemaJSON = `{
  "type": "object",
  "properties": {
    "action_payload": {
      "type": "object",
      "properties": {
        "action": {"type": "string"},
        "url": {"type": "string"},
        "index": {"type": "integer"},
        "text": {"type": "string"},
        "press_enter": {"type": "boolean"},
        "for": {"type": "string"},
        "value": {"type": "string"},
        "timeout_ms": {"type": "integer"},
        "direction": {"type": "string"},
        "amount": {"type": "integer"},
        "attr": {"type": "string"},
        "command": {"type": "string"},
        "timeout_sec": {"type": "integer"},
        "path": {"type": "string"},
        "offset": {"type": "integer"},
        "limit": {"type": "integer"},
        "content": {"type": "string"},
        "old_string": {"type": "string"},
        "new_string": {"type": "string"},
        "replace_all": {"type": "boolean"},
        "reason": {"type": "string"}
      },
      "required": ["action"]
    }
  },
  "required": ["action_payload"]
}`

const plannerSchemaJSON = `{
  "type": "object",
  "properties": {
    "thought": {"type": "string"},
    "next_goal": {"type": "string", "description": "Required. Non-empty natural-language step for the Executor when done=false. Use empty string when done=true."},
    "done": {"type": "boolean"},
    "result": {
      "type": "object",
      "properties": {
        "issue_url": {"type": "string"},
        "summary": {"type": "string"},
        "artifact": {"type": "string"}
      }
    }
  },
  "required": ["thought", "next_goal", "done"]
}`
