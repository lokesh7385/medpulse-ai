#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export DEV_MODE="${DEV_MODE:-true}"
export ENABLE_DEMO_MODE="${ENABLE_DEMO_MODE:-true}"

trap 'kill 0' EXIT

(
  cd "$ROOT_DIR/backend"
  uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
) &

(
  cd "$ROOT_DIR/frontend"
  npm run dev -- --host 127.0.0.1 --port 5173
) &

wait
