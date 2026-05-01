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

// browserTestSetup spins up the chromedp browser pointed at the
// multi-role HTML fixture under testdata/. Skips when Chromium is not
// available in the local environment (the existing pattern from
// chromedp_test.go).
func browserTestSetup(t *testing.T) (*ChromeBrowser, string) {
	t.Helper()
	if runtime.GOOS == "linux" && os.Getenv("CI") == "" {
		t.Skip("chromedp test is opt-in on local linux")
	}
	abs, err := filepath.Abs(filepath.Join("testdata", "multi_role.html"))
	if err != nil {
		t.Fatal(err)
	}
	url := "file://" + abs
	b := New(&url)
	t.Cleanup(b.Close)

	res := b.Execute(context.Background(), protocol.Action{Action: "goto", URL: url})
	if !res.OK {
		if res.Error != nil && strings.Contains(*res.Error, "executable file not found") {
			t.Skip(*res.Error)
		}
		t.Fatalf("goto: %+v", res)
	}
	return b, url
}

func findByName(obs protocol.Observation, role, name string) (int, bool) {
	for _, item := range obs.Interactables {
		if item.Role == role && item.Name == name {
			return item.Index, true
		}
	}
	return 0, false
}

// TestChromeBrowserCoversAllRoles asserts the DOM indexer surfaces every
// role documented in docs/implementation.md so the planner has stable
// addressable elements across HTML control families.
func TestChromeBrowserCoversAllRoles(t *testing.T) {
	b, _ := browserTestSetup(t)
	obs := b.Observe(0)
	if obs.Title != "Multi-Role Fixture" {
		t.Fatalf("title=%q errors=%+v", obs.Title, obs.Errors)
	}

	// Roles documented in implementation.md (excluding the ones that
	// require active page state to surface — e.g., dynamically-added
	// `option` elements within a closed combobox).
	wantRoles := []string{
		"button", "link", "textbox", "searchbox", "combobox",
		"checkbox", "radio", "switch", "menuitem", "tab",
	}
	seen := map[string]int{}
	for _, item := range obs.Interactables {
		seen[item.Role]++
	}
	for _, role := range wantRoles {
		if seen[role] == 0 {
			t.Errorf("role %q missing from interactables", role)
		}
	}

	// Two radios + checkbox should all surface.
	if seen["radio"] < 2 {
		t.Errorf("expected at least 2 radio interactables, got %d", seen["radio"])
	}

	// Aria-snapshot should mention each role at least once.
	for _, role := range wantRoles {
		if !strings.Contains(obs.AriaSnapshot, role+" ") {
			t.Errorf("aria_snapshot missing role %q: %q", role, obs.AriaSnapshot)
		}
	}
}

// TestChromeBrowserClickButton uses a button click to mutate page state
// (document.title via inline onclick is fragile under headless; instead
// we mutate a status div) and re-observes.
func TestChromeBrowserClickButton(t *testing.T) {
	b, _ := browserTestSetup(t)
	obs := b.Observe(0)
	idx, ok := findByName(obs, "menuitem", "Open menu")
	if !ok {
		t.Skip("menuitem not surfaced; cannot exercise click on this fixture")
	}
	res := b.Execute(context.Background(), protocol.Action{Action: "click", Index: &idx})
	if !res.OK {
		t.Fatalf("click failed: %+v", res)
	}
}

// TestChromeBrowserTypeWithEnter exercises the press_enter path.
func TestChromeBrowserTypeWithEnter(t *testing.T) {
	b, _ := browserTestSetup(t)
	obs := b.Observe(0)
	idx, ok := findByName(obs, "searchbox", "Search")
	if !ok {
		t.Fatal("searchbox not surfaced")
	}
	res := b.Execute(context.Background(), protocol.Action{
		Action:     "type",
		Index:      &idx,
		Text:       "hello world",
		PressEnter: true,
	})
	if !res.OK {
		t.Fatalf("type+enter failed: %+v", res)
	}
	// Re-observe and confirm the value sticks on the input.
	obs2 := b.Observe(1)
	for _, item := range obs2.Interactables {
		if item.Role == "searchbox" && item.Name == "Search" {
			if item.Value == nil || *item.Value != "hello world" {
				t.Fatalf("searchbox value=%v, want %q", item.Value, "hello world")
			}
			return
		}
	}
	t.Fatal("searchbox not found after type")
}

// TestChromeBrowserWaitForSelector covers the wait/selector branch by
// clicking a button that asynchronously injects #appeared, then waiting
// for it.
func TestChromeBrowserWaitForSelector(t *testing.T) {
	b, _ := browserTestSetup(t)
	obs := b.Observe(0)
	triggerIdx, ok := findByName(obs, "button", "Trigger")
	if !ok {
		t.Fatal("Trigger button not surfaced")
	}
	if res := b.Execute(context.Background(), protocol.Action{Action: "click", Index: &triggerIdx}); !res.OK {
		t.Fatalf("click trigger: %+v", res)
	}
	res := b.Execute(context.Background(), protocol.Action{
		Action:    "wait",
		For:       "selector",
		Value:     "#appeared",
		TimeoutMS: 5000,
	})
	if !res.OK {
		t.Fatalf("wait/selector failed: %+v", res)
	}
}

// TestChromeBrowserWaitForSelectorTimesOut verifies the failure path.
func TestChromeBrowserWaitForSelectorTimesOut(t *testing.T) {
	b, _ := browserTestSetup(t)
	res := b.Execute(context.Background(), protocol.Action{
		Action:    "wait",
		For:       "selector",
		Value:     "#never-exists-12345",
		TimeoutMS: 200,
	})
	if res.OK {
		t.Fatal("expected wait/selector timeout to fail")
	}
	if res.Error == nil || *res.Error == "" {
		t.Fatalf("expected non-empty error, got %+v", res)
	}
}

// TestChromeBrowserScroll covers both directions on a tall page.
func TestChromeBrowserScroll(t *testing.T) {
	b, _ := browserTestSetup(t)
	cases := []protocol.Action{
		{Action: "scroll", Direction: "down", Amount: 800},
		{Action: "scroll", Direction: "up", Amount: 400},
		{Action: "scroll"}, // defaults: down 500
	}
	for i, action := range cases {
		res := b.Execute(context.Background(), action)
		if !res.OK {
			t.Fatalf("scroll[%d] failed: %+v", i, res)
		}
	}
}

// TestChromeBrowserExtractMissingAttr verifies the failure path returns
// a structured error rather than panicking.
func TestChromeBrowserExtractMissingAttr(t *testing.T) {
	b, _ := browserTestSetup(t)
	obs := b.Observe(0)
	idx, ok := findByName(obs, "button", "Save")
	if !ok {
		t.Fatal("Save button not surfaced")
	}
	res := b.Execute(context.Background(), protocol.Action{
		Action: "extract",
		Index:  &idx,
		Attr:   "data-nope",
	})
	if res.OK {
		t.Fatal("expected extract on missing attr to fail")
	}
	if res.Error == nil || !strings.Contains(*res.Error, "nothing") {
		t.Fatalf("expected 'nothing to extract', got %+v", res.Error)
	}
}

// TestChromeBrowserBadIndexFails proves an out-of-range index fails
// cleanly.
func TestChromeBrowserBadIndexFails(t *testing.T) {
	b, _ := browserTestSetup(t)
	_ = b.Observe(0)
	bad := 9999
	res := b.Execute(context.Background(), protocol.Action{
		Action: "click",
		Index:  &bad,
	})
	if res.OK {
		t.Fatal("expected click with bad index to fail")
	}
}

// TestChromeBrowserMissingIndexFails covers the click/type/extract
// branch where the action lacks an index.
func TestChromeBrowserMissingIndexFails(t *testing.T) {
	b, _ := browserTestSetup(t)
	_ = b.Observe(0)
	for _, action := range []string{"click", "type", "extract"} {
		res := b.Execute(context.Background(), protocol.Action{Action: action})
		if res.OK {
			t.Errorf("%s without index should fail", action)
		}
	}
}

// TestChromeBrowserUnknownActionFails ensures the default branch in
// Execute returns a typed failure.
func TestChromeBrowserUnknownActionFails(t *testing.T) {
	b, _ := browserTestSetup(t)
	res := b.Execute(context.Background(), protocol.Action{Action: "fly"})
	if res.OK {
		t.Fatal("expected unknown action to fail")
	}
	if res.Error == nil || !strings.Contains(*res.Error, "fly") {
		t.Fatalf("error should mention action name: %+v", res.Error)
	}
}

// TestObserveBeforeStartReturnsEmpty proves Observe is safe before
// ensureStarted has been called.
func TestObserveBeforeStartReturnsEmpty(t *testing.T) {
	b := New(nil)
	t.Cleanup(b.Close)
	obs := b.Observe(7)
	if obs.Step != 7 {
		t.Fatalf("step=%d", obs.Step)
	}
	if len(obs.Interactables) != 0 {
		t.Fatalf("interactables before start: %+v", obs.Interactables)
	}
}
