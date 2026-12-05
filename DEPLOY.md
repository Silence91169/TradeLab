# Host the TradeLab public demo

This puts a **demo-only** TradeLab on the internet, so people can try it without installing anything.

What the public demo is (it is the `PUBLIC_DEMO=1` mode, switched on in the `Dockerfile`):

- **Made-up demo prices only.** It never reads, stores or accepts an Upstox token, and refuses any request that
  carries one. Live data only works when someone runs TradeLab on their own computer (Help → Get live data).
- **Nothing shared is saved.** Practise trades, saved setups, safety limits, CSV import, Telegram alerts and
  starting or resetting the scoreboard are switched off on the server and say "Available when you run it yourself".
  Visitors can read, backtest, compare, run the Finder and keep their own strategies in their own browser.
- **A sample scoreboard** made in advance on made-up prices, clearly labelled as a sample.
- **Limits** so one visitor cannot use it all up (see [Settings](#settings)), runs that other visitors cannot see or
  stop, no API docs, no internal error text, and security headers on every answer.
- A fresh, empty database on every start. Nothing needs to be kept, so a free instance without a disk is fine.

## Render (checked against Render's docs, December 2026)

You need a GitHub account with the TradeLab repository (yours or a fork) and a Render account.

1. In the Render dashboard, click **New > Web Service**.
2. Choose **Git Provider** and connect your GitHub account if you have not yet. Render can deploy a public or a
   private repository that your account can reach. Pick the TradeLab repository.
3. Set **Language** to **Docker**. Render then builds the `Dockerfile` in the repository root (leave
   *Dockerfile Path* as it is). Leave *Docker Command* empty: the `Dockerfile` already starts the server.
4. Pick an instance type. **Free** works for a demo (see [Free instances](#free-instances)).
5. Environment variables: none are needed. The `Dockerfile` sets `PUBLIC_DEMO=1` and `DATA_PROVIDER=demo`, and
   TradeLab answers on the service's `onrender.com` address by itself (Render gives it in
   `RENDER_EXTERNAL_HOSTNAME`). **Never add `UPSTOX_ANALYTICS_TOKEN` or Telegram settings here.** The demo ignores
   them, but they should not be on a public server at all.
6. Click **Deploy web service** and wait for the build to finish. Open the `https://….onrender.com` address and
   check the yellow **DEMO DATA** banner.

Port: Render sends traffic to the port in the `PORT` variable (10000 unless you change it), and the app must listen
on `0.0.0.0`. The `Dockerfile` does both.

To change a setting later: open the service, click **Environment**, then **Edit** and **Add variable**, and choose
**Save, rebuild, and deploy** (or **Save and deploy**).

### Your own domain

Add the domain in Render, then add the variable `PUBLIC_HOSTS=your.domain` (several: comma separated). TradeLab
only answers on host names it knows; that stops some attacks on sites without a login.

### Health check

Without a health check path, Render checks that the port is open, which is enough. If you want one, use `/healthz`
(Settings → Health Checks → Edit). This was **not tested on Render**: if deploys fail their health check, clear the
path again. One possible cause is that the checker uses a host name TradeLab does not know.

### Free instances

From Render's docs: a free web service **spins down after 15 minutes without traffic** and takes about a minute to
wake up. It has 0.1 CPU and 512 MB of memory, its files are lost on every restart or deploy, and Render may restart
it at any time. All of that is fine for this demo, but long runs are slow: the Strategy Finder can take several
minutes on 0.1 CPU. A paid instance makes it faster.

## Settings

All optional. Set them as environment variables.

| Variable | Default | What it does |
|---|---|---|
| `PUBLIC_HOSTS` | (none) | Extra host names to answer on, for example your own domain. |
| `TRUSTED_PROXY_HOPS` | `1` in the Dockerfile | How many proxies in front of the app add to `X-Forwarded-For`. The visitor's address for the limits is taken that many places from the right. Use `0` when nothing is in front (for example `docker run` on your own machine). |
| `PUBLIC_MAX_DAYS` | `60` | Most days with intraday candles. |
| `PUBLIC_MAX_DAILY_DAYS` | `750` | Most days with daily candles. |
| `PUBLIC_MAX_STOCKS` | `10` | Most stocks in one comparison, scan or screen. |
| `PUBLIC_MAX_JOBS` | `2` | Long runs (Finder, compare across stocks) at once, for everyone. Each visitor may have one. |
| `PUBLIC_JOB_SECONDS` | `600` | A long run is stopped after this many seconds. |
| `PUBLIC_RATE_PER_MINUTE` | `240` | API requests per visitor address per minute. |
| `PUBLIC_HEAVY_PER_MINUTE` | `30` | Of those, tests, charts, comparisons and runs. |
| `PUBLIC_MAX_BUSY` | `4` | Tests being worked on at once, for everyone; more get "busy, try again". |
| `PUBLIC_MAX_BODY` | `32000` | Largest request body in bytes. |

The limits live in memory, so a restart clears them. That is fine for a demo, not for anything that matters.

**Not checked on Render:** which `X-Forwarded-For` entry Render's proxy adds. Its docs do not say. With the default
of `1`, TradeLab uses the last entry. If every visitor seems to share one limit (they all get "Too many requests"
together), Render probably has more than one proxy in front: raise `TRUSTED_PROXY_HOPS`.

## Run the public demo on your own computer

Without Docker:

```bash
cd backend
PUBLIC_DEMO=1 ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

With Docker:

```bash
docker build -t tradelab-demo .
docker run --rm -p 10000:10000 -e TRUSTED_PROXY_HOPS=0 tradelab-demo
```

Then open <http://localhost:10000>.

## The sample scoreboard

The public demo shows `backend/app/sample_scoreboard.json` instead of a live scoreboard. It is made by the real
scoreboard code, replayed candle by candle on made-up demo prices in a temporary database:

```bash
cd backend && ../.venv/bin/python tools/make_sample_scoreboard.py
```

It takes about ten minutes. It never reads a token and never touches your own database.
