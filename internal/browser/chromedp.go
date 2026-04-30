package browser

import (
	"context"
	"fmt"
	"os"
	"strings"
	"time"

	"github.com/chromedp/chromedp"
	"github.com/cruiseidtk/dualai/internal/protocol"
	"github.com/cruiseidtk/dualai/internal/tools"
)

type ChromeBrowser struct {
	startURL      *string
	headless      bool
	allocCancel   context.CancelFunc
	browserCancel context.CancelFunc
	ctx           context.Context
	nodes         []domNode
}

type domNode struct {
	Role     string `json:"role"`
	Name     string `json:"name"`
	Value    string `json:"value"`
	Selector string `json:"selector"`
}

func New(startURL *string) *ChromeBrowser {
	return &ChromeBrowser{startURL: startURL, headless: os.Getenv("DUALAI_HEADLESS") != "0"}
}

func (b *ChromeBrowser) SetStartURL(url *string) {
	b.startURL = url
}

func (b *ChromeBrowser) Execute(ctx context.Context, action protocol.Action) protocol.ActionResult {
	if err := b.ensureStarted(ctx); err != nil {
		return tools.Fail(action.Action, err.Error())
	}
	runCtx, cancel := context.WithTimeout(b.ctx, timeout(action))
	defer cancel()
	switch action.Action {
	case "goto":
		if err := chromedp.Run(runCtx, chromedp.Navigate(action.URL), chromedp.WaitReady("body", chromedp.ByQuery)); err != nil {
			return tools.Fail("goto", err.Error())
		}
		return protocol.ActionResult{OK: true, Action: "goto"}
	case "click":
		selector, err := b.selector(action)
		if err != nil {
			return tools.Fail("click", err.Error())
		}
		if err := chromedp.Run(runCtx, chromedp.Click(selector, chromedp.ByQuery)); err != nil {
			return tools.Fail("click", err.Error())
		}
		return protocol.ActionResult{OK: true, Action: "click"}
	case "type":
		selector, err := b.selector(action)
		if err != nil {
			return tools.Fail("type", err.Error())
		}
		tasks := []chromedp.Action{chromedp.SetValue(selector, action.Text, chromedp.ByQuery)}
		if action.PressEnter {
			tasks = append(tasks, chromedp.KeyEvent("\r"))
		}
		if err := chromedp.Run(runCtx, tasks...); err != nil {
			return tools.Fail("type", err.Error())
		}
		return protocol.ActionResult{OK: true, Action: "type"}
	case "wait":
		if action.For == "selector" {
			if action.Value == "" {
				return tools.Fail("wait", "selector wait requires value")
			}
			if err := chromedp.Run(runCtx, chromedp.WaitVisible(action.Value, chromedp.ByQuery)); err != nil {
				return tools.Fail("wait", err.Error())
			}
		} else if err := chromedp.Run(runCtx, chromedp.WaitReady("body", chromedp.ByQuery)); err != nil {
			return tools.Fail("wait", err.Error())
		}
		return protocol.ActionResult{OK: true, Action: "wait"}
	case "scroll":
		amount := action.Amount
		if amount == 0 {
			amount = 500
		}
		if action.Direction == "up" {
			amount = -amount
		}
		expr := fmt.Sprintf("window.scrollBy(0, %d)", amount)
		if err := chromedp.Run(runCtx, chromedp.Evaluate(expr, nil)); err != nil {
			return tools.Fail("scroll", err.Error())
		}
		return protocol.ActionResult{OK: true, Action: "scroll"}
	case "extract":
		selector, err := b.selector(action)
		if err != nil {
			return tools.Fail("extract", err.Error())
		}
		attr := action.Attr
		if attr == "" {
			attr = "href"
		}
		var value string
		var ok bool
		if err := chromedp.Run(runCtx, chromedp.AttributeValue(selector, attr, &value, &ok, chromedp.ByQuery)); err != nil {
			return tools.Fail("extract", err.Error())
		}
		if !ok {
			return tools.Fail("extract", "nothing to extract")
		}
		return protocol.ActionResult{OK: true, Action: "extract", ExtractedValue: &value}
	default:
		return tools.Fail(action.Action, fmt.Sprintf("BrowserTool cannot execute %q", action.Action))
	}
}

func (b *ChromeBrowser) Observe(step int) protocol.Observation {
	if b.ctx == nil {
		return protocol.EmptyObservation(step)
	}
	runCtx, cancel := context.WithTimeout(b.ctx, 10*time.Second)
	defer cancel()
	var url, title string
	var nodes []domNode
	err := chromedp.Run(runCtx,
		chromedp.Location(&url),
		chromedp.Title(&title),
		chromedp.Evaluate(interactableJS, &nodes),
	)
	if err != nil {
		return protocol.Observation{
			Step:          step,
			URL:           url,
			Title:         title,
			Interactables: []protocol.Interactable{},
			Errors: []protocol.WtermError{{
				Type:        "unknown",
				Message:     err.Error(),
				Recoverable: true,
			}},
			ToolOutputs: []protocol.ToolOutput{},
		}
	}
	b.nodes = nodes
	interactables := make([]protocol.Interactable, 0, len(nodes))
	snapshot := make([]string, 0, len(nodes))
	for i, node := range nodes {
		value := node.Value
		var valuePtr *string
		if value != "" {
			valuePtr = &value
		}
		interactables = append(interactables, protocol.Interactable{Index: i, Role: node.Role, Name: node.Name, Value: valuePtr})
		snapshot = append(snapshot, fmt.Sprintf("%s %q", node.Role, node.Name))
	}
	return protocol.Observation{
		Step:          step,
		URL:           url,
		Title:         title,
		AriaSnapshot:  strings.Join(snapshot, "\n"),
		Interactables: interactables,
		Errors:        []protocol.WtermError{},
		ToolOutputs:   []protocol.ToolOutput{},
	}
}

func (b *ChromeBrowser) Close() {
	if b.browserCancel != nil {
		b.browserCancel()
	}
	if b.allocCancel != nil {
		b.allocCancel()
	}
}

func (b *ChromeBrowser) ensureStarted(ctx context.Context) error {
	if b.ctx != nil {
		return nil
	}
	opts := append(chromedp.DefaultExecAllocatorOptions[:], chromedp.Flag("headless", b.headless))
	allocCtx, allocCancel := chromedp.NewExecAllocator(ctx, opts...)
	browserCtx, browserCancel := chromedp.NewContext(allocCtx)
	b.allocCancel = allocCancel
	b.browserCancel = browserCancel
	b.ctx = browserCtx
	start := "about:blank"
	if b.startURL != nil && *b.startURL != "" {
		start = *b.startURL
	}
	return chromedp.Run(b.ctx, chromedp.Navigate(start))
}

func (b *ChromeBrowser) selector(action protocol.Action) (string, error) {
	if action.Index == nil {
		return "", fmt.Errorf("missing index")
	}
	idx := *action.Index
	if idx < 0 || idx >= len(b.nodes) {
		b.Observe(0)
	}
	if idx < 0 || idx >= len(b.nodes) {
		return "", fmt.Errorf("bad index: %d", idx)
	}
	return b.nodes[idx].Selector, nil
}

func timeout(action protocol.Action) time.Duration {
	if action.TimeoutMS > 0 {
		return time.Duration(action.TimeoutMS) * time.Millisecond
	}
	if action.TimeoutSec > 0 {
		return time.Duration(action.TimeoutSec) * time.Second
	}
	return 30 * time.Second
}

const interactableJS = `(() => {
  const roles = new Set(["button","link","textbox","searchbox","combobox","checkbox","radio","switch","menuitem","tab","option"]);
  const tagRole = (el) => {
    const role = (el.getAttribute("role") || "").toLowerCase();
    if (role) return role;
    const tag = el.tagName.toLowerCase();
    if (tag === "button") return "button";
    if (tag === "a" && el.hasAttribute("href")) return "link";
    if (tag === "textarea") return "textbox";
    if (tag === "select") return "combobox";
    if (tag === "option") return "option";
    if (tag === "input") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (type === "search") return "searchbox";
      if (type === "checkbox") return "checkbox";
      if (type === "radio") return "radio";
      return "textbox";
    }
    return "";
  };
  const nameOf = (el) => (el.getAttribute("aria-label") || el.innerText || el.value || el.getAttribute("title") || el.getAttribute("href") || "").trim();
  const selectorOf = (el) => {
    if (el.id) return "#" + CSS.escape(el.id);
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && n !== document.body; n = n.parentElement) {
      let part = n.tagName.toLowerCase();
      const parent = n.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter(c => c.tagName === n.tagName);
        if (same.length > 1) part += ":nth-of-type(" + (same.indexOf(n) + 1) + ")";
      }
      parts.unshift(part);
    }
    return "body > " + parts.join(" > ");
  };
  return Array.from(document.querySelectorAll("*")).map(el => ({
    role: tagRole(el),
    name: nameOf(el),
    value: el.value || "",
    selector: selectorOf(el)
  })).filter(x => roles.has(x.role));
})()`
