"""Phase 2 in the browser: Strategy Finder, compare, one strategy on many stocks."""
import re

from playwright.sync_api import expect

from test_ui import no_overflow, open_app, tab

BANNED = re.compile(r"\b(best|sure|surely|guaranteed?)\b", re.I)


def test_finder_runs_and_never_overpromises(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    page.get_by_role("button", name="Open the Strategy Finder").click()
    expect(page.get_by_role("heading", name="Find a strategy")).to_be_visible()
    expect(page.get_by_text("No search yet")).to_be_visible()
    page.get_by_label("Candle size").select_option("1d")
    expect(page.get_by_label("Days of history")).to_have_value("1000")  # finder.DAILY_DAYS
    page.get_by_label("Days of history").fill("10")
    expect(page.get_by_text("Use at least 18 days")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("Find strategies"))).to_be_disabled()
    page.get_by_label("Days of history").fill("120")
    page.get_by_role("button", name=re.compile("Find strategies")).click()
    result = page.locator(".headline")
    expect(result).to_contain_text(re.compile(r"Nothing works well here|did well in past tests"), timeout=90000)
    expect(page.get_by_text(re.compile("How RELIANCE behaved"))).to_be_visible()
    page.get_by_text("How the checks were done").click()
    expect(page.get_by_text(re.compile(r"^Luck: \d+ random coin-flip strategies"))).to_be_visible()
    assert not BANNED.search(page.locator("main").inner_text())
    tab(page, "Pick a stock")
    tab(page, "Find a strategy")
    expect(result).to_be_visible()  # the result survives switching tabs
    use = page.get_by_role("button", name="Use this strategy and test it")
    if use.count():
        name = page.locator(".found h3").first.inner_text().split(". ", 1)[1]
        use.first.click()
        expect(page.locator(".summary")).to_contain_text(name)
        expect(page.locator(".summary")).to_contain_text("daily candles")  # found on daily candles, so tested on them
        expect(page.get_by_role("button", name="Run the test")).to_be_enabled()
    no_overflow(app)
    assert app.errors == []


def test_finder_can_be_stopped(app):
    page = open_app(app)
    tab(page, "Find a strategy")
    page.get_by_label("Days of history").fill("200")
    page.get_by_role("button", name=re.compile("Find strategies")).click()
    expect(page.get_by_role("progressbar", name="Strategy Finder progress")).to_be_visible()
    page.get_by_role("button", name="Stop").click()
    expect(page.get_by_text("You stopped the search")).to_be_visible(timeout=30000)
    expect(page.get_by_role("button", name=re.compile("Find strategies"))).to_be_enabled()
    assert app.errors == []


def test_compare_side_by_side(app):
    page = open_app(app)
    tab(page, "Compare")
    expect(page.get_by_text("Nothing to compare yet")).to_be_visible()
    expect(page.get_by_role("button", name="Add at least 2 to compare")).to_be_disabled()
    page.get_by_role("button", name="+ Add my current strategy").click()
    page.get_by_label("Or add a ready-made one").select_option(label="Supertrend")
    page.get_by_label("Or add a ready-made one").select_option(label="Opening range breakout: 30-minute range")
    page.get_by_label("Or add a ready-made one").select_option(label="Bounce back (RSI)")
    expect(page.get_by_text("The list is full (4)")).to_be_visible()
    page.get_by_role("button", name="Remove Bounce back (RSI) from the compare list").click()
    page.get_by_role("button", name="Compare 3 strategies").click()
    table = page.get_by_role("table", name="Side-by-side results")
    expect(table).to_contain_text("Just buying and holding RELIANCE")
    expect(table).to_contain_text("Opening range breakout: 30-minute range")
    expect(table.locator("tbody tr")).to_have_count(4)
    no_overflow(app)
    assert app.errors == []


def test_one_strategy_on_many_stocks(app):
    page = open_app(app)
    tab(page, "Compare")
    box = page.get_by_label("Stocks", exact=True)
    box.fill("TCS, MARUTI")
    expect(page.get_by_text("Demo mode has no prices for MARUTI")).to_be_visible()
    box.fill("TCS, INFY, SBIN")
    page.get_by_role("button", name=re.compile(r"Test on 3 stocks")).click()
    table = page.get_by_role("table", name="Results per stock")
    expect(table.locator("tbody tr")).to_have_count(3, timeout=60000)
    expect(page.get_by_text(re.compile(r"Made money on \d of 3 stocks"))).to_be_visible()
    no_overflow(app)
    assert app.errors == []
