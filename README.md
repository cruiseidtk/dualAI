# dualAI

MVP AI agent that opens a GitHub Issue purely via UI automation,
driven by a two-model ReAct loop (Planner + Executor) over Playwright.

## Quick start

```bash
# 1. Install
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
python -m playwright install chromium

# 2. Configure
cp .env.example .env
# Fill in ANTHROPIC_API_KEY and GITHUB_PAT

# 3. Run a task (CLI)
python -m dualai "open an issue on octocat/hello-world titled 'hello' with body 'world'"

# 4. Run the HTTP server
uvicorn "dualai.app_factory:production_app" --factory --port 8000
curl -N -H "Accept: text/event-stream" \
     -H "Content-Type: application/json" \
     -d '{"goal":"open an issue..."}' http://localhost:8000/run
```

## Testing

| Layer | Command |
|---|---|
| Unit + API + Mocked E2E | `pytest -m "unit or api or e2e_mocked"` |
| Integration (real Playwright, local fixtures) | `pytest -m integration` |
| Coverage | `pytest --cov=src/dualai` |
| Real E2E (needs `E2E_*` env) | `pytest -m e2e` |

## Architecture

See `docs/superpowers/specs/2026-04-23-dualai-agent-architecture-design.md`
and the implementation plan in `docs/superpowers/plans/`.

Five-layer stack:

1. **FastAPI HTTP** — `POST /run` with JSON or SSE response.
2. **Planner** (Haiku 4.5) — decides the next high-level step.
3. **Executor** (Sonnet 4.6) — emits one primitive browser action.
4. **BrowserDriver** — `PlaywrightDriver` in production, `FakeBrowser` in tests.
5. **wterm** — structured observations from ARIA accessibility snapshot.

All inter-layer messages are Pydantic-validated JSON. `BrowserDriver` and
`LLMClient` are Protocols so tests swap real implementations with fakes.
