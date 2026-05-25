#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export FLASK_ENV=development
export PORT="${PORT:-5070}"
export DB_PATH="${DB_PATH:-./data/cxp_data.db}"
export HOST="${HOST:-127.0.0.1}"
python3 -m flask --app backend/app.py run --host "$HOST" --port "$PORT" --debug
