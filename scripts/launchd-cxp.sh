#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$ROOT_DIR/.logs"
PID_FILE="${PID_FILE:-$LOG_DIR/cxp.pid}"
PORT="${PORT:-5070}"
HOST="${HOST:-127.0.0.1}"
DB_PATH="${DB_PATH:-$ROOT_DIR/data/cxp_data.db}"

mkdir -p "$LOG_DIR" "$ROOT_DIR/data"

cd "$ROOT_DIR"
if [[ ! -x .venv/bin/python3 ]]; then
  python3 -m venv .venv
fi

./.venv/bin/python3 -c "import flask, dotenv" >/dev/null 2>&1 || {
  echo "CXP: faltan dependencias en .venv. Ejecuta una sola vez: pip install -r requirements.txt"
  exit 1
}

rm -f "$PID_FILE"

exec env \
  HOST="$HOST" \
  PORT="$PORT" \
  DB_PATH="$DB_PATH" \
  PID_FILE="$PID_FILE" \
  ./.venv/bin/python3 backend/serve.py
