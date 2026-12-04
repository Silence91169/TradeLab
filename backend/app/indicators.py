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


def supertrend_bands(df: pd.DataFrame, n: int = 10, mult: float = 3.0) -> tuple[pd.Series, pd.Series]:
    """Trend (+1 up, -1 down, 0 while warming up) and the Supertrend line drawn on the chart."""
    a = atr(df, n).to_numpy()
    mid = ((df.high + df.low) / 2).to_numpy()
    close = df.close.to_numpy()
    trend = np.zeros(len(df))
    line = np.full(len(df), np.nan)
    upper = lower = np.nan
    for i in range(len(df)):
        if np.isnan(a[i]):
            continue
        u, l = mid[i] + mult * a[i], mid[i] - mult * a[i]
        if np.isnan(upper):
            upper, lower, trend[i] = u, l, 1
            line[i] = lower
            continue
        new_upper = u if u < upper or close[i - 1] > upper else upper
        new_lower = l if l > lower or close[i - 1] < lower else lower
        if trend[i - 1] >= 0:
            trend[i] = -1 if close[i] < new_lower else 1
        else:
            trend[i] = 1 if close[i] > new_upper else -1
        upper, lower = new_upper, new_lower
        line[i] = lower if trend[i] == 1 else upper
    return pd.Series(trend, index=df.index), pd.Series(line, index=df.index)


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0) -> pd.Series:
    """Returns +1 (up trend), -1 (down trend), 0 while warming up."""
    return supertrend_bands(df, n, mult)[0]


def crossed_above(a, b) -> pd.Series:
    b = b if isinstance(b, pd.Series) else pd.Series(b, index=a.index)
    return (a > b) & (a.shift() <= b.shift())


def crossed_below(a, b) -> pd.Series:
    return crossed_above(-a, -b)


# --- more indicators for the strategy library. Same rule: value i uses rows 0..i only. ---------

def _safe_div(a, b):
    out = a / b.where(b != 0)
    return out.replace([np.inf, -np.inf], np.nan)


def macd(s: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[pd.Series, pd.Series]:
    """MACD line (fast EMA - slow EMA) and its signal line (EMA of the MACD line)."""
    line = ema(s, fast) - ema(s, slow)
    return line, line.ewm(span=signal, adjust=False, min_periods=signal).mean()


def stochastic(df: pd.DataFrame, k: int = 14, d: int = 3) -> tuple[pd.Series, pd.Series]:
    """%K: where the close sits in the last k candles' range (0-100). %D: its d-candle average."""
    low, high = df.low.rolling(k).min(), df.high.rolling(k).max()
    pk = 100 * _safe_div(df.close - low, high - low)
    return pk, pk.rolling(d).mean()


def bollinger(s: pd.Series, n: int = 20, width: float = 2.0) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Middle (n-candle average) and bands `width` standard deviations above and below."""
    mid, sd = s.rolling(n).mean(), s.rolling(n).std(ddof=0)
    return mid, mid + width * sd, mid - width * sd


def cci(df: pd.DataFrame, n: int = 20) -> pd.Series:
    tp = (df.high + df.low + df.close) / 3
    mean = tp.rolling(n).mean()
    dev = tp.rolling(n).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True)
    return _safe_div(tp - mean, 0.015 * dev)


def adx(df: pd.DataFrame, n: int = 14) -> tuple[pd.Series, pd.Series, pd.Series]:
    """+DI, -DI and ADX with Wilder smoothing."""
    up, down = df.high.diff(), -df.low.diff()
    plus = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    plus[df.high.diff().isna()] = np.nan
    minus[df.low.diff().isna()] = np.nan
    tr = atr(df, n)
    smooth = lambda x: x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()  # noqa: E731
    pdi, mdi = 100 * _safe_div(smooth(plus), tr), 100 * _safe_div(smooth(minus), tr)
    dx = 100 * _safe_div((pdi - mdi).abs(), pdi + mdi)
    return pdi, mdi, smooth(dx)


def psar(df: pd.DataFrame, step: float = 0.02, top: float = 0.2) -> tuple[pd.Series, pd.Series]:
    """Parabolic SAR dots and trend (+1 dots below price, -1 dots above)."""
    high, low = df.high.to_numpy(float), df.low.to_numpy(float)
    n = len(df)
    sar, trend = np.full(n, np.nan), np.zeros(n)
    if n < 2:
        return pd.Series(sar, index=df.index), pd.Series(trend, index=df.index)
    up = high[1] >= high[0]
    ep = high[1] if up else low[1]
    s, af = (low[0] if up else high[0]), step
    for i in range(1, n):
        if i > 1:
            s = s + af * (ep - s)
            # the dot may not sit inside the last two candles
            s = min(s, low[i - 1], low[i - 2]) if up else max(s, high[i - 1], high[i - 2])
        if up and low[i] < s:
            up, s, ep, af = False, ep, low[i], step
        elif not up and high[i] > s:
            up, s, ep, af = True, ep, high[i], step
        elif up and high[i] > ep:
            ep, af = high[i], min(af + step, top)
        elif not up and low[i] < ep:
            ep, af = low[i], min(af + step, top)
        sar[i], trend[i] = s, 1 if up else -1
    return pd.Series(sar, index=df.index), pd.Series(trend, index=df.index)


def aroon(df: pd.DataFrame, n: int = 25) -> tuple[pd.Series, pd.Series]:
    """How recently (0-100) the n-candle high and low happened. 100 = this candle."""
    # newest value first, so argmax counts candles since the most recent high (ties: the newest)
    since_high = df.high.rolling(n + 1).apply(lambda x: np.argmax(x[::-1]), raw=True)
    since_low = df.low.rolling(n + 1).apply(lambda x: np.argmin(x[::-1]), raw=True)
    return 100 * (n - since_high) / n, 100 * (n - since_low) / n


def roc(s: pd.Series, n: int = 12) -> pd.Series:
    return 100 * (s / s.shift(n) - 1)


def obv(df: pd.DataFrame) -> pd.Series:
    sign = np.sign(df.close.diff()).fillna(0)
    return (sign * df.volume).cumsum()


def cmf(df: pd.DataFrame, n: int = 20) -> pd.Series:
    """Chaikin money flow: volume-weighted closes near the high (+) or the low (-)."""
    mult = _safe_div((df.close - df.low) - (df.high - df.close), df.high - df.low).fillna(0)
    return _safe_div((mult * df.volume).rolling(n).sum(), df.volume.rolling(n).sum())


def force(df: pd.DataFrame, n: int = 13) -> pd.Series:
    return ema(df.close.diff() * df.volume, n)


def slope(s: pd.Series, n: int = 20) -> pd.Series:
    """Slope of the best straight line through the last n closes (price change per candle)."""
    x = np.arange(n) - (n - 1) / 2
    denom = (x ** 2).sum()
    return s.rolling(n).apply(lambda y: float((x * (y - y.mean())).sum() / denom) if denom else 0.0, raw=True)


def heikin_ashi(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Smoothed candles: open is the middle of the previous smoothed candle."""
    close = ((df.open + df.high + df.low + df.close) / 4).to_numpy(float)
    ha_open = np.empty(len(df))
    o, c = df.open.to_numpy(float), df.close.to_numpy(float)
    for i in range(len(df)):
        ha_open[i] = (o[i] + c[i]) / 2 if i == 0 else (ha_open[i - 1] + close[i - 1]) / 2
    return pd.Series(ha_open, index=df.index), pd.Series(close, index=df.index)


def midpoint(df: pd.DataFrame, n: int) -> pd.Series:
    """Middle of the n-candle high-low range (Ichimoku style)."""
    return (df.high.rolling(n).max() + df.low.rolling(n).min()) / 2


def channel(df: pd.DataFrame, n: int) -> tuple[pd.Series, pd.Series]:
    """Highest high and lowest low of the n candles BEFORE this one (Donchian)."""
    return df.high.rolling(n).max().shift(), df.low.rolling(n).min().shift()


def bar_strength(df: pd.DataFrame) -> pd.Series:
    """Where the close sits in the candle: 0 = at the low, 1 = at the high (IBS)."""
    return _safe_div(df.close - df.low, df.high - df.low)


def day_levels(df: pd.DataFrame) -> pd.DataFrame:
    """Per candle: yesterday's high/low/close, today's open, and the classic pivot levels.

    Yesterday means the previous trading day in the data, so a candle never sees its own day's
    later prices. With daily candles, yesterday is simply the previous candle.
    """
    day = df.ts.dt.date
    daily = df.groupby(day).agg(high=("high", "max"), low=("low", "min"), close=("close", "last"),
                                open=("open", "first"))
    prev = daily.shift()
    out = pd.DataFrame({
        "prev_high": day.map(prev.high), "prev_low": day.map(prev.low), "prev_close": day.map(prev.close),
        "day_open": day.map(daily.open),
    }, index=df.index).astype(float)
    p = (out.prev_high + out.prev_low + out.prev_close) / 3
    out["pivot"], out["r1"], out["s1"] = p, 2 * p - out.prev_low, 2 * p - out.prev_high
    out["first_bar"] = day != day.shift()
    return out
