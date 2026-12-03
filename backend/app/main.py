from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import backtest, config, db, indicators, market, paper, providers, signals, strategies

app = FastAPI(title="TradeLab")
# Local app with no login: only answer requests addressed to this machine.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.exception_handler(providers.DataError)
def data_error(_: Request, e: providers.DataError):
    return JSONResponse({"detail": str(e)}, status_code=502)


@app.exception_handler(ValueError)
def bad_request(_: Request, e: ValueError):
    return JSONResponse({"detail": str(e)}, status_code=400)


class Spec(BaseModel):
    strategy: str = "ema_cross"
    params: dict = {}
    custom: dict | None = None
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
    source: str = "manual"
    note: str = ""


class CsvReq(BaseModel):
    symbol: str
    interval: str
    text: str = Field(max_length=20_000_000)


class SavedReq(Spec):
    name: str = Field(min_length=1, max_length=60)


def load(symbol: str, interval: str, days: int):
    if interval not in market.INTERVALS:
        raise ValueError(f"interval must be one of {list(market.INTERVALS)}")
    return providers.get_provider().candles(symbol.upper().strip(), interval, days)


def live_quotes(symbols):
    return providers.get_provider().quotes(symbols)


@app.get("/api/status")
def status():
    return {"provider": config.PROVIDER, "real_data": config.PROVIDER == "upstox",
            "market_open": market.is_open(), "time": market.now().isoformat()}


@app.get("/api/meta")
def meta():
    return {"strategies": [{"id": k, "label": v[0], "params": v[2]} for k, v in strategies.REGISTRY.items()],
            "operands": strategies.OPERANDS, "operators": strategies.OPERATORS,
            "intervals": list(market.INTERVALS), "watchlist": providers.WATCHLIST,
            "defaults": backtest.DEFAULTS}


@app.get("/api/candles")
def candles(symbol: str, interval: str = "5m", days: int = 5):
    df = load(symbol, interval, min(max(days, 2), 750))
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


@app.get("/api/quotes")
def quotes(symbols: str):
    return live_quotes([s.strip().upper() for s in symbols.split(",") if s.strip()][:30])


@app.post("/api/backtest")
def run_backtest(r: BacktestReq):
    return backtest.run(load(r.symbol, r.interval, r.days), r.strategy, r.params, r.custom, r.settings)


@app.post("/api/optimize")
def run_optimize(r: OptimizeReq):
    return backtest.optimize(load(r.symbol, r.interval, r.days), r.strategy, r.grid, r.settings)


@app.post("/api/scan")
def scan(r: ScanReq):
    out = []
    for symbol in r.symbols:
        try:
            df = load(symbol, r.interval, 400 if r.interval == "1d" else 10)
            res = signals.evaluate(df, r.interval, r.strategy, r.params, r.custom, r.settings)
        except providers.DataError as e:
            res = {"action": "ERROR", "reason": str(e)}
        out.append({"symbol": symbol.upper(), **res})
    return out


@app.get("/api/paper")
def paper_book():
    return paper.book(live_quotes)


@app.post("/api/paper")
def paper_open(r: TradeReq):
    symbol = r.symbol.upper().strip()
    quote = live_quotes([symbol]).get(symbol)
    if not quote:
        raise providers.DataError(f"No price for {symbol}")
    trade_id = paper.open_trade(symbol, r.side, r.qty, quote["price"], r.stop, r.target,
                                r.product, r.source, r.note)
    return {"id": trade_id, "entry": quote["price"]}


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
    return {"rows": providers.import_csv(r.symbol.upper().strip(), r.interval, r.text)}


@app.get("/api/strategies")
def saved():
    return db.list_strategies()


@app.post("/api/strategies")
def save(r: SavedReq):
    db.save_strategy(r.name, r.model_dump(exclude={"name"}))
    return {"ok": True}


@app.delete("/api/strategies/{name}")
def remove(name: str):
    db.delete_strategy(name)
    return {"ok": True}


DIST = config.ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
