# dualAI

A two-process AI agent driven by a **Planner + Executor** ReAct loop.
The Executor wields a multi-tool palette — browser, shell, filesystem —
so the same loop can drive code tasks, GitHub UI automation, or both
mixed together.

Implementation details and architecture notes live in
[docs/implementation.md](docs/implementation.md).

## Quick start

```bash
# 1. Install
./scripts/build.sh binary    # produces dist/dualai
# or, with the toolchain on PATH:
go install ./cmd/dualai

# 2. Configure
cp .env.example .env
# Fill in ANTHROPIC_API_KEY (or rely on a local CLI: claude / codex / gemini)
```

`go test -race ./...` exercises the full unit + integration suite,
including the real chromedp browser fixture.

### One-terminal (recommended for solo use)

```bash
# Pure code/shell task
dualai run "summarise README and write SUMMARY.md" --no-url

# GitHub UI task (URL auto-derived from cwd's git remote)
dualai run "open an issue titled 'login bug' on the current repo"

# No goal arg → interactive prompt
dualai run --no-url

# Mix backends freely
dualai run "..." --planner claude --executor api
```

Ctrl+C kills everything cleanly. The browser is lazy — never spawns
Chromium unless the LLM emits a `goto` / `click` / `type`.

### Two-terminal split (cross-machine, side-by-side observation)

```bash
# Terminal 2 — executor (waits for planner; browser stays cold until needed)
dualai executor                       # workdir defaults to cwd
dualai executor --workdir /path/to/project
dualai executor --port 12000          # optional fixed control port

# Terminal 1 — planner (you type the goal here)
dualai planner                        # GitHub URL auto-derived from cwd's git remote
dualai planner --control-port 12000   # pair with a fixed executor port
dualai planner --no-url               # pure code/shell task, no browser intent
dualai planner "open an issue titled 'login bug' on the current repo"

# Terminal 3 — optional aggregator (full cross-process stream)
dualai watch
```

Both planner and executor terminals stream their own perspective of the
loop live (planner thoughts + executor reports on the planner side;
incoming goals + emitted actions + tool results on the executor side).
Pass `--quiet` to either command to suppress the inline stream and keep
only the final result / startup banner. `dualai watch` is still useful
when observing from a third machine or aggregating both sides into one
log.

### Backend selection

`api` (Anthropic API) is the default. Override per role with
`--planner` / `--executor`, or by exporting `DUALAI_PLANNER_CLI` /
`DUALAI_EXECUTOR_CLI`. Valid values: `api`, `claude`, `codex`, `gemini`.
Run `dualai doctor` to see which CLI binaries are on PATH and whether
`ANTHROPIC_API_KEY` is set.

Planner and executor pick independently — you can mix freely (e.g.
planner via local CLI, executor via API).

### HTTP server

```bash
dualai serve --port 8000
curl -N -H "Accept: text/event-stream" \
     -H "Content-Type: application/json" \
     -d '{"goal":"summarise README.md"}' http://localhost:8000/run
```

`start_url` in the `/run` payload is **optional**. Omitting it keeps
the browser cold; include it to seed a browser task. Drop the
`Accept: text/event-stream` header to receive a single JSON
`RunResult` body instead of an SSE stream.

## Tool palette

The Executor LLM emits exactly one of these primitive actions per step.
All shell + filesystem tools are jailed to the executor's `--workdir`.

| Category | Action | Notes |
|---|---|---|
| Browser | `goto`, `click`, `type`, `wait`, `scroll`, `extract` | Chromium starts lazily on first use. |
| Shell | `bash` | `bash -c <command>`, 30 s default timeout (max 600 s), stdout+stderr merged and capped at 8 KB. |
| Filesystem | `read_file`, `write_file`, `edit_file`, `list_dir` | UTF-8 only. `edit_file` requires unique `old_string` (or `replace_all=true`). |
| Misc | `noop` | Re-observe without acting. |

## Safety model

dualAI used to be browser-only; opening up shell + filesystem changes
the threat model. Read this before running.

- **No sandbox.** `bash` runs as your user, with your env (a small
  hygiene allowlist of `PATH`/`HOME`/etc — anything outside that list
  is dropped from the subprocess env).
- **Cwd jail** for filesystem actions and the *initial* cwd of bash.
  Paths resolving outside the executor's workdir are rejected. Once
  inside the shell, `cd /etc` and similar is allowed — same as running
  bash interactively in that workdir.
- **Approval prompts for risky shell actions in split mode.** The
  executor pauses before obvious high-risk `bash` commands such as
  `sudo`, `rm -rf`, `git push`, `git reset --hard`, recursive
  permission changes, and downloaded-code pipe-to-shell. The planner
  terminal asks for approval; non-interactive planners deny by default.
  This is a best-effort guard, not a sandbox.
- **Network is allowed in `bash`** (`curl`, `git push`, …) — same
  trust model as Claude Code.
- **Cost cap and step cap** still abort runaway runs. Action-loop
  abort fires only on repeated *failures* of the same action, so
  legitimate idioms like polling with `bash("ls")` are not falsely
  flagged.

If you need stricter isolation, run the executor inside a container
or unprivileged user account. The codebase intentionally trades
hardening for ergonomic parity with Claude Code.

## Architecture

Five-layer stack:

1. **HTTP** — `POST /run` (Go `internal/httpapi`) with JSON or SSE
   response.
2. **Planner** (Haiku 4.5 by default) — owns timeout, max_steps, cost
   cap, error/action-loop detectors. Emits `next_goal` only.
3. **Executor** (Sonnet 4.6 by default) — emits one primitive action.
4. **Tool router** (`internal/tools`) — dispatches each action to the
   matching tool: browser (chromedp, lazy), shell, filesystem. Each
   tool reports an `ActionResult`.
5. **Observation** — structured browser snapshot from a DOM-derived
   role/name index plus a tool-output ring for shell/filesystem.

The CLI splits Planner and Executor into two processes that talk over
loopback TCP using a JSON-line protocol defined in `internal/protocol`.
The wire shape is locked by an authored JSON Schema
(`internal/protocol/schemas/wire.json`) and exercised against committed
golden bytes under `internal/protocol/testdata/`.

```
┌──────────────┐  next_goal   ┌────────────────────────────────────┐
│   planner    │ ───────────▶│ executor                            │
│ (LLM Haiku)  │              │ ┌──────────┐ ┌───────┐ ┌─────────┐ │
│              │ ◀─────────── │ │ Browser  │ │ Shell │ │   FS    │ │
└──────────────┘  step_report │ └──────────┘ └───────┘ └─────────┘ │
       │                       └────────────────────────────────────┘
       └────── EventBroadcaster ──────┘  → `dualai watch`
```

## Testing

```bash
go test -race ./...                      # unit + integration suite
go test -tags browser_external \
        -run TestGitHubProbe \
        ./internal/browser/              # opt-in real-network browser probe
```

See [docs/implementation.md](docs/implementation.md) for layer-by-layer
test coverage and the cross-runtime wire compatibility approach.
