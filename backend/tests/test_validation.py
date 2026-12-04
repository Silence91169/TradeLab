"""Bad input must give a 4xx with a plain message, never a 500 or a silent wrong result."""
import re

import pytest
from fastapi.testclient import TestClient

from app import backtest, config, paper, strategies, providers


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)


def detail(r):
    d = r.json()["detail"]
    assert isinstance(d, str) and d, r.text  # one plain sentence, not a pydantic list
    return d


@pytest.mark.parametrize("value", ["", "abc", [], {}, True])
def test_settings_must_be_numbers(client, value):
    r = client.post("/api/backtest", json={"days": 5, "settings": {"capital": value}})
    assert r.status_code == 400 and "Capital must be a number" in detail(r)


def test_settings_numeric_strings_are_accepted():
    assert backtest.settings({"capital": "50000"})["capital"] == 50000.0


@pytest.mark.parametrize("patch,words", [
    ({"stop_pct": 0}, "more than 0"), ({"risk_pct": -1}, "more than 0"), ({"leverage": 0}, "more than 0"),
    ({"target_pct": -1}, "cannot be negative"), ({"slippage_bps": -2}, "cannot be negative"),
    ({"stop_pct": 100}, "below 100"), ({"risk_pct": 101}, "at most 100"),
    ({"allow_short": "no"}, "true or false"), ({"last_entry": "25:99"}, "like 15:00"),
    ({"product": "futures"}, "intraday or delivery"), ({"capital": float("inf")}, "normal number"),
])
def test_bad_settings_are_explained(patch, words):
    with pytest.raises(ValueError, match=re.escape(words)):
        backtest.settings(patch)


def test_scan_with_cleared_setting_is_400_not_500(client):
    r = client.post("/api/scan", json={"symbols": ["TCS"], "settings": {"stop_pct": ""}})
    assert r.status_code == 400 and "Stop loss % must be a number" in detail(r)


@pytest.mark.parametrize("params,words", [
    ({"fast": ""}, "fast must be a number"), ({"fast": "x"}, "fast must be a number"),
    ({"fast": 0}, "more than 0"), ({"fast": -3}, "more than 0"), ({"nope": 5}, "no setting called nope"),
    ({"fast": 21, "slow": 9}, "fast average must be shorter"), ({"fast": 9, "slow": 9}, "shorter"),
    ({"slow": 100000}, "500 or less"),
])
def test_bad_strategy_params(client, params, words):
    r = client.post("/api/backtest", json={"days": 5, "params": params})
    assert r.status_code == 400 and words in detail(r)


def test_rsi_levels_must_make_sense(client):
    r = client.post("/api/backtest", json={"days": 5, "strategy": "rsi_reversion",
                                           "params": {"oversold": 80, "overbought": 20}})
    assert r.status_code == 400 and "below 50" in detail(r)


def test_null_param_uses_default():
    df = providers.DemoProvider().candles("TCS", "5m", 3)
    a = strategies.signals(df, "ema_cross", {"fast": None})
    b = strategies.signals(df, "ema_cross", {})
    assert all((x == y).all() for x, y in zip(a, b))


@pytest.mark.parametrize("rule,words", [
    ({"left": {"type": "close"}, "op": ">"}, "left side, a comparison and a right side"),
    ({"left": "close", "op": ">", "right": {"type": "close"}}, "object with a type"),
    ({"left": {"type": "ema", "period": 0}, "op": ">", "right": {"type": "close"}}, "at least 1"),
    ({"left": {"type": "ema", "period": "x"}, "op": ">", "right": {"type": "close"}}, "Period must be a number"),
    ({"left": {"type": "value", "value": "x"}, "op": ">", "right": {"type": "close"}}, "Value must be a number"),
    ({"left": {"type": "close"}, "op": "=", "right": {"type": "close"}}, "Unknown operator"),
])
def test_bad_custom_rules(client, rule, words):
    r = client.post("/api/backtest", json={"days": 5, "strategy": "custom", "custom": {"long_entry": [rule]}})
    assert r.status_code == 400 and words in detail(r)


@pytest.mark.parametrize("symbol", ["", "   ", "RELI ANCE", "<script>", "A" * 31])
def test_bad_symbols(client, symbol):
    r = client.post("/api/backtest", json={"days": 5, "symbol": symbol})
    assert r.status_code == 400 and "symbol" in detail(r)
    assert client.post("/api/paper", json={"symbol": symbol, "qty": 1}).status_code == 400


def test_symbols_with_ampersand_and_dash_are_allowed(client, monkeypatch):
    # Demo mode now only has the watchlist (BUILD_PROMPT phase 0), so test these real NSE
    # symbols end to end through the CSV provider instead.
    rows = ["ts,open,high,low,close,volume"]
    for day in range(1, 6):
        for i in range(75):
            m = 15 + 5 * i
            rows.append(f"2026-12-0{day} {9 + m // 60:02d}:{m % 60:02d},100,101,99,{100 + (i % 7) / 10},1000")
    for sym in ("M&M", "BAJAJ-AUTO"):
        assert client.post("/api/import", json={"symbol": sym, "interval": "5m", "text": "\n".join(rows)}).status_code == 200
    monkeypatch.setattr(config, "PROVIDER", "csv")
    assert client.post("/api/backtest", json={"days": 5, "symbol": "m&m"}).status_code == 200
    assert client.post("/api/backtest", json={"days": 5, "symbol": "BAJAJ-AUTO"}).status_code == 200


def test_scan_keeps_going_after_one_bad_symbol(client):
    rows = client.post("/api/scan", json={"symbols": ["TCS", "", "BAD SYMBOL"]}).json()
    assert [r["action"] for r in rows[1:]] == ["ERROR", "ERROR"] and rows[0]["action"] != "ERROR"


@pytest.mark.parametrize("kw,words", [
    ({"stop": 0}, "Stop loss must be a price below"), ({"stop": -5}, "Stop loss must be a price below"),
    ({"target": 0}, "Target must be a price above"), ({"qty": 0}, "1 or more"),
    ({"side": "BUY"}, "LONG (buy) or SHORT"), ({"qty": 2_000_000}, "or less"),
])
def test_bad_paper_trades(kw, words):
    args = {"symbol": "TCS", "side": "LONG", "qty": 1, "price": 100.0, **kw}
    with pytest.raises(ValueError, match=re.escape(words)):
        paper.open_trade(**args)


def test_short_delivery_paper_trade_is_explained():
    with pytest.raises(ValueError, match="cannot sell short with delivery"):
        paper.open_trade("TCS", "SHORT", 1, 100.0, product="delivery")


@pytest.mark.parametrize("body,words", [
    ({"symbol": "TCS", "qty": 1.5}, "Quantity"), ({"symbol": "TCS", "qty": "abc"}, "Quantity"),
    ({"symbol": "TCS"}, "Quantity"), ({"symbol": "TCS", "qty": 1, "stop": "abc"}, "Stop loss"),
])
def test_paper_api_messages_are_sentences(client, body, words):
    r = client.post("/api/paper", json=body)
    assert r.status_code == 422 and words in detail(r)


def test_days_out_of_range_is_a_sentence(client):
    r = client.post("/api/backtest", json={"days": 0})
    assert r.status_code == 422 and detail(r).startswith("Trading days")


def test_too_few_candles_says_what_to_do(client):
    r = client.post("/api/backtest", json={"days": 20, "interval": "1d", "settings": {"product": "delivery"}})
    assert r.status_code == 400 and "Choose more days" in detail(r)


@pytest.mark.parametrize("body,words", [
    ({"strategy": "custom", "grid": {"fast": [5]}}, "built-in strategies"),
    ({"grid": {"nope": [5]}}, "not a setting"), ({"grid": {"fast": []}}, "at least one value"),
    ({"grid": {"fast": [30], "slow": [21]}}, "None of these combinations"),
])
def test_bad_parameter_tests(client, body, words):
    r = client.post("/api/optimize", json={"days": 15, **body})
    assert r.status_code == 400 and words in detail(r)


def test_parameter_test_skips_combinations_that_make_no_sense(client):
    r = client.post("/api/optimize", json={"days": 15, "grid": {"fast": [9, 30], "slow": [21]}}).json()
    assert r["skipped"] == 1 and len(r["rows"]) == 1


def test_blank_strategy_name_is_rejected(client):
    r = client.post("/api/strategies", json={"name": "   "})
    assert r.status_code == 422 and "name" in detail(r).lower()


def test_unexpected_errors_are_friendly(client, monkeypatch):
    monkeypatch.setattr(backtest, "run", lambda *a, **k: 1 / 0)
    r = client.post("/api/backtest", json={"days": 5})
    assert r.status_code == 500 and "Something went wrong" in detail(r)
