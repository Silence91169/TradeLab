"""Build 2 in the browser: Home, live scoreboard, themes, stock search, feed status."""
import re

from playwright.sync_api import expect

from test_ui import no_overflow, open_app, tab

BANNED = re.compile(r"\b(best|sure|surely|guaranteed?)\b", re.I)


def test_home_has_market_watchlist_signals_scoreboard_and_one_next_step(app):
    page = open_app(app, start="Home")
    main = page.locator("main")
    expect(main.get_by_text("Your next step")).to_be_visible()
    expect(main.locator("button.primary")).to_have_count(1)          # one clear next step
    expect(main.get_by_role("heading", name="Market")).to_be_visible()
    expect(main.get_by_text(re.compile(r"NSE is (open|closed)"))).to_be_visible()
    expect(main.get_by_role("list", name="Watchlist prices").locator("li")).to_have_count(10)
    expect(main.get_by_text(re.compile(r"not live"))).not_to_have_count(0)  # demo is never called live
    expect(main.get_by_role("heading", name="Live signals")).to_be_visible()
    expect(main.get_by_text("Not started yet.")).to_be_visible()
    expect(main.get_by_role("button", name=re.compile("Start the live scoreboard"))).to_be_visible()
    main.get_by_role("button", name="Open the chart of TCS").click()
    expect(page.get_by_role("tab", name="Pick a stock")).to_have_attribute("aria-selected", "true")
    expect(page.locator(".chip", has_text="Stock:")).to_contain_text("TCS")
    no_overflow(app)
    assert app.errors == []


def test_scoreboard_start_rank_csv_and_reset(app):
    page = open_app(app, start="Live scoreboard")
    expect(page.get_by_role("heading", name="Live scoreboard")).to_be_visible()
    expect(page.get_by_text("All 133 strategies that can trade intraday")).to_be_visible()
    page.get_by_role("radio", name=re.compile("Let me choose")).check()
    expect(page.get_by_text("Pick at least one strategy")).to_be_visible()
    expect(page.get_by_role("button", name="Start the scoreboard")).to_be_disabled()
    page.get_by_label("Search strategies").fill("opening range")
    page.get_by_role("group", name="Strategies to follow").get_by_role("checkbox").first.check()
    page.get_by_label("Add another stock").fill("MARUTI")
    page.get_by_role("button", name="Add", exact=True).click()
    expect(page.get_by_text("Demo mode has made-up prices only for")).to_be_visible()
    page.get_by_role("button", name="Start the scoreboard").click()
    table = page.get_by_role("table", name="Strategies ranked by result after charges")
    expect(table).to_be_visible()
    expect(table.get_by_text("Random entries (coin flip)")).to_be_visible()
    expect(table.get_by_text("Buy and hold the same stocks")).to_be_visible()
    expect(table.get_by_text(re.compile("Too early to judge")).locator("visible=true").first).to_be_visible()
    link = page.get_by_role("link", name="Download the daily summary (CSV)")
    expect(link).to_have_attribute("href", "/api/scoreboard/daily.csv")
    with page.expect_download() as dl:
        link.click()
    assert dl.value.suggested_filename == "tradelab-scoreboard-daily.csv"
    assert not BANNED.search(page.locator("main").inner_text())
    no_overflow(app)
    # it survives a reload (saved on the server)
    page.reload()
    tab(page, "Live scoreboard")
    expect(page.get_by_role("table", name="Strategies ranked by result after charges")).to_be_visible()
    page.get_by_role("button", name="Reset…").click()
    page.get_by_role("button", name="Yes, reset").click()
    expect(page.get_by_role("button", name="Start the scoreboard")).to_be_visible()
    assert app.errors == []


def test_theme_switch_is_remembered_and_both_themes_work(app):
    page = open_app(app, start="Home")
    first = page.evaluate("document.documentElement.dataset.theme")
    button = page.get_by_role("button", name=re.compile(r"Switch to (light|dark) theme"))
    button.click()
    other = "dark" if first == "light" else "light"
    expect(page.locator("html")).to_have_attribute("data-theme", other)
    bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", other)
    tab(page, "Pick a stock")
    expect(page.locator(".chart.big canvas").first).to_be_visible()
    page.get_by_role("button", name=re.compile(r"Switch to (light|dark) theme")).click()
    expect(page.locator("html")).to_have_attribute("data-theme", first)
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") != bg
    no_overflow(app)
    assert app.errors == []


def test_stock_search_suggests_and_works_with_the_keyboard(app):
    page = open_app(app)
    box = page.get_by_role("combobox", name="Search for a stock")
    box.fill("inf")
    expect(page.get_by_role("option", name=re.compile("INFY"))).to_be_visible()
    box.press("ArrowDown")
    expect(page.get_by_role("option", name=re.compile("INFY"))).to_have_attribute("aria-selected", "true")
    box.press("Enter")
    expect(page.locator(".chip", has_text="Stock:")).to_contain_text("INFY")
    expect(page.get_by_role("heading", name="INFY")).to_be_visible()
    expect(page.get_by_role("img", name=re.compile("Price chart of INFY"))).to_be_visible()
    box.fill("inf")
    expect(page.get_by_role("listbox", name="Matching stocks")).to_be_visible()
    box.fill("zzzz")
    expect(page.get_by_role("listbox", name="Matching stocks")).to_have_count(0)
    assert app.errors == []


def test_data_page_shows_the_feed(app):
    page = open_app(app)
    tab(page, "Data")
    expect(page.get_by_role("heading", name="Live price feed")).to_be_visible()
    expect(page.locator("main").get_by_text("Demo prices · not live")).to_be_visible()
    assert app.errors == []
