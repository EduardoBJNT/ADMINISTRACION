#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPTS_DIR="$ROOT_DIR/scripts"
LAUNCH_AGENTS_DIR="$HOME/Library/LaunchAgents"
PLIST_PATH="$LAUNCH_AGENTS_DIR/com.antigravity.cxp.plist"
WORKSPACE_PLIST="$ROOT_DIR/.launchd/com.antigravity.cxp.plist"
STOP_SCRIPT="$SCRIPTS_DIR/stop-cxp.sh"
STATUS_SCRIPT="$SCRIPTS_DIR/status-cxp.sh"
LAUNCH_COMMAND='cd "'"$ROOT_DIR"'"; [[ -x .venv/bin/python3 ]] || python3 -m venv .venv; ./.venv/bin/python3 -c "import flask, dotenv" || { echo "CXP: faltan dependencias en .venv. Ejecuta pip install -r requirements.txt una vez."; exit 1; }; exec env HOST=127.0.0.1 PORT=5070 DB_PATH="'"$ROOT_DIR"'/data/cxp_data.db" PID_FILE="'"$ROOT_DIR"'/.logs/cxp.pid" ./.venv/bin/python3 backend/serve.py'

mkdir -p "$LAUNCH_AGENTS_DIR" "$ROOT_DIR/.launchd" "$ROOT_DIR/.logs" "$ROOT_DIR/data"

cat > "$WORKSPACE_PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.antigravity.cxp</string>

  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>-lc</string>
    <string>$LAUNCH_COMMAND</string>
  </array>

  <key>RunAtLoad</key>
  <true/>

  <key>KeepAlive</key>
  <true/>

  <key>WorkingDirectory</key>
  <string>/tmp</string>

  <key>StandardOutPath</key>
  <string>$ROOT_DIR/.logs/launchd.out.log</string>

  <key>StandardErrorPath</key>
  <string>$ROOT_DIR/.logs/launchd.err.log</string>

  <key>EnvironmentVariables</key>
  <dict>
    <key>PORT</key>
    <string>5070</string>
    <key>HOST</key>
    <string>127.0.0.1</string>
    <key>DB_PATH</key>
    <string>$ROOT_DIR/data/cxp_data.db</string>
    <key>PID_FILE</key>
    <string>$ROOT_DIR/.logs/cxp.pid</string>
  </dict>
</dict>
</plist>
PLIST

cp "$WORKSPACE_PLIST" "$PLIST_PATH"
plutil -lint "$PLIST_PATH" >/dev/null

launchctl bootout gui/"$(id -u)"/com.antigravity.cxp >/dev/null 2>&1 || true
launchctl bootout gui/"$(id -u)" "$PLIST_PATH" >/dev/null 2>&1 || true
launchctl bootstrap gui/"$(id -u)" "$PLIST_PATH"
launchctl enable gui/"$(id -u)"/com.antigravity.cxp >/dev/null 2>&1 || true

echo "LaunchAgent instalado: $PLIST_PATH"
echo "Comandos utiles:"
echo "  $STATUS_SCRIPT"
echo "  $STOP_SCRIPT"
echo "  launchctl bootout gui/$(id -u)/com.antigravity.cxp"
echo "  launchctl bootstrap gui/$(id -u) $PLIST_PATH"
