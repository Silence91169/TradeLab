# TradeLab

Test trading strategies on NSE stocks: backtesting, live signals and paper trading.
Your own FastAPI + SQLite backend and a React dashboard. It never places real orders.

## Run
    bash start.sh        # then open http://127.0.0.1:8000
Starts in **demo** mode with made-up prices.

## Real data
1. Open an Upstox account, then Upstox Developer Apps -> Analytics tab -> generate an Analytics Token.
2. In `.env` set `DATA_PROVIDER=upstox` and `UPSTOX_ANALYTICS_TOKEN=...`
3. Restart. The yellow DEMO banner should disappear.
4. Compare a few prices and candles with your broker's chart before trusting anything.

## Features
- Strategies: EMA crossover, RSI reversion, VWAP trend, opening range breakout, Supertrend, custom rules
- Backtest: next-candle fills, stop/target, 15:15 square-off, slippage, estimated charges
- Parameter test with unseen-data check
- Live signal scanner with stop, target, quantity and browser alerts
- Paper trading journal, CSV import, saved strategies

## Limits
- The Upstox connector is tested only against a fake server. Verify it with your token.
- "Live" means REST polling every 30 s on completed candles, not a tick stream. Not for scalping.
- Exchange holidays are not known. Splits and bonuses are not adjusted by this app.
- Charges are estimates (`backend/app/charges.py`). Check them against a contract note.
- Backtests are one symbol at a time.
- Demo results mean nothing: the prices are random.

## Before hosting
There is **no login**, and the server only answers `localhost` requests on purpose.
Before putting it online: add authentication, HTTPS and your domain to `allowed_hosts` in
`backend/app/main.py`, keep the token in the host's secrets, and keep it private. Check Upstox's
terms before showing their data to anyone else, and SEBI rules before sharing signals with others.

## Code map
    backend/app/providers.py   data sources (add another broker here)
    backend/app/strategies.py  strategies and custom rules
    backend/app/backtest.py    backtest engine
    backend/app/signals.py     live signals
    backend/app/paper.py       paper trading
    backend/app/main.py        API
    frontend/src/              React dashboard
Tests: `cd backend && ../.venv/bin/python -m pytest`
Frontend development: `cd frontend && npm install && npm run dev`
