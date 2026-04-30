package tools

import (
	"context"
	"strings"
	"testing"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

func TestShellEcho(t *testing.T) {
	sh := ShellTool{Workdir: t.TempDir()}
	result := sh.Execute(context.Background(), protocol.Action{
		Action:  "bash",
		Command: "printf hello",
	})
	if !result.OK || result.Text == nil || !strings.Contains(*result.Text, "hello") {
		t.Fatalf("bad shell result: %+v", result)
	}
}
