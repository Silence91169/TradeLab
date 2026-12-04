"""The strategy library: every base idea is data plus one small signal function.

A signal function gets the candles and the settings and returns four True/False series:
buy, sell (exit a buy), sell short, buy back (exit a short). Value i may use candles 0..i only.
"""
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from . import indicators as ind
from .indicators import crossed_above, crossed_below


@dataclass(frozen=True)
class Param:
    default: float
    lo: float              # smallest allowed value (exclusive when 0: settings must be more than 0)
    hi: float              # largest allowed value
    label: str             # plain name shown in the app
    hint: str              # one line of help
    under: float | None = None   # must be strictly below this (e.g. an RSI "fallen a lot" level < 50)
    over: float | None = None    # must be strictly above this

    @property
    def whole(self) -> bool:
        return isinstance(self.default, int)


@dataclass(frozen=True)
class Idea:
    id: str
    name: str              # plain name
    family: str            # see FAMILIES
    what: str              # one-line explanation
    market: str            # the kind of market it is meant for, see MARKETS
    horizon: str           # intraday, multi-day or both
    params: dict           # name -> Param
    fn: Callable           # (df, p) -> (buy, sell, short, cover)
    lines: Callable = lambda df, p: []          # (df, p) -> [(label, series)] drawn on the price chart
    needs: Callable = lambda p: 30              # (p) -> candles needed before the first signal
    order: tuple = ()                           # (a, b, message[, words for the app]): a must be smaller than b
    rule: Callable = lambda p: None             # (p) -> raises ValueError for other settings that make no sense
    levels_message: str = ""                    # message when an under/over level is broken
    day_based: bool = False                     # uses whole trading days (yesterday's high, the open...)
    label: str = ""                             # old technical name, kept for messages

    @property
    def defaults(self) -> dict:
        return {k: v.default for k, v in self.params.items()}


FAMILIES = {
    "trend": "Trend: ride a move that has started",
    "momentum": "Momentum: join a move that is speeding up",
    "bounce": "Bounce back: buy after a big fall, sell after a big rise",
    "breakout": "Breakout: act when the price escapes a range",
    "volume": "Volume: follow where the trading activity goes",
    "candles": "Candle patterns: shapes of one to three candles",
    "levels": "Day levels: yesterday's high and low, the open, pivots",
}
MARKETS = {
    "trending": "a stock that keeps moving one way",
    "sideways": "a stock that moves up and down in a range",
    "wild": "a stock with big, fast moves",
    "quiet": "a calm stock that is about to wake up",
    "any": "most kinds of market",
}
HORIZONS = {"intraday": "Intraday only", "multi-day": "Holding a few days", "both": "Intraday or a few days"}


# --- the original five ideas (unchanged maths) -------------------------------------------------

def ema_cross(df, p):
    fast, slow = ind.ema(df.close, p["fast"]), ind.ema(df.close, p["slow"])
    up, down = crossed_above(fast, slow), crossed_below(fast, slow)
    return up, down, down, up


FAST_SLOW = (("fast", "slow", "The fast average must be shorter than the slow average (for example 9 and 21)",
              "The short average must be smaller than the long average (for example 9 and 21)"),)
RSI_LEVELS = "Use an oversold level below 50 and an overbought level above 50 (for example 30 and 70)"


def rsi_reversion(df, p):
    r = ind.rsi(df.close, p["period"])
    mid = pd.Series(50.0, index=df.index)
    return (crossed_above(r, p["oversold"]), crossed_above(r, mid),
            crossed_below(r, p["overbought"]), crossed_below(r, mid))


def vwap_trend(df, p):
    v, e = ind.vwap(df), ind.ema(df.close, p["ema"])
    up, down = crossed_above(df.close, v), crossed_below(df.close, v)
    return up & (df.close > e), down, down & (df.close < e), up


def opening_range(df, minutes):
    """High and low of the first `minutes` after 09:15, known only once the range has finished."""
    day = df.ts.dt.date
    minute = (df.ts.dt.hour * 60 + df.ts.dt.minute) - (9 * 60 + 15)
    inside = minute < minutes
    high = df.high.where(inside).groupby(day).transform("max").where(~inside)
    low = df.low.where(inside).groupby(day).transform("min").where(~inside)
    return high, low


def orb(df, p):
    """Opening range breakout. The range is only usable after it has fully formed."""
    high, low = opening_range(df, p["minutes"])
    up = (df.close > high) & ~(df.close.shift() > high)
    down = (df.close < low) & ~(df.close.shift() < low)
    return up, down, down, up


def supertrend_flip(df, p):
    t = ind.supertrend(df, p["period"], p["multiplier"])
    up, down = (t == 1) & (t.shift() == -1), (t == -1) & (t.shift() == 1)
    return up, down, down, up


LEN = "Number of candles"
IDEAS: list[Idea] = [
    Idea("ema_cross", "Moving-average crossover", "trend",
         "Buys when the short-term average price climbs above the long-term average. Sells when it drops back below.",
         "trending", "both",
         {"fast": Param(9, 0, 500, "Short average", "Number of candles in the fast average"),
          "slow": Param(21, 0, 500, "Long average", "Number of candles in the slow average. Must be bigger than the short one.")},
         ema_cross,
         lines=lambda df, p: [(f"Average of {p['fast']} candles", ind.ema(df.close, p["fast"])),
                              (f"Average of {p['slow']} candles", ind.ema(df.close, p["slow"]))],
         needs=lambda p: p["slow"] + 1, order=FAST_SLOW, label="EMA crossover"),
    Idea("rsi_reversion", "Bounce back (RSI)", "bounce",
         "Buys after the price has fallen a lot and starts to recover. Sells when it is back to normal.",
         "sideways", "both",
         {"period": Param(14, 0, 500, "RSI length", "Number of candles RSI looks back over"),
          "oversold": Param(30, 0, 100, "“Fallen a lot” level", "RSI below this counts as fallen a lot (under 50)", under=50),
          "overbought": Param(70, 0, 100, "“Risen a lot” level", "RSI above this counts as risen a lot (over 50)", over=50)},
         rsi_reversion, needs=lambda p: p["period"] + 2, levels_message=RSI_LEVELS, label="RSI mean reversion"),
    Idea("vwap_trend", "Above the day’s average (VWAP)", "volume",
         "Buys when the price climbs above the day’s average traded price while trending up. Sells when it drops below.",
         "trending", "intraday",
         {"ema": Param(20, 0, 500, "Trend average", "Number of candles used to judge the trend")},
         vwap_trend,
         lines=lambda df, p: [("Day’s average price (VWAP)", ind.vwap(df)),
                              (f"Trend: average of {p['ema']} candles", ind.ema(df.close, p["ema"]))],
         needs=lambda p: p["ema"] + 1, label="VWAP trend (intraday)"),
    Idea("orb", "Opening range breakout", "levels",
         "Watches the first minutes of the day. Buys if the price breaks above that range, sells if it falls below.",
         "trending", "intraday",
         {"minutes": Param(15, 0, 360, "Opening minutes", "How many minutes after 9:15 make the opening range")},
         orb,
         lines=lambda df, p: [(f"High of the first {p['minutes']} minutes", opening_range(df, p["minutes"])[0]),
                              (f"Low of the first {p['minutes']} minutes", opening_range(df, p["minutes"])[1])],
         needs=lambda p: 2, day_based=True, label="Opening range breakout (intraday)"),
    Idea("supertrend", "Supertrend", "trend",
         "Follows the trend. Buys when the Supertrend line flips up and sells when it flips down.",
         "trending", "both",
         {"period": Param(10, 0, 500, "ATR length", "Number of candles used to measure how much the price moves"),
          "multiplier": Param(3.0, 0, 20, "Band width", "How far the line sits from the price. Bigger = fewer, slower flips")},
         supertrend_flip,
         lines=lambda df, p: [("Supertrend line", ind.supertrend_bands(df, p["period"], p["multiplier"])[1])],
         needs=lambda p: p["period"] + 2, label="Supertrend flip"),
]


# --- the rest of the library -------------------------------------------------------------------

def both_ways(up, down):
    """Buy on `up`, sell on `down`; sell short on `down`, buy back on `up`."""
    return up, down, down, up


def held(signal: pd.Series, n: int) -> pd.Series:
    """True n candles after `signal` was True: a simple 'hold for n candles' exit."""
    return signal.shift(int(n)).fillna(False).astype(bool)


def bull(df):
    return df.close > df.open


def bear(df):
    return df.close < df.open


def after_fall(df, n):
    return df.close.shift() < ind.ema(df.close, n).shift()


def after_rise(df, n):
    return df.close.shift() > ind.ema(df.close, n).shift()


def lines_ema(*pairs):
    return lambda df, p: [(f"{label} of {p[k]} candles", ind.ema(df.close, p[k])) for label, k in pairs]


def order(a, b, plain):
    return (a, b, f"{plain} (setting '{a}' must be below '{b}')", plain)


# Trend --------------------------------------------------------------------------------------

def triple_ma(df, p):
    f, m, s = (ind.ema(df.close, p[k]) for k in ("fast", "mid", "slow"))
    lined_up, lined_down = (f > m) & (m > s), (f < m) & (m < s)
    return (lined_up & ~lined_up.shift(fill_value=False), f < m,
            lined_down & ~lined_down.shift(fill_value=False), f > m)


def macd_cross(df, p):
    line, sig = ind.macd(df.close, p["fast"], p["slow"], p["signal"])
    return both_ways(crossed_above(line, sig), crossed_below(line, sig))


def adx_dmi(df, p):
    pdi, mdi, strength = ind.adx(df, p["period"])
    strong = strength > p["level"]
    return (crossed_above(pdi, mdi) & strong, crossed_below(pdi, mdi),
            crossed_below(pdi, mdi) & strong, crossed_above(pdi, mdi))


def psar_flip(df, p):
    _, t = ind.psar(df, p["step"], p["top"])
    up, down = (t == 1) & (t.shift() == -1), (t == -1) & (t.shift() == 1)
    return both_ways(up, down)


def aroon_cross(df, p):
    up, down = ind.aroon(df, p["period"])
    return both_ways(crossed_above(up, down) & (up >= 70), crossed_below(up, down))


def ha_trend(df, p):
    o, c = ind.heikin_ashi(df)
    green, red = c > o, c < o
    n = int(p["count"])
    run_green = green.rolling(n).sum() == n
    run_red = red.rolling(n).sum() == n
    start_up = run_green & ~run_green.shift(fill_value=False)
    start_down = run_red & ~run_red.shift(fill_value=False)
    return start_up, red, start_down, green


def slope_turn(df, p):
    s = ind.slope(df.close, p["period"])
    return both_ways(crossed_above(s, 0), crossed_below(s, 0))


def ichimoku_tk(df, p):
    tenkan, kijun = ind.midpoint(df, p["fast"]), ind.midpoint(df, p["slow"])
    return both_ways(crossed_above(tenkan, kijun), crossed_below(tenkan, kijun))


def pullback(df, p):
    f, s = ind.ema(df.close, p["fast"]), ind.ema(df.close, p["slow"])
    uptrend, downtrend = (f > s) & (df.close > s), (f < s) & (df.close < s)
    dipped = df.low.shift() <= f.shift()
    popped = df.high.shift() >= f.shift()
    buy = uptrend & dipped & (df.close > f) & bull(df)
    short = downtrend & popped & (df.close < f) & bear(df)
    return buy, crossed_below(df.close, s), short, crossed_above(df.close, s)


# Momentum -----------------------------------------------------------------------------------

def rsi_momentum(df, p):
    r = ind.rsi(df.close, p["period"])
    lo = 100 - p["level"]
    return crossed_above(r, p["level"]), crossed_below(r, lo), crossed_below(r, lo), crossed_above(r, p["level"])


def roc_zero(df, p):
    r = ind.roc(df.close, p["period"])
    return both_ways(crossed_above(r, 0), crossed_below(r, 0))


def cci_trend(df, p):
    c = ind.cci(df, p["period"])
    return crossed_above(c, p["level"]), crossed_below(c, 0), crossed_below(c, -p["level"]), crossed_above(c, 0)


def momentum_burst(df, p):
    rng, a = df.high - df.low, ind.atr(df, p["atr"]).shift()
    big = rng > p["size"] * a
    pos = ind.bar_strength(df)
    up, down = big & bull(df) & (pos >= 0.75), big & bear(df) & (pos <= 0.25)
    return up, held(up, p["hold"]), down, held(down, p["hold"])


def elder_impulse(df, p):
    e = ind.ema(df.close, p["ema"])
    line, sig = ind.macd(df.close, 12, 26, 9)
    hist = line - sig
    green, red = (e > e.shift()) & (hist > hist.shift()), (e < e.shift()) & (hist < hist.shift())
    return (green & ~green.shift(fill_value=False), red,
            red & ~red.shift(fill_value=False), green)


# Bounce back --------------------------------------------------------------------------------

def band_bounce(df, p):
    mid, upper, lower = ind.bollinger(df.close, p["period"], p["width"])
    return (crossed_above(df.close, lower), crossed_above(df.close, mid),
            crossed_below(df.close, upper), crossed_below(df.close, mid))


def stoch_bounce(df, p):
    k, d = ind.stochastic(df, p["k"], p["d"])
    return (crossed_above(k, d) & (k < p["oversold"]), k > p["overbought"],
            crossed_below(k, d) & (k > p["overbought"]), k < p["oversold"])


def vwap_stretch(df, p):
    v, a = ind.vwap(df), ind.atr(df, p["atr"])
    far_below, far_above = (v - df.close) > p["stretch"] * a, (df.close - v) > p["stretch"] * a
    return (far_below & bull(df), crossed_above(df.close, v),
            far_above & bear(df), crossed_below(df.close, v))


def down_streak(df, p):
    n = int(p["count"])
    down, up = (df.close < df.close.shift()), (df.close > df.close.shift())
    falls, rises = down.rolling(n).sum() == n, up.rolling(n).sum() == n
    return falls, up, rises, down


def ibs(df, p):
    s = ind.bar_strength(df)
    return s < p["low"], s > p["high"], s > p["high"], s < p["low"]


# Breakout -----------------------------------------------------------------------------------

def donchian(df, p):
    hi, lo = ind.channel(df, p["period"])
    ex_hi, ex_lo = ind.channel(df, p["exit"])
    return (crossed_above(df.close, hi), df.close < ex_lo, crossed_below(df.close, lo), df.close > ex_hi)


def squeeze(df, p):
    mid, upper, lower = ind.bollinger(df.close, p["period"], p["width"])
    width = (upper - lower) / mid
    tight = (width <= width.rolling(p["lookback"]).min() * 1.1).rolling(5).max() > 0
    return (tight & crossed_above(df.close, upper), crossed_below(df.close, mid),
            tight & crossed_below(df.close, lower), crossed_above(df.close, mid))


def nr_break(df, p):
    rng = df.high - df.low
    narrow = rng <= rng.rolling(p["count"]).min()
    hi = df.high.where(narrow).ffill().shift()
    lo = df.low.where(narrow).ffill().shift()
    return crossed_above(df.close, hi), crossed_below(df.close, lo), crossed_below(df.close, lo), crossed_above(df.close, hi)


def vol_levels(df, k):
    lv = ind.day_levels(df)
    rng = lv.prev_high - lv.prev_low
    return lv.day_open + k * rng, lv.day_open - k * rng, lv.day_open


def vol_breakout(df, p):
    up, down, mid = vol_levels(df, p["k"])
    return crossed_above(df.close, up), crossed_below(df.close, mid), crossed_below(df.close, down), crossed_above(df.close, mid)


# Volume -------------------------------------------------------------------------------------

def obv_trend(df, p):
    o = ind.obv(df)
    avg = o.ewm(span=p["period"], adjust=False, min_periods=p["period"]).mean()
    return both_ways(crossed_above(o, avg), crossed_below(o, avg))


def volume_spike(df, p):
    avg = df.volume.rolling(p["period"]).mean().shift()
    loud = df.volume > p["size"] * avg
    up = loud & bull(df) & (df.close > df.high.shift())
    down = loud & bear(df) & (df.close < df.low.shift())
    return up, held(up, p["hold"]), down, held(down, p["hold"])


def cmf_cross(df, p):
    c = ind.cmf(df, p["period"])
    return crossed_above(c, p["level"]), crossed_below(c, 0), crossed_below(c, -p["level"]), crossed_above(c, 0)


def force_cross(df, p):
    f = ind.force(df, p["period"])
    return both_ways(crossed_above(f, 0), crossed_below(f, 0))


# Candle patterns ----------------------------------------------------------------------------

def engulfing(df, p):
    o, c = df.open, df.close
    po, pc = o.shift(), c.shift()
    bull_e = bear(df).shift(fill_value=False) & bull(df) & (o <= pc) & (c >= po) & ((c - o) > (po - pc))
    bear_e = bull(df).shift(fill_value=False) & bear(df) & (o >= pc) & (c <= po) & ((o - c) > (pc - po))
    up, down = bull_e & after_fall(df, p["trend"]), bear_e & after_rise(df, p["trend"])
    return up, held(up, p["hold"]), down, held(down, p["hold"])


def hammer(df, p):
    body = (df.close - df.open).abs()
    rng = df.high - df.low
    lower = df[["open", "close"]].min(axis=1) - df.low
    upper = df.high - df[["open", "close"]].max(axis=1)
    ok = rng > 0
    ham = ok & (lower >= 2 * body) & (upper <= 0.3 * rng)
    star = ok & (upper >= 2 * body) & (lower <= 0.3 * rng)
    up, down = ham & after_fall(df, p["trend"]), star & after_rise(df, p["trend"])
    return up, held(up, p["hold"]), down, held(down, p["hold"])


def inside_bar(df, p):
    inside = (df.high < df.high.shift()) & (df.low > df.low.shift())
    mother_hi = df.high.shift().where(inside).ffill().shift()
    mother_lo = df.low.shift().where(inside).ffill().shift()
    up, down = crossed_above(df.close, mother_hi), crossed_below(df.close, mother_lo)
    return up, down | held(up, p["hold"]), down, up | held(down, p["hold"])


def three_soldiers(df, p):
    strong_up = bull(df) & (df.close > df.close.shift()) & (ind.bar_strength(df) >= 0.6)
    strong_down = bear(df) & (df.close < df.close.shift()) & (ind.bar_strength(df) <= 0.4)
    up, down = strong_up.rolling(3).sum() == 3, strong_down.rolling(3).sum() == 3
    return up, held(up, p["hold"]), down, held(down, p["hold"])


def star(df, p):
    o1, c1, o2, c2 = df.open.shift(2), df.close.shift(2), df.open.shift(), df.close.shift()
    body1, body2 = (c1 - o1).abs(), (c2 - o2).abs()
    avg = (df.close - df.open).abs().rolling(10).mean().shift(2)
    small_middle = (body2 < 0.5 * body1) & (body1 > avg)
    morning = (c1 < o1) & small_middle & bull(df) & (df.close > (o1 + c1) / 2)
    evening = (c1 > o1) & small_middle & bear(df) & (df.close < (o1 + c1) / 2)
    return morning, held(morning, p["hold"]), evening, held(evening, p["hold"])


def piercing(df, p):
    po, pc = df.open.shift(), df.close.shift()
    mid = (po + pc) / 2
    pierce = (pc < po) & bull(df) & (df.open < pc) & (df.close > mid) & (df.close < po)
    cloud = (pc > po) & bear(df) & (df.open > pc) & (df.close < mid) & (df.close > po)
    return pierce, held(pierce, p["hold"]), cloud, held(cloud, p["hold"])


# Day levels ---------------------------------------------------------------------------------

def prev_day_break(df, p):
    lv = ind.day_levels(df)
    return (crossed_above(df.close, lv.prev_high), crossed_below(df.close, lv.prev_close),
            crossed_below(df.close, lv.prev_low), crossed_above(df.close, lv.prev_close))


def gap_go(df, p):
    lv = ind.day_levels(df)
    gap = 100 * (lv.day_open / lv.prev_close - 1)
    day = df.ts.dt.date
    first_hi = df.high.where(lv.first_bar).groupby(day).ffill().where(~lv.first_bar)
    first_lo = df.low.where(lv.first_bar).groupby(day).ffill().where(~lv.first_bar)
    up = (gap >= p["gap"]) & crossed_above(df.close, first_hi)
    down = (gap <= -p["gap"]) & crossed_below(df.close, first_lo)
    return up, crossed_below(df.close, lv.day_open), down, crossed_above(df.close, lv.day_open)


def gap_fill(df, p):
    lv = ind.day_levels(df)
    gap = 100 * (lv.day_open / lv.prev_close - 1)
    up = lv.first_bar & (gap <= -p["gap"])
    down = lv.first_bar & (gap >= p["gap"])
    return up, df.close >= lv.prev_close, down, df.close <= lv.prev_close


def pivot_cross(df, p):
    lv = ind.day_levels(df)
    return (crossed_above(df.close, lv["pivot"]), crossed_below(df.close, lv["pivot"]) | (df.close >= lv.r1),
            crossed_below(df.close, lv["pivot"]), crossed_above(df.close, lv["pivot"]) | (df.close <= lv.s1))


def failed_break(df, p):
    lv = ind.day_levels(df)
    fake_up = (df.high > lv.prev_high) & (df.close < lv.prev_high)
    fake_down = (df.low < lv.prev_low) & (df.close > lv.prev_low)
    mid = (lv.prev_high + lv.prev_low) / 2
    return fake_down, df.close >= mid, fake_up, df.close <= mid


def level_lines(*keys):
    names = {"prev_high": "Yesterday’s high", "prev_low": "Yesterday’s low", "prev_close": "Yesterday’s close",
             "day_open": "Today’s open", "pivot": "Pivot", "r1": "Resistance 1 (R1)", "s1": "Support 1 (S1)"}
    return lambda df, p: [(names[k], ind.day_levels(df)[k]) for k in keys]


HOLD = Param(6, 0, 100, "Candles to hold", "Close the trade this many candles after it opens")
TREND = Param(10, 0, 200, "Trend length", "The pattern only counts after a fall (or rise) against this average")
H = HOLD

IDEAS += [
    # Trend
    Idea("triple_ma", "Three averages lined up", "trend",
         "Buys when a fast, a middle and a slow average line up in rising order. Sells when the fast one drops below the middle.",
         "trending", "both",
         {"fast": Param(5, 0, 500, "Fast average", "Number of candles"), "mid": Param(13, 0, 500, "Middle average", "Number of candles"),
          "slow": Param(34, 0, 500, "Slow average", "Number of candles")},
         triple_ma, lines=lines_ema(("Fast average", "fast"), ("Middle average", "mid"), ("Slow average", "slow")),
         needs=lambda p: p["slow"] + 1,
         order=(order("fast", "mid", "The fast average must be shorter than the middle one"),
                order("mid", "slow", "The middle average must be shorter than the slow one"))),
    Idea("macd_cross", "MACD crossover", "trend",
         "Buys when the MACD line (the gap between two averages) rises above its own average. Sells when it falls below.",
         "trending", "both",
         {"fast": Param(12, 0, 500, "Fast average", "Number of candles"), "slow": Param(26, 0, 500, "Slow average", "Number of candles"),
          "signal": Param(9, 0, 200, "Signal average", "Number of candles that smooth the MACD line")},
         macd_cross, needs=lambda p: p["slow"] + p["signal"] + 1,
         order=(order("fast", "slow", "The fast average must be shorter than the slow one"),)),
    Idea("adx_dmi", "Strong-trend direction (ADX)", "trend",
         "Buys when buyers take control (+DI above −DI) while the trend is strong (ADX above a level). Sells when control flips.",
         "trending", "both",
         {"period": Param(14, 0, 200, "Length", "Number of candles"),
          "level": Param(20, 0, 100, "Trend strength level", "ADX must be above this (20–25 is common)")},
         adx_dmi, needs=lambda p: 2 * p["period"] + 1),
    Idea("psar", "Parabolic SAR flip", "trend",
         "Follows a trailing dot that chases the price. Buys when the dot jumps below the price, sells when it jumps above.",
         "trending", "both",
         {"step": Param(0.02, 0, 1, "Speed step", "How fast the dot speeds up"),
          "top": Param(0.2, 0, 1, "Top speed", "The fastest the dot can move")},
         psar_flip, lines=lambda df, p: [("Parabolic SAR dots", ind.psar(df, p["step"], p["top"])[0])],
         needs=lambda p: 10, order=(order("step", "top", "The speed step must be smaller than the top speed"),)),
    Idea("aroon", "Fresh highs (Aroon)", "trend",
         "Buys when recent highs are newer than recent lows, meaning the price keeps making new highs. Sells when that flips.",
         "trending", "both",
         {"period": Param(25, 0, 500, "Length", "Number of candles to look back")},
         aroon_cross, needs=lambda p: p["period"] + 2),
    Idea("heikin_ashi", "Smoothed candles (Heikin-Ashi)", "trend",
         "Smooths the candles to hide noise. Buys after a run of green smoothed candles starts, sells on the first red one.",
         "trending", "both",
         {"count": Param(2, 0, 10, "Candles in a row", "How many green smoothed candles start a buy")},
         ha_trend, needs=lambda p: p["count"] + 1),
    Idea("slope", "Trend line turns up", "trend",
         "Fits a straight line through recent prices. Buys when that line turns from falling to rising.",
         "trending", "both",
         {"period": Param(20, 0, 500, "Length", "Number of candles the line is fitted to")},
         slope_turn, needs=lambda p: p["period"] + 1),
    Idea("ichimoku_tk", "Ichimoku cross", "trend",
         "Uses the middle of the recent high-low range. Buys when the short-range middle rises above the long-range middle.",
         "trending", "both",
         {"fast": Param(9, 0, 200, "Short range", "Number of candles (Tenkan)"), "slow": Param(26, 0, 500, "Long range", "Number of candles (Kijun)")},
         ichimoku_tk, lines=lambda df, p: [(f"Middle of {p['fast']} candles", ind.midpoint(df, p["fast"])),
                                           (f"Middle of {p['slow']} candles", ind.midpoint(df, p["slow"]))],
         needs=lambda p: p["slow"] + 1, order=(order("fast", "slow", "The short range must be shorter than the long range"),)),
    Idea("pullback", "Buy the dip in an up trend", "trend",
         "In an up trend, waits for the price to dip to the fast average and bounce, then buys. Sells if the trend breaks.",
         "trending", "both",
         {"fast": Param(20, 0, 500, "Dip average", "The price dips to this average"),
          "slow": Param(50, 0, 500, "Trend average", "The price must stay above this average")},
         pullback, lines=lines_ema(("Dip average", "fast"), ("Trend average", "slow")), needs=lambda p: p["slow"] + 2,
         order=(order("fast", "slow", "The dip average must be shorter than the trend average"),)),
    # Momentum
    Idea("rsi_momentum", "Strength is rising (RSI above 55)", "momentum",
         "Buys when RSI climbs above a level over 50, meaning buyers are getting stronger. Sells when it drops below the mirror level.",
         "trending", "both",
         {"period": Param(14, 0, 500, "RSI length", "Number of candles"),
          "level": Param(55, 0, 99, "Strength level", "RSI above this counts as strong (over 50)", over=50)},
         rsi_momentum, needs=lambda p: p["period"] + 2),
    Idea("roc_zero", "Higher than before (rate of change)", "momentum",
         "Buys when the price becomes higher than it was a set number of candles ago. Sells when it becomes lower.",
         "trending", "both",
         {"period": Param(12, 0, 500, "Look back", "Compare with the price this many candles ago")},
         roc_zero, needs=lambda p: p["period"] + 2),
    Idea("cci_trend", "Unusually strong move (CCI)", "momentum",
         "Buys when the price moves unusually far above its recent average (CCI over +100). Sells when it is back to average.",
         "wild", "both",
         {"period": Param(20, 0, 500, "Length", "Number of candles"), "level": Param(100, 0, 500, "Level", "How unusual the move must be")},
         cci_trend, needs=lambda p: p["period"] + 1),
    Idea("momentum_burst", "Big candle burst", "momentum",
         "Buys after one unusually big green candle that closes near its high, then holds for a few candles.",
         "wild", "intraday",
         {"atr": Param(14, 0, 200, "Normal-size length", "Candles used to measure a normal candle size"),
          "size": Param(2.0, 0, 10, "How big", "Candle must be this many times a normal candle"), "hold": HOLD},
         momentum_burst, needs=lambda p: p["atr"] + 2),
    Idea("elder_impulse", "Impulse (Elder)", "momentum",
         "Buys when both the trend average and the MACD push upward at the same time. Sells when both push down.",
         "trending", "both",
         {"ema": Param(13, 0, 200, "Trend average", "Number of candles")},
         elder_impulse, needs=lambda p: max(p["ema"], 35) + 1),
    # Bounce back
    Idea("band_bounce", "Bounce off the lower band (Bollinger)", "bounce",
         "Buys when the price falls below the lower band and climbs back inside. Sells at the middle line.",
         "sideways", "both",
         {"period": Param(20, 0, 500, "Length", "Number of candles"), "width": Param(2.0, 0, 5, "Band width", "Standard deviations from the middle")},
         band_bounce, lines=lambda df, p: [("Middle band", ind.bollinger(df.close, p["period"], p["width"])[0]),
                                           ("Upper band", ind.bollinger(df.close, p["period"], p["width"])[1]),
                                           ("Lower band", ind.bollinger(df.close, p["period"], p["width"])[2])],
         needs=lambda p: p["period"] + 1),
    Idea("stoch_bounce", "Turn up from the bottom (Stochastic)", "bounce",
         "Buys when the price is near the bottom of its recent range and starts turning up. Sells near the top.",
         "sideways", "both",
         {"k": Param(14, 0, 200, "Range length", "Number of candles"), "d": Param(3, 0, 50, "Smoothing", "Number of candles"),
          "oversold": Param(20, 0, 100, "Bottom level", "Below this counts as near the bottom (under 50)", under=50),
          "overbought": Param(80, 0, 100, "Top level", "Above this counts as near the top (over 50)", over=50)},
         stoch_bounce, needs=lambda p: p["k"] + p["d"] + 1,
         levels_message="Use a bottom level below 50 and a top level above 50 (for example 20 and 80)"),
    Idea("vwap_stretch", "Snap back to the day’s average", "bounce",
         "Buys when the price has fallen far below the day’s average price and a green candle appears. Sells back at the average.",
         "sideways", "intraday",
         {"atr": Param(14, 0, 200, "Normal-move length", "Candles used to measure a normal move"),
          "stretch": Param(1.5, 0, 10, "How far", "Distance from the average, in normal moves")},
         vwap_stretch, lines=lambda df, p: [("Day’s average price (VWAP)", ind.vwap(df))], needs=lambda p: p["atr"] + 1),
    Idea("down_streak", "After a losing streak", "bounce",
         "Buys after the price closes lower several candles in a row, betting on a bounce. Sells on the first higher close.",
         "sideways", "both",
         {"count": Param(3, 0, 10, "Lower closes in a row", "How many falls before buying")},
         down_streak, needs=lambda p: p["count"] + 1),
    Idea("ibs", "Closed near the low (IBS)", "bounce",
         "Buys when a candle closes near its low, betting the next one recovers. Sells when a candle closes near its high.",
         "sideways", "both",
         {"low": Param(0.2, 0, 1, "Near the low", "Close in the bottom part of the candle (0–1, under 0.5)", under=0.5),
          "high": Param(0.8, 0, 1, "Near the high", "Close in the top part of the candle (0–1, over 0.5)", over=0.5)},
         ibs, needs=lambda p: 2, levels_message="Use a low level below 0.5 and a high level above 0.5 (for example 0.2 and 0.8)"),
    # Breakout
    Idea("donchian", "New high breakout (Donchian)", "breakout",
         "Buys when the price closes above the highest high of recent candles. Sells when it drops below a shorter low.",
         "trending", "both",
         {"period": Param(20, 0, 500, "Breakout length", "Number of candles for the high"),
          "exit": Param(10, 0, 500, "Exit length", "Number of candles for the exit low")},
         donchian, lines=lambda df, p: [(f"High of last {p['period']} candles", ind.channel(df, p["period"])[0]),
                                        (f"Low of last {p['exit']} candles", ind.channel(df, p["exit"])[1])],
         needs=lambda p: max(p["period"], p["exit"]) + 2),
    Idea("squeeze", "Quiet, then breakout (squeeze)", "breakout",
         "Waits until the price has been unusually calm, then buys when it breaks out above the upper band.",
         "quiet", "both",
         {"period": Param(20, 0, 500, "Band length", "Number of candles"), "width": Param(2.0, 0, 5, "Band width", "Standard deviations"),
          "lookback": Param(50, 0, 1000, "Calm look back", "Candles to compare calmness with")},
         squeeze, lines=lambda df, p: [("Upper band", ind.bollinger(df.close, p["period"], p["width"])[1]),
                                       ("Lower band", ind.bollinger(df.close, p["period"], p["width"])[2])],
         needs=lambda p: p["period"] + p["lookback"]),
    Idea("nr_break", "Narrowest candle breakout (NR7)", "breakout",
         "Finds the smallest candle of recent ones, then buys when the price breaks above its high.",
         "quiet", "both",
         {"count": Param(7, 0, 50, "Compare with", "Smallest of this many candles")},
         nr_break, needs=lambda p: p["count"] + 2),
    Idea("vol_breakout", "Move beyond yesterday’s range", "breakout",
         "Buys when today’s price rises above the open by part of yesterday’s high-low range.",
         "wild", "both",
         {"k": Param(0.5, 0, 3, "Part of yesterday’s range", "0.5 = half of yesterday’s range")},
         vol_breakout, lines=lambda df, p: [("Buy level", vol_levels(df, p["k"])[0]), ("Sell-short level", vol_levels(df, p["k"])[1]),
                                            ("Today’s open", vol_levels(df, p["k"])[2])],
         needs=lambda p: 2, day_based=True),
    # Volume
    Idea("obv_trend", "Volume is flowing in (OBV)", "volume",
         "Adds volume on up candles and subtracts it on down candles. Buys when that total rises above its average.",
         "trending", "both",
         {"period": Param(20, 0, 500, "Average length", "Number of candles")},
         obv_trend, needs=lambda p: p["period"] + 1),
    Idea("volume_spike", "Volume spike breakout", "volume",
         "Buys when a green candle with unusually high volume closes above the previous high, then holds for a few candles.",
         "wild", "both",
         {"period": Param(20, 0, 500, "Normal-volume length", "Candles used for normal volume"),
          "size": Param(2.0, 0, 20, "How loud", "Volume must be this many times normal"), "hold": HOLD},
         volume_spike, needs=lambda p: p["period"] + 2),
    Idea("cmf", "Money flow (Chaikin)", "volume",
         "Buys when more volume closes near the highs than the lows (money flowing in). Sells when the flow turns negative.",
         "trending", "both",
         {"period": Param(20, 0, 500, "Length", "Number of candles"), "level": Param(0.05, 0, 1, "Level", "How strong the flow must be (0–1)")},
         cmf_cross, needs=lambda p: p["period"] + 1),
    Idea("force_index", "Force of moves (Elder force index)", "volume",
         "Multiplies each price change by its volume. Buys when the smoothed force turns positive.",
         "trending", "both",
         {"period": Param(13, 0, 200, "Smoothing", "Number of candles")},
         force_cross, needs=lambda p: p["period"] + 2),
    # Candle patterns
    Idea("engulfing", "Engulfing candle", "candles",
         "After a fall, buys when a green candle’s body completely covers the previous red one. Holds for a few candles.",
         "sideways", "both", {"trend": TREND, "hold": H}, engulfing, needs=lambda p: p["trend"] + 2),
    Idea("hammer", "Hammer", "candles",
         "After a fall, buys when a candle has a long lower tail: sellers pushed down but buyers pushed back.",
         "sideways", "both", {"trend": TREND, "hold": H}, hammer, needs=lambda p: p["trend"] + 2),
    Idea("inside_bar", "Inside candle breakout", "candles",
         "Finds a candle that fits inside the one before it, then buys when the price breaks above the bigger candle.",
         "quiet", "both", {"hold": H}, inside_bar, needs=lambda p: 4),
    Idea("three_soldiers", "Three strong candles", "candles",
         "Buys after three green candles in a row, each closing higher and near its high.",
         "trending", "both", {"hold": H}, three_soldiers, needs=lambda p: 4),
    Idea("star", "Morning star", "candles",
         "Buys after a three-candle turn: a big red candle, a small one, then a green one closing past halfway up the red one.",
         "sideways", "both", {"hold": H}, star, needs=lambda p: 13),
    Idea("piercing", "Piercing line", "candles",
         "Buys when a candle opens below the last red candle’s close but closes above its middle.",
         "sideways", "multi-day", {"hold": H}, piercing, needs=lambda p: 2),
    # Day levels
    Idea("prev_day_break", "Break of yesterday’s high", "levels",
         "Buys when the price climbs above yesterday’s high. Sells if it falls back below yesterday’s close.",
         "trending", "both", {}, prev_day_break, lines=level_lines("prev_high", "prev_low", "prev_close"),
         needs=lambda p: 2, day_based=True),
    Idea("gap_go", "Gap and go", "levels",
         "When the day opens well above yesterday’s close, buys once the price breaks the first candle’s high.",
         "wild", "intraday", {"gap": Param(0.5, 0, 20, "Gap size %", "How far above yesterday’s close the day must open")},
         gap_go, lines=level_lines("prev_close", "day_open"), needs=lambda p: 2, day_based=True),
    Idea("gap_fill", "Gap fill", "levels",
         "When the day opens well below yesterday’s close, buys and waits for the price to climb back to that close.",
         "sideways", "intraday", {"gap": Param(0.5, 0, 20, "Gap size %", "How far below yesterday’s close the day must open")},
         gap_fill, lines=level_lines("prev_close", "day_open"), needs=lambda p: 2, day_based=True),
    Idea("pivot_cross", "Pivot point cross", "levels",
         "Uses the pivot level made from yesterday’s high, low and close. Buys when the price climbs above it; takes profit at R1.",
         "any", "both", {}, pivot_cross, lines=level_lines("pivot", "r1", "s1"), needs=lambda p: 2, day_based=True),
    Idea("failed_break", "Failed break of yesterday’s low", "levels",
         "Buys when the price dips below yesterday’s low but closes back above it: the sellers failed.",
         "sideways", "both", {}, failed_break, lines=level_lines("prev_high", "prev_low"), needs=lambda p: 2, day_based=True),
]


# --- filters: extra checks that only ever REMOVE entries ----------------------------------------

@dataclass(frozen=True)
class Filter:
    id: str
    name: str
    what: str
    params: dict
    fn: Callable           # (df, p) -> (longs allowed, shorts allowed)
    intraday_only: bool = False


def _time_window(df, p):
    minute = (df.ts.dt.hour * 60 + df.ts.dt.minute) - (9 * 60 + 15)
    ok = (minute >= p["start"]) & (minute < p["end"])
    return ok, ok


def _adx_level(above):
    def fn(df, p):
        strength = ind.adx(df, 14)[2]
        ok = strength > p["level"] if above else strength < p["level"]
        return ok, ok
    return fn


FILTERS = {f.id: f for f in [
    Filter("trend", "Only with the long-term trend",
           "Buys only above the long average and sells short only below it.",
           {"period": Param(200, 0, 1000, "Long average", "Number of candles")},
           lambda df, p: (df.close > ind.ema(df.close, p["period"]), df.close < ind.ema(df.close, p["period"]))),
    Filter("vwap", "Only on the right side of the day’s average",
           "Buys only above the day’s average price (VWAP) and sells short only below it.", {},
           lambda df, p: (df.close > ind.vwap(df), df.close < ind.vwap(df)), intraday_only=True),
    Filter("volume", "Only with busy trading",
           "Acts only when the candle’s volume is above normal.",
           {"size": Param(1.5, 0, 20, "How busy", "Volume must be this many times normal (20 candles)")},
           lambda df, p: ((df.volume > p["size"] * df.volume.rolling(20).mean().shift()),) * 2),
    Filter("time", "Only in a time window",
           "Acts only between two times of the day. Minutes are counted from the 9:15 open.",
           {"start": Param(15, 0, 375, "From (minutes after 9:15)", "15 = 9:30"),
            "end": Param(135, 0, 375, "Until (minutes after 9:15)", "135 = 11:30")},
           _time_window, intraday_only=True),
    Filter("strong", "Only in a strong trend",
           "Acts only when ADX says the market is trending.",
           {"level": Param(25, 0, 100, "Trend strength", "ADX must be above this")}, _adx_level(True)),
    Filter("calm", "Only in a sideways market",
           "Acts only when ADX says the market is NOT trending. Good for bounce-back ideas.",
           {"level": Param(20, 0, 100, "Trend strength", "ADX must be below this")}, _adx_level(False)),
]}


def F(kind: str, **params) -> dict:
    return {"type": kind, **{k: v.default for k, v in FILTERS[kind].params.items()}, **params}


# --- presets: named settings of an idea, with or without filters ------------------------------------

@dataclass(frozen=True)
class Preset:
    id: str
    idea: str
    name: str
    why: str
    params: dict = field(default_factory=dict)
    filters: tuple = ()


TREND_F, VOL_F, MORNING = F("trend"), F("volume"), F("time")
EXTRAS = {
    "ema_cross": [("slower", "Slower", "Fewer, longer trades", {"fast": 20, "slow": 50}, ()),
                  ("faster", "Faster", "More, shorter trades", {"fast": 5, "slow": 13}, ()),
                  ("one_line", "Price crosses one average", "Buys when the price itself crosses a 50-candle average",
                   {"fast": 1, "slow": 50}, ()),
                  ("with_trend", "With the long-term trend", "Ignores crossings against the 200-candle trend", {}, (TREND_F,))],
    "rsi_reversion": [("rsi2", "Short dip in an up trend (RSI-2)", "Very short RSI, only above the long-term trend",
                       {"period": 2, "oversold": 10, "overbought": 90}, (TREND_F,)),
                      ("deep", "Only deep falls", "Waits for RSI under 20", {"oversold": 20, "overbought": 80}, ()),
                      ("sideways", "Only in sideways markets", "Skips strong trends, where bounces fail", {}, (F("calm"),))],
    "vwap_trend": [("slow", "Slower trend check", "Uses a 50-candle trend average", {"ema": 50}, ()),
                   ("morning", "Morning only", "Only acts between 9:30 and 11:30", {}, (MORNING,))],
    "orb": [("30", "30-minute range", "Uses the first 30 minutes", {"minutes": 30}, ()),
            ("60", "First-hour range", "Uses the first hour", {"minutes": 60}, ()),
            ("busy", "With busy trading", "Breakouts only count with above-normal volume", {}, (VOL_F,))],
    "supertrend": [("fast", "Faster", "Narrower band, more flips", {"period": 7, "multiplier": 2.0}, ()),
                   ("slow", "Slower", "Wider band, fewer flips", {"period": 14, "multiplier": 4.0}, ()),
                   ("strong", "Only in a strong trend", "Ignores flips while ADX is low", {}, (F("strong"),))],
    "triple_ma": [("slow", "Slower", "10, 20 and 50 candles", {"fast": 10, "mid": 20, "slow": 50}, ()),
                  ("fast", "Faster", "3, 8 and 21 candles", {"fast": 3, "mid": 8, "slow": 21}, ())],
    "macd_cross": [("fast", "Faster", "8, 17 and 9 candles", {"fast": 8, "slow": 17}, ()),
                   ("with_trend", "With the long-term trend", "Only crossings in the direction of the 200-candle trend", {}, (TREND_F,))],
    "adx_dmi": [("very_strong", "Only very strong trends", "ADX must be above 30", {"level": 30}, ()),
                ("fast", "Faster", "7-candle length", {"period": 7}, ())],
    "psar": [("slow", "Slower dots", "Dots move half as fast", {"step": 0.01, "top": 0.1}, ()),
             ("with_trend", "With the long-term trend", "Only flips in the direction of the 200-candle trend", {}, (TREND_F,))],
    "aroon": [("short", "Shorter look back", "14 candles", {"period": 14}, ()),
              ("long", "Longer look back", "50 candles", {"period": 50}, ())],
    "heikin_ashi": [("three", "Wait for three", "Needs 3 green smoothed candles", {"count": 3}, ()),
                    ("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,))],
    "slope": [("short", "Shorter line", "Fitted to 10 candles", {"period": 10}, ()),
              ("long", "Longer line", "Fitted to 50 candles", {"period": 50}, ())],
    "ichimoku_tk": [("slow", "Slower", "20 and 60 candles", {"fast": 20, "slow": 60}, ()),
                    ("busy", "With busy trading", "Crossings only count with above-normal volume", {}, (VOL_F,))],
    "pullback": [("fast", "Faster", "10 and 30 candles", {"fast": 10, "slow": 30}, ()),
                 ("long", "Long trend", "20 and 100 candles", {"slow": 100}, ())],
    "rsi_momentum": [("strong", "Only strong pushes", "RSI above 70", {"level": 70}, ()),
                     ("fast", "Faster", "7-candle RSI", {"period": 7}, ())],
    "roc_zero": [("short", "Short look back", "5 candles", {"period": 5}, ()),
                 ("long", "Long look back", "30 candles", {"period": 30}, ())],
    "cci_trend": [("extreme", "Only very unusual moves", "CCI above 150", {"level": 150}, ()),
                  ("busy", "With busy trading", "Only with above-normal volume", {}, (VOL_F,))],
    "momentum_burst": [("huge", "Only very big candles", "3 times a normal candle", {"size": 3.0}, ()),
                       ("long_hold", "Hold longer", "Hold 12 candles", {"hold": 12}, ())],
    "elder_impulse": [("slow", "Slower", "21-candle trend average", {"ema": 21}, ()),
                      ("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,))],
    "band_bounce": [("deep", "Only deep stretches", "Bands 2.5 deviations wide", {"width": 2.5}, ()),
                    ("sideways", "Only in sideways markets", "Skips strong trends", {}, (F("calm"),))],
    "stoch_bounce": [("extreme", "Only extremes", "Bottom 10, top 90", {"oversold": 10, "overbought": 90}, ()),
                     ("sideways", "Only in sideways markets", "Skips strong trends", {}, (F("calm"),))],
    "vwap_stretch": [("far", "Only big stretches", "2.5 normal moves away", {"stretch": 2.5}, ()),
                     ("afternoon", "After 11:30 only", "Skips the busy morning", {}, (F("time", start=135, end=330),))],
    "down_streak": [("four", "Four in a row", "Waits for 4 lower closes", {"count": 4}, ()),
                    ("two", "Two in a row", "Buys after 2 lower closes", {"count": 2}, ()),
                    ("with_trend", "In an up trend only", "Only above the 200-candle average", {}, (TREND_F,))],
    "ibs": [("extreme", "Only extremes", "Bottom 10% and top 10%", {"low": 0.1, "high": 0.9}, ()),
            ("with_trend", "In an up trend only", "Only above the 200-candle average", {}, (TREND_F,))],
    "donchian": [("turtle", "Long breakout", "55-candle high, 20-candle exit", {"period": 55, "exit": 20}, ()),
                 ("short", "Short breakout", "10-candle high, 5-candle exit", {"period": 10, "exit": 5}, ()),
                 ("busy", "With busy trading", "Only with above-normal volume", {}, (VOL_F,))],
    "squeeze": [("long_calm", "Longer calm", "Compares with 100 candles", {"lookback": 100}, ()),
                ("narrow", "Narrow bands", "1.5 deviations wide", {"width": 1.5}, ())],
    "nr_break": [("nr4", "NR4", "Smallest of 4 candles", {"count": 4}, ()),
                 ("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,))],
    "vol_breakout": [("small", "Smaller move", "0.3 of yesterday’s range", {"k": 0.3}, ()),
                     ("big", "Bigger move", "0.8 of yesterday’s range", {"k": 0.8}, ())],
    "obv_trend": [("slow", "Slower", "50-candle average", {"period": 50}, ()),
                  ("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,))],
    "volume_spike": [("smaller", "Smaller spikes", "1.5 times normal volume", {"size": 1.5}, ()),
                     ("huge", "Only huge spikes", "3 times normal volume", {"size": 3.0}, ())],
    "cmf": [("strong", "Stronger flow", "Level 0.1", {"level": 0.1}, ()),
            ("short", "Shorter", "10 candles", {"period": 10}, ())],
    "force_index": [("short", "Very short", "2-candle smoothing", {"period": 2}, ()),
                    ("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,))],
    "engulfing": [("busy", "With busy trading", "Only with above-normal volume", {}, (VOL_F,)),
                  ("long_hold", "Hold longer", "Hold 12 candles", {"hold": 12}, ())],
    "hammer": [("busy", "With busy trading", "Only with above-normal volume", {}, (VOL_F,)),
               ("long_fall", "After a longer fall", "Fall measured over 20 candles", {"trend": 20}, ())],
    "inside_bar": [("long_hold", "Hold longer", "Hold 12 candles", {"hold": 12}, ()),
                   ("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,))],
    "three_soldiers": [("strong", "Only in a strong trend", "Only while ADX is high", {}, (F("strong"),)),
                       ("long_hold", "Hold longer", "Hold 12 candles", {"hold": 12}, ())],
    "star": [("busy", "With busy trading", "Only with above-normal volume", {}, (VOL_F,)),
             ("short_hold", "Short hold", "Hold 3 candles", {"hold": 3}, ())],
    "piercing": [("short_hold", "Short hold", "Hold 3 candles", {"hold": 3}, ()),
                 ("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,))],
    "prev_day_break": [("busy", "With busy trading", "Only with above-normal volume", {}, (VOL_F,)),
                       ("morning", "Morning only", "Only between 9:30 and 11:30", {}, (MORNING,))],
    "gap_go": [("big", "Bigger gaps", "Gap of 1% or more", {"gap": 1.0}, ()),
               ("small", "Smaller gaps", "Gap of 0.3% or more", {"gap": 0.3}, ())],
    "gap_fill": [("big", "Bigger gaps", "Gap of 1% or more", {"gap": 1.0}, ()),
                 ("sideways", "Only in sideways markets", "Skips strong trends", {}, (F("calm"),))],
    "pivot_cross": [("with_trend", "With the long-term trend", "Only with the 200-candle trend", {}, (TREND_F,)),
                    ("morning", "Morning only", "Only between 9:30 and 11:30", {}, (MORNING,))],
    "failed_break": [("busy", "With busy trading", "Only with above-normal volume", {}, (VOL_F,)),
                     ("morning", "Morning only", "Only between 9:30 and 11:30", {}, (MORNING,))],
}

PRESETS: list[Preset] = []
for _idea in IDEAS:
    PRESETS.append(Preset(_idea.id, _idea.id, _idea.name, "The usual settings"))
    for _slug, _name, _why, _params, _filters in EXTRAS.get(_idea.id, []):
        PRESETS.append(Preset(f"{_idea.id}.{_slug}", _idea.id, f"{_idea.name}: {_name}", _why, _params, _filters))

# A short list for beginners: well-known, easy to understand, one per family where possible.
START_HERE = ["ema_cross", "orb", "rsi_reversion", "supertrend", "prev_day_break", "vwap_trend"]


# --- the picture on each card: a tiny made-up example -------------------------------------------

_examples: dict[str, dict] = {}


def example(preset_id: str) -> dict:
    """Closes and signal points on FIXED made-up prices, so every card shows what its rule looks for."""
    from datetime import date, timedelta  # local: only needed here

    from . import providers, strategies
    preset = next((p for p in PRESETS if p.id == preset_id), None)
    if preset is None:
        raise ValueError(f"Unknown preset: {preset_id}")
    if preset_id in _examples:
        return _examples[preset_id]
    demo, idea = providers.DemoProvider(), next(i for i in IDEAS if i.id == preset.idea)
    multi = idea.horizon == "multi-day"
    days, day, frames = (160 if multi else 5), date(2026, 3, 27), []
    while len(frames) < days:
        if day.weekday() < 5:
            frames.append(demo._day("EXAMPLE", day))
        day -= timedelta(days=1)
    df = pd.concat(frames[::-1], ignore_index=True)
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("Asia/Kolkata")
    df = providers.resample(df, "1d" if multi else "5m")
    le, _, se, _ = strategies.signals(df, preset.idea, preset.params, None, list(preset.filters))
    show = slice(len(df) - (120 if multi else 225), len(df))  # the last 3 days (or 120 days)
    closes = df.close.iloc[show].round(2).tolist()
    first = show.start
    out = {"closes": closes, "candle": "1d" if multi else "5m",
           "buys": [int(i - first) for i in np.flatnonzero(le) if i >= first],
           "shorts": [int(i - first) for i in np.flatnonzero(se) if i >= first]}
    _examples[preset_id] = out
    return out
