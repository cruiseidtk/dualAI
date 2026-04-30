package tools

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

const maxReadBytes = 8 * 1024

type FilesystemTool struct {
	Workdir string
}

func (t FilesystemTool) Execute(_ context.Context, action protocol.Action) protocol.ActionResult {
	switch action.Action {
	case "read_file":
		return t.read(action)
	case "write_file":
		return t.write(action)
	case "edit_file":
		return t.edit(action)
	case "list_dir":
		return t.list(action)
	default:
		return Fail(action.Action, fmt.Sprintf("FilesystemTool cannot execute %q", action.Action))
	}
}

func (t FilesystemTool) read(action protocol.Action) protocol.ActionResult {
	target, err := resolveInJail(t.Workdir, action.Path)
	if err != nil {
		return Fail("read_file", err.Error())
	}
	info, err := os.Stat(target)
	if err != nil {
		return Fail("read_file", "file not found")
	}
	if info.IsDir() {
		return Fail("read_file", "not a regular file")
	}
	data, err := os.ReadFile(target)
	if err != nil {
		return Fail("read_file", err.Error())
	}
	if !utf8.Valid(data) {
		return Fail("read_file", "file is not valid UTF-8 (binary?)")
	}
	lines := strings.SplitAfter(string(data), "\n")
	if action.Offset > 0 && action.Offset < len(lines) {
		lines = lines[action.Offset:]
	} else if action.Offset >= len(lines) {
		lines = nil
	}
	if action.Limit != nil && *action.Limit < len(lines) {
		lines = lines[:*action.Limit]
	}
	text := strings.Join(lines, "")
	text, truncated := truncateString(text, maxReadBytes, "\n[…truncated…]")
	return protocol.ActionResult{OK: true, Action: "read_file", Text: &text, Truncated: truncated}
}

func (t FilesystemTool) write(action protocol.Action) protocol.ActionResult {
	target, err := resolveInJail(t.Workdir, action.Path)
	if err != nil {
		return Fail("write_file", err.Error())
	}
	if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
		return Fail("write_file", err.Error())
	}
	if err := os.WriteFile(target, []byte(action.Content), 0o644); err != nil {
		return Fail("write_file", err.Error())
	}
	text := fmt.Sprintf("wrote %d chars to %s", len(action.Content), target)
	return protocol.ActionResult{OK: true, Action: "write_file", Text: &text}
}

func (t FilesystemTool) edit(action protocol.Action) protocol.ActionResult {
	target, err := resolveInJail(t.Workdir, action.Path)
	if err != nil {
		return Fail("edit_file", err.Error())
	}
	data, err := os.ReadFile(target)
	if err != nil {
		return Fail("edit_file", "file not found")
	}
	if !utf8.Valid(data) {
		return Fail("edit_file", "file is not valid UTF-8 (binary?)")
	}
	content := string(data)
	count := strings.Count(content, action.OldString)
	if count == 0 {
		return Fail("edit_file", "old_string not found in file")
	}
	if count > 1 && !action.ReplaceAll {
		return Fail("edit_file", fmt.Sprintf("old_string is not unique (%d matches)", count))
	}
	limit := 1
	if action.ReplaceAll {
		limit = -1
	}
	updated := strings.Replace(content, action.OldString, action.NewString, limit)
	if err := os.WriteFile(target, []byte(updated), 0o644); err != nil {
		return Fail("edit_file", err.Error())
	}
	replaced := count
	if !action.ReplaceAll {
		replaced = 1
	}
	text := fmt.Sprintf("replaced %dx in %s", replaced, target)
	return protocol.ActionResult{OK: true, Action: "edit_file", Text: &text}
}

func (t FilesystemTool) list(action protocol.Action) protocol.ActionResult {
	target, err := resolveInJail(t.Workdir, action.Path)
	if err != nil {
		return Fail("list_dir", err.Error())
	}
	entries, err := os.ReadDir(target)
	if err != nil {
		return Fail("list_dir", "path not found")
	}
	sort.Slice(entries, func(i, j int) bool {
		if entries[i].IsDir() != entries[j].IsDir() {
			return entries[i].IsDir()
		}
		return entries[i].Name() < entries[j].Name()
	})
	lines := make([]string, 0, len(entries))
	for _, entry := range entries {
		name := entry.Name()
		if entry.IsDir() {
			name += "/"
		}
		lines = append(lines, name)
	}
	text := strings.Join(lines, "\n")
	text, truncated := truncateString(text, maxReadBytes, "\n[…truncated…]")
	return protocol.ActionResult{OK: true, Action: "list_dir", Text: &text, Truncated: truncated}
}
