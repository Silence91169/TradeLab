"""Live prices from the Upstox Market Data Feed V3 (WebSocket), with REST as the safety net.

Facts from the official docs (read 2026-12-04, see DATA_CHECK.md):
* GET https://api.upstox.com/v3/feed/market-data-feed/authorize with "Authorization: Bearer <token>" answers
  {"status": "success", "data": {"authorized_redirect_uri": "wss://..."}}. That URL works once.
* Requests are JSON sent as a BINARY frame: {"guid", "method": "sub"|"unsub"|"change_mode",
  "data": {"mode": "ltpc"|"full"|..., "instrumentKeys": [...]}}.
* Answers are protobuf FeedResponse messages (MarketDataFeed.proto, V3). The first one is market_info.
  ltpc.ltt is the last trade time in epoch milliseconds; vtt is the volume traded today.
* The server sends ping frames when idle. Standard accounts get 2 connections; "full" mode allows 2000 keys.

How TradeLab uses it:
* Ticks become 1-minute candles. A minute is used only after it has finished (its end time has passed).
* After every (re)connect the minutes that were missed are fetched again through REST, and REST candles always
  win over candles built from ticks.
* No tick for SILENT_AFTER seconds while NSE is open = a silent feed: TradeLab reconnects.
* Reconnects back off 1, 2, 4 ... 60 s. While the socket is down, prices come from REST polling.
* A price is "live" only when the socket is connected, NSE is open and the tick is under STALE_AFTER seconds old.
"""
from __future__ import annotations

import asyncio
import re
import json
import logging
import random
import struct
import threading
import uuid
from datetime import datetime, timedelta

from . import db, market

log = logging.getLogger("tradelab")

AUTHORIZE = "https://api.upstox.com/v3/feed/market-data-feed/authorize"  # see UpstoxProvider.feed_url
SILENT_AFTER = 30      # seconds without any tick while the market is open
STALE_AFTER = 60       # a price older than this is never called live
BACKOFF = (1, 2, 4, 8, 16, 32, 60)
POLL_EVERY = 30        # REST polling while the socket is down
FINISH_GRACE = 2       # seconds after a minute ends before it is closed by the clock

# --- protobuf (wire format) -------------------------------------------------------------------
# Only the fields TradeLab needs, numbered exactly as in the official MarketDataFeed.proto (V3):
#   FeedResponse: type=1 (enum), feeds=2 (map<string, Feed>), currentTs=3, marketInfo=4
#   Feed: ltpc=1, fullFeed=2, firstLevelWithGreeks=3, requestMode=4
#   FullFeed: marketFF=1, indexFF=2;  MarketFullFeed: ltpc=1, marketOHLC=4, vtt=6;  IndexFullFeed: ltpc=1, marketOHLC=2
#   FirstLevelWithGreeks: ltpc=1, vtt=4;  LTPC: ltp=1 (double), ltt=2, ltq=3, cp=4 (double)
#   MarketOHLC: ohlc=1;  OHLC: interval=1, open=2, high=3, low=4, close=5 (doubles), vol=6, ts=7
#   MarketInfo: segmentStatus=1 (map<string, MarketStatus>)
# tests/test_feed.py decodes bytes made with the official generated classes.

TYPES = {0: "initial_feed", 1: "live_feed", 2: "market_info"}
STATUS = {0: "PRE_OPEN_START", 1: "PRE_OPEN_END", 2: "NORMAL_OPEN", 3: "NORMAL_CLOSE", 4: "CLOSING_START",
          5: "CLOSING_END"}


class FeedFormatError(Exception):
    pass


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    out = shift = 0
    while True:
        if i >= len(buf):
            raise FeedFormatError("message ended inside a number")
        b = buf[i]
        i += 1
        out |= (b & 0x7F) << shift
        if not b & 0x80:
            return out, i
        shift += 7
        if shift > 63:
            raise FeedFormatError("number too long")


def fields(buf: bytes) -> list[tuple[int, int, object]]:
    """(field number, wire type, value) for every field in one protobuf message."""
    out, i = [], 0
    while i < len(buf):
        key, i = _varint(buf, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(buf, i)
        elif wt == 1:
            if i + 8 > len(buf):
                raise FeedFormatError("message ended inside a number")
            v, i = buf[i:i + 8], i + 8
        elif wt == 2:
            n, i = _varint(buf, i)
            if i + n > len(buf):
                raise FeedFormatError("message ended inside a field")
            v, i = buf[i:i + n], i + n
        elif wt == 5:
            v, i = buf[i:i + 4], i + 4
        else:
            raise FeedFormatError(f"unsupported wire type {wt}")
        out.append((num, wt, v))
    return out


def _double(v) -> float:
    return struct.unpack("<d", v)[0]


def _signed(v: int) -> int:
    return v - (1 << 64) if v >= 1 << 63 else v


def _ltpc(buf: bytes) -> dict:
    out = {}
    for num, wt, v in fields(buf):
        if num == 1 and wt == 1:
            out["ltp"] = _double(v)
        elif num == 2 and wt == 0:
            out["ltt"] = _signed(v)
        elif num == 3 and wt == 0:
            out["ltq"] = _signed(v)
        elif num == 4 and wt == 1:
            out["cp"] = _double(v)
    return out


def _ohlc_list(buf: bytes) -> list[dict]:
    rows = []
    for num, wt, v in fields(buf):
        if num == 1 and wt == 2:
            row = {}
            for n, w, x in fields(v):
                if n == 1 and w == 2:
                    row["interval"] = x.decode()
                elif n in (2, 3, 4, 5) and w == 1:
                    row[("open", "high", "low", "close")[n - 2]] = _double(x)
                elif n == 6 and w == 0:
                    row["vol"] = _signed(x)
                elif n == 7 and w == 0:
                    row["ts"] = _signed(x)
            rows.append(row)
    return rows


def _feed(buf: bytes) -> dict:
    out: dict = {}
    for num, wt, v in fields(buf):
        if num == 1 and wt == 2:
            out.update(_ltpc(v))
        elif num == 2 and wt == 2:          # FullFeed
            for n, w, x in fields(v):
                if n in (1, 2) and w == 2:  # marketFF / indexFF
                    for a, b, y in fields(x):
                        if a == 1 and b == 2:
                            out.update(_ltpc(y))
                        elif (n == 1 and a == 4 or n == 2 and a == 2) and b == 2:
                            out["ohlc"] = _ohlc_list(y)
                        elif n == 1 and a == 6 and b == 0:
                            out["vtt"] = _signed(y)
        elif num == 3 and wt == 2:          # FirstLevelWithGreeks
            for a, b, y in fields(v):
                if a == 1 and b == 2:
                    out.update(_ltpc(y))
                elif a == 4 and b == 0:
                    out["vtt"] = _signed(y)
    return out


def _map_entry(buf: bytes) -> tuple[str, object]:
    key, val = "", None
    for num, wt, v in fields(buf):
        if num == 1 and wt == 2:
            key = v.decode()
        elif num == 2:
            val = v
    return key, val


def decode(buf: bytes) -> dict:
    """One FeedResponse -> {"type", "current_ts", "feeds": {key: {...}}, "segments": {segment: status}}."""
    out = {"type": "initial_feed", "current_ts": None, "feeds": {}, "segments": {}}
    for num, wt, v in fields(bytes(buf)):
        if num == 1 and wt == 0:
            out["type"] = TYPES.get(v, str(v))
        elif num == 2 and wt == 2:
            key, val = _map_entry(v)
            out["feeds"][key] = _feed(val or b"")
        elif num == 3 and wt == 0:
            out["current_ts"] = _signed(v)
        elif num == 4 and wt == 2:
            for n, w, x in fields(v):
                if n == 1 and w == 2:
                    seg, st = _map_entry(x)
                    out["segments"][seg] = STATUS.get(st or 0, str(st))
    return out


# encoder: used by the fake feed (tests and `replay`), never needed against the real server
def _key(num, wt):
    return _vint((num << 3) | wt)


def _vint(n: int) -> bytes:
    n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _ld(num: int, body: bytes) -> bytes:
    return _key(num, 2) + _vint(len(body)) + body


def _dbl(num: int, v: float) -> bytes:
    return _key(num, 1) + struct.pack("<d", v)


def _int(num: int, v: int) -> bytes:
    return _key(num, 0) + _vint(int(v)) if v else b""


def encode(ticks: dict, kind: str = "live_feed", current_ts: int = 0, segments: dict | None = None) -> bytes:
    """ticks = {instrument_key: {"ltp", "ltt", "ltq", "cp", "vtt"}} -> FeedResponse bytes (full mode)."""
    body = _int(1, {v: k for k, v in TYPES.items()}[kind])
    for key, t in ticks.items():
        ltpc = _dbl(1, t["ltp"]) + _int(2, t.get("ltt", 0)) + _int(3, t.get("ltq", 0)) + _dbl(4, t.get("cp", 0.0))
        mff = _ld(1, ltpc) + _int(6, t.get("vtt", 0))
        feed = _ld(2, _ld(1, mff)) + _int(4, 1)
        body += _ld(2, _ld(1, key.encode()) + _ld(2, feed))
    body += _int(3, current_ts)
    if segments:
        rev = {v: k for k, v in STATUS.items()}
        info = b"".join(_ld(1, _ld(1, s.encode()) + _int(2, rev[st])) for s, st in segments.items())
        body += _ld(4, info)
    return body


def subscribe_message(keys: list[str], mode: str = "full") -> bytes:
    """The subscription request. The docs say it must go as a BINARY frame."""
    return json.dumps({"guid": uuid.uuid4().hex, "method": "sub",
                       "data": {"mode": mode, "instrumentKeys": list(keys)}}).encode()


# --- ticks -> 1-minute candles ----------------------------------------------------------------

class CandleBuilder:
    """Builds 1-minute candles for one stock from ticks. Only finished minutes leave the builder.

    * Ticks outside the trading session are ignored.
    * A tick for a minute that is already finished is late: it is counted and ignored.
    * The same tick twice (same time, price and day volume) is counted once.
    * Volume = rise in the day's traded volume (vtt) during the minute.
    * After every (re)connect the first minute with ticks missed its start (and its volume start), so it is NOT
      kept: it becomes a hole that REST fills. `holes` lists those minutes.
    """

    def __init__(self):
        self.bar: dict | None = None
        self.done: list[dict] = []
        self.holes: set[datetime] = set()
        self.finished_until: datetime | None = None   # every minute before this is closed
        self.last_vtt: int | None = None
        self.last_tick: tuple | None = None
        self.fresh = True
        self.day = None
        self.late = self.dupes = self.outside = 0

    def reconnected(self) -> None:
        """The connection dropped: the open minute and the volume count can no longer be trusted."""
        if self.bar:
            self.holes.add(self.bar["ts"])
            self.finished_until = self.bar["ts"] + timedelta(minutes=1)
            self.bar = None
        self.last_vtt = None
        self.fresh = True

    def tick(self, ltp: float, ltt: int, vtt: int | None = None) -> None:
        sig = (ltt, ltp, vtt)
        if sig == self.last_tick:
            self.dupes += 1
            return
        self.last_tick = sig
        at = datetime.fromtimestamp(ltt / 1000, market.IST)
        hours = market.session(at.date())
        if not hours or not hours[0] <= at.time() < hours[1] or not ltp or ltp <= 0:
            self.outside += 1
            return
        m = at.replace(second=0, microsecond=0)
        if self.finished_until and m < self.finished_until or self.bar and m < self.bar["ts"]:
            self.late += 1
            return
        if self.bar and m > self.bar["ts"]:
            self._close()
        if at.date() != self.day:
            self.day, self.last_vtt = at.date(), None
        add = max(0, vtt - self.last_vtt) if vtt is not None and self.last_vtt is not None else 0
        if vtt is not None:
            self.last_vtt = vtt if self.last_vtt is None else max(self.last_vtt, vtt)
        if not self.bar:
            self.bar = {"ts": m, "open": ltp, "high": ltp, "low": ltp, "close": ltp, "volume": float(add),
                        "partial": self.fresh}
            self.fresh = False
        else:
            b = self.bar
            b["high"], b["low"], b["close"] = max(b["high"], ltp), min(b["low"], ltp), ltp
            b["volume"] += add

    def _close(self) -> None:
        b = self.bar
        self.bar = None
        self.finished_until = b["ts"] + timedelta(minutes=1)
        if b.pop("partial"):
            self.holes.add(b["ts"])
        else:
            self.done.append(b)

    def flush(self, now: datetime) -> None:
        """Close the open minute once the clock has passed its end (a quiet stock sends no next tick)."""
        if self.bar and now >= self.bar["ts"] + timedelta(minutes=1, seconds=FINISH_GRACE):
            self._close()
        mark = (now - timedelta(seconds=FINISH_GRACE)).replace(second=0, microsecond=0)
        if not self.bar and (self.finished_until is None or mark > self.finished_until):
            self.finished_until = mark

    def take(self) -> list[dict]:
        out, self.done = self.done, []
        return out


# --- the store of today's live 1-minute candles -------------------------------------------------

def save_minutes(symbol: str, rows: list[dict], source: str) -> None:
    """Keep finished minutes in SQLite so a restart loses nothing. REST ('rest') always replaces ticks ('ws')."""
    if not rows:
        return
    verb = "INSERT OR IGNORE" if source == "ws" else "INSERT OR REPLACE"
    with db.connect() as con:
        con.executemany(f"{verb} INTO live_minutes VALUES(?,?,?,?,?,?,?,?)",
                        [(symbol, r["ts"].isoformat(), r["open"], r["high"], r["low"], r["close"], r["volume"], source)
                         for r in rows])


def load_minutes(symbol: str, day) -> list[dict]:
    with db.connect() as con:
        rows = con.execute("SELECT * FROM live_minutes WHERE symbol=? AND ts>=? AND ts<? ORDER BY ts",
                           (symbol, day.isoformat(), (day + timedelta(days=1)).isoformat())).fetchall()
    return [{"ts": datetime.fromisoformat(r["ts"]), "open": r["open"], "high": r["high"], "low": r["low"],
             "close": r["close"], "volume": r["volume"], "source": r["source"]} for r in rows]


# --- the connection ---------------------------------------------------------------------------

_SECRET = re.compile(r"(?i)(\?[^\s'\"]*|bearer\s+\S+|(?:token|code|authorization)[=:]\s*\S+)")


def redact(text: str | None) -> str | None:
    """Remove anything that could be a credential from text shown in the app or logs: query strings (the feed's
    one-time URL carries a code), bearer tokens and token=/code= pairs."""
    return _SECRET.sub("[hidden]", text) if text else text


class LiveFeed:
    """Runs in its own thread. `authorize()` gives a one-time wss URL, `connect(url)` an async websocket,
    `recover(symbol)` today's finished 1-minute candles from REST, `poll(symbols)` REST last prices.
    All are passed in, so tests drive it with a fake server and a fake clock."""

    def __init__(self, keys: dict[str, str], authorize, connect, recover, poll=None, clock=None, sleep=None,
                 silent_after=SILENT_AFTER, backoff=BACKOFF, recv_timeout=5.0, hole_tries=3):
        self.keys = dict(keys)                       # symbol -> instrument key
        self.by_key = {v: k for k, v in self.keys.items()}
        self.authorize, self.connect, self.recover, self.poll = authorize, connect, recover, poll
        self.clock = clock or market.now
        self.sleep = sleep or asyncio.sleep
        self.silent_after, self.backoff, self.recv_timeout = silent_after, backoff, recv_timeout
        self.hole_tries = hole_tries
        self.builders = {s: CandleBuilder() for s in self.keys}
        self.prices: dict[str, dict] = {}
        self.state, self.mode = "off", "websocket"
        self.last_tick_at: datetime | None = None     # when TradeLab received the last tick
        self.last_trade_at: datetime | None = None    # the exchange's trade time of the newest tick
        self.segment = None
        self.ticks = self.reconnects = self.failures = self.silences = self.built = 0
        self.last_error = ""
        self.synced: dict[str, bool] = {s: False for s in self.keys}
        self.need_full: dict[str, bool] = {s: True for s in self.keys}
        self.rest_failures = 0
        self.hole_misses: dict[tuple, int] = {}
        self.events: list[dict] = []
        self._running = False
        self._connected_once = False
        self._thread: threading.Thread | None = None

    # -- status shown in the app
    def note(self, what: str) -> None:
        what = redact(what)
        self.events.append({"at": self.clock().isoformat(), "what": what})
        del self.events[:-50]
        log.info("Live feed: %s", what)

    def status(self) -> dict:
        now = self.clock()
        age = (now - self.last_tick_at).total_seconds() if self.last_tick_at else None
        return {"state": self.state, "mode": self.mode, "symbols": sorted(self.keys),
                "last_tick_at": self.last_tick_at.isoformat() if self.last_tick_at else None,
                "last_trade_at": self.last_trade_at.isoformat() if self.last_trade_at else None,
                "seconds_since_tick": round(age, 1) if age is not None else None,
                "ticks": self.ticks, "minutes_built": self.built, "reconnects": self.reconnects, "silences": self.silences,
                "rest_failures": self.rest_failures,
                "market_segment": self.segment, "last_error": redact(self.last_error),
                "late_ticks": sum(b.late for b in self.builders.values()),
                "duplicate_ticks": sum(b.dupes for b in self.builders.values()),
                "in_sync": sorted(s for s, ok in self.synced.items() if ok),
                "events": self.events[-10:]}

    def quote(self, symbol: str) -> dict | None:
        p = self.prices.get(symbol)
        if not p:
            return None
        now = self.clock()
        age = (now - p["received"]).total_seconds()
        live = p["via"] == "websocket" and self.state == "live" and market.is_open(now) and age <= STALE_AFTER
        return {"price": p["ltp"], "prev_close": p.get("cp"), "source": "upstox " + p["via"],
                "as_of": p["trade_time"].isoformat(), "time_kind": "trade time" if p["via"] == "websocket" else "fetched",
                "live": live, "age_seconds": round(age, 1)}

    # -- data handling (also called directly by tests)
    def handle(self, raw: bytes) -> None:
        msg = decode(raw)
        now = self.clock()
        if msg["segments"]:
            self.segment = msg["segments"].get("NSE_EQ", self.segment)
        for key, t in msg["feeds"].items():
            symbol = self.by_key.get(key)
            if not symbol or "ltp" not in t or "ltt" not in t:
                continue
            self.ticks += 1
            self.last_tick_at = now
            trade_at = datetime.fromtimestamp(t["ltt"] / 1000, market.IST)
            self.last_trade_at = trade_at if not self.last_trade_at else max(self.last_trade_at, trade_at)
            old = self.prices.get(symbol)
            if not old or old["via"] != "websocket" or trade_at >= old["trade_time"]:
                self.prices[symbol] = {"ltp": t["ltp"], "cp": t.get("cp"), "trade_time": trade_at, "received": now,
                                       "via": "websocket"}
            self.builders[symbol].tick(t["ltp"], t["ltt"], t.get("vtt"))
        self.flush(now)

    def flush(self, now=None) -> None:
        now = now or self.clock()
        for symbol, b in self.builders.items():
            b.flush(now)
            done = b.take()
            self.built += len(done)
            save_minutes(symbol, done, "ws")
            if b.holes:
                self.synced[symbol] = False

    def finished_until(self, symbol: str) -> datetime | None:
        """Every minute before this time is final for `symbol`, or None if the feed cannot vouch for today."""
        if not self.synced.get(symbol) or self.state != "live":
            return None
        return self.builders[symbol].finished_until

    def needs_rest(self) -> list[str]:
        return [s for s, b in self.builders.items() if self.need_full[s] or b.holes]

    def resync(self, symbols=None) -> None:
        """Fetch today's finished minutes through REST for these stocks (all after a (re)connect). A stock stays
        on the list until a fetch works, and its holes stay until REST has them."""
        now = self.clock()
        for symbol in (self.keys if symbols is None else symbols):
            b = self.builders[symbol]
            try:
                rows = self.recover(symbol)
            except Exception as e:  # noqa: BLE001 - shown in the status, never fatal
                self.need_full[symbol], self.synced[symbol] = True, False
                self.rest_failures += 1
                self.last_error = f"Could not fetch missed candles for {symbol}: {str(e)[:150]}"
                continue
            save_minutes(symbol, rows, "rest")
            self.need_full[symbol] = False
            got = {r["ts"] for r in rows}
            for h in list(b.holes):
                if h in got:
                    b.holes.discard(h)
                elif h + timedelta(minutes=1) <= now:
                    # REST may lag a little; after a few tries accept that nobody traded in that minute
                    n = self.hole_misses[(symbol, h)] = self.hole_misses.get((symbol, h), 0) + 1
                    if n >= self.hole_tries:
                        b.holes.discard(h)
            self.synced[symbol] = not b.holes

    # -- the loop
    async def run(self) -> None:
        self._running = True
        attempt = 0
        while self._running:
            self.state = "reconnecting" if self._connected_once or attempt else "connecting"
            try:
                url = await asyncio.to_thread(self.authorize)
                ws = await self.connect(url)
            except Exception as e:  # noqa: BLE001
                self.failures += 1
                self.last_error = f"Could not connect: {e.__class__.__name__}: {str(e)[:120]}"
                await self._wait(attempt)
                attempt += 1
                continue
            try:
                await ws.send(subscribe_message(list(self.keys.values())))
                self.state, self.mode = "live", "websocket"
                if self._connected_once:
                    self.reconnects += 1
                self.note("reconnected" if self._connected_once else "connected")
                self._connected_once = True
                attempt = 0
                await asyncio.to_thread(self.resync)
                await self._read(ws)
            except Exception as e:  # noqa: BLE001
                self.last_error = f"Connection lost: {e.__class__.__name__}"
                self.note(self.last_error)
            finally:
                for s, b in self.builders.items():
                    b.reconnected()
                    self.synced[s], self.need_full[s] = False, True   # REST is the safe source until resynced
                try:
                    await ws.close()
                except Exception:  # noqa: BLE001
                    pass
            if not self._running:
                break
            await self._wait(attempt)
            attempt += 1
        self.state = "off"

    async def _read(self, ws) -> None:
        last_check = opened = self.clock()
        while self._running:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=self.recv_timeout)
            except asyncio.TimeoutError:
                raw = None
            now = self.clock()
            if raw is not None:
                if isinstance(raw, str):
                    raw = raw.encode()
                try:
                    self.handle(raw)
                except FeedFormatError as e:
                    self.last_error = f"Could not read a message: {e}"
            else:
                self.flush(now)
                # quiet time counts from this connection's start: an outage before it is not silence
                heard = max(self.last_tick_at, opened) if self.last_tick_at else opened
                quiet = (now - heard).total_seconds()
                if market.is_open(now) and quiet > self.silent_after:
                    self.silences += 1
                    self.state = "silent"
                    self.note(f"no ticks for {int(quiet)} s while NSE is open: reconnecting")
                    return
            if (now - last_check).total_seconds() >= 10:
                last_check = now
                todo = self.needs_rest()
                if todo:
                    await asyncio.to_thread(self.resync, todo)

    async def _wait(self, attempt: int) -> None:
        """Back off before the next try; poll REST meanwhile so prices keep coming (never called live)."""
        pause = self.backoff[min(attempt, len(self.backoff) - 1)] * (0.8 + 0.4 * random.random())
        if self.state != "silent":
            self.state = "reconnecting"
        self.mode = "rest polling"
        if self.poll:
            try:
                got = await asyncio.to_thread(self.poll, sorted(self.keys))
                now = self.clock()
                for s, q in (got or {}).items():
                    self.prices[s] = {"ltp": q["price"], "cp": q.get("prev_close"), "received": now,
                                      "trade_time": datetime.fromisoformat(q["as_of"]), "via": "rest"}
            except Exception as e:  # noqa: BLE001
                self.last_error = f"REST fallback failed too: {str(e)[:120]}"
        await self.sleep(pause)

    # -- thread helpers for the app
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=lambda: asyncio.run(self.run()), daemon=True, name="live-feed")
        self._thread.start()

    def stop(self) -> None:
        self._running = False


async def websocket_connect(url: str):
    """Real connection (only used with real data). The library answers the server's pings by itself."""
    import websockets
    return await websockets.connect(url, max_size=2 ** 22, ping_interval=20, ping_timeout=20, open_timeout=15)


def start_upstox(provider, symbols: list[str]) -> LiveFeed:
    """Follow these stocks live with real data. Replaces a feed that was already running."""
    old = current()
    if old:
        old.stop()
    keys = {}
    for s in symbols:
        try:
            keys[s] = provider.key(s)
        except Exception as e:  # noqa: BLE001 - an unknown symbol must not stop the others
            log.warning("Live feed skips %s: %s", s, e)
    f = LiveFeed(keys, provider.feed_url, websocket_connect, provider.recover_minutes, provider._rest_quotes)
    set_current(f)
    f.start()
    return f


_current: LiveFeed | None = None


def current() -> LiveFeed | None:
    return _current


def set_current(f: LiveFeed | None) -> None:
    global _current
    _current = f


def demo_status() -> dict:
    return {"state": "demo", "mode": "made-up prices", "symbols": [], "last_tick_at": None, "last_trade_at": None,
            "seconds_since_tick": None, "ticks": 0, "reconnects": 0, "silences": 0, "market_segment": None,
            "last_error": "", "late_ticks": 0, "duplicate_ticks": 0, "events": []}

