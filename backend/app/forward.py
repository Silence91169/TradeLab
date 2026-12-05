"""Live scoreboard: presets trade pretend money on live candles from the moment they are started (forward test).

Honesty rules:
* Only finished candles. A signal on candle i fills at the OPEN of candle i+1, with slippage and charges, exactly
  like backtest.simulate (tests/test_forward.py runs both on the same candles and gets the same trades).
* No back-filling: a preset can only enter on a signal from a candle that finished after it was started AND that
  TradeLab saw within a short time of it finishing. Candles seen late (the app was off, the computer slept, the data
  came late) can close a trade (a stop or target would have been waiting at the broker) but never open one.
* Every gap while the app was off during market hours is recorded and shown.
* Everything is saved in SQLite after every step, so a restart loses nothing.
* A result is "too early to judge" until it has MIN_DAYS market days AND MIN_TRADES trades.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import threading
import zlib
from datetime import datetime, time, timedelta

import numpy as np
import pandas as pd

from . import backtest, config, db, library, market, signals, strategies
from .charges import charges

log = logging.getLogger("tradelab")

MAX_SYMBOLS = 10
MIN_DAYS, MIN_TRADES = 20, 100
RANDOM = "random_entries"       # the coin-flip comparison, run like a preset
RANDOM_ENTRY, RANDOM_EXIT = 0.02, 1 / 12
INTERVALS = ("1m", "5m", "15m")
LATE_AFTER = 90                 # seconds after a candle ends; seen later than this = late (no new entries)

def connect():
    return db.connect()


# --- which presets -------------------------------------------------------------------------------

def presets_for(interval: str) -> list:
    """Presets that can trade intraday on this candle size."""
    from . import finder
    return [p for p in library.PRESETS if finder.suitable(p, interval)]


_PRESETS = {p.id: p for p in library.PRESETS}


def preset_name(pid: str) -> str:
    if pid == RANDOM:
        return "Random entries (coin flip)"
    p = _PRESETS.get(pid)
    return p.name if p else pid


def _preset(pid: str):
    return _PRESETS.get(pid)


def random_signals(df: pd.DataFrame, symbol: str):
    """Coin flips fixed by stock and candle time, so a restart gives the same flips and nothing looks ahead."""
    def flip(tag, rate):
        return np.array([zlib.crc32(f"{tag}|{symbol}|{t.isoformat()}".encode()) / 2 ** 32 < rate for t in df.ts])
    n = len(df)
    return [flip("in", RANDOM_ENTRY), flip("out", RANDOM_EXIT), np.zeros(n, bool), np.zeros(n, bool)]


def signals_for(pid: str, df: pd.DataFrame, symbol: str):
    if pid == RANDOM:
        return random_signals(df, symbol)
    p = _preset(pid)
    return strategies.signals(df, p.idea, p.params, None, list(p.filters))


def candles_needed(pids, interval: str) -> int:
    most = 30
    for pid in pids:
        p = _preset(pid)
        if p:
            idea = strategies.IDEA[p.idea]
            most = max(most, idea.needs(strategies.resolve(p.idea, p.params)))
    per_day = 375 // market.INTERVALS[interval]
    return min(60, 2 + -(-most * 2 // per_day))   # trading days of history to load (twice the warm-up)


# --- one bar, exactly like backtest.simulate -----------------------------------------------------

def new_state(capital: float) -> dict:
    return {"equity": capital, "pos": None, "last_ts": None, "prev_sig": None, "prev_ok": False, "days": []}


def step_bar(st: dict, bar: dict, s: dict, interval: str, entries_ok: bool = True) -> list[dict]:
    """Process one finished candle for one runner. `st["prev_sig"]` is the signal of the candle before it.
    Returns the trades closed on this candle. Mirrors backtest.simulate bar by bar."""
    out = []
    ts = bar["ts"]
    slip = s["slippage_bps"] / 10000
    last_entry, square_off = time.fromisoformat(s["last_entry"]), time.fromisoformat(s["square_off"])
    prev_day = st["last_ts"][:10] if st["last_ts"] else None
    new_day = prev_day != ts.date().isoformat()

    def close_at(price, reason):
        pos = st["pos"]
        d = pos["dir"]
        fill = price * (1 - d * slip)
        buy, sell = (pos["entry"], fill) if d == 1 else (fill, pos["entry"])
        cost = charges(buy * pos["qty"], sell * pos["qty"], s["product"])
        pnl = (sell - buy) * pos["qty"] - cost
        st["equity"] += pnl
        out.append({"side": "LONG" if d == 1 else "SHORT", "qty": pos["qty"], "entry_time": pos["time"],
                    "entry": round(pos["entry"], 2), "exit_time": ts.isoformat(), "exit": round(fill, 2),
                    "charges": cost, "pnl": round(pnl, 2), "reason": reason})
        st["pos"] = None

    sig = st["prev_sig"]
    if sig is not None and not new_day:
        le, lx, se, sx = sig
        pos = st["pos"]
        if pos and ((pos["dir"] == 1 and lx) or (pos["dir"] == -1 and sx)):
            close_at(bar["open"], "signal")
        can_enter = ts.time() < min(last_entry, square_off) and entries_ok and st["prev_ok"]
        want = 1 if le else (-1 if se and s["allow_short"] else 0)
        if st["pos"] is None and want and can_enter:
            fill = bar["open"] * (1 + want * slip)
            qty = backtest.position_size(st["equity"], fill, s)
            if qty:
                st["pos"] = {"dir": want, "qty": qty, "entry": fill, "time": ts.isoformat(),
                             "stop": fill * (1 - want * s["stop_pct"] / 100),
                             "target": fill * (1 + want * s["target_pct"] / 100) if s["target_pct"] else None}
    pos = st["pos"]
    if pos:
        d, stop, target = pos["dir"], pos["stop"], pos["target"]
        if (d == 1 and bar["low"] <= stop) or (d == -1 and bar["high"] >= stop):
            close_at(min(bar["open"], stop) if d == 1 else max(bar["open"], stop), "stop")
        elif target and ((d == 1 and bar["high"] >= target) or (d == -1 and bar["low"] <= target)):
            close_at(max(bar["open"], target) if d == 1 else min(bar["open"], target), "target")
    if st["pos"]:
        hours = market.session(ts.date()) or (market.OPEN, market.CLOSE)
        end = ts + timedelta(minutes=market.INTERVALS[interval])
        last_of_day = end.time() >= hours[1] or end.date() != ts.date()
        if ts.time() >= square_off or last_of_day:
            close_at(bar["open"] if ts.time() >= square_off else bar["close"], "square-off")
    st["last_ts"] = ts.isoformat()
    day = ts.date().isoformat()
    if day not in st["days"]:
        st["days"].append(day)
    return out


def open_value(st: dict, price: float, s: dict) -> float:
    """Money made or lost on the open trade at this price, after the charges it would cost to close."""
    pos = st["pos"]
    if not pos:
        return 0.0
    d = pos["dir"]
    buy, sell = (pos["entry"], price) if d == 1 else (price, pos["entry"])
    return (sell - buy) * pos["qty"] - charges(buy * pos["qty"], sell * pos["qty"], s["product"])


# --- the scoreboard ------------------------------------------------------------------------------

def settings() -> dict:
    return db.get_value("fw_settings") or {}


class Scoreboard:
    """`load(symbol, interval, days)` gives candles (the app's normal data path, checked for quality)."""

    def __init__(self, load, clock=None):
        self.load, self.clock = load, clock or market.now
        self.lock = threading.Lock()
        self.errors: dict[str, str] = {}
        self.last_step: str | None = None
        self.online_since = self.clock()
        self._thread = None
        self._running = False

    # -- setup
    def configure(self, symbols: list[str], presets: list[str] | None, interval: str = "5m",
                  overrides: dict | None = None) -> dict:
        if interval not in INTERVALS:
            raise ValueError(f"The scoreboard uses 1, 5 or 15 minute candles, not {interval}")
        symbols = list(dict.fromkeys(symbols))
        if not 1 <= len(symbols) <= MAX_SYMBOLS:
            raise ValueError(f"Pick 1 to {MAX_SYMBOLS} stocks to follow")
        ok = {p.id for p in presets_for(interval)}
        chosen = list(dict.fromkeys(presets)) if presets else sorted(ok)
        bad = [p for p in chosen if p not in ok]
        if bad:
            raise ValueError(f"These cannot trade on {interval} candles: {', '.join(b[:60] for b in bad[:5])}")
        if not chosen:
            raise ValueError("Pick at least one strategy")
        s = backtest.settings({**(overrides or {}), "product": "intraday"})
        old = settings()
        if old and (old.get("interval") != interval or old.get("settings") != s):
            raise ValueError("Candle size and settings are fixed once the scoreboard has started, so results stay "
                             "comparable. Reset the scoreboard to change them.")
        now = self.clock().isoformat()
        wanted = {(p, sym) for p in chosen + [RANDOM] for sym in symbols}
        with self.lock, connect() as con:
            have = {(r["preset"], r["symbol"]): r["active"] for r in con.execute("SELECT preset, symbol, active FROM fw_runners")}
            for key in wanted:
                if key not in have:
                    con.execute("INSERT INTO fw_runners VALUES(?,?,?,?,?)",
                                (*key, now, 1, json.dumps(new_state(s["capital"]))))
                elif not have[key]:
                    con.execute("UPDATE fw_runners SET active=1 WHERE preset=? AND symbol=?", key)
            for key, active in have.items():
                if active and key not in wanted:
                    con.execute("UPDATE fw_runners SET active=0 WHERE preset=? AND symbol=?", key)
        db.set_value("fw_settings", {"interval": interval, "settings": s, "symbols": symbols, "presets": chosen,
                                     "started": old.get("started") or now,
                                     "provider": old.get("provider") or config.PROVIDER})
        return self.view()

    def reset(self) -> None:
        with self.lock, connect() as con:
            for t in ("fw_runners", "fw_trades", "fw_equity", "fw_gaps", "fw_seen"):
                con.execute(f"DELETE FROM {t}")
        db.set_value("fw_settings", {})
        db.set_value("fw_heartbeat", None)

    # -- gaps
    def note_gap_on_start(self) -> None:
        """If the app was off during market hours since the last heartbeat, record that gap."""
        last = db.get_value("fw_heartbeat")
        now = self.clock()
        if last and settings():
            start = datetime.fromisoformat(last)
            if trading_minutes(start, now) > 1:
                self.add_gap(start, now, "TradeLab was not running")
        db.set_value("fw_heartbeat", now.isoformat())

    def add_gap(self, start: datetime, end: datetime, words: str) -> None:
        with connect() as con:
            con.execute("INSERT OR REPLACE INTO fw_gaps VALUES(?,?,?)", (start.isoformat(), end.isoformat(), words))

    def heartbeat(self) -> None:
        now = self.clock()
        last = db.get_value("fw_heartbeat")
        if last and settings():
            prev = datetime.fromisoformat(last)
            if (now - prev).total_seconds() > 180 and trading_minutes(prev, now) > 1:
                self.add_gap(prev, now, "TradeLab was paused (for example, the computer slept)")
        db.set_value("fw_heartbeat", now.isoformat())

    # -- the work
    def step(self) -> dict:
        """Process every newly finished candle for every active runner. Safe to call as often as you like."""
        cfg = settings()
        if not cfg:
            return {"processed": 0}
        with self.lock:
            return self._step(cfg)

    def _step(self, cfg) -> dict:
        now = self.clock()
        started_on = cfg.get("provider") or config.PROVIDER
        if started_on != config.PROVIDER:
            # never mix made-up and real prices in one result
            words = {"demo": "made-up demo prices", "upstox": "real Upstox prices", "csv": "imported CSV candles"}
            self.errors = {"All stocks": f"Paused: this scoreboard was started on {words.get(started_on, started_on)}, "
                                         f"but TradeLab now uses {words.get(config.PROVIDER, config.PROVIDER)}. "
                                         "Reset it to start again on the new prices."}
            return {"processed": 0}
        self.errors.pop("All stocks", None)
        interval, s = cfg["interval"], cfg["settings"]
        with connect() as con:
            runners = [dict(r) for r in con.execute("SELECT * FROM fw_runners WHERE active=1")]
        by_symbol: dict[str, list] = {}
        for r in runners:
            by_symbol.setdefault(r["symbol"], []).append(r)
        days = candles_needed([r["preset"] for r in runners], interval)
        processed = 0
        for symbol, rows in by_symbol.items():
            try:
                df = signals.closed_only(self.load(symbol, interval, days), interval, now)
                self.errors.pop(symbol, None)
            except Exception as e:  # noqa: BLE001 - one stock failing must not stop the others
                self.errors[symbol] = str(e)[:200]
                continue
            if df.empty:
                continue
            seen = self._seen(symbol, df, now, interval)
            for r in rows:
                processed += self._advance(r, df, seen, s, interval, symbol)
        self.last_step = now.isoformat()
        return {"processed": processed}

    def _seen(self, symbol, df, now, interval) -> dict:
        """When TradeLab first saw each finished candle (kept in SQLite)."""
        with connect() as con:
            known = {r["ts"]: r["seen"] for r in con.execute(
                "SELECT ts, seen FROM fw_seen WHERE symbol=? AND ts>=?", (symbol, df.ts.iloc[0].isoformat()))}
            new = [(symbol, t.isoformat(), now.isoformat()) for t in df.ts if t.isoformat() not in known]
            con.executemany("INSERT OR IGNORE INTO fw_seen VALUES(?,?,?)", new)
        known.update({t: n for _, t, n in new})
        return known

    def _advance(self, r, df, seen, s, interval, symbol) -> int:
        """Run one preset on one stock over the finished candles it has not processed yet."""
        st = json.loads(r["state"])
        started = datetime.fromisoformat(r["started"])
        step = timedelta(minutes=market.INTERVALS[interval])
        ends = [t.to_pydatetime() + step for t in df.ts]
        if st["last_ts"]:
            last = datetime.fromisoformat(st["last_ts"])
            todo = [i for i, t in enumerate(df.ts) if t.to_pydatetime() > last]
        else:
            todo = [i for i in range(len(df)) if ends[i] > started]   # candles before the start are warm-up only
        if not todo:
            return 0
        sigs = signals_for(r["preset"], df, symbol)
        if st["prev_sig"] is None and todo[0] > 0:
            st["prev_sig"], st["prev_ok"] = [bool(x[todo[0] - 1]) for x in sigs], False
        trades, curve = [], []
        for i in todo:
            row = df.iloc[i]
            bar = {"ts": row.ts.to_pydatetime(), "open": float(row.open), "high": float(row.high),
                   "low": float(row.low), "close": float(row.close)}
            trades += step_bar(st, bar, s, interval, entries_ok=True)
            first_seen = datetime.fromisoformat(seen.get(row.ts.isoformat(), ends[i].isoformat()))
            on_time = (first_seen - ends[i]).total_seconds() <= max(LATE_AFTER, step.total_seconds() / 2)
            st["prev_sig"] = [bool(x[i]) for x in sigs]
            st["prev_ok"] = on_time and ends[i] >= started
            curve.append((bar["ts"], st["equity"] - s["capital"] + open_value(st, bar["close"], s)))
        with connect() as con:
            con.executemany("INSERT INTO fw_trades(preset,symbol,side,qty,entry_time,entry,exit_time,exit,charges,pnl,reason) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            [(r["preset"], symbol, t["side"], t["qty"], t["entry_time"], t["entry"], t["exit_time"],
                              t["exit"], t["charges"], t["pnl"], t["reason"]) for t in trades])
            con.execute("UPDATE fw_runners SET state=? WHERE preset=? AND symbol=?",
                        (json.dumps(st), r["preset"], symbol))
            con.executemany("INSERT OR REPLACE INTO fw_equity VALUES(?,?,?)",
                            [(f"{r['preset']}|{symbol}", t.isoformat(), round(v, 2)) for t, v in curve])
        return len(todo)

    # -- what the app shows
    def view(self, top: int | None = None) -> dict:
        cfg = settings()
        if not cfg:
            return {"running": False, "rows": [], "comparisons": [], "gaps": [], "errors": {}, "settings": None,
                    "min_days": MIN_DAYS, "min_trades": MIN_TRADES}
        s = cfg["settings"]
        with connect() as con:
            runners = [dict(r) for r in con.execute("SELECT * FROM fw_runners WHERE active=1")]
            trades = [dict(r) for r in con.execute("SELECT * FROM fw_trades")]
            eq = [dict(r) for r in con.execute("SELECT * FROM fw_equity ORDER BY ts")]
            gaps = [dict(r) for r in con.execute("SELECT * FROM fw_gaps ORDER BY start")]
        n_sym = max(1, len(cfg["symbols"]))
        by_preset: dict[str, dict] = {}
        for r in runners:
            st = json.loads(r["state"])
            g = by_preset.setdefault(r["preset"], {"open_pnl": 0.0, "days": set(), "started": r["started"],
                                                    "open_trades": 0})
            g["days"].update(st["days"])
            g["started"] = min(g["started"], r["started"])
            if st["pos"]:
                g["open_trades"] += 1
        curves: dict[str, dict] = {}
        for e in eq:
            pid, sym = e["preset"].rsplit("|", 1)
            if pid in by_preset:
                curves.setdefault(pid, {}).setdefault(e["ts"], {})[sym] = e["value"]
        rows = []
        for pid, g in by_preset.items():
            mine = [t for t in trades if t["preset"] == pid]
            pnl = [t["pnl"] for t in mine]
            last_val, drop = self._drop(curves.get(pid, {}), s["capital"] * n_sym)
            closed = round(sum(pnl), 2)
            days, n = len(g["days"]), len(mine)
            early = days < MIN_DAYS or n < MIN_TRADES
            row = {"preset": pid, "name": preset_name(pid), "result": round(last_val if curves.get(pid) else closed, 2),
                   "closed_result": closed, "trades": n, "open_trades": g["open_trades"],
                   "win_rate": round(sum(p > 0 for p in pnl) / n * 100, 1) if n else None,
                   "charges": round(sum(t["charges"] for t in mine), 2), "biggest_drop_pct": drop,
                   "days_running": days, "started": g["started"], "too_early": early,
                   "verdict": (f"Too early to judge ({days} of {MIN_DAYS} days, {n} of {MIN_TRADES} trades)" if early
                               else ("Made money so far" if closed > 0 else "Lost money so far"))}
            row["return_pct"] = round(row["result"] / (s["capital"] * n_sym) * 100, 2)
            rows.append(row)
        rows.sort(key=lambda r: r["result"], reverse=True)
        for i, r in enumerate(rows, 1):
            r["rank"] = i
        rnd = next((r for r in rows if r["preset"] == RANDOM), None)
        ranked = [r for r in rows if r["preset"] != RANDOM]
        for i, r in enumerate(ranked, 1):
            r["rank"] = i
        comparisons = [self.buy_hold(cfg)]
        if rnd:
            comparisons.append({**rnd, "kind": "random"})
        return {"running": True, "settings": cfg, "rows": ranked[:top] if top else ranked, "total": len(ranked),
                "comparisons": comparisons, "gaps": gaps, "errors": dict(self.errors), "last_step": self.last_step,
                "min_days": MIN_DAYS, "min_trades": MIN_TRADES,
                "note": "Pretend money only. Results so far do not promise future results. Nothing was traded."}

    @staticmethod
    def _drop(curve: dict, capital: float) -> tuple[float, float]:
        """Biggest fall from a peak, in % of the starting money, using the last known value of every stock."""
        if not curve:
            return 0.0, 0.0
        last: dict = {}
        peak, worst, value = capital, 0.0, capital
        for ts in sorted(curve):
            last.update(curve[ts])
            value = capital + sum(last.values())
            peak = max(peak, value)
            worst = max(worst, (peak - value) / peak * 100)
        return value - capital, round(worst, 2)

    def buy_hold(self, cfg) -> dict:
        """Buy each stock at the first open after the start and hold (delivery charges), for comparison."""
        s, total, parts = cfg["settings"], 0.0, 0
        started = datetime.fromisoformat(cfg["started"])
        for sym in cfg["symbols"]:
            try:
                df = signals.closed_only(self.load(sym, cfg["interval"], 60), cfg["interval"], self.clock())
            except Exception:  # noqa: BLE001
                continue
            after = df[df.ts >= pd.Timestamp(started)]
            if after.empty:
                continue
            first, last = float(after.open.iloc[0]), float(after.close.iloc[-1])
            qty = int(s["capital"] // first)
            total += (last - first) * qty - charges(first * qty, last * qty, "delivery")
            parts += 1
        n_sym = max(1, len(cfg["symbols"]))
        return {"kind": "buy_hold", "name": "Buy and hold the same stocks", "result": round(total, 2),
                "return_pct": round(total / (s["capital"] * n_sym) * 100, 2), "stocks": parts,
                "verdict": "For comparison: what simply holding the stocks did (after delivery charges)"}

    def daily(self) -> list[dict]:
        with connect() as con:
            trades = [dict(r) for r in con.execute("SELECT * FROM fw_trades ORDER BY exit_time")]
        out: dict = {}
        for t in trades:
            key = (t["exit_time"][:10], t["preset"])
            g = out.setdefault(key, {"date": key[0], "preset": key[1], "name": preset_name(key[1]), "trades": 0,
                                     "wins": 0, "result": 0.0, "charges": 0.0})
            g["trades"] += 1
            g["wins"] += t["pnl"] > 0
            g["result"] = round(g["result"] + t["pnl"], 2)
            g["charges"] = round(g["charges"] + t["charges"], 2)
        return sorted(out.values(), key=lambda g: (g["date"], -g["result"]))

    def daily_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", "strategy", "trades", "winning trades", "result after charges (Rs)", "charges (Rs)"])
        for g in self.daily():
            w.writerow([g["date"], g["name"], g["trades"], g["wins"], f"{g['result']:.2f}", f"{g['charges']:.2f}"])
        w.writerow([])
        w.writerow(["Pretend money only (paper trading). Not advice. Nothing was traded."])
        return buf.getvalue()

    def trades(self, preset: str | None = None, limit: int = 200) -> list[dict]:
        q, args = "SELECT * FROM fw_trades", ()
        if preset:
            q, args = q + " WHERE preset=?", (preset,)
        with connect() as con:
            return [dict(r) for r in con.execute(q + " ORDER BY id DESC LIMIT ?", (*args, limit))]

    # -- background thread
    def start(self, every: float = 15.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._running = True
        self.note_gap_on_start()

        def loop():
            import time as _t
            while self._running:
                try:
                    self.heartbeat()
                    self.step()
                except Exception:  # noqa: BLE001
                    log.exception("Scoreboard step failed")
                _t.sleep(every)

        self._thread = threading.Thread(target=loop, daemon=True, name="scoreboard")
        self._thread.start()

    def stop(self) -> None:
        self._running = False


def trading_minutes(a: datetime, b: datetime) -> int:
    """Minutes of NSE trading time between a and b."""
    total, day = 0, a.date()
    while day <= b.date():
        hours = market.session(day)
        if hours:
            lo = max(a, datetime.combine(day, hours[0], market.IST))
            hi = min(b, datetime.combine(day, hours[1], market.IST))
            total += max(0, int((hi - lo).total_seconds() // 60))
        day += timedelta(days=1)
    return total


_board: Scoreboard | None = None


def board(load=None) -> Scoreboard:
    global _board
    if _board is None:
        _board = Scoreboard(load)
    return _board
