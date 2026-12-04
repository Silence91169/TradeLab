"""Build 2, phase 2: the Upstox Market Data Feed V3 client, with fake servers only (never a real token).

The hex messages below were made with the classes that `protoc` generates from Upstox's official
MarketDataFeed.proto (V3, https://assets.upstox.com/feed/market-data-feed/v3/MarketDataFeed.proto),
so the decoder is checked against the real schema, not against TradeLab's own encoder.
"""
import asyncio
import json
from datetime import datetime, timedelta

import pandas as pd
import pytest

from app import config, feed, market, providers

IST = market.IST
DAY = datetime(2026, 12, 3, tzinfo=IST)  # a Thursday


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    market.set_calendar(None)
    feed.set_current(None)
    yield
    feed.set_current(None)


OFFICIAL_INFO = "0802189bfdfebbae3322180a0a0a064e53455f455110020a0a0a064e53455f464f1003"
OFFICIAL_FULL = ("08011299010a134e53455f45517c494e45303032413031303138128101127d0a7b0a1b0900000000001d984010f3d082bcae3318"
                 "0c210000000000ea974012180a16080a11cdcccccccc1c984018052133333333331d984022340a320a024931110000000000"
                 "1898401900000000002098402100000000001698402900000000001d984030fc1138a0fcfebbae3329666666666608984030"
                 "d2e69602200112340a134e53455f45517c494e45343637423031303239121d0a1b0900000000007aae4010b0c182bcae3318"
                 "0121000000000060ae4018c8d482bcae33")
OFFICIAL_INDEX = ("12350a124e53455f494e4445587c4e69667479203530121f121d121b0a1909333333332364d9401098c982bcae3321000000"
                  "00004bd9401801")


# --- decoding the official format ---------------------------------------------------------------

def test_market_info_message_from_the_official_schema():
    m = feed.decode(bytes.fromhex(OFFICIAL_INFO))
    assert m["type"] == "market_info" and m["current_ts"] == 1764820500123
    assert m["segments"] == {"NSE_EQ": "NORMAL_OPEN", "NSE_FO": "NORMAL_CLOSE"}


def test_full_feed_from_the_official_schema():
    m = feed.decode(bytes.fromhex(OFFICIAL_FULL))
    assert m["type"] == "live_feed" and m["current_ts"] == 1764820560456
    r = m["feeds"]["NSE_EQ|INE002A01018"]
    assert (r["ltp"], r["ltt"], r["ltq"], r["cp"], r["vtt"]) == (1543.25, 1764820559987, 12, 1530.5, 4567890)
    assert r["ohlc"] == [{"interval": "I1", "open": 1542.0, "high": 1544.0, "low": 1541.5, "close": 1543.25,
                          "vol": 2300, "ts": 1764820500000}]
    plain = m["feeds"]["NSE_EQ|INE467B01029"]          # an ltpc-only feed
    assert (plain["ltp"], plain["ltt"], plain["cp"]) == (3901.0, 1764820558000, 3888.0) and "vtt" not in plain


def test_index_feed_from_the_official_schema():
    m = feed.decode(bytes.fromhex(OFFICIAL_INDEX))
    assert m["type"] == "initial_feed"
    assert m["feeds"]["NSE_INDEX|Nifty 50"]["ltp"] == 26000.55


def test_own_encoder_round_trips():
    raw = feed.encode({"K|1": {"ltp": 101.5, "ltt": 1764820559987, "ltq": 3, "cp": 100.0, "vtt": 123456}},
                      current_ts=99, segments={"NSE_EQ": "NORMAL_CLOSE"})
    m = feed.decode(raw)
    assert m["feeds"]["K|1"] == {"ltp": 101.5, "ltt": 1764820559987, "ltq": 3, "cp": 100.0, "vtt": 123456}
    assert m["segments"] == {"NSE_EQ": "NORMAL_CLOSE"} and m["current_ts"] == 99


@pytest.mark.parametrize("raw", [b"\x0a\xff", b"\x12\x05ab", b"\x0b", b"\x09\x00\x00"])
def test_broken_messages_raise_a_feed_error_not_a_crash(raw):
    with pytest.raises(feed.FeedFormatError):
        feed.decode(raw)


def test_subscription_is_json_for_a_binary_frame():
    raw = feed.subscribe_message(["NSE_EQ|A", "NSE_EQ|B"])
    assert isinstance(raw, bytes)
    body = json.loads(raw)
    assert body["method"] == "sub" and body["data"] == {"mode": "full", "instrumentKeys": ["NSE_EQ|A", "NSE_EQ|B"]}
    assert body["guid"]


# --- ticks -> minutes ----------------------------------------------------------------------------

def ms(t: datetime) -> int:
    return int(t.timestamp() * 1000)


def at(h, m, s=0):
    return DAY.replace(hour=h, minute=m, second=s)


def test_minutes_are_built_and_only_finished_ones_leave():
    b = feed.CandleBuilder()
    b.fresh = False
    b.tick(100, ms(at(10, 0, 1)), 1000)        # sets the volume start
    b.tick(101, ms(at(10, 0, 20)), 1010)
    b.tick(99, ms(at(10, 0, 40)), 1030)
    b.flush(at(10, 0, 59))
    assert b.take() == []                       # 10:00 is not finished yet
    b.tick(102, ms(at(10, 1, 5)), 1031)
    (m,) = b.take()
    assert (m["ts"], m["open"], m["high"], m["low"], m["close"], m["volume"]) == (at(10, 0), 100, 101, 99, 99, 30)
    b.flush(at(10, 2, 10))                      # a quiet stock: the clock closes 10:01
    (m,) = b.take()
    assert m["ts"] == at(10, 1) and m["volume"] == 1
    assert b.finished_until == at(10, 2)


def test_late_duplicate_and_outside_hours_ticks():
    b = feed.CandleBuilder()
    b.fresh = False
    b.tick(100, ms(at(9, 10)), 10)              # pre-open: not a candle
    b.tick(100, ms(at(10, 0, 1)), 20)
    b.tick(100, ms(at(10, 0, 1)), 20)           # the same tick again
    b.tick(101, ms(at(10, 1, 1)), 25)
    b.tick(90, ms(at(10, 0, 30)), 26)           # late: 10:00 is finished
    b.tick(100, ms(at(15, 30, 1)), 30)          # after the close
    assert (b.outside, b.dupes, b.late) == (2, 1, 1)
    (m,) = b.take()
    assert m["low"] == 100                      # the late 90 did not get in


def test_first_minute_after_a_connect_is_a_hole_for_rest():
    b = feed.CandleBuilder()
    b.tick(100, ms(at(10, 0, 30)), 500)         # joined mid-minute: open and volume unknown
    b.tick(101, ms(at(10, 1, 1)), 510)
    assert b.take() == [] and b.holes == {at(10, 0)}
    b.reconnected()                             # the link dropped during 10:01
    assert b.holes == {at(10, 0), at(10, 1)} and b.last_vtt is None and b.fresh


# --- a full replayed market day ------------------------------------------------------------------

class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make_day(symbols, step=7):
    """Ticks every `step` seconds for each stock, 09:15-15:30, with known trade sizes."""
    import numpy as np
    rng = np.random.default_rng(3)
    msgs, truth = [], {s: [] for s in symbols}
    vtt = {s: 50_000 for s in symbols}          # pre-open volume already traded
    price = {s: 100.0 + 50 * i for i, s in enumerate(symbols)}
    t = at(9, 15)
    while t < at(15, 30):
        ticks = {}
        for s in symbols:
            price[s] = round(price[s] * (1 + rng.normal(0, 0.0005)), 2)
            q = int(rng.integers(1, 50))
            vtt[s] += q
            ticks[f"NSE_EQ|{s}"] = {"ltp": price[s], "ltt": ms(t), "ltq": q, "cp": 99.0, "vtt": vtt[s]}
            truth[s].append((t, price[s], q))
        msgs.append((t, feed.encode(ticks)))
        t += timedelta(seconds=step)
    return msgs, truth


def minutes_from(ticks, upto):
    out = {}
    for t, p, q in ticks:
        m = t.replace(second=0)
        if m + timedelta(minutes=1) > upto:
            continue
        r = out.setdefault(m, {"ts": m, "open": p, "high": p, "low": p, "close": p, "volume": 0})
        r["high"], r["low"], r["close"] = max(r["high"], p), min(r["low"], p), p
        r["volume"] += q
    return out


class FakeServer:
    """Plays the day back. Drops the connection at some points (the ticks sent meanwhile are lost) and goes
    silent once without closing (a stuck feed)."""

    def __init__(self, msgs, clock, drops=(), silent=(), outage=timedelta(seconds=40)):
        self.msgs, self.clock, self.i = msgs, clock, 0
        self.drops, self.silent, self.outage = set(drops), set(silent), outage
        self.subs, self.connects, self.done = [], 0, 0
        self.feed = None

    async def connect(self, url):
        assert url == "wss://fake/feed"
        self.connects += 1
        return FakeWS(self)

    def skip(self):
        until = self.clock.t + self.outage
        while self.i < len(self.msgs) and self.msgs[self.i][0] < until:
            self.i += 1
        self.clock.t = until


class FakeWS:
    def __init__(self, server):
        self.server, self.closed = server, False

    async def send(self, raw):
        assert isinstance(raw, bytes)
        self.server.subs.append(json.loads(raw))

    async def recv(self):
        s = self.server
        if s.i >= len(s.msgs):
            s.done += 1
            if s.done == 1:
                s.clock.t = at(15, 31)          # after the close: last minutes finish, holes get fixed
            elif s.done > 3:
                s.feed.stop()
            await asyncio.sleep(1)
        if s.i in s.drops:
            s.drops.discard(s.i)
            s.skip()
            raise ConnectionError("link dropped")
        if s.i in s.silent:
            s.silent.discard(s.i)
            s.skip()
            await asyncio.sleep(1)              # nothing arrives: the feed must notice by itself
        t, raw = s.msgs[s.i]
        s.clock.t = t + timedelta(milliseconds=300)
        s.i += 1
        return raw

    async def close(self):
        self.closed = True


def run_day(symbols, drops=(), silent=(), recover_fails=0):
    msgs, truth = make_day(symbols)
    clock = Clock(at(9, 14))
    server = FakeServer(msgs, clock, drops, silent)
    fails = {"n": recover_fails}

    def recover(symbol):
        if fails["n"]:
            fails["n"] -= 1
            raise providers.DataError("Upstox is having trouble (503).")
        return list(minutes_from(truth[symbol], clock.t).values())

    async def fake_sleep(sec):
        clock.t += timedelta(seconds=sec)
        await asyncio.sleep(0)

    f = feed.LiveFeed({s: f"NSE_EQ|{s}" for s in symbols}, lambda: "wss://fake/feed", server.connect, recover,
                      poll=lambda syms: {s: {"price": 1.0, "prev_close": None, "as_of": clock.t.isoformat()} for s in syms},
                      clock=clock, sleep=fake_sleep, recv_timeout=0.02, silent_after=30)
    server.feed = f
    asyncio.run(f.run())
    return f, server, truth, clock


@pytest.fixture(scope="module")
def day(tmp_path_factory):
    old = config.DB_PATH
    config.DB_PATH = tmp_path_factory.mktemp("day") / "day.db"
    market.set_calendar(None)
    try:
        f, server, truth, clock = run_day(["AAA", "BBB", "CCC"], drops=(400, 1500, 3000), silent=(2200,))
        stored = {s: feed.load_minutes(s, DAY.date()) for s in truth}
    finally:
        config.DB_PATH = old
    return f, server, truth, stored


def test_full_day_every_minute_matches_the_truth(day, monkeypatch):
    f, server, truth, stored = day
    for s, ticks in truth.items():
        want = minutes_from(ticks, at(15, 31))
        got = {m["ts"]: m for m in stored[s]}
        assert len(want) == 375 and set(got) == set(want), s
        for ts, w in want.items():
            g = got[ts]
            assert (g["open"], g["high"], g["low"], g["close"], g["volume"]) == \
                   (w["open"], w["high"], w["low"], w["close"], w["volume"]), (s, ts, g["source"])


def test_full_day_used_the_socket_and_filled_gaps_through_rest(day):
    f, server, truth, stored = day
    # minutes built from ticks (REST then re-confirms everything before each reconnect, and REST always wins)
    assert f.built > 3 * 360
    after_last_drop = [m["source"] for m in stored["AAA"] if m["ts"] > at(15, 15)]
    assert after_last_drop.count("ws") >= 10
    assert f.reconnects == 4 and f.silences == 1 and server.connects == 5
    assert all(sub["method"] == "sub" and sub["data"]["mode"] == "full" and
               sorted(sub["data"]["instrumentKeys"]) == ["NSE_EQ|AAA", "NSE_EQ|BBB", "NSE_EQ|CCC"] for sub in server.subs)
    assert f.state == "off" and not any(b.holes for b in f.builders.values())


def test_rest_failure_after_reconnect_keeps_the_day_unsynced_then_recovers(tmp_path, monkeypatch):
    f, server, truth, clock = run_day(["AAA"], drops=(500,), recover_fails=2)
    assert f.rest_failures == 2
    got = {m["ts"] for m in feed.load_minutes("AAA", DAY.date())}
    assert got == set(minutes_from(truth["AAA"], at(15, 31)))   # later resyncs filled everything


# --- what the app shows --------------------------------------------------------------------------

def stub(clock, state="live"):
    f = feed.LiveFeed({"AAA": "NSE_EQ|AAA"}, None, None, None, clock=clock)
    f.state = state
    return f


def test_a_price_is_live_only_when_connected_open_and_fresh():
    clock = Clock(at(10, 0, 30))
    f = stub(clock)
    f.handle(feed.encode({"NSE_EQ|AAA": {"ltp": 10.0, "ltt": ms(at(10, 0, 29)), "vtt": 5}}))
    q = f.quote("AAA")
    assert q["live"] and q["as_of"] == at(10, 0, 29).isoformat() and q["time_kind"] == "trade time"
    clock.t = at(10, 2)
    assert not f.quote("AAA")["live"]           # 90 s old
    clock.t = at(10, 0, 40)
    f.state = "reconnecting"
    assert not f.quote("AAA")["live"]
    f.state = "live"
    clock.t = at(15, 30, 10)
    f.handle(feed.encode({"NSE_EQ|AAA": {"ltp": 11.0, "ltt": ms(at(15, 30, 5)), "vtt": 6}}))
    assert not f.quote("AAA")["live"]           # market closed
    assert f.quote("BBB") is None


def test_an_older_tick_never_replaces_a_newer_price():
    clock = Clock(at(10, 0, 30))
    f = stub(clock)
    f.handle(feed.encode({"NSE_EQ|AAA": {"ltp": 10.0, "ltt": ms(at(10, 0, 29)), "vtt": 5}}))
    f.handle(feed.encode({"NSE_EQ|AAA": {"ltp": 9.0, "ltt": ms(at(10, 0, 10)), "vtt": 4}}))
    assert f.quote("AAA")["price"] == 10.0


def test_status_says_state_and_time_of_last_tick():
    clock = Clock(at(10, 0, 30))
    f = stub(clock)
    f.handle(feed.encode({"NSE_EQ|AAA": {"ltp": 10.0, "ltt": ms(at(10, 0, 29)), "vtt": 5}}))
    clock.t = at(10, 0, 45)
    st = f.status()
    assert st["state"] == "live" and st["last_tick_at"] == at(10, 0, 30).isoformat()
    assert st["seconds_since_tick"] == 15.0 and st["last_trade_at"] == at(10, 0, 29).isoformat()


# --- the provider uses the feed only when it can vouch for the day ----------------------------------

class KeyOnly(providers.UpstoxProvider):
    def key(self, symbol):
        return f"NSE_EQ|{symbol}"


def test_live_today_uses_only_finished_bars(monkeypatch):
    clock = Clock(at(10, 7, 30))
    monkeypatch.setattr(market, "now", clock)
    f = stub(clock)
    feed.set_current(f)
    rows = [{"ts": at(9, 15) + timedelta(minutes=i), "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10}
            for i in range(52)]                 # 09:15 .. 10:06
    feed.save_minutes("AAA", rows, "rest")
    p = KeyOnly("fake-token")
    assert p.live_today("AAA", "5m") is None    # not in sync yet
    f.synced["AAA"] = True
    f.builders["AAA"].finished_until = at(10, 7)
    bars = p.live_today("AAA", "5m")
    assert [b[0][11:16] for b in bars][-1] == "10:00"   # 10:05 bar is not finished: 10:07 < 10:10
    assert len(bars) == 10 and bars[0][5] == 50
    f.state = "reconnecting"
    assert p.live_today("AAA", "5m") is None


def test_provider_quotes_fall_back_to_rest_when_the_feed_is_not_live(monkeypatch):
    clock = Clock(at(10, 0, 30))
    monkeypatch.setattr(market, "now", clock)
    f = stub(clock, state="reconnecting")
    f.handle(feed.encode({"NSE_EQ|AAA": {"ltp": 10.0, "ltt": ms(at(10, 0, 29)), "vtt": 5}}))
    feed.set_current(f)
    p = KeyOnly("fake-token")
    monkeypatch.setattr(p, "_rest_quotes", lambda syms: {s: {"price": 12.0, "live": True, "source": "upstox"} for s in syms})
    assert p.quotes(["AAA"])["AAA"]["price"] == 12.0
    f.state = "live"
    assert p.quotes(["AAA"])["AAA"]["price"] == 10.0


def test_feed_url_comes_from_the_authorize_endpoint():
    import httpx

    def handler(req):
        assert req.url.path == "/v3/feed/market-data-feed/authorize"
        assert req.headers["authorization"] == "Bearer fake-token"
        return httpx.Response(200, json={"status": "success", "data": {"authorized_redirect_uri": "wss://x/y?code=1"}})

    p = providers.UpstoxProvider("fake-token", client=httpx.Client(transport=httpx.MockTransport(handler)),
                                 sleep=lambda s: None)
    assert p.feed_url() == "wss://x/y?code=1"


# --- a real WebSocket on this machine -------------------------------------------------------------

def test_real_websocket_round_trip():
    websockets = pytest.importorskip("websockets")
    got = {}

    async def main():
        async def handler(ws):
            first = await ws.recv()
            got["binary"] = isinstance(first, bytes)
            got["sub"] = json.loads(first)
            await ws.send(bytes.fromhex(OFFICIAL_INFO))
            await ws.send(bytes.fromhex(OFFICIAL_FULL))
            await asyncio.sleep(0.3)

        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            f = feed.LiveFeed({"RELIANCE": "NSE_EQ|INE002A01018"}, lambda: f"ws://127.0.0.1:{port}",
                              feed.websocket_connect, lambda s: [], recv_timeout=0.05, backoff=(0.05,))

            async def stopper():
                for _ in range(100):
                    await asyncio.sleep(0.05)
                    if f.ticks:
                        break
                f.stop()

            await asyncio.gather(f.run(), stopper())
            return f

    f = asyncio.run(main())
    assert got["binary"] and got["sub"]["data"]["instrumentKeys"] == ["NSE_EQ|INE002A01018"]
    assert f.ticks == 1 and f.prices["RELIANCE"]["ltp"] == 1543.25 and f.segment == "NORMAL_OPEN"
