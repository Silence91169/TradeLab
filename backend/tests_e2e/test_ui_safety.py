"""Phase 3 in the browser: position size, limits, warnings, journal, screener, Learn, alerts status."""
import re

import httpx
from playwright.sync_api import expect

from test_ui import no_overflow, open_app, tab


def test_position_size_calculator_fills_the_trade_form(app):
    page = open_app(app)
    tab(page, "Practise")
    calc = page.get_by_role("form", name="Position size: how much to buy?")
    calc.get_by_label("Your money").fill("100000")
    calc.get_by_label("Risk on this trade").fill("1")
    calc.get_by_label("Entry price").fill("200")
    calc.get_by_label("Stop loss price").fill("198")
    calc.get_by_role("button", name="Work it out").click()
    expect(calc.get_by_text("500 shares", exact=True)).to_be_visible()
    calc.get_by_label("Stop loss price").fill("200")
    expect(calc.get_by_text("Must differ from the entry price")).to_be_visible()
    expect(calc.get_by_role("button", name="Work it out")).to_be_disabled()
    calc.get_by_label("Stop loss price").fill("198")
    calc.get_by_role("button", name="Work it out").click()
    calc.get_by_role("button", name="Use 500 shares and this stop below").click()
    expect(page.get_by_label("Shares", exact=True)).to_have_value("500")
    expect(page.get_by_label("Stop loss price (optional)")).to_have_value("198")
    no_overflow(app)
    assert app.errors == []


def test_trade_form_warns_about_risk(app):
    page = open_app(app)
    tab(page, "Practise")
    expect(page.get_by_text("No stop loss: one bad move could cost a lot")).to_be_visible()
    page.get_by_label("Shares", exact=True).fill("2000")
    expect(page.get_by_text(re.compile("more than your starting money"))).to_be_visible()
    assert app.errors == []


def test_daily_limits_stop_new_trades(app):
    page = open_app(app)
    tab(page, "Practise")
    try:
        page.get_by_label("Most trades per day").fill("1")
        page.get_by_role("button", name="Save limits").click()
        expect(page.get_by_text("Saved. TradeLab will stop new pretend trades")).to_be_visible()
        opened = httpx.get(app.url + "/api/paper").json()["opened_today"]
        if opened == 0:
            page.get_by_role("button", name="Open pretend trade").click()
            expect(page.get_by_text(re.compile("Opened a pretend buy"))).to_be_visible()
        page.get_by_role("button", name="Open pretend trade").click()
        expect(page.get_by_text(re.compile(r"limit of 1 trades a day"))).to_be_visible()
        expect(page.get_by_text(re.compile(r"used all 1 trades for today"))).to_be_visible()
    finally:
        httpx.put(app.url + "/api/paper/rules", json={"daily_loss_limit": 0, "max_trades": 0})
    assert app.errors == []


def test_journal_insights_appear_after_a_closed_trade(app):
    page = open_app(app)
    tab(page, "Practise")
    page.get_by_role("button", name="Open pretend trade").click()
    page.get_by_role("button", name=re.compile("Close trade")).first.click()
    expect(page.get_by_role("heading", name="What your journal says")).to_be_visible()
    expect(page.get_by_text(re.compile(r"Patterns mean little until you have at least 10"))).to_be_visible()
    expect(page.get_by_role("table", name="Time of day")).to_be_visible()
    assert app.errors == []


def test_screener(app):
    page = open_app(app)
    tab(page, "Watch signals")
    page.get_by_label("Look for stocks where").select_option(label="Price is above its 50-candle average")
    page.get_by_role("button", name="Check my list").click()
    expect(page.get_by_text(re.compile(r"of 10 stocks match"))).to_be_visible(timeout=30000)
    expect(page.get_by_role("list", name="Screener results").locator("li")).to_have_count(10)
    page.get_by_label("Look for stocks where").select_option(label="My own “Buy when” rules (step 2, Advanced)")
    expect(page.get_by_text("You have no “Buy when” conditions yet")).to_be_visible()
    expect(page.get_by_role("button", name="Check my list")).to_be_disabled()
    expect(page.get_by_text("Telegram alerts are off")).to_be_visible()
    no_overflow(app)
    assert app.errors == []


def test_learn_page(app):
    page = open_app(app)
    tab(page, "Learn")
    expect(page.get_by_role("heading", name="Learn")).to_be_visible()
    page.get_by_text("Why does luck matter so much?").click()
    expect(page.get_by_text(re.compile("coin-flip contest"))).to_be_visible()
    page.get_by_role("button", name="Go to step 1: pick a stock").click()
    expect(page.get_by_role("tab", name="Pick a stock")).to_have_attribute("aria-selected", "true")
    no_overflow(app)
    assert app.errors == []
