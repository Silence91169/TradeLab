import gzip
import json
from datetime import datetime, timedelta

import httpx
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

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


def forced(monkeypatch, n, entry_at, exit_at=None):
    le, lx, off = np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool)
    le[entry_at] = True
    if exit_at is not None:
        lx[exit_at] = True
    monkeypatch.setattr(strategies, "signals", lambda *a, **k: [le, lx, off, off])


FLAT = (100, 100.1, 99.9, 100)
NO_SLIP = {"slippage_bps": 0, "stop_pct": 1, "target_pct": 2}


def test_signal_fills_on_next_bar_open(monkeypatch):
    rows = [FLAT] * 40
    rows[11] = (100.5, 100.6, 100.4, 100.5)
    forced(monkeypatch, 40, 10, 20)
    t = backtest.run(bars(rows), "x", overrides=NO_SLIP)["trades"][0]
    assert t["entry"] == 100.5 and t["reason"] == "signal"


def test_stop_wins_when_bar_touches_both(monkeypatch):
    rows = [FLAT] * 40
    rows[12] = (100, 103, 98, 100)
    forced(monkeypatch, 40, 10)
    t = backtest.run(bars(rows), "x", overrides=NO_SLIP)["trades"][0]
    assert t["reason"] == "stop" and t["exit"] == 99.0


def test_gap_through_stop_fills_at_open(monkeypatch):
    rows = [FLAT] * 40
    rows[12] = (97, 97.5, 96.5, 97)
    forced(monkeypatch, 40, 10)
    assert backtest.run(bars(rows), "x", overrides=NO_SLIP)["trades"][0]["exit"] == 97.0


def test_intraday_is_squared_off(monkeypatch):
    rows = [FLAT] * 75  # 09:15 to 15:25
    forced(monkeypatch, 75, 10)
    t = backtest.run(bars(rows), "x", overrides=NO_SLIP)["trades"][0]
    assert t["reason"] == "square-off" and "T15:15" in t["exit_time"]


def test_costs_make_a_flat_trade_lose(monkeypatch):
    forced(monkeypatch, 40, 10, 20)
    r = backtest.run(bars([FLAT] * 40), "x")
    assert r["metrics"]["net_pnl"] < 0 < r["metrics"]["total_charges"]


def test_charges_by_hand():
    # buy 1,00,000 sell 1,01,000 intraday
    brokerage = 40
    txn, sebi = 201000 * 0.0000307, 201000 * 0.000001
    expected = brokerage + txn + sebi + 101000 * 0.00025 + 100000 * 0.00003 + 0.18 * (brokerage + txn + sebi)
    assert charges(100000, 101000) == pytest.approx(expected, abs=0.01)


def test_position_size_respects_risk_and_cash():
    s = backtest.settings({"capital": 100000, "risk_pct": 1, "stop_pct": 2})
    assert backtest.position_size(100000, 500, s) == 100  # risk Rs 1000 / Rs 10 per share
    s = backtest.settings({"risk_pct": 50, "stop_pct": 1})
    assert backtest.position_size(100000, 500, s) == 200  # cash cap


@pytest.mark.parametrize("name", list(strategies.REGISTRY))
def test_no_lookahead(name):
    df = providers.DemoProvider().candles("TCS", "5m", 6)
    full = strategies.signals(df, name)
    cut = len(df) - 40
    part = strategies.signals(df.iloc[:cut].copy(), name)
    for a, b in zip(full, part):
        assert (a[:cut] == b).all()


def test_custom_rules_and_bad_input():
    df = providers.DemoProvider().candles("TCS", "5m", 6)
    rule = {"long_entry": [{"left": {"type": "rsi", "period": 14}, "op": "<",
                            "right": {"type": "value", "value": 101}}]}
    le, *_ = strategies.signals(df, "custom", custom=rule)
    assert le.sum() > 0
    with pytest.raises(ValueError):
        strategies.signals(df, "custom", custom={"long_entry": [{"left": {"type": "__import__"},
                                                                  "op": ">", "right": {"type": "close"}}]})


def test_rsi_range():
    r = indicators.rsi(pd.Series(np.arange(1.0, 50.0))).dropna()
    assert (r == 100).all()


def test_forming_candle_is_ignored():
    df = bars([FLAT] * 10)
    now = datetime(2026, 12, 1, 9, 57, tzinfo=market.IST)
    closed = signals.closed_only(df, "5m", now)
    assert closed.ts.iloc[-1].strftime("%H:%M") == "09:50"


def test_paper_round_trip():
    tid = paper.open_trade("TCS", "LONG", 10, 100.0, stop=99, target=102)
    book = paper.book(lambda s: {"TCS": {"price": 98.0}})
    assert book["open"][0]["alert"] == "STOP HIT"
    assert paper.close_trade(tid, 102.0)["pnl"] < 20
    with pytest.raises(ValueError):
        paper.close_trade(tid, 102.0)
    with pytest.raises(ValueError):
        paper.open_trade("TCS", "LONG", 10, 100.0, stop=101)


def test_upstox_parsing_with_fake_server():
    today = market.now().date()
    seen = []

    def handler(req: httpx.Request):
        path = req.url.raw_path.decode()
        seen.append(path)
        if "assets.upstox.com" in str(req.url):
            items = [{"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": "ABC",
                      "instrument_key": "NSE_EQ|INE000"}]
            return httpx.Response(200, content=gzip.compress(json.dumps(items).encode()))
        if "market-quote" in path:
            data = {"NSE_EQ:ABC": {"last_price": 12.5, "instrument_token": "NSE_EQ|INE000", "cp": 12}}
        else:
            day = today if "intraday" in path else today - timedelta(days=1)
            data = {"candles": [[f"{day}T09:20:00+05:30", 2, 3, 1, 2, 10, 0],
                                [f"{day}T09:15:00+05:30", 1, 2, 1, 2, 10, 0]]}
        return httpx.Response(200, json={"status": "success", "data": data})

    p = providers.UpstoxProvider("test-token", httpx.Client(transport=httpx.MockTransport(handler)))
    df = p.candles("ABC", "5m", 3)
    assert len(df) == 4 and df.ts.is_monotonic_increasing
    assert any("NSE_EQ%7CINE000/minutes/5" in s for s in seen)
    assert p.quotes(["ABC"])["ABC"]["price"] == 12.5
    before = len(seen)
    p.candles("ABC", "5m", 3)
    assert len(seen) == before + 1  # only today's candles are fetched again


def test_api_end_to_end():
    from app.main import app
    c = TestClient(app)
    assert c.get("/api/status").json()["real_data"] is False
    r = c.post("/api/backtest", json={"symbol": "RELIANCE", "strategy": "ema_cross", "days": 15})
    assert r.status_code == 200 and r.json()["metrics"]["trades"] > 0
    r = c.post("/api/optimize", json={"days": 15, "grid": {"fast": [5, 9], "slow": [21, 30]}})
    assert len(r.json()["rows"]) == 4
    assert len(c.post("/api/scan", json={"symbols": ["TCS", "SBIN"]}).json()) == 2
    tid = c.post("/api/paper", json={"symbol": "TCS", "qty": 1}).json()["id"]
    assert c.post(f"/api/paper/{tid}/close").status_code == 200
    csv = "ts,open,high,low,close,volume\n2026-12-01 09:15,1,2,0.5,1.5,100"
    assert c.post("/api/import", json={"symbol": "X", "interval": "5m", "text": csv}).json()["rows"] == 1
    r = c.post("/api/import", json={"symbol": "X", "interval": "5m", "text": "a,b\n1,2"})
    assert r.status_code == 400 and r.json()["detail"].startswith("Bad CSV")  # user error, not a data-source failure
    assert c.post("/api/strategies", json={"name": "mine"}).status_code == 200
    assert c.get("/api/strategies").json()[0]["name"] == "mine"
    assert c.post("/api/backtest", json={"strategy": "nope"}).status_code == 400
    assert c.get("/api/status", headers={"host": "evil.example"}).status_code == 400
