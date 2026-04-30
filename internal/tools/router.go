package tools

import (
	"context"
	"fmt"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

type Router struct {
	Shell   ShellTool
	FS      FilesystemTool
	Browser BrowserTool
}

func NewRouter(workdir string) Router {
	return Router{
		Shell:   ShellTool{Workdir: workdir},
		FS:      FilesystemTool{Workdir: workdir},
		Browser: NoopBrowser{},
	}
}

func NewRouterWithBrowser(workdir string, browser BrowserTool) Router {
	return Router{
		Shell:   ShellTool{Workdir: workdir},
		FS:      FilesystemTool{Workdir: workdir},
		Browser: browser,
	}
}

func (r Router) Execute(ctx context.Context, action protocol.Action) protocol.ActionResult {
	switch action.Action {
	case "noop":
		return protocol.ActionResult{OK: true, Action: "noop"}
	case "bash":
		return r.Shell.Execute(ctx, action)
	case "read_file", "write_file", "edit_file", "list_dir":
		return r.FS.Execute(ctx, action)
	case "goto", "click", "type", "wait", "scroll", "extract":
		return r.Browser.Execute(ctx, action)
	default:
		return Fail(action.Action, fmt.Sprintf("no tool registered for action %q", action.Action))
	}
}

func (r Router) Observe(step int) protocol.Observation {
	return r.Browser.Observe(step)
}

func (r Router) SetStartURL(url *string) {
	if configurable, ok := r.Browser.(interface{ SetStartURL(*string) }); ok {
		configurable.SetStartURL(url)
	}
}

func (r Router) Close() {
	if closer, ok := r.Browser.(interface{ Close() }); ok {
		closer.Close()
	}
}

type BrowserTool interface {
	Execute(context.Context, protocol.Action) protocol.ActionResult
	Observe(step int) protocol.Observation
}

type NoopBrowser struct{}

func (NoopBrowser) Execute(_ context.Context, action protocol.Action) protocol.ActionResult {
	return Fail(action.Action, "Go browser tool is not implemented")
}

func (NoopBrowser) Observe(step int) protocol.Observation {
	return protocol.EmptyObservation(step)
}

func Fail(action, message string) protocol.ActionResult {
	return protocol.ActionResult{OK: false, Action: action, Error: &message}
}

func intPtr(v int) *int       { return &v }
func strPtr(v string) *string { return &v }

func truncateBytes(raw []byte, max int) (string, bool) {
	if len(raw) <= max {
		return string(raw), false
	}
	remaining := len(raw) - max
	return string(raw[:max]) + fmt.Sprintf("\n[…truncated %d bytes…]", remaining), true
}

func truncateString(text string, max int, marker string) (string, bool) {
	if len([]byte(text)) <= max {
		return text, false
	}
	budget := max - len([]byte(marker))
	if budget < 0 {
		budget = max
		marker = ""
	}
	raw := []byte(text)
	return string(raw[:budget]) + marker, true
}

func MakeToolOutput(result protocol.ActionResult) protocol.ToolOutput {
	text := ""
	if result.Text != nil {
		text = *result.Text
	}
	truncated := result.Truncated
	text, trimmed := truncateString(text, 2048, "\n[…trimmed for planner…]")
	if trimmed {
		truncated = true
	}
	return protocol.ToolOutput{
		Action:    result.Action,
		OK:        result.OK,
		Text:      text,
		Error:     result.Error,
		Truncated: truncated,
	}
}
