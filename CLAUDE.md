# TradeLab

NSE strategy tester: FastAPI + SQLite backend, React (Vite) frontend. Paper trading only.

## Commands
- Run app: `bash start.sh` (http://127.0.0.1:8000)
- Tests: `cd backend && ../.venv/bin/python -m pytest`
- After frontend changes: `cd frontend && npm install && npm run build`

## Rules
- Never run git commands. The owner handles version control.
- Never read, print or edit `.env`. Never hard-code or log tokens.
- Never add real order placement.
- No look-ahead: a value at candle i uses only candles 0..i; signals fill at the next open.
- Signals use completed candles only.
- Keep demo/CSV data clearly labelled as not live.
- Add or update a test for every backend change and run all tests before saying it works.
- Say what you could not verify.

## Map
- backend/app/providers.py  data sources (class with candles() and quotes())
- backend/app/strategies.py strategies (add to REGISTRY)
- backend/app/backtest.py   engine; charges in charges.py
- backend/app/signals.py, paper.py, main.py (API)
- frontend/src/             dashboard
