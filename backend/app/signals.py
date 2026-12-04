"""Live signals from the user's chosen strategy, using only completed candles."""
import pandas as pd

from . import backtest, market, strategies


def _session_close(day) -> pd.Timedelta:
    """When that day's session ends (15:30 normally; a special session such as Muhurat has its own hours)."""
    hours = market.session(day) or (market.OPEN, market.CLOSE)
    return pd.Timedelta(hours=hours[1].hour, minutes=hours[1].minute)


def closed_only(df: pd.DataFrame, interval: str, now=None) -> pd.DataFrame:
    """Drop the candle that is still forming. A candle is finished when its end (cut short at the session's
    close) has passed. The session close comes from the exchange calendar, so special sessions work too."""
    now = now or market.now()
    if df.empty:
        return df.reset_index(drop=True)
    day = df.ts.dt.normalize()
    close = day + day.dt.date.map(_session_close)
    if interval == "1d":
        done = close <= now
    else:
        end = df.ts + pd.Timedelta(minutes=market.INTERVALS[interval])
        done = end.where(end < close, close) <= now
    return df[done].reset_index(drop=True)


def evaluate(df, interval, strategy, params=None, custom=None, overrides=None, now=None, filters=None) -> dict:
    now = now or market.now()
    s = backtest.settings(overrides)
    df = closed_only(df, interval, now)
    if len(df) < 30:
        return {"action": "NO DATA", "reason": "Fewer than 30 completed candles"}
    le, lx, se, sx = strategies.signals(df, strategy, params, custom, filters)
    last = df.iloc[-1]
    price = float(last.close)
    age = (now - last.ts).total_seconds() / 60 - market.INTERVALS[interval]
    action, direction = "WAIT", 0
    if le[-1]:
        action, direction = "BUY", 1
    elif se[-1] and s["allow_short"]:
        action, direction = "SHORT", -1
    elif lx[-1]:
        action = "SELL / EXIT LONG"
    elif sx[-1] and s["allow_short"]:
        action = "COVER SHORT"
    out = {"action": action, "price": price, "candle": last.ts.isoformat(),
           "stale": interval != "1d" and (not market.is_open(now) or age > 2 * market.INTERVALS[interval])}
    if direction:
        out.update(stop=round(price * (1 - direction * s["stop_pct"] / 100), 2),
                   target=round(price * (1 + direction * s["target_pct"] / 100), 2) if s["target_pct"] else None,
                   qty=backtest.position_size(s["capital"], price, s))
        if s["product"] == "intraday" and interval != "1d" and now.strftime("%H:%M") >= s["last_entry"]:
            out.update(action="WAIT", reason="Past the last entry time")
    return out
