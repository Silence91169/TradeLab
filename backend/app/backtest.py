"""Event-driven backtest.

Rules that keep results honest:
* a signal on bar i is filled at the OPEN of bar i+1
* if stop and target are both inside one bar, the stop is assumed to fill first
* a gap through the stop fills at the open, not at the stop price
* slippage and charges are applied to every trade
"""
import itertools
import math
from datetime import time

import numpy as np
import pandas as pd

from . import strategies
from .charges import charges

DEFAULTS = {"capital": 100000.0, "risk_pct": 1.0, "leverage": 1.0, "stop_pct": 0.7, "target_pct": 1.4,
            "slippage_bps": 2.0, "product": "intraday", "allow_short": False,
            "last_entry": "15:00", "square_off": "15:15"}


MAXIMUMS = {"capital": 1e10, "leverage": 5, "target_pct": 1000, "slippage_bps": 1000}
NAMES = {"capital": "Capital", "risk_pct": "Risk per trade %", "leverage": "Leverage",
         "stop_pct": "Stop loss %", "target_pct": "Target %", "slippage_bps": "Slippage"}


def number(value, name: str) -> float:
    """A finite number, or a ValueError that tells the user what to type."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if not math.isfinite(out):
        raise ValueError(f"{name} must be a normal number")
    return out


def settings(overrides: dict | None) -> dict:
    if overrides is not None and not isinstance(overrides, dict):
        raise ValueError("settings must be an object")
    s = {**DEFAULTS, **{k: v for k, v in (overrides or {}).items() if k in DEFAULTS and v is not None}}
    for k, name in NAMES.items():
        s[k] = number(s[k], name)
    if s["product"] not in ("intraday", "delivery"):
        raise ValueError("product must be intraday or delivery")
    if not isinstance(s["allow_short"], bool):
        raise ValueError("allow_short must be true or false")
    for k in ("last_entry", "square_off"):
        try:
            time.fromisoformat(s[k])
        except (TypeError, ValueError):
            raise ValueError(f"{k} must be a time like 15:00") from None
    if s["capital"] <= 0 or s["stop_pct"] <= 0 or s["risk_pct"] <= 0 or s["leverage"] <= 0:
        raise ValueError("Capital, risk per trade, stop loss and leverage must be more than 0")
    if s["target_pct"] < 0 or s["slippage_bps"] < 0:
        raise ValueError("Target and slippage cannot be negative")
    if s["stop_pct"] >= 100 or s["risk_pct"] > 100:
        raise ValueError("Stop loss % must be below 100 and risk per trade % at most 100")
    for k, top in MAXIMUMS.items():
        if s[k] > top:
            raise ValueError(f"{NAMES[k]} must be {top:,.0f} or less")
    if s["product"] == "delivery":
        s["allow_short"], s["leverage"] = False, 1.0
    return s


def position_size(equity: float, price: float, s: dict) -> int:
    """Risk a fixed % of equity to the stop, capped by buying power."""
    by_risk = equity * s["risk_pct"] / 100 / (price * s["stop_pct"] / 100)
    by_cash = equity * s["leverage"] / price
    return max(0, int(min(by_risk, by_cash)))


def run(df: pd.DataFrame, strategy: str, params=None, custom=None, overrides=None, filters=None) -> dict:
    s = settings(overrides)
    if len(df) < 30:
        raise ValueError(f"Only {len(df)} candles in this period, but a test needs at least 30. "
                         "Choose more days or a smaller candle size.")
    sigs = strategies.signals(df, strategy, params, custom, filters)
    return simulate(df, sigs, s)


def simulate(df: pd.DataFrame, sigs, s: dict) -> dict:
    """Trade the four signal arrays on these candles. `s` must come from settings().

    Signals may be computed once on a longer history and sliced: they never use later candles.
    """
    le, lx, se, sx = sigs
    intraday = s["product"] == "intraday"
    daily = df.ts.diff().median() >= pd.Timedelta(hours=20)
    use_clock = intraday and not daily
    if intraday and daily:
        raise ValueError("Daily candles need the Delivery product, because intraday trades close the same day")
    last_entry, square_off = (time.fromisoformat(s[k]) for k in ("last_entry", "square_off"))
    slip = s["slippage_bps"] / 10000
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    ts = list(df.ts)
    days = [t.date() for t in ts]
    equity, pos, trades, curve = float(s["capital"]), None, [], []
    too_small = 0  # entries skipped because not even 1 share fits the risk / cash limits

    def close_at(i, price, reason):
        nonlocal equity, pos
        d = pos["dir"]
        fill = price * (1 - d * slip)
        buy, sell = (pos["entry"], fill) if d == 1 else (fill, pos["entry"])
        cost = charges(buy * pos["qty"], sell * pos["qty"], s["product"])
        pnl = (sell - buy) * pos["qty"] - cost
        equity += pnl
        trades.append({"side": "LONG" if d == 1 else "SHORT", "qty": pos["qty"],
                       "entry_time": pos["time"], "entry": round(pos["entry"], 2),
                       "exit_time": ts[i].isoformat(), "exit": round(fill, 2),
                       "charges": cost, "pnl": round(pnl, 2), "reason": reason})
        pos = None

    for i in range(len(df)):
        new_day = i == 0 or days[i] != days[i - 1]
        # 1. act on the previous bar's signal at this bar's open
        if i > 0 and not (use_clock and new_day):
            if pos and ((pos["dir"] == 1 and lx[i - 1]) or (pos["dir"] == -1 and sx[i - 1])):
                close_at(i, o[i], "signal")
            can_enter = not use_clock or ts[i].time() < min(last_entry, square_off)
            want = 1 if le[i - 1] else (-1 if se[i - 1] and s["allow_short"] else 0)
            if pos is None and want and can_enter:
                fill = o[i] * (1 + want * slip)
                qty = position_size(equity, fill, s)
                too_small += not qty
                if qty:
                    pos = {"dir": want, "qty": qty, "entry": fill, "time": ts[i].isoformat(),
                           "stop": fill * (1 - want * s["stop_pct"] / 100),
                           "target": fill * (1 + want * s["target_pct"] / 100) if s["target_pct"] else None}
        # 2. stops and targets inside this bar
        if pos:
            d, stop, target = pos["dir"], pos["stop"], pos["target"]
            if (d == 1 and l[i] <= stop) or (d == -1 and h[i] >= stop):
                close_at(i, min(o[i], stop) if d == 1 else max(o[i], stop), "stop")
            elif target and ((d == 1 and h[i] >= target) or (d == -1 and l[i] <= target)):
                close_at(i, max(o[i], target) if d == 1 else min(o[i], target), "target")
        # 3. forced exits
        if pos:
            last_of_day = i == len(df) - 1 or days[i + 1] != days[i]
            if use_clock and (ts[i].time() >= square_off or last_of_day):
                close_at(i, o[i] if ts[i].time() >= square_off else c[i], "square-off")
            elif i == len(df) - 1:
                close_at(i, c[i], "end of data")
        mtm = (c[i] - pos["entry"]) * pos["dir"] * pos["qty"] if pos else 0.0
        curve.append(equity + mtm)

    m = metrics(trades, curve, days, s, c[0], c[-1])
    m["entries_too_small"] = too_small
    return {"metrics": m, "trades": trades,
            "equity": [{"ts": t.isoformat(), "value": round(v, 2)} for t, v in zip(ts, curve)],
            "settings": s}


def metrics(trades, curve, days, s, first_close, last_close) -> dict:
    capital = s["capital"]
    pnl = np.array([t["pnl"] for t in trades])
    curve = np.array(curve)
    peak = np.maximum.accumulate(np.maximum(curve, capital))
    daily = pd.Series(curve).groupby(pd.Series(days)).last()
    returns = daily.pct_change()
    returns.iloc[0] = daily.iloc[0] / capital - 1
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    std = returns.std()
    return {
        "net_pnl": round(float(pnl.sum()), 2),
        "return_pct": round(float(pnl.sum()) / capital * 100, 2),
        "buy_hold_pct": round((last_close / first_close - 1) * 100, 2),
        "trades": len(trades),
        "win_rate": round(len(wins) / len(pnl) * 100, 1) if len(pnl) else 0.0,
        "profit_factor": round(float(wins.sum() / -losses.sum()), 2) if losses.sum() < 0 else None,
        "expectancy": round(float(pnl.mean()), 2) if len(pnl) else 0.0,
        "max_drawdown_pct": round(float(((peak - curve) / peak).max()) * 100, 2),
        "sharpe": round(float(returns.mean() / std * np.sqrt(252)), 2) if len(daily) >= 20 and std > 0 else None,
        "total_charges": round(float(sum(t["charges"] for t in trades)), 2),
        "trading_days": len(daily),
    }


def optimize(df, strategy: str, grid: dict, overrides=None, filters=None) -> dict:
    """Pick parameters on the first 70% of data, then show how they did on the unseen 30%."""
    if strategy not in strategies.REGISTRY:
        raise ValueError("The parameter test works only with the built-in strategies, not custom rules")
    names = list(grid)
    allowed = strategies.REGISTRY[strategy][2]
    for n in names:
        if n not in allowed:
            raise ValueError(f"'{n}' is not a setting of this strategy. Use: {', '.join(allowed)}")
        if not grid[n]:
            raise ValueError(f"Give at least one value for {n}")
    combos = list(itertools.product(*(grid[n] for n in names)))
    if not names or len(combos) > 100:
        raise ValueError("Give a grid with 1 to 100 combinations")
    days = sorted(df.ts.dt.date.unique())
    if len(days) < 10:
        raise ValueError("Need at least 10 trading days to optimise")
    cut = days[int(len(days) * 0.7)]
    train, test = df[df.ts.dt.date < cut].reset_index(drop=True), df[df.ts.dt.date >= cut].reset_index(drop=True)
    rows, skipped = [], 0
    defaults = strategies.REGISTRY[strategy][2]
    for combo in combos:
        params = dict(zip(names, combo))
        try:
            strategies.check(strategy, {**defaults, **{k: type(defaults[k])(v) for k, v in params.items()}})
        except ValueError:
            skipped += 1  # e.g. fast average longer than slow
            continue
        a = run(train, strategy, params, overrides=overrides, filters=filters)["metrics"]
        b = run(test, strategy, params, overrides=overrides, filters=filters)["metrics"]
        rows.append({"params": params, "train_return": a["return_pct"], "train_trades": a["trades"],
                     "test_return": b["return_pct"], "test_trades": b["trades"],
                     "test_drawdown": b["max_drawdown_pct"]})
    if not rows:
        raise ValueError("None of these combinations make sense (for example fast must be below slow)")
    rows.sort(key=lambda r: r["train_return"], reverse=True)
    return {"rows": rows[:20], "skipped": skipped, "train_days": int(len(days) * 0.7), "test_days": len(days) - int(len(days) * 0.7)}
