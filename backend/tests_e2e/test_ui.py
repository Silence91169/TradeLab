"""Click through every tab like a first-time user, including bad input and a broken backend."""
import re

from playwright.sync_api import expect

# Build 2 menu: four groups (Home, Research, Practise, Help); each group has its own tabs.
GROUP = {"Home": "Home", "Pick a stock": "Research", "Pick a strategy": "Research", "Test it": "Research",
         "Find a strategy": "Research", "Compare": "Research", "Add your strategy": "Research", "Live scoreboard": "Practise",
         "Sample scoreboard": "Practise",
         "Practise": "Practise", "Practise trades": "Practise", "Watch signals": "Practise",
         "Learn": "Help", "Connect live data": "Help", "Get live data": "Help", "Data": "Help"}
TABS = ["Home", "Pick a stock", "Pick a strategy", "Test it", "Find a strategy", "Compare", "Add your strategy", "Live scoreboard",
        "Practise trades", "Watch signals", "Learn", "Connect live data", "Data"]
ALIAS = {"Practise": "Practise trades"}   # older tests use the short name
OFFLINE_RE = re.compile(r"Can.t reach the TradeLab server")


def open_app(app, start="Pick a stock"):
    """The app opens on Home; most tests then begin the guided path at step 1."""
    app.page.goto(app.url)
    expect(app.page.get_by_role("heading", name="Home", exact=True)).to_be_visible()
    if start != "Home":
        tab(app.page, start)
    return app.page


def tab(page, name):
    """Open the group in the main menu, then the tab inside it."""
    menu = page.get_by_role("navigation", name="Main menu")
    group = menu.get_by_role("button", name=GROUP[name], exact=True)
    if group.get_attribute("aria-current") != "page" or name == "Home":
        group.click()
    if name != "Home":
        page.get_by_role("tab", name=ALIAS.get(name, name), exact=True).click()


def selected(page, name):
    if name == "Home":
        return expect(page.get_by_role("navigation", name="Main menu").get_by_role("button", name="Home")) \
            .to_have_attribute("aria-current", "page")
    return expect(page.get_by_role("tab", name=ALIAS.get(name, name), exact=True)).to_have_attribute("aria-selected", "true")


def no_overflow(app):
    width = app.page.evaluate("document.documentElement.scrollWidth")
    assert width <= app.width, f"page is {width}px wide at {app.width}px"


def test_every_tab_renders_without_errors_or_overflow(app):
    page = open_app(app)
    expect(page.get_by_text("DEMO DATA")).to_be_visible()
    expect(page.get_by_text("not investment advice")).to_be_visible()
    for name in TABS:
        tab(page, name)
        selected(page, name)
        expect(page.locator("main h2").first).to_be_visible()
        if name == "Pick a strategy":
            page.get_by_text("Advanced settings").click()
        page.wait_for_timeout(600)
        no_overflow(app)
    assert app.errors == []


def test_guided_flow_from_stock_to_paper_trade(app):
    page = open_app(app)
    page.get_by_role("button", name=re.compile(r"^TCS")).click()
    expect(page.get_by_text("You picked TCS")).to_be_visible()
    page.get_by_role("button", name="Next: pick a strategy").click()
    page.get_by_text("Bounce back (RSI)").click()
    expect(page.get_by_label("RSI length")).to_have_value("14")
    page.get_by_role("button", name="Next: test it").click()
    expect(page.get_by_text("No test yet")).to_be_visible()
    page.get_by_role("button", name="Run the test").click()
    headline = page.locator(".headline .big")
    expect(headline).to_contain_text(re.compile(r"In this test you would have|did not make any trades"))
    expect(page.get_by_text("made-up demo prices")).to_be_visible()
    expect(page.get_by_text("Price chart with your trades")).to_be_visible()
    no_overflow(app)

    # changing a setting marks the result as out of date, and "Run again" refreshes it
    page.get_by_label("Days to test").fill("25")
    expect(page.get_by_text("These results are for the old settings")).to_be_visible()
    page.get_by_role("button", name="Run again").click()
    expect(page.get_by_text("These results are for the old settings")).to_have_count(0)

    # results survive switching tabs
    tab(page, "Pick a stock")
    tab(page, "Test it")
    expect(headline).to_be_visible()

    page.get_by_role("button", name="Next: practise with pretend money").click()
    expect(page.locator(".says")).to_contain_text("Your rule says")
    page.get_by_label("Shares").fill("3")
    page.get_by_label("Why are you taking this trade? (optional)").fill("learning")
    page.get_by_role("button", name="Open pretend trade").click()
    expect(page.get_by_text("Opened a pretend buy of 3 TCS")).to_be_visible()
    expect(page.get_by_text("▲ Bought 3 TCS")).to_be_visible()
    page.get_by_role("button", name=re.compile("Close trade buy 3 TCS")).first.click()
    expect(page.get_by_text(re.compile(r"Closed TCS: [+−]?₹"))).to_be_visible()
    expect(page.locator("table", has_text="learning")).to_be_visible()
    no_overflow(app)
    assert app.errors == []


def test_bad_strategy_input_is_explained_and_blocks_the_test(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    page.get_by_label("Stop loss", exact=True).fill("")
    expect(page.get_by_text("type a number").first).to_be_visible()
    page.get_by_label("Short average").fill("30")
    expect(page.get_by_text("The short average must be smaller than the long average").first).to_be_visible()
    page.get_by_label("Starting money").fill("-5")
    expect(page.get_by_text("must be more than 0").first).to_be_visible()
    expect(page.get_by_text("Fix these before testing:")).to_be_visible()
    tab(page, "Test it")
    expect(page.get_by_text("Fix these first:")).to_be_visible()
    expect(page.get_by_role("button", name="Run the test")).to_be_disabled()
    page.get_by_role("button", name="Go to step 2").click()
    expect(page.get_by_role("tab", name="Pick a strategy")).to_have_attribute("aria-selected", "true")
    assert app.errors == []


def test_bad_days_symbol_and_trade_input(app):
    page = open_app(app)
    page.get_by_label("Search for a stock").fill("RELI ANCE")
    page.get_by_role("button", name="Use this stock").click()
    expect(page.get_by_text("Use letters and numbers only")).to_be_visible()
    page.get_by_label("Search for a stock").fill("")
    page.get_by_role("button", name="Use this stock").click()
    expect(page.get_by_text("Type a stock symbol, for example RELIANCE")).to_be_visible()

    tab(page, "Test it")
    for value, words in [("0", "at least 2 days"), ("1000", "750 days or fewer"), ("2.5", "whole number"), ("", "whole number")]:
        page.get_by_label("Days to test").fill(value)
        expect(page.get_by_text(words)).to_be_visible()
        expect(page.get_by_role("button", name="Run the test")).to_be_disabled()
    page.get_by_label("Days to test").fill("2")
    page.get_by_role("button", name="Run the test").click()
    expect(page.locator(".notice.error, .headline").first).to_be_visible()

    tab(page, "Practise")
    expect(page.locator(".big-number")).not_to_have_text("–")
    page.get_by_label("Shares").fill("0")
    expect(page.get_by_text("Use at least 1 share")).to_be_visible()
    page.get_by_label("Shares").fill("1")
    page.get_by_label("Stop loss price (optional)").fill("999999")
    expect(page.get_by_text(re.compile("Must be below the current price"))).to_be_visible()
    page.get_by_role("button", name="Open pretend trade").click()
    expect(page.get_by_text("Fix the boxes marked ⚠ first.")).to_be_visible()
    page.locator(".choice", has_text="Sell short").click()
    page.get_by_label("Target price (optional)").fill("999999")
    expect(page.get_by_text(re.compile("Must be below the current price"))).to_be_visible()
    assert app.errors == []


def test_custom_rules_saved_setups_and_parameter_test(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    page.get_by_text("Advanced settings").click()
    page.get_by_label("Use my own rules instead of a ready-made strategy").check()
    expect(page.get_by_text("Your own rules need at least one “Buy when” condition").first).to_be_visible()
    buy_when = page.get_by_role("group", name="Buy when", exact=True)
    buy_when.get_by_role("button", name="+ Add condition").click()
    expect(page.get_by_text("Fix these before testing:")).to_have_count(0)
    page.get_by_label("Buy when, condition 1, left: length in candles").fill("")
    expect(page.get_by_text("needs a whole-number length from 1 to 500")).to_be_visible()
    page.get_by_label("Buy when, condition 1, left: length in candles").fill("9")
    page.get_by_role("button", name="Remove Buy when, condition 1").click()
    expect(page.get_by_text("Your own rules need at least one “Buy when” condition").first).to_be_visible()
    buy_when.get_by_role("button", name="+ Add condition").click()

    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Type a name first")).to_be_visible()
    page.get_by_label("Name this setup").fill("my rule")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved “my rule”.")).to_be_visible()
    page.get_by_label("Use my own rules instead of a ready-made strategy").uncheck()
    page.get_by_role("button", name="Load").first.click()
    expect(page.get_by_label("Use my own rules instead of a ready-made strategy")).to_be_checked()
    page.get_by_role("button", name="Delete my rule").click()
    expect(page.get_by_text("Deleted “my rule”.")).to_be_visible()

    tab(page, "Test it")
    page.get_by_role("button", name="Run the test").click()
    expect(page.locator(".headline")).to_be_visible()
    page.get_by_text("Advanced: parameter test").click()
    expect(page.get_by_text("works only with the ready-made strategies")).to_be_visible()

    tab(page, "Pick a strategy")
    page.get_by_text("Moving-average crossover").first.click()
    tab(page, "Test it")
    page.get_by_text("Advanced: parameter test").click()
    page.get_by_label("Short average: values to try").fill("abc")
    expect(page.get_by_text("Use numbers above 0")).to_be_visible()
    page.get_by_label("Short average: values to try").fill("9, 30")
    page.get_by_label("Long average: values to try").fill("21")
    page.get_by_role("button", name="Try 2 combinations").click()
    expect(page.get_by_text("Skipped 1 combination")).to_be_visible()
    expect(page.get_by_role("table", name="Parameter test results")).to_be_visible()
    no_overflow(app)
    assert app.errors == []


def test_signals_and_data_tabs(app, tmp_path):
    page = open_app(app)
    tab(page, "Watch signals")
    expect(page.locator(".signal").first).to_contain_text("Your rule says")
    page.get_by_label("Stocks to watch").fill("TCS, BAD SYMBOL")
    expect(page.get_by_text("Not a stock symbol: BAD SYMBOL")).to_be_visible()
    expect(page.get_by_role("button", name="Check now")).to_be_disabled()
    page.get_by_label("Stocks to watch").fill("TCS, INFY")
    page.get_by_role("button", name="Check now").click()
    expect(page.locator(".signal")).to_have_count(2)
    page.locator(".signal").nth(1).get_by_role("button").click()
    expect(page.locator(".chip", has_text="Stock:")).to_contain_text("INFY")

    tab(page, "Data")
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n")
    page.get_by_label("Choose a CSV file").set_input_files(str(bad))
    expect(page.get_by_text("Bad CSV")).to_be_visible()
    good = tmp_path / "good.csv"
    good.write_text("ts,open,high,low,close,volume\n2026-12-01 09:15,1,2,0.5,1.5,100\n")
    page.get_by_label("Choose a CSV file").set_input_files(str(good))
    expect(page.get_by_text("Imported 1 candles")).to_be_visible()
    empty = tmp_path / "empty.csv"
    empty.write_text("")
    page.get_by_label("Choose a CSV file").set_input_files(str(empty))
    expect(page.get_by_text("That file is empty")).to_be_visible()
    assert app.errors == []
    assert len(app.http_4xx) == 1  # only the deliberately bad CSV was rejected by the server


def test_keyboard_moves_between_tabs(app):
    page = open_app(app)
    tab(page, "Pick a stock")
    page.get_by_role("tab", name="Pick a stock").focus()
    page.keyboard.press("ArrowRight")
    expect(page.get_by_role("tab", name="Pick a strategy")).to_be_focused()
    expect(page.get_by_role("tab", name="Pick a strategy")).to_have_attribute("aria-selected", "true")
    page.keyboard.press("End")
    expect(page.get_by_role("tab", name="Add your strategy")).to_be_focused()   # the last tab of Research
    page.keyboard.press("ArrowRight")
    expect(page.get_by_role("tab", name="Pick a stock")).to_be_focused()
    # the main menu is plain buttons, reachable with Tab and Enter
    home = page.get_by_role("navigation", name="Main menu").get_by_role("button", name="Help")
    home.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("tab", name="Learn")).to_have_attribute("aria-selected", "true")


def test_backend_offline_at_start_then_recovers(app):
    page = app.page
    page.route("**/api/**", lambda route: route.abort())
    page.goto(app.url)
    expect(page.get_by_text("TradeLab could not start.")).to_be_visible()
    expect(page.get_by_text(OFFLINE_RE)).to_be_visible()
    page.unroute("**/api/**")
    page.get_by_role("button", name="Try again").click()
    expect(page.get_by_role("heading", name="Home", exact=True)).to_be_visible()
    expect(page.get_by_text("DEMO DATA")).to_be_visible()
    expect(page.get_by_text("Server offline")).to_have_count(0)


def test_backend_goes_offline_while_using_the_app(app):
    page = open_app(app)
    tab(page, "Test it")
    page.route("**/api/**", lambda route: route.abort())
    page.get_by_role("button", name="Run the test").click()
    expect(page.get_by_text("The test did not run.")).to_be_visible()
    expect(page.get_by_text("Server offline")).to_be_visible()  # header says so at once, not after the next poll
    expect(page.locator(".notice.error")).to_contain_text(OFFLINE_RE)
    tab(page, "Practise")
    expect(page.locator(".notice.error").first).to_contain_text(OFFLINE_RE)
    tab(page, "Watch signals")
    expect(page.locator(".notice.error").first).to_contain_text(OFFLINE_RE)
    page.unroute("**/api/**")
    page.get_by_role("button", name="Try again").first.click()
    expect(page.locator(".signal").first).to_be_visible()
    expect(page.get_by_text("Server offline")).to_have_count(0)
    no_overflow(app)


def test_server_error_is_explained(app):
    page = open_app(app)
    tab(page, "Test it")
    page.route("**/api/backtest", lambda route: route.fulfill(status=500, body="Internal Server Error"))
    page.get_by_role("button", name="Run the test").click()
    expect(page.get_by_text("Something went wrong on the server")).to_be_visible()
    page.unroute("**/api/backtest")
    page.get_by_role("button", name="Try again").click()
    expect(page.locator(".headline")).to_be_visible()


def test_every_control_has_a_name(app):
    page = open_app(app)
    for name in TABS:
        tab(page, name)
        page.wait_for_timeout(500)
        for d in page.locator("details").all():
            d.evaluate("e => e.open = true")
        unnamed = page.evaluate("""() => [...document.querySelectorAll('input, select, button, textarea')]
            .filter(e => !(e.labels?.length || e.getAttribute('aria-label') || e.getAttribute('aria-labelledby')
                           || (e.tagName === 'BUTTON' && e.textContent.trim())))
            .map(e => e.outerHTML.slice(0, 80))""")
        assert unnamed == [], f"{name}: {unnamed}"


def test_daily_candles_need_enough_days(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    page.get_by_text("Advanced settings").click()
    page.get_by_label("Candle size").select_option("1d")
    expect(page.get_by_label("Product")).to_have_value("delivery")
    tab(page, "Test it")
    expect(page.get_by_text("a test needs 30. Use at least 30 days")).to_be_visible()
    expect(page.get_by_role("button", name="Run the test")).to_be_disabled()
    page.get_by_label("Days to test").fill("120")
    page.get_by_role("button", name="Run the test").click()
    expect(page.locator(".headline")).to_be_visible()
    assert app.errors == []


FIELD_CASES = [
    # (strategy card or None, field label, value, expected message or "" for accepted)
    (None, "Starting money", "", "type a number"), (None, "Starting money", "0", "must be more than 0"),
    (None, "Starting money", "-5", "must be more than 0"), (None, "Starting money", "1e11", "is too big"),
    (None, "Starting money", "1000.5", ""),
    (None, "Stop loss", "", "type a number"), (None, "Stop loss", "0", "must be more than 0"),
    (None, "Stop loss", "100", "must be below 100"), (None, "Stop loss", "0.25", ""),
    (None, "Target", "-1", "cannot be negative"), (None, "Target", "0", ""), (None, "Target", "1001", "is too big"),
    (None, "Risk per trade", "0", "must be more than 0"), (None, "Risk per trade", "101", "must be 100 or less"),
    (None, "Leverage", "0", "must be more than 0"), (None, "Leverage", "51", "must be 5 or less"),
    (None, "Leverage", "6", "must be 5 or less"), (None, "Leverage", "5", ""),  # phase 0: cap is 5 (was 50)
    (None, "Slippage", "-1", "cannot be negative"), (None, "Slippage", "1001", "is too big"),
    (None, "Short average", "9.5", "must be a whole number"), (None, "Short average", "0", "must be more than 0"),
    (None, "Short average", "", "type a number"), (None, "Long average", "600", "must be 500 or less"),
    (None, "Short average", "30", "smaller than the long average"),
    ("Bounce back (RSI)", "“Fallen a lot” level", "55", "must be below 50"),
    ("Bounce back (RSI)", "“Risen a lot” level", "45", "must be above 50"),
    ("Bounce back (RSI)", "RSI length", "14.5", "must be a whole number"),
    ("Opening range breakout", "Opening minutes", "400", "must be 360 or less"),
    ("Supertrend", "Band width", "2.5", ""), ("Supertrend", "Band width", "25", "must be 20 or less"),
    ("Above the day’s average (VWAP)", "Trend average", "-3", "must be more than 0"),
]


def test_every_setting_field_explains_bad_values(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    page.get_by_text("Advanced settings").click()
    for card, label, value, words in FIELD_CASES:
        page.locator(".choice", has_text=card or "Moving-average crossover").first.click()
        box = page.get_by_label(label, exact=True)
        before = box.input_value()
        box.fill(value)
        fix = page.get_by_text("Fix these before testing:")
        if words:
            expect(page.locator(".field-error", has_text=words).first).to_be_visible()
            expect(fix).to_be_visible()
        else:
            expect(fix).to_have_count(0)
        box.fill(before)
        expect(fix).to_have_count(0)
    assert app.errors == []


def test_number_boxes_refuse_letters(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    box = page.get_by_label("Starting money")
    box.press_sequentially("abc")  # the browser ignores letters in a number box
    expect(box).to_have_value("100000")
