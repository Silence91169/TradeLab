"""Build 2, phase 3: the live scoreboard (forward test). Fake clocks and fake data only."""
import csv
import io
import json
import re
from datetime import datetime, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import backtest, config, forward, library, market, providers, strategies
from app.charges import charges

IST = market.IST
FORBIDDEN = re.compile(r"\b(best|sure|surely|guaranteed?)\b", re.I)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")
    market.set_calendar(None)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def demo(symbol="TCS", interval="5m", days=6):
    df = providers.DemoProvider().candles(symbol, interval, days + 1)
    last = df.ts.dt.date.max()
    return df[df.ts.dt.date < last].reset_index(drop=True)   # whole days only


# --- the bar logic is the backtest's bar logic -----------------------------------------------------

@pytest.mark.parametrize("pid,short", [("ema_cross", False), ("orb", True), ("rsi_reversion", True),
                                       ("vwap_trend", False), ("supertrend", True), ("ema_cross.faster", True)])
def test_forward_bars_give_the_same_trades_as_the_backtest(pid, short):
    df = demo()
    p = next(x for x in library.PRESETS if x.id == pid)
    s = backtest.settings({"allow_short": short})
    sigs = strategies.signals(df, p.idea, p.params, None, list(p.filters))
    k = int(df.index[df.ts.dt.date != df.ts.dt.date.iloc[0]][0])        # start of the second day
    want = backtest.simulate(df.iloc[k:].reset_index(drop=True), [x[k:] for x in sigs], s)["trades"]
    st = forward.new_state(s["capital"])
    st["prev_sig"] = [bool(x[k - 1]) for x in sigs]
    got = []
    for i in range(k, len(df)):
        r = df.iloc[i]
        got += forward.step_bar(st, {"ts": r.ts.to_pydatetime(), "open": r.open, "high": r.high, "low": r.low,
                                     "close": r.close}, s, "5m")
        st["prev_sig"], st["prev_ok"] = [bool(x[i]) for x in sigs], True
    assert got == want and len(want) > 0


def test_no_entry_from_a_signal_that_was_not_on_time():
    df = demo()
    s = backtest.settings({})
    st = forward.new_state(s["capital"])
    r0, r1 = df.iloc[10], df.iloc[11]
    forward.step_bar(st, {"ts": r0.ts.to_pydatetime(), "open": r0.open, "high": r0.high, "low": r0.low, "close": r0.close}, s, "5m")
    st["prev_sig"], st["prev_ok"] = [True, False, False, False], False      # a BUY, but seen late
    forward.step_bar(st, {"ts": r1.ts.to_pydatetime(), "open": r1.open, "high": r1.high, "low": r1.low, "close": r1.close}, s, "5m")
    assert st["pos"] is None
    st["prev_ok"] = True
    r2 = df.iloc[12]
    forward.step_bar(st, {"ts": r2.ts.to_pydatetime(), "open": r2.open, "high": r2.high, "low": r2.low, "close": r2.close}, s, "5m")
    assert st["pos"] and st["pos"]["entry"] == pytest.approx(r2.open * (1 + 2 / 10000))


# --- the scoreboard over time ------------------------------------------------------------------------

def loader(frames, clock):
    """Candles up to now (the forming one included, as a real source sends it; the scoreboard drops it)."""
    def load(symbol, interval, days):
        df = frames[symbol]
        return df[df.ts <= pd.Timestamp(clock())].reset_index(drop=True)
    return load


@pytest.fixture
def market_week():
    frames = {s: demo(s) for s in ("TCS", "INFY")}
    days = sorted(set(frames["TCS"].ts.dt.date))
    return frames, days


def at(day, h, m, s=0):
    return datetime(day.year, day.month, day.day, h, m, s, tzinfo=IST)


def run_minutes(board, clock, start, end, every=1):
    t = start
    while t <= end:
        clock.t = t
        board.heartbeat()
        board.step()
        t += timedelta(minutes=every)


def test_trades_start_only_after_the_start(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 11, 2, 10))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS", "INFY"], ["ema_cross.faster", "orb", "rsi_reversion"])
    run_minutes(board, clock, clock.t, at(days[2], 15, 35))
    trades = board.trades()
    assert trades, "some preset should have traded on a demo afternoon"
    assert all(t["entry_time"] >= at(days[2], 11, 5).isoformat() for t in trades)
    # the first entry can only come from a candle that finished after 11:02:10, i.e. 11:05-11:10 -> fills 11:10
    assert min(t["entry_time"] for t in trades) >= at(days[2], 11, 10).isoformat()
    v = board.view()
    assert {r["preset"] for r in v["rows"]} == {"ema_cross.faster", "orb", "rsi_reversion"}
    assert [c["kind"] for c in v["comparisons"]] == ["buy_hold", "random"]
    assert all(r["too_early"] and r["verdict"].startswith("Too early to judge") for r in v["rows"])
    assert not FORBIDDEN.search(json.dumps(v))


def test_results_match_a_backtest_from_the_start(market_week):
    """Stepping live through two days gives exactly the trades of a backtest started at the same moment."""
    frames, days = market_week
    clock = Clock(at(days[3], 9, 15))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS"], ["ema_cross.faster"])
    run_minutes(board, clock, clock.t, at(days[4], 15, 35), every=1)
    df = frames["TCS"]
    p = next(x for x in library.PRESETS if x.id == "ema_cross.faster")
    sigs = strategies.signals(df, p.idea, p.params)
    k = int(df.index[df.ts == pd.Timestamp(at(days[3], 9, 15))][0])
    end = int(df.index[df.ts.dt.date == days[4]][-1]) + 1
    want = backtest.simulate(df.iloc[k:end].reset_index(drop=True), [x[k:end] for x in sigs],
                             backtest.settings({"product": "intraday"}))["trades"]
    got = [t for t in reversed(board.trades("ema_cross.faster"))]
    assert [(t["entry_time"], t["exit_time"], t["pnl"]) for t in got] == \
           [(t["entry_time"], t["exit_time"], t["pnl"]) for t in want]


def test_restart_loses_nothing_and_the_gap_is_marked_and_not_traded(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 9, 20))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS", "INFY"], ["ema_cross.faster", "orb"])
    run_minutes(board, clock, clock.t, at(days[2], 11, 0))
    before = board.trades()
    # the app is off from 11:00 to 13:30; a new process starts with the same database
    clock.t = at(days[2], 13, 30)
    board2 = forward.Scoreboard(loader(frames, clock), clock)
    board2.note_gap_on_start()
    assert board2.trades() == before                      # nothing lost
    gaps = board2.view()["gaps"]
    assert len(gaps) == 1 and gaps[0]["start"].startswith(f"{days[2]}T11:00") and "not running" in gaps[0]["words"]
    board2.step()
    gap_entries = [t for t in board2.trades() if at(days[2], 11, 0).isoformat() < t["entry_time"] < at(days[2], 13, 30).isoformat()]
    assert gap_entries == []                              # no trade was opened inside the gap
    run_minutes(board2, clock, at(days[2], 13, 31), at(days[2], 15, 35))
    assert all(t["exit_time"] for t in board2.trades())


def test_no_gap_when_the_app_was_off_outside_market_hours(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 15, 40))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS"], ["orb"])
    board.heartbeat()
    clock.t = at(days[3], 9, 10)
    board2 = forward.Scoreboard(loader(frames, clock), clock)
    board2.note_gap_on_start()
    assert board2.view()["gaps"] == []


def test_sleeping_computer_is_a_gap(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 10, 0))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS"], ["orb"])
    board.heartbeat()
    clock.t = at(days[2], 10, 30)
    board.heartbeat()
    assert len(board.view()["gaps"]) == 1


def test_a_preset_added_later_starts_from_its_own_start(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 9, 15))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS"], ["orb"])
    run_minutes(board, clock, clock.t, at(days[2], 12, 0), every=5)
    board.configure(["TCS"], ["orb", "ema_cross.faster"])
    run_minutes(board, clock, at(days[2], 12, 1), at(days[2], 15, 35), every=5)
    late = board.trades("ema_cross.faster")
    assert all(t["entry_time"] > at(days[2], 12, 0).isoformat() for t in late)


def test_too_early_until_20_days_and_100_trades(monkeypatch, market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 9, 15))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS"], ["orb"])
    monkeypatch.setattr(forward, "MIN_DAYS", 1)
    monkeypatch.setattr(forward, "MIN_TRADES", 1)
    run_minutes(board, clock, clock.t, at(days[2], 15, 35), every=5)
    row = board.view()["rows"][0]
    if row["trades"]:
        assert not row["too_early"] and row["verdict"] in ("Made money so far", "Lost money so far")
    monkeypatch.setattr(forward, "MIN_TRADES", 10_000)
    assert board.view()["rows"][0]["too_early"]


def test_ranking_and_numbers_by_hand(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 9, 15))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS", "INFY"], ["orb", "ema_cross.faster", "rsi_reversion"])
    run_minutes(board, clock, clock.t, at(days[3], 15, 35), every=5)
    v = board.view()
    results = [r["result"] for r in v["rows"]]
    assert results == sorted(results, reverse=True) and [r["rank"] for r in v["rows"]] == [1, 2, 3]
    for r in v["rows"]:
        mine = board.trades(r["preset"])
        assert r["trades"] == len(mine) and r["open_trades"] == 0           # intraday: all squared off
        assert r["result"] == pytest.approx(sum(t["pnl"] for t in mine), abs=0.05)
        wins = sum(t["pnl"] > 0 for t in mine)
        assert r["win_rate"] == (round(wins / len(mine) * 100, 1) if mine else None)
        assert r["days_running"] == 2 and r["biggest_drop_pct"] >= 0
    # buy and hold by hand
    bh, s = 0.0, backtest.DEFAULTS
    for sym in ("TCS", "INFY"):
        df = frames[sym]
        first = float(df[df.ts >= pd.Timestamp(at(days[2], 9, 15))].open.iloc[0])
        last = float(df[df.ts.dt.date <= days[3]].close.iloc[-1])
        qty = int(s["capital"] // first)
        bh += (last - first) * qty - charges(first * qty, last * qty, "delivery")
    assert v["comparisons"][0]["result"] == pytest.approx(bh, abs=0.01)


def test_drop_by_hand():
    curve = {"t1": {"A": 0.0}, "t2": {"A": 1000.0}, "t3": {"A": -500.0}, "t4": {"B": 200.0}}
    value, drop = forward.Scoreboard._drop(curve, 100_000)
    # peak 101,000, low 99,500 -> 1.485%; final 99,700
    assert value == pytest.approx(-300.0) and drop == pytest.approx(1.49, abs=0.01)


def test_daily_summary_csv(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 9, 15))
    board = forward.Scoreboard(loader(frames, clock), clock)
    board.configure(["TCS"], ["orb", "ema_cross.faster"])
    run_minutes(board, clock, clock.t, at(days[3], 15, 35), every=5)
    rows = list(csv.reader(io.StringIO(board.daily_csv())))
    assert rows[0][0] == "date" and "Pretend money" in rows[-1][0]
    body = [r for r in rows[1:] if r and r[0][:2] == "20"]
    total = sum(float(r[4]) for r in body)
    assert total == pytest.approx(sum(t["pnl"] for t in board.trades()), abs=0.05)


def test_random_entries_are_fixed_by_stock_and_time():
    df = demo()
    a = forward.random_signals(df, "TCS")
    b = forward.random_signals(df.iloc[:100].reset_index(drop=True), "TCS")
    assert all((x[:100] == y).all() for x, y in zip(a, b))                  # no look-ahead, same after restart
    assert 0.005 < a[0].mean() < 0.05


@pytest.mark.parametrize("kw,words", [
    ({"symbols": [f"S{i}" for i in range(11)]}, "1 to 10"),
    ({"symbols": []}, "1 to 10"),
    ({"presets": ["not_a_preset"]}, "cannot trade"),
    ({"interval": "1d"}, "1, 5 or 15 minute"),
])
def test_configure_explains_bad_choices(kw, words):
    board = forward.Scoreboard(lambda *a: None, Clock(datetime(2026, 12, 3, 10, tzinfo=IST)))
    args = {"symbols": ["TCS"], "presets": None, "interval": "5m", **kw}
    with pytest.raises(ValueError, match=words):
        board.configure(**args)


def test_candle_size_is_fixed_once_started():
    board = forward.Scoreboard(lambda *a: None, Clock(datetime(2026, 12, 3, 10, tzinfo=IST)))
    board.configure(["TCS"], ["orb"])
    with pytest.raises(ValueError, match="fixed"):
        board.configure(["TCS"], ["orb"], interval="15m")
    board.reset()
    board.configure(["TCS"], ["orb"], interval="15m")


def test_default_is_every_intraday_preset():
    board = forward.Scoreboard(lambda *a: None, Clock(datetime(2026, 12, 3, 10, tzinfo=IST)))
    board.configure(["TCS"], None)
    assert len(forward.settings()["presets"]) == len(forward.presets_for("5m")) == 133


def test_one_stock_failing_does_not_stop_the_others(market_week):
    frames, days = market_week
    clock = Clock(at(days[2], 9, 15))
    good = loader(frames, clock)

    def load(symbol, interval, n):
        if symbol == "INFY":
            raise providers.DataError("Upstox is having trouble (503).")
        return good(symbol, interval, n)

    board = forward.Scoreboard(load, clock)
    board.configure(["TCS", "INFY"], ["orb"])
    run_minutes(board, clock, clock.t, at(days[2], 12, 0), every=5)
    v = board.view()
    assert "503" in v["errors"]["INFY"] and v["rows"][0]["days_running"] == 1


# --- the API -----------------------------------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    from app import main
    forward._board = None
    return TestClient(main.app, raise_server_exceptions=False)


def test_scoreboard_api(client):
    assert client.get("/api/scoreboard").json()["running"] is False
    r = client.post("/api/scoreboard", json={"symbols": ["TCS", "INFY"], "presets": ["orb", "ema_cross"]})
    assert r.status_code == 200, r.text
    v = client.get("/api/scoreboard").json()
    assert v["running"] and v["settings"]["symbols"] == ["TCS", "INFY"]
    assert client.post("/api/scoreboard/step").status_code == 200
    csv_r = client.get("/api/scoreboard/daily.csv")
    assert csv_r.status_code == 200 and "text/csv" in csv_r.headers["content-type"]
    assert "attachment" in csv_r.headers["content-disposition"]
    bad = client.post("/api/scoreboard", json={"symbols": ["NOPE"], "presets": None})
    assert bad.status_code == 400 and "Demo mode" in bad.json()["detail"]
    assert client.delete("/api/scoreboard").json()["running"] is False


def test_feed_status_api_in_demo_mode(client):
    st = client.get("/api/feed").json()
    assert st["state"] == "demo" and st["mode"] == "made-up prices"


# --- a whole replayed market day: fake WebSocket -> live candles -> scoreboard ------------------------

def test_replayed_day_with_disconnects_feeds_the_scoreboard(monkeypatch):
    import asyncio

    import test_feed as tf
    from app import feed

    symbols = ["AAA", "BBB"]
    msgs, truth = tf.make_day(symbols, step=5)
    clock = tf.Clock(tf.at(9, 14))
    monkeypatch.setattr(market, "now", clock)
    server = tf.FakeServer(msgs, clock, drops=(900, 2600), silent=(1800,))
    prov = tf.KeyOnly("fake-token")
    truth_min = {s: pd.DataFrame(list(tf.minutes_from(truth[s], tf.at(15, 31)).values())) for s in symbols}

    def rest_minutes(symbol):
        return list(tf.minutes_from(truth[symbol], clock.t).values())

    def load(symbol, interval, days):
        rows = prov.live_today(symbol, interval)
        if rows is None:   # the feed cannot vouch for today: REST, like the real provider
            m = pd.DataFrame(rest_minutes(symbol))
            if m.empty:
                return pd.DataFrame(columns=providers.COLS)
            m["ts"] = pd.to_datetime(m["ts"], utc=True).dt.tz_convert(IST)
            return providers.resample(m[providers.COLS], interval)
        return providers.frame(rows)

    async def fake_sleep(sec):
        clock.t += timedelta(seconds=sec)
        await asyncio.sleep(0)

    f = feed.LiveFeed({s: f"NSE_EQ|{s}" for s in symbols}, lambda: "wss://fake/feed", server.connect, rest_minutes,
                      clock=clock, sleep=fake_sleep, recv_timeout=0.02)
    feed.set_current(f)
    server.feed = f
    board = forward.Scoreboard(load, clock)
    board.configure(symbols, ["orb", "ema_cross.faster", "vwap_trend", "rsi_reversion"], "5m")
    steps = {"n": 0}
    real_recv = tf.FakeWS.recv

    async def recv_and_step(self):
        raw = await real_recv(self)
        steps["n"] += 1
        if steps["n"] % 12 == 0:          # about once a minute of market time
            board.heartbeat()
            board.step()
        return raw

    monkeypatch.setattr(tf.FakeWS, "recv", recv_and_step)
    try:
        asyncio.run(f.run())
    finally:
        feed.set_current(None)
    clock.t = tf.at(15, 40)
    board.step()
    v = board.view()
    trades = board.trades()
    assert f.reconnects == 3 and f.silences == 1
    assert trades and all(t["exit_time"] for t in trades)                     # all squared off by the close
    assert all(r["days_running"] == 1 for r in v["rows"])
    # every fill is at a real candle open (plus slippage): no partial or made-up candle was ever traded
    slip = backtest.DEFAULTS["slippage_bps"] / 10000
    for t in trades:
        bars = providers.resample(truth_min[t["symbol"]].assign(
            ts=lambda d: pd.to_datetime(d.ts, utc=True).dt.tz_convert(IST))[providers.COLS], "5m").set_index("ts")
        o = bars.open[pd.Timestamp(t["entry_time"])]
        d = 1 if t["side"] == "LONG" else -1
        assert t["entry"] == pytest.approx(round(o * (1 + d * slip), 2), abs=0.011)


# --- stock search ------------------------------------------------------------------------------------

def test_search_ranks_exact_then_starts_with_then_contains():
    names = {"TCS": "Tata Consultancy", "TATASTEEL": "Tata Steel", "ITC": "ITC Ltd", "ABTCS": "x"}
    got = [m["symbol"] for m in providers.rank_matches("tcs", names)]
    assert got == ["TCS", "ABTCS"]
    assert [m["symbol"] for m in providers.rank_matches("tata", names)] == ["TATASTEEL", "TCS"]
    assert providers.rank_matches("  ", names) == []


def test_search_api_in_demo_mode(client):
    r = client.get("/api/search?q=inf").json()
    assert r == [{"symbol": "INFY", "name": "Demo stock (made-up prices)"}]
    assert client.get("/api/search?q=" + "x" * 41).status_code == 422


def test_upstox_search_uses_the_instrument_list():
    import gzip

    import httpx
    items = [{"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": "RELIANCE", "name": "RELIANCE INDUSTRIES",
              "instrument_key": "NSE_EQ|INE002A01018"},
             {"segment": "NSE_FO", "instrument_type": "FUT", "trading_symbol": "RELIANCE FUT", "name": "R",
              "instrument_key": "NSE_FO|1"}]
    body = gzip.compress(json.dumps(items).encode())
    p = providers.UpstoxProvider("fake-token", client=httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, content=body))), sleep=lambda s: None)
    assert p.search("relia") == [{"symbol": "RELIANCE", "name": "RELIANCE INDUSTRIES"}]
    assert p.search("industries")[0]["symbol"] == "RELIANCE"
