"""Paper trading only. Nothing here can place a real order."""
from datetime import datetime

from . import db, market
from .charges import charges

RULES = {"daily_loss_limit": 0.0, "max_trades": 0}  # 0 = off


def rules() -> dict:
    return {**RULES, **(db.get_value("practice_rules", {}) or {})}


def set_rules(daily_loss_limit: float, max_trades: int) -> dict:
    if daily_loss_limit < 0 or daily_loss_limit > 1e10:
        raise ValueError("Daily loss limit must be 0 (off) or a positive amount of rupees")
    if max_trades < 0 or max_trades > 1000:
        raise ValueError("Maximum trades per day must be 0 (off) to 1000")
    db.set_value("practice_rules", {"daily_loss_limit": float(daily_loss_limit), "max_trades": int(max_trades)})
    return rules()


def today_state(quotes_fn=None) -> dict:
    """Trades opened today and money made or lost today (closed today plus open trades now)."""
    today = market.now().date().isoformat()
    with db.connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM trades")]
    opened = sum(1 for r in rows if r["entry_ts"][:10] == today)
    closed = sum(r["pnl"] for r in rows if r["exit"] is not None and (r["exit_ts"] or "")[:10] == today)
    open_rows = [r for r in rows if r["exit"] is None]
    unreal = 0.0
    if open_rows and quotes_fn:
        prices = quotes_fn(sorted({r["symbol"] for r in open_rows}))
        for r in open_rows:
            price = prices.get(r["symbol"], {}).get("price")
            if price is not None:
                unreal += _pnl(r, price)[1]
    return {"opened": opened, "pnl": round(closed + unreal, 2)}


def check_rules(state: dict) -> None:
    """Refuse a new trade when today's practice limits are used up."""
    r = rules()
    if r["max_trades"] and state["opened"] >= r["max_trades"]:
        raise ValueError(f"You set a limit of {r['max_trades']} trades a day and have used them all. "
                         "Stopping is part of the practice: try again tomorrow, or change the limit.")
    if r["daily_loss_limit"] and state["pnl"] <= -r["daily_loss_limit"]:
        raise ValueError(f"You are down ₹{-state['pnl']:,.2f} today, past your daily loss limit of "
                         f"₹{r['daily_loss_limit']:,.2f}. Stop for today: this is how real traders protect their money.")


def warnings(state: dict, open_rows: list) -> list[str]:
    out, r = [], rules()
    if r["max_trades"]:
        left = r["max_trades"] - state["opened"]
        if left <= 0:
            out.append(f"You have used all {r['max_trades']} trades for today.")
        elif left <= max(1, r["max_trades"] // 4):
            out.append(f"Only {left} of your {r['max_trades']} trades left today.")
    if r["daily_loss_limit"] and state["pnl"] < 0:
        used = -state["pnl"] / r["daily_loss_limit"]
        if used >= 1:
            out.append(f"You are past your daily loss limit (down ₹{-state['pnl']:,.2f}). No new trades today.")
        elif used >= 0.75:
            out.append(f"You are down ₹{-state['pnl']:,.2f}, close to your daily loss limit of ₹{r['daily_loss_limit']:,.2f}.")
    if not market.is_open():
        out.append("The market is closed, so prices are old. Trades now use the last price.")
    no_stop = [t["symbol"] for t in open_rows if not t["stop"]]
    if no_stop:
        out.append(f"{len(no_stop)} open trade{'s have' if len(no_stop) > 1 else ' has'} no stop loss "
                   f"({', '.join(sorted(set(no_stop))[:3])}). A stop keeps one bad trade from hurting a lot.")
    return out


def position_size(capital: float, risk_pct: float, entry: float, stop: float, leverage: float = 1.0) -> dict:
    """How many shares to buy so that hitting the stop loses about risk_pct of capital."""
    for name, v in (("Capital", capital), ("Risk %", risk_pct), ("Entry price", entry), ("Stop price", stop),
                    ("Leverage", leverage)):
        if not v or v <= 0:
            raise ValueError(f"{name} must be more than 0")
    if risk_pct > 100:
        raise ValueError("Risk % must be 100 or less")
    if leverage > 5:
        raise ValueError("Leverage must be 5 or less")
    if stop == entry:
        raise ValueError("The stop price must differ from the entry price")
    per_share = abs(entry - stop)
    budget = capital * risk_pct / 100
    by_risk, by_cash = int(budget // per_share), int(capital * leverage // entry)
    qty = max(0, min(by_risk, by_cash))
    return {"qty": qty, "side": "LONG" if stop < entry else "SHORT", "per_share_risk": round(per_share, 2),
            "risk_budget": round(budget, 2), "risk_amount": round(qty * per_share, 2), "cost": round(qty * entry, 2),
            "limited_by": "cash" if by_cash < by_risk else "risk",
            "note": ("Not even 1 share fits: the stop is too far away for this risk." if qty == 0 else
                     "Limited by the money you have." if by_cash < by_risk else
                     f"If the stop is hit you lose about ₹{qty * per_share:,.2f} plus charges.")}


def insights(min_trades: int = 10) -> dict:
    """Closed practice trades grouped by strategy, time of day and weekday."""
    with db.connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM trades WHERE exit IS NOT NULL")]
    def group(key):
        out = {}
        for r in rows:
            g = out.setdefault(key(r), {"trades": 0, "wins": 0, "pnl": 0.0})
            g["trades"] += 1
            g["wins"] += r["pnl"] > 0
            g["pnl"] = round(g["pnl"] + r["pnl"], 2)
        return [{"group": k, **v, "win_rate": round(v["wins"] / v["trades"] * 100, 1)} for k, v in out.items()]
    when = lambda r: datetime.fromisoformat(r["entry_ts"])  # noqa: E731
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    by_strategy = sorted(group(lambda r: r["source"] or "manual"), key=lambda g: g["pnl"])
    by_hour = sorted(group(lambda r: f"{when(r).hour:02d}:00–{when(r).hour + 1:02d}:00"), key=lambda g: g["group"])
    by_day = sorted(group(lambda r: days[when(r).weekday()]), key=lambda g: days.index(g["group"]))
    notes = []
    if len(rows) < min_trades:
        notes.append(f"You have {len(rows)} closed practice trade{'s' if len(rows) != 1 else ''}. "
                     f"Patterns mean little until you have at least {min_trades}.")
    else:
        for name, groups in (("strategy", by_strategy), ("time of day", by_hour), ("weekday", by_day)):
            worst = min(groups, key=lambda g: g["pnl"])
            if worst["pnl"] < 0 and len(groups) > 1:
                notes.append(f"By {name}: most of your losses came from {worst['group']} "
                             f"({worst['trades']} trades, ₹{worst['pnl']:,.2f}).")
    return {"trades": len(rows), "by_strategy": by_strategy, "by_hour": by_hour, "by_weekday": by_day, "notes": notes}


def open_trade(symbol, side, qty, price, stop=None, target=None, product="intraday",
               source="manual", note="") -> int:
    if side not in ("LONG", "SHORT"):
        raise ValueError("Direction must be LONG (buy) or SHORT (sell short)")
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        raise ValueError("Quantity must be a whole number of shares, 1 or more")
    if qty > 1_000_000:
        raise ValueError("Quantity must be 1,000,000 shares or less")
    if not price or price <= 0:
        raise ValueError("No valid current price for this stock")
    if product not in ("intraday", "delivery"):
        raise ValueError("Product must be intraday or delivery")
    if product == "delivery" and side == "SHORT":
        raise ValueError("You cannot sell short with delivery. Choose intraday or buy instead.")
    d = 1 if side == "LONG" else -1
    word = "below" if d == 1 else "above"
    if stop is not None and (stop <= 0 or (price - stop) * d <= 0):
        raise ValueError(f"Stop loss must be a price {word} the current price ({price}). Leave it empty for none.")
    if target is not None and (target <= 0 or (target - price) * d <= 0):
        other = "above" if d == 1 else "below"
        raise ValueError(f"Target must be a price {other} the current price ({price}). Leave it empty for none.")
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
    for r in open_rows:
        if r["alert"]:
            from . import notify  # optional Telegram alert, off by default
            notify.once(f"paper|{r['id']}|{r['alert']}",
                        f"TradeLab practice: {r['alert']} for your pretend {r['side'].lower()} of {r['qty']} {r['symbol']} "
                        f"(now {r['ltp']}). Nothing was traded.")
    opened_today = sum(1 for r in rows if r["entry_ts"][:10] == today)
    closed_today = sum(r["pnl"] for r in closed if r["exit_ts"].startswith(today))
    state = {"opened": opened_today, "pnl": round(closed_today + sum(r.get("pnl") or 0 for r in open_rows), 2)}
    return {"open": open_rows, "closed": closed, "rules": rules(), "opened_today": opened_today,
            "today_total": state["pnl"], "warnings": warnings(state, open_rows),
            "realised": round(sum(r["pnl"] for r in closed), 2),
            "today": round(sum(r["pnl"] for r in closed if r["exit_ts"].startswith(today)), 2),
            "unrealised": round(sum(r.get("pnl") or 0 for r in open_rows), 2)}
