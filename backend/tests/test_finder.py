"""Phase 2: Strategy Finder, comparison, many stocks, long runs with progress and cancel."""
import json
import re
import time

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import backtest, config, finder, jobs, library, market, providers, strategies

FORBIDDEN = re.compile(r"\b(best|sure|surely|guaranteed?)\b", re.I)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)


def daily(closes, rng_pct=1.5):
    c = np.array(closes, float)
    ts = pd.date_range("2026-01-01 09:15", periods=len(c), freq="B", tz=market.IST)
    return pd.DataFrame({"ts": ts, "open": c, "high": c * (1 + rng_pct / 200), "low": c * (1 - rng_pct / 200),
                         "close": c, "volume": 1000.0})


# --- behaviour labels ----------------------------------------------------------------------------

def test_steady_rise_is_trending():
    b = finder.behaviour(daily(np.linspace(100, 130, 40)))
    assert b["labels"][0] == "trending" and "up 30.0%" in b["words"]


def test_zigzag_is_sideways():
    b = finder.behaviour(daily([100, 104, 99, 103, 98, 104, 100, 103, 99, 101] * 3))
    assert b["labels"][0] == "sideways"


@pytest.mark.parametrize("rng,label", [(4.0, "wild"), (0.5, "quiet"), (1.5, "normal")])
def test_day_range_labels(rng, label):
    assert finder.behaviour(daily(np.linspace(100, 101, 30), rng))["labels"][1] == label


def test_behaviour_uses_only_the_candles_given():
    df = providers.DemoProvider().candles("TCS", "1d", 120)
    a = finder.behaviour(df.iloc[:80])
    future = df.copy()
    future.loc[80:, ["open", "high", "low", "close"]] *= 3
    assert finder.behaviour(future.iloc[:80]) == a


def test_too_few_days_to_judge():
    assert finder.behaviour(daily([100, 101, 102]))["labels"] == []


# --- walk-forward windows ----------------------------------------------------------------------------

def test_windows_check_only_on_later_unseen_days():
    days = list(pd.date_range("2026-01-01", periods=60, freq="B").date)
    folds = finder.windows(days)
    assert len(folds) == 4
    for choose, check in folds:
        assert max(choose) < min(check)  # always choose first, check later
        assert len(choose) == 2 * len(check) == 20
    checks = [d for _, c in folds for d in c]
    assert len(checks) == len(set(checks))  # each unseen day is used once


def test_windows_need_18_days():
    with pytest.raises(ValueError, match="at least 18 market days"):
        finder.windows(list(pd.date_range("2026-01-01", periods=17, freq="B").date))


def test_unseen_ignores_trades_in_the_choosing_days():
    df = providers.DemoProvider().candles("TCS", "15m", 30)
    book = finder.Book(df)
    folds = finder.windows(book.days)
    s = backtest.settings({})
    n = len(book.df)
    first_check = book.span(folds[0][1])[0]
    le = np.zeros(n, bool)
    le[: first_check - 30 : 7] = True  # buy signals only in the first choosing window
    sigs = [le, np.roll(le, 2), np.zeros(n, bool), np.zeros(n, bool)]
    assert finder.unseen(book, sigs, folds, s)["trades"] == 0


# --- the checks --------------------------------------------------------------------------------

def row(**kw):
    base = {"return_pct": 5.0, "trades": 40, "max_drop_pct": 3.0, "pnl": np.array([100.0] * 40), "net_pnl": 4000.0}
    return {**base, **kw}


@pytest.mark.parametrize("r,reason", [
    (row(return_pct=-1), "lost money"), (row(return_pct=0), "lost money"),
    (row(trades=19), "too few trades"), (row(max_drop_pct=12), "big drop"),
    (row(pnl=np.array([5000.0, 3000.0] + [-100.0] * 38), net_pnl=4200.0), "one or two lucky trades"),
    (row(return_pct=3.0), "not better than luck"), (row(), None),
])
def test_each_check(r, reason):
    assert finder.first_problem(r, 20, 3.5) == reason


def test_uneven_trades_are_rejected_before_the_luck_bar():
    # 40 trades averaging +100 with a spread of about 1,000: t = 100 / (1000 / sqrt(40)) = 0.63, far below 3.37
    pnl = np.tile([1100.0, -900.0], 20)
    assert finder.t_stat(pnl) == pytest.approx(100 / (np.std(pnl, ddof=1) / np.sqrt(40)))
    assert finder.first_problem(row(pnl=pnl, net_pnl=4000.0), 20, 3.5, finder.t_needed(133)) == "uneven trades"
    assert finder.first_problem(row(), 20, 3.5, finder.t_needed(133)) is None   # 40 equal wins: steady


def test_t_needed_is_bonferroni_by_hand():
    # 1 - 0.05/133 = 0.999624 -> 3.37 sd; one strategy alone -> 1.645
    assert finder.t_needed(133) == pytest.approx(3.37, abs=0.01)
    assert finder.t_needed(1) == pytest.approx(1.645, abs=0.001)


def planted_edge(seed=7, days=60, step=5, vol=0.0016, drift=0.0004):
    """5-minute prices where each day keeps going the way its first 15 minutes went: a real, findable edge."""
    rng = np.random.default_rng(seed)
    per = 375 // step
    dates = pd.bdate_range("2026-01-01", periods=days)
    ts = [pd.Timestamp.combine(d.date(), market.OPEN).tz_localize(market.IST) + pd.Timedelta(minutes=step * i)
          for d in dates for i in range(per)]
    r = rng.normal(0, vol, len(ts))
    for d in range(days):
        a = d * per
        r[a + 3:a + per] += np.sign(r[a:a + 3].sum()) * drift
    close = 500 * np.exp(np.cumsum(r))
    opened = close / np.exp(r)
    w = np.abs(rng.normal(0, vol / 2, (2, len(ts))))
    return pd.DataFrame({"ts": ts, "open": opened, "high": np.maximum(opened, close) * (1 + w[0]),
                         "low": np.minimum(opened, close) * (1 - w[1]), "close": close,
                         "volume": rng.integers(1000, 60000, len(ts)).astype(float)})


def test_finder_still_finds_a_real_edge():
    r = finder.find(planted_edge(), "5m", {"allow_short": True}, "EDGE")
    assert r["shown"], r["rejected_counts"]
    assert all(s["trades"] >= 30 and s["return_pct"] > r["luck"]["bar"] for s in r["shown"])


def test_nudged_settings_stay_sensible():
    idea = strategies.IDEA["ema_cross"]
    near = finder.neighbours(idea, {})
    assert {"fast": 7, "slow": 21} in near and {"fast": 11, "slow": 21} in near and {"fast": 9, "slow": 25} in near
    assert all(p["fast"] < p["slow"] for p in near)
    assert finder.neighbours(strategies.IDEA["pivot_cross"], {}) == []  # nothing to nudge


def test_suitable_presets_match_the_candle_size():
    daily_ids = {p.id for p in library.PRESETS if finder.suitable(p, "1d")}
    intraday_ids = {p.id for p in library.PRESETS if finder.suitable(p, "5m")}
    assert "orb" not in daily_ids and "vwap_trend.morning" not in daily_ids and "supertrend" in daily_ids
    assert "piercing" not in intraday_ids and "orb" in intraday_ids


# --- the whole finder -------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def found():
    df = providers.DemoProvider().candles("TCS", "15m", 40)
    return finder.find(df, "15m", {}, "TCS")


def test_finder_result_is_honest(found):
    r = found
    assert r["tested"] == sum(finder.suitable(p, "15m") for p in library.PRESETS)
    assert len(r["shown"]) <= 5
    assert r["nothing"] == (not r["shown"])
    for s in r["shown"]:
        assert s["return_pct"] > max(0, r["luck"]["bar"]) and s["trades"] >= r["min_trades"]
        assert s["max_drop_pct"] <= r["max_drop_pct"] and s["reasons"]
    assert sum(r["rejected_counts"].values()) + len(r["shown"]) <= r["tested"]
    assert r["luck"]["bar"] > r["luck"]["median_random"]
    assert r["behaviour"]["words"] and len(r["windows"]) >= 3
    assert not FORBIDDEN.search(json.dumps(r)), FORBIDDEN.search(json.dumps(r))


def test_finder_says_nothing_works_when_true(monkeypatch):
    monkeypatch.setattr(finder, "first_problem", lambda *a: "lost money")
    r = finder.find(providers.DemoProvider().candles("TCS", "15m", 30), "15m", {}, "TCS")
    assert r["nothing"] and r["shown"] == [] and r["summary"].startswith("Nothing works well here")


def test_finder_is_repeatable():
    df = providers.DemoProvider().candles("INFY", "1d", 120)
    a, b = finder.find(df, "1d", {}, "INFY"), finder.find(df, "1d", {}, "INFY")
    assert a == b


# --- API, jobs, progress and cancel ----------------------------------------------------------------

def wait(client, job_id, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        v = client.get(f"/api/jobs/{job_id}").json()
        if v["state"] != "running":
            return v
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_finder_api_runs_with_progress(client):
    r = client.post("/api/finder", json={"symbol": "TCS", "interval": "1d", "days": 120})
    assert r.status_code == 200, r.text
    v = wait(client, r.json()["job"])
    assert v["state"] == "done" and v["done"] == v["total"] > 0 and v["result"]["symbol"] == "TCS"


@pytest.mark.parametrize("body,status,words", [
    ({"symbol": "MARUTI"}, 400, "Demo mode"), ({"days": 10}, 422, "Trading days"),
    ({"interval": "2h"}, 400, "interval must be one of"), ({"settings": {"stop_pct": -1}}, 400, "more than 0"),
    ({"symbol": ""}, 400, "Type a stock symbol"),
])
def test_finder_api_explains_bad_input(client, body, status, words):
    r = client.post("/api/finder", json=body)
    assert r.status_code == status and words in r.json()["detail"]


def test_jobs_can_be_cancelled():
    def slow(job):
        for i in range(200):
            job.progress(i, 200, f"step {i}")
            time.sleep(0.01)
        return "finished"
    job = jobs.start("test", slow)
    time.sleep(0.1)
    job.cancel()
    for _ in range(100):
        if job.state != "running":
            break
        time.sleep(0.02)
    assert job.state == "cancelled" and job.result is None and 0 < job.done < 200


def test_cancel_through_the_api(client):
    r = client.post("/api/finder", json={"symbol": "INFY", "interval": "5m", "days": 60})
    job_id = r.json()["job"]
    assert client.delete(f"/api/jobs/{job_id}").status_code == 200
    v = wait(client, job_id)
    assert v["state"] == "cancelled" and v["result"] is None


def test_unknown_job_is_explained(client):
    r = client.get("/api/jobs/finder-999999")
    assert r.status_code == 400 and "Start it again" in r.json()["detail"]


def test_job_errors_are_plain():
    job = jobs.start("test", lambda j: 1 / 0)
    for _ in range(100):
        if job.state != "running":
            break
        time.sleep(0.02)
    assert job.state == "error" and "Something went wrong" in job.error and "division" not in job.error


def test_one_strategy_across_many_stocks(client):
    r = client.post("/api/across", json={"symbols": ["TCS", "INFY", "SBIN"], "days": 5, "strategy": "supertrend"})
    v = wait(client, r.json()["job"])
    res = v["result"]
    assert [x["symbol"] for x in res["rows"]] == ["TCS", "INFY", "SBIN"] and res["tested"] == 3
    assert res["summary"].startswith("Made money on")


@pytest.mark.parametrize("body,status,words", [
    ({"symbols": []}, 422, "Watchlist"), ({"symbols": ["TCS", "BAD ONE"]}, 400, "not a stock symbol"),
    ({"symbols": ["TCS"], "params": {"fast": 30, "slow": 9}}, 400, "fast average"),
    ({"symbols": ["TCS"], "filters": [{"type": "vwap"}], "interval": "1d"}, 400, "needs intraday candles"),
])
def test_across_explains_bad_input(client, body, status, words):
    r = client.post("/api/across", json=body)
    assert r.status_code == status and words in r.json()["detail"], r.text


def test_across_keeps_going_when_one_stock_has_no_data(client):
    v = wait(client, client.post("/api/across", json={"symbols": ["TCS", "MARUTI"], "days": 5}).json()["job"])
    rows = v["result"]["rows"]
    assert "error" not in rows[0] and "Demo mode" in rows[1]["error"] and v["result"]["tested"] == 1


def test_compare_side_by_side(client):
    items = [{"name": "A", "strategy": "ema_cross"}, {"name": "B", "strategy": "orb"},
             {"name": "C", "strategy": "rsi_reversion", "params": {"period": 7}}]
    r = client.post("/api/compare", json={"symbol": "TCS", "days": 5, "items": items})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [x["name"] for x in out["items"]] == ["A", "B", "C"] and len(out["items"][0]["equity"]) <= 301
    direct = backtest.run(providers.DemoProvider().candles("TCS", "5m", 5), "orb")["metrics"]
    assert out["items"][1]["metrics"] == direct  # same numbers as a normal test


@pytest.mark.parametrize("items,status,words", [
    ([{"strategy": "orb"}], 422, "Strategies to compare"), ([{"strategy": "orb"}] * 5, 422, "Strategies to compare"),
    ([{"strategy": "orb"}, {"strategy": "nope"}], 400, "Unknown strategy"), ([{"strategy": "orb"}, 5], 422, "Strategies to compare"),
])
def test_compare_explains_bad_input(client, items, status, words):
    r = client.post("/api/compare", json={"symbol": "TCS", "days": 5, "items": items})
    assert r.status_code == status and words in r.json()["detail"], r.text
