import json
import logging
import math
import re
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (backtest, config, credentials, db, feed, finder, forward, indicators, jobs, library, market, notify, paper,
               providers, public, quality, sample, signals, strategies)

credentials.apply()   # a token saved from "Connect live data" wins over .env; the public demo never reads one


def live_symbols() -> list[str]:
    """The stocks the live feed follows: the watchlist plus the scoreboard's stocks."""
    return list(dict.fromkeys(providers.WATCHLIST + (forward.settings().get("symbols") or [])))[:40]


def start_feed() -> None:
    """Real data only: follow the stocks through the Upstox WebSocket. Runs in the background; never fatal."""
    if config.PROVIDER != "upstox":
        return

    def go():
        try:
            feed.start_upstox(providers.get_provider(), live_symbols())
        except Exception as e:  # noqa: BLE001 - REST keeps working without the socket
            logging.getLogger("tradelab").warning("Live feed not started: %s", e)
    threading.Thread(target=go, daemon=True).start()


@asynccontextmanager
async def lifespan(_app):
    start_feed()
    if forward.settings():
        forward.board(load).start()
    yield
    f = feed.current()
    if f:
        f.stop()
    forward.board(load).stop()


app = FastAPI(title="TradeLab", lifespan=lifespan)

LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}   # "testclient" is the in-process test client
PUBLIC_NO_TOKEN = ("The public demo never accepts a token. To use live data, run TradeLab on your own computer: "
                   "see Help -> Get live data.")
JWT = re.compile(rb"eyJ[A-Za-z0-9_-]{2,}\.[A-Za-z0-9_-]{5,}\.")


def _refuse(why: str, code: int = 403) -> JSONResponse:
    return JSONResponse({"detail": why}, status_code=code)


@app.middleware("http")
async def guard(request: Request, call_next):
    """No login, so: other websites may not change anything here (Origin and Sec-Fetch-Site checks), only this
    computer may hand over a token, and the public demo refuses anything that carries a token."""
    path = request.url.path
    unsafe = request.method not in ("GET", "HEAD", "OPTIONS")
    if unsafe and path.startswith("/api/"):
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        if origin and origin not in (f"http://{host}", f"https://{host}"):
            return _refuse("Blocked: this request came from another website.")
        if request.headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            return _refuse("Blocked: this request came from another website.")
    if config.PUBLIC_DEMO:
        if unsafe:
            # Before anything reads the body. The server enforces Content-Length, so checking it bounds the
            # body; browsers always send it.
            raw = request.headers.get("content-length")
            if raw is None and request.headers.get("transfer-encoding"):
                return _refuse("Send the request with a Content-Length.", 411)
            if not (raw or "0").isdigit() or int(raw or 0) > public.MAX_BODY:
                return _refuse(f"That request is too big for the public demo (over {public.MAX_BODY // 1000} kB).", 413)
        has_token = path.startswith("/api/connection") and request.method != "GET"
        has_token = has_token or "authorization" in request.headers
        has_token = has_token or any("token" in k.lower() for k in request.query_params)
        if not has_token and unsafe:
            body = await request.body()
            has_token = bool(JWT.search(body)) or bool(re.search(rb'"[^"]*token[^"]*"\s*:', body, re.I))
        if has_token:
            return _refuse(PUBLIC_NO_TOKEN)
        return await public_rules(request, call_next, path, unsafe)
    elif path.startswith("/api/connection") and unsafe:
        client = request.client.host if request.client else ""
        if client not in LOOPBACK:
            return _refuse("A token can only be given to TradeLab from this computer.")
        if request.method == "POST" and not request.headers.get("content-type", "").startswith("application/json"):
            return _refuse("Send the token as JSON from the TradeLab page.", 415)
    return await call_next(request)


def _busy(words: str, wait: int, code: int = 429) -> JSONResponse:
    return JSONResponse({"detail": words}, status_code=code, headers={"Retry-After": str(wait)})


async def public_rules(request: Request, call_next, path: str, unsafe: bool):
    """The public demo: nothing shared is written, nothing is big, nobody hogs it. See public.py."""
    if path in public.HIDDEN:
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    if unsafe and not public.allowed(request.method, path):
        return _refuse(public.RUN_IT_YOURSELF)
    visitor, new = public.visitor_of(request)
    request.state.visitor = visitor
    heavy = bool(public.HEAVY.match(path))
    if path.startswith("/api/"):
        ip = public.client_ip(request)
        wait = public.limits.hit("all|" + ip, public.RATE) or (heavy and public.limits.hit("heavy|" + ip, public.HEAVY_RATE))
        if wait:
            return _busy(f"Too many requests from you in a minute. Wait {wait} seconds and try again.", wait)
    if heavy and public.busy["now"] >= public.MAX_BUSY:
        return _busy("The public demo is busy with other visitors' tests. Try again in a few seconds.", 5, 503)
    if heavy:
        public.busy["now"] += 1
    try:
        response = await call_next(request)
    finally:
        if heavy:
            public.busy["now"] -= 1
    if new:
        response.set_cookie(public.COOKIE, visitor, httponly=True, samesite="strict", path="/",
                            secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https")
    return response


# Local app with no login: only answer requests addressed to this machine (stops DNS-rebinding attacks).
# Added after guard(), so it runs first.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"] +
                   (config.PUBLIC_HOSTS if config.PUBLIC_DEMO else []))


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Outermost, so every public answer has them, refusals included. The local app is unchanged."""
    response = await call_next(request)
    if config.PUBLIC_DEMO:
        https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        for k, v in public.headers(https).items():
            response.headers.setdefault(k, v)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(providers.DataError)
def data_error(_: Request, e: providers.DataError):
    return JSONResponse({"detail": str(e)}, status_code=502)


@app.exception_handler(ValueError)
def bad_request(_: Request, e: ValueError):
    return JSONResponse({"detail": str(e)}, status_code=400)


FIELDS = {"qty": "Quantity", "days": "Trading days", "stop": "Stop loss", "target": "Target",
          "symbol": "Stock symbol", "symbols": "Watchlist", "name": "Name", "grid": "Parameter test values",
          "interval": "Candle size", "text": "CSV file", "note": "Note", "side": "Direction",
          "items": "Strategies to compare", "conditions": "Conditions", "capital": "Capital",
          "risk_pct": "Risk %", "entry": "Entry price", "daily_loss_limit": "Daily loss limit",
          "max_trades": "Trades per day", "leverage": "Leverage"}


@app.exception_handler(RequestValidationError)
def bad_fields(_: Request, e: RequestValidationError):
    """Turn pydantic's list of errors into one sentence a person can act on."""
    parts = []
    for err in e.errors():
        loc = [str(x) for x in err.get("loc", ()) if x not in ("body", "query", "path")]
        field = FIELDS.get(loc[0], loc[0]) if loc else "Request"
        msg = err.get("msg", "is not valid").removeprefix("Value error, ")
        parts.append(f"{field}: {msg[0].lower() + msg[1:] if msg else msg}")
    return JSONResponse({"detail": "; ".join(parts) or "Some input is not valid"}, status_code=422)


@app.exception_handler(Exception)
def unexpected(_: Request, e: Exception):
    logging.getLogger("tradelab").exception("Unexpected error")
    if config.PUBLIC_DEMO:
        return JSONResponse({"detail": public.INTERNAL}, status_code=500)
    return JSONResponse({"detail": "Something went wrong on the server. Try again; if it keeps happening, "
                                   "check the terminal running start.sh."}, status_code=500)


SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&-]{0,29}$")


def clean_symbol(raw) -> str:
    """Upper-case NSE symbol, or a ValueError that says what to type."""
    s = (raw if isinstance(raw, str) else "").strip().upper()
    if not s:
        raise ValueError("Type a stock symbol, for example RELIANCE")
    if not SYMBOL.match(s):
        raise ValueError(f"'{s[:30]}' is not a stock symbol. Use letters and numbers only, for example TCS")
    return s


class Spec(BaseModel):
    strategy: str = "ema_cross"
    params: dict = {}
    custom: dict | None = None
    filters: list | None = None
    settings: dict = {}
    interval: str = "5m"


class BacktestReq(Spec):
    symbol: str = "RELIANCE"
    days: int = Field(20, ge=2, le=750)


class OptimizeReq(BacktestReq):
    grid: dict[str, list[float]]


class ScanReq(Spec):
    symbols: list[str] = Field(default_factory=lambda: providers.WATCHLIST, max_length=30)


class TradeReq(BaseModel):
    symbol: str
    side: str = "LONG"
    qty: int
    stop: float | None = None
    target: float | None = None
    product: str = "intraday"
    source: str = Field("manual", max_length=60)
    note: str = Field("", max_length=500)

    @field_validator("stop", "target")
    @classmethod
    def finite(cls, v):
        if v is not None and not math.isfinite(v):
            raise ValueError("must be a normal number")
        return v


class CsvReq(BaseModel):
    symbol: str
    interval: str
    text: str = Field(max_length=20_000_000)


class SavedReq(Spec):
    name: str = Field(min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Give the strategy a name")
        return v.strip()


_calendar_checked: list = []


def calendar_ready() -> None:
    """Load the NSE holiday calendar once per server run (Upstox only; demo and CSV never go online)."""
    if not _calendar_checked:
        _calendar_checked.append(True)
        try:
            prov = providers.get_provider() if config.PROVIDER == "upstox" else None
        except providers.DataError:
            prov = None
        providers.load_calendar(prov)


def load(symbol: str, interval: str, days: int, report: dict | None = None):
    """Candles after the data checks. Impossible candles are removed; every problem goes into `report`."""
    if interval not in market.INTERVALS:
        raise ValueError(f"interval must be one of {list(market.INTERVALS)}")
    calendar_ready()
    df = providers.get_provider().candles(clean_symbol(symbol), interval, days)
    df, rep = quality.check(df, interval, raw=df.attrs.get("raw"))
    if report is not None:
        report.update(rep)
    return df


def live_quotes(symbols):
    return providers.get_provider().quotes(symbols)


@app.get("/api/status")
def status():
    calendar_ready()
    return {"provider": config.PROVIDER, "real_data": config.PROVIDER == "upstox", "public_demo": config.PUBLIC_DEMO,
            "market_open": market.is_open(), "time": market.now().isoformat(),
            "holidays_known": market.calendar_status()["known"],
            "telegram": notify.status()["enabled"], "feed": feed_status()["state"]}


def feed_status() -> dict:
    f = feed.current()
    if f:
        return f.status()
    if config.PROVIDER == "upstox":
        return {**feed.demo_status(), "state": "off", "mode": "rest polling",
                "last_error": "The live feed has not started (yet). Prices come from REST every 30 s."}
    if config.PROVIDER == "csv":
        return {**feed.demo_status(), "state": "csv", "mode": "your imported candles"}
    return feed.demo_status()


@app.get("/api/search")
def search(q: str = Query("", max_length=40)):
    """Stocks whose symbol or company name matches what the user typed."""
    return providers.get_provider().search(q)


@app.get("/api/feed")
def feed_info():
    """Live feed state: connected or not, time of the last tick, reconnects. Never shows a token."""
    return feed_status()


class BoardReq(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=forward.MAX_SYMBOLS)
    presets: list[str] | None = Field(None, max_length=200)
    interval: str = "5m"
    settings: dict = {}


def check_symbol_exists(symbol: str) -> None:
    prov = providers.get_provider()
    if isinstance(prov, providers.DemoProvider):
        providers.demo_only(symbol)
    elif hasattr(prov, "key"):
        prov.key(symbol)


@app.get("/api/scoreboard")
def scoreboard(top: int | None = Query(None, ge=1, le=500)):
    if config.PUBLIC_DEMO:
        return sample.view(top)
    return forward.board(load).view(top)


@app.post("/api/scoreboard")
def scoreboard_start(r: BoardReq):
    """Start (or change) the live scoreboard. New presets and stocks start trading from now."""
    symbols = [clean_symbol(x) for x in r.symbols]
    for sym in symbols:
        check_symbol_exists(sym)
    board = forward.board(load)
    out = board.configure(symbols, r.presets, r.interval, r.settings)
    board.start()
    if config.PROVIDER == "upstox":
        start_feed()   # follow the new stocks live too
    return out


@app.post("/api/scoreboard/step")
def scoreboard_step():
    """Process any newly finished candles now (the app also does this every 15 s by itself)."""
    return forward.board(load).step()


@app.delete("/api/scoreboard")
def scoreboard_reset():
    board = forward.board(load)
    board.stop()
    board.reset()
    return board.view()


@app.get("/api/scoreboard/trades")
def scoreboard_trades(preset: str | None = None):
    if config.PUBLIC_DEMO:
        return sample.trades(preset)
    return forward.board(load).trades(preset)


@app.get("/api/scoreboard/daily")
def scoreboard_daily():
    if config.PUBLIC_DEMO:
        return sample.daily()
    return forward.board(load).daily()


@app.get("/api/scoreboard/daily.csv")
def scoreboard_csv():
    text = sample.daily_csv() if config.PUBLIC_DEMO else forward.board(load).daily_csv()
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="tradelab-scoreboard-daily.csv"'})


def idea_info(i) -> dict:
    return {"id": i.id, "label": i.name, "name": i.name, "what": i.what, "family": i.family,
            "market": i.market, "horizon": i.horizon, "day_based": i.day_based,
            "needs": i.needs(i.defaults), "params": i.defaults,
            "whole": [k for k, v in i.params.items() if v.whole],
            "order": [[o[0], o[1], o[-1]] for o in i.order],  # the app shows the plain words
            "param_info": {k: {"label": v.label, "hint": v.hint, "max": v.hi, "under": v.under, "over": v.over}
                           for k, v in i.params.items()}}


def param_info(params: dict) -> dict:
    return {k: {"label": v.label, "hint": v.hint, "max": v.hi, "default": v.default, "whole": v.whole}
            for k, v in params.items()}


@app.get("/api/meta")
def meta():
    return {"strategies": [idea_info(i) for i in library.IDEAS],
            "presets": [{"id": p.id, "idea": p.idea, "name": p.name, "why": p.why, "params": p.params,
                         "filters": list(p.filters)} for p in library.PRESETS],
            "filters": [{"id": f.id, "name": f.name, "what": f.what, "intraday_only": f.intraday_only,
                         "params": param_info(f.params)} for f in library.FILTERS.values()],
            "families": library.FAMILIES, "markets": library.MARKETS, "horizons": library.HORIZONS,
            "start_here": library.START_HERE,
            "counts": {"ideas": len(library.IDEAS), "presets": len(library.PRESETS)},
            "operands": strategies.OPERANDS, "operators": strategies.OPERATORS,
            "intervals": list(market.INTERVALS), "watchlist": providers.WATCHLIST,
            "defaults": backtest.DEFAULTS}


@app.get("/api/candles")
def candles(symbol: str, interval: str = "5m", days: int = Query(5, ge=2, le=750)):
    public.check_days(days, interval)
    df = load(symbol, interval, days)
    extra = {"ema9": indicators.ema(df.close, 9), "ema21": indicators.ema(df.close, 21)}
    if interval != "1d":
        extra["vwap"] = indicators.vwap(df)
    rows = []
    for i, r in enumerate(df.itertuples(index=False)):
        row = {"ts": r.ts.isoformat(), "open": r.open, "high": r.high, "low": r.low,
               "close": r.close, "volume": r.volume}
        for k, series in extra.items():
            v = series.iloc[i]
            row[k] = None if v != v else round(float(v), 2)
        rows.append(row)
    return rows


class ChartReq(Spec):
    symbol: str = "RELIANCE"
    days: int = Field(5, ge=2, le=750)


def _round(v):
    return None if v != v else round(float(v), 2)


@app.post("/api/chart")
def chart(r: ChartReq):
    """Candles plus the lines of the chosen strategy with the chosen settings."""
    rep: dict = {}
    public.check_days(r.days, r.interval)
    df = load(r.symbol, r.interval, r.days, rep)
    drawn = strategies.lines(df, r.strategy, r.params, r.custom)
    return {"data_warnings": quality.words(rep), "candles": [{"ts": c.ts.isoformat(), "open": c.open, "high": c.high, "low": c.low,
                         "close": c.close, "volume": c.volume} for c in df.itertuples(index=False)],
            "lines": [{"label": label, "values": [_round(v) for v in series]} for label, series in drawn]}


@app.get("/api/example/{preset_id}")
def example(preset_id: str):
    """A tiny chart of where this preset would buy and sell on fixed made-up prices (the card picture)."""
    return library.example(preset_id)


class FinderReq(BaseModel):
    symbol: str = "RELIANCE"
    interval: str = "5m"
    days: int = Field(60, ge=18, le=2500)  # daily candles may use up to about 10 years; intraday at most 750 days
    settings: dict = {}


def _check_interval(interval: str) -> None:
    if interval not in market.INTERVALS:
        raise ValueError(f"interval must be one of {list(market.INTERVALS)}")


@app.post("/api/finder")
def start_finder(r: FinderReq, request: Request):
    """Starts a long run. Poll GET /api/jobs/{id} for progress; DELETE it to stop."""
    _check_interval(r.interval)
    if r.interval != "1d" and r.days > 750:
        raise ValueError("Use 750 days or fewer with intraday candles (up to 2500 with daily candles).")
    public.check_days(r.days, r.interval)
    backtest.settings(r.settings)
    symbol = clean_symbol(r.symbol)
    df = load(symbol, r.interval, r.days)  # fails fast on a bad symbol or no data
    finder.windows(sorted(set(df.ts.dt.date)))  # fails fast on too few days
    job = start_job(request, "finder", lambda j: finder.find(df, r.interval, r.settings, symbol, j))
    return {"job": job.id}


class AcrossReq(Spec):
    symbols: list[str] = Field(default_factory=lambda: providers.WATCHLIST, min_length=1, max_length=30)
    days: int = Field(20, ge=2, le=750)


@app.post("/api/across")
def start_across(r: AcrossReq, request: Request):
    _check_interval(r.interval)
    public.check_days(r.days, r.interval)
    backtest.settings(r.settings)
    symbols = list(dict.fromkeys(clean_symbol(s) for s in r.symbols))
    public.check_stocks(len(symbols))
    # check the strategy once, so a typo is one clear error instead of one per stock
    if r.strategy != "custom":
        strategies.resolve(r.strategy, r.params)
    strategies.check_filters(r.filters, r.interval == "1d")
    job = start_job(request, "across", lambda j: finder.across(load, symbols, r.interval, r.days, r.strategy, r.params,
                                                       r.custom, r.settings, r.filters, j))
    return {"job": job.id}


class CompareReq(BaseModel):
    symbol: str = "RELIANCE"
    interval: str = "5m"
    days: int = Field(20, ge=2, le=750)
    settings: dict = {}
    items: list[dict] = Field(min_length=2, max_length=4)


@app.post("/api/compare")
def compare(r: CompareReq):
    _check_interval(r.interval)
    public.check_days(r.days, r.interval)
    return finder.compare(load(r.symbol, r.interval, r.days), r.items, r.settings)


def owner(request: Request) -> str | None:
    """On the public demo a run belongs to the visitor who started it; at home every run is yours."""
    return getattr(request.state, "visitor", "") if config.PUBLIC_DEMO else None


def start_job(request: Request, kind: str, work) -> jobs.Job:
    if not config.PUBLIC_DEMO:
        return jobs.start(kind, work)
    me = owner(request)
    if jobs.running(me) >= public.MAX_JOBS_EACH:
        raise BusyError("You already have a long run going. Wait for it to finish, or stop it, then try again.")
    if jobs.running() >= public.MAX_JOBS:
        raise BusyError("The public demo is busy with other visitors' runs. Try again in a minute.")
    return jobs.start(kind, work, owner=me, seconds=public.JOB_SECONDS, internal=public.INTERNAL)


class BusyError(Exception):
    pass


@app.exception_handler(BusyError)
def busy_error(_: Request, e: BusyError):
    return _busy(str(e), 30)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, request: Request):
    return jobs.get(job_id, owner(request)).view()


@app.delete("/api/jobs/{job_id}")
def job_cancel(job_id: str, request: Request):
    job = jobs.get(job_id, owner(request))
    job.cancel()
    return job.view()


@app.get("/api/quotes")
def quotes(symbols: str):
    return live_quotes([clean_symbol(s) for s in symbols.split(",") if s.strip()][:30])


@app.post("/api/backtest")
def run_backtest(r: BacktestReq):
    public.check_days(r.days, r.interval)
    rep: dict = {}
    out = backtest.run(load(r.symbol, r.interval, r.days, rep), r.strategy, r.params, r.custom, r.settings, r.filters)
    return {**out, "data_warnings": quality.words(rep)}


@app.post("/api/optimize")
def run_optimize(r: OptimizeReq):
    public.check_days(r.days, r.interval)
    return backtest.optimize(load(r.symbol, r.interval, r.days), r.strategy, r.grid, r.settings, r.filters)


@app.post("/api/scan")
def scan(r: ScanReq):
    public.check_stocks(len(r.symbols))
    backtest.settings(r.settings)  # bad settings are one error for the whole scan
    if r.interval not in market.INTERVALS:
        raise ValueError(f"interval must be one of {list(market.INTERVALS)}")
    out = []
    for raw in r.symbols:
        try:
            symbol = clean_symbol(raw)
        except ValueError as e:
            out.append({"symbol": str(raw)[:30], "action": "ERROR", "reason": str(e)})
            continue
        try:
            df = load(symbol, r.interval, 400 if r.interval == "1d" else 10)
        except (providers.DataError, ValueError) as e:  # e.g. a symbol demo mode does not have
            out.append({"symbol": symbol, "action": "ERROR", "reason": str(e)})
            continue
        try:
            res = signals.evaluate(df, r.interval, r.strategy, r.params, r.custom, r.settings, filters=r.filters)
        except providers.DataError as e:
            res = {"action": "ERROR", "reason": str(e)}
        row = {"symbol": symbol, **res}
        if row.get("action") in ("BUY", "SHORT") and not row.get("stale"):
            notify.once(f"signal|{symbol}|{row['action']}|{row.get('candle')}",
                        notify.signal_text(row, demo=config.PROVIDER != "upstox"))
        out.append(row)
    return out


@app.get("/api/paper")
def paper_book():
    return paper.book(live_quotes)


@app.post("/api/paper")
def paper_open(r: TradeReq):
    symbol = clean_symbol(r.symbol)
    if r.side not in ("LONG", "SHORT"):
        raise ValueError("Direction must be LONG (buy) or SHORT (sell short)")
    paper.check_rules(paper.today_state(live_quotes))  # daily loss limit and trades per day
    quote = live_quotes([symbol]).get(symbol)
    if not quote:
        raise providers.DataError(f"No price for {symbol}")
    trade_id = paper.open_trade(symbol, r.side, r.qty, quote["price"], r.stop, r.target,
                                r.product, r.source, r.note)
    return {"id": trade_id, "entry": quote["price"]}


class RulesReq(BaseModel):
    daily_loss_limit: float = Field(0, ge=0, le=1e10)
    max_trades: int = Field(0, ge=0, le=1000)


@app.get("/api/paper/rules")
def get_rules():
    return paper.rules()


@app.put("/api/paper/rules")
def put_rules(r: RulesReq):
    return paper.set_rules(r.daily_loss_limit, r.max_trades)


@app.get("/api/paper/insights")
def journal_insights():
    return paper.insights()


class SizeReq(BaseModel):
    capital: float
    risk_pct: float
    entry: float
    stop: float
    leverage: float = 1.0

    @field_validator("capital", "risk_pct", "entry", "stop", "leverage")
    @classmethod
    def finite(cls, v):
        if not math.isfinite(v):
            raise ValueError("must be a normal number")
        return v


@app.post("/api/size")
def size(r: SizeReq):
    return paper.position_size(r.capital, r.risk_pct, r.entry, r.stop, r.leverage)


class ScreenReq(BaseModel):
    conditions: list = Field(min_length=1, max_length=5)
    symbols: list[str] = Field(default_factory=lambda: providers.WATCHLIST, min_length=1, max_length=30)
    interval: str = "5m"


@app.post("/api/screen")
def screen(r: ScreenReq):
    """Which stocks match every condition on their last COMPLETED candle right now."""
    _check_interval(r.interval)
    public.check_stocks(len(r.symbols))
    out = []
    for raw in r.symbols:
        try:
            symbol = clean_symbol(raw)
            df = signals.closed_only(load(symbol, r.interval, 400 if r.interval == "1d" else 5), r.interval)
        except (providers.DataError, ValueError) as e:
            out.append({"symbol": str(raw)[:30], "match": None, "reason": str(e)})
            continue
        if len(df) < 2:
            out.append({"symbol": symbol, "match": None, "reason": "Not enough completed candles yet"})
            continue
        hit = strategies.rules(df, r.conditions)  # bad conditions raise ValueError -> one 400 for the request
        last = df.iloc[-1]
        out.append({"symbol": symbol, "match": bool(hit.iloc[-1]), "price": float(last.close),
                    "candle": last.ts.isoformat(), "stale": not market.is_open()})
    return out


@app.get("/api/alerts")
def alerts_status():
    return notify.status()


@app.post("/api/alerts/test")
def alerts_test():
    try:
        notify.send("TradeLab test message: Telegram alerts work. Not advice; nothing is ever traded.")
    except notify.AlertError as e:
        raise ValueError(str(e)) from None
    return {"ok": True}


@app.post("/api/paper/{trade_id}/close")
def paper_close(trade_id: int):
    row = next((t for t in paper.book(live_quotes)["open"] if t["id"] == trade_id), None)
    if not row or row["ltp"] is None:
        raise ValueError("No open trade with a current price for that id")
    return paper.close_trade(trade_id, row["ltp"])


@app.post("/api/import")
def csv_import(r: CsvReq):
    if r.interval not in market.INTERVALS:
        raise ValueError("Unknown interval")
    res = providers.import_csv(clean_symbol(r.symbol), r.interval, r.text)
    return {"rows": res["rows"], "notes": res["notes"]}


@app.get("/api/data-check")
def data_check(symbol: str = "RELIANCE", interval: str = "5m", days: int = 5):
    """Checks the data source step by step and shows what it found. Never shows a token or other secret."""
    days = max(2, min(int(days), 60))
    steps = []

    def step(name, ok, words):
        steps.append({"name": name, "ok": ok, "words": words})

    real = config.PROVIDER == "upstox"
    step("Data source", True, {"demo": "Demo: made-up prices. Nothing here is real or live.",
                               "csv": "CSV: candles you imported yourself. Not live.",
                               "upstox": "Upstox: real NSE prices."}.get(config.PROVIDER, config.PROVIDER))
    if real:
        where = {"app": "saved from Connect live data", "env": "set in .env"}.get(credentials.active()[2], "")
        step("Token", bool(config.UPSTOX_TOKEN), f"A token is {where} (it is never shown)." if config.UPSTOX_TOKEN
             else "No token yet. Open Help -> Connect live data and paste your Upstox Analytics Token.")
    calendar_ready()
    cal = market.calendar_status()
    step("Market holidays", cal["known"] if real else None, cal["words"])
    price = candles = None
    try:
        sym = clean_symbol(symbol)
        q = live_quotes([sym]).get(sym)
        if q:
            price = {"symbol": sym, **{k: q.get(k) for k in ("price", "prev_close", "source", "as_of", "time_kind", "live")}}
            step("Last price", True, f"{sym} {q['price']} from {q.get('source')} ({q.get('time_kind')} "
                 f"{str(q.get('as_of'))[:16].replace('T', ' ')}). " + ("Live: the market is open." if q.get("live")
                 else "NOT live: " + ("the market is closed, so this is the last price." if real else "not a live source.")))
        else:
            step("Last price", False, f"No price for {sym}.")
        rep: dict = {}
        df = load(sym, interval, days, rep)
        candles = {"symbol": sym, "interval": interval, "count": rep["candles"], "first": rep["first"], "last": rep["last"]}
        step("Candles", rep["candles"] > 0, f"{rep['candles']} candles of {sym} from {str(rep['first'])[:16].replace('T', ' ')} "
             f"to {str(rep['last'])[:16].replace('T', ' ')}.")
        step("Data quality", rep["ok"], "No problems found." if rep["ok"] else f"{len(rep['issues'])} kind(s) of problem found.")
        issues = rep["issues"]
        _ = df
    except (providers.DataError, ValueError) as e:
        step("Getting data", False, str(e))
        issues = []
    split_known = any(i["kind"] == "split" for i in issues)
    step("Splits and bonuses", False if split_known else None,
         "A jump that looks like an unadjusted split or bonus was found (see below)." if split_known else
         "Upstox’s documentation does not say whether old prices are adjusted for splits and bonuses. TradeLab "
         "warns when it sees a jump that looks like one. Check a stock with a known split by hand (DATA_CHECK.md).")
    prov = providers._cache.get("upstox")
    out = {"provider": config.PROVIDER, "real_data": real, "steps": steps, "price": price, "candles": candles,
           "issues": issues, "calendar": cal, "checked_at": market.now().isoformat()}
    if prov is not None:
        out["requests"] = {"made": prov.calls, **prov.limiter.used()}
    text = json.dumps(out)
    if config.UPSTOX_TOKEN and config.UPSTOX_TOKEN in text:  # belt and braces: never leak the token
        raise providers.DataError("The check hid its answer because it contained a secret.")
    return out


@app.get("/api/strategies")
def saved():
    return db.list_strategies()


@app.post("/api/strategies")
def save(r: SavedReq):
    db.save_strategy(r.name, r.model_dump(exclude={"name"}))
    return {"ok": True}


@app.delete("/api/strategies/{name:path}")
def remove(name: str):
    db.delete_strategy(name)
    return {"ok": True}


# --- Connect live data (local app only; the public demo refuses all of this in guard()) --------------------
_switch_lock = threading.Lock()


def switch_data_source() -> None:
    """Use whatever token is active now, without a restart: new provider, live feed restarted."""
    with _switch_lock:
        f = feed.current()
        if f:
            f.stop()
            feed.set_current(None)
        credentials.apply()
        providers._cache.clear()
        start_feed()


class ConnectReq(BaseModel):
    token: str = Field(max_length=5000)


@app.get("/api/connection")
def connection():
    return credentials.describe()


@app.post("/api/connection")
def connect(r: ConnectReq):
    token = r.token.strip()
    problem = credentials.format_problem(token)
    if problem:
        return _refuse(problem, 400)
    try:
        price = providers.UpstoxProvider(token, tries=2).check_token()
    except providers.DataError as e:
        msg = str(e).replace(token, "***")
        if msg == providers.TOKEN_HELP:
            msg = ("Upstox did not accept this token. Check that you copied all of it with the copy icon, and that it "
                   "is your newest Analytics Token (a new one replaces the old one). Nothing was saved.")
        else:
            msg += " Nothing was saved."
        return _refuse(msg, 400 if "token" in msg.lower() else 502)
    credentials.save(token)
    switch_data_source()
    return {**credentials.describe(), "message": f"Connected. Upstox answered with the Nifty 50 at {price:,.2f}. "
            "TradeLab now uses real NSE prices. Your token is saved only on this computer, in a file only you can read."}


@app.delete("/api/connection")
def disconnect():
    removed = credentials.delete()
    switch_data_source()
    d = credentials.describe()
    if d["source"] == "env":
        msg = ("Removed the token saved in TradeLab. TradeLab still uses the token in your .env file: delete "
               "UPSTOX_ANALYTICS_TOKEN there and restart to stop using live data.")
    elif removed:
        msg = "Disconnected. The token was deleted from this computer. TradeLab is back on demo prices."
    else:
        msg = "There was no saved token. TradeLab is on demo prices."
    return {**d, "message": msg}


@app.get("/healthz", include_in_schema=False)
def healthz():
    """For a host's health check: cheap, and outside /api so it never counts against a visitor's limits."""
    return {"ok": True}


DIST = config.ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
