"""Paper trading only. Nothing here can place a real order."""
from . import db, market
from .charges import charges


def open_trade(symbol, side, qty, price, stop=None, target=None, product="intraday",
               source="manual", note="") -> int:
    if side not in ("LONG", "SHORT") or qty <= 0 or price <= 0:
        raise ValueError("side must be LONG or SHORT, qty and price positive")
    if product not in ("intraday", "delivery") or (product == "delivery" and side == "SHORT"):
        raise ValueError("Invalid product for this side")
    d = 1 if side == "LONG" else -1
    if stop and (price - stop) * d <= 0:
        raise ValueError("Stop is on the wrong side of the entry price")
    if target and (target - price) * d <= 0:
        raise ValueError("Target is on the wrong side of the entry price")
    with db.connect() as con:
        return con.execute(
            "INSERT INTO trades(symbol,side,qty,product,entry,stop,target,entry_ts,source,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (symbol, side, qty, product, price, stop, target, market.now().isoformat(), source, note)).lastrowid


def _pnl(t, price):
    long = t["side"] == "LONG"
    buy, sell = (t["entry"], price) if long else (price, t["entry"])
    cost = charges(buy * t["qty"], sell * t["qty"], t["product"])
    return cost, round((sell - buy) * t["qty"] - cost, 2)


def close_trade(trade_id: int, price: float) -> dict:
    with db.connect() as con:
        t = con.execute("SELECT * FROM trades WHERE id=? AND exit IS NULL", (trade_id,)).fetchone()
        if not t:
            raise ValueError("No open trade with that id")
        cost, pnl = _pnl(t, price)
        con.execute("UPDATE trades SET exit=?, exit_ts=?, charges=?, pnl=? WHERE id=?",
                    (price, market.now().isoformat(), cost, pnl, trade_id))
    return {"id": trade_id, "pnl": pnl, "charges": cost}


def book(quotes_fn) -> dict:
    """Open trades marked to market, closed trades, and today's totals."""
    with db.connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM trades ORDER BY id DESC")]
    open_rows = [r for r in rows if r["exit"] is None]
    prices = quotes_fn(sorted({r["symbol"] for r in open_rows})) if open_rows else {}
    for r in open_rows:
        price = prices.get(r["symbol"], {}).get("price")
        r["ltp"], r["alert"] = price, None
        if price is None:
            continue
        r["pnl"] = _pnl(r, price)[1]
        d = 1 if r["side"] == "LONG" else -1
        if r["stop"] and (price - r["stop"]) * d <= 0:
            r["alert"] = "STOP HIT"
        elif r["target"] and (price - r["target"]) * d >= 0:
            r["alert"] = "TARGET HIT"
        elif r["product"] == "intraday" and (market.now().strftime("%H:%M") >= "15:15"
                                             or r["entry_ts"][:10] < market.now().date().isoformat()):
            r["alert"] = "SQUARE OFF"
    closed = [r for r in rows if r["exit"] is not None]
    today = market.now().date().isoformat()
    return {"open": open_rows, "closed": closed,
            "realised": round(sum(r["pnl"] for r in closed), 2),
            "today": round(sum(r["pnl"] for r in closed if r["exit_ts"].startswith(today)), 2),
            "unrealised": round(sum(r.get("pnl") or 0 for r in open_rows), 2)}
