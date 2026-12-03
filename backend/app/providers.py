"""Market data sources. Add a broker by writing one class with candles() and quotes()."""
import gzip
import io
import json
import zlib
from datetime import date, datetime, timedelta
from urllib.parse import quote

import httpx
import numpy as np
import pandas as pd

from . import config, db, market

COLS = ["ts", "open", "high", "low", "close", "volume"]
WATCHLIST = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "ITC", "LT",
             "AXISBANK", "BHARTIARTL"]


class DataError(Exception):
    pass


def frame(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLS)
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(market.IST)
    return df.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)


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

    def quotes(self, symbols: list[str]) -> dict:
        out = {}
        for s in symbols:
            df = self.candles(s, "1m", 2)
            days = df.ts.dt.date
            prev = df[days < days.iloc[-1]]
            out[s] = {"price": float(df.close.iloc[-1]), "prev_close": float(prev.close.iloc[-1])}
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


class UpstoxProvider:
    """Real NSE data through Upstox V3 REST APIs using a read-only Analytics Token."""
    name, real = "upstox", True
    BASE = "https://api.upstox.com/v3"
    INSTRUMENTS = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
    UNITS = {"1m": ("minutes", 1, 28), "5m": ("minutes", 5, 28), "15m": ("minutes", 15, 28),
             "30m": ("minutes", 30, 85), "1d": ("days", 1, 3000)}

    def __init__(self, token: str, client: httpx.Client | None = None):
        if not token:
            raise DataError("UPSTOX_ANALYTICS_TOKEN is empty. Add it to .env.")
        self.http = client or httpx.Client(timeout=20)
        self.headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
        self._keys: dict[str, str] = {}
        self._past: dict[str, list] = {}  # finished days never change

    def _get(self, url: str, **kw) -> dict:
        try:
            r = self.http.get(url, headers=self.headers, **kw)
        except httpx.HTTPError as e:
            raise DataError(f"Could not reach Upstox: {e}") from e
        if r.status_code != 200:
            raise DataError(f"Upstox returned {r.status_code}: {r.text[:200]}")
        return r.json()["data"]

    def key(self, symbol: str) -> str:
        if not self._keys:
            try:
                r = self.http.get(self.INSTRUMENTS)
                r.raise_for_status()
                items = json.load(gzip.GzipFile(fileobj=io.BytesIO(r.content)))
            except (httpx.HTTPError, OSError, ValueError) as e:
                raise DataError(f"Could not load the instrument list: {e}") from e
            self._keys = {i["trading_symbol"]: i["instrument_key"] for i in items
                          if i.get("segment") == "NSE_EQ" and i.get("instrument_type") in ("EQ", "BE")}
        if symbol not in self._keys:
            raise DataError(f"Unknown NSE symbol: {symbol}")
        return self._keys[symbol]

    def candles(self, symbol: str, interval: str, days: int) -> pd.DataFrame:
        unit, n, chunk = self.UNITS[interval]
        key = quote(self.key(symbol), safe="")
        end = market.now().date()
        # `days` means trading days; convert to calendar days with room for holidays.
        first = end - timedelta(days=int(days * 1.5) + 4)
        rows, to = [], end - timedelta(days=1)
        while to >= first:
            frm = max(first, to - timedelta(days=chunk - 1))
            url = f"{self.BASE}/historical-candle/{key}/{unit}/{n}/{to}/{frm}"
            if url not in self._past:
                self._past[url] = [c[:6] for c in self._get(url)["candles"]]
            rows += self._past[url]
            to = frm - timedelta(days=1)
        # Today's candles come from the separate intraday endpoint.
        data = self._get(f"{self.BASE}/historical-candle/intraday/{key}/{unit}/{n}")
        rows += [c[:6] for c in data["candles"]]
        df = frame(rows)
        if df.empty:
            raise DataError(f"No candles returned for {symbol}")
        keep = sorted(df.ts.dt.date.unique())[-days:]
        return df[df.ts.dt.date.isin(keep)].reset_index(drop=True)

    def quotes(self, symbols: list[str]) -> dict:
        keys = {self.key(s): s for s in symbols}
        data = self._get(f"{self.BASE}/market-quote/ltp", params={"instrument_key": ",".join(keys)})
        out = {}
        for item in data.values():
            symbol = keys.get(item.get("instrument_token"))
            if symbol:
                out[symbol] = {"price": item["last_price"], "prev_close": item.get("cp")}
        return out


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
        raise DataError(f"Bad CSV. Need columns {','.join(COLS)}: {e}") from e
    if values.isna().any().any() or (values.high < values[["open", "close", "low"]].max(axis=1)).any() \
            or (values.low > values[["open", "close", "high"]].min(axis=1)).any():
        raise DataError("CSV has missing values or high/low that do not contain open/close.")
    rows = [(symbol, interval, t.isoformat(), *v) for t, v in zip(ts, values.itertuples(index=False))]
    with db.connect() as con:
        con.executemany("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", rows)
    return len(rows)


class CsvProvider:
    name, real = "csv", False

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
                r = con.execute("SELECT close FROM candles WHERE symbol=? ORDER BY ts DESC LIMIT 1",
                                (s,)).fetchone()
            if r:
                out[s] = {"price": r["close"], "prev_close": None}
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
