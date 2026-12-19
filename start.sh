#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

if ! "$PYTHON_BIN" -c "import flask, serial" >/dev/null 2>&1; then
  echo "[SETUP] Installing Flask and PySerial..."
  "$PYTHON_BIN" -m pip install -r requirements.txt
fi

echo "[START] Launching Soil Sense Dashboard at http://127.0.0.1:5000 ..."
exec "$PYTHON_BIN" launch.py
