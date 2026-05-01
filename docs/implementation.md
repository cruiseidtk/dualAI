# dualAI Implementation Guide

This document describes the current Go implementation. It is intended
for maintainers and coding agents that need to extend or verify the
runtime without rediscovering the architecture from scratch.

## Current State

The runtime lives under `cmd/dualai` (entry point) and `internal/*`
(packages). It implements:

- CLI: `run`, `planner`, `executor`, `watch`, `doctor`, `serve`
- Split planner/executor JSONL protocol
- Watch event client and broadcaster
- Planner/executor split + local ReAct loop
- Anthropic API backend
- CLI LLM backends: `claude`, `codex`, `gemini`
- Browser tool via `chromedp`
- Shell and filesystem tools
- Risky shell approval flow
- HTTP `POST /run` with JSON and SSE modes
- Cost cap, max steps, timeout, error loop, and action loop guards

The Python reference runtime that originally lived under `src/dualai/`
was removed once the Go runtime reached parity (see commit history).
Historical Pydantic-emitted wire goldens are still committed under
`internal/protocol/testdata/python_*.jsonl` and validated by the same
JSON Schema as the Go-emitted goldens, so any future wire-shape change
that drifts from the historical Pydantic vocabulary fails loudly.

## Entry Points

```bash
go run ./cmd/dualai run --no-url "summarise README.md"
go run ./cmd/dualai planner --control-port 12000 --no-url "summarise README.md"
go run ./cmd/dualai executor --executor claude --workdir /path/to/project --port 12000
go run ./cmd/dualai watch
go run ./cmd/dualai doctor
go run ./cmd/dualai serve --port 8000
```

Build a binary into `dist/dualai`:

```bash
./scripts/build.sh binary    # wraps `go build -o dist/dualai ./cmd/dualai`
```

## Package Layout

| Path | Responsibility |
|---|---|
| `cmd/dualai` | CLI parsing, env loading, command dispatch |
| `internal/protocol` | Wire/API structs for actions, observations, planner/executor messages, run results |
| `internal/agent` | Planner loop, executor loop, local run loop, safety guards, approval logic, cost tracking |
| `internal/tools` | Tool router, shell tool, filesystem tool, jail helpers |
| `internal/browser` | `chromedp` browser tool and DOM interactable indexing |
| `internal/llm` | Anthropic API client, CLI LLM clients, prompts, JSON extraction |
| `internal/llm/llmtest` | Deterministic LLM client for tests |
| `internal/control` | JSONL control server/client, event broadcaster, watch client |
| `internal/observe` | Event rendering for local streams and watch |
| `internal/httpapi` | HTTP `POST /run` endpoint |

## Runtime Model

The core model is Planner + Executor:

1. Planner receives the user goal and current observation.
2. Planner emits a high-level `next_goal`, or declares `done`.
3. Executor receives `next_goal` and emits exactly one primitive action.
4. Tool router executes that action.
5. The next observation is built from browser state plus recent tool
   output ring.
6. Loop repeats until done or a safety guard aborts.

Primitive actions:

- Browser: `goto`, `click`, `type`, `wait`, `scroll`, `extract`
- Shell: `bash`
- Filesystem: `read_file`, `write_file`, `edit_file`, `list_dir`
- Misc: `noop`

## Split Protocol

Planner to executor messages:

- `start`
- `next_goal`
- `approval_decision`
- `end`

Executor to planner messages:

- `step_report`
- `approval_request`
- `executor_fault`

The protocol is newline-delimited JSON over `127.0.0.1` TCP. Go and
Python are expected to remain compatible until Python is removed.

Port files:

- `var/dualai-control.port`: executor control port for split mode
- `var/dualai.port`: watch event broadcaster port

## CLI Behavior

Backend precedence:

1. Explicit CLI flag: `--planner`, `--executor`
2. Env override: `DUALAI_PLANNER_CLI`, `DUALAI_EXECUTOR_CLI`
3. Default `api`

Supported backend values:

- `api`
- `claude`
- `codex`
- `gemini`

Important behavior:

- `run` and `planner` prompt for `goal> ` if no goal argument is passed.
- `--no-url` skips git remote URL derivation and keeps browser intent cold.
- Without `--no-url`, CLI derives an HTTPS URL from `git remote get-url origin`.
- SSH aliases in `~/.ssh/config` are normalized to their real `HostName`.
- `--quiet` suppresses local event rendering.
- `--no-watch` disables watch broadcaster and port file creation.

## HTTP API

Go server:

```bash
go run ./cmd/dualai serve --port 8000
```

Endpoint:

```http
POST /run
```

Request shape:

```json
{
  "goal": "summarise README.md",
  "start_url": "https://example.com",
  "constraints": {
    "max_steps": 20,
    "max_cost_usd": 0.5,
    "timeout_sec": 180
  }
}
```

`start_url` is optional. It may be `http://`, `https://`, or `file://`.

Response shape is `RunResult`:

```json
{
  "status": "done",
  "reason": "",
  "result": {
    "summary": "..."
  },
  "steps": 1,
  "cost_usd": 0,
  "final_observation": {}
}
```

SSE mode is selected with:

```http
Accept: text/event-stream
```

The Go SSE path emits JSON event payloads as `data:` frames, including a
final event with `{"type":"final","result":...}`.

## Safety Guards

Implemented in Go local loop:

- `timeout`
- `max_steps`
- `cost_cap`
- `error_loop`
- `action_loop`
- risky shell approval denial for non-interactive `run`

Implemented in Go split planner:

- `timeout`
- `max_steps`
- `cost_cap`
- `error_loop` (consecutive_errors_cap=3)
- `action_loop` (same_action_repeat=3)
- approval request/decision handling
- executor fault abort

Implemented in Go split executor:

- risky shell approval request before execution
- executor fault reporting
- planner disconnect handling

Risky shell patterns include:

- `sudo`
- `rm -rf`
- `git push`
- `git reset --hard`
- `git clean`
- `curl|wget ... | sh|bash`
- recursive `chmod` / `chown`
- disk tools like `dd`, `mkfs`, `diskutil`
- package changes like `brew install`
- Python installs like `pip install` / `uv pip install`

Approval is a guardrail, not a sandbox.

## Browser Implementation

Go browser tool uses `chromedp`.

Behavior:

- Browser starts lazily on first browser action.
- `start_url == nil` starts from `about:blank`.
- `goto` accepts `http://`, `https://`, and `file://`.
- Observation collects page URL, title, a compact text snapshot, and
  indexed interactables.

Interactable indexing is DOM-based and role/name oriented. It currently
uses a pragmatic DOM fallback rather than Playwright's accessibility
snapshot. Supported roles match the Python intent:

- `button`
- `link`
- `textbox`
- `searchbox`
- `combobox`
- `checkbox`
- `radio`
- `switch`
- `menuitem`
- `tab`
- `option`

Known difference:

- Python uses Playwright accessibility snapshots.
- Go uses DOM-derived role/name selectors. This is usable but not a
  byte-for-byte parity layer.

## LLM Backends

Go Anthropic API:

- Uses `ANTHROPIC_API_KEY`
- Planner model: `claude-haiku-4-5-20251001`
- Executor model: `claude-sonnet-4-6`

Go CLI backends:

- `claude`: `claude -p --output-format json`
- `codex`: `codex exec --skip-git-repo-check`
- `gemini`: `gemini -p`

CLI backends use prompt-embedded JSON schema and retry once when JSON
validation/extraction fails.

Claude CLI strips `ANTHROPIC_API_KEY` from subprocess env to avoid
accidentally forcing external API-key mode over Claude Code login.

## Testing

```bash
go test -race ./...                      # full unit + integration suite
go run ./cmd/dualai doctor               # CLI smoke check

# Opt-in real-network browser probe (loads a live GitHub page)
go test -tags browser_external -run TestGitHubProbe ./internal/browser/
```

Test coverage includes:

- Protocol JSON message decoding
- JSON Schema (`internal/protocol/schemas/wire.json`) validates every
  wire message against the documented spec, exercised against both
  Go-emitted and historical Pydantic-emitted golden bytes
- Shell and filesystem tools
- Jail escape rejection
- Planner + executor split loop end-to-end (happy path, approval
  approve/deny, executor fault, planner disconnect, every safety guard)
- Local single-process loop
- Backend separation in local loop and HTTP
- Cost cap and approval denial
- Browser fixture with all action verbs and every documented role
- HTTP JSON and SSE wire contract (status, headers, frame format)
- Validation parity (422 envelope matches the Python reference)
- CLI helper behavior for git remote normalization and SSH aliases

Regenerate Go-side wire goldens after a deliberate wire change:

```bash
UPDATE_GOLDENS=1 go test -run TestRegenerateGoGoldens ./internal/protocol/
```

Then update `internal/protocol/schemas/wire.json` in the same commit
and re-run the full `go test ./internal/protocol/...` to confirm the
schema still validates the new bytes.

## Build Artifacts and Ignore Rules

Ignored artifacts:

- `dist/`
- `build/`
- root `/dualai` binary

Do not commit generated binaries.

## Migration History

The runtime began as a Python (FastAPI + Playwright) implementation
under `src/dualai/`. A Go rewrite landed in stages, then the Python
tree was deleted once parity tests proved equivalence. The pre-deletion
snapshot is preserved as the git tag `last-with-python` for
archaeological reference.

Wire-stability invariants kept by the Go runtime, originally established
to bridge the migration and now permanent:

- JSON field names on the wire stay as currently emitted.
- CLI command names and flags stay as currently advertised.
- Watch event type strings stay as currently emitted.
- Safety guard reason strings stay stable: `timeout`, `max_steps`,
  `cost_cap`, `error_loop`, `action_loop`, `executor_fault`.

