"""Phase 3: position size, daily limits, warnings, screener, journal insights, Telegram (fake server only)."""
import json
import logging
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import config, db, market, notify, paper, providers, signals

OPEN_TIME = datetime(2026, 12, 2, 11, 0, tzinfo=market.IST)     # a Wednesday, market open
CLOSED_TIME = datetime(2026, 12, 2, 18, 0, tzinfo=market.IST)
TOKEN = "123456:FAKE-token-for-tests"


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")
    monkeypatch.setattr(market, "now", lambda: OPEN_TIME)
    notify._sent.clear()


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)


# --- position size -----------------------------------------------------------------------------

def test_position_size_by_hand():
    # risk 1% of 1,00,000 = 1,000; 2 rupees per share to the stop -> 500 shares; 500 x 200 = 1,00,000 fits the cash
    r = paper.position_size(100000, 1, 200, 198)
    assert r["qty"] == 500 and r["per_share_risk"] == 2 and r["risk_amount"] == 1000 and r["cost"] == 100000
    assert r["side"] == "LONG" and r["limited_by"] == "risk"


def test_position_size_limited_by_cash():
    # risk allows 1,000 shares (1 rupee each), but 1,00,000 only buys 100 shares at 1,000
    r = paper.position_size(100000, 1, 1000, 999)
    assert r["qty"] == 100 and r["limited_by"] == "cash" and r["note"] == "Limited by the money you have."
    assert paper.position_size(100000, 1, 1000, 999, leverage=5)["qty"] == 500


def test_position_size_short_and_too_far():
    assert paper.position_size(100000, 1, 200, 204)["side"] == "SHORT"
    r = paper.position_size(1000, 0.1, 500, 400)  # 1 rupee of risk, 100 rupees a share
    assert r["qty"] == 0 and "Not even 1 share" in r["note"]


@pytest.mark.parametrize("body,status,words", [
    ({"capital": 0, "risk_pct": 1, "entry": 100, "stop": 99}, 400, "Capital must be more than 0"),
    ({"capital": 1000, "risk_pct": 101, "entry": 100, "stop": 99}, 400, "100 or less"),
    ({"capital": 1000, "risk_pct": 1, "entry": 100, "stop": 100}, 400, "must differ"),
    ({"capital": 1000, "risk_pct": 1, "entry": 100, "stop": -1}, 400, "Stop price must be more than 0"),
    ({"capital": 1000, "risk_pct": 1, "entry": 100, "stop": 99, "leverage": 6}, 400, "5 or less"),
    ({"capital": "lots", "risk_pct": 1, "entry": 100, "stop": 99}, 422, "Capital"),
    ({"risk_pct": 1, "entry": 100, "stop": 99}, 422, "Capital"),
])
def test_position_size_api_explains_bad_input(client, body, status, words):
    r = client.post("/api/size", json=body)
    assert r.status_code == status and words in r.json()["detail"], r.text


# --- daily limits and warnings -------------------------------------------------------------------

def test_rules_are_off_by_default_and_can_be_set(client):
    assert client.get("/api/paper/rules").json() == {"daily_loss_limit": 0.0, "max_trades": 0}
    assert client.put("/api/paper/rules", json={"daily_loss_limit": 500, "max_trades": 3}).json() == \
        {"daily_loss_limit": 500.0, "max_trades": 3}
    r = client.put("/api/paper/rules", json={"daily_loss_limit": -1, "max_trades": 3})
    assert r.status_code == 422 and "Daily loss limit" in r.json()["detail"]
    r = client.put("/api/paper/rules", json={"daily_loss_limit": 0, "max_trades": 2.5})
    assert r.status_code == 422 and "Trades per day" in r.json()["detail"]


def test_max_trades_per_day_blocks_the_next_trade(client):
    client.put("/api/paper/rules", json={"daily_loss_limit": 0, "max_trades": 2})
    for _ in range(2):
        assert client.post("/api/paper", json={"symbol": "TCS", "qty": 1}).status_code == 200
    warn = client.get("/api/paper").json()["warnings"]
    assert any("used all 2 trades" in w for w in warn)
    r = client.post("/api/paper", json={"symbol": "TCS", "qty": 1})
    assert r.status_code == 400 and "limit of 2 trades a day" in r.json()["detail"]


def test_daily_loss_limit_blocks_new_trades(client, monkeypatch):
    client.put("/api/paper/rules", json={"daily_loss_limit": 100, "max_trades": 0})
    tid = paper.open_trade("TCS", "LONG", 100, 200.0)
    paper.close_trade(tid, 198.0)  # lost 200 plus charges today
    state = paper.today_state()
    assert state["opened"] == 1 and state["pnl"] < -200
    r = client.post("/api/paper", json={"symbol": "TCS", "qty": 1})
    assert r.status_code == 400 and "past your daily loss limit" in r.json()["detail"]
    assert any("past your daily loss limit" in w for w in client.get("/api/paper").json()["warnings"])


def test_yesterdays_losses_do_not_count(client, monkeypatch):
    client.put("/api/paper/rules", json={"daily_loss_limit": 100, "max_trades": 1})
    monkeypatch.setattr(market, "now", lambda: OPEN_TIME - pd.Timedelta(days=1))
    tid = paper.open_trade("TCS", "LONG", 100, 200.0)
    paper.close_trade(tid, 190.0)
    monkeypatch.setattr(market, "now", lambda: OPEN_TIME)
    assert client.post("/api/paper", json={"symbol": "TCS", "qty": 1}).status_code == 200


def test_warnings_for_no_stop_and_closed_market(client, monkeypatch):
    client.post("/api/paper", json={"symbol": "TCS", "qty": 1})
    warn = client.get("/api/paper").json()["warnings"]
    assert any("no stop loss (TCS)" in w for w in warn)
    assert not any("market is closed" in w for w in warn)
    monkeypatch.setattr(market, "now", lambda: CLOSED_TIME)
    assert any("market is closed" in w for w in client.get("/api/paper").json()["warnings"])


def test_near_the_loss_limit_warns():
    paper.set_rules(1000, 0)
    assert any("close to your daily loss limit" in w for w in paper.warnings({"opened": 1, "pnl": -800}, []))
    assert not any("loss limit" in w for w in paper.warnings({"opened": 1, "pnl": -500}, []))


# --- journal insights -----------------------------------------------------------------------------

def add_trade(source, entry_ts, pnl):
    with db.connect() as con:
        con.execute("INSERT INTO trades(symbol,side,qty,product,entry,entry_ts,exit,exit_ts,charges,pnl,source,note)"
                    " VALUES('TCS','LONG',1,'intraday',100,?,101,?,1,?,?, '')", (entry_ts, entry_ts, pnl, source))


def test_insights_group_by_strategy_time_and_weekday():
    for i in range(6):
        add_trade("Supertrend", "2026-12-01T09:20:00+05:30", -100)   # Tuesday mornings: losing
    for i in range(6):
        add_trade("Gap fill", "2026-12-03T13:40:00+05:30", 50)       # Thursday afternoons: winning
    r = paper.insights()
    assert r["trades"] == 12
    st = {g["group"]: g for g in r["by_strategy"]}
    assert st["Supertrend"] == {"group": "Supertrend", "trades": 6, "wins": 0, "pnl": -600.0, "win_rate": 0.0}
    assert st["Gap fill"]["pnl"] == 300.0 and st["Gap fill"]["win_rate"] == 100.0
    assert [g["group"] for g in r["by_hour"]] == ["09:00–10:00", "13:00–14:00"]
    assert [g["group"] for g in r["by_weekday"]] == ["Tuesday", "Thursday"]
    assert any("most of your losses came from Supertrend" in n for n in r["notes"])
    assert any("09:00–10:00" in n for n in r["notes"]) and any("Tuesday" in n for n in r["notes"])


def test_insights_say_when_there_are_too_few_trades(client):
    add_trade("manual", "2026-12-01T10:00:00+05:30", 10)
    r = client.get("/api/paper/insights").json()
    assert r["trades"] == 1 and "at least 10" in r["notes"][0]


# --- screener -------------------------------------------------------------------------------------

ALWAYS = [{"left": {"type": "close"}, "op": ">", "right": {"type": "value", "value": 0}}]
NEVER = [{"left": {"type": "close"}, "op": "<", "right": {"type": "value", "value": 0}}]


def test_screener_matches_on_the_last_completed_candle(client):
    r = client.post("/api/screen", json={"conditions": ALWAYS, "symbols": ["TCS", "INFY"]}).json()
    assert [x["match"] for x in r] == [True, True]
    df = signals.closed_only(providers.DemoProvider().candles("TCS", "5m", 5), "5m", OPEN_TIME)
    assert r[0]["candle"] == df.ts.iloc[-1].isoformat() and r[0]["price"] == df.close.iloc[-1]
    assert pd.Timestamp(r[0]["candle"]) + pd.Timedelta(minutes=5) <= OPEN_TIME  # a finished candle only
    assert [x["match"] for x in client.post("/api/screen", json={"conditions": NEVER, "symbols": ["TCS"]}).json()] == [False]


def test_screener_by_hand_rsi():
    from app import indicators, strategies
    df = signals.closed_only(providers.DemoProvider().candles("SBIN", "5m", 5), "5m", OPEN_TIME)
    want = indicators.rsi(df.close, 14).iloc[-1] < 50
    cond = [{"left": {"type": "rsi", "period": 14}, "op": "<", "right": {"type": "value", "value": 50}}]
    assert bool(strategies.rules(df, cond).iloc[-1]) == bool(want)


@pytest.mark.parametrize("body,status,words", [
    ({"conditions": []}, 422, "Conditions"), ({"conditions": ALWAYS * 6}, 422, "Conditions"),
    ({"conditions": [{"left": {"type": "close"}}]}, 400, "needs a left side"),
    ({"conditions": ALWAYS, "interval": "2h"}, 400, "interval must be one of"),
    ({"conditions": ALWAYS, "symbols": []}, 422, "Watchlist"),
])
def test_screener_explains_bad_input(client, body, status, words):
    r = client.post("/api/screen", json=body)
    assert r.status_code == status and words in r.json()["detail"], r.text


def test_screener_marks_stocks_it_cannot_check(client):
    r = client.post("/api/screen", json={"conditions": ALWAYS, "symbols": ["TCS", "MARUTI", "BAD ONE"]}).json()
    assert r[0]["match"] is True and r[1]["match"] is None and "Demo mode" in r[1]["reason"]
    assert "not a stock symbol" in r[2]["reason"]


# --- Telegram, with fake servers only ----------------------------------------------------------------

def switch_on(monkeypatch, base="https://fake.telegram"):
    monkeypatch.setenv("TELEGRAM_ALERTS", "on")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setenv("TELEGRAM_API", base)


def fake(status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json={"ok": status == 200})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_alerts_are_off_by_default(client):
    assert notify.status() == {"enabled": False, "switched_on": False, "token_set": False, "chat_set": False}
    with pytest.raises(notify.AlertError, match="Telegram alerts are off"):
        notify.send("hi", fake())
    assert notify.once("k", "hi", fake()) is False
    r = client.post("/api/alerts/test")
    assert r.status_code == 400 and "TELEGRAM_ALERTS=on" in r.json()["detail"]
    assert client.get("/api/status").json()["telegram"] is False


def test_send_posts_to_the_bot(monkeypatch):
    switch_on(monkeypatch)
    seen = []
    notify.send("hello", fake(seen=seen))
    assert str(seen[0].url) == f"https://fake.telegram/bot{TOKEN}/sendMessage"
    assert json.loads(seen[0].content) == {"chat_id": "42", "text": "hello"}


@pytest.mark.parametrize("status,words", [(401, "bot token is wrong"), (400, "chat id is wrong"), (429, "too many")])
def test_telegram_errors_are_plain_and_never_show_the_token(monkeypatch, status, words):
    switch_on(monkeypatch)
    with pytest.raises(notify.AlertError) as e:
        notify.send("x", fake(status))
    assert words in str(e.value) and TOKEN not in str(e.value) and "FAKE" not in str(e.value)


def test_unreachable_telegram_never_shows_the_token(monkeypatch, caplog):
    switch_on(monkeypatch, base="http://127.0.0.1:9")
    with pytest.raises(notify.AlertError) as e:
        notify.send("x", httpx.Client(timeout=1))
    assert "Could not reach Telegram" in str(e.value) and TOKEN not in str(e.value)
    with caplog.at_level(logging.WARNING, logger="tradelab"):
        assert notify.once("k1", "x", httpx.Client(timeout=1)) is False
    assert "not sent" in caplog.text and TOKEN not in caplog.text and "FAKE" not in caplog.text


def test_each_alert_is_sent_once(monkeypatch):
    switch_on(monkeypatch)
    seen = []
    assert notify.once("same", "a", fake(seen=seen)) is True
    assert notify.once("same", "a", fake(seen=seen)) is False
    assert len(seen) == 1


def test_status_never_returns_the_token(client, monkeypatch):
    switch_on(monkeypatch)
    body = client.get("/api/alerts").text + client.get("/api/status").text
    assert TOKEN not in body and "FAKE" not in body
    assert client.get("/api/alerts").json() == {"enabled": True, "switched_on": True, "token_set": True, "chat_set": True}


class FakeTelegram(BaseHTTPRequestHandler):
    got: list = []

    def do_POST(self):  # noqa: N802
        FakeTelegram.got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *a):
        pass


@pytest.fixture
def telegram_server():
    FakeTelegram.got = []
    srv = HTTPServer(("127.0.0.1", 0), FakeTelegram)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_scan_sends_a_signal_alert_to_a_fake_server(client, monkeypatch, telegram_server):
    switch_on(monkeypatch, base=telegram_server)
    monkeypatch.setattr(signals, "evaluate", lambda *a, **k: {
        "action": "BUY", "price": 100.0, "stop": 99.3, "target": 101.4, "qty": 10, "candle": "2026-12-02T10:55:00+05:30",
        "stale": False})
    client.post("/api/scan", json={"symbols": ["TCS"]})
    client.post("/api/scan", json={"symbols": ["TCS"]})  # same signal again: no second message
    assert len(FakeTelegram.got) == 1
    path, body = FakeTelegram.got[0]
    assert path == f"/bot{TOKEN}/sendMessage" and body["chat_id"] == "42"
    assert "your rule says BUY TCS at 100.0" in body["text"] and "DEMO DATA" in body["text"] and "Not advice" in body["text"]


def test_test_message_through_the_api(client, monkeypatch, telegram_server):
    switch_on(monkeypatch, base=telegram_server)
    assert client.post("/api/alerts/test").json() == {"ok": True}
    assert "test message" in FakeTelegram.got[0][1]["text"]


def test_stale_signals_and_paper_alerts(client, monkeypatch, telegram_server):
    switch_on(monkeypatch, base=telegram_server)
    monkeypatch.setattr(signals, "evaluate", lambda *a, **k: {"action": "BUY", "price": 1.0, "candle": "x", "stale": True})
    client.post("/api/scan", json={"symbols": ["TCS"]})
    assert FakeTelegram.got == []  # old data never alerts
    price = providers.DemoProvider().quotes(["TCS"])["TCS"]["price"]
    paper.open_trade("TCS", "LONG", 1, price * 1.01, stop=price * 1.005)  # already below its stop
    client.get("/api/paper")
    assert len(FakeTelegram.got) == 1 and "STOP HIT" in FakeTelegram.got[0][1]["text"]


def test_debug_logging_never_shows_the_telegram_token(monkeypatch, caplog, telegram_server):
    switch_on(monkeypatch, base=telegram_server)
    with caplog.at_level(logging.DEBUG):
        logging.getLogger().setLevel(logging.DEBUG)
        notify.send("hello")
    assert FakeTelegram.got and TOKEN not in caplog.text and "FAKE-token" not in caplog.text
