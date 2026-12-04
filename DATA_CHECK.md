# Checking that TradeLab's data is right

TradeLab can check a lot by itself (press **Data → Check my data**). Some things only you can check, by
comparing with your broker. Do this once when you switch to real data, and again after any big change.
Nothing in this file needs your token, and **Check my data** never shows it.

## What TradeLab checks by itself
| Check | What it does | Where |
|---|---|---|
| Source and time of every price | Each price says where it came from (Demo, CSV, Upstox), the time, and **live** or **not live**. Demo and CSV are never live. Upstox is live only while NSE is open. | `providers.py` `quotes()` |
| Missing candles | Counts bars missing inside market hours (intraday) or trading days with no candle (daily). | `quality.py` |
| Duplicates and order | Counts candle times that came twice (keeps the last) and candles out of time order (sorts them). | `providers.frame`, `quality.py` |
| Impossible candles | High below low, open/close outside high–low, price 0 or less, negative volume. These are removed, and you are told how many and when. | `quality.py` |
| Candles on closed days or outside 09:15–15:30 | Reported. | `quality.py` |
| Splits and bonuses | An overnight fall to about 1/1.25, 1/1.5, 1/2, 1/3, 1/4, 1/5 or 1/10 is flagged as a probable **unadjusted** split or bonus. Other jumps of more than 20% are flagged too. | `quality.py` |
| Holidays and special sessions | Loaded from the Upstox market-holidays API (the exchange calendar), saved, and refreshed weekly. Never typed in by hand. Without real data only weekends are known, and the app says so. | `market.py`, `providers.load_calendar` |
| Rate limits | At most 20 calls a second, 250 a minute and 1,000 per 30 minutes: half of Upstox's documented limits. Retries after 429 and 5xx errors with 1, 2 and 4 s waits (or what Retry-After says, at most 10 s). | `providers.RateLimiter`, `UpstoxProvider._get` |
| Cache | Calendar pieces that are fully in the past (half months for minute candles, years for daily) are saved in SQLite and never asked for again. Today's candles always come fresh. Empty answers are never saved. | `UpstoxProvider._cached` |

## Upstox facts used (from the official docs, read on 2026-12-04)
- Historical candles: `GET https://api.upstox.com/v3/historical-candle/{instrument_key}/{unit}/{interval}/{to_date}/{from_date}`.
  1–15 minute candles: at most 1 month per call, from January 2022. Above 15 minutes: 1 quarter per call.
  Days: 1 decade per call, from January 2000. Candles come newest first: `[time, open, high, low, close, volume, oi]`.
- Today's candles: `GET https://api.upstox.com/v3/historical-candle/intraday/{instrument_key}/{unit}/{interval}`.
- Last price: `GET https://api.upstox.com/v3/market-quote/ltp?instrument_key=a,b` (up to 500 keys). The answer has **no trade time**,
  so TradeLab shows the time it **fetched** the price.
- Limits: 50 a second, 500 a minute and 2,000 per 30 minutes. Going over gives HTTP 429 (UDAPI10005). Repeated breaches can
  suspend access.
- Token: TradeLab uses the **Analytics Token**, sent as `Authorization: Bearer …`. It is read-only (no trading) and valid
  for **1 year** from when it is made; only one exists per account, so making a new one replaces the old one.
  (The "3:30 am next day" expiry in the docs is for the daily OAuth access token, which TradeLab does not use.)
  A wrong, replaced or expired token gives HTTP 401 / UDAPI100050, and TradeLab then tells you to make a new one.
- Holidays: `GET https://api.upstox.com/v2/market/holidays`. Each entry has a date, a type (TRADING_HOLIDAY, SETTLEMENT_HOLIDAY,
  SPECIAL_TIMING), the closed exchanges, and the open exchanges with start and end times.
- Live feed (Market Data Feed V3): `GET https://api.upstox.com/v3/feed/market-data-feed/authorize` gives a one-time
  `authorized_redirect_uri` (wss://). The subscription is JSON sent as a **binary** frame:
  `{"guid", "method": "sub", "data": {"mode": "full", "instrumentKeys": [...]}}`. Answers are protobuf `FeedResponse`
  messages from the official `MarketDataFeed.proto` (V3); the first is `market_info`. `ltpc.ltt` is the trade time in
  epoch milliseconds and `vtt` the volume traded today. Standard accounts get 2 connections; "full" mode allows up to
  2,000 instruments. The server pings when idle. The Analytics Token page lists "Websocket" among the read-only APIs it
  can use, but the docs do not name the feed endpoints explicitly, so check 7 below.
- **Adjusted for splits and bonuses?** The docs do not say. TradeLab therefore warns on split-like jumps (see above), and you
  should run check 4 below.

## What you must check by hand (about 15 minutes)
Use real data (`DATA_PROVIDER=upstox` in `.env`) and open your broker's chart next to TradeLab.

1. **Check my data.** Press it. Every line should show ✓ or ?, and none should show ✕. "Market holidays" should name the next NSE
   holiday. Compare it with NSE's official holiday circular for this year (nseindia.com → Resources → Exchange
   communication → Holidays). If they differ, trust NSE and tell the developer.
2. **Last price.** During market hours, compare the RELIANCE price in step 1 with your broker app. It should match to within a few
   paise and be a few seconds old. It must say **live**. After 15:30 it must say **not live**.
3. **Candles.** In step 3, test RELIANCE for 2 days with 5-minute candles. Pick 3 candles in the chart (for example 09:15,
   12:00 and 15:25 yesterday). Compare their open, high, low, close and volume with your broker's 5-minute chart. They should
   match. Volume may differ a little between sources.
4. **Splits and bonuses.** Pick a stock that split or gave a bonus in the last few years. With daily candles and enough days to
   cover that date, run step 3 or Check my data for it:
   - If TradeLab warns "looks like a split or bonus that is NOT adjusted", the history is **not adjusted**. Results across that
     date are wrong.
   - If there is no warning and the old prices match your broker's *adjusted* chart, the history is adjusted.
   Write down what you found here: ______________________
5. **Wrong token.** Stop TradeLab, change one letter of the token in .env, start it and press Check my data. It must say
   Upstox did not accept the token and explain how to fix it. It must not show the token. Put the right token back.
6. **Rate limit.** Run the Strategy Finder on 1-minute candles for 30 days, then Check my data. "Upstox requests this run" should
   stay well under the limits shown, and no error should appear.

7. **Live feed (Monday, during market hours).** Open Help → Data. *Live price feed* must say **Live · last tick
   HH:MM:SS** with a time a few seconds old, and the header must say the same. If it says "Reconnecting" with an
   error such as 401/403, the Analytics Token is not accepted by the feed: TradeLab keeps working through REST every
   30 seconds (prices then say **not live** in the feed chip). Tell the developer what the error says.
8. **Feed candles vs broker.** After 10:00, open Research → Pick a stock with 1-minute candles. Compare three finished
   1-minute candles with your broker's 1-minute chart. Open/high/low/close should match closely; volume may differ a
   little (candles built from ticks). Minutes fetched again after a reconnect come from REST and should match exactly.
9. **Pull the network cable (or turn Wi-Fi off) for a minute, then back on.** The feed must show Reconnecting, then
   Live again; Help → Data shows one more reconnect, and the scoreboard keeps going without a gap (a gap is only
   marked when TradeLab itself was off or the computer slept).

## Tests
`backend/tests/test_feed.py` checks the feed decoder against messages made with the official proto, and replays a
whole market day through a fake WebSocket with disconnects, a silent spell, late and repeated ticks.
`backend/tests/test_phase4.py` covers the REST checks above with fake servers (httpx MockTransport) and a made-up token. The owner's
token is never used in tests, and every test switches real alerts off.
