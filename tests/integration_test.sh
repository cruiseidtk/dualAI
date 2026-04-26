#!/usr/bin/env bash
# Runs the Integration layer (real Playwright + fixture HTTP server).
# Needs Playwright browsers installed: `playwright install chromium`.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p var

PYTEST=${PYTEST:-pytest}
[ -x .venv/bin/pytest ] && PYTEST=.venv/bin/pytest

LOG=var/pytest-integration.log
"$PYTEST" tests/integration "$@" > "$LOG" 2>&1 || true

summary=$(grep -E '^=+ .*(passed|failed|skipped|error).* in ' "$LOG" | tail -1)
PASSED=$(grep -oE '[0-9]+ passed'  <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
FAILED=$(grep -oE '[0-9]+ failed'  <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
SKIPPED=$(grep -oE '[0-9]+ skipped' <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
PASSED=${PASSED:-0}; FAILED=${FAILED:-0}; SKIPPED=${SKIPPED:-0}

echo "PASSED=$PASSED"
echo "FAILED=$FAILED"
echo "SKIPPED=$SKIPPED"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "integration_test_count=$PASSED" >> "$GITHUB_OUTPUT"
fi
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### integration"
    echo ""
    echo "| Metric | Value |"
    echo "|--------|------:|"
    echo "| Passed  | $PASSED  |"
    echo "| Failed  | $FAILED  |"
    echo "| Skipped | $SKIPPED |"
  } >> "$GITHUB_STEP_SUMMARY"
fi

[ "$FAILED" -gt 0 ] && exit 1 || exit 0
