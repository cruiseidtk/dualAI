package llm

import "testing"

func TestExtractJSONBlock(t *testing.T) {
	got, err := extractJSONBlock("prefix {\"a\":{\"b\":1}} suffix")
	if err != nil {
		t.Fatal(err)
	}
	if got != `{"a":{"b":1}}` {
		t.Fatalf("got %s", got)
	}
}

func TestParseActionJSON(t *testing.T) {
	action, err := parseActionJSON(`{"action_payload":{"action":"bash","command":"ls"}}`)
	if err != nil {
		t.Fatal(err)
	}
	if action.Action != "bash" || action.TimeoutSec != 30 {
		t.Fatalf("bad action: %+v", action)
	}
}
