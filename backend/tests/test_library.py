"""Phase 1: the strategy library. Real counts, honest presets, no look-ahead, no crashes."""
import re
import warnings

import numpy as np
import pandas as pd
import pytest

from app import backtest, library, providers, strategies

INTRADAY = providers.DemoProvider().candles("INFY", "5m", 8)
DAILY = providers.DemoProvider().candles("INFY", "1d", 260)
PRESETS = library.PRESETS
IDS = [p.id for p in PRESETS]


def run_signals(df, preset):
    return strategies.signals(df, preset.idea, preset.params, None, list(preset.filters))


def data_for(preset):
    """Intraday ideas are tested on 5-minute candles, multi-day ideas on daily candles."""
    return DAILY if library_idea(preset).horizon == "multi-day" else INTRADAY


def library_idea(preset):
    return strategies.IDEA[preset.idea]


# --- counts and descriptions ------------------------------------------------------------------

def test_real_counts():
    assert len(library.IDEAS) >= 40
    assert len(PRESETS) >= 100
    assert len(set(IDS)) == len(IDS)
    assert {i.family for i in library.IDEAS} == set(library.FAMILIES)


def test_every_idea_is_described():
    for i in library.IDEAS:
        assert i.name and i.what and i.what.endswith(".") and "\n" not in i.what, i.id
        assert len(i.what) <= 160, f"{i.id}: explanation should be one line"
        assert i.family in library.FAMILIES and i.market in library.MARKETS and i.horizon in library.HORIZONS
        n = i.needs(i.defaults)
        assert isinstance(n, (int, np.integer)) and n >= 1, i.id
        for k, prm in i.params.items():
            assert prm.label and prm.hint and prm.lo < prm.default <= prm.hi, f"{i.id}.{k}"
        assert not re.search(r"\b(best|sure|guaranteed?)\b", i.what + i.name, re.I), i.id


def test_presets_are_not_near_copies():
    seen = set()
    std = {i.id: i.defaults for i in library.IDEAS}
    for p in PRESETS:
        key = (p.idea, tuple(sorted({**std[p.idea], **p.params}.items())), repr(p.filters))
        assert key not in seen, f"{p.id} is an exact copy of another preset"
        seen.add(key)
        if p.id == p.idea:
            continue  # the standard preset
        changed = [k for k, v in p.params.items() if abs(v - std[p.idea][k]) >= 0.2 * std[p.idea][k]]
        assert changed or p.filters, f"{p.id} must change a setting by 20% or more, or add a filter"
        assert not re.search(r"\b(best|sure|guaranteed?)\b", p.name + p.why, re.I), p.id


def test_start_here_list_is_short_and_real():
    assert 3 <= len(library.START_HERE) <= 8
    assert set(library.START_HERE) <= set(IDS)


@pytest.mark.parametrize("preset", PRESETS, ids=IDS)
def test_every_preset_has_valid_settings(preset):
    strategies.resolve(preset.idea, preset.params)
    assert strategies.check_filters(list(preset.filters)) == list(preset.filters)


# --- no look-ahead ------------------------------------------------------------------------------

def wild_future(df, cut, seed=3):
    out = df.copy()
    rng = np.random.default_rng(seed)
    n = len(out) - cut
    base = out.close.iloc[cut - 1]
    o, c = base * rng.uniform(0.6, 1.4, n), base * rng.uniform(0.6, 1.4, n)
    out.loc[cut:, "open"], out.loc[cut:, "close"] = o, c
    out.loc[cut:, "high"], out.loc[cut:, "low"] = np.maximum(o, c) * 1.03, np.minimum(o, c) * 0.97
    out.loc[cut:, "volume"] = rng.integers(1, 500000, n).astype(float)
    return out


@pytest.mark.parametrize("preset", PRESETS, ids=IDS)
def test_signals_unchanged_when_future_candles_are_added_or_changed(preset):
    df = data_for(preset)
    full = run_signals(df, preset)
    for cut in (40, len(df) // 2, len(df) - 9):
        part = run_signals(df.iloc[:cut].copy(), preset)
        other = run_signals(wild_future(df, cut), preset)
        for name, a, b, c in zip(("buy", "sell", "short", "cover"), full, part, other):
            assert (a[:cut] == b).all(), f"{preset.id}: {name} at the first {cut} candles changed when candles were added"
            assert (c[:cut] == b).all(), f"{preset.id}: {name} changed when the future changed"


@pytest.mark.parametrize("idea", library.IDEAS, ids=[i.id for i in library.IDEAS])
def test_chart_lines_unchanged_when_future_changes(idea):
    df = DAILY if idea.horizon == "multi-day" else INTRADAY
    cut = len(df) - 30
    full = strategies.lines(df, idea.id, {})
    other = strategies.lines(wild_future(df, cut), idea.id, {})
    for (label, a), (_, b) in zip(full, other):
        pd.testing.assert_series_equal(a.iloc[:cut], b.iloc[:cut], check_names=False, obj=f"{idea.id} {label}")


@pytest.mark.parametrize("preset", PRESETS, ids=IDS)
def test_backtest_past_trades_unchanged_when_future_changes(preset):
    df = data_for(preset)
    product = "delivery" if df is DAILY else "intraday"
    cut = len(df) - 40
    s = {"allow_short": product == "intraday", "product": product}
    a = backtest.run(df, preset.idea, preset.params, overrides=s, filters=list(preset.filters))
    b = backtest.run(wild_future(df, cut), preset.idea, preset.params, overrides=s, filters=list(preset.filters))
    cut_time = df.ts.iloc[cut - 1].isoformat()
    assert [t for t in a["trades"] if t["exit_time"] < cut_time] == [t for t in b["trades"] if t["exit_time"] < cut_time]
    assert a["equity"][:cut - 1] == b["equity"][:cut - 1]


def test_most_presets_trade_on_demo_data():
    """A preset that never trades cannot be judged. Most must trade on some ordinary data."""
    quiet = []
    for p in PRESETS:
        df = data_for(p)
        if not any(x.any() for x in run_signals(df, p)[::2]):
            quiet.append(p.id)
    assert len(quiet) <= len(PRESETS) // 10, quiet


# --- awkward data -------------------------------------------------------------------------------

def flat(df):
    out = df.copy()
    out[["open", "high", "low", "close"]] = 100.0
    return out


def gappy(df, seed=5):
    """Missing candles, a missing day, a huge overnight gap and a zero-volume candle."""
    rng = np.random.default_rng(seed)
    keep = rng.random(len(df)) > 0.3
    out = df[keep].copy()
    days = sorted(out.ts.dt.date.unique())
    out = out[out.ts.dt.date != days[2]].copy()
    later = out.ts.dt.date >= days[4]
    out.loc[later, ["open", "high", "low", "close"]] *= 1.25
    out.iloc[5, out.columns.get_loc("volume")] = 0.0
    return out.reset_index(drop=True)


@pytest.mark.parametrize("preset", PRESETS, ids=IDS)
def test_no_crash_on_short_flat_or_gappy_data(preset):
    df = data_for(preset)
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        for d in (df.head(0), df.head(1), df.head(2), df.head(5), flat(df), gappy(df)):
            out = run_signals(d.reset_index(drop=True), preset)
            assert len(out) == 4 and all(len(x) == len(d) and x.dtype == bool for x in out)
    product = "delivery" if df is DAILY else "intraday"
    for d in (flat(df), gappy(df)):
        r = backtest.run(d, preset.idea, preset.params, overrides={"product": product}, filters=list(preset.filters))
        assert np.isfinite(r["metrics"]["net_pnl"])
    assert not any(x.any() for x in run_signals(flat(df), preset)[::2]), "flat prices must not trigger entries"


# --- filters -----------------------------------------------------------------------------------

def test_filters_only_remove_entries():
    for p in PRESETS:
        if not p.filters:
            continue
        df = data_for(p)
        plain = strategies.signals(df, p.idea, p.params)
        filtered = run_signals(df, p)
        assert not (filtered[0] & ~plain[0]).any() and not (filtered[2] & ~plain[2]).any(), p.id
        assert (filtered[1] == plain[1]).all() and (filtered[3] == plain[3]).all(), "exits are never filtered"


def test_trend_filter_by_hand():
    df = INTRADAY
    le, _, se, _ = strategies.signals(df, "ema_cross", None, None, [{"type": "trend", "period": 50}])
    e = df.close.ewm(span=50, adjust=False, min_periods=50).mean()
    assert ((df.close[le] > e[le]).all()) and ((df.close[se] < e[se]).all())


def test_time_filter_by_hand():
    le, *_ = strategies.signals(INTRADAY, "ibs", None, None, [{"type": "time", "start": 15, "end": 135}])
    times = INTRADAY.ts[le].dt.strftime("%H:%M")
    assert len(times) and times.min() >= "09:30" and times.max() < "11:30"


@pytest.mark.parametrize("filters,words", [
    ("x", "must be a list"), ([{"type": "moon"}], "Unknown filter"),
    ([{"type": "trend"}, {"type": "trend"}], "twice"), ([{"type": "trend", "period": 0}], "more than 0"),
    ([{"type": "trend", "period": 5000}], "at most 1000"), ([{"type": "trend", "colour": 1}], "no setting called colour"),
    ([{"type": "trend", "period": 20.5}], "whole number"), ([{"type": "time", "start": 100, "end": 50}], "before the end"),
    ([{"type": "volume", "size": "big"}], "must be a number"), ([{"type": t} for t in library.FILTERS], "at most 5"),
])
def test_bad_filters_are_explained(filters, words):
    with pytest.raises(ValueError, match=re.escape(words)):
        strategies.signals(INTRADAY, "ema_cross", None, None, filters)


def test_intraday_filters_refuse_daily_candles():
    with pytest.raises(ValueError, match="needs intraday candles"):
        strategies.signals(DAILY, "ema_cross", None, None, [{"type": "vwap"}])


# --- API -------------------------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config
    from app.main import app
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")
    return TestClient(app, raise_server_exceptions=False)


def test_meta_reports_real_counts(client):
    m = client.get("/api/meta").json()
    assert m["counts"] == {"ideas": len(library.IDEAS), "presets": len(library.PRESETS)}
    assert len(m["strategies"]) == m["counts"]["ideas"] and len(m["presets"]) == m["counts"]["presets"]
    assert {f["id"] for f in m["filters"]} == set(library.FILTERS) and m["start_here"] == library.START_HERE


def test_example_picture(client):
    e = client.get("/api/example/ema_cross").json()
    assert len(e["closes"]) == 225 and e["candle"] == "5m"
    assert all(0 <= i < 225 for i in e["buys"] + e["shorts"])
    assert client.get("/api/example/piercing").json()["candle"] == "1d"  # a multi-day idea shows daily candles
    r = client.get("/api/example/nope")
    assert r.status_code == 400 and "Unknown preset" in r.json()["detail"]


def test_backtest_with_a_preset_and_its_filters(client):
    p = next(x for x in library.PRESETS if x.id == "rsi_reversion.rsi2")
    r = client.post("/api/backtest", json={"days": 10, "strategy": p.idea, "params": p.params, "filters": list(p.filters)})
    assert r.status_code == 200, r.text
    r = client.post("/api/backtest", json={"days": 10, "filters": [{"type": "moon"}]})
    assert r.status_code == 400 and "Unknown filter" in r.json()["detail"]
