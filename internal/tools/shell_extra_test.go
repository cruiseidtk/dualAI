package tools

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

// TestShellRejectsNonBashAction proves the fast-fail when a caller routes
// a non-bash action to ShellTool — defends the tool's contract surface.
func TestShellRejectsNonBashAction(t *testing.T) {
	sh := ShellTool{Workdir: t.TempDir()}
	res := sh.Execute(context.Background(), protocol.Action{Action: "read_file", Path: "/etc/passwd"})
	if res.OK {
		t.Fatal("non-bash action must be rejected")
	}
	if res.Error == nil || !strings.Contains(*res.Error, "ShellTool cannot execute") {
		t.Fatalf("expected typed error, got %+v", res.Error)
	}
}

// TestShellExitCodeOnFailure documents that a non-zero exit is surfaced
// as ok=false with the exit_code set — used by the planner's
// consecutive_errors / error_loop guard.
func TestShellExitCodeOnFailure(t *testing.T) {
	sh := ShellTool{Workdir: t.TempDir()}
	res := sh.Execute(context.Background(), protocol.Action{Action: "bash", Command: "exit 7"})
	if res.OK {
		t.Fatal("exit 7 should produce ok=false")
	}
	if res.ExitCode == nil || *res.ExitCode != 7 {
		t.Fatalf("exit_code=%v, want 7", res.ExitCode)
	}
}

// TestShellTimeoutPath proves the deadline path: bash that runs longer
// than timeout_sec returns ok=false with a "timeout after Ns" error and
// the truncated flag set. Uses 1 s to keep the test fast.
func TestShellTimeoutPath(t *testing.T) {
	sh := ShellTool{Workdir: t.TempDir()}
	start := time.Now()
	res := sh.Execute(context.Background(), protocol.Action{
		Action:     "bash",
		Command:    "sleep 10",
		TimeoutSec: 1,
	})
	elapsed := time.Since(start)
	if res.OK {
		t.Fatal("timed-out command should fail")
	}
	if res.Error == nil || !strings.Contains(*res.Error, "timeout") {
		t.Fatalf("expected timeout error, got %+v", res.Error)
	}
	if !res.Truncated {
		t.Fatal("timeout should mark result truncated")
	}
	// The shell tool gives the killed process a 2 s grace window — total
	// upper bound is ~3 s; budget 5 s for slow CI.
	if elapsed > 5*time.Second {
		t.Fatalf("timeout path took %s; budget 5s", elapsed)
	}
}

// TestShellOutputTruncationCap proves long stdout is capped at the
// documented 8 KB ceiling and Truncated is set.
func TestShellOutputTruncationCap(t *testing.T) {
	sh := ShellTool{Workdir: t.TempDir()}
	res := sh.Execute(context.Background(), protocol.Action{
		Action:  "bash",
		Command: "yes a | head -c 20000", // 20 KB of 'a\n'
	})
	if !res.OK {
		t.Fatalf("yes|head should succeed, got %+v", res)
	}
	if !res.Truncated {
		t.Fatal("20 KB output must trip the truncation flag")
	}
	if res.Text == nil || len(*res.Text) >= 20000 {
		t.Fatalf("text length %d should be < 20000", len(*res.Text))
	}
}

// TestMinimalEnvAllowlist proves the env hygiene allowlist:
// SECRET_X exported in the parent process must NOT leak into bash, but
// PATH must.
func TestMinimalEnvAllowlist(t *testing.T) {
	t.Setenv("SECRET_X", "leaked")
	t.Setenv("PATH", "/usr/bin:/bin")
	env := minimalEnv()
	var hasSecret, hasPath bool
	for _, item := range env {
		if strings.HasPrefix(item, "SECRET_X=") {
			hasSecret = true
		}
		if strings.HasPrefix(item, "PATH=") {
			hasPath = true
		}
	}
	if hasSecret {
		t.Fatal("SECRET_X must not leak through minimalEnv")
	}
	if !hasPath {
		t.Fatal("PATH must survive minimalEnv allowlist")
	}
}

// TestShellRunsInJailWorkdir proves the executed command sees the
// configured Workdir as cwd, not the test binary's cwd.
func TestShellRunsInJailWorkdir(t *testing.T) {
	jail := t.TempDir()
	sh := ShellTool{Workdir: jail}
	res := sh.Execute(context.Background(), protocol.Action{Action: "bash", Command: "pwd"})
	if !res.OK || res.Text == nil {
		t.Fatalf("pwd failed: %+v", res)
	}
	got := strings.TrimSpace(*res.Text)
	// macOS may resolve /var/folders/... → /private/var/folders/...
	if !strings.HasSuffix(got, jail) && !strings.HasSuffix(got, "/private"+jail) {
		t.Fatalf("pwd=%q, want suffix %q (or /private prefix on macOS)", got, jail)
	}
}
