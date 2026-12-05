"""Rules for the public demo website (PUBLIC_DEMO=1). None of this applies to the app on your own computer.

* Nothing shared can be written: only the routes in ALLOWED may use POST/PUT/DELETE, and those only read,
  backtest, compare or run the Finder. Everything else is refused with RUN_IT_YOURSELF.
* Limits: days, stocks, request size, request rate, and long runs at once (per visitor and in total).
* A visitor is a random cookie: one visitor cannot see or stop another visitor's run.
* Security headers on every answer; no API docs; no internal error text.
"""
import os
import re
import secrets
import threading
import time
from collections import deque

from . import config


def _int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


MAX_DAYS = _int("PUBLIC_MAX_DAYS", 60)              # intraday candles
MAX_DAILY_DAYS = _int("PUBLIC_MAX_DAILY_DAYS", 750)  # daily candles are cheap
MAX_STOCKS = _int("PUBLIC_MAX_STOCKS", 10)
MAX_JOBS = _int("PUBLIC_MAX_JOBS", 2)               # long runs (Finder, compare across stocks) at once, everyone
MAX_JOBS_EACH = 1                                   # ... and per visitor
JOB_SECONDS = _int("PUBLIC_JOB_SECONDS", 600)       # a long run is stopped after this
MAX_BODY = _int("PUBLIC_MAX_BODY", 32_000)          # bytes; the biggest real request is a few kB
RATE = _int("PUBLIC_RATE_PER_MINUTE", 240)          # API requests per visitor address per minute
HEAVY_RATE = _int("PUBLIC_HEAVY_PER_MINUTE", 30)    # of which tests, charts, compares and runs
MAX_BUSY = _int("PUBLIC_MAX_BUSY", 4)               # heavy requests being worked on at once, everyone
try:   # proxies in front of the app that add to X-Forwarded-For (0 = none: use the direct address)
    PROXY_HOPS = max(0, int(os.environ.get("TRUSTED_PROXY_HOPS", "0")))
except ValueError:
    PROXY_HOPS = 0

RUN_IT_YOURSELF = ("Available when you run it yourself. The public demo is shared by everyone, so it does not "
                   "save anything. See Help -> Get live data to run TradeLab on your own computer.")
INTERNAL = "Something went wrong on the server. Try again in a minute."
COOKIE = "tl_visitor"

# The only changes a visitor may ask for. Each one reads, tests or compares; none of them saves anything shared.
ALLOWED = [
    ("POST", re.compile(r"^/api/(backtest|chart|optimize|compare|finder|across|scan|screen|size)$")),
    ("DELETE", re.compile(r"^/api/jobs/[^/]+$")),   # stop your own run
]
HEAVY = re.compile(r"^/api/(backtest|chart|optimize|compare|finder|across|scan|screen|candles|data-check)$")
HIDDEN = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}


def allowed(method: str, path: str) -> bool:
    return any(method == m and rx.match(path) for m, rx in ALLOWED)


def max_days(interval: str) -> int:
    return MAX_DAILY_DAYS if interval == "1d" else MAX_DAYS


def check_days(days: int, interval: str) -> None:
    """The public demo keeps runs small; your own computer has the normal limits."""
    if config.PUBLIC_DEMO and days > max_days(interval):
        raise ValueError(f"The public demo allows up to {max_days(interval)} days with "
                         f"{'daily' if interval == '1d' else 'intraday'} candles. Run TradeLab yourself for more.")


def check_stocks(n: int) -> None:
    if config.PUBLIC_DEMO and n > MAX_STOCKS:
        raise ValueError(f"The public demo allows up to {MAX_STOCKS} stocks at a time. Run TradeLab yourself for more.")


def client_ip(request) -> str:
    """The visitor's address. Behind a proxy (TRUSTED_PROXY_HOPS=n), the n-th address from the right of
    X-Forwarded-For: the ones further left were written by the visitor and could be made up."""
    direct = request.client.host if request.client else ""
    if PROXY_HOPS:
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(parts) >= PROXY_HOPS:
            return parts[-PROXY_HOPS]
    return direct


def new_visitor() -> str:
    return secrets.token_urlsafe(18)


VISITOR = re.compile(r"^[A-Za-z0-9_-]{20,40}$")


def visitor_of(request) -> tuple[str, bool]:
    """(visitor id, is it new). The id is a random cookie, so it says nothing about the person."""
    v = request.cookies.get(COOKIE, "")
    return (v, False) if VISITOR.match(v) else (new_visitor(), True)


class RateLimit:
    """Sliding one-minute window per key. In memory: a restart forgets everything, which is fine for a demo."""

    def __init__(self):
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, now: float | None = None) -> int:
        """0 if allowed, else the seconds to wait."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - 60:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(q[0] + 60 - now) + 1)
            q.append(now)
            if len(self._hits) > 20_000:   # forget quiet visitors so memory stays small
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - 60]:
                    del self._hits[k]
            return 0

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limits = RateLimit()
busy = {"now": 0}


def headers(https: bool) -> dict[str, str]:
    """Security headers for the public demo. The page loads nothing from other sites."""
    h = {
        "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
                                    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
    }
    if https:
        h["Strict-Transport-Security"] = "max-age=31536000"
    return h
