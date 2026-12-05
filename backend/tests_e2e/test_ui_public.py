"""The public demo in the browser: saving is switched off with a plain reason, the scoreboard is a labelled sample,
and "Add your strategy" keeps strategies in the visitor's own browser. Also "Add your strategy" at home."""
import json
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect

from test_ui import no_overflow, open_app, tab

RUN_IT = "Available when you run it yourself."


def test_public_pages_switch_saving_off_and_say_why(public_app):
    app = public_app
    page = open_app(app, "Home")
    expect(page.get_by_role("heading", name="Sample scoreboard")).to_be_visible()
    expect(page.get_by_text("Made in advance on made-up prices. Not live.")).to_be_visible()

    tab(page, "Practise trades")
    expect(page.get_by_text(RUN_IT)).to_be_visible()
    expect(page.get_by_role("button", name="Open pretend trade")).to_have_count(0)
    expect(page.get_by_role("heading", name="Your pretend trades")).to_have_count(0)
    expect(page.get_by_role("heading", name="Your safety limits")).to_have_count(0)
    page.get_by_role("button", name="How to run TradeLab yourself").click()
    expect(page.get_by_role("heading", name="Get live data")).to_be_visible()

    tab(page, "Pick a strategy")
    page.get_by_text("Advanced settings").click()
    saved = page.locator("fieldset", has=page.locator("legend", has_text="Saved setups"))
    expect(saved.get_by_text(RUN_IT)).to_be_visible()
    expect(saved.get_by_role("button", name="Save", exact=True)).to_have_count(0)

    tab(page, "Data")
    expect(page.get_by_text(RUN_IT)).to_be_visible()
    expect(page.locator("input[type=file]")).to_have_count(0)

    tab(page, "Sample scoreboard")
    expect(page.get_by_role("heading", name="Sample scoreboard")).to_be_visible()
    expect(page.get_by_text("Not live.", exact=True)).to_be_visible()
    expect(page.get_by_role("tab", name="Live scoreboard")).to_have_count(0)
    expect(page.get_by_text("made-up demo prices").first).to_be_visible()
    expect(page.locator(".rank-table tbody tr").first).to_be_visible()
    for name in ("Start the scoreboard", "Reset…", "Change stocks or strategies"):
        expect(page.get_by_role("button", name=name)).to_have_count(0)
    page.get_by_role("button", name="Show the daily summary").click()
    expect(page.locator("table", has=page.locator("caption", has_text="Daily summary"))).to_be_visible()
    no_overflow(app)
    assert app.errors == []          # includes anything the Content-Security-Policy would have blocked


def test_public_site_sends_security_headers_and_hides_api_docs(public_app):
    app = public_app
    page = open_app(app, "Home")
    r = page.request.get(app.url + "/")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    for path in ("/docs", "/openapi.json"):
        assert page.request.get(app.url + path).status == 404
    r = page.request.post(app.url + "/api/strategies", data={"name": "x"})
    assert r.status == 403 and "run it yourself" in r.text()


def make_strategy(page, name="Morning trend"):
    tab(page, "Add your strategy")
    expect(page.get_by_role("heading", name="Add your strategy")).to_be_visible()
    form = page.locator("form", has=page.get_by_role("heading", name="Your strategy"))
    # nothing filled in: plain mistakes, nothing kept
    form.get_by_role("button", name="Keep it and test it").click()
    expect(form.get_by_text("Give it a name")).to_be_visible()
    expect(form.get_by_text("at least one “Buy when” condition")).to_be_visible()

    form.get_by_label("Name").fill(name)
    form.get_by_label("What is the idea? (optional)").fill("Buy when the short average crosses the long one.")
    form.get_by_role("group", name="Buy when").get_by_role("button", name="+ Add condition").click()
    form.get_by_role("group", name="Sell (exit a buy) when").get_by_role("button", name="+ Add condition").click()
    form.get_by_label("Sell (exit a buy) when, condition 1: comparison").select_option("crosses_below")
    form.get_by_label("Stop loss").fill("1.5")
    form.get_by_label("Target").fill("3")
    form.get_by_role("button", name="Keep it and test it").click()
    result = page.locator(".panel-card", has=page.get_by_role("heading", name=f"Test of “{name}”"))
    expect(result.get_by_text("Result after charges")).to_be_visible()
    return result


def test_add_your_strategy_tests_it_keeps_it_in_the_browser_and_suggests_it(public_app):
    app = public_app
    page = open_app(app, "Home")
    result = make_strategy(page)
    expect(result.get_by_text("DEMO (made-up) prices")).to_be_visible()

    kept = json.loads(page.evaluate("localStorage.getItem('tradelab.my-strategies.v1')"))
    assert kept[0]["name"] == "Morning trend" and kept[0]["stop_pct"] == 1.5 and kept[0]["target_pct"] == 3
    assert kept[0]["custom"]["long_entry"][0]["op"] == "crosses_above"
    assert kept[0]["custom"]["long_exit"][0]["op"] == "crosses_below"

    item = page.locator(".mine-list li", has_text="Morning trend")
    expect(item.get_by_text("Buy when: Average (EMA) of 9 candles crosses above Average (EMA) of 21 candles")).to_be_visible()
    link = item.get_by_role("link", name="Suggest it to the project ↗")
    assert link.get_attribute("target") == "_blank" and "noopener" in link.get_attribute("rel")
    url = urlparse(link.get_attribute("href"))
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://github.com/Silence91169/TradeLab/issues/new"
    assert q["template"] == "strategy_suggestion.yml" and q["title"] == "Strategy idea: Morning trend"
    assert q["name"] == "Morning trend" and q["stop"] == "1.5%" and q["target"] == "3%"
    assert "Buy when:" in q["rules"] and '"long_entry"' in q["rules"]
    assert "DEMO (made-up) prices" in q["results"]

    # it is still there after a reload, and only in this browser: nothing was sent to the server
    page.reload()
    tab(page, "Add your strategy")
    expect(page.locator(".mine-list li", has_text="Morning trend")).to_be_visible()
    assert page.request.get(app.url + "/api/strategies").json() == []

    page.locator(".mine-list li", has_text="Morning trend").get_by_role("button", name="Delete Morning trend").click()
    expect(page.get_by_text("None yet. Make one above.")).to_be_visible()
    no_overflow(app)
    assert app.errors == []


def test_add_your_strategy_at_home_opens_in_test_it(app):
    page = open_app(app, "Home")
    make_strategy(page, "Home rule")
    page.locator(".mine-list li", has_text="Home rule").get_by_role("button", name="Open in “Test it”").click()
    expect(page.get_by_role("tab", name="Test it", exact=True)).to_have_attribute("aria-selected", "true")
    expect(page.get_by_text("your own rules", exact=False).first).to_be_visible()
    assert app.errors == []
