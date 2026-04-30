package browser

import (
	"context"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

func TestChromeBrowserFileFixture(t *testing.T) {
	if runtime.GOOS == "linux" && os.Getenv("CI") == "" {
		t.Skip("browser fixture test is opt-in on local linux")
	}
	dir := t.TempDir()
	page := filepath.Join(dir, "index.html")
	html := `<!doctype html><html><head><title>Fixture</title></head><body>
<a id="docs" href="https://example.com/docs">Docs</a>
<input id="title" aria-label="Title">
<button id="save" aria-label="Save" onclick="document.title='Saved'">Save</button>
</body></html>`
	if err := os.WriteFile(page, []byte(html), 0o644); err != nil {
		t.Fatal(err)
	}
	url := "file://" + page
	b := New(&url)
	defer b.Close()

	gotoResult := b.Execute(context.Background(), protocol.Action{Action: "goto", URL: url})
	if !gotoResult.OK {
		if gotoResult.Error != nil && strings.Contains(*gotoResult.Error, "executable file not found") {
			t.Skip(*gotoResult.Error)
		}
		t.Fatalf("goto failed: %+v", gotoResult)
	}
	obs := b.Observe(0)
	if obs.Title != "Fixture" {
		t.Fatalf("title=%q errors=%+v", obs.Title, obs.Errors)
	}
	if len(obs.Interactables) < 3 {
		t.Fatalf("interactables=%+v", obs.Interactables)
	}

	var inputIdx, linkIdx int
	for _, item := range obs.Interactables {
		switch item.Name {
		case "Title":
			inputIdx = item.Index
		case "Docs":
			linkIdx = item.Index
		}
	}
	typeResult := b.Execute(context.Background(), protocol.Action{
		Action: "type",
		Index:  &inputIdx,
		Text:   "hello",
	})
	if !typeResult.OK {
		t.Fatalf("type failed: %+v", typeResult)
	}
	extractResult := b.Execute(context.Background(), protocol.Action{
		Action: "extract",
		Index:  &linkIdx,
		Attr:   "href",
	})
	if !extractResult.OK || extractResult.ExtractedValue == nil || *extractResult.ExtractedValue != "https://example.com/docs" {
		t.Fatalf("extract failed: %+v", extractResult)
	}
}
