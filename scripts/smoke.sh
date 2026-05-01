#!/usr/bin/env bash
# Layer-7 smoke test for the dualai binary.
#
# Builds dist/dualai (if not already built), then exercises the three
# top-level entry points the CLI ships with:
#
#   1. `dualai doctor`               — reports backend/env state, exits 0.
#   2. `dualai serve --port 0`       — boots the HTTP server on a random
#                                      port, posts /run with a no-op task,
#                                      asserts a `done` envelope, kills it.
#   3. `dualai run --no-url ...`     — invokes the local one-process loop
#                                      end-to-end with the api backend.
#
# Step 3 needs ANTHROPIC_API_KEY (or one of the CLI backends configured).
# When neither is available, step 3 is skipped with a warning.
#
# Exit non-zero on any failed step. Designed to run after install/deploy,
# not as a PR gate.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

BINARY="${BINARY:-dist/dualai}"

if [ ! -x "$BINARY" ]; then
  echo "[smoke] building $BINARY"
  ./scripts/build.sh --no-install binary >/dev/null
fi

PASSED=0
FAILED=0
SKIPPED=0

step() {
  local name="$1"
  shift
  printf '[smoke] %-22s ' "$name"
  if "$@" >/tmp/dualai-smoke.out 2>&1; then
    echo "ok"
    PASSED=$((PASSED + 1))
  else
    echo "FAIL"
    sed 's/^/    /' /tmp/dualai-smoke.out
    FAILED=$((FAILED + 1))
  fi
}

skip() {
  local name="$1"
  local why="$2"
  printf '[smoke] %-22s skip (%s)\n' "$name" "$why"
  SKIPPED=$((SKIPPED + 1))
}

# Step 1 — doctor
step "doctor" "$BINARY" doctor

# Step 2 — serve + POST /run
SERVE_LOG="$(mktemp)"
"$BINARY" serve --port 0 >"$SERVE_LOG" 2>&1 &
SERVE_PID=$!
trap '[ -n "${SERVE_PID:-}" ] && kill "$SERVE_PID" 2>/dev/null || true' EXIT

# Wait for the server to print its bound port (`[http] listening on http://127.0.0.1:NNNN`).
PORT=""
for _ in $(seq 1 50); do
  if [ -s "$SERVE_LOG" ]; then
    PORT="$(grep -oE '127\.0\.0\.1:[0-9]+' "$SERVE_LOG" | head -1 | cut -d: -f2 || true)"
    [ -n "$PORT" ] && break
  fi
  sleep 0.1
done

if [ -z "$PORT" ]; then
  echo "[smoke] serve                  FAIL (no port banner within 5s)"
  sed 's/^/    /' "$SERVE_LOG"
  FAILED=$((FAILED + 1))
else
  serve_step() {
    # POST a goal that the planner will refuse to validate (negative
    # max_steps) — proves the HTTP path runs the validator and returns
    # 422, no LLM call needed. This avoids requiring a real API key just
    # to smoke-test the binary.
    body='{"goal":"smoke","constraints":{"max_steps":-1}}'
    code=$(curl -s -o /tmp/dualai-smoke-resp.json -w '%{http_code}' \
      -H 'Content-Type: application/json' \
      -d "$body" "http://127.0.0.1:$PORT/run")
    [ "$code" = "422" ]
  }
  step "serve /run validates" serve_step
fi

kill "$SERVE_PID" 2>/dev/null || true
wait "$SERVE_PID" 2>/dev/null || true
SERVE_PID=""
rm -f "$SERVE_LOG"

# Step 3 — local run end-to-end (needs a usable backend)
if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
  run_step() {
    "$BINARY" run --no-url --quiet "echo smoke ok" >/dev/null 2>&1
  }
  step "run end-to-end" run_step
else
  skip "run end-to-end" "ANTHROPIC_API_KEY not set"
fi

echo
echo "PASSED=$PASSED"
echo "FAILED=$FAILED"
echo "SKIPPED=$SKIPPED"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    echo "smoke_test_count=$PASSED"
  } >> "$GITHUB_OUTPUT"
fi

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### Smoke"
    echo ""
    echo "| Metric | Value |"
    echo "|--------|------:|"
    echo "| Passed  | $PASSED  |"
    echo "| Failed  | $FAILED  |"
    echo "| Skipped | $SKIPPED |"
  } >> "$GITHUB_STEP_SUMMARY"
fi

[ "$FAILED" -gt 0 ] && exit 1 || exit 0
