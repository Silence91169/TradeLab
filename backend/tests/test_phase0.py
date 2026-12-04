"""Phase 0: leverage cap, demo symbols, chart lines that follow the chosen settings."""
import pytest
from fastapi.testclient import TestClient

from app import backtest, config, indicators, providers


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PROVIDER", "demo")


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)


def test_leverage_is_capped_at_5():
    assert backtest.settings({"leverage": 5})["leverage"] == 5
    with pytest.raises(ValueError, match="Leverage must be 5 or less"):
        backtest.settings({"leverage": 6})


def test_demo_has_prices_only_for_the_watchlist():
    demo = providers.DemoProvider()
    assert len(demo.candles("TCS", "5m", 2)) > 0
    with pytest.raises(ValueError, match="Demo mode has made-up prices only for RELIANCE, TCS"):
        demo.candles("MARUTI", "5m", 2)
    with pytest.raises(ValueError, match="Demo mode"):
        demo.quotes(["TCS", "MARUTI"])


def chart(client, **kw):
    r = client.post("/api/chart", json={"symbol": "TCS", "days": 3, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_chart_lines_follow_the_chosen_averages(client):
    data = chart(client, strategy="ema_cross", params={"fast": 5, "slow": 30})
    assert [line["label"] for line in data["lines"]] == ["Average of 5 candles", "Average of 30 candles"]
    closes = providers.DemoProvider().candles("TCS", "5m", 3).close
    want = indicators.ema(closes, 30).round(2)
    got = data["lines"][1]["values"]
    assert len(got) == len(data["candles"]) == len(closes)
    assert got[:29] == [None] * 29  # no value until 30 candles exist
    assert got[29:] == pytest.approx(list(want[29:]), abs=0.011)


def test_chart_lines_change_with_the_strategy(client):
    assert chart(client, strategy="rsi_reversion")["lines"] == []  # RSI is not a price, so nothing on the price chart
    labels = [x["label"] for x in chart(client, strategy="vwap_trend", params={"ema": 50})["lines"]]
    assert labels == ["Day’s average price (VWAP)", "Trend: average of 50 candles"]
    labels = [x["label"] for x in chart(client, strategy="orb", params={"minutes": 30})["lines"]]
    assert labels == ["High of the first 30 minutes", "Low of the first 30 minutes"]
    st = chart(client, strategy="supertrend")
    assert st["lines"][0]["label"] == "Supertrend line" and any(v is not None for v in st["lines"][0]["values"])


def test_supertrend_line_sits_below_price_in_an_up_trend(client):
    df = providers.DemoProvider().candles("TCS", "5m", 3)
    trend, line = indicators.supertrend_bands(df, 10, 3.0)
    up, down = trend == 1, trend == -1
    assert up.any() and down.any()
    # the line is the lower band in an up trend and the upper band in a down trend
    assert (line[up] < df.high[up] + 1e-9).mean() > 0.9 and (line[down] > df.low[down] - 1e-9).mean() > 0.9
    assert (indicators.supertrend(df, 10, 3.0) == trend).all()


def test_chart_lines_for_own_rules(client):
    custom = {"long_entry": [{"left": {"type": "sma", "period": 12}, "op": "crosses_above", "right": {"type": "vwap"}},
                             {"left": {"type": "close"}, "op": ">", "right": {"type": "sma", "period": 12}}]}
    labels = [x["label"] for x in chart(client, strategy="custom", custom=custom)["lines"]]
    assert labels == ["Simple average of 12 candles", "Day’s average price (VWAP)"]


def test_chart_explains_bad_input(client):
    r = client.post("/api/chart", json={"symbol": "TCS", "strategy": "ema_cross", "params": {"fast": 30, "slow": 9}})
    assert r.status_code == 400 and "fast average must be shorter" in r.json()["detail"]
    r = client.post("/api/chart", json={"symbol": "MARUTI"})
    assert r.status_code == 400 and "Demo mode" in r.json()["detail"]


def test_meta_describes_each_idea(client):
    ideas = client.get("/api/meta").json()["strategies"]
    ema = next(i for i in ideas if i["id"] == "ema_cross")
    assert ema["name"] == "Moving-average crossover" and ema["family"] == "trend"
    assert ema["params"] == {"fast": 9, "slow": 21} and ema["whole"] == ["fast", "slow"]
    assert ema["param_info"]["slow"]["label"] == "Long average" and ema["needs"] == 22
