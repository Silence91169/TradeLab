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
[ -f frontend/dist/index.html ] || (cd frontend && npm install && npm run build)
cd backend
exec ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
