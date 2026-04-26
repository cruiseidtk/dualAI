#!/usr/bin/env bash
# Runs the Unit layer with coverage.
# Prints PASSED / FAILED / SKIPPED / COVERAGE_LINES / COVERAGE_FUNCS to stdout.
# Writes GHA outputs / step summary when run on GitHub Actions.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p var

PYTEST=${PYTEST:-pytest}
[ -x .venv/bin/pytest ] && PYTEST=.venv/bin/pytest

PY=${PY:-python3}
[ -x .venv/bin/python ] && PY=.venv/bin/python

LOG=var/pytest-unit.log
COV_JSON=var/cov.json
"$PYTEST" tests/unit \
  --cov=src --cov-report=term --cov-report=json:"$COV_JSON" \
  "$@" > "$LOG" 2>&1 || true

summary=$(grep -E '^=+ .*(passed|failed|skipped|error).* in ' "$LOG" | tail -1)
PASSED=$(grep -oE '[0-9]+ passed'  <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
FAILED=$(grep -oE '[0-9]+ failed'  <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
SKIPPED=$(grep -oE '[0-9]+ skipped' <<<"$summary" | grep -oE '^[0-9]+' || echo 0)
PASSED=${PASSED:-0}; FAILED=${FAILED:-0}; SKIPPED=${SKIPPED:-0}

# Line coverage: parse TOTAL row from term report
COVERAGE_LINES=$(awk '/^TOTAL/ {gsub("%",""); print $NF}' "$LOG")
COVERAGE_LINES=${COVERAGE_LINES:-}

# Function coverage: AST-walk each measured file, check if def lines are executed
COVERAGE_FUNCS=""
if [ -f "$COV_JSON" ]; then
  COVERAGE_FUNCS=$("$PY" - "$COV_JSON" <<'PY' 2>/dev/null || true
import ast, json, sys
cov = json.load(open(sys.argv[1]))
total = covered = 0
for path, data in cov.get("files", {}).items():
    try:
        tree = ast.parse(open(path).read())
    except (OSError, SyntaxError):
        continue
    executed = set(data.get("executed_lines", []))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            total += 1
            if node.lineno in executed or any(l in executed for l in range(node.lineno, (node.end_lineno or node.lineno) + 1)):
                covered += 1
print(f"{round(100 * covered / total)}" if total else "")
PY
)
fi

echo "PASSED=$PASSED"
echo "FAILED=$FAILED"
echo "SKIPPED=$SKIPPED"
[ -n "$COVERAGE_LINES" ] && echo "COVERAGE_LINES=$COVERAGE_LINES"
[ -n "$COVERAGE_FUNCS" ] && echo "COVERAGE_FUNCS=$COVERAGE_FUNCS"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    echo "unit_test_count=$PASSED"
    [ -n "$COVERAGE_LINES" ] && echo "coverage_lines=$COVERAGE_LINES"
    [ -n "$COVERAGE_FUNCS" ] && echo "coverage_funcs=$COVERAGE_FUNCS"
  } >> "$GITHUB_OUTPUT"
fi

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### unit"
    echo ""
    echo "| Metric | Value |"
    echo "|--------|------:|"
    echo "| Passed  | $PASSED  |"
    echo "| Failed  | $FAILED  |"
    echo "| Skipped | $SKIPPED |"
    [ -n "$COVERAGE_LINES" ] && echo "| Coverage (lines) | ${COVERAGE_LINES}% |"
    [ -n "$COVERAGE_FUNCS" ] && echo "| Coverage (funcs) | ${COVERAGE_FUNCS}% |"
  } >> "$GITHUB_STEP_SUMMARY"
fi

[ "$FAILED" -gt 0 ] && exit 1 || exit 0
