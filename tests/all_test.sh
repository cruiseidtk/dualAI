#!/usr/bin/env bash
# Runs every tests/<layer>_test.sh (except itself) and aggregates.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

BASES=(); SUITES=(); PASSES=(); FAILS=(); TIMES=(); RESULTS=()
TOTAL_PASS=0; TOTAL_FAIL=0; TOTAL_TIME=0
COV_LINES=""; COV_FUNCS=""

for script in tests/*_test.sh; do
  base=$(basename "$script" _test.sh)
  [ "$base" = "all" ] && continue
  display="${base//_/-}"

  start=$(date +%s)
  out=$(GITHUB_OUTPUT= GITHUB_STEP_SUMMARY= bash "$script" 2>&1 || true)
  elapsed=$(( $(date +%s) - start ))

  passed=$(grep -E '^PASSED='  <<<"$out" | tail -1 | cut -d= -f2)
  failed=$(grep -E '^FAILED='  <<<"$out" | tail -1 | cut -d= -f2)
  passed=${passed:-0}; failed=${failed:-0}

  if [ "$base" = "unit" ]; then
    COV_LINES=$(grep -E '^COVERAGE_LINES=' <<<"$out" | tail -1 | cut -d= -f2 || true)
    COV_FUNCS=$(grep -E '^COVERAGE_FUNCS=' <<<"$out" | tail -1 | cut -d= -f2 || true)
  fi

  [ "$failed" -eq 0 ] && result="PASS" || result="FAIL"
  BASES+=("$base"); SUITES+=("$display"); PASSES+=("$passed"); FAILS+=("$failed")
  TIMES+=("${elapsed}s"); RESULTS+=("$result")
  TOTAL_PASS=$((TOTAL_PASS + passed)); TOTAL_FAIL=$((TOTAL_FAIL + failed))
  TOTAL_TIME=$((TOTAL_TIME + elapsed))
done

printf '%-24s %5s %5s %5s  %s\n' "SUITE" "PASS" "FAIL" "TIME" "RESULT"
printf -- '------------------------------------------------------\n'
for i in "${!SUITES[@]}"; do
  printf '%-24s %5d %5d %4s  %s\n' "${SUITES[i]}" "${PASSES[i]}" "${FAILS[i]}" "${TIMES[i]}" "${RESULTS[i]}"
done
printf -- '------------------------------------------------------\n'
printf '%-24s %5d %5d %4ds\n' "TOTAL" "$TOTAL_PASS" "$TOTAL_FAIL" "$TOTAL_TIME"
[ -n "$COV_LINES" ] && echo "Coverage (unit): funcs ${COV_FUNCS:-n/a}%  lines ${COV_LINES}%"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    for i in "${!BASES[@]}"; do
      echo "${BASES[i]}_test_count=${PASSES[i]}"
    done
    [ -n "$COV_LINES" ] && echo "coverage_lines=$COV_LINES"
    [ -n "$COV_FUNCS" ] && echo "coverage_funcs=$COV_FUNCS"
  } >> "$GITHUB_OUTPUT"
fi
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### All Tests"
    echo ""
    echo "| Suite | Pass | Fail | Time | Result |"
    echo "|-------|-----:|-----:|-----:|--------|"
    for i in "${!SUITES[@]}"; do
      echo "| ${SUITES[i]} | ${PASSES[i]} | ${FAILS[i]} | ${TIMES[i]} | ${RESULTS[i]} |"
    done
    echo "| **TOTAL** | **$TOTAL_PASS** | **$TOTAL_FAIL** | **${TOTAL_TIME}s** | — |"
    [ -n "$COV_LINES" ] && echo "" && echo "Coverage (unit): funcs ${COV_FUNCS:-n/a}%  lines ${COV_LINES}%"
  } >> "$GITHUB_STEP_SUMMARY"
fi

[ "$TOTAL_FAIL" -gt 0 ] && exit 1 || exit 0
