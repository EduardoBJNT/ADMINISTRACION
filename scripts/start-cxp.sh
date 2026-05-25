#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$ROOT_DIR/.logs"
PID_FILE="$LOG_DIR/cxp.pid"
PORT="${PORT:-5070}"
HOST="${HOST:-127.0.0.1}"
DB_PATH="${DB_PATH:-$ROOT_DIR/data/cxp_data.db}"
APP_MATCH="${APP_MATCH:-backend/(serve|wsgi)\\.py|gunicorn.*backend\\.wsgi:app}"

mkdir -p "$LOG_DIR" "$ROOT_DIR/data"

cleanup_port() {
  if command -v lsof >/dev/null 2>&1; then
    local pids
    pids="$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)"
    if [[ -n "${pids:-}" ]]; then
      for pid in $pids; do
        kill "$pid" 2>/dev/null || true
      done
      sleep 1
    fi
  fi
}

cleanup_stale_pid() {
  rm -f "$PID_FILE"
}

cleanup_by_match() {
  if command -v pgrep >/dev/null 2>&1; then
    local pids
    pids="$(pgrep -f "$APP_MATCH" 2>/dev/null || true)"
    if [[ -n "${pids:-}" ]]; then
      for pid in $pids; do
        kill "$pid" 2>/dev/null || true
      done
      sleep 1
    fi
  fi
}

wait_for_listener() {
  local tries=0
  while [[ $tries -lt 15 ]]; do
    if command -v lsof >/dev/null 2>&1; then
      local listener
      listener="$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null | tail -n 1 || true)"
      if [[ -n "${listener:-}" ]]; then
        echo "$listener"
        return 0
      fi
    fi
    sleep 1
    tries=$((tries + 1))
  done
  return 1
}

if command -v lsof >/dev/null 2>&1; then
  EXISTING_LISTENER="$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null | tail -n 1 || true)"
  if [[ -n "${EXISTING_LISTENER:-}" ]]; then
    echo "$EXISTING_LISTENER" > "$PID_FILE"
    echo "CXP ya esta corriendo en http://$HOST:$PORT (PID $EXISTING_LISTENER)"
    exit 0
  fi
fi

if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "${OLD_PID:-}" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "CXP ya esta corriendo con PID $OLD_PID"
    exit 0
  fi
fi

cd "$ROOT_DIR"
if [[ ! -x .venv/bin/python3 ]]; then
  python3 -m venv .venv
fi
./.venv/bin/python3 -c "import flask, dotenv" >/dev/null 2>&1 || {
  echo "CXP: faltan dependencias en .venv. Ejecuta una sola vez: pip install -r requirements.txt"
  exit 1
}

cleanup_port
cleanup_by_match
cleanup_stale_pid

nohup env \
  HOST="$HOST" \
  PORT="$PORT" \
  DB_PATH="$DB_PATH" \
  PID_FILE="$PID_FILE" \
  ./.venv/bin/python3 backend/serve.py \
  > "$LOG_DIR/cxp.out.log" 2> "$LOG_DIR/cxp.err.log" &

NEW_PID=$!
LISTENER_PID="$(wait_for_listener || true)"
if [[ -n "${LISTENER_PID:-}" ]]; then
  echo "$LISTENER_PID" > "$PID_FILE"
  echo "CXP iniciado en http://$HOST:$PORT (PID $LISTENER_PID)"
  exit 0
fi

if [[ -f "$PID_FILE" ]]; then
  SAVED_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "${SAVED_PID:-}" ]] && kill -0 "$SAVED_PID" 2>/dev/null; then
    echo "CXP iniciado en http://$HOST:$PORT (PID $SAVED_PID, listener pendiente)"
    exit 0
  fi
fi

if ! kill -0 "$NEW_PID" 2>/dev/null; then
  echo "CXP no pudo iniciar. Revisa $LOG_DIR/cxp.err.log"
  exit 1
fi

echo "$NEW_PID" > "$PID_FILE"
echo "CXP iniciado en http://$HOST:$PORT (PID $NEW_PID, listener pendiente)"
