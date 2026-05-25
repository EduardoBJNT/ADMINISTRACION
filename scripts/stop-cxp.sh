#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$ROOT_DIR/.logs"
PID_FILE="$LOG_DIR/cxp.pid"
PORT="${PORT:-5070}"
APP_MATCH="${APP_MATCH:-backend/(serve|wsgi)\\.py|gunicorn.*backend\\.wsgi:app}"
LEGACY_PLIST="$HOME/Library/LaunchAgents/com.antigravity.cxp.plist"
WORKSPACE_PLIST="$ROOT_DIR/.launchd/com.antigravity.cxp.plist"

stop_by_port() {
  if command -v lsof >/dev/null 2>&1; then
    local pids
    pids="$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)"
    if [[ -n "${pids:-}" ]]; then
      for pid in $pids; do
        kill "$pid" 2>/dev/null || true
      done
      sleep 1
      if [[ -n "$(lsof -tiTCP:$PORT -sTCP:LISTEN 2>/dev/null || true)" ]]; then
        for pid in $pids; do
          kill -9 "$pid" 2>/dev/null || true
        done
      fi
    fi
  fi
}

stop_by_match() {
  if command -v pgrep >/dev/null 2>&1; then
    local pids
    pids="$(pgrep -f "$APP_MATCH" 2>/dev/null || true)"
    if [[ -n "${pids:-}" ]]; then
      for pid in $pids; do
        kill "$pid" 2>/dev/null || true
      done
      sleep 1
      pids="$(pgrep -f "$APP_MATCH" 2>/dev/null || true)"
      if [[ -n "${pids:-}" ]]; then
        for pid in $pids; do
          kill -9 "$pid" 2>/dev/null || true
        done
      fi
    fi
  fi
}

stop_launchagent() {
  if command -v launchctl >/dev/null 2>&1; then
    launchctl bootout gui/"$(id -u)"/com.antigravity.cxp >/dev/null 2>&1 || true
    launchctl bootout gui/"$(id -u)" "$WORKSPACE_PLIST" >/dev/null 2>&1 || true
    launchctl bootout gui/"$(id -u)" "$LEGACY_PLIST" >/dev/null 2>&1 || true
  fi
}

stop_launchagent

if [[ -f "$PID_FILE" ]]; then
  PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if [[ -z "${PID:-}" ]]; then
    rm -f "$PID_FILE"
    echo "PID invalido. Se limpio el archivo."
  elif kill -0 "$PID" 2>/dev/null; then
    kill "$PID" 2>/dev/null || true
    sleep 1
    if kill -0 "$PID" 2>/dev/null; then
      kill -9 "$PID" 2>/dev/null || true
    fi
    echo "CXP detenido (PID $PID)."
  else
    echo "El proceso $PID ya no estaba activo."
  fi
else
  echo "No hay PID registrado. Se detendran listeners y launchd si existen."
fi

stop_by_port
stop_by_match
rm -f "$PID_FILE"
