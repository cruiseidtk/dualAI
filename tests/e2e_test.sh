#!/usr/bin/env bash
# Runs the E2E (real) layer — real Playwright Chromium + real GitHub.
# Opt-in: requires E2E_GITHUB_PAT, E2E_TARGET_REPO, ANTHROPIC_API_KEY.
#
# Browser-mode flags (intercepted, NOT forwarded to pytest):
#   --headed       visible Chromium window        (exports E2E_HEADED=1)
#   --slowmo=N     slow each Playwright op by Nms (exports E2E_SLOWMO=N)
#   PWDEBUG=1 …    Playwright Inspector (step-pause) — plain env var
# Every other arg forwards to pytest.
#
# Examples:
#   ./tests/e2e_test.sh                          # headless, CI mode
#   ./tests/e2e_test.sh --headed                 # visible browser
#   ./tests/e2e_test.sh --headed --slowmo=500    # slow motion
#   PWDEBUG=1 ./tests/e2e_test.sh --headed       # inspector
#   ./tests/e2e_test.sh -k test_github_issue -v  # pytest filter + verbose
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p var

PYTEST=${PYTEST:-pytest}
[ -x .venv/bin/pytest ] && PYTEST=.venv/bin/pytest

# Local dev: auto-load .env (gitignored). Already-exported vars win.
# Precedence: .env.e2e > .env.local > .env
for envfile in .env.e2e .env.local .env; do
  [ -f "$envfile" ] || continue
  while IFS= read -r line || [ -n "$line" ]; do
    [[ "$line" =~ ^[[:space:]]*(#|$) ]] && continue
    key="${line%%=*}"
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    [ -n "${!key:-}" ] && continue
    val="${line#*=}"
    val="${val%\"}"; val="${val#\"}"
    val="${val%\'}"; val="${val#\'}"
    export "$key=$val"
  done < "$envfile"
  echo "loaded: $envfile"
  break
done

: "${E2E_GITHUB_PAT:?E2E_GITHUB_PAT not set (export it or put in .env)}"
: "${E2E_TARGET_REPO:?E2E_TARGET_REPO not set (export it or put in .env)}"
: "${ANTHROPIC_API_KEY:?ANTHROPIC_API_KEY not set (export it or put in .env)}"

# Intercept browser-mode flags; forward the rest to pytest.
PYTEST_ARGS=()
for a in "$@"; do
  case "$a" in
    --headed)    export E2E_HEADED=1 ;;
    --slowmo=*)  export E2E_SLOWMO="${a#--slowmo=}" ;;
    *)           PYTEST_ARGS+=("$a") ;;
  esac
done

LOG=var/pytest-e2e.log
"$PYTEST" tests/e2e "${PYTEST_ARGS[@]}" > "$LOG" 2>&1 || true

summary=$(grep -E '^=+ .*(passed|failed|skipped|error).* in ' "$LOG" | tail -1)
PASSED=$(grep -oE '[0-9]+ passed'  <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
FAILED=$(grep -oE '[0-9]+ failed'  <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
SKIPPED=$(grep -oE '[0-9]+ skipped' <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
PASSED=${PASSED:-0}; FAILED=${FAILED:-0}; SKIPPED=${SKIPPED:-0}

echo "PASSED=$PASSED"
echo "FAILED=$FAILED"
echo "SKIPPED=$SKIPPED"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "e2e_test_count=$PASSED" >> "$GITHUB_OUTPUT"
fi
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### e2e"
    echo ""
    echo "| Metric | Value |"
    echo "|--------|------:|"
    echo "| Passed  | $PASSED  |"
    echo "| Failed  | $FAILED  |"
    echo "| Skipped | $SKIPPED |"
  } >> "$GITHUB_STEP_SUMMARY"
fi

[ "$FAILED" -gt 0 ] && exit 1 || exit 0
