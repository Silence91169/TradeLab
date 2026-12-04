# TradeLab

**Test trading rules on Indian (NSE) stocks with pretend money, and see honestly whether they work.**

![TradeLab home dashboard: market state, watchlist prices, live signals and the live scoreboard](docs/screenshots/home.png)

> **Please read.** Every screenshot here uses **made-up demo prices**, not real market data.
> TradeLab is for **education only**. It is **not investment advice**, and it **never places real orders**: there is no
> code in it that can. Results from tests or practice do not promise future results. Charges are estimates.

## What you can do

| | |
|---|---|
| ![Stock search with a live chart and a grid of popular stocks with prices](docs/screenshots/stock-picker.png) | ![Price chart with buy and sell marks and two moving-average lines](docs/screenshots/price-chart.png) |
| **Pick a stock.** Search by symbol or name (any NSE stock with real data) and see its chart and today's move. | **See every trade on the chart.** Buy and sell marks, plus the lines your rule uses. |
| ![Backtest result with profit after charges, trades, win rate, biggest drop and the money curve](docs/screenshots/backtest.png) | ![Strategy library with search, filters and ready-made strategy cards](docs/screenshots/strategy-library.png) |
| **Backtest a rule.** Result after charges, trade count, win rate, biggest drop and your money over time. | **Choose from a library** of 43 strategy ideas in 136 ready-made versions, each explained in plain words. |
| ![Strategy Finder results, tested on unseen days and compared with random coin-flip strategies](docs/screenshots/strategy-finder.png) | ![Live scoreboard ranking strategies by result after charges, with buy-and-hold and coin-flip comparisons](docs/screenshots/live-scoreboard.png) |
| **Find a strategy.** Tests every version on days it was not chosen on, and rejects results that look like luck. | **Live scoreboard.** Strategies trade pretend money on live prices from the moment you start, ranked after charges. |

<p align="center">
  <img src="docs/screenshots/phone-home.png" alt="TradeLab on a phone in the dark theme" width="300"><br>
  <em>Works on a phone, in a light or dark theme, and with the keyboard.</em>
</p>

Also included: **practise trades** by hand (position-size calculator, daily loss limit, journal), **watch signals** for
your rule on a watchlist (optional Telegram alerts), **compare** strategies side by side, and a **Learn** page that
explains every trading word.

## Quick start (from nothing)

You need:
- **Python 3.11 or newer**: check with `python3 --version` (macOS: `brew install python@3.12`)
- **Node.js 22.12 or newer** (or 20.19+): check with `node --version` (from [nodejs.org](https://nodejs.org), or `brew install node`)
- **Git**

```bash
git clone https://github.com/Silence91169/TradeLab.git
cd TradeLab
bash start.sh
```

Open **http://127.0.0.1:8000**. The first run takes a few minutes: `start.sh` creates a Python environment in `.venv`,
installs the packages, builds the dashboard and makes your own `.env` settings file from `.env.example`.
Stop with **Ctrl+C**; run `bash start.sh` again to restart.

TradeLab starts in **demo mode**: made-up prices, clearly labelled on every screen, so you can try everything without
an account.

### Connect real NSE data (optional, free with an Upstox account)

1. In **Upstox Developer Apps → Analytics**, press **Generate Token**. This Analytics Token is **read-only** (it cannot
   place orders) and is valid for **1 year**. Each account has one; generating a new one replaces the old one.
2. Open `.env` in a text editor and set:
   ```
   DATA_PROVIDER=upstox
   UPSTOX_ANALYTICS_TOKEN=<your token>
   ```
3. Restart (`Ctrl+C`, then `bash start.sh`). The yellow DEMO banner disappears.
4. Open **Help → Data**. During market hours (9:15 to 15:30 IST) the *Live price feed* should say **Live**. Press
   **Check my data** and follow [DATA_CHECK.md](DATA_CHECK.md) once to compare prices with your broker.

Never share or commit your token. `.env` is ignored by git.

**Telegram alerts (optional, off by default):** create a bot with @BotFather and send it one message. Then set
`TELEGRAM_ALERTS=on`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env` and restart. To check it, go to
**Practise → Watch signals** and press **Send a test message**.

## How it stays honest

- **No look-ahead.** An indicator value at candle *i* uses only candles 0 to *i*. Signals use finished candles only and
  fill at the **next** candle's open. Every strategy is tested for this.
- **Real costs.** Every trade pays estimated NSE charges (brokerage, STT, exchange, SEBI, stamp duty, GST) and
  slippage. Intraday positions are squared off at 15:15. Results are shown after charges.
- **Luck checks.** The Strategy Finder picks strategies on earlier days and judges them on later, unseen days
  (walk-forward). A strategy is kept only if it beats what the luckiest of 1,000 random coin-flip strategies makes on
  the same days. Its trades must also pass a statistical test that gets stricter the more strategies were tried.
  On random prices, where there is nothing to find, it showed no winner in 100 daily and 40 five-minute trial runs.
  The tests allow at most 7% and 3 of 40 (`backend/tests/test_finder_null.py`).
- **No back-filling.** The live scoreboard counts only trades from after you start it. A signal that arrives late
  cannot open a trade, and any time TradeLab was off during market hours is marked as a gap.
- **Fair comparisons.** Every strategy is shown next to buy-and-hold and a random coin-flip strategy. The scoreboard
  says *Too early to judge* until a strategy has 20 market days and 100 trades. TradeLab never calls a strategy
  "best" or "sure".
- **Clear data labels.** Demo and file data are never shown as live. A price is only called live when it came from
  the live feed, during market hours, less than a minute ago. Price data is checked for gaps, bad candles and
  split-like jumps.

### Limits
- The live WebSocket feed follows the official Upstox V3 documentation and is tested with messages made from the
  official schema and a fake server, but **this repository's tests never use a real token**. Check it with yours
  (Help → Data).
- Candles built from live ticks can differ slightly from the exchange's. After every reconnect TradeLab fetches the
  finished minutes again from Upstox, and those replace the live-built ones.
- Charges are estimates: compare them with a real contract note.
- The Upstox docs do not say whether old prices are adjusted for splits and bonuses; TradeLab warns on split-like jumps.
- Holidays come from Upstox's holiday API; in demo mode only weekends are known.
- There is no login. The server only answers on this computer (127.0.0.1); do not put it on the internet.
- This repository ships **no market data**. Upstox data is for your own use: check Upstox's terms before showing it
  to anyone, and SEBI rules before sharing signals.

## Tech stack

- **Backend:** Python 3.11+, FastAPI, SQLite, pandas and NumPy, websockets (Upstox Market Data Feed V3, protobuf decoded in pure Python)
- **Frontend:** React 19, Vite 8, lightweight-charts 5
- **Tests:** pytest, and Playwright (Chromium) for the browser
- **Data:** Upstox REST and WebSocket APIs (read-only Analytics Token), CSV files, or built-in demo prices

## Architecture

```mermaid
flowchart LR
  WS["Upstox WebSocket<br/>live ticks"] --> FEED["feed.py<br/>finished 1-minute candles,<br/>reconnects, catch-up"]
  REST["Upstox REST<br/>history, quotes, holidays"] --> PROV
  FEED --> PROV["providers.py<br/>Upstox / CSV / Demo"]
  PROV --> Q["quality.py<br/>data checks"]
  Q --> STRAT["strategies.py + library.py<br/>43 ideas, 136 presets"]
  STRAT --> BT["backtest.py + charges.py"]
  STRAT --> FIND["finder.py<br/>walk-forward, luck checks"]
  STRAT --> SIG["signals.py<br/>finished candles only"]
  STRAT --> FWD["forward.py<br/>live scoreboard"]
  BT --> API["main.py<br/>FastAPI on 127.0.0.1"]
  FIND --> API
  SIG --> API
  FWD --> API
  PAPER["paper.py<br/>practise trades"] --> API
  DB[("SQLite")] <--> FWD
  DB <--> PAPER
  API --> UI["React dashboard<br/>frontend/"]
```

The live scoreboard (`forward.py`) uses the same bar-by-bar trading logic as the backtest, and a test checks that both
give the same trades on the same candles.

## Project structure

```
TradeLab/
├── start.sh                 one command to set up and run
├── .env.example             settings template (copied to .env, which git ignores)
├── backend/
│   ├── app/
│   │   ├── main.py          the API
│   │   ├── providers.py     data sources: Upstox, CSV, Demo
│   │   ├── feed.py          Upstox live feed (WebSocket)
│   │   ├── strategies.py    strategy signals
│   │   ├── library.py       strategy ideas and presets
│   │   ├── indicators.py    indicators (no look-ahead)
│   │   ├── backtest.py      backtest engine
│   │   ├── charges.py       estimated NSE charges
│   │   ├── finder.py        Strategy Finder
│   │   ├── forward.py       live scoreboard
│   │   ├── signals.py       live signals
│   │   ├── paper.py         practise trades
│   │   ├── quality.py       price data checks
│   │   ├── market.py        trading hours and holidays
│   │   ├── notify.py        Telegram alerts
│   │   └── jobs.py, db.py, config.py
│   ├── tests/               backend tests
│   └── tests_e2e/           browser tests (Playwright)
├── frontend/src/            React dashboard
└── docs/screenshots/        README images (demo data)
```

## Tests

```bash
.venv/bin/pip install -r backend/requirements-dev.txt
PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright .venv/bin/python -m playwright install chromium
(cd frontend && npm install && npm run build)
cd backend && ../.venv/bin/python -m pytest tests tests_e2e
```

**1,291 tests:** 1,211 backend tests and 80 browser tests (the browser tests run at laptop and phone widths). The backend
tests include hand-calculated trades and charges, no-look-ahead checks for every strategy, and a whole replayed
market day through a fake live feed with disconnects. They use demo data and fake servers only, never a real token.
A GitHub Actions workflow (`.github/workflows/tests.yml`) runs the same tests on every push, with no secrets.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)

## Author

**Shitanshu Kumar Singh** · GitHub: [@Silence91169](https://github.com/Silence91169)

## Disclaimer

TradeLab is an educational tool. It is not investment advice, not a recommendation to buy or sell anything, and not a
broker. It never places real orders. Results from tests, practice or the scoreboard are pretend and do not promise
future results. You alone are responsible for any real trading decision.
