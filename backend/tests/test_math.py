"""Hand-calculated checks of quantity, stop, target, slippage, charges and P&L, plus no-look-ahead checks.

Every expected number below was worked out by hand (shown in the comments), not by calling the code under test.
"""
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from app import backtest, config, indicators, market, paper, providers, signals, strategies
from app.charges import charges


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")


def bars(rows, start="2026-12-01 09:15"):
    ts = pd.date_range(start, periods=len(rows), freq="5min", tz=market.IST)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df["ts"], df["volume"] = ts, 1000.0
    return df


def forced(monkeypatch, n, long_in=None, long_out=None, short_in=None, short_out=None):
    sig = [np.zeros(n, bool) for _ in range(4)]
    for k, i in enumerate((long_in, long_out, short_in, short_out)):
        if i is not None:
            sig[k][i] = True
    monkeypatch.setattr(strategies, "signals", lambda *a, **k: sig)


FLAT = (100, 100.1, 99.9, 100)
BASE = {"capital": 100000, "risk_pct": 1, "stop_pct": 1, "target_pct": 2, "slippage_bps": 0, "leverage": 1}


# ---------- charges by hand ----------

def test_charges_intraday_brokerage_capped_at_20():
    # buy 1,00,000 sell 99,000: brokerage min(30,20)+min(29.7,20)=40; txn 199000*0.0000307=6.1093;
    # sebi 0.199; stt 99000*0.00025=24.75; stamp 100000*0.00003=3; gst 0.18*(40+6.1093+0.199)=8.3355
    assert charges(100000, 99000) == 82.39


def test_charges_intraday_small_trade_below_cap():
    # buy 10,000 sell 10,100: brokerage 3+3.03=6.03; txn 20100*0.0000307=0.61707; sebi 0.0201;
    # stt 10100*0.00025=2.525; stamp 0.3; gst 0.18*(6.03+0.61707+0.0201)=1.20009 -> 10.69
    assert charges(10000, 10100) == 10.69


def test_charges_delivery():
    # buy 1,00,000 sell 1,01,000: brokerage 0; txn 201000*0.0000307=6.1707; sebi 0.201;
    # stt 0.001*201000=201; stamp 0.00015*100000=15; gst 0.18*(6.1707+0.201)=1.14691 -> 223.52
    assert charges(100000, 101000, "delivery") == 223.52


# ---------- quantity ----------

def test_quantity_by_risk():
    # risk 1% of 1,00,000 = 1,000; stop 1% of 100 = 1 per share -> 1,000 shares; cash allows 1,000
    s = backtest.settings(BASE)
    assert backtest.position_size(100000, 100, s) == 1000


def test_quantity_capped_by_cash_and_leverage():
    # risk 5% = 5,000 / (1% of 500 = 5) = 1,000 shares, but cash 1,00,000 x 2 / 500 = 400 shares
    s = backtest.settings({**BASE, "risk_pct": 5, "leverage": 2})
    assert backtest.position_size(100000, 500, s) == 400


def test_quantity_rounds_down_never_up():
    # risk 1,000 / (0.7% of 333 = 2.331) = 429.0004 -> 429 (cash cap 300.3 -> 300 wins)
    s = backtest.settings({**BASE, "stop_pct": 0.7})
    assert backtest.position_size(100000, 333, s) == 300
    s = backtest.settings({**BASE, "stop_pct": 0.7, "leverage": 5})
    assert backtest.position_size(100000, 333, s) == 429


# ---------- trades by hand ----------

def test_long_stop_trade_by_hand(monkeypatch):
    rows = [FLAT] * 40
    rows[12] = (100, 100.2, 98.5, 99)  # low goes through the stop at 99
    forced(monkeypatch, 40, long_in=10)
    t = backtest.run(bars(rows), "x", overrides=BASE)["trades"][0]
    # fill at bar 11 open 100; qty 1,000; stop 99; P&L -1,000 - 82.39
    assert (t["entry"], t["qty"], t["exit"], t["reason"]) == (100, 1000, 99, "stop")
    assert t["charges"] == 82.39 and t["pnl"] == -1082.39
    assert t["entry_time"].endswith("10:10:00+05:30")  # bar 11, the candle AFTER the signal


def test_long_target_trade_by_hand(monkeypatch):
    rows = [FLAT] * 40
    rows[12] = (100, 102.5, 99.5, 102)
    forced(monkeypatch, 40, long_in=10)
    t = backtest.run(bars(rows), "x", overrides=BASE)["trades"][0]
    # target 2% = 102; charges(1,00,000, 1,02,000): brokerage 40; txn 6.2014; sebi 0.202; stt 25.5;
    # stamp 3; gst 0.18*46.4034=8.35261 -> 83.26; P&L 2,000 - 83.26 = 1,916.74
    assert (t["exit"], t["reason"], t["charges"], t["pnl"]) == (102, "target", 83.26, 1916.74)


def test_gap_past_target_fills_at_the_open(monkeypatch):
    rows = [FLAT] * 40
    rows[12] = (103, 103.5, 102.8, 103)
    forced(monkeypatch, 40, long_in=10)
    assert backtest.run(bars(rows), "x", overrides=BASE)["trades"][0]["exit"] == 103


def test_short_stop_trade_by_hand(monkeypatch):
    rows = [FLAT] * 40
    rows[12] = (100, 101.5, 99.8, 101)
    forced(monkeypatch, 40, short_in=10)
    t = backtest.run(bars(rows), "x", overrides={**BASE, "allow_short": True})["trades"][0]
    # short 1,000 at 100, stop 101: bought back at 101. charges(buy 1,01,000, sell 1,00,000): brokerage 40;
    # txn 6.1707; sebi 0.201; stt 25; stamp 3.03; gst 0.18*46.3717=8.34691 -> 82.75; P&L -1,000 - 82.75
    assert (t["side"], t["exit"], t["charges"], t["pnl"]) == ("SHORT", 101, 82.75, -1082.75)


def test_short_ignored_when_not_allowed(monkeypatch):
    forced(monkeypatch, 40, short_in=10)
    assert backtest.run(bars([FLAT] * 40), "x", overrides=BASE)["trades"] == []


def test_slippage_by_hand(monkeypatch):
    rows = [FLAT] * 40
    forced(monkeypatch, 40, long_in=10, long_out=20)
    t = backtest.run(bars(rows), "x", overrides={**BASE, "slippage_bps": 10})["trades"][0]
    # 10 bp: buy fill 100*1.001=100.1, sell fill 100*0.999=99.9
    # qty: risk 1,000/(100.1*1%)=999.0 and cash 1,00,000/100.1=999.0 -> 999
    # buy value 99,999.9, sell value 99,800.1 -> brokerage 40; txn 199800*0.0000307=6.13386; sebi 0.1998;
    # stt 99800.1*0.00025=24.950025; stamp 99999.9*0.00003=2.999997; gst 0.18*46.33366=8.34006 -> 82.62
    # P&L (99.9-100.1)*999 = -199.8, minus 82.62 = -282.42
    assert (t["entry"], t["exit"], t["qty"], t["charges"], t["pnl"]) == (100.1, 99.9, 999, 82.62, -282.42)


def test_square_off_at_15_15_by_hand(monkeypatch):
    rows = [FLAT] * 75
    rows[72] = (101, 101.1, 100.9, 101)  # 15:15 candle opens at 101
    forced(monkeypatch, 75, long_in=10)
    t = backtest.run(bars(rows), "x", overrides=BASE)["trades"][0]
    assert (t["exit"], t["reason"]) == (101, "square-off") and "T15:15" in t["exit_time"]


def test_no_entry_after_last_entry_time(monkeypatch):
    forced(monkeypatch, 75, long_in=69)  # signal 15:00 -> would fill 15:05, after the 15:00 cut-off
    assert backtest.run(bars([FLAT] * 75), "x", overrides=BASE)["trades"] == []


# ---------- metrics by hand ----------

def test_metrics_by_hand():
    trades = [{"pnl": 100.0, "charges": 10.0}, {"pnl": -50.0, "charges": 10.0}]
    days = [datetime(2026, 12, 1).date()] * 4
    m = backtest.metrics(trades, [100000, 110000, 99000, 105000], days, backtest.settings({}), 100, 110)
    # net 50 -> 0.05% of 1,00,000; 1 win of 2 = 50%; profit factor 100/50 = 2; average 25
    # buy & hold 100 -> 110 = 10%; biggest drop from the 1,10,000 peak to 99,000 = 10%
    assert (m["net_pnl"], m["return_pct"], m["win_rate"], m["profit_factor"], m["expectancy"]) == (50, 0.05, 50, 2, 25)
    assert (m["buy_hold_pct"], m["max_drawdown_pct"], m["total_charges"]) == (10, 10, 20)


def test_equity_curve_ends_at_capital_plus_net_pnl():
    df = providers.DemoProvider().candles("TCS", "5m", 10)
    r = backtest.run(df, "ema_cross")
    assert r["equity"][-1]["value"] == pytest.approx(100000 + r["metrics"]["net_pnl"], abs=0.05)


# ---------- live signal numbers by hand ----------

def test_signal_stop_target_and_qty_by_hand(monkeypatch):
    rows = [(200, 200.2, 199.8, 200)] * 40
    df = bars(rows)
    forced(monkeypatch, 40, long_in=39)
    now = datetime(2026, 12, 1, 12, 30, tzinfo=market.IST)  # after the last candle (12:30 start + 5m)
    out = signals.evaluate(df, "5m", "x", overrides={"stop_pct": 0.7, "target_pct": 1.4}, now=now + pd.Timedelta(minutes=5))
    # stop 200*(1-0.007)=198.6; target 200*1.014=202.8
    # qty: risk 1,000 / (200*0.7%=1.4) = 714.28, cash 1,00,000/200 = 500 -> 500
    assert (out["action"], out["stop"], out["target"], out["qty"]) == ("BUY", 198.6, 202.8, 500)


# ---------- paper trading by hand ----------

def test_paper_long_pnl_by_hand():
    tid = paper.open_trade("TCS", "LONG", 10, 100.0)
    # charges(1,000, 1,020): brokerage 0.3+0.306; txn 0.062014; sebi 0.00202; stt 0.255; stamp 0.03;
    # gst 0.18*0.670034=0.120606 -> 1.08; P&L 20 - 1.08 = 18.92
    assert paper.close_trade(tid, 102.0) == {"id": tid, "pnl": 18.92, "charges": 1.08}


def test_paper_short_pnl_by_hand():
    tid = paper.open_trade("TCS", "SHORT", 10, 100.0)
    # bought back at 98: charges(buy 980, sell 1,000): brokerage 0.294+0.3; txn 0.060786; sebi 0.00198;
    # stt 0.25; stamp 0.0294; gst 0.18*0.656766=0.118218 -> 1.05; P&L 20 - 1.05 = 18.95
    assert paper.close_trade(tid, 98.0) == {"id": tid, "pnl": 18.95, "charges": 1.05}


def test_paper_alerts_by_hand():
    paper.open_trade("TCS", "LONG", 1, 100.0, stop=99, target=102)
    assert paper.book(lambda s: {"TCS": {"price": 102.0}})["open"][0]["alert"] == "TARGET HIT"
    assert paper.book(lambda s: {"TCS": {"price": 99.0}})["open"][0]["alert"] == "STOP HIT"


# ---------- nothing uses future candles ----------

DEMO = providers.DemoProvider().candles("INFY", "5m", 8)


@pytest.mark.parametrize("name,fn", [
    ("ema", lambda d: indicators.ema(d.close, 9)), ("sma", lambda d: indicators.sma(d.close, 9)),
    ("rsi", lambda d: indicators.rsi(d.close, 14)), ("atr", lambda d: indicators.atr(d, 14)),
    ("vwap", indicators.vwap), ("supertrend", lambda d: indicators.supertrend(d, 10, 3.0)),
])
def test_indicators_use_only_past_candles(name, fn):
    full = fn(DEMO)
    for cut in (50, 200, len(DEMO) - 7):
        part = fn(DEMO.iloc[:cut].copy())
        pd.testing.assert_series_equal(full.iloc[:cut], part, check_names=False)


def wild_future(df, cut, seed=1):
    """Same past, completely different future."""
    out = df.copy()
    rng = np.random.default_rng(seed)
    n = len(out) - cut
    jump = out.close.iloc[cut - 1] * rng.uniform(0.5, 1.5, n)
    out.loc[cut:, "open"], out.loc[cut:, "close"] = jump, jump[::-1]
    out.loc[cut:, "high"] = np.maximum(out.open[cut:], out.close[cut:]) * 1.02
    out.loc[cut:, "low"] = np.minimum(out.open[cut:], out.close[cut:]) * 0.98
    return out


# The original five ideas plus custom rules. Every library preset gets the same check in
# test_library.py (with data on which each preset actually trades).
@pytest.mark.parametrize("name", ["ema_cross", "rsi_reversion", "vwap_trend", "orb", "supertrend", "custom"])
def test_backtest_past_does_not_change_when_future_changes(name):
    custom = {"long_entry": [{"left": {"type": "ema", "period": 5}, "op": "crosses_above", "right": {"type": "vwap"}}],
              "long_exit": [{"left": {"type": "rsi", "period": 7}, "op": ">", "right": {"type": "value", "value": 60}}]}
    cut = len(DEMO) - 120
    a = backtest.run(DEMO, name, custom=custom, overrides={"allow_short": True})
    b = backtest.run(wild_future(DEMO, cut), name, custom=custom, overrides={"allow_short": True})
    cut_time = DEMO.ts.iloc[cut - 1].isoformat()
    # every trade that was closed before the future changed must be identical
    done_a = [t for t in a["trades"] if t["exit_time"] < cut_time]
    done_b = [t for t in b["trades"] if t["exit_time"] < cut_time]
    assert done_a == done_b and len(done_a) > 0
    # and so must the equity curve up to that point
    assert a["equity"][:cut - 1] == b["equity"][:cut - 1]


def test_live_signal_ignores_candles_after_now():
    now = DEMO.ts.iloc[300] + pd.Timedelta(minutes=5)  # candle 300 has just closed
    a = signals.evaluate(DEMO.iloc[:301], "5m", "ema_cross", now=now)
    b = signals.evaluate(wild_future(DEMO, 301), "5m", "ema_cross", now=now)
    assert a == b and a["candle"] == DEMO.ts.iloc[300].isoformat()
