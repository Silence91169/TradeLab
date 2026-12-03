Goal: make TradeLab so simple that a 10-year-old can understand every screen, make it look
polished, and find and fix bugs. Follow CLAUDE.md. Never run git commands, never open .env,
never add real order placement, and work only inside this folder.

First
1. Run the tests, start the app, and install Playwright with Chromium inside .venv
   (add it to a new backend/requirements-dev.txt).
2. Screenshot every tab at 1440px and 390px wide, look at the screenshots, and list the
   problems ranked by how much they confuse a first-time user.

Design
- Simple mode by default; move leverage, slippage, grid search and custom rules under "Advanced".
- Plain words, with a one-line explanation beside each term (stop loss, target, drawdown).
- Guided flow: pick a stock -> pick a strategy -> test it -> practise with paper money.
- Signals say "Your rule says BUY", never "buy now". Use words and icons, not colour alone.
- Results start with one plain sentence, e.g. "In this test you would have lost Rs 500",
  and warn when there are too few trades to judge.
- Clear loading, empty and error states that say what to do next.
- Consistent spacing, type and colours; works on phone and laptop; keyboard accessible.
- Keep the DEMO DATA banner, the "not advice" note and the estimate labels.

Loop (at most 5 rounds)
- Fix the worst problems, add or update tests, then run all backend tests, build the frontend,
  and run browser tests that click through every tab, including bad input and backend offline.
- Screenshot again and review as a first-time user.
- Do not delete or weaken a test to make it pass. Do not change backtest results or charge
  rules without telling me why.

Stop when all tests pass, there are no console errors, every button works, nothing overflows
at 390px, and a round finds no serious problem; or after 5 rounds.
Then report: what changed, what you tested, what you could not verify, and what is still weak.
