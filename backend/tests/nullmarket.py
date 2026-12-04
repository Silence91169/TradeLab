"""Pure random-walk prices: no rule can have a real edge here, so every Finder 'winner' is a false one."""
import numpy as np
import pandas as pd

from app import market


def random_daily(seed: int, days: int, vol: float = 0.018) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    ts = pd.bdate_range("2020-01-01", periods=days).tz_localize(market.IST)
    close = 500 * np.exp(np.cumsum(rng.normal(0, vol, days)))
    opened = np.r_[500, close[:-1]] * np.exp(rng.normal(0, vol / 4, days))
    wick = np.abs(rng.normal(0, vol / 2, (2, days)))
    return pd.DataFrame({"ts": ts, "open": opened, "high": np.maximum(opened, close) * (1 + wick[0]),
                         "low": np.minimum(opened, close) * (1 - wick[1]), "close": close,
                         "volume": rng.integers(1e5, 1e6, days).astype(float)})


def random_intraday(seed: int, days: int, step: int = 5, vol: float = 0.0016) -> pd.DataFrame:
    """`step`-minute bars, 09:15-15:30, a random walk that carries on overnight with a random gap."""
    rng = np.random.default_rng(seed)
    per_day = 375 // step
    dates = pd.bdate_range("2026-01-01", periods=days)
    ts = [pd.Timestamp.combine(d.date(), market.OPEN).tz_localize(market.IST) + pd.Timedelta(minutes=step * i)
          for d in dates for i in range(per_day)]
    n = len(ts)
    r = rng.normal(0, vol, n)
    r[::per_day] += rng.normal(0, vol * 4, days)  # overnight gap
    close = 500 * np.exp(np.cumsum(r))
    opened = close / np.exp(r)
    wick = np.abs(rng.normal(0, vol / 2, (2, n)))
    return pd.DataFrame({"ts": ts, "open": opened, "high": np.maximum(opened, close) * (1 + wick[0]),
                         "low": np.minimum(opened, close) * (1 - wick[1]), "close": close,
                         "volume": rng.integers(1000, 60000, n).astype(float)})


def finder_on_random(job: tuple) -> dict:
    """Run the Strategy Finder on one random series (a top-level function, so it can run in another process)."""
    from app import finder
    interval, seed, days = job
    df = random_daily(seed, days) if interval == "1d" else random_intraday(seed, days)
    r = finder.find(df, interval, {}, f"RANDOM{seed}")
    return {"seed": seed, "shown": [x["name"] for x in r["shown"]], "bar": r["luck"]["bar"], "tested": r["tested"]}
