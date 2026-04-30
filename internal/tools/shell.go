package tools

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"syscall"
	"time"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

const maxShellOutputBytes = 8 * 1024

type ShellTool struct {
	Workdir string
}

func (t ShellTool) Execute(ctx context.Context, action protocol.Action) protocol.ActionResult {
	if action.Action != "bash" {
		return Fail(action.Action, fmt.Sprintf("ShellTool cannot execute %q", action.Action))
	}
	timeout := action.TimeoutSec
	if timeout <= 0 {
		timeout = 30
	}
	if timeout > 600 {
		timeout = 600
	}
	runCtx, cancel := context.WithTimeout(ctx, time.Duration(timeout)*time.Second)
	defer cancel()

	cmd := exec.CommandContext(runCtx, "bash", "-c", action.Command)
	cmd.Dir = t.Workdir
	cmd.Env = minimalEnv()
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	var out bytes.Buffer
	cmd.Stdout = &out
	cmd.Stderr = &out

	err := cmd.Start()
	if err != nil {
		return Fail("bash", "failed to spawn bash: "+err.Error())
	}
	err = cmd.Wait()
	exitCode := cmd.ProcessState.ExitCode()
	if errors.Is(runCtx.Err(), context.DeadlineExceeded) {
		_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGTERM)
		time.Sleep(2 * time.Second)
		_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		return protocol.ActionResult{
			OK:        false,
			Action:    "bash",
			Error:     strPtr(fmt.Sprintf("timeout after %ds", timeout)),
			ExitCode:  intPtr(exitCode),
			Truncated: true,
		}
	}
	text, truncated := truncateBytes(out.Bytes(), maxShellOutputBytes)
	result := protocol.ActionResult{
		OK:        err == nil,
		Action:    "bash",
		Text:      &text,
		ExitCode:  intPtr(exitCode),
		Truncated: truncated,
	}
	if err != nil {
		result.Error = strPtr(fmt.Sprintf("exit %d", exitCode))
	}
	return result
}

func minimalEnv() []string {
	keep := map[string]bool{
		"PATH": true, "HOME": true, "USER": true, "LOGNAME": true,
		"LANG": true, "LC_ALL": true, "TERM": true, "SHELL": true, "TMPDIR": true,
	}
	env := make([]string, 0, len(keep))
	for _, item := range os.Environ() {
		key, _, _ := stringsCut(item, "=")
		if keep[key] {
			env = append(env, item)
		}
	}
	return env
}

func stringsCut(s, sep string) (string, string, bool) {
	for i := 0; i+len(sep) <= len(s); i++ {
		if s[i:i+len(sep)] == sep {
			return s[:i], s[i+len(sep):], true
		}
	}
	return s, "", false
}
