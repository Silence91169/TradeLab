"""Phase 4: accurate data. Fake servers only; the owner's token is never used (a made-up one is)."""
import gzip
import json
from datetime import date, datetime, timedelta

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import config, market, providers, quality, signals

FAKE_TOKEN = "fake-token-XYZ-123"
NOW = datetime(2026, 12, 2, 11, 2, tzinfo=market.IST)  # Wednesday, market open


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")
    monkeypatch.setattr(market, "now", lambda: NOW)
    market.set_calendar(None)
    providers._cache.clear()
    yield
    market.set_calendar(None)
    providers._cache.clear()


def ms(day: str, hhmm: str) -> int:
    return int(datetime.fromisoformat(f"{day}T{hhmm}:00+05:30").timestamp() * 1000)


HOLIDAYS = [
    {"date": "2026-01-26", "description": "Republic Day", "holiday_type": "TRADING_HOLIDAY",
     "closed_exchanges": ["NSE", "BSE", "NFO"], "open_exchanges": []},
    {"date": "2026-02-19", "description": "Settlement only", "holiday_type": "SETTLEMENT_HOLIDAY",
     "closed_exchanges": [], "open_exchanges": []},
    {"date": "2026-11-09", "description": "Diwali Laxmi Pujan", "holiday_type": "TRADING_HOLIDAY",
     "closed_exchanges": ["BSE"],
     "open_exchanges": [{"exchange": "NSE", "start_time": ms("2026-11-09", "18:00"), "end_time": ms("2026-11-09", "19:00")}]},
    {"date": "2026-12-25", "description": "Christmas", "holiday_type": "TRADING_HOLIDAY",
     "closed_exchanges": ["NSE", "BSE"],
     "open_exchanges": [{"exchange": "MCX", "start_time": ms("2026-12-25", "17:00"), "end_time": ms("2026-12-25", "23:30")}]},
    {"date": "2026-02-01", "description": "Budget day (Sunday)", "holiday_type": "SPECIAL_TIMING",
     "closed_exchanges": [],
     "open_exchanges": [{"exchange": "NSE", "start_time": ms("2026-02-01", "09:15"), "end_time": ms("2026-02-01", "15:30")}]},
]


def ist(s):
    return datetime.fromisoformat(s).replace(tzinfo=market.IST)


# --- holiday calendar ----------------------------------------------------------------------------

def test_calendar_parsing_by_hand():
    cal = market.parse_upstox_holidays(HOLIDAYS, NOW.isoformat())
    assert cal.holidays == {"2026-01-26": "Republic Day", "2026-12-25": "Christmas"}  # settlement day still trades
    assert cal.special == {"2026-11-09": ("18:00", "19:00", "Diwali Laxmi Pujan"),
                           "2026-02-01": ("09:15", "15:30", "Budget day (Sunday)")}
    assert cal.years == [2026]
    assert market.Calendar.from_json(json.loads(json.dumps(cal.to_json()))) == cal


def test_is_open_uses_the_calendar():
    assert market.is_open(ist("2026-01-26T11:00")) is True      # without a calendar only weekdays are known
    market.set_calendar(market.parse_upstox_holidays(HOLIDAYS, NOW.isoformat()))
    assert market.is_open(ist("2026-01-26T11:00")) is False     # Republic Day
    assert market.is_open(ist("2026-02-19T11:00")) is True      # settlement holiday trades
    assert market.is_open(ist("2026-12-25T18:00")) is False     # only MCX is open
    assert market.is_open(ist("2026-11-09T11:00")) is False     # Muhurat day: closed in the day...
    assert market.is_open(ist("2026-11-09T18:30")) is True      # ...open for the special evening session
    assert market.is_open(ist("2026-11-09T19:00")) is False
    assert market.is_open(ist("2026-02-01T10:00")) is True      # Sunday special session
    assert market.is_open(ist("2026-02-07T10:00")) is False     # normal Saturday
    st = market.calendar_status(date(2026, 12, 2))
    assert st["known"] and st["next_holiday"] == {"date": "2026-12-25", "name": "Christmas"}
    assert not market.calendar_status(date(2027, 1, 4))["known"]  # does not cover next year


def test_old_signal_on_a_holiday_is_stale():
    market.set_calendar(market.parse_upstox_holidays(HOLIDAYS, NOW.isoformat()))
    df = providers.DemoProvider().candles("TCS", "5m", 2)
    res = signals.evaluate(df, "5m", "ema_cross", now=ist("2026-12-25T11:00"))
    assert res["stale"] is True


class FakeHolidays:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0

    def holidays(self):
        self.calls += 1
        if self.fail:
            raise providers.DataError("Could not reach Upstox (ConnectError).")
        return market.parse_upstox_holidays(HOLIDAYS, NOW.isoformat())


def test_calendar_is_saved_refreshed_and_survives_failures(monkeypatch):
    assert providers.load_calendar(None) is None and market.calendar() is None   # demo: never goes online
    good = FakeHolidays()
    assert providers.load_calendar(good).holidays["2026-01-26"] == "Republic Day" and good.calls == 1
    market.set_calendar(None)
    again = FakeHolidays()
    assert providers.load_calendar(again).years == [2026] and again.calls == 0     # saved, fresh enough
    monkeypatch.setattr(market, "now", lambda: NOW + timedelta(days=8))
    broken = FakeHolidays(fail=True)
    assert providers.load_calendar(broken).years == [2026] and broken.calls == 1   # failure keeps the saved one


# --- Upstox client: limits, retries, errors, cache ---------------------------------------------------

class Clock:
    def __init__(self):
        self.t, self.slept = 0.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(round(s, 3))
        self.t += s


def test_rate_limiter_waits_by_hand():
    c = Clock()
    lim = providers.RateLimiter(limits=((1, 3), (60, 5)), clock=c, sleep=c.sleep)
    for _ in range(3):
        lim.wait()
    assert c.slept == []
    lim.wait()                       # 4th call inside 1 s waits for the first to age out
    assert c.slept == [1.0]
    lim.wait()                       # 5th: allowed in the minute window
    lim.wait()                       # 6th: minute window full (5) -> wait until 60 s after the first call
    assert c.slept[-1] == 59.0 and c.t == 60.0
    assert lim.used()["limits"] == {"1s": 3, "60s": 5}


def test_default_limits_stay_under_the_documented_upstox_limits():
    documented = {1: 50, 60: 500, 1800: 2000}
    for window, most in providers.RateLimiter().limits:
        assert most <= documented[window] // 2


def candle_rows(day, n=3, step=5, start=100.0):
    t0 = ist(f"{day}T09:15")
    rows = [[(t0 + timedelta(minutes=step * i)).isoformat(), start, start + 1, start - 1, start + 0.5, 100, 0]
            for i in range(n)]
    return rows[::-1]  # Upstox sends newest first


def fake_upstox(seen, script=None, empty=False):
    """A fake Upstox. `script` maps a path piece to a list of responses to give in turn."""
    script = script or {}

    def handler(req: httpx.Request):
        path = req.url.raw_path.decode()
        seen.append(path)
        if "assets." not in str(req.url):
            assert req.headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
        for piece, answers in script.items():
            if piece in path and answers:
                a = answers.pop(0)
                if isinstance(a, Exception):
                    raise a
                return a
        if "assets.upstox.com" in str(req.url):
            items = [{"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": "ABC", "instrument_key": "NSE_EQ|INE000"}]
            return httpx.Response(200, content=gzip.compress(json.dumps(items).encode()))
        if "market-quote/ltp" in path:
            return httpx.Response(200, json={"status": "success", "data": {
                "NSE_EQ:ABC": {"last_price": 12.5, "instrument_token": "NSE_EQ|INE000", "cp": 12.0, "ltq": 1, "volume": 9}}})
        if "market/holidays" in path:
            return httpx.Response(200, json={"status": "success", "data": HOLIDAYS})
        if "intraday" in path:
            return httpx.Response(200, json={"status": "success", "data": {"candles": candle_rows(NOW.date())}})
        to = path.split("/")[-2]
        return httpx.Response(200, json={"status": "success", "data": {"candles": [] if empty else candle_rows(to)}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def upstox(seen, **kw):
    c = Clock()
    return providers.UpstoxProvider(FAKE_TOKEN, fake_upstox(seen, **{k: v for k, v in kw.items() if k in ("script", "empty")}),
                                    limiter=providers.RateLimiter(clock=c, sleep=c.sleep), sleep=c.sleep), c


def test_retries_on_429_and_5xx_with_backoff():
    seen = []
    p, c = upstox(seen, script={"market-quote/ltp": [httpx.Response(429, headers={"Retry-After": "3"}),
                                                 httpx.Response(503), httpx.ConnectError("down")]})
    assert p.quotes(["ABC"])["ABC"]["price"] == 12.5
    assert c.slept == [3.0, 2.0, 4.0]  # Retry-After, then 2 s, then 4 s
    assert p.calls == 4


def test_gives_up_with_a_plain_message():
    seen = []
    p, c = upstox(seen, script={"market-quote/ltp": [httpx.Response(503)] * 4})
    with pytest.raises(providers.DataError, match="Upstox is having trouble \\(503\\)"):
        p.quotes(["ABC"])
    seen = []
    p, c = upstox(seen, script={"market-quote/ltp": [httpx.Response(429)] * 4})
    with pytest.raises(providers.DataError, match="asked too often"):
        p.quotes(["ABC"])
    p, c = upstox([], script={"market-quote/ltp": [httpx.ConnectError(f"boom {FAKE_TOKEN}")] * 4})
    with pytest.raises(providers.DataError) as e:
        p.quotes(["ABC"])
    assert "Could not reach Upstox" in str(e.value) and FAKE_TOKEN not in str(e.value)


@pytest.mark.parametrize("resp", [
    httpx.Response(401, json={"status": "error", "errors": [{"errorCode": "UDAPI100050", "message": "Invalid token used to access API"}]}),
    httpx.Response(400, json={"status": "error", "errors": [{"errorCode": "UDAPI100050", "message": "Invalid token"}]}),
    httpx.Response(401, text="no json"),
])
def test_bad_or_expired_token_is_explained(resp):
    p, _ = upstox([], script={"market-quote/ltp": [resp]})
    with pytest.raises(providers.DataError) as e:
        p.quotes(["ABC"])
    assert "1 year" in str(e.value) and "3:30" not in str(e.value) and "UPSTOX_ANALYTICS_TOKEN" in str(e.value) and FAKE_TOKEN not in str(e.value)


def test_other_errors_never_echo_the_token():
    resp = httpx.Response(400, json={"status": "error", "errors": [{"errorCode": "UDAPI1088", "message": f"bad {FAKE_TOKEN}"}]})
    p, _ = upstox([], script={"market-quote/ltp": [resp]})
    with pytest.raises(providers.DataError) as e:
        p.quotes(["ABC"])
    assert "UDAPI1088" in str(e.value) and FAKE_TOKEN not in str(e.value) and "***" in str(e.value)


def test_chunks_stay_inside_upstox_limits():
    pieces = providers.UpstoxProvider.chunks("5m", date(2026, 1, 20), date(2026, 4, 3))
    assert pieces[0] == (date(2026, 1, 20), date(2026, 1, 31)) and pieces[1] == (date(2026, 2, 1), date(2026, 2, 15))
    assert pieces[-1] == (date(2026, 4, 1), date(2026, 4, 3))
    assert all((b - a).days < 28 for a, b in pieces)                      # under 1 month a call
    assert all(b + timedelta(days=1) == c for (_, b), (c, _) in zip(pieces, pieces[1:]))  # no gaps, no overlap
    years = providers.UpstoxProvider.chunks("1d", date(2023, 6, 1), date(2026, 12, 1))
    assert years == [(date(2023, 6, 1), date(2023, 12, 31)), (date(2024, 1, 1), date(2024, 12, 31)),
                     (date(2025, 1, 1), date(2025, 12, 31)), (date(2026, 1, 1), date(2026, 12, 1))]


def test_past_candles_are_cached_between_runs():
    seen = []
    p, _ = upstox(seen)
    df = p.candles("ABC", "5m", 5)
    assert df.ts.is_monotonic_increasing and df.attrs["raw"] == {"duplicates": 0, "out_of_order": 0}
    hist = [s for s in seen if "/historical-candle/NSE" in s]
    finished = [s for s in hist if "/2026-11-" in s.split("/minutes/5/")[1]]   # pieces fully in November
    assert finished and len(hist) > len(finished)
    seen2 = []
    p2, _ = upstox(seen2)                                    # a new run, same database
    p2.candles("ABC", "5m", 5)
    hist2 = [s for s in seen2 if "/historical-candle/NSE" in s]
    assert not set(finished) & set(hist2)                   # finished pieces come from the cache
    assert len(hist2) == len(hist) - len(finished)          # the unfinished piece is asked again
    assert any("intraday" in s for s in seen2)               # today is always fresh


def test_empty_answers_are_not_cached():
    seen = []
    p, _ = upstox(seen, empty=True)
    p.candles("ABC", "5m", 5)
    seen2 = []
    p2, _ = upstox(seen2)
    p2.candles("ABC", "5m", 5)
    assert len([s for s in seen2 if "/historical-candle/NSE" in s]) == len([s for s in seen if "/historical-candle/NSE" in s])


def test_quotes_say_source_and_time():
    p, _ = upstox([])
    q = p.quotes(["ABC"])["ABC"]
    assert q == {"price": 12.5, "prev_close": 12.0, "source": "upstox", "as_of": NOW.isoformat(),
                 "time_kind": "fetched", "live": True}
    market.set_calendar(market.parse_upstox_holidays(HOLIDAYS, NOW.isoformat()))
    assert p.holidays().holidays["2026-01-26"] == "Republic Day"


def test_quotes_are_not_live_when_closed_or_not_real(monkeypatch):
    monkeypatch.setattr(market, "now", lambda: ist("2026-12-02T18:00"))
    p, _ = upstox([])
    assert p.quotes(["ABC"])["ABC"]["live"] is False
    d = providers.DemoProvider().quotes(["TCS"])["TCS"]
    assert d["source"] == "demo" and d["live"] is False and d["as_of"]


# --- data quality ------------------------------------------------------------------------------------

def day_bars(day, interval=5, n=75, price=100.0):
    t0 = ist(f"{day}T09:15")
    return [((t0 + timedelta(minutes=interval * i)).isoformat(), price, price + 1, price - 1, price, 100) for i in range(n)]


def kinds(rep):
    return {i["kind"] for i in rep["issues"]}


def test_clean_data_has_no_issues():
    df = providers.frame(day_bars("2026-11-30") + day_bars("2026-12-01"))
    out, rep = quality.check(df, "5m", now=NOW, raw=df.attrs["raw"])
    assert rep["ok"] and rep["issues"] == [] and len(out) == 150


def test_demo_data_has_no_issues():
    df = providers.DemoProvider().candles("TCS", "5m", 10)
    _, rep = quality.check(df, "5m", now=NOW)
    assert rep["ok"], rep["issues"]
    df = providers.DemoProvider().candles("TCS", "1d", 60)
    assert quality.check(df, "1d", now=NOW)[1]["ok"]


def test_duplicates_and_order_are_reported():
    rows = day_bars("2026-12-01")
    batch = rows[:10][::-1] + rows[10:]          # neither forwards nor backwards
    assert quality.unordered(batch) and not quality.unordered(rows) and not quality.unordered(rows[::-1])
    df = providers.frame(batch + rows[:2], out_of_order=1)
    out, rep = quality.check(df, "5m", now=NOW, raw=df.attrs["raw"])
    assert kinds(rep) == {"duplicate", "order"} and len(out) == 75 and out.ts.is_monotonic_increasing
    assert "2 candle time(s) came twice" in rep["issues"][0]["words"]


def test_impossible_candles_are_removed_and_named():
    rows = day_bars("2026-12-01")
    rows[3] = (rows[3][0], 100, 99, 101, 100, 100)        # high below low
    rows[4] = (rows[4][0], 0, 1, 0, 1, 100)               # price 0
    rows[5] = (rows[5][0], 100, 101, 99, 100, -5)         # negative volume
    df = providers.frame(rows)
    out, rep = quality.check(df, "5m", now=NOW)
    assert len(out) == 72 and rep["removed"] == 3
    imp = [i for i in rep["issues"] if i["kind"] == "impossible"][0]
    assert imp["serious"] and "2026-12-01 09:30" in imp["words"]
    assert "missing" in kinds(rep)                         # removing them leaves holes, which are reported too


def test_missing_intraday_candles_by_hand():
    rows = day_bars("2026-11-30")
    del rows[10:13]                                         # 3 bars gone
    df = providers.frame(rows + day_bars("2026-12-01"))
    _, rep = quality.check(df, "5m", now=NOW)
    miss = [i for i in rep["issues"] if i["kind"] == "missing"][0]
    assert miss["count"] == 3 and "2026-11-30 (3)" in miss["words"]


def test_today_only_expects_finished_bars():
    t = day_bars(NOW.date().isoformat(), n=21)              # 09:15 .. 10:55, now is 11:02
    _, rep = quality.check(providers.frame(t), "5m", now=NOW)
    assert rep["ok"], rep["issues"]
    _, rep = quality.check(providers.frame(t[:-1]), "5m", now=NOW)
    assert "missing" in kinds(rep)


def test_holidays_weekends_and_odd_hours():
    market.set_calendar(market.parse_upstox_holidays(HOLIDAYS, NOW.isoformat()))
    rows = day_bars("2026-01-23") + day_bars("2026-01-26") + day_bars("2026-01-24", n=2)  # Fri, holiday, Saturday
    rows.append(("2026-01-23T08:00:00+05:30", 100, 101, 99, 100, 1))
    _, rep = quality.check(providers.frame(rows), "5m", now=NOW)
    assert {"closed_day", "outside_hours"} <= kinds(rep)
    cd = [i for i in rep["issues"] if i["kind"] == "closed_day"][0]
    assert cd["count"] == 77


def daily(days_prices):
    return providers.frame([(f"{d}T00:00:00+05:30", o, max(o, c) + 1, min(o, c) - 1, c, 1000) for d, o, c in days_prices])


def test_missing_trading_day_uses_the_calendar():
    market.set_calendar(market.parse_upstox_holidays(HOLIDAYS, NOW.isoformat()))
    df = daily([("2026-01-22", 100, 100), ("2026-01-23", 100, 100), ("2026-01-28", 100, 100)])
    _, rep = quality.check(df, "1d", now=NOW)
    miss = [i for i in rep["issues"] if i["kind"] == "missing"][0]
    assert miss["count"] == 1 and "2026-01-27" in miss["words"]   # the 26th is Republic Day, not missing


@pytest.mark.parametrize("ratio,words", [(2, "1/2"), (5, "1/5"), (10, "1/10"), (1.5, "1/1.5")])
def test_split_or_bonus_jump_is_flagged(ratio, words):
    df = daily([("2026-11-02", 1000, 1000), ("2026-11-03", 1000 / ratio, 1000 / ratio), ("2026-11-04", 1000 / ratio, 1000 / ratio)])
    _, rep = quality.check(df, "1d", now=NOW)
    sp = [i for i in rep["issues"] if i["kind"] == "split"]
    assert sp and sp[0]["serious"] and f"about {words} of the day before on 2026-11-03" in sp[0]["words"]


def test_big_jump_that_is_not_a_split():
    df = daily([("2026-11-02", 100, 100), ("2026-11-03", 135, 135)])
    _, rep = quality.check(df, "1d", now=NOW)
    assert kinds(rep) == {"jump"} and "+35%" in rep["issues"][0]["words"]
    df = daily([("2026-11-02", 100, 100), ("2026-11-03", 115, 115)])   # inside the 20% band: fine
    assert quality.check(df, "1d", now=NOW)[1]["ok"]


def test_empty_and_all_bad_data():
    out, rep = quality.check(providers.frame([]), "5m", now=NOW)
    assert out.empty and rep["candles"] == 0
    out, rep = quality.check(providers.frame([("2026-12-01T09:15:00+05:30", 0, 0, 0, 0, 0)]), "5m", now=NOW)
    assert out.empty and not rep["ok"]


# --- API --------------------------------------------------------------------------------------------

@pytest.fixture
def client():
    from app import main
    main._calendar_checked.clear()
    return TestClient(main.app, raise_server_exceptions=False)


def test_backtest_and_chart_carry_data_warnings(client):
    r = client.post("/api/backtest", json={"symbol": "TCS", "strategy": "ema_cross", "days": 5}).json()
    assert r["data_warnings"] == []
    assert client.post("/api/chart", json={"symbol": "TCS", "days": 3}).json()["data_warnings"] == []


def test_csv_import_reports_what_it_fixed(client):
    csv = "ts,open,high,low,close,volume\n2026-12-01 09:20,1,2,0.5,1.5,1\n2026-12-01 09:15,1,2,0.5,1.5,1\n2026-12-01 09:15,1,2,0.5,1.4,1"
    r = client.post("/api/import", json={"symbol": "X", "interval": "5m", "text": csv}).json()
    assert r["rows"] == 3 and any("came twice" in n for n in r["notes"]) and any("not in time order" in n for n in r["notes"])


def test_data_check_in_demo_mode(client):
    r = client.get("/api/data-check", params={"symbol": "TCS"}).json()
    names = [s["name"] for s in r["steps"]]
    assert names == ["Data source", "Market holidays", "Last price", "Candles", "Data quality", "Splits and bonuses"]
    assert "made-up" in r["steps"][0]["words"] and r["price"]["live"] is False and "NOT live" in r["steps"][2]["words"]
    assert r["steps"][4]["ok"] is True and r["candles"]["count"] > 0
    bad = client.get("/api/data-check", params={"symbol": "MARUTI"}).json()
    assert bad["steps"][-2]["name"] == "Getting data" and "Demo mode" in bad["steps"][-2]["words"]


def test_data_check_with_fake_upstox_never_shows_the_token(client, monkeypatch):
    monkeypatch.setattr(config, "PROVIDER", "upstox")
    monkeypatch.setattr(config, "UPSTOX_TOKEN", FAKE_TOKEN)
    p, _ = upstox([])
    providers._cache["upstox"] = p
    r = client.get("/api/data-check", params={"symbol": "ABC"})
    body = r.text
    assert r.status_code == 200 and FAKE_TOKEN not in body and "fake-token" not in body
    d = r.json()
    steps = {s["name"]: s for s in d["steps"]}
    assert steps["Token"]["ok"] is True and "never shown" in steps["Token"]["words"]
    assert steps["Market holidays"]["ok"] is True and "Upstox market holidays API" in steps["Market holidays"]["words"]
    assert steps["Last price"]["ok"] and "Live: the market is open" in steps["Last price"]["words"]
    assert "documentation does not say" in steps["Splits and bonuses"]["words"]
    assert d["requests"]["made"] > 0 and d["requests"]["limits"]["1s"] <= 25
    assert client.get("/api/status").json()["holidays_known"] is True
    for path in ("/api/status", "/api/alerts"):
        assert FAKE_TOKEN not in client.get(path).text


def test_data_check_explains_an_expired_token(client, monkeypatch):
    monkeypatch.setattr(config, "PROVIDER", "upstox")
    monkeypatch.setattr(config, "UPSTOX_TOKEN", FAKE_TOKEN)
    expired = httpx.Response(401, json={"status": "error", "errors": [{"errorCode": "UDAPI100050", "message": "Invalid token"}]})
    p, _ = upstox([], script={"market/holidays": [expired], "market-quote/ltp": [expired]})
    providers._cache["upstox"] = p
    r = client.get("/api/data-check", params={"symbol": "ABC"})
    assert r.status_code == 200 and FAKE_TOKEN not in r.text
    steps = {s["name"]: s for s in r.json()["steps"]}
    assert "1 year" in steps["Getting data"]["words"] and "3:30" not in steps["Getting data"]["words"]
    assert steps["Market holidays"]["ok"] is False
