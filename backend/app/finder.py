"""Strategy Finder: test every suitable preset on one stock, honestly.

How it stays honest:
* Walk-forward: presets are ranked on earlier days and judged only on the later days that follow
  (rolling windows). The numbers shown are from the unseen days.
* Rejects: too few trades, big drops, results that depend on one or two trades, and settings that
  stop working when nudged by 20%.
* Luck: many strategies tested means some look good by chance. Each survivor must beat the 95th
  percentile of what the luckiest of the same number of random coin-flip strategies makes, so on
  prices with no pattern at all a "winner" appears only about 1 time in 20 or less
  (tests/test_finder_null.py checks this on many random price series).
* Per-strategy luck: the average unseen trade must be far enough above zero for its own number of trades and
  their spread (a t-statistic), at the level that allows a 5% chance of any false winner among all strategies
  tested (Bonferroni). The shared coin-flip bar alone let through strategies whose trades are more spread out
  than the random ones (4 of 40 random 5-minute series in tests/test_finder_null.py).
* At least 30 trades on unseen days.
* Wording: never "best", "sure" or "guaranteed". At most "did well in past tests".
"""
import zlib
from statistics import NormalDist

import numpy as np
import pandas as pd

from . import backtest, library, strategies

MAX_SHOWN = 5
MAX_DROP_PCT = 10.0
RANDOM_RUNS = 1000    # random coin-flip strategies per search; the bar moves about ±4% between seeds (tested)
BAR_QUANTILE = 0.95   # a strategy must beat the luckiest of N random ones in 95% of cases
MIN_TRADES = 30       # on unseen days; fewer cannot tell skill from luck
DAILY_DAYS = 1000     # default daily history for the Finder, so multi-day ideas can reach MIN_TRADES


# --- what kind of stock is this? ---------------------------------------------------------------

def behaviour(df: pd.DataFrame) -> dict:
    """Label recent behaviour from past candles only: trending / sideways / mixed and wild / quiet / normal."""
    day = df.ts.dt.date
    d = df.groupby(day).agg(high=("high", "max"), low=("low", "min"), close=("close", "last"))
    if len(d) < 5:
        return {"labels": [], "words": "Not enough days to judge how this stock behaves.", "numbers": {}}
    c = d.close.to_numpy(float)
    path = np.abs(np.diff(c)).sum()
    efficiency = float(abs(c[-1] - c[0]) / path) if path else 0.0
    move = float((c[-1] / c[0] - 1) * 100)
    day_range = float(((d.high - d.low) / d.close).median() * 100)
    if efficiency >= 0.3:
        way = "trending"
        way_words = f"it moved mostly one way ({'up' if move > 0 else 'down'} {abs(move):.1f}%), so it was trending"
    elif efficiency < 0.15:
        way = "sideways"
        way_words = f"it went up and down a lot along the way ({move:+.1f}% from start to end), so it was moving sideways"
    else:
        way = "mixed"
        way_words = f"it drifted {'up' if move > 0 else 'down'} {abs(move):.1f}% with many turns, neither clearly trending nor sideways"
    if day_range > 2.5:
        mood, mood_words = "wild", f"a normal day’s range was {day_range:.1f}%, which is wild"
    elif day_range < 1.0:
        mood, mood_words = "quiet", f"a normal day’s range was only {day_range:.1f}%, which is quiet"
    else:
        mood, mood_words = "normal", f"a normal day’s range was {day_range:.1f}%, neither wild nor quiet"
    return {"labels": [way, mood], "words": f"Over the last {len(d)} market days {way_words}; {mood_words}.",
            "numbers": {"days": len(d), "move_pct": round(move, 2), "efficiency": round(efficiency, 2),
                        "day_range_pct": round(day_range, 2)}}


# --- windows -----------------------------------------------------------------------------------

def windows(days: list) -> list[tuple[list, list]]:
    """Rolling walk-forward: (earlier days to choose on, the later days to check on)."""
    n = len(days)
    if n < 18:
        raise ValueError(f"The Strategy Finder needs at least 18 market days, but there are only {n}. Choose more days.")
    test = max(3, n // 6)
    train = 2 * test
    out, start = [], 0
    while start + train + test <= n:
        out.append((days[start:start + train], days[start + train:start + train + test]))
        start += test
    return out


class Book:
    """Candles split by day, so any run of days can be sliced quickly."""

    def __init__(self, df):
        self.df = df.reset_index(drop=True)
        self.day = self.df.ts.dt.date.to_numpy()
        self.days = sorted(set(self.day))

    def span(self, days):
        lo = np.searchsorted(self.day, days[0], side="left")
        hi = np.searchsorted(self.day, days[-1], side="right")
        return lo, hi

    def run(self, sigs, days, s):
        lo, hi = self.span(days)
        part = self.df.iloc[lo:hi].reset_index(drop=True)
        return backtest.simulate(part, [x[lo:hi] for x in sigs], s)


def unseen(book, sigs, folds, s) -> dict:
    """Results on the unseen (checking) windows only, stitched together."""
    returns, trades, curve, offset = [], [], [], 0.0
    bh = 0.0
    for _, test in folds:
        r = book.run(sigs, test, s)
        m = r["metrics"]
        returns.append(m["return_pct"])
        bh += m["buy_hold_pct"]
        trades += r["trades"]
        curve += [e["value"] + offset for e in r["equity"]]
        offset += m["net_pnl"]
    capital = s["capital"]
    eq = np.array(curve) if curve else np.array([capital])
    peak = np.maximum.accumulate(np.maximum(eq, capital))
    pnl = np.array([t["pnl"] for t in trades])
    return {"returns": returns, "return_pct": round(float(sum(returns)), 2), "trades": len(trades),
            "pnl": pnl, "net_pnl": round(float(pnl.sum()), 2),
            "win_rate": round(float((pnl > 0).mean() * 100), 1) if len(pnl) else 0.0,
            "max_drop_pct": round(float(((peak - eq) / peak).max() * 100), 2),
            "buy_hold_pct": round(bh, 2), "positive_windows": sum(1 for x in returns if x > 0)}


def suitable(preset, interval: str) -> bool:
    idea = strategies.IDEA[preset.idea]
    if interval == "1d":
        return idea.horizon != "intraday" and not any(library.FILTERS[f["type"]].intraday_only for f in preset.filters)
    return idea.horizon != "multi-day"


def neighbours(idea, params: dict) -> list[dict]:
    """The same preset with each setting nudged 20% down and up (only settings that still make sense)."""
    base = strategies.resolve(idea.id, params)
    out = []
    for k, v in base.items():
        for f in (0.8, 1.2):
            nv = type(v)(round(v * f)) if isinstance(v, int) else round(v * f, 6)
            if nv == v or nv <= 0:
                nv = v + (1 if f > 1 else -1) if isinstance(v, int) else nv
            if nv == v or nv <= 0:
                continue
            p = {**base, k: nv}
            try:
                strategies.resolve(idea.id, p)
            except ValueError:
                continue
            out.append(p)
    return out


def luck_bar(book, folds, s, entry_rate: float, exit_rate: float, tested: int, seed: int, progress) -> dict:
    """The 95th percentile of the best result among `tested` random coin-flip strategies on the same unseen days.

    The best of N is far in the tail (for N = 120 it is the level only 1 random run in about 2,300 passes), which
    a thousand runs cannot reach by counting: a bootstrap of the best of N mostly repeats the single largest run
    and jumps around from seed to seed. Random-strategy results measured here are close to normal (skew and
    excess kurtosis near 0), so the bar is a normal fit: mean + sd * z, with z chosen so that N independent random
    runs all stay below it 95% of the time. If the results ever look fat-tailed (excess kurtosis above 1) the
    bootstrap 95th percentile is used when it is higher. Treating the N presets as independent is cautious:
    they are related, so the real luck is a little smaller.
    """
    rng = np.random.default_rng(seed)
    n = len(book.df)
    results = []
    for k in range(RANDOM_RUNS):
        if k % 10 == 0:
            progress(k)
        le = rng.random(n) < entry_rate
        lx = rng.random(n) < exit_rate
        se = rng.random(n) < entry_rate if s["allow_short"] else np.zeros(n, bool)
        sx = rng.random(n) < exit_rate
        results.append(unseen(book, [le, lx, se, sx], folds, s)["return_pct"])
    results = np.array(results)
    tests = max(tested, 1)
    z = NormalDist().inv_cdf(BAR_QUANTILE ** (1 / tests))
    mean, sd = float(results.mean()), float(results.std(ddof=1))
    bar = mean + sd * z
    kurt = float(((results - mean) ** 4).mean() / sd ** 4 - 3) if sd > 0 else 0.0
    if kurt > 1:
        best_of = rng.choice(results, size=(2000, tests), replace=True).max(axis=1)
        bar = max(bar, float(np.quantile(best_of, BAR_QUANTILE)))
    return {"bar": round(bar, 2), "median_random": round(float(np.median(results)), 2),
            "runs": RANDOM_RUNS, "tested": tested, "quantile": BAR_QUANTILE}


def t_needed(tested: int) -> float:
    """One-sided level a strategy's t-statistic must pass so that, over `tested` strategies, a false winner
    shows up at most 5% of the time (Bonferroni)."""
    return NormalDist().inv_cdf(1 - (1 - BAR_QUANTILE) / max(tested, 1))


def t_stat(pnl) -> float:
    """Average trade divided by its standard error. Equal winning trades count as clearly positive."""
    pnl = np.asarray(pnl, float)
    if len(pnl) < 2:
        return 0.0
    sd = pnl.std(ddof=1)
    if sd == 0:
        return float("inf") if pnl.mean() > 0 else 0.0
    return float(pnl.mean() / (sd / np.sqrt(len(pnl))))


def find(df: pd.DataFrame, interval: str, overrides: dict | None, symbol: str, job=None) -> dict:
    s = backtest.settings({**(overrides or {}), **({"product": "delivery"} if interval == "1d" else {})})
    min_trades = MIN_TRADES
    book = Book(df)
    folds = windows(book.days)
    presets = [p for p in library.PRESETS if suitable(p, interval)]
    total = len(presets) + RANDOM_RUNS // 10 + 20
    progress = (lambda i, msg="": job.progress(i, total, msg)) if job else (lambda i, msg="": None)

    rows, picks, rates = [], [[] for _ in folds], []
    for i, p in enumerate(presets):
        progress(i, f"Testing {p.name}…")
        idea = strategies.IDEA[p.idea]
        sigs = strategies.signals(book.df, p.idea, p.params, None, list(p.filters))
        rates.append(float(sigs[0].mean()))
        for f, (train, _) in enumerate(folds):
            m = book.run(sigs, train, s)["metrics"]
            picks[f].append((m["return_pct"] if m["trades"] >= 3 else -1e9, p.id))
        u = unseen(book, sigs, folds, s)
        rows.append({"preset": p, "idea": idea, "sigs": sigs, **u})

    # How well does "pick the top 5 on earlier days" do on the next days? (the process itself)
    by_id = {r["preset"].id: r for r in rows}
    process = []
    for f, ranked in enumerate(picks):
        top = [pid for score, pid in sorted(ranked, reverse=True)[:MAX_SHOWN] if score > -1e9]
        if top:
            process.append(round(float(np.mean([by_id[pid]["returns"][f] for pid in top])), 2))

    entry_rate = float(np.median(rates)) if rates else 0.01
    exit_rate = min(0.5, max(entry_rate, 1 / 12))  # random trades last about 12 candles at most on average
    luck = luck_bar(book, folds, s, max(entry_rate, 1e-4), exit_rate, len(presets),
                    zlib.crc32(f"{symbol}{interval}{len(df)}".encode()),
                    lambda k: progress(len(presets) + k // 10, "Testing random coin-flip strategies…"))

    rows.sort(key=lambda r: r["return_pct"], reverse=True)
    shown, rejected = [], []
    counts = {"lost money": 0, "too few trades": 0, "big drop": 0, "one or two lucky trades": 0,
              "uneven trades": 0, "not better than luck": 0, "fragile settings": 0}
    need_t = t_needed(len(presets))
    luck["t_needed"] = round(need_t, 2)
    checked = 0
    for r in rows:
        reason = first_problem(r, min_trades, luck["bar"], need_t)
        if reason:
            pass
        elif len(shown) < MAX_SHOWN and checked < 20:
            checked += 1
            progress(len(presets) + RANDOM_RUNS // 10 + checked, f"Nudging the settings of {r['preset'].name}…")
            near = [unseen(book, strategies.signals(book.df, r["idea"].id, n, None, list(r["preset"].filters)),
                           folds, s)["return_pct"] for n in neighbours(r["idea"], r["preset"].params)]
            r["near"] = near
            if near and sum(x > 0 for x in near) < 0.6 * len(near):
                reason = "fragile settings"
        elif len(shown) >= MAX_SHOWN:
            break
        if reason:
            counts[reason] += 1
            if len(rejected) < 12 and reason != "lost money":
                rejected.append(public(r, [why_rejected(reason, r, min_trades, luck)]))
            continue
        shown.append(public(r, reasons(r, luck, len(folds), min_trades)))

    progress(total, "Done")
    label = behaviour(df)
    return {
        "symbol": symbol, "interval": interval, "behaviour": label,
        "tested": len(presets), "windows": [{"choose": [str(a[0]), str(a[-1])], "check": [str(b[0]), str(b[-1])]}
                                            for a, b in folds],
        "shown": shown, "rejected": rejected, "rejected_counts": counts, "luck": luck,
        "process": {"returns": process, "average": round(float(np.mean(process)), 2) if process else None},
        "buy_hold_pct": rows[0]["buy_hold_pct"] if rows else None,
        "nothing": not shown,
        "summary": summary(shown, len(presets), symbol),
        "min_trades": min_trades, "max_drop_pct": MAX_DROP_PCT,
    }


def first_problem(r, min_trades: int, bar: float, need_t: float = 0.0) -> str | None:
    """The first check this result fails, cheapest first (settings nudging is checked separately)."""
    if r["return_pct"] <= 0:
        return "lost money"
    if r["trades"] < min_trades:
        return "too few trades"
    if r["max_drop_pct"] > MAX_DROP_PCT:
        return "big drop"
    if r["net_pnl"] - np.sort(r["pnl"])[-2:].sum() <= 0:
        return "one or two lucky trades"
    if t_stat(r["pnl"]) < need_t:
        return "uneven trades"
    if r["return_pct"] <= bar:
        return "not better than luck"
    return None


def public(r, why) -> dict:
    p = r["preset"]
    return {"preset": p.id, "name": p.name, "idea": p.idea, "params": p.params, "filters": list(p.filters),
            "family": r["idea"].family, "return_pct": r["return_pct"], "trades": r["trades"],
            "win_rate": r["win_rate"], "max_drop_pct": r["max_drop_pct"], "buy_hold_pct": r["buy_hold_pct"],
            "windows": r["returns"], "positive_windows": r["positive_windows"], "reasons": why}


def reasons(r, luck, n_windows, min_trades) -> list[str]:
    out = [f"Made {r['return_pct']:+.2f}% on days it had not seen, after charges "
           f"(buying and holding: {r['buy_hold_pct']:+.2f}%).",
           f"Made money in {r['positive_windows']} of {n_windows} unseen periods.",
           f"{r['trades']} trades (at least {min_trades} needed); biggest drop {r['max_drop_pct']:.1f}%.",
           "Still made money without its two biggest wins.",
           f"Its trades were steady enough (score {t_stat(r['pnl']):.1f}, needed {luck.get('t_needed', 0):.1f}) that luck "
           f"from testing {luck['tested']} strategies is an unlikely explanation.",
           f"Beat the luck bar ({luck['bar']:+.2f}%): in 95 of 100 tries, the luckiest of {luck['tested']} random "
           "coin-flip strategies makes less than that."]
    near = r.get("near")
    if near:
        out.append(f"Nudging its settings by 20% still made money in {sum(x > 0 for x in near)} of {len(near)} cases.")
    else:
        out.append("It has no settings to nudge.")
    return out


def why_rejected(reason, r, min_trades, luck) -> str:
    return {
        "too few trades": f"Only {r['trades']} trades on unseen days (need {min_trades}+): too few to tell skill from luck.",
        "big drop": f"Its pretend money fell {r['max_drop_pct']:.1f}% at one point (limit {MAX_DROP_PCT:.0f}%).",
        "one or two lucky trades": "Without its two biggest wins it lost money: one or two lucky trades carried it.",
        "uneven trades": f"Its {r['trades']} trades were too uneven: with {luck['tested']} strategies tested, a result "
                         "like this often comes from luck.",
        "not better than luck": f"Made {r['return_pct']:+.2f}%, but random coin-flip strategies reach {luck['bar']:+.2f}% by luck.",
        "fragile settings": "When its settings were nudged by 20%, it mostly stopped making money.",
    }[reason]


def summary(shown, tested, symbol) -> str:
    if not shown:
        return (f"Nothing works well here. None of the {tested} strategies passed every check on days they had "
                f"not seen for {symbol}. That is a common and useful answer: it means do not trade this on these rules.")
    return (f"{len(shown)} of {tested} strategies did well in past tests on {symbol} and passed every check. "
            "Past results do not promise future results.")


# --- one strategy, many stocks ---------------------------------------------------------------------

def across(load, symbols: list[str], interval: str, days: int, strategy, params, custom, overrides, filters, job=None) -> dict:
    rows = []
    for i, sym in enumerate(symbols):
        if job:
            job.progress(i, len(symbols), f"Testing {sym}…")
        try:
            r = backtest.run(load(sym, interval, days), strategy, params, custom, overrides, filters)
            m = r["metrics"]
            rows.append({"symbol": sym, "return_pct": m["return_pct"], "trades": m["trades"], "win_rate": m["win_rate"],
                         "max_drawdown_pct": m["max_drawdown_pct"], "buy_hold_pct": m["buy_hold_pct"],
                         "net_pnl": m["net_pnl"]})
        except Exception as e:  # noqa: BLE001 - one stock failing must not stop the others
            if e.__class__.__name__ not in ("ValueError", "DataError"):
                raise
            rows.append({"symbol": sym, "error": str(e)})
    if job:
        job.progress(len(symbols), len(symbols), "Done")
    ok = [r for r in rows if "error" not in r]
    up = sum(1 for r in ok if r["return_pct"] > 0)
    beat = sum(1 for r in ok if r["return_pct"] > r["buy_hold_pct"])
    return {"rows": rows, "tested": len(ok), "made_money": up, "beat_buy_hold": beat,
            "summary": (f"Made money on {up} of {len(ok)} stocks and did better than buying and holding on {beat}."
                        if ok else "No stock could be tested.")}


# --- side by side ----------------------------------------------------------------------------------

def compare(df, items: list[dict], overrides) -> dict:
    if not 2 <= len(items) <= 4:
        raise ValueError("Pick 2 to 4 strategies to compare")
    out = []
    for it in items:
        if not isinstance(it, dict):
            raise ValueError("Each strategy to compare must be an object")
        r = backtest.run(df, it.get("strategy", ""), it.get("params"), it.get("custom"), overrides, it.get("filters"))
        step = max(1, -(-len(r["equity"]) // 300))  # at most 300 points
        out.append({"name": str(it.get("name") or it.get("strategy"))[:80], "metrics": r["metrics"],
                    "equity": r["equity"][::step]})
    return {"items": out, "buy_hold_pct": out[0]["metrics"]["buy_hold_pct"]}
