"""Indicators. Every value at row i uses only rows 0..i (no look-ahead)."""
import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    down = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    out = 100 - 100 / (1 + up / down.replace(0, np.nan))
    return out.mask((down == 0) & (up > 0), 100.0)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df.close.shift()
    tr = pd.concat([df.high - df.low, (df.high - prev).abs(), (df.low - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def vwap(df: pd.DataFrame) -> pd.Series:
    """Resets every trading day."""
    day = df.ts.dt.date
    typical = (df.high + df.low + df.close) / 3
    return (typical * df.volume).groupby(day).cumsum() / df.volume.groupby(day).cumsum().replace(0, np.nan)


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0) -> pd.Series:
    """Returns +1 (up trend), -1 (down trend), 0 while warming up."""
    a = atr(df, n).to_numpy()
    mid = ((df.high + df.low) / 2).to_numpy()
    close = df.close.to_numpy()
    trend = np.zeros(len(df))
    upper = lower = np.nan
    for i in range(len(df)):
        if np.isnan(a[i]):
            continue
        u, l = mid[i] + mult * a[i], mid[i] - mult * a[i]
        if np.isnan(upper):
            upper, lower, trend[i] = u, l, 1
            continue
        new_upper = u if u < upper or close[i - 1] > upper else upper
        new_lower = l if l > lower or close[i - 1] < lower else lower
        if trend[i - 1] >= 0:
            trend[i] = -1 if close[i] < new_lower else 1
        else:
            trend[i] = 1 if close[i] > new_upper else -1
        upper, lower = new_upper, new_lower
    return pd.Series(trend, index=df.index)
