#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$ROOT_DIR/.logs"
PID_FILE="$LOG_DIR/cxp.pid"
PORT="${PORT:-5070}"
APP_MATCH="${APP_MATCH:-backend/(serve|wsgi)\\.py|gunicorn.*backend\\.wsgi:app}"

ACTIVE_BY_PORT=""
if command -v lsof >/dev/null 2>&1; then
  ACTIVE_BY_PORT="$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null | tail -n 1 || true)"
fi

if [[ -n "${ACTIVE_BY_PORT:-}" ]]; then
  mkdir -p "$LOG_DIR"
  echo "$ACTIVE_BY_PORT" > "$PID_FILE"
  echo "CXP activo. Listener en puerto $PORT con PID: $ACTIVE_BY_PORT"
  echo "PID registrado actualizado: $ACTIVE_BY_PORT"
elif [[ -f "$PID_FILE" ]]; then
  PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -n "${PID:-}" ]] && kill -0 "$PID" 2>/dev/null; then
    echo "CXP activo. PID: $PID"
  else
    echo "CXP detenido. PID stale en archivo."
  fi
else
  echo "CXP detenido (sin PID)."
fi

if command -v lsof >/dev/null 2>&1; then
  LISTEN="$(lsof -nP -iTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "$LISTEN" ]]; then
    echo "Puerto $PORT en escucha:"
    echo "$LISTEN"
  else
    echo "Puerto $PORT sin listener."
  fi
fi

if command -v pgrep >/dev/null 2>&1; then
  MATCHES="$(pgrep -af "$APP_MATCH" 2>/dev/null || true)"
  if [[ -n "${MATCHES:-}" ]]; then
    echo "Coincidencias del servidor:"
    echo "$MATCHES"
  fi
fi

if command -v launchctl >/dev/null 2>&1; then
  if launchctl print gui/"$(id -u)"/com.antigravity.cxp >/dev/null 2>&1; then
    echo "LaunchAgent cargado: com.antigravity.cxp"
  fi
fi

if [[ -n "${ACTIVE_BY_PORT:-}" ]]; then
  exit 0
fi

if [[ ! -f "$PID_FILE" ]]; then
  exit 0
fi

PID="$(cat "$PID_FILE" 2>/dev/null || true)"
if [[ -n "${PID:-}" ]] && kill -0 "$PID" 2>/dev/null; then
  echo "PID registrado activo: $PID"
else
  echo "PID stale en archivo."
fi
