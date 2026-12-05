#!/usr/bin/env bash
# One command to set up and run TradeLab on http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")"
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY=$c; break; fi
done
[ -n "$PY" ] || { echo "Install Python 3.11 or newer (brew install python@3.12)"; exit 1; }
[ -f .env ] || cp .env.example .env
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q -r backend/requirements.txt
# Build the dashboard when it is missing or older than its source (for example after a git pull).
if [ ! -f frontend/dist/index.html ] || [ -n "$(find frontend/src frontend/index.html frontend/package.json -newer frontend/dist/index.html 2>/dev/null | head -1)" ]; then
  command -v npm >/dev/null || { echo "Install Node.js 22.12 or newer (https://nodejs.org), then run this again"; exit 1; }
  node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit((a===20&&b>=19)||(a===22&&b>=12)||a>22?0:1)' \
    || { echo "Node.js $(node --version) is too old to build the dashboard: install 22.12 or newer (https://nodejs.org)"; exit 1; }
  (cd frontend && npm install && npm run build)
fi
cd backend
exec ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${TRADELAB_PORT:-8000}"
