"""Every indicator checked against values worked out by hand (the working is in the comments)."""
import numpy as np
import pandas as pd
import pytest

from app import indicators as ind
from app import market

# Five 5-minute candles on one day.   open  high  low  close  volume
ROWS = [(10, 11, 9, 10, 100), (10, 12, 10, 11, 200), (11, 13, 11, 12, 300), (12, 12, 10, 11, 400), (11, 14, 12, 13, 500)]


def candles(rows=ROWS, start="2026-12-01 09:15", freq="5min"):
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"]).astype(float)
    df.insert(0, "ts", pd.date_range(start, periods=len(rows), freq=freq, tz=market.IST))
    return df


DF = candles()
C = DF.close  # 10, 11, 12, 11, 13
approx = lambda x: pytest.approx(x, abs=1e-3)  # noqa: E731


def values(s, idx):
    return [float(s.iloc[i]) for i in idx]


def nans(s, idx):
    return all(np.isnan(s.iloc[i]) for i in idx)


def test_sma():
    # (10+11+12)/3 = 11, (11+12+11)/3 = 11.333, (12+11+13)/3 = 12
    s = ind.sma(C, 3)
    assert nans(s, [0, 1]) and values(s, [2, 3, 4]) == approx([11, 11.3333, 12])


def test_ema():
    # alpha = 2/(3+1) = 0.5: 10 -> 10.5 -> 11.25 -> 11.125 -> 12.0625, shown from the 3rd candle
    s = ind.ema(C, 3)
    assert nans(s, [0, 1]) and values(s, [2, 3, 4]) == approx([11.25, 11.125, 12.0625])


def test_rsi():
    # gains 1,1,0,2 and losses 0,0,1,0; Wilder alpha 1/2: avg gain 1,1,0.5,1.25; avg loss 0,0,0.5,0.25
    # candle 2: no losses -> 100; candle 3: 0.5/0.5 -> 50; candle 4: 1.25/0.25 = 5 -> 100 - 100/6 = 83.33
    assert values(ind.rsi(C, 2), [2, 3, 4]) == approx([100, 50, 83.3333])


def test_atr():
    # true ranges 2,2,2,2,3 (last: high 14 - previous close 11 = 3); Wilder alpha 1/2 -> 2,2,2,2.5
    assert values(ind.atr(DF, 2), [1, 2, 3, 4]) == approx([2, 2, 2, 2.5])


def test_vwap_resets_each_day():
    # typical prices 10, 11, 12 with volumes 100, 200, 300:
    # 10; (1000+2200)/300 = 10.667; (3200+3600)/600 = 11.333; the next day starts again
    df = candles(ROWS[:3] + ROWS[:1], freq="5min")
    df.loc[3, "ts"] = df.ts[0] + pd.Timedelta(days=1)
    assert values(ind.vwap(df), [0, 1, 2, 3]) == approx([10, 10.6667, 11.3333, 10])


def test_macd():
    # fast EMA(2), alpha 2/3: 10, 10.667, 11.556, 11.185, 12.395 ; slow EMA(3): -, -, 11.25, 11.125, 12.0625
    # MACD line: 0.30556, 0.06019, 0.33256 ; signal EMA(2) of the line: 0.30556 -> 0.14198 -> 0.26903
    line, sig = ind.macd(C, 2, 3, 2)
    assert values(line, [2, 3, 4]) == approx([0.305556, 0.060185, 0.332562])
    assert nans(sig, [2]) and values(sig, [3, 4]) == approx([0.141975, 0.269033])


def test_stochastic():
    # %K(3): candle 2: (12-9)/(13-9) = 75; candle 3: (11-10)/(13-10) = 33.33; candle 4: (13-10)/(14-10) = 75
    k, d = ind.stochastic(DF, 3, 2)
    assert values(k, [2, 3, 4]) == approx([75, 33.3333, 75])
    assert values(d, [3, 4]) == approx([54.1667, 54.1667])


def test_bollinger():
    # closes 10, 11, 12: mean 11, population std sqrt(2/3) = 0.8165 -> 11 +/- 1.633
    mid, up, lo = ind.bollinger(C, 3, 2)
    assert values(mid, [2]) == approx([11]) and values(up, [2]) == approx([12.63299]) and values(lo, [2]) == approx([9.36701])


def test_cci():
    # typical prices 10, 11, 12, 11, 13. Candle 2: mean 11, mean deviation 2/3 -> (12-11)/(0.015*2/3) = 100
    # candle 3: mean 11.333, deviation 0.4444 -> -0.3333/0.006667 = -50
    assert values(ind.cci(DF, 3), [2, 3]) == approx([100, -50])


def test_adx():
    # up moves 1,1,-1,2 / down moves -1,-1,1,-2 -> +DM 1,1,0,2 and -DM 0,0,1,0 ; true range 2,2,2,3 -> ATR 2,2,2,2.5
    # smoothed +DM 1,1,0.5,1.25 and -DM 0,0,0.5,0.25 -> +DI 50,25,50 and -DI 0,25,10 (candles 2-4)
    # DX 100, 0, 66.67 -> ADX (alpha 1/2) 100, 50, 58.33
    pdi, mdi, adx = ind.adx(DF, 2)
    assert values(pdi, [2, 3, 4]) == approx([50, 25, 50])
    assert values(mdi, [2, 3, 4]) == approx([0, 25, 10])
    assert nans(adx, [1]) and values(adx, [3, 4]) == approx([50, 58.3333])


def test_parabolic_sar():
    # Starts up (12 >= 11), dot at the first low 9, extreme 12, step 0.02.
    # candle 2: 9 + 0.02*3 = 9.06, capped at the lows of the last 2 candles (9) -> 9; new high 13, step 0.04
    # candle 3: 9 + 0.04*4 = 9.16 ; candle 4: 9.16 + 0.04*3.84 = 9.3136, new high 14, step 0.06
    # candle 5: 9.3136 + 0.06*4.6864 = 9.5948, but the low (8) is below it -> flips down, dot jumps to 14
    df = candles(ROWS + [(12, 11, 8, 9, 100)])
    sar, trend = ind.psar(df, 0.02, 0.2)
    assert values(sar, [1, 2, 3, 4, 5]) == approx([9, 9, 9.16, 9.3136, 14])
    assert list(trend) == [0, 1, 1, 1, 1, -1]


def test_aroon():
    # highs 11,12,13,12,14 ; candle 2: newest high is this candle -> 100 ; candle 3: high was 1 candle ago -> 50
    # lows 9,10,11,10,12 ; candle 2: low was 2 candles ago -> 0 ; candle 3: low (10) is this candle -> 100
    up, down = ind.aroon(DF, 2)
    assert values(up, [2, 3]) == approx([100, 50]) and values(down, [2, 3]) == approx([0, 100])


def test_rate_of_change():
    # 12/10 - 1 = 20%, 11/11 - 1 = 0%, 13/12 - 1 = 8.33%
    assert values(ind.roc(C, 2), [2, 3, 4]) == approx([20, 0, 8.3333])


def test_obv():
    # +200 (up), +300 (up), -400 (down), +500 (up)
    assert list(ind.obv(DF)) == [0, 200, 500, 100, 600]


def test_chaikin_money_flow():
    # close at high -> +1, at low -> -1, 9.5 in 8..10 -> +0.5
    # 2 candles: (100*1 + 300*-1)/400 = -0.5 ; (300*-1 + 200*0.5)/500 = -0.4
    df = candles([(9, 10, 8, 10, 100), (9, 10, 8, 8, 300), (9, 10, 8, 9.5, 200)])
    assert values(ind.cmf(df, 2), [1, 2]) == approx([-0.5, -0.4])


def test_force_index():
    # change x volume: 1*200, 1*300, -1*400, 2*500 (an EMA of 1 candle changes nothing)
    assert values(ind.force(DF, 1), [1, 2, 3, 4]) == approx([200, 300, -400, 1000])


def test_slope():
    # best line through 10,11,12 rises 1 per candle; through 11,12,11 it is flat; through 12,11,13 it rises 0.5
    assert values(ind.slope(C, 3), [2, 3, 4]) == approx([1, 0, 0.5])


def test_heikin_ashi():
    # close = (o+h+l+c)/4: 10, 10.75 ; open: (10+10)/2 = 10, then (10+10)/2 = 10, then (10+10.75)/2 = 10.375
    o, c = ind.heikin_ashi(DF)
    assert values(c, [0, 1]) == approx([10, 10.75]) and values(o, [0, 1, 2]) == approx([10, 10, 10.375])


def test_midpoint_and_channel():
    # middle of the 2-candle range at candle 1: (12 + 9)/2 = 10.5
    assert values(ind.midpoint(DF, 2), [1]) == approx([10.5])
    # channel uses the candles BEFORE: at candle 2 the high of candles 0-1 is 12 and the low is 9
    hi, lo = ind.channel(DF, 2)
    assert values(hi, [2]) == approx([12]) and values(lo, [2]) == approx([9]) and nans(hi, [1])


def test_bar_strength():
    # (10-9)/(11-9) = 0.5 ; a candle with no range has no value
    df = candles([(10, 11, 9, 10, 1), (10, 10, 10, 10, 1)])
    s = ind.bar_strength(df)
    assert values(s, [0]) == approx([0.5]) and nans(s, [1])


def test_day_levels():
    # day 1: high 12, low 9, close 11 -> pivot (12+9+11)/3 = 10.667, R1 = 2*10.667-9 = 12.333, S1 = 2*10.667-12 = 9.333
    df = candles([(9.5, 11, 9, 10, 1), (10, 12, 10, 11, 1), (12, 13, 11.5, 12.5, 1), (12.5, 13, 12, 12, 1)])
    df.loc[2:, "ts"] = df.ts[2:] + pd.Timedelta(days=1)
    lv = ind.day_levels(df)
    assert nans(lv.prev_high, [0, 1])  # nothing is known about the day before the first one
    assert values(lv.prev_high, [2, 3]) == [12, 12] and values(lv.prev_low, [2]) == [9] and values(lv.prev_close, [2]) == [11]
    assert values(lv["pivot"], [2]) == approx([10.6667]) and values(lv.r1, [2]) == approx([12.3333])
    assert values(lv.s1, [2]) == approx([9.3333])
    assert values(lv.day_open, [0, 1, 2, 3]) == [9.5, 9.5, 12, 12]
    assert list(lv.first_bar) == [True, False, True, False]
