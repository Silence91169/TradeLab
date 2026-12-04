"""Bugs found in the strict review (REVIEW.md). Each test failed before its fix."""
import asyncio
from datetime import datetime, timedelta

import pandas as pd
import pytest

import test_feed as tf
from app import feed, market, signals


@pytest.fixture
def muhurat():
    market.set_calendar(market.Calendar("test", "2026-01-01", [2026], {}, {"2026-11-08": ("18:00", "19:00", "Muhurat")}))
    yield
    market.set_calendar(None)


def candles(start, n, freq="5min"):
    ts = pd.date_range(start, periods=n, freq=freq, tz=market.IST)
    return pd.DataFrame({"ts": ts, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0})


def test_special_session_candles_are_not_finished_before_they_end(muhurat):
    """R1: a Muhurat session (18:00-19:00) was cut at 15:30, so every candle counted as finished (look-ahead)."""
    df = candles("2026-11-08 18:00", 12)
    at = lambda h, m: datetime(2026, 11, 8, h, m, tzinfo=market.IST)
    assert len(signals.closed_only(df, "5m", at(18, 7))) == 1          # only 18:00-18:05 is done
    assert len(signals.closed_only(df, "5m", at(18, 10))) == 2
    assert len(signals.closed_only(df, "5m", at(19, 0))) == 12
    day = candles("2026-11-08", 1, "1D")
    assert signals.closed_only(day, "1d", at(18, 30)).empty              # the day's candle forms until 19:00
    assert len(signals.closed_only(day, "1d", at(19, 0))) == 1


def test_normal_days_still_cut_the_last_candle_at_1530():
    df = candles("2026-12-03 15:00", 2, "15min")                        # 15:00 and 15:15 (cut short at 15:30)
    at = datetime(2026, 12, 3, 15, 30, tzinfo=market.IST)
    assert list(signals.closed_only(df, "15m", at).ts.dt.strftime("%H:%M")) == ["15:00", "15:15"]
    assert len(signals.closed_only(df, "15m", at - timedelta(seconds=1))) == 1


def test_quiet_time_after_a_reconnect_does_not_count_the_outage(tmp_path, monkeypatch):
    """R2: after a 40 s outage the first 6 quiet seconds were reported as 46 s of silence: a reconnect loop."""
    monkeypatch.setattr("app.config.DB_PATH", tmp_path / "t.db")
    clock = tf.Clock(tf.at(10, 0))
    calls = {"n": 0}
    live = {}

    class WS:
        async def send(self, raw):
            pass

        async def recv(self):
            calls["n"] += 1
            if calls["n"] == 1:
                return feed.encode({"NSE_EQ|A": {"ltp": 10.0, "ltt": tf.ms(clock.t), "vtt": 1}})
            if calls["n"] == 2:
                raise ConnectionError("drop")
            clock.t += timedelta(seconds=6)                              # 6 s of quiet on the new connection
            if calls["n"] >= 6:                                          # 24 s quiet in all: still under 30 s
                live["f"].stop()
            await asyncio.sleep(0)

        async def close(self):
            pass

    async def connect(url):
        return WS()

    async def outage(seconds):
        clock.t += timedelta(seconds=40)

    f = feed.LiveFeed({"A": "NSE_EQ|A"}, lambda: "wss://x", connect, lambda s: [], clock=clock, sleep=outage,
                      recv_timeout=0.01)
    live["f"] = f
    asyncio.run(f.run())
    assert f.silences == 0, f.events
    assert f.reconnects == 1


def test_feed_errors_never_show_the_one_time_url_or_a_token(caplog):
    """R3: connection errors were shown with their full text; a feed URL carries a one-time code."""
    f = feed.LiveFeed({"A": "NSE_EQ|A"}, lambda: "wss://x", None, lambda s: [], clock=tf.Clock(tf.at(10, 0)))
    secret = "wss://wsfeeder-api.upstox.com/market-data-feeder/v3/feeds?requestId=r1&code=SECRET123"
    f.last_error = f"Could not connect: InvalidURI: {secret} isn't valid"
    with caplog.at_level("INFO"):
        f.note(f"Connection lost: Bearer SECRETTOKEN {secret}")
    shown = str(f.status()) + caplog.text
    assert "SECRET" not in shown
    assert "Could not connect: InvalidURI" in shown


def test_a_huge_bad_preset_name_is_not_echoed_back_in_full(tmp_path, monkeypatch):
    """R4: an unknown preset name was copied whole into the error message."""
    from app import forward
    monkeypatch.setattr("app.config.DB_PATH", tmp_path / "t.db")
    b = forward.Scoreboard(lambda *a: None, lambda: tf.at(10, 0))
    with pytest.raises(ValueError) as e:
        b.configure(["TCS"], ["x" * 5000])
    assert len(str(e.value)) < 200
