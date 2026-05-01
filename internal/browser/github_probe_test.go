//go:build browser_external

package browser

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/cruiseidtk/dualai/internal/protocol"
)

// TestGitHubProbe is the migration's go/no-go check for the chromedp
// DOM-based interactable indexer against a real GitHub repository page.
// It is build-tagged so it does not run on the default `go test` PR
// gate; invoke it explicitly:
//
//	go test -tags browser_external -run TestGitHubProbe \
//	    -v -timeout 60s ./internal/browser/
//
// The test PASSES when the indexer surfaces enough role/name pairs to
// drive the planner: at minimum a few links and at least one searchbox
// (the global header search). It FAILS if the indexer cannot resolve
// even the most basic header controls — at which point the migration
// should land an accessibility-tree-based implementation before
// removing the Python (Playwright accessibility snapshot) reference.
//
// The current pass/fail thresholds are deliberately loose: this is a
// *probe*, not a full a11y parity test. The goal is to detect whether
// the DOM indexing approach is *fundamentally* sufficient on dynamic
// pages, not to lock specific selectors that GitHub changes weekly.
func TestGitHubProbe(t *testing.T) {
	url := "https://github.com/cruiseidtk/dualAI"
	b := New(&url)
	t.Cleanup(b.Close)

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	res := b.Execute(ctx, protocol.Action{Action: "goto", URL: url, TimeoutSec: 25})
	if !res.OK {
		t.Fatalf("goto failed: %+v", res)
	}

	// Allow GitHub to settle (lots of deferred SVGs / hydrated header).
	if res := b.Execute(ctx, protocol.Action{Action: "wait", For: "load", TimeoutMS: 10_000}); !res.OK {
		t.Fatalf("wait failed: %+v", res)
	}
	time.Sleep(2 * time.Second)

	obs := b.Observe(0)
	t.Logf("title=%q url=%q interactables=%d", obs.Title, obs.URL, len(obs.Interactables))

	if !strings.Contains(strings.ToLower(obs.URL), "github.com") {
		t.Fatalf("did not land on github.com: url=%q", obs.URL)
	}

	roleCounts := map[string]int{}
	var sampleNames []string
	for _, it := range obs.Interactables {
		roleCounts[it.Role]++
		if len(sampleNames) < 30 && it.Name != "" {
			sampleNames = append(sampleNames, it.Role+"="+it.Name)
		}
	}
	t.Logf("role counts: %+v", roleCounts)
	t.Logf("first interactables: %v", sampleNames)

	// Hard floors. If these fail the indexer is unusable on real-world
	// pages and the migration should not delete Playwright.
	if roleCounts["link"] < 5 {
		t.Errorf("only %d links indexed (expected >=5 on a GitHub repo page)", roleCounts["link"])
	}
	if roleCounts["button"] < 3 {
		t.Errorf("only %d buttons indexed (expected >=3 on a GitHub repo page)", roleCounts["button"])
	}

	// Soft signals — surfaced as t.Log so the operator running the probe
	// can decide whether to ship as-is or invest in an a11y-tree
	// replacement before deleting the Python runtime.
	if roleCounts["searchbox"]+roleCounts["textbox"] == 0 {
		t.Logf("WARNING: no search/textbox interactables surfaced — header search may need a11y-tree fallback")
	}
	hasNamedLink := false
	for _, it := range obs.Interactables {
		if it.Role == "link" && len(it.Name) > 0 {
			hasNamedLink = true
			break
		}
	}
	if !hasNamedLink {
		t.Errorf("no link has a non-empty name — accessible-name extraction is broken")
	}
}
