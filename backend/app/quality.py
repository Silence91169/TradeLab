"""Data checks: missing, duplicate, out-of-order and impossible candles, and jumps that look like a split or
bonus. Every problem is put into plain words for the user. Impossible candles are removed (they would break
every calculation) and the user is told how many; nothing else is changed.
"""
import math

import pandas as pd

from . import market

# A price that suddenly becomes 1/2, 1/3, 1/5, 1/10 ... (split) or 1/1.5, 1/2 ... (bonus) of itself.
SPLIT_RATIOS = [1.25, 4 / 3, 1.5, 2, 2.5, 3, 4, 5, 10]
BIG_JUMP = 0.20      # NSE price bands are at most 20% a day, so a bigger overnight jump is suspicious
NEAR = 0.04          # within 4% of a split ratio


def unordered(batch) -> bool:
    """True if a batch of rows goes neither forwards nor backwards in time (some rows out of order)."""
    ts = pd.to_datetime(pd.Series([r[0] for r in batch]), utc=True)
    return len(ts) > 2 and not (ts.is_monotonic_increasing or ts.is_monotonic_decreasing)


def bad_rows(df: pd.DataFrame) -> pd.Series:
    """Candles that cannot exist: missing or non-positive prices, high below low, open/close outside high-low."""
    p = df[["open", "high", "low", "close"]]
    return (p.isna().any(axis=1) | (p <= 0).any(axis=1) | df.volume.isna() | (df.volume < 0)
            | (df.high < df.low) | (df.high < p[["open", "close"]].max(axis=1))
            | (df.low > p[["open", "close"]].min(axis=1)))


def _expected(day, interval: str, upto=None) -> list:
    hours = market.session(day)
    if not hours:
        return []
    start = pd.Timestamp.combine(day, hours[0]).tz_localize(market.IST)
    end = pd.Timestamp.combine(day, hours[1]).tz_localize(market.IST)
    if upto is not None:
        end = min(end, upto)
    step = pd.Timedelta(minutes=market.INTERVALS[interval])
    # bars are aligned to 09:15; a bar counts once it has fully finished
    first = pd.Timestamp.combine(day, market.OPEN).tz_localize(market.IST)
    first = first + math.ceil(max(0, (start - first) / step)) * step
    out, t = [], first
    while t + step <= end:
        out.append(t)
        t += step
    return out


def _dates(items, n=3) -> str:
    items = list(items)
    more = f" and {len(items) - n} more" if len(items) > n else ""
    return ", ".join(str(x) for x in items[:n]) + more


def check(df: pd.DataFrame, interval: str, now=None, raw: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """Return (cleaned candles, report). The report lists problems in plain words."""
    now = now or market.now()
    raw = raw or {}
    issues = []

    def add(kind, words, count, serious=False):
        issues.append({"kind": kind, "words": words, "count": int(count), "serious": serious})

    if raw.get("duplicates"):
        add("duplicate", f"{raw['duplicates']} candle time(s) came twice. TradeLab kept the last copy.", raw["duplicates"])
    if raw.get("out_of_order"):
        add("order", "Some candles arrived out of time order. TradeLab sorted them by time.", raw["out_of_order"])
    if df.empty:
        return df, {"ok": not issues, "issues": issues, "removed": 0, "candles": 0, "first": None, "last": None}

    bad = bad_rows(df)
    if bad.any():
        when = df.ts[bad].dt.strftime("%Y-%m-%d %H:%M")
        add("impossible", f"{int(bad.sum())} impossible candle(s) (for example a high below the low, or a price of 0) "
            f"were removed: {_dates(when)}. Results near these times may be wrong.", bad.sum(), serious=True)
        df = df[~bad].reset_index(drop=True)
    if df.empty:
        return df, {"ok": False, "issues": issues, "removed": int(bad.sum()), "candles": 0, "first": None, "last": None}

    days = df.ts.dt.date
    if interval == "1d":
        have = set(days)
        want = [d.date() for d in pd.date_range(days.iloc[0], min(days.iloc[-1], now.date()))
                if market.is_trading_day(d.date())]
        missing = [d for d in want if d not in have and d < now.date()]
        if missing:
            add("missing", f"{len(missing)} trading day(s) have no candle: {_dates(missing)}."
                + ("" if market.calendar_status(now.date())["known"] else " Some may be holidays (holidays are not loaded)."),
                len(missing))
        closed = [d for d in have if not market.is_trading_day(d)]
        if closed:
            add("closed_day", f"{len(closed)} candle(s) on days NSE was closed: {_dates(sorted(closed))}.", len(closed))
    else:
        short, outside, extra_total = [], 0, 0
        ts_set = set(df.ts)
        for day, part in df.groupby(days):
            want = _expected(day, interval, upto=now if day == now.date() else None)
            if not want:
                outside += len(part)
                continue
            gaps = [t for t in want if t not in ts_set]
            if gaps:
                short.append((day, len(gaps)))
            hours = market.session(day)
            lo = pd.Timestamp.combine(day, hours[0]).tz_localize(market.IST) - pd.Timedelta(minutes=market.INTERVALS[interval])
            hi = pd.Timestamp.combine(day, hours[1]).tz_localize(market.IST)
            extra_total += int(((part.ts < lo) | (part.ts >= hi)).sum())
        if short:
            total = sum(n for _, n in short)
            add("missing", f"{total} candle(s) missing inside market hours on {len(short)} day(s): "
                f"{_dates(f'{d} ({n})' for d, n in short)}. Indicators skip over the gap.", total)
        if outside:
            add("closed_day", f"{outside} candle(s) on days NSE was closed (weekend or holiday).", outside)
        if extra_total:
            add("outside_hours", f"{extra_total} candle(s) outside market hours (09:15–15:30).", extra_total)

    # Overnight jumps: first open of a day against the last close of the day before.
    daily = df.groupby(days).agg(open=("open", "first"), close=("close", "last"))
    prev_close = daily.close.shift(1)
    ratio = (prev_close / daily.open).dropna()
    splits, jumps = [], []
    for d, r in ratio.items():
        move = abs(math.log(r))
        if move < math.log(1 + BIG_JUMP):
            continue
        near = [s for s in SPLIT_RATIOS if abs(r / s - 1) < NEAR]
        (splits if near and r > 1 else jumps).append((d, r, near[0] if near else None))
    if splits:
        add("split", "The price fell to about "
            + _dates(f"1/{s:g} of the day before on {d}" for d, r, s in splits)
            + ". That looks like a split or bonus that is NOT adjusted in this data. Results across that date are wrong: "
            "test only the days after it, or use adjusted data.", len(splits), serious=True)
    if jumps:
        add("jump", f"Very big overnight jump(s), more than {BIG_JUMP:.0%}: "
            + _dates(f"{d} ({(1 / r - 1):+.0%})" for d, r, _ in jumps)
            + ". Check these days against your broker’s chart.", len(jumps), serious=True)

    flat = int((df[["open", "high", "low", "close"]].nunique(axis=1).eq(1) & df.volume.eq(0)).sum())
    if flat and flat > 0.2 * len(df):
        add("no_trades", f"{flat} candle(s) have no volume and no price change. The stock may be thinly traded.", flat)

    return df, {"ok": not issues, "issues": issues, "removed": int(bad.sum()),
                "candles": len(df), "first": df.ts.iloc[0].isoformat(), "last": df.ts.iloc[-1].isoformat()}


def words(report: dict) -> list[str]:
    return [i["words"] for i in report.get("issues", [])]

