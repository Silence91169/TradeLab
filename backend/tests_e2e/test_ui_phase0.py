"""Phase 0 in the browser: remembered choices, demo symbols, chart lines that follow the settings."""
from playwright.sync_api import expect

from test_ui import no_overflow, open_app, tab


def test_choices_survive_a_page_reload(app):
    page = open_app(app)
    page.get_by_role("button", name="INFY").click()
    tab(page, "Pick a strategy")
    page.get_by_text("Bounce back (RSI)").click()
    page.get_by_label("RSI length").fill("10")
    page.get_by_label("Stop loss", exact=True).fill("1.5")
    tab(page, "Test it")
    page.get_by_label("Days to test").fill("12")
    page.reload()
    expect(page.locator(".chip", has_text="Stock:")).to_contain_text("INFY")
    tab(page, "Pick a strategy")
    expect(page.get_by_role("radio", name="Bounce back (RSI)")).to_be_checked()
    expect(page.get_by_label("RSI length")).to_have_value("10")
    expect(page.get_by_label("Stop loss", exact=True)).to_have_value("1.5")
    tab(page, "Test it")
    expect(page.get_by_label("Days to test")).to_have_value("12")
    assert app.errors == []


def test_broken_saved_choices_fall_back_to_defaults(app):
    page = open_app(app)
    page.evaluate("localStorage.setItem('tradelab.choices.v1', '{not json')")
    page.reload()
    tab(page, "Pick a strategy")
    expect(page.get_by_role("radio", name="Moving-average crossover")).to_be_checked()
    page.evaluate("""localStorage.setItem('tradelab.choices.v1', JSON.stringify(
        {spec: {strategy: 'gone_strategy', settings: {capital: 5}}, symbol: 'MARUTI', days: 'x'}))""")
    page.reload()
    expect(page.locator(".chip", has_text="Stock:")).to_contain_text("RELIANCE")  # demo has no MARUTI
    tab(page, "Pick a strategy")
    expect(page.get_by_role("radio", name="Moving-average crossover")).to_be_checked()
    expect(page.get_by_label("Starting money")).to_have_value("100000")
    assert app.errors == []


def test_demo_mode_refuses_stocks_it_has_no_prices_for(app):
    page = open_app(app)
    page.get_by_label("Search for a stock").fill("MARUTI")
    page.get_by_role("button", name="Use this stock").click()
    expect(page.get_by_text("Demo mode only has made-up prices for RELIANCE")).to_be_visible()
    expect(page.locator(".chip", has_text="Stock:")).to_contain_text("RELIANCE")
    page.get_by_label("Search for a stock").fill("sbin")
    page.get_by_role("button", name="Use this stock").click()
    expect(page.locator(".chip", has_text="Stock:")).to_contain_text("SBIN")
    tab(page, "Watch signals")
    page.get_by_label("Stocks to watch").fill("TCS, MARUTI")
    expect(page.get_by_text("Demo mode has no prices for MARUTI")).to_be_visible()
    expect(page.get_by_role("button", name="Check now")).to_be_disabled()
    assert app.errors == []


def test_chart_lines_follow_the_chosen_settings(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    page.get_by_label("Short average").fill("5")
    page.get_by_label("Long average").fill("30")
    tab(page, "Test it")
    page.get_by_role("button", name="Run the test").click()
    legend = page.get_by_role("list", name="Chart key")
    expect(legend).to_contain_text("Average of 5 candles")
    expect(legend).to_contain_text("Average of 30 candles")
    expect(legend).not_to_contain_text("Avg 9")
    tab(page, "Pick a strategy")
    page.get_by_text("Opening range breakout").click()
    tab(page, "Test it")
    page.get_by_role("button", name="Run again").click()
    expect(legend).to_contain_text("High of the first 15 minutes")
    no_overflow(app)
    assert app.errors == []
