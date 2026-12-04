"""On prices with no pattern at all, the Strategy Finder must rarely claim a winner.

Every series here is a pure random walk, so any strategy it shows is a false winner. The luck bar is set at the
95th percentile of the best of N random strategies, so the false-winner rate should be about 5% or less.
Seeds are fixed, so the result is the same on every run.
"""
from concurrent.futures import ProcessPoolExecutor
from statistics import NormalDist

import numpy as np
import pytest

from app import backtest, finder
from nullmarket import finder_on_random, random_daily, random_intraday

DAILY = [("1d", seed, finder.DAILY_DAYS) for seed in range(10_000, 10_100)]   # 100 series, 1000 days each
INTRADAY = [("5m", seed, 60) for seed in range(20_000, 20_040)]                # 40 series, 60 days of 5-minute candles


@pytest.fixture(scope="module")
def results():
    with ProcessPoolExecutor() as pool:
        return {"1d": list(pool.map(finder_on_random, DAILY)), "5m": list(pool.map(finder_on_random, INTRADAY))}


def rate(rows):
    return sum(bool(r["shown"]) for r in rows) / len(rows)


def test_daily_random_prices_rarely_show_a_winner(results):
    rows = results["1d"]
    print(f"\ndaily: {sum(bool(r['shown']) for r in rows)} of {len(rows)} random series showed a winner")
    assert rate(rows) <= 0.07, [r for r in rows if r["shown"]]   # about 5%, with room for chance in 100 series


def test_intraday_random_prices_rarely_show_a_winner(results):
    rows = results["5m"]
    print(f"\n5-minute: {sum(bool(r['shown']) for r in rows)} of {len(rows)} random series showed a winner")
    assert rate(rows) <= 0.075, [r for r in rows if r["shown"]]  # at most 3 of 40


def test_finder_needs_30_trades_and_long_daily_history():
    assert finder.MIN_TRADES == 30 and finder.DAILY_DAYS >= 1000
    r = finder.find(random_daily(1, 120), "1d", {}, "R")
    assert r["min_trades"] == 30
    assert all(s["trades"] >= 30 for s in r["shown"])


def test_luck_bar_is_the_95th_percentile_of_the_best_by_hand(monkeypatch):
    # Random runs that return known values: half -1, half +1, so mean 0 and sd about 1.
    book = finder.Book(random_daily(1, 60))
    s = backtest.settings({})
    sd = np.std(np.tile([-1.0, 1.0], finder.RANDOM_RUNS // 2), ddof=1)
    for tested, z in [(1, 1.6449), (120, NormalDist().inv_cdf(0.95 ** (1 / 120)))]:
        values = iter(np.tile([-1.0, 1.0], finder.RANDOM_RUNS // 2))
        monkeypatch.setattr(finder, "unseen", lambda *a, **k: {"return_pct": next(values)})
        bar = finder.luck_bar(book, [], s, 0.02, 0.1, tested, 1, lambda k: None)
        assert bar["bar"] == pytest.approx(sd * z, abs=0.01) and bar["quantile"] == 0.95
    # by hand: 0.95 ** (1/120) = 0.999573, a tail of 0.000427, which is 3.33 sd above the mean
    assert NormalDist().inv_cdf(0.95 ** (1 / 120)) == pytest.approx(3.33, abs=0.01)


def test_luck_bar_is_stable_between_seeds():
    for interval, df in [("1d", random_daily(5, 1000)), ("5m", random_intraday(5, 60))]:
        s = backtest.settings({"product": "delivery"} if interval == "1d" else {})
        book = finder.Book(df)
        folds = finder.windows(book.days)
        runs = [finder.luck_bar(book, folds, s, 0.02, 0.08, 120, seed, lambda k: None) for seed in range(4)]
        bars = [r["bar"] for r in runs]
        # How far luck reaches above a typical random strategy; the seed-to-seed noise must be small next to it.
        reach = np.mean(bars) - np.mean([r["median_random"] for r in runs])
        assert reach > 0 and max(bars) - min(bars) <= 0.10 * reach, (interval, bars, reach)
