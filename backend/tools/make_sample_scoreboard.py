"""Make app/sample_scoreboard.json: the sample scoreboard of the public demo.

    cd backend && ../.venv/bin/python tools/make_sample_scoreboard.py

DEMO DATA ONLY. It runs the real scoreboard code with a fake clock over the last few made-up demo days, in a
temporary database. It never reads a token and never touches backend/tradelab.db.
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="tradelab-sample-"))
# before any app module is imported: demo prices, no token, no alerts, a throwaway database
os.environ.update({"DATA_PROVIDER": "demo", "UPSTOX_ANALYTICS_TOKEN": "", "PUBLIC_DEMO": "", "TELEGRAM_ALERTS": "off",
                   "DB_PATH": str(TMP / "sample.db"), "TRADELAB_SECRETS_DIR": str(TMP / "secrets")})
sys.path.insert(0, str(HERE))

SYMBOLS = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "SBIN"]
DAYS = 5
TRADES_EACH = 10   # newest trades kept per strategy (the page shows summaries; this keeps the file small)


def build(symbols=SYMBOLS, n_days=DAYS, presets=None, out: Path | None = None) -> dict:
    import pandas as pd
    from app import config, forward, market, providers
    assert config.PROVIDER == "demo" and config.DB_PATH.parent == TMP and not config.UPSTOX_TOKEN
    frames = {s: providers.DemoProvider().candles(s, "5m", n_days + 4) for s in symbols}
    days = sorted(set(frames[symbols[0]].ts.dt.date))[-(n_days + 1):-1]   # whole days only

    class Clock:
        t = None

        def __call__(self):
            return self.t

    clock = Clock()
    clock.t = datetime.combine(days[0], market.OPEN, market.IST)
    frames = {s: df[df.ts.dt.date <= days[-1]] for s, df in frames.items()}

    def load(s, _interval, _n):
        df = frames[s]
        return df[df.ts <= pd.Timestamp(clock.t)].reset_index(drop=True)

    board = forward.Scoreboard(load, clock)
    board.configure(symbols, presets)
    for d in days:
        clock.t = datetime.combine(d, market.OPEN, market.IST)
        board.heartbeat()                                # awake at the open, so the night is not a gap
        t = clock.t + timedelta(minutes=5, seconds=10)
        while t.time() <= market.CLOSE.replace(minute=35):
            for m in range(5):                           # a heartbeat every minute, like the real 15-second loop
                clock.t = t - timedelta(minutes=4 - m)
                board.heartbeat()
            board.step()
            t += timedelta(minutes=5)
    view = board.view()
    kept: dict[str, int] = {}
    trades = []
    for tr in board.trades(limit=10**9):
        if kept.get(tr["preset"], 0) < TRADES_EACH:
            kept[tr["preset"]] = kept.get(tr["preset"], 0) + 1
            trades.append(tr)
    data = {"sample": {"from": str(days[0]), "to": str(days[-1]), "days": len(days), "stocks": symbols,
                       "words": (f"Sample scoreboard: made in advance on made-up demo prices for {len(days)} market days "
                                 f"({days[0]:%d %b} to {days[-1]:%d %b %Y}). Not live, not real, and it does not change.")},
            "view": view, "trades": trades, "daily": board.daily(), "daily_csv": board.daily_csv()}
    if out:
        out.write_text(json.dumps(data, separators=(",", ":"), default=str))
    return data


if __name__ == "__main__":
    target = HERE / "app" / "sample_scoreboard.json"
    d = build(out=target)
    print(f"Wrote {target} ({target.stat().st_size // 1024} kB): {len(d['view']['rows'])} strategies, "
          f"{len(d['trades'])} trades kept, {d['sample']['from']} to {d['sample']['to']}")
