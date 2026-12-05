# Contributing to TradeLab

Thanks for helping. TradeLab is an educational paper-trading tool, so honesty matters more than features.

## Ground rules (a pull request that breaks one will not be merged)
- **No real order placement**, ever, and no code that could be switched on to place one.
- **No look-ahead.** A value at candle *i* may use candles 0..*i* only. Signals act at the *next* candle's open.
  Signals use finished candles only. Every strategy must pass the look-ahead tests in `tests/test_library.py`.
- **Demo, CSV and old data are never shown as live.**
- **No secrets** in code, tests, logs, error messages, screenshots or commits. Tests use fake servers and fake tokens.
- **No market data** in the repository (no Upstox candles, quotes or instrument lists). Tests make their own data.
- Never write "best", "sure" or "guaranteed" about a strategy. Say "did well in past tests".
- Plain words in the app, with a one-line help for every trading term. Meaning never depends on colour alone.

## Set up
Follow "Set up" in the README, then install the test tools:
```bash
.venv/bin/pip install -r backend/requirements-dev.txt
PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright .venv/bin/python -m playwright install chromium
cd frontend && npm install && npm run build
```
Frontend development with live reload: `cd frontend && npm run dev` (the API must run on port 8000).

## Before you open a pull request
1. Add or update a test for every backend change; add a browser test for every new screen or button.
2. Run everything: `cd backend && ../.venv/bin/python -m pytest tests tests_e2e`. All must pass.
   Never weaken, skip or delete a test to make it pass.
3. Check the app at 1440 px and 390 px wide, in the light and the dark theme.
4. Say in the pull request what you could not check (for example: "not tried with a real Upstox token").

## Where things live
See the table in the README. To add a data source, write a class with `candles()`, `quotes()` and `search()` in
`backend/app/providers.py`. To add a strategy idea, add it to `backend/app/library.py` as data plus a small function.

## Suggest a strategy without code
Open TradeLab, go to **Research → Add your strategy**, build it from rules and press **Suggest it to the project**.
It opens the *Strategy idea* issue form on GitHub, already filled in; you check it and press Submit.

## Public demo
Anything that saves must be refused on the public demo (`PUBLIC_DEMO=1`). A new route that writes is refused by
default; only routes listed in `backend/app/public.py` (`ALLOWED`) are open, and `tests/test_public.py` fails if
that list changes without the test changing too.
