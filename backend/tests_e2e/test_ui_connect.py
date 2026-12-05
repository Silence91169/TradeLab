"""Connect live data (local app) and Get live data (public demo), in the browser, against a FAKE Upstox."""
import re

from playwright.sync_api import expect

from fake_upstox import BAD_TOKEN, GOOD_TOKEN
from test_ui import no_overflow


def start(app):
    page = app.page
    page.goto(app.url)
    expect(page.get_by_role("heading", name="Home")).to_be_visible()
    return page


def test_connect_check_use_and_disconnect_without_a_restart(connect_app):
    app = connect_app
    page = start(app)
    banner = page.locator(".banner")
    expect(banner).to_contain_text("DEMO DATA")
    banner.get_by_role("button", name="Connect live data →").click()
    expect(page.get_by_role("heading", name="Connect live data")).to_be_visible()
    expect(page.get_by_role("tab", name="Connect live data")).to_have_attribute("aria-selected", "true")
    expect(page.get_by_text("Not connected.")).to_be_visible()
    expect(page.get_by_role("link", name="Upstox Developer Apps → Analytics")).to_have_attribute(
        "href", "https://account.upstox.com/developer/apps#analytics")
    box = page.get_by_label("Upstox Analytics Token")
    expect(box).to_have_attribute("type", "password")

    # empty, then a wrong token: plain words, still demo
    page.get_by_role("button", name="Connect", exact=True).click()
    expect(page.get_by_text("Paste your Upstox Analytics Token first.")).to_be_visible()
    box.fill(BAD_TOKEN)
    page.get_by_role("button", name="Connect", exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text("Upstox did not accept this token")
    expect(page.get_by_role("alert")).to_contain_text("Nothing was saved")
    expect(banner).to_contain_text("DEMO DATA")

    # the right token, with the keyboard: live at once, no restart
    box.fill(GOOD_TOKEN)
    box.press("Enter")
    expect(page.get_by_text(re.compile(r"Connected\. Upstox answered with the Nifty 50 at 24,123\.45"))).to_be_visible()
    expect(page.get_by_text("Connected to Upstox.")).to_be_visible()
    expect(page.locator(".banner", has_text="DEMO DATA")).to_have_count(0)
    expect(box).to_have_value("")
    no_overflow(app)

    # the token is nowhere the browser or the log can see
    assert GOOD_TOKEN not in page.content()
    assert GOOD_TOKEN not in page.evaluate("JSON.stringify(localStorage) + JSON.stringify(sessionStorage)")
    for path in ("/api/connection", "/api/status", "/api/feed"):
        assert GOOD_TOKEN not in page.request.get(app.url + path).text()

    # disconnect: confirm, token deleted, back to demo prices
    page.get_by_role("button", name="Disconnect…").click()
    page.get_by_role("button", name="Yes, disconnect and delete the token").click()
    expect(page.get_by_text(re.compile("The token was deleted from this computer"))).to_be_visible()
    expect(page.locator(".banner", has_text="DEMO DATA")).to_be_visible()
    expect(page.get_by_text("Not connected.")).to_be_visible()
    assert GOOD_TOKEN not in app.log.read_text() and BAD_TOKEN not in app.log.read_text()
    assert app.errors == []


def test_another_website_cannot_hand_over_a_token(connect_app):
    app = connect_app
    page = start(app)
    r = page.request.post(app.url + "/api/connection", data={"token": GOOD_TOKEN},
                          headers={"Origin": "https://evil.example"})
    assert r.status == 403 and "another website" in r.text()
    assert page.request.get(app.url + "/api/connection").json()["live"] is False


def test_public_demo_explains_and_never_takes_a_token(public_app):
    app = public_app
    page = start(app)
    banner = page.locator(".banner")
    expect(banner).to_contain_text("DEMO DATA")
    expect(page.get_by_role("button", name="Connect live data →")).to_have_count(0)
    banner.get_by_role("button", name="How to get live data →").click()
    expect(page.get_by_role("heading", name="Get live data")).to_be_visible()
    expect(page.get_by_role("tab", name="Get live data")).to_have_attribute("aria-selected", "true")
    expect(page.get_by_role("tab", name="Connect live data")).to_have_count(0)
    main = page.locator("main")
    for words in ("Why on your own computer?", "never asks for a token", "1. Get an Upstox Analytics Token",
                  "2. Download and start TradeLab", "start.command", "3. Connect"):
        expect(main.get_by_text(words).first).to_be_visible()
    expect(main.get_by_role("link", name="Upstox: Analytics Token")).to_have_attribute(
        "href", "https://upstox.com/developer/api-documentation/analytics-token")
    assert page.locator("input[type=password]").count() == 0          # no token box anywhere
    assert "token" not in " ".join(page.locator("input").evaluate_all("els => els.map(e => e.name + e.id)")).lower()

    # the copy button puts the commands on the clipboard
    app.ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=app.url)
    page.get_by_role("button", name="Copy the commands").click()
    expect(main.get_by_text("Copied")).to_be_visible()
    copied = page.evaluate("navigator.clipboard.readText()")
    assert copied == "git clone https://github.com/Silence91169/TradeLab.git\ncd TradeLab\nbash start.sh"
    no_overflow(app)

    # the server refuses a token however it is sent
    r = page.request.post(app.url + "/api/connection", data={"token": GOOD_TOKEN})
    assert r.status == 403 and "never accepts a token" in r.text()
    r = page.request.get(app.url + "/api/status", headers={"Authorization": f"Bearer {GOOD_TOKEN}"})
    assert r.status == 403
    assert page.request.get(app.url + "/api/status").json()["provider"] == "demo"
    assert app.errors == []


def test_public_demo_help_menu_and_data_page_point_to_get_live_data(public_app):
    app = public_app
    page = start(app)
    page.get_by_role("navigation", name="Main menu").get_by_role("button", name="Help").click()
    page.get_by_role("tab", name="Data", exact=True).click()
    page.get_by_role("button", name="How to get live data", exact=True).click()
    expect(page.get_by_role("heading", name="Get live data")).to_be_visible()
    assert app.errors == []
