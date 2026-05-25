#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST_PATH="$ROOT_DIR/.launchd/com.antigravity.cxp.plist"
HOME_PLIST="$HOME/Library/LaunchAgents/com.antigravity.cxp.plist"

launchctl bootout gui/"$(id -u)"/com.antigravity.cxp >/dev/null 2>&1 || true
launchctl bootout gui/"$(id -u)" "$PLIST_PATH" >/dev/null 2>&1 || true
launchctl bootout gui/"$(id -u)" "$HOME_PLIST" >/dev/null 2>&1 || true
rm -f "$PLIST_PATH"

echo "LaunchAgent eliminado: $PLIST_PATH"
