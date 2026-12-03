# How to work on TradeLab with Claude

## Who does what
| Tool | Use it for |
|---|---|
| Claude app (chat) | Plan a feature, write the prompt, review results, explain concepts |
| Claude Code | Edit this folder, run tests, fix errors |
| You | Run the app, compare with your broker, git commits, keep keys secret |

Loop: plan -> prompt -> build -> test -> review -> commit (one feature at a time).

## Set up Claude Code
Needs a paid Claude plan or Console API credits.
- Easiest: Claude desktop app -> Code tab -> open `~/dev/tradelab`.
- Terminal: `curl -fsSL https://claude.ai/install.sh | bash`, then `cd ~/dev/tradelab && claude`.
It reads `CLAUDE.md` in this folder for the project rules.

## Connect the free data API (Upstox)
1. Run `bash start.sh` once; it creates `.env`. Stop it with Ctrl+C.
2. Upstox Developer Apps -> Analytics tab -> generate the Analytics Token (read-only, 1 year).
3. `open -e .env`, set `DATA_PROVIDER=upstox` and `UPSTOX_ANALYTICS_TOKEN=<token>`, save.
4. `bash start.sh`. The DEMO banner should be gone.
Never paste the token into any chat or commit it.

## Prompts for the Claude app

### Plan a feature
    I'm building TradeLab (FastAPI + SQLite + React, NSE, paper trading only).
    I want: <feature>. Ask me up to 3 questions, then give: scope, files likely touched,
    edge cases, how I will test it, and one prompt I can paste into Claude Code.
    Keep it small enough to finish in one session.

### Review a plan
    Here is a plan: <paste>. Find what is wrong or missing: look-ahead bias, stale data,
    unrealistic fills, security, untested parts. Rank by risk.

### Check a backtest result
    Strategy: <rules>. Symbol, candle, days: <...>. Metrics: <paste>.
    What could make this look better than it is? What test would prove me wrong?

## Prompts for Claude Code

### 1. Understand the project (start here)
    Read CLAUDE.md and the backend. Explain how a candle goes from Upstox to a signal on screen.
    Do not change anything.

### 2. Verify real data
    I set DATA_PROVIDER=upstox. Start the app and call /api/candles and /api/quotes for RELIANCE.
    Do not open .env. Report errors or odd data, find the cause, fix it with a test.

### 3. Fix a bug
    Bug: <what I did, what I expected, what happened, error text>.
    Reproduce it first with a failing test, then fix it, then run all tests.

### 4. Add a strategy
    Add <name> to strategies.py with parameters <...>. Rules: <...>.
    It must pass the no-look-ahead test. Plan first and wait for my OK.

### 5. Add another free data source
    Add a Fyers (or Angel One) provider next to UpstoxProvider. Read their current official docs
    first. Read keys from .env, add them to .env.example, test with a fake server.

### 6. Before hosting
    Plan login, HTTPS and secret handling for private hosting. List the risks. No code yet.

## Test checklist (market hours, 9:15-15:30)
- [ ] DEMO banner is gone
- [ ] Last price and 5m candles match the broker chart for 4 stocks
- [ ] Signal appears only after a candle closes
- [ ] Paper trade opens, shows P&L and closes
- [ ] One backtest trade checked by hand, including charges
- [ ] Wrong symbol and no internet show a clear error
