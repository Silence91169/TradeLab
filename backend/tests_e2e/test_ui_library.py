"""Phase 1 in the browser: the strategy library."""
import re

from playwright.sync_api import expect

from test_ui import no_overflow, open_app, tab


def open_library(app):
    page = open_app(app)
    tab(page, "Pick a strategy")
    return page


def test_start_here_is_short_and_counts_are_real(app):
    page = open_library(app)
    expect(page.get_by_text(re.compile(r"\d+ different base ideas"))).to_be_visible()
    meta = page.evaluate("fetch('/api/meta').then(r => r.json())")
    expect(page.get_by_text(f"{meta['counts']['ideas']} different base ideas")).to_be_visible()
    expect(page.get_by_text(f"{meta['counts']['presets']} ready-made versions")).to_be_visible()
    cards = page.locator(".choice.preset")
    assert cards.count() == len(meta["start_here"]) <= 8  # never all 100+ at once
    expect(page.locator(".mini figcaption").first).to_contain_text("Example on made-up prices")
    no_overflow(app)
    assert app.errors == []


def test_search_filter_and_show_more(app):
    page = open_library(app)
    page.get_by_role("button", name=re.compile("Browse all")).click()
    browse = page.get_by_role("region", name="All strategies")
    expect(browse.get_by_text(re.compile(r"Showing 12 of \d+"))).to_be_visible()
    assert browse.locator(".choice.preset").count() == 12
    page.get_by_role("button", name=re.compile(r"Show \d+ more")).click()
    assert browse.locator(".choice.preset").count() == 24
    page.get_by_label("Search", exact=True).fill("gap")
    expect(browse.locator(".choice.preset", has_text="Gap and go").first).to_be_visible()
    page.get_by_label("Search", exact=True).fill("")
    page.get_by_label("Family").select_option("candles")
    titles = browse.locator(".choice-title").all_inner_texts()
    assert titles and all(any(w in t for w in ("Engulfing", "Hammer", "Inside", "Three strong", "Morning star", "Piercing")) for t in titles)
    page.get_by_label("Search", exact=True).fill("zzzz nothing")
    expect(browse.get_by_text("Nothing matches")).to_be_visible()
    no_overflow(app)
    assert app.errors == []


def test_favourites_are_remembered(app):
    page = open_library(app)
    page.get_by_role("button", name="Add Supertrend to favourites").click()
    expect(page.get_by_role("button", name="Remove Supertrend from favourites")).to_have_attribute("aria-pressed", "true")
    page.reload()
    tab(page, "Pick a strategy")
    expect(page.get_by_role("button", name="Remove Supertrend from favourites")).to_be_visible()
    page.get_by_role("button", name=re.compile("Browse all")).click()
    page.get_by_label("Only favourites").check()
    browse = page.get_by_role("region", name="All strategies")
    expect(browse.get_by_text("Showing 1 of 1.")).to_be_visible()
    assert app.errors == []


def test_pick_a_browsed_preset_and_test_it(app):
    page = open_library(app)
    page.get_by_role("button", name=re.compile("Browse all")).click()
    page.get_by_label("Search", exact=True).fill("long breakout")
    page.get_by_role("radio", name=re.compile("New high breakout .Donchian.: Long breakout")).check()
    expect(page.get_by_label("Breakout length")).to_have_value("55")
    expect(page.get_by_label("Exit length")).to_have_value("20")
    page.get_by_role("button", name="Hide the full list").click()
    expect(page.get_by_role("heading", name="Your choice")).to_be_visible()
    tab(page, "Test it")
    expect(page.locator(".summary")).to_contain_text("New high breakout (Donchian): Long breakout")
    page.get_by_label("Days to test").fill("30")
    page.get_by_role("button", name="Run the test").click()
    expect(page.locator(".headline")).to_be_visible()
    expect(page.get_by_role("list", name="Chart key")).to_contain_text("High of last 55 candles")
    tab(page, "Pick a strategy")
    page.get_by_label("Breakout length").fill("40")
    tab(page, "Test it")
    expect(page.locator(".summary")).to_contain_text("(your changes)")
    assert app.errors == []


def test_preset_filters_show_and_can_be_changed(app):
    page = open_library(app)
    page.get_by_role("button", name=re.compile("Browse all")).click()
    page.get_by_label("Search", exact=True).fill("morning only")
    page.get_by_role("radio", name=re.compile("Above the day’s average .VWAP.: Morning only")).check()
    page.get_by_text("Advanced settings").click()
    expect(page.get_by_label("Only in a time window")).to_be_checked()
    page.get_by_label("Until (minutes after 9:15)").fill("10")
    expect(page.locator(".field-error", has_text="Must be after the start")).to_be_visible()
    expect(page.get_by_text("Fix these before testing:")).to_be_visible()
    page.get_by_label("Until (minutes after 9:15)").fill("135")
    expect(page.get_by_text("Fix these before testing:")).to_have_count(0)
    page.get_by_label("Candle size").select_option("1d")
    expect(page.get_by_text("“Only in a time window” needs intraday candles")).to_be_visible()
    page.get_by_label("Only in a time window").uncheck()
    expect(page.get_by_label("Only in a time window")).to_be_disabled()
    tab(page, "Test it")
    page.get_by_label("Days to test").fill("120")
    page.get_by_role("button", name="Run the test").click()
    expect(page.locator(".headline")).to_be_visible()
    no_overflow(app)
    assert app.errors == []
