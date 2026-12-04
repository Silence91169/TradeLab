"""Every input, every edge: normal, min, max, zero, negative, empty, decimal, huge, wrong type, bad combos.

Each case is (id, endpoint, request, expected status, words the message must contain).
Expected status 200 means the request must work and every number in the answer must be sane.
Anything else must be a 4xx with one plain sentence: never a 500, a blank answer or a silent wrong number.
"""
import math

import pytest
from fastapi.testclient import TestClient

from app import config

OK = 200


def bt(days=5, **kw):
    return ("POST", "/api/backtest", {"days": days, **kw})


def p(**params):
    return bt(params=params)


def st(name, **params):
    return bt(strategy=name, params=params)


def s(**settings):
    return bt(settings=settings)


def rule(left, op=">", right=None):
    r = {"left": left, "op": op}
    if right is not None:
        r["right"] = right
    return bt(strategy="custom", custom={"long_entry": [r]})


CLOSE, EMA9 = {"type": "close"}, {"type": "ema", "period": 9}


def paper(**kw):
    return ("POST", "/api/paper", {"symbol": "TCS", "qty": 1, **kw})


def csv(text, **kw):
    return ("POST", "/api/import", {"symbol": "X", "interval": "5m", "text": text, **kw})


HEAD = "ts,open,high,low,close,volume\n"
ROW = "2026-12-01 09:15,100,101,99,100.5,1000\n"


def opt(**kw):
    return ("POST", "/api/optimize", {"days": 15, **kw})


CASES = [
    # --- strategy settings: EMA crossover (fast, slow) ---
    ("ema normal 9/21", p(fast=9, slow=21), OK, ""),
    ("ema min fast 1", p(fast=1, slow=21), OK, ""),
    ("ema max 499/500", p(fast=499, slow=500), OK, ""),
    ("ema fast 0", p(fast=0), 400, "more than 0"),
    ("ema fast negative", p(fast=-5), 400, "more than 0"),
    ("ema fast empty", p(fast=""), 400, "fast must be a number"),
    ("ema fast decimal", p(fast=9.5), 400, "whole number"),
    ("ema fast huge", p(fast=1e9, slow=2e9), 400, "500 or less"),
    ("ema fast text", p(fast="abc"), 400, "fast must be a number"),
    ("ema fast list", p(fast=[9]), 400, "fast must be a number"),
    ("ema fast bool", p(fast=True), 400, "fast must be a number"),
    ("ema fast infinity", p(fast="inf"), 400, "normal number"),
    ("ema fast > slow", p(fast=30, slow=21), 400, "shorter than the slow"),
    ("ema fast = slow", p(fast=21, slow=21), 400, "shorter than the slow"),
    ("ema unknown setting", p(speed=3), 400, "no setting called speed"),
    ("ema whole-number string", p(fast="9"), OK, ""),
    # --- RSI (period, oversold, overbought) ---
    ("rsi normal", st("rsi_reversion", period=14, oversold=30, overbought=70), OK, ""),
    ("rsi edge 49/51", st("rsi_reversion", oversold=49, overbought=51), OK, ""),
    ("rsi overbought 100", st("rsi_reversion", overbought=100), OK, ""),
    ("rsi oversold 0", st("rsi_reversion", oversold=0), 400, "more than 0"),
    ("rsi oversold 50", st("rsi_reversion", oversold=50), 400, "below 50"),
    ("rsi oversold > overbought", st("rsi_reversion", oversold=80, overbought=20), 400, "below 50"),
    ("rsi overbought 101", st("rsi_reversion", overbought=101), 400, "100 or less"),
    ("rsi period decimal", st("rsi_reversion", period=14.5), 400, "whole number"),
    ("rsi oversold decimal", st("rsi_reversion", oversold=29.5), 400, "whole number"),
    # --- VWAP trend (ema) ---
    ("vwap normal", st("vwap_trend", ema=20), OK, ""),
    ("vwap max 500", st("vwap_trend", ema=500), OK, ""),
    ("vwap 501", st("vwap_trend", ema=501), 400, "500 or less"),
    ("vwap negative", st("vwap_trend", ema=-1), 400, "more than 0"),
    # --- Opening range breakout (minutes) ---
    ("orb normal 15", st("orb", minutes=15), OK, ""),
    ("orb min 1", st("orb", minutes=1), OK, ""),
    ("orb max 360", st("orb", minutes=360), OK, ""),
    ("orb 361", st("orb", minutes=361), 400, "360 or less"),
    ("orb decimal", st("orb", minutes=7.5), 400, "whole number"),
    ("orb empty", st("orb", minutes=""), 400, "must be a number"),
    # --- Supertrend (period, multiplier: decimals allowed) ---
    ("supertrend normal", st("supertrend", period=10, multiplier=3), OK, ""),
    ("supertrend decimal multiplier", st("supertrend", multiplier=2.5), OK, ""),
    ("supertrend max multiplier 20", st("supertrend", multiplier=20), OK, ""),
    ("supertrend multiplier 21", st("supertrend", multiplier=21), 400, "20 or less"),
    ("supertrend multiplier 0", st("supertrend", multiplier=0), 400, "more than 0"),
    ("supertrend multiplier text", st("supertrend", multiplier="x"), 400, "must be a number"),
    ("supertrend period decimal", st("supertrend", period=10.5), 400, "whole number"),
    ("unknown strategy", bt(strategy="nope"), 400, "Unknown strategy"),
    ("params not an object", bt(params=[1, 2]), 422, "params"),
    # --- trading settings ---
    ("capital normal", s(capital=100000), OK, ""),
    ("capital decimal", s(capital=100000.5), OK, ""),
    ("capital max 1e10", s(capital=1e10), OK, ""),
    ("capital tiny (1 rupee)", s(capital=1), OK, ""),
    ("capital 0", s(capital=0), 400, "more than 0"),
    ("capital negative", s(capital=-1), 400, "more than 0"),
    ("capital empty", s(capital=""), 400, "Capital must be a number"),
    ("capital text", s(capital="abc"), 400, "Capital must be a number"),
    ("capital bool", s(capital=True), 400, "Capital must be a number"),
    ("capital huge", s(capital=1e300), 400, "or less"),
    ("risk min 0.01", s(risk_pct=0.01), OK, ""),
    ("risk max 100", s(risk_pct=100), OK, ""),
    ("risk 0", s(risk_pct=0), 400, "more than 0"),
    ("risk 101", s(risk_pct=101), 400, "at most 100"),
    ("risk empty", s(risk_pct=""), 400, "Risk per trade % must be a number"),
    ("stop min 0.01", s(stop_pct=0.01), OK, ""),
    ("stop 99.9", s(stop_pct=99.9), OK, ""),
    ("stop 0", s(stop_pct=0), 400, "more than 0"),
    ("stop negative", s(stop_pct=-1), 400, "more than 0"),
    ("stop 100", s(stop_pct=100), 400, "below 100"),
    ("stop empty", s(stop_pct=""), 400, "Stop loss % must be a number"),
    ("target 0 = none", s(target_pct=0), OK, ""),
    ("target max 1000", s(target_pct=1000), OK, ""),
    ("target 1001", s(target_pct=1001), 400, "or less"),
    ("target negative", s(target_pct=-1), 400, "cannot be negative"),
    ("target text", s(target_pct="x"), 400, "Target % must be a number"),
    ("leverage 0.5", s(leverage=0.5), OK, ""),
    # BUILD_PROMPT phase 0: leverage is capped at 5 (was 50)
    ("leverage max 5", s(leverage=5), OK, ""),
    ("leverage 5.01", s(leverage=5.01), 400, "5 or less"),
    ("leverage 51", s(leverage=51), 400, "5 or less"),
    ("leverage 0", s(leverage=0), 400, "more than 0"),
    ("slippage 0", s(slippage_bps=0), OK, ""),
    ("slippage max 1000", s(slippage_bps=1000), OK, ""),
    ("slippage 1001", s(slippage_bps=1001), 400, "or less"),
    ("slippage negative", s(slippage_bps=-1), 400, "cannot be negative"),
    ("product delivery", s(product="delivery"), OK, ""),
    ("product unknown", s(product="futures"), 400, "intraday or delivery"),
    ("product empty", s(product=""), 400, "intraday or delivery"),
    ("allow_short true", s(allow_short=True), OK, ""),
    ("allow_short text", s(allow_short="no"), 400, "true or false"),
    ("allow_short number", s(allow_short=1), 400, "true or false"),
    ("delivery + short (short ignored)", s(product="delivery", allow_short=True), OK, ""),
    ("last_entry bad time", s(last_entry="25:99"), 400, "like 15:00"),
    ("settings not an object", bt(settings="abc"), 422, "settings"),
    # --- candle size ---
    ("candle 1m", bt(interval="1m"), OK, ""),
    ("candle 15m", bt(interval="15m"), OK, ""),
    ("candle 30m 3 days", bt(days=3, interval="30m"), OK, ""),
    ("candle 1d delivery 60 days", bt(days=60, interval="1d", settings={"product": "delivery"}), OK, ""),
    ("candle 1d with intraday", bt(days=60, interval="1d"), 400, "Daily candles need the Delivery product"),
    ("candle 7m", bt(interval="7m"), 400, "interval must be one of"),
    ("candle empty", bt(interval=""), 400, "interval must be one of"),
    ("candle number", bt(interval=5), 422, "Candle size"),
    # --- day count ---
    ("days normal 20", bt(days=20), OK, ""),
    ("days min 2", bt(days=2), OK, ""),
    ("days max 750 (daily)", bt(days=750, interval="1d", settings={"product": "delivery"}), OK, ""),
    ("days 1", bt(days=1), 422, "Trading days"),
    ("days 0", bt(days=0), 422, "Trading days"),
    ("days negative", bt(days=-5), 422, "Trading days"),
    ("days 751", bt(days=751), 422, "Trading days"),
    ("days decimal", bt(days=2.5), 422, "Trading days"),
    ("days text", bt(days="abc"), 422, "Trading days"),
    ("days empty", bt(days=""), 422, "Trading days"),
    ("days huge", bt(days=10**12), 422, "Trading days"),
    ("days too few for daily", bt(days=20, interval="1d", settings={"product": "delivery"}), 400, "Choose more days"),
    ("days too few for 30m", bt(days=2, interval="30m"), 400, "Choose more days"),
    # --- stock symbol ---
    ("symbol normal", bt(symbol="RELIANCE"), OK, ""),
    ("symbol lower case", bt(symbol="tcs"), OK, ""),
    ("symbol with spaces around", bt(symbol="  TCS "), OK, ""),
    # BUILD_PROMPT phase 0: demo mode only has the watchlist. These symbols are well formed (see
    # test_symbol_format_still_accepts below) but demo mode must say it has no prices for them.
    ("symbol with & (demo has none)", bt(symbol="M&M"), 400, "Demo mode has made-up prices only for"),
    ("symbol with - (demo has none)", bt(symbol="BAJAJ-AUTO"), 400, "Demo mode has made-up prices only for"),
    ("symbol digits (demo has none)", bt(symbol="3MINDIA"), 400, "Demo mode has made-up prices only for"),
    ("symbol max 30 chars (demo has none)", bt(symbol="A" * 30), 400, "Demo mode has made-up prices only for"),
    ("symbol not in demo list", bt(symbol="MARUTI"), 400, "Pick one of those"),
    ("quotes symbol not in demo list", ("GET", "/api/quotes?symbols=TCS,MARUTI", None), 400, "Demo mode"),
    ("candles symbol not in demo list", ("GET", "/api/candles?symbol=MARUTI", None), 400, "Demo mode"),
    ("paper symbol not in demo list", paper(symbol="MARUTI"), 400, "Demo mode"),
    ("symbol 31 chars", bt(symbol="A" * 31), 400, "not a stock symbol"),
    ("symbol empty", bt(symbol=""), 400, "Type a stock symbol"),
    ("symbol blank", bt(symbol="   "), 400, "Type a stock symbol"),
    ("symbol inner space", bt(symbol="RELI ANCE"), 400, "not a stock symbol"),
    ("symbol html", bt(symbol="<script>"), 400, "not a stock symbol"),
    ("symbol non-latin", bt(symbol="रिलायंस"), 400, "not a stock symbol"),
    ("symbol number type", bt(symbol=123), 422, "Stock symbol"),
    ("quotes bad symbol", ("GET", "/api/quotes?symbols=TCS,BAD%20ONE", None), 400, "not a stock symbol"),
    ("candles bad symbol", ("GET", "/api/candles?symbol=%20&interval=5m", None), 400, "Type a stock symbol"),
    ("candles days 1", ("GET", "/api/candles?symbol=TCS&days=1", None), 422, "days"),
    ("candles days 751", ("GET", "/api/candles?symbol=TCS&days=751", None), 422, "days"),
    ("candles days text", ("GET", "/api/candles?symbol=TCS&days=x", None), 422, "days"),
    ("candles bad interval", ("GET", "/api/candles?symbol=TCS&interval=2h", None), 400, "interval must be one of"),
    # --- custom rules ---
    ("rule normal", rule(EMA9, "crosses_above", {"type": "ema", "period": 21}), OK, ""),
    ("rule number value", rule({"type": "rsi", "period": 14}, "<", {"type": "value", "value": 30}), OK, ""),
    ("rule decimal value", rule(CLOSE, ">", {"type": "value", "value": 1234.5}), OK, ""),
    ("rule huge value", rule(CLOSE, ">", {"type": "value", "value": 1e300}), OK, ""),
    ("rule negative value", rule(CLOSE, ">", {"type": "value", "value": -5}), OK, ""),
    ("rule period min 1", rule({"type": "sma", "period": 1}, ">", CLOSE), OK, ""),
    ("rule period max 500", rule({"type": "sma", "period": 500}, ">", CLOSE), OK, ""),
    ("rule period 0", rule({"type": "ema", "period": 0}, ">", CLOSE), 400, "at least 1"),
    ("rule period negative", rule({"type": "ema", "period": -3}, ">", CLOSE), 400, "at least 1"),
    ("rule period 501", rule({"type": "ema", "period": 501}, ">", CLOSE), 400, "500 or less"),
    ("rule period decimal", rule({"type": "ema", "period": 9.5}, ">", CLOSE), 400, "whole number"),
    ("rule period empty", rule({"type": "ema", "period": ""}, ">", CLOSE), 400, "Period must be a number"),
    ("rule period text", rule({"type": "ema", "period": "x"}, ">", CLOSE), 400, "Period must be a number"),
    ("rule value empty", rule(CLOSE, ">", {"type": "value", "value": ""}), 400, "Value must be a number"),
    ("rule value text", rule(CLOSE, ">", {"type": "value", "value": "x"}), 400, "Value must be a number"),
    ("rule unknown operand", rule({"type": "magic"}, ">", CLOSE), 400, "Unknown operand"),
    ("rule unknown comparison", rule(CLOSE, "==", CLOSE), 400, "Unknown operator"),
    ("rule missing right side", rule(CLOSE, ">"), 400, "a right side"),
    ("rule side not an object", rule("close", ">", CLOSE), 400, "object with a type"),
    ("rule list not a list", bt(strategy="custom", custom={"long_entry": "close > 5"}), 400, "must be a list"),
    ("rules all empty (never trades)", bt(strategy="custom", custom={}), OK, ""),
    ("rule compares with itself", rule(CLOSE, ">", CLOSE), OK, ""),
    # --- paper trade fields ---
    ("paper normal buy", paper(), OK, ""),
    ("paper short intraday", paper(side="SHORT"), OK, ""),
    ("paper max qty", paper(qty=1_000_000), OK, ""),
    ("paper qty 0", paper(qty=0), 400, "1 or more"),
    ("paper qty negative", paper(qty=-1), 400, "1 or more"),
    ("paper qty too big", paper(qty=1_000_001), 400, "or less"),
    ("paper qty decimal", paper(qty=1.5), 422, "Quantity"),
    ("paper qty text", paper(qty="abc"), 422, "Quantity"),
    ("paper qty empty", paper(qty=""), 422, "Quantity"),
    ("paper qty missing", ("POST", "/api/paper", {"symbol": "TCS"}), 422, "Quantity"),
    ("paper side BUY", paper(side="BUY"), 400, "LONG (buy) or SHORT"),
    ("paper side empty", paper(side=""), 400, "LONG (buy) or SHORT"),
    ("paper symbol empty", paper(symbol=""), 400, "Type a stock symbol"),
    ("paper stop below price", paper(stop=1), OK, ""),
    ("paper stop decimal", paper(stop=1.25, target=999999.5), OK, ""),
    ("paper stop 0", paper(stop=0), 400, "Stop loss must be a price below"),
    ("paper stop negative", paper(stop=-5), 400, "Stop loss must be a price below"),
    ("paper stop above price (buy)", paper(stop=999999), 400, "Stop loss must be a price below"),
    ("paper stop below price (short)", paper(side="SHORT", stop=1), 400, "Stop loss must be a price above"),
    ("paper stop huge", paper(stop=1e308), 400, "Stop loss must be a price below"),
    ("paper stop empty string", paper(stop=""), 422, "Stop loss"),
    ("paper stop text", paper(stop="abc"), 422, "Stop loss"),
    ("paper target below price (buy)", paper(target=1), 400, "Target must be a price above"),
    ("paper target 0", paper(target=0), 400, "Target must be a price above"),
    ("paper target above price (short)", paper(side="SHORT", target=999999), 400, "Target must be a price below"),
    ("paper delivery short", paper(side="SHORT", product="delivery"), 400, "cannot sell short with delivery"),
    ("paper product unknown", paper(product="cnc"), 400, "intraday or delivery"),
    ("paper note 500 chars", paper(note="x" * 500), OK, ""),
    ("paper note 501 chars", paper(note="x" * 501), 422, "Note"),
    ("paper close unknown id", ("POST", "/api/paper/999999/close", None), 400, "No open trade"),
    ("paper close negative id", ("POST", "/api/paper/-1/close", None), 400, "No open trade"),
    ("paper close text id", ("POST", "/api/paper/abc/close", None), 422, "trade_id"),
    # --- CSV import ---
    ("csv normal", csv(HEAD + ROW), OK, ""),
    ("csv with time zone", csv(HEAD + "2026-12-01T09:15:00+05:30,100,101,99,100.5,1000\n"), OK, ""),
    ("csv 'date' header", csv(HEAD.replace("ts", "date") + ROW), OK, ""),
    ("csv extra column", csv(HEAD.strip() + ",oi\n" + ROW.strip() + ",5\n"), OK, ""),
    ("csv decimal prices", csv(HEAD + "2026-12-01 09:15,100.25,101.5,99.75,100.5,1000\n"), OK, ""),
    ("csv zero volume", csv(HEAD + "2026-12-01 09:15,100,101,99,100.5,0\n"), OK, ""),
    ("csv empty text", csv(""), 400, "Bad CSV"),
    ("csv header only", csv(HEAD), 400, "no candle rows"),
    ("csv missing column", csv("ts,open,high,low,close\n2026-12-01 09:15,1,2,0.5,1.5\n"), 400, "Need columns"),
    ("csv bad time", csv(HEAD + "yesterday,100,101,99,100.5,1000\n"), 400, "Bad CSV"),
    ("csv text price", csv(HEAD + "2026-12-01 09:15,abc,101,99,100.5,1000\n"), 400, "Bad CSV"),
    ("csv empty cell", csv(HEAD + "2026-12-01 09:15,,101,99,100.5,1000\n"), 400, "missing values"),
    ("csv high below low", csv(HEAD + "2026-12-01 09:15,100,98,99,100,1000\n"), 400, "high/low"),
    ("csv zero price", csv(HEAD + "2026-12-01 09:15,0,0,0,0,1000\n"), 400, "above 0"),
    ("csv negative price", csv(HEAD + "2026-12-01 09:15,-1,-1,-2,-1,1000\n"), 400, "above 0"),
    ("csv negative volume", csv(HEAD + "2026-12-01 09:15,100,101,99,100.5,-5\n"), 400, "volume cannot be negative"),
    ("csv bad interval", csv(HEAD + ROW, interval="2h"), 400, "Unknown interval"),
    ("csv bad symbol", csv(HEAD + ROW, symbol="BAD SYMBOL"), 400, "not a stock symbol"),
    ("csv over 20 MB", csv("x" * 20_000_001), 422, "CSV file"),
    # --- parameter test (grid) ---
    ("grid normal", opt(grid={"fast": [5, 9], "slow": [21, 30]}), OK, ""),
    ("grid one value", opt(grid={"fast": [9]}), OK, ""),
    ("grid 100 combinations", opt(days=10, grid={"fast": list(range(1, 11)), "slow": list(range(41, 51))}), OK, ""),
    ("grid 101+ combinations", opt(grid={"fast": list(range(1, 12)), "slow": list(range(30, 40))}), 400, "1 to 100"),
    ("grid empty values", opt(grid={"fast": []}), 400, "at least one value"),
    ("grid empty object", opt(grid={}), 400, "1 to 100"),
    ("grid zero", opt(grid={"fast": [0]}), 400, "more than 0"),
    ("grid negative", opt(grid={"fast": [-3]}), 400, "more than 0"),
    ("grid decimal for whole setting", opt(grid={"fast": [9.5]}), 400, "whole number"),
    ("grid text", opt(grid={"fast": ["abc"]}), 422, "Parameter test values"),
    ("grid unknown setting", opt(grid={"speed": [3]}), 400, "not a setting"),
    ("grid fast > slow only", opt(grid={"fast": [30], "slow": [21]}), 400, "None of these combinations"),
    ("grid custom rules", opt(strategy="custom", grid={"fast": [9]}), 400, "built-in strategies"),
    ("grid too few days", opt(days=5, grid={"fast": [9]}), 400, "at least 10 trading days"),
    # --- watchlist scan ---
    ("scan normal", ("POST", "/api/scan", {"symbols": ["TCS", "INFY"]}), OK, ""),
    ("scan empty list", ("POST", "/api/scan", {"symbols": []}), OK, ""),
    ("scan 31 symbols", ("POST", "/api/scan", {"symbols": ["TCS"] * 31}), 422, "Watchlist"),
    ("scan bad settings", ("POST", "/api/scan", {"symbols": ["TCS"], "settings": {"stop_pct": -1}}), 400, "more than 0"),
    ("scan bad params", ("POST", "/api/scan", {"symbols": ["TCS"], "params": {"fast": 50}}), 400, "shorter than the slow"),
    # --- saved strategies ---
    ("save normal", ("POST", "/api/strategies", {"name": "mine"}), OK, ""),
    ("save 60-char name", ("POST", "/api/strategies", {"name": "n" * 60}), OK, ""),
    ("save 61-char name", ("POST", "/api/strategies", {"name": "n" * 61}), 422, "Name"),
    ("save empty name", ("POST", "/api/strategies", {"name": ""}), 422, "Name"),
    ("save blank name", ("POST", "/api/strategies", {"name": "   "}), 422, "Give the strategy a name"),
    ("save name with slash", ("POST", "/api/strategies", {"name": "a/b"}), OK, ""),
]


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")


@pytest.fixture(scope="module")
def client():
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)


def sane(value, path="answer"):
    """No NaN, no infinity anywhere in a successful answer."""
    if isinstance(value, float):
        assert math.isfinite(value), f"{path} is {value}"
    elif isinstance(value, dict):
        for k, v in value.items():
            sane(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            sane(v, f"{path}[{i}]")


@pytest.mark.parametrize("case_id,request_,status,words", CASES, ids=[c[0] for c in CASES])
def test_input(client, case_id, request_, status, words):
    method, path, body = request_
    r = client.request(method, path, json=body)
    assert r.status_code == status, f"{case_id}: {r.status_code} {r.text[:300]}"
    data = r.json()
    if status == OK:
        sane(data)
        if path == "/api/backtest":
            m = data["metrics"]
            assert round(sum(t["pnl"] for t in data["trades"]), 2) == pytest.approx(m["net_pnl"], abs=0.05)
            assert m["trades"] == len(data["trades"])
            assert all(t["qty"] >= 1 for t in data["trades"])
    else:
        detail = data["detail"]
        assert isinstance(detail, str) and detail.strip(), f"{case_id}: message is not a sentence: {detail!r}"
        assert words.lower() in detail.lower(), f"{case_id}: {detail!r} does not contain {words!r}"
        assert "Traceback" not in detail and "pydantic" not in detail.lower()


@pytest.mark.parametrize("raw", ["M&M", "BAJAJ-AUTO", "3MINDIA", "A" * 30, " tcs "])
def test_symbol_format_still_accepts(raw):
    from app.main import clean_symbol
    assert clean_symbol(raw) == raw.strip().upper()


def test_scan_marks_symbols_demo_does_not_have(client):
    rows = client.post("/api/scan", json={"symbols": ["TCS", "MARUTI"]}).json()
    assert rows[0]["symbol"] == "TCS" and rows[0]["action"] != "ERROR"
    assert rows[1] == {"symbol": "MARUTI", "action": "ERROR", "reason": rows[1]["reason"]}
    assert "Demo mode" in rows[1]["reason"]


def test_tiny_capital_explains_why_there_are_no_trades(client):
    m = client.post("/api/backtest", json={"days": 10, "settings": {"capital": 1}}).json()["metrics"]
    assert m["trades"] == 0 and m["entries_too_small"] > 0


def test_saved_name_with_slash_can_be_deleted(client):
    client.post("/api/strategies", json={"name": "a/b"})
    assert client.delete("/api/strategies/a%2Fb").status_code == 200
    assert client.get("/api/strategies").json() == []


def test_closing_twice_is_explained(client):
    tid = client.post("/api/paper", json={"symbol": "TCS", "qty": 1}).json()["id"]
    assert client.post(f"/api/paper/{tid}/close").status_code == 200
    r = client.post(f"/api/paper/{tid}/close")
    assert r.status_code == 400 and "No open trade" in r.json()["detail"]
