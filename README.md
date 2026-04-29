# dualAI

A two-process AI agent driven by a **Planner + Executor** ReAct loop.
The Executor wields a multi-tool palette — browser, shell, filesystem —
so the same loop can drive code tasks, GitHub UI automation, or both
mixed together.

## Quick start

```bash
# 1. Install
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
python -m playwright install chromium      # only needed if you'll use the browser

# 2. Configure
cp .env.example .env
# Fill in ANTHROPIC_API_KEY (or rely on a local CLI: claude / codex / gemini)
```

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

On startup each side detects which LLM backends are usable — env API
keys (`ANTHROPIC_API_KEY`, also reports `OPENAI_API_KEY`,
`GEMINI_API_KEY`, `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`,
`GROQ_API_KEY`) and CLI binaries on PATH (`claude`, `codex`, `gemini`)
— and shows a numbered menu to choose. Skip the menu by passing
`--planner <backend>` / `--executor <backend>` or by exporting
`DUALAI_PLANNER_CLI` / `DUALAI_EXECUTOR_CLI`. Planner and executor pick
independently — you can mix freely (e.g. planner via local CLI,
executor via API).

### HTTP server

```bash
uvicorn "dualai.app_factory:production_app" --factory --port 8000
curl -N -H "Accept: text/event-stream" \
     -H "Content-Type: application/json" \
     -d '{"goal":"summarise README.md"}' http://localhost:8000/run
```

`start_url` in the `/run` payload is **optional**. Omitting it keeps
the browser cold; include it to seed a browser task.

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
- **No confirmation prompts.** The user is expected to launch the
  executor in a clean checkout (or VM/container). `git status`
  before/after gives a visual diff of damage.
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

1. **FastAPI HTTP** — `POST /run` with JSON or SSE response (single-process).
2. **Planner** (Haiku 4.5 by default) — owns timeout, max_steps, cost
   cap, error/action-loop detectors. Emits `next_goal` only.
3. **Executor** (Sonnet 4.6 by default) — emits one primitive action.
4. **ToolHost router** — dispatches each action to the matching tool:
   `BrowserTool` (lazy `PlaywrightDriver`), `ShellTool`,
   `FilesystemTool`. Each tool reports an `ActionResult`.
5. **wterm** — structured browser observations from ARIA snapshots.

The CLI splits Planner and Executor into two processes that talk over
loopback TCP using a Pydantic-validated JSON-line protocol
(`dualai.schemas.control` + `dualai.observability.control`):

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

| Layer | Command |
|---|---|
| Unit + API + Mocked E2E | `pytest -m "unit or api or e2e_mocked"` |
| Integration (real Playwright, local fixtures) | `pytest -m integration` |
| Coverage | `pytest --cov=src/dualai` |
| Real E2E (needs `E2E_*` env) | `pytest -m e2e` |
