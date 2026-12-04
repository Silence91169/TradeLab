"""Phase 4 in the browser: Check my data, price source and time, never called live in demo."""
import re

from playwright.sync_api import expect

from test_ui import no_overflow, open_app, tab


def test_check_my_data(app):
    page = open_app(app)
    tab(page, "Data")
    page.get_by_role("button", name="Check my data").click()
    results = page.get_by_role("list", name="Data check results")
    expect(results).to_be_visible(timeout=30000)
    for name in ["Data source", "Market holidays", "Last price", "Candles", "Data quality", "Splits and bonuses"]:
        expect(results.get_by_text(f"{name}:", exact=True)).to_be_visible()
    expect(results.get_by_text(re.compile("made-up prices"))).to_be_visible()
    expect(results.get_by_text(re.compile("NOT live"))).to_be_visible()
    expect(results.locator("li.ok")).to_have_count(4)
    expect(results.get_by_text(re.compile(r"\(OK\)"))).to_have_count(4)  # meaning is in words, not only colour
    body = page.content()
    assert "UPSTOX_ANALYTICS_TOKEN=" not in body and "Bearer" not in body
    no_overflow(app)
    assert app.errors == []


def test_prices_show_source_time_and_not_live(app):
    page = open_app(app)
    expect(page.locator(".price-source").first).to_contain_text("Demo price (made up)")
    expect(page.locator(".price-source").first).to_contain_text("not live")
    tab(page, "Practise")
    expect(page.locator(".price-source").first).to_contain_text("not live")
    assert page.get_by_text(re.compile(r"·\s*live$")).count() == 0
    assert app.errors == []
