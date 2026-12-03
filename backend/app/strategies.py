"""A strategy returns four boolean series: long entry/exit and short entry/exit."""
import numpy as np
import pandas as pd

from . import indicators as ind


def crossed_above(a, b) -> pd.Series:
    b = b if isinstance(b, pd.Series) else pd.Series(b, index=a.index)
    return (a > b) & (a.shift() <= b.shift())


def crossed_below(a, b) -> pd.Series:
    return crossed_above(-a, -b)


def ema_cross(df, p):
    fast, slow = ind.ema(df.close, p["fast"]), ind.ema(df.close, p["slow"])
    up, down = crossed_above(fast, slow), crossed_below(fast, slow)
    return up, down, down, up


def rsi_reversion(df, p):
    r = ind.rsi(df.close, p["period"])
    mid = pd.Series(50.0, index=df.index)
    return (crossed_above(r, p["oversold"]), crossed_above(r, mid),
            crossed_below(r, p["overbought"]), crossed_below(r, mid))


def vwap_trend(df, p):
    v, e = ind.vwap(df), ind.ema(df.close, p["ema"])
    up, down = crossed_above(df.close, v), crossed_below(df.close, v)
    return up & (df.close > e), down, down & (df.close < e), up


def orb(df, p):
    """Opening range breakout. The range is only usable after it has fully formed."""
    day = df.ts.dt.date
    minute = (df.ts.dt.hour * 60 + df.ts.dt.minute) - (9 * 60 + 15)
    inside = minute < p["minutes"]
    high = df.high.where(inside).groupby(day).transform("max").where(~inside)
    low = df.low.where(inside).groupby(day).transform("min").where(~inside)
    up = (df.close > high) & ~(df.close.shift() > high)
    down = (df.close < low) & ~(df.close.shift() < low)
    return up, down, down, up


def supertrend_flip(df, p):
    t = ind.supertrend(df, p["period"], p["multiplier"])
    up, down = (t == 1) & (t.shift() == -1), (t == -1) & (t.shift() == 1)
    return up, down, down, up


REGISTRY = {
    "ema_cross": ("EMA crossover", ema_cross, {"fast": 9, "slow": 21}),
    "rsi_reversion": ("RSI mean reversion", rsi_reversion, {"period": 14, "oversold": 30, "overbought": 70}),
    "vwap_trend": ("VWAP trend (intraday)", vwap_trend, {"ema": 20}),
    "orb": ("Opening range breakout (intraday)", orb, {"minutes": 15}),
    "supertrend": ("Supertrend flip", supertrend_flip, {"period": 10, "multiplier": 3.0}),
}

OPERANDS = ["close", "open", "high", "low", "volume", "vwap", "ema", "sma", "rsi", "atr", "value"]
OPERATORS = [">", "<", "crosses_above", "crosses_below"]


def operand(df, spec: dict) -> pd.Series:
    kind, n = spec.get("type"), int(spec.get("period") or 14)
    if n < 1:
        raise ValueError("Period must be at least 1")
    if kind in ("close", "open", "high", "low", "volume"):
        return df[kind]
    if kind == "value":
        return pd.Series(float(spec.get("value", 0)), index=df.index)
    if kind == "vwap":
        return ind.vwap(df)
    if kind == "atr":
        return ind.atr(df, n)
    if kind in ("ema", "sma", "rsi"):
        return getattr(ind, kind)(df.close, n)
    raise ValueError(f"Unknown operand: {kind}")


def rules(df, conditions: list[dict]) -> pd.Series:
    """All conditions must be true. An empty list never fires. No eval() anywhere."""
    if not conditions:
        return pd.Series(False, index=df.index)
    out = pd.Series(True, index=df.index)
    for c in conditions:
        a, b, op = operand(df, c["left"]), operand(df, c["right"]), c["op"]
        if op == ">":
            out &= a > b
        elif op == "<":
            out &= a < b
        elif op == "crosses_above":
            out &= crossed_above(a, b)
        elif op == "crosses_below":
            out &= crossed_below(a, b)
        else:
            raise ValueError(f"Unknown operator: {op}")
    return out


def signals(df: pd.DataFrame, strategy: str, params: dict | None = None, custom: dict | None = None):
    if strategy == "custom":
        custom = custom or {}
        out = [rules(df, custom.get(k, [])) for k in ("long_entry", "long_exit", "short_entry", "short_exit")]
    else:
        if strategy not in REGISTRY:
            raise ValueError(f"Unknown strategy: {strategy}")
        _, fn, defaults = REGISTRY[strategy]
        p = {**defaults, **(params or {})}
        p = {k: (type(defaults[k])(v) if k in defaults else v) for k, v in p.items()}
        if any(v <= 0 for v in p.values()):
            raise ValueError("Parameters must be positive")
        out = fn(df, p)
    return [np.asarray(s.fillna(False), dtype=bool) for s in out]
