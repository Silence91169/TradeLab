"""Market data sources. Add a broker by writing one class with candles() and quotes()."""
import gzip
import io
import json
import os
import logging
import threading
import time as _time
import zlib
from collections import deque
from datetime import date, datetime, timedelta
from urllib.parse import quote

import httpx
import numpy as np
import pandas as pd

from . import config, db, market, quality

log = logging.getLogger("tradelab")

COLS = ["ts", "open", "high", "low", "close", "volume"]
WATCHLIST = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "ITC", "LT",
             "AXISBANK", "BHARTIARTL"]


class DataError(Exception):
    pass


def frame(rows, out_of_order: int = 0) -> pd.DataFrame:
    """Rows -> sorted candles with one row per time. What had to be fixed is kept in df.attrs["raw"]."""
    df = pd.DataFrame(rows, columns=COLS)
    if df.empty:
        df.attrs["raw"] = {"duplicates": 0, "out_of_order": out_of_order}
        return df
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(market.IST)
    dupes = int(df.ts.duplicated().sum())
    df = df.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)
    df.attrs["raw"] = {"duplicates": dupes, "out_of_order": out_of_order}
    return df


def demo_only(symbol: str) -> None:
    """Demo prices exist only for the watchlist, so a typo cannot look like a real stock."""
    if symbol not in WATCHLIST:
        raise ValueError(f"Demo mode has made-up prices only for {', '.join(WATCHLIST)}. "
                         f"Pick one of those, or switch to real data to use {symbol} (see README).")


def rank_matches(q: str, names: dict[str, str], most: int = 12) -> list[dict]:
    """Symbols whose symbol or company name contains q: exact first, then starts-with, then the rest."""
    q = q.strip().upper()
    if not q:
        return []
    hits = []
    for sym, name in names.items():
        n = name.upper()
        if sym == q:
            score = 0
        elif sym.startswith(q):
            score = 1
        elif n.startswith(q):
            score = 2
        elif q in sym or q in n:
            score = 3
        else:
            continue
        hits.append((score, sym, name))
    return [{"symbol": s, "name": n} for _, s, n in sorted(hits)[:most]]


class DemoProvider:
    """SYNTHETIC random-walk prices so the app runs without a token. Never real."""
    name, real = "demo", False

    def _day(self, symbol: str, day: date) -> pd.DataFrame:
        rng = np.random.default_rng(zlib.crc32(f"{symbol}{day}".encode()))
        base = 200 + zlib.crc32(symbol.encode()) % 2800
        level = base * (1 + 0.12 * np.sin(day.toordinal() / 23 + base) + rng.normal(0, 0.012))
        close = level * np.exp(np.cumsum(rng.normal(rng.normal(0, 4e-5), 7e-4, 375)))
        opened = np.r_[level, close[:-1]]
        wick = np.abs(rng.normal(0, 4e-4, (2, 375)))
        start = datetime.combine(day, market.OPEN, market.IST)
        return pd.DataFrame({
            "ts": [start + timedelta(minutes=i) for i in range(375)],
            "open": opened, "high": np.maximum(opened, close) * (1 + wick[0]),
            "low": np.minimum(opened, close) * (1 - wick[1]), "close": close,
            "volume": rng.integers(1000, 60000, 375).astype(float),
        }).round({"open": 2, "high": 2, "low": 2, "close": 2})

    def candles(self, symbol: str, interval: str, days: int) -> pd.DataFrame:
        demo_only(symbol)
        now, frames, day = market.now(), [], market.now().date()
        wanted = max(days, 2)
        while len(frames) < wanted:
            if day.weekday() < 5:
                bars = self._day(symbol, day)
                bars = bars[bars.ts <= now]
                if not bars.empty:
                    frames.append(bars)
            day -= timedelta(days=1)
        df = pd.concat(frames[::-1], ignore_index=True)
        df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(market.IST)
        return resample(df, interval)

    def search(self, q: str) -> list[dict]:
        return rank_matches(q, {s: "Demo stock (made-up prices)" for s in WATCHLIST})

    def quotes(self, symbols: list[str]) -> dict:
        out = {}
        for s in symbols:
            demo_only(s)
            df = self.candles(s, "1m", 2)
            days = df.ts.dt.date
            prev = df[days < days.iloc[-1]]
            out[s] = {"price": float(df.close.iloc[-1]), "prev_close": float(prev.close.iloc[-1]),
                      "source": "demo", "as_of": df.ts.iloc[-1].isoformat(), "time_kind": "made-up candle",
                      "live": False}
        return out


def resample(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Build bigger bars from 1-minute bars, aligned to the 09:15 open."""
    if interval == "1m":
        return df.reset_index(drop=True)
    if interval == "1d":
        key = df.ts.dt.normalize()
    else:
        start = df.ts.dt.normalize() + pd.Timedelta(hours=9, minutes=15)
        step = pd.Timedelta(minutes=market.INTERVALS[interval])
        key = start + ((df.ts - start) // step) * step
    out = df.groupby(key).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                              close=("close", "last"), volume=("volume", "sum"))
    return out.rename_axis("ts").reset_index()


class RateLimiter:
    """Waits so that no window gets more calls than allowed. Upstox allows 50/s, 500/min and 2,000 per
    30 min (docs checked 2026-12-04); TradeLab stays at about half of that so other apps can share the token."""

    def __init__(self, limits=((1, 20), (60, 250), (1800, 1000)), clock=_time.monotonic, sleep=_time.sleep):
        self.limits, self.clock, self.sleep = limits, clock, sleep
        self.calls: deque = deque()
        self.lock = threading.Lock()
        self.waited = 0.0

    def wait(self) -> None:
        with self.lock:
            while True:
                t = self.clock()
                while self.calls and t - self.calls[0] >= max(w for w, _ in self.limits):
                    self.calls.popleft()
                pause = 0.0
                for window, most in self.limits:
                    inside = [c for c in self.calls if t - c < window]
                    if len(inside) >= most:
                        pause = max(pause, window - (t - inside[-most]))
                if pause <= 0:
                    self.calls.append(t)
                    return
                self.waited += pause
                self.sleep(pause)

    def used(self) -> dict:
        t = self.clock()
        return {f"last_{w}s": sum(1 for c in self.calls if t - c < w) for w, _ in self.limits} | \
            {"limits": {f"{w}s": n for w, n in self.limits}, "seconds_waited": round(self.waited, 1)}


# Official docs (read 2026-12-04): the Analytics Token is read-only and valid for 1 year from when it is made;
# only one exists per account, so making a new one replaces the old. (The 3:30 am expiry is for the daily
# OAuth access token, which TradeLab does not use.)
TOKEN_HELP = ("Upstox did not accept your token. It may be mistyped, replaced by a newer Analytics Token "
              "(only one works per account), or more than 1 year old. In Upstox Developer Apps -> Analytics, "
              "generate a token, then paste it in TradeLab under Help -> Connect live data (or put it in .env as "
              "UPSTOX_ANALYTICS_TOKEN and restart TradeLab).")


def upstox_url(env_name: str, default: str) -> str:
    """Tests may point TradeLab at a fake Upstox server, but only one on this computer: a token is never sent
    anywhere except Upstox or localhost."""
    from urllib.parse import urlparse
    value = os.environ.get(env_name, "").rstrip("/")
    return value if value and urlparse(value).hostname in ("127.0.0.1", "localhost") else default


UPSTOX_API = upstox_url("UPSTOX_API_URL", "https://api.upstox.com")
UPSTOX_ASSETS = upstox_url("UPSTOX_ASSETS_URL", "https://assets.upstox.com")


class UpstoxProvider:
    """Real NSE data through Upstox V3 REST APIs using a read-only token.

    Endpoints, limits and token rules checked against the official docs on 2026-12-04 (see DATA_CHECK.md):
    historical  GET /v3/historical-candle/{key}/{unit}/{n}/{to}/{from}  minutes 1-15: 1 month a call, from 2022;
                30 minutes: 1 quarter a call; days: 1 decade a call, from 2000. Candles come newest first.
    intraday    GET /v3/historical-candle/intraday/{key}/{unit}/{n}   (today)
    last price  GET /v3/market-quote/ltp?instrument_key=a,b          (no trade time in the answer)
    holidays    GET /v2/market/holidays
    The docs do not say whether candles are adjusted for splits and bonuses, so quality.check() warns on jumps.
    """
    name, real = "upstox", True
    BASE = f"{UPSTOX_API}/v3"
    HOLIDAYS = f"{UPSTOX_API}/v2/market/holidays"
    INSTRUMENTS = f"{UPSTOX_ASSETS}/market-quote/instruments/exchange/NSE.json.gz"
    CHECK_KEY = "NSE_INDEX|Nifty 50"    # one cheap Market Quote call proves the token works
    CLIENT: httpx.Client | None = None  # tests put a fake Upstox here
    UNITS = {"1m": ("minutes", 1), "5m": ("minutes", 5), "15m": ("minutes", 15), "30m": ("minutes", 30),
             "1d": ("days", 1)}
    RETRY = (429, 500, 502, 503, 504)

    def __init__(self, token: str, client: httpx.Client | None = None, limiter: RateLimiter | None = None,
                 sleep=_time.sleep, tries: int = 4):
        if not token:
            raise DataError("UPSTOX_ANALYTICS_TOKEN is empty. Add it to .env (see README).")
        self._token = token
        self.http = client or self.CLIENT or httpx.Client(timeout=20)
        self.headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
        self.limiter = limiter or RateLimiter(sleep=sleep)
        self.sleep, self.tries = sleep, tries
        self._keys: dict[str, str] = {}
        self._names: dict[str, str] = {}
        self._past: dict[str, list] = {}
        self.calls = 0

    def _hide(self, text: str) -> str:
        return str(text).replace(self._token, "***")

    def _get(self, url: str, **kw) -> dict:
        """GET with rate limiting and retries (1, 2, 4 s, or what Retry-After says, at most 10 s)."""
        for attempt in range(self.tries):
            self.limiter.wait()
            self.calls += 1
            try:
                r = self.http.get(url, headers=self.headers, **kw)
            except httpx.HTTPError as e:
                if attempt + 1 < self.tries:
                    self.sleep(2 ** attempt)
                    continue
                raise DataError(f"Could not reach Upstox ({e.__class__.__name__}). Check your internet and try again.") from None
            if r.status_code == 200:
                try:
                    return r.json()["data"]
                except (ValueError, KeyError, TypeError):
                    raise DataError("Upstox sent an answer TradeLab could not read.") from None
            if r.status_code in self.RETRY and attempt + 1 < self.tries:
                try:
                    pause = min(10.0, float(r.headers.get("Retry-After", 2 ** attempt)))
                except ValueError:
                    pause = 2 ** attempt
                log.warning("Upstox %s, retrying in %.0fs", r.status_code, pause)
                self.sleep(pause)
                continue
            raise DataError(self._explain(r))
        raise DataError("Upstox did not answer.")  # not reached

    def _explain(self, r: httpx.Response) -> str:
        try:
            errors = r.json().get("errors") or []
            code = errors[0].get("errorCode") or errors[0].get("error_code") or ""
            msg = errors[0].get("message") or ""
        except (ValueError, AttributeError, IndexError, TypeError):
            code, msg = "", r.text[:150]
        if r.status_code == 401 or code == "UDAPI100050":
            return TOKEN_HELP
        if r.status_code == 429:
            return "Upstox says TradeLab asked too often (rate limit). Wait a minute and try again."
        if r.status_code >= 500:
            return f"Upstox is having trouble ({r.status_code}). Try again in a few minutes."
        return self._hide(f"Upstox refused the request ({r.status_code}{' ' + code if code else ''}): {msg}".strip())

    def _instruments(self) -> None:
        if self._keys:
            return
        try:
            r = self.http.get(self.INSTRUMENTS)
            r.raise_for_status()
            items = json.load(gzip.GzipFile(fileobj=io.BytesIO(r.content)))
        except (httpx.HTTPError, OSError, ValueError) as e:
            raise DataError(f"Could not load the NSE instrument list from Upstox ({e.__class__.__name__}).") from None
        eq = [i for i in items if i.get("segment") == "NSE_EQ" and i.get("instrument_type") in ("EQ", "BE")]
        self._keys = {i["trading_symbol"]: i["instrument_key"] for i in eq}
        self._names = {i["trading_symbol"]: str(i.get("name") or "") for i in eq}

    def search(self, q: str) -> list[dict]:
        self._instruments()
        return rank_matches(q, self._names)

    def key(self, symbol: str) -> str:
        self._instruments()
        if symbol not in self._keys:
            raise DataError(f"Unknown NSE symbol: {symbol}. Check the spelling on the NSE website.")
        return self._keys[symbol]

    @staticmethod
    def chunks(interval: str, first: date, last: date) -> list[tuple[date, date]]:
        """Fixed calendar pieces (so a finished piece can be cached for good), each inside the Upstox limit:
        half months for minute candles (limit 1 month), calendar years for days (limit 10 years)."""
        out, d = [], first
        while d <= last:
            if interval == "1d":
                end = date(d.year, 12, 31)
            elif d.day <= 15:
                end = date(d.year, d.month, 15)
            else:
                end = (date(d.year + d.month // 12, d.month % 12 + 1, 1) - timedelta(days=1))
            out.append((d, min(end, last)))
            d = end + timedelta(days=1)
        return out

    def _cached(self, url: str, finished: bool) -> list:
        """Every historical URL ends before today, so its days are finished and the answer never changes.
        Kept in memory for this run; whole past calendar pieces are also saved in SQLite for later runs."""
        if url in self._past:
            return self._past[url]
        if finished:
            with db.connect() as con:
                row = con.execute("SELECT body FROM candle_cache WHERE url=?", (url,)).fetchone()
            if row:
                return json.loads(row["body"])
        rows = self._get(url)["candles"]
        rows = [c[:6] for c in rows]
        if rows:  # never cache an empty answer: it may just be late
            self._past[url] = rows
            if finished:
                with db.connect() as con:
                    con.execute("INSERT OR REPLACE INTO candle_cache VALUES(?,?,?)",
                                (url, json.dumps(rows), market.now().isoformat()))
        return rows

    def candles(self, symbol: str, interval: str, days: int) -> pd.DataFrame:
        unit, n = self.UNITS[interval]
        key = quote(self.key(symbol), safe="")
        today = market.now().date()
        # `days` means trading days; ask for more calendar days to cover weekends and holidays.
        first = today - timedelta(days=int(days * 1.5) + 7)
        rows, unordered = [], 0
        for frm, to in self.chunks(interval, first, today - timedelta(days=1)):
            piece_end = date(to.year, 12, 31) if interval == "1d" else (
                date(to.year, to.month, 15) if to.day <= 15 else
                date(to.year + to.month // 12, to.month % 12 + 1, 1) - timedelta(days=1))
            finished = piece_end < today  # the whole calendar piece is in the past
            url = f"{self.BASE}/historical-candle/{key}/{unit}/{n}/{to}/{frm}"
            batch = self._cached(url, finished)
            unordered += quality.unordered(batch)
            rows += batch
        # Today's candles: from the live feed when it can vouch for the whole day so far, otherwise from the
        # separate REST intraday endpoint (never cached).
        live = self.live_today(symbol, interval) if interval != "1d" else None
        if live is not None:
            today_rows = live
        else:
            today_rows = [c[:6] for c in self._get(f"{self.BASE}/historical-candle/intraday/{key}/{unit}/{n}")["candles"]]
        unordered += quality.unordered(today_rows)
        df = frame(rows + today_rows, out_of_order=unordered)
        if df.empty:
            raise DataError(f"Upstox returned no candles for {symbol}.")
        keep = sorted(df.ts.dt.date.unique())[-days:]
        out = df[df.ts.dt.date.isin(keep)].reset_index(drop=True)
        out.attrs["raw"] = df.attrs["raw"]
        return out

    def live_today(self, symbol: str, interval: str) -> list | None:
        """Today's finished candles built from the WebSocket feed (plus REST-recovered minutes), or None when the
        feed is not running, not following this stock, or not in sync since its last reconnect."""
        from . import feed
        f = feed.current()
        upto = f.finished_until(symbol) if f and symbol in f.keys else None
        if upto is None:
            return None
        mins = [m for m in feed.load_minutes(symbol, market.now().date()) if m["ts"] + timedelta(minutes=1) <= upto]
        if not mins:
            return []
        df = pd.DataFrame(mins)[COLS]
        df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(market.IST)
        bars = resample(df, interval)
        step = pd.Timedelta(minutes=market.INTERVALS[interval])
        bars = bars[bars.ts + step <= pd.Timestamp(upto)]   # a bar is used only when all its minutes are final
        return [[t.isoformat(), o, h, l, c, v] for t, o, h, l, c, v in bars.itertuples(index=False)]

    def recover_minutes(self, symbol: str) -> list[dict]:
        """Today's finished 1-minute candles through REST (used after every WebSocket (re)connect)."""
        key = quote(self.key(symbol), safe="")
        rows = self._get(f"{self.BASE}/historical-candle/intraday/{key}/minutes/1")["candles"]
        now = market.now()
        out = []
        for c in rows:
            t = datetime.fromisoformat(c[0]).astimezone(market.IST)
            if t + timedelta(minutes=1) <= now:
                out.append({"ts": t, "open": c[1], "high": c[2], "low": c[3], "close": c[4], "volume": c[5]})
        return out

    def feed_url(self) -> str:
        """A one-time wss:// address for the Market Data Feed V3 (GET .../feed/market-data-feed/authorize)."""
        from . import feed
        url = self._get(feed.AUTHORIZE.replace("https://api.upstox.com", UPSTOX_API)).get("authorized_redirect_uri")
        if not url or not str(url).startswith("wss://"):
            raise DataError("Upstox did not give a live feed address.")
        return url

    def quotes(self, symbols: list[str]) -> dict:
        from . import feed
        f, out = feed.current(), {}
        if f:
            for s in symbols:
                q = f.quote(s)
                if q and q["live"]:
                    out[s] = q
        rest = [s for s in symbols if s not in out]
        if rest:
            out.update(self._rest_quotes(rest))
        return out

    def _rest_quotes(self, symbols: list[str]) -> dict:
        keys = {self.key(s): s for s in symbols}
        data = self._get(f"{self.BASE}/market-quote/ltp", params={"instrument_key": ",".join(keys)})
        fetched = market.now()
        out = {}
        for item in data.values():
            symbol = keys.get(item.get("instrument_token"))
            if symbol:
                out[symbol] = {"price": item["last_price"], "prev_close": item.get("cp"), "source": "upstox",
                               "as_of": fetched.isoformat(), "time_kind": "fetched",
                               "live": market.is_open(fetched)}
        return out

    def check_token(self) -> float:
        """Ask Upstox for one price (the Nifty 50 index). Raises DataError with a plain message if the token is
        refused or Upstox cannot be reached; returns the price on success."""
        data = self._get(f"{self.BASE}/market-quote/ltp", params={"instrument_key": self.CHECK_KEY})
        try:
            return float(next(iter(data.values()))["last_price"])
        except (StopIteration, KeyError, TypeError, ValueError, AttributeError):
            raise DataError("Upstox answered, but not with a price TradeLab could read. Try again in a minute.") from None

    def holidays(self) -> market.Calendar:
        return market.parse_upstox_holidays(self._get(self.HOLIDAYS), market.now().isoformat())


def load_calendar(provider=None, refresh_days: int = 7) -> market.Calendar | None:
    """Use the saved exchange calendar; with Upstox, refresh it weekly or when the year changes.
    A failure keeps the saved one (or none) and is logged, never fatal."""
    saved = db.get_value("nse_calendar")
    cal = market.Calendar.from_json(saved) if saved else None
    today = market.now()
    stale = not cal or today.year not in cal.years or \
        (today - datetime.fromisoformat(cal.fetched)).days >= refresh_days
    if stale and provider is not None and hasattr(provider, "holidays"):
        try:
            fresh = provider.holidays()
            if fresh.years:
                cal = fresh
                db.set_value("nse_calendar", cal.to_json())
        except DataError as e:
            log.warning("Could not load NSE holidays: %s", e)
    market.set_calendar(cal)
    return cal


def import_csv(symbol: str, interval: str, text: str) -> int:
    """Store your own candles. Columns: ts,open,high,low,close,volume (ts in IST if no offset)."""
    try:
        df = pd.read_csv(io.StringIO(text))
        df.columns = [c.strip().lower() for c in df.columns]
        df = df.rename(columns={"date": "ts", "datetime": "ts", "timestamp": "ts"})
        ts = pd.to_datetime(df["ts"])
        ts = ts.dt.tz_localize(market.IST) if ts.dt.tz is None else ts.dt.tz_convert(market.IST)
        values = df[COLS[1:]].astype(float)
    except (KeyError, ValueError, TypeError) as e:
        # A bad file is the user's input, so ValueError (400), not DataError (502 = data source failed).
        raise ValueError(f"Bad CSV. Need columns {','.join(COLS)}: {e}") from e
    if values.isna().any().any() or (values.high < values[["open", "close", "low"]].max(axis=1)).any() \
            or (values.low > values[["open", "close", "high"]].min(axis=1)).any():
        raise ValueError("CSV has missing values or high/low that do not contain open/close.")
    if values.empty:
        raise ValueError("The CSV has a header but no candle rows.")
    if (values[["open", "high", "low", "close"]] <= 0).any().any() or (values.volume < 0).any():
        raise ValueError("CSV prices must be above 0 and volume cannot be negative.")
    if ts.isna().any():
        raise ValueError("Every CSV row needs a date and time in the ts column.")
    rows = [(symbol, interval, t.isoformat(), *v) for t, v in zip(ts, values.itertuples(index=False))]
    with db.connect() as con:
        con.executemany("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", rows)
    notes = []
    if int(ts.duplicated().sum()):
        notes.append(f"{int(ts.duplicated().sum())} row(s) had a time that came twice; the last one was kept.")
    if not ts.is_monotonic_increasing:
        notes.append("Rows were not in time order; TradeLab sorted them.")
    return {"rows": len(rows), "notes": notes}


class CsvProvider:
    name, real = "csv", False

    def search(self, q: str) -> list[dict]:
        with db.connect() as con:
            syms = [r["symbol"] for r in con.execute("SELECT DISTINCT symbol FROM candles")]
        return rank_matches(q, {s: "Your imported candles" for s in syms})

    def candles(self, symbol: str, interval: str, days: int) -> pd.DataFrame:
        with db.connect() as con:
            rows = con.execute("SELECT ts,open,high,low,close,volume FROM candles "
                               "WHERE symbol=? AND interval=?", (symbol, interval)).fetchall()
        df = frame([tuple(r) for r in rows])
        if df.empty:
            raise DataError(f"No imported data for {symbol} {interval}. Import a CSV first.")
        keep = sorted(df.ts.dt.date.unique())[-days:]
        return df[df.ts.dt.date.isin(keep)].reset_index(drop=True)

    def quotes(self, symbols: list[str]) -> dict:
        out = {}
        for s in symbols:
            with db.connect() as con:
                r = con.execute("SELECT close, ts FROM candles WHERE symbol=? ORDER BY ts DESC LIMIT 1",
                                (s,)).fetchone()
            if r:
                out[s] = {"price": r["close"], "prev_close": None, "source": "csv", "as_of": r["ts"],
                          "time_kind": "last imported candle", "live": False}
        return out


_cache: dict[str, object] = {}


def get_provider(name: str | None = None):
    name = name or config.PROVIDER
    if name not in _cache:
        if name == "upstox":
            _cache[name] = UpstoxProvider(config.UPSTOX_TOKEN)
        elif name == "csv":
            _cache[name] = CsvProvider()
        elif name == "demo":
            _cache[name] = DemoProvider()
        else:
            raise DataError(f"Unknown DATA_PROVIDER: {name}")
    return _cache[name]
