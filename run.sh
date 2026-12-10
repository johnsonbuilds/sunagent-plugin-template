#!/usr/bin/env bash
#
# run.sh - start this domain app from a source checkout.
#
# Usage:
#   ./run.sh start [--harness <harness>]
#   ./run.sh restart [--harness <harness>]
#   ./run.sh stop
#   ./run.sh status
#   ./run.sh logs
#   ./run.sh sync
#
# Environment:
#   SUNAGENT_TEMPLATE_HOST   bind address (default 127.0.0.1)
#   SUNAGENT_TEMPLATE_PORT   port (default 8000)
#   AGENT_RUNTIME_HARNESS    default harness
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

HOST="${SUNAGENT_TEMPLATE_HOST:-127.0.0.1}"
PORT="${SUNAGENT_TEMPLATE_PORT:-8000}"
PID_FILE="$SCRIPT_DIR/.console.pid"
LOG_FILE="$SCRIPT_DIR/console.log"
DEFAULT_HARNESS="${AGENT_RUNTIME_HARNESS:-}"

has_uv() {
  command -v uv >/dev/null 2>&1
}

sanitize_proxy_env() {
  local name value scheme
  for name in all_proxy ALL_PROXY http_proxy HTTP_PROXY https_proxy HTTPS_PROXY; do
    value="${!name:-}"
    [[ -n "$value" ]] || continue
    scheme="${value%%://*}"
    case "${scheme,,}" in
      http|https) ;;
      *)
        echo "warning: ignoring unsupported proxy $name=$value" >&2
        unset "$name"
        ;;
    esac
  done
}

is_running() {
  [[ -f "$PID_FILE" ]] || return 1
  local pid
  pid="$(cat "$PID_FILE" 2>/dev/null)"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

cmd_sync() {
  if ! has_uv; then
    echo "error: uv not found (https://github.com/astral-sh/uv)" >&2
    return 1
  fi
  echo "syncing dependencies (uv sync) ..."
  uv sync || { echo "error: uv sync failed" >&2; return 1; }
}

cmd_start() {
  local harness="$DEFAULT_HARNESS"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --harness)
        [[ $# -ge 2 && -n "${2:-}" && "$2" != -* ]] || {
          echo "error: --harness needs a value" >&2; return 1; }
        harness="$2"
        shift 2
        ;;
      --harness=*)
        harness="${1#--harness=}"
        [[ -n "$harness" ]] || { echo "error: --harness needs a value" >&2; return 1; }
        shift
        ;;
      -h|--help)
        echo "usage: $0 start [--harness <harness>]"
        return 0
        ;;
      *)
        echo "error: unknown argument '$1'" >&2
        return 1
        ;;
    esac
  done

  if is_running; then
    echo "already running (PID: $(cat "$PID_FILE")), http://${HOST}:${PORT}"
    return 0
  fi

  cmd_sync || return 1
  sanitize_proxy_env

  local args=(--host "$HOST" --port "$PORT")
  [[ -n "$harness" ]] && args+=(--harness "$harness")
  echo "starting at http://${HOST}:${PORT} ..."
  if [[ -n "$harness" ]]; then
    AGENT_RUNTIME_HARNESS="$harness" nohup uv run --no-sync \
      sunagent-plugin-template "${args[@]}" >> "$LOG_FILE" 2>&1 &
  else
    nohup uv run --no-sync sunagent-plugin-template "${args[@]}" \
      >> "$LOG_FILE" 2>&1 &
  fi
  echo $! > "$PID_FILE"

  sleep 1
  if is_running; then
    echo "started (PID: $(cat "$PID_FILE")), http://${HOST}:${PORT}"
    echo "log: $LOG_FILE"
    return 0
  fi
  echo "error: failed to start; see $LOG_FILE" >&2
  rm -f "$PID_FILE"
  return 1
}

cmd_stop() {
  if ! is_running; then
    echo "not running"
    rm -f "$PID_FILE"
    return 0
  fi
  local pid
  pid="$(cat "$PID_FILE")"
  kill -TERM "$pid" 2>/dev/null || true
  local waited=0
  while [[ $waited -lt 15 ]]; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
    waited=$((waited + 1))
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL "$pid" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
  echo "stopped"
}

cmd_status() {
  if is_running; then
    echo "running (PID: $(cat "$PID_FILE")), http://${HOST}:${PORT}"
    echo "log: $LOG_FILE"
    return 0
  fi
  echo "not running"
  return 1
}

cmd_logs() {
  [[ -f "$LOG_FILE" ]] || { echo "no log at $LOG_FILE" >&2; return 1; }
  tail -n 100 -f "$LOG_FILE"
}

usage() {
  cat <<'EOF'
usage: ./run.sh <command> [options]

  start [--harness <harness>]    sync, then start in the background
  restart [--harness <harness>]  stop + start
  stop                           stop the app
  status                         show the running instance
  logs                           tail the log
  sync                           only run uv sync

environment:
  SUNAGENT_TEMPLATE_HOST         bind address (default 127.0.0.1)
  SUNAGENT_TEMPLATE_PORT         port (default 8000)
  AGENT_RUNTIME_HARNESS          default harness
EOF
}

case "${1:-}" in
  start)   shift; cmd_start "$@" ;;
  restart) shift; cmd_stop; cmd_start "$@" ;;
  stop)    shift; cmd_stop "$@" ;;
  status)  shift; cmd_status "$@" ;;
  logs)    shift; cmd_logs "$@" ;;
  sync)    shift; cmd_sync "$@" ;;
  -h|--help|help|"") usage ;;
  *) echo "error: unknown command '$1'" >&2; usage >&2; exit 1 ;;
esac
