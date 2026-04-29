#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DEFAULT_PORT="12000"

read_env_port() {
  [ -f .env ] || return 0
  sed -n -E 's/^[[:space:]]*PORT[[:space:]]*=[[:space:]]*"?([^"# ]+)"?.*/\1/p' .env | head -n 1
}

PORT="${PORT:-$(read_env_port)}"
PORT="${PORT:-$DEFAULT_PORT}"
PROD_PID="var/run-prod.pid"
CONTROL_PORT_FILE="var/dualai-control.port"
WATCH_PORT_FILE="var/dualai.port"

usage() {
  cat <<EOF
Usage: ./scripts/run-dev.sh [start|executor|planner|watch|stop|status|logs|help] [args...]

Starts dualAI in its split development flow. With no argument, this
script defaults to start and opens two Terminal sessions:
  1. dualai executor --port ${PORT}
  2. dualai planner --control-port ${PORT}

Commands:
  start     Open executor and planner in two Terminal sessions.
  executor  Run the executor in this terminal.
  planner   Run the planner in this terminal.
  watch     Attach the optional live watcher.
  stop      Stop the executor listening on PORT when it is a dualai process.
  status    Show executor control-port status.
  logs      Alias for watch.
  help      Show this help.

Environment:
  PORT      Executor control port. Defaults to .env PORT, then ${DEFAULT_PORT}.

Files:
  Control port: ${CONTROL_PORT_FILE}
  Watch port:   ${WATCH_PORT_FILE}

Examples:
  ./scripts/run-dev.sh
  ./scripts/run-dev.sh start --no-url
  ./scripts/run-dev.sh executor --executor gemini
  ./scripts/run-dev.sh planner "summarise README.md" --no-url
  PORT=15000 ./scripts/run-dev.sh
EOF
}

mkdir -p var

is_running() {
  local pidfile="$1"
  [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null
}

stop_pid() {
  local pidfile="$1"
  local label="$2"
  if ! is_running "$pidfile"; then
    rm -f "$pidfile"
    return 0
  fi
  local pid
  pid="$(cat "$pidfile")"
  echo "stopping ${label} pid ${pid}"
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$pidfile"
      return 0
    fi
    sleep 0.2
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$pidfile"
}

ensure_env() {
  if [ ! -f .env ] && [ -f .env.example ]; then
    cp .env.example .env
  fi
  if [ ! -f .env ]; then
    : >.env
  fi
  if grep -qE '^[[:space:]]*PORT[[:space:]]*=' .env; then
    local tmp=".env.tmp.$$"
    awk -v port="$PORT" '
      BEGIN { done = 0 }
      /^[[:space:]]*PORT[[:space:]]*=/ {
        if (!done) {
          print "PORT=" port
          done = 1
        }
        next
      }
      { print }
      END {
        if (!done) {
          print "PORT=" port
        }
      }
    ' .env >"$tmp"
    mv "$tmp" .env
  else
    printf '\nPORT=%s\n' "$PORT" >>.env
  fi
}

ensure_python_env() {
  if [ -x .venv/bin/python ]; then
    return 0
  fi
  if command -v uv >/dev/null 2>&1; then
    uv venv
    uv pip install -e ".[dev]"
    return 0
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    echo "python3 is required to create .venv" >&2
    return 1
  fi
  python3 -m venv .venv
  .venv/bin/python -m pip install -U pip
  .venv/bin/python -m pip install -e ".[dev]"
}

shell_join() {
  local out=""
  local arg
  for arg in "$@"; do
    printf -v out '%s %q' "$out" "$arg"
  done
  printf '%s' "$out"
}

open_terminal() {
  local command="$1"
  osascript \
    -e 'on run argv' \
    -e 'tell application "Terminal"' \
    -e 'activate' \
    -e 'do script (item 1 of argv)' \
    -e 'end tell' \
    -e 'end run' \
    "$command" >/dev/null
}

control_port_matches() {
  [ -f "$CONTROL_PORT_FILE" ] && [ "$(cat "$CONTROL_PORT_FILE")" = "$PORT" ]
}

wait_for_executor() {
  if control_port_matches; then
    return 0
  fi
  echo "waiting for executor on 127.0.0.1:${PORT} ..." >&2
  for _ in $(seq 1 240); do
    if control_port_matches; then
      return 0
    fi
    sleep 0.5
  done
  echo "executor did not become ready; check the executor terminal" >&2
  return 1
}

dualai() {
  .venv/bin/python -m dualai.cli "$@"
}

start() {
  ensure_env
  ensure_python_env
  stop_pid "$PROD_PID" "prod"

  local root_cmd
  root_cmd="$(printf '%q' "$ROOT")"
  local planner_args
  planner_args="$(shell_join "$@")"
  local executor_cmd="cd ${root_cmd} && ./scripts/run-dev.sh executor"
  local planner_cmd="cd ${root_cmd} && ./scripts/run-dev.sh planner${planner_args}"

  if ! command -v osascript >/dev/null 2>&1; then
    echo "cannot open Terminal automatically on this platform."
    echo "Open these two terminals manually:"
    printf '  %s\n' "$executor_cmd"
    printf '  %s\n' "$planner_cmd"
    return 0
  fi

  open_terminal "$executor_cmd"
  open_terminal "$planner_cmd"
  echo "dualai dev terminals opened"
}

executor() {
  ensure_env
  ensure_python_env
  stop_pid "$PROD_PID" "prod"
  exec .venv/bin/python -m dualai.cli executor --port "$PORT" --workdir "$ROOT" "$@"
}

planner() {
  ensure_env
  ensure_python_env
  if [ "${1:-}" != "--help" ] && [ "${1:-}" != "-h" ]; then
    wait_for_executor
  fi
  exec .venv/bin/python -m dualai.cli planner --control-port "$PORT" "$@"
}

watch() {
  ensure_env
  ensure_python_env
  exec .venv/bin/python -m dualai.cli watch "$@"
}

listener_pids() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true
  fi
}

stop_dev() {
  local stopped=0
  local pid
  for pid in $(listener_pids); do
    local command
    command="$(ps -p "$pid" -o command= 2>/dev/null || true)"
    case "$command" in
      *dualai.cli*executor*|*dualai\ executor*)
        echo "stopping dualai executor pid ${pid} on port ${PORT}"
        kill "$pid" 2>/dev/null || true
        stopped=1
        ;;
      *)
        echo "not stopping pid ${pid}; it is not a dualai executor: ${command}" >&2
        ;;
    esac
  done
  rm -f "$CONTROL_PORT_FILE" "$WATCH_PORT_FILE"
  if [ "$stopped" -eq 0 ]; then
    echo "no dualai executor listener found on port ${PORT}"
  fi
}

status() {
  local pids
  pids="$(listener_pids | tr '\n' ' ')"
  if [ -n "$pids" ] && control_port_matches; then
    echo "dev executor running on 127.0.0.1:${PORT} pid(s): ${pids}"
    return 0
  fi
  if [ -n "$pids" ]; then
    echo "port ${PORT} has listener pid(s): ${pids}, but ${CONTROL_PORT_FILE} does not match"
    return 1
  fi
  echo "dev stopped"
  return 1
}

case "${1:-start}" in
  start) shift || true; start "$@" ;;
  executor) shift || true; executor "$@" ;;
  planner) shift || true; planner "$@" ;;
  watch|logs) shift || true; watch "$@" ;;
  stop) stop_dev ;;
  status) status ;;
  help|-h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
