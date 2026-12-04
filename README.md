# TradeLab

Find, test and practise trading rules on NSE (India) stocks with **pretend money**.
TradeLab runs on your own computer: a Python (FastAPI + SQLite) server and a React dashboard in your browser.

> **Education only. Not investment advice. TradeLab never places real orders**: there is no code that can.
> Past or pretend results do not promise future results. Charges are estimates.

![Home dashboard (demo data)](docs/screenshots/home-1440-light.png)

## What it does
- **Live scoreboard (forward test).** Pick up to 10 stocks. Every strategy you choose (by default all 133 that
  can trade intraday) trades pretend money from the moment you start it, on finished candles, with next-candle
  fills, stop loss, target, the 3:15 pm square-off, slippage and charges. It is ranked against buy-and-hold and a
  random coin-flip strategy, and says *too early to judge* until it has 20 market days and 100 trades.
  Everything is saved, so a restart loses nothing, and any time the app was off during market hours is marked.
- **Live prices** through the Upstox Market Data Feed (WebSocket), with automatic reconnects, catch-up of missed
  candles and REST polling as a fallback. A price is only called *live* when it really is.
- **Backtests** of 43 strategy ideas (136 presets) with honest rules: signals use finished candles only and fill at
  the next candle's open.
- **Strategy Finder** that tests every preset on a stock using walk-forward windows and rejects results that
  look like luck.
- **Practise trades** by hand, with a position size calculator, daily loss limit and journal.
- Light and dark themes; works on a phone (390 px) and a laptop; keyboard friendly.

| Stock search and live chart | Live scoreboard |
|---|---|
| ![Chart](docs/screenshots/pick-a-stock-1440-light.png) | ![Scoreboard](docs/screenshots/live-scoreboard-1440-dark.png) |

All screenshots use **made-up demo prices**.

## Set up (from nothing)
You need macOS, Linux or Windows (WSL) with:
- **Python 3.11 or newer** — check with `python3 --version` (macOS: `brew install python@3.12`)
- **Node.js 22.12 or newer** (or 20.19+) — check with `node --version` (from nodejs.org, or `brew install node`)
- **Git**

```bash
git clone <this repository's URL> tradelab
cd tradelab
bash start.sh
```
Open **http://127.0.0.1:8000**. The first run takes a few minutes: `start.sh` makes a Python environment in
`.venv`, installs the packages, builds the dashboard and creates your own `.env` file from `.env.example`.
Stop it with **Ctrl+C**; run `bash start.sh` again to restart.

It starts in **demo mode**: made-up prices, clearly labelled, so you can learn safely without any account.

### Real NSE data (optional, free with an Upstox account)
1. Open an Upstox account. In **Upstox Developer Apps → Analytics**, press **Generate Token**.
   The Analytics Token is **read-only** (it cannot place orders) and is valid for **1 year**. Only one exists per
   account: generating a new one replaces the old one.
2. Open `.env` in a text editor and set:
   ```
   DATA_PROVIDER=upstox
   UPSTOX_ANALYTICS_TOKEN=<your token>
   ```
3. Restart (`Ctrl+C`, then `bash start.sh`). The yellow DEMO banner disappears.
4. Open **Help → Data**: the *Live price feed* panel should say *Live* during market hours (9:15–15:30 IST).
   Press **Check my data** and follow [DATA_CHECK.md](DATA_CHECK.md) to compare prices with your broker once.

Never share, paste or commit your token. `.env` is ignored by git.

### Telegram alerts (optional, off by default)
Create a bot with @BotFather, send it one message, then set `TELEGRAM_ALERTS=on`, `TELEGRAM_BOT_TOKEN` and
`TELEGRAM_CHAT_ID` in `.env` and restart. **Practise → Watch signals → Send a test message** checks it.

## How it fits together
```
 Upstox WebSocket ──ticks──► feed.py ──finished 1-minute candles──► SQLite (live_minutes)
        │ (drops)              │ reconnect + REST catch-up                │
 Upstox REST ◄────────────── providers.py ◄─────────────────────────────┘
   history, quotes,           (Upstox / CSV / Demo, same interface, rate limited, cached)
   holidays                          │ candles, checked by quality.py
                                     ▼
          strategies.py + library.py (43 ideas, 136 presets) ──signals──► backtest.py (one bar at a time)
                                     │                                         ▲ same bar logic
                                     ▼                                         │
            forward.py (live scoreboard, SQLite) ◄──────────────────── signals.py (finished candles only)
                                     │
                       main.py (FastAPI, localhost only) ──► frontend/ (React + Vite, lightweight-charts)
```
| File | What it does |
|---|---|
| `backend/app/providers.py` | Data sources (`candles()`, `quotes()`, `search()`): Upstox, CSV, Demo |
| `backend/app/feed.py` | Upstox Market Data Feed V3 client: protobuf decoding, candles from ticks, reconnects |
| `backend/app/forward.py` | Live scoreboard (forward test) |
| `backend/app/library.py`, `strategies.py` | Strategy ideas and presets |
| `backend/app/backtest.py`, `charges.py` | Backtest engine and estimated NSE charges |
| `backend/app/finder.py` | Strategy Finder (walk-forward, luck checks) |
| `backend/app/signals.py`, `paper.py` | Live signals and practise trades |
| `backend/app/quality.py`, `market.py` | Data checks, trading hours and holidays |
| `backend/app/main.py` | The API |
| `frontend/src/` | The dashboard |

## Tests
```bash
.venv/bin/pip install -r backend/requirements-dev.txt
PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright .venv/bin/python -m playwright install chromium
(cd frontend && npm install && npm run build)
cd backend && ../.venv/bin/python -m pytest tests tests_e2e
```
`tests/` are backend tests (fake servers and fake clocks only; a real token is never used). `tests_e2e/` drive the
dashboard in Chromium at 1440 and 390 px. The same run happens on every push in GitHub Actions, without secrets.

## Limits (read these)
- **Not verified against the real Upstox feed in this repository's tests.** The WebSocket client follows the official
  V3 docs and proto, and is tested with messages made by the official proto and a fake server. Check it yourself with
  your token (Help → Data, and DATA_CHECK.md).
- A tick stream is not every trade: candles built from ticks can differ slightly from the exchange's. After every
  reconnect TradeLab fetches finished minutes again through REST, and REST always wins.
- The scoreboard decides on finished candles. It is for intraday and swing rules, not scalping.
- Splits and bonuses: the Upstox docs do not say whether history is adjusted; TradeLab warns on split-like jumps.
- Charges are estimates (`charges.py`). Compare with a real contract note.
- NSE holidays come from the Upstox holiday API; without real data only weekends are known.
- There is no login. The server only answers requests from this computer. Do not put it on the internet as is.
- Upstox market data is for your own use: check Upstox's terms before showing it to anyone else, and SEBI rules
  before sharing signals. This repository ships no Upstox data.

## Contributing and licence
See [CONTRIBUTING.md](CONTRIBUTING.md). MIT licence: see [LICENSE](LICENSE).

## Disclaimer
TradeLab is an educational tool. It is not investment advice, not a recommendation to buy or sell anything, and
not a broker. It never places real orders. Results from tests, practice or the scoreboard are pretend and do not
promise future results. You alone are responsible for any real trading decision.
