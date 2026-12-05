"""Connect live data: a token pasted in the app, tested against a FAKE Upstox, saved in a private file, and the
public demo that never accepts one. Fake tokens only; the real token file is never touched (see conftest.py)."""
import logging
import os
import stat
import warnings

import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from app import config, credentials, forward, main, providers
from fake_upstox import BAD_TOKEN, GOOD_TOKEN, NIFTY, Recorder, mock_client

LOCAL = {"Origin": "http://testserver"}


@pytest.fixture
def setup(monkeypatch, tmp_path):
    """A clean local app on demo data whose 'Upstox' is the fake; .env asks for nothing; the feed is not started."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    monkeypatch.setattr(config, "ENV_PROVIDER", "demo")
    monkeypatch.setattr(config, "ENV_TOKEN", "")
    rec = Recorder()
    monkeypatch.setattr(providers.UpstoxProvider, "CLIENT", mock_client(rec))
    feeds = []
    monkeypatch.setattr(main, "start_feed", lambda: feeds.append(config.PROVIDER))
    credentials.apply()
    providers._cache.clear()
    yield {"client": TestClient(main.app), "rec": rec, "feeds": feeds}
    credentials.delete()
    credentials.apply()
    providers._cache.clear()


def connect(c, token, **headers):
    return c.post("/api/connection", json={"token": token}, headers={**LOCAL, **headers})


# --- connecting -----------------------------------------------------------------------------------------

def test_a_good_token_is_tested_saved_privately_and_used_at_once(setup, caplog):
    c, rec = setup["client"], setup["rec"]
    assert c.get("/api/status").json()["provider"] == "demo"
    with caplog.at_level(logging.DEBUG):
        r = connect(c, GOOD_TOKEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["live"] and body["source"] == "app" and body["can_disconnect"]
    assert f"{NIFTY:,.2f}" in body["message"] and "only on this computer" in body["message"]
    # saved in its own file, only the user can read it
    p = credentials.path()
    assert p.read_text() == GOOD_TOKEN
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert p.parent != config.ROOT / ".tradelab"         # tests never use the real folder
    # switched without a restart: status, provider, prices and the live feed
    assert c.get("/api/status").json()["provider"] == "upstox"
    assert providers.get_provider().name == "upstox"
    assert setup["feeds"] == ["upstox"]
    q = c.get("/api/quotes?symbols=TCS").json()
    assert q["TCS"]["source"] == "upstox"
    # the token went to the fake Upstox only in the Authorization header, never in a URL, a reply or the log
    assert rec.requests and all(GOOD_TOKEN not in x["url"] for x in rec.requests)
    assert all(x["auth"] in ("", f"Bearer {GOOD_TOKEN}") for x in rec.requests)
    for path in ("/api/connection", "/api/status", "/api/feed", "/api/data-check"):
        assert GOOD_TOKEN not in c.get(path).text, path
    assert GOOD_TOKEN not in r.text and GOOD_TOKEN not in caplog.text


def test_a_wrong_token_is_refused_in_plain_words_and_nothing_is_saved(setup, caplog):
    c = setup["client"]
    with caplog.at_level(logging.DEBUG):
        r = connect(c, BAD_TOKEN)
    assert r.status_code == 400
    msg = r.json()["detail"]
    assert "Upstox did not accept this token" in msg and "Nothing was saved" in msg
    assert BAD_TOKEN not in r.text and BAD_TOKEN not in caplog.text
    assert not credentials.path().exists()
    assert c.get("/api/status").json()["provider"] == "demo"
    assert setup["feeds"] == []


@pytest.mark.parametrize("text, words", [
    ("", "Paste your Upstox Analytics Token first"),
    ("   ", "Paste your Upstox Analytics Token first"),
    ("abc", "too short"),
    ("eyJ abc.def ghi-jkl-mno-pqr", "spaces or line breaks"),
    ("eyJhbGciOi<script>alert(1)</script>xyz", "does not look like"),
    ("x" * 4097, "too long"),
])
def test_text_that_cannot_be_a_token_is_refused_before_calling_upstox(setup, text, words):
    r = connect(setup["client"], text)
    assert r.status_code == 400 and words in r.json()["detail"]
    assert text.strip() == "" or text not in r.text
    assert setup["rec"].requests == [] and not credentials.path().exists()


def test_a_huge_body_is_refused():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = TestClient(main.app)
    r = c.post("/api/connection", json={"token": "x" * 6000}, headers=LOCAL)
    assert r.status_code == 422 and "x" * 100 not in r.text


def test_upstox_down_says_so_and_saves_nothing(setup, monkeypatch):
    monkeypatch.setattr(providers.UpstoxProvider, "CLIENT", mock_client(fail=503))
    r = connect(setup["client"], GOOD_TOKEN)
    assert r.status_code == 502
    assert "Upstox is having trouble" in r.json()["detail"] and "Nothing was saved" in r.json()["detail"]
    assert not credentials.path().exists()


# --- disconnecting, and an existing .env setup ------------------------------------------------------------

def test_disconnect_deletes_the_token_and_goes_back_to_demo(setup):
    c = setup["client"]
    connect(c, GOOD_TOKEN)
    r = c.delete("/api/connection", headers=LOCAL)
    assert r.status_code == 200
    assert "deleted from this computer" in r.json()["message"] and not r.json()["live"]
    assert not credentials.path().exists()
    assert c.get("/api/status").json()["provider"] == "demo"
    assert "no saved token" in c.delete("/api/connection", headers=LOCAL).json()["message"]


def test_an_existing_env_setup_keeps_working(setup, monkeypatch):
    c = setup["client"]
    monkeypatch.setattr(config, "ENV_PROVIDER", "upstox")
    monkeypatch.setattr(config, "ENV_TOKEN", "eyJfake.env-token-from-dotenv.sig")
    credentials.apply()
    d = c.get("/api/connection").json()
    assert d["live"] and d["source"] == "env" and not d["can_disconnect"] and d["env_token"]
    assert config.UPSTOX_TOKEN == "eyJfake.env-token-from-dotenv.sig"
    # a token saved in the app wins over .env ...
    connect(c, GOOD_TOKEN)
    assert config.UPSTOX_TOKEN == GOOD_TOKEN and c.get("/api/connection").json()["source"] == "app"
    # ... and disconnecting goes back to the .env token, and says so
    r = c.delete("/api/connection", headers=LOCAL).json()
    assert r["source"] == "env" and ".env" in r["message"]
    assert config.UPSTOX_TOKEN == "eyJfake.env-token-from-dotenv.sig"
    assert "eyJfake.env-token" not in str(r)


def test_loose_permissions_on_the_token_file_are_tightened(setup):
    credentials.save(GOOD_TOKEN)
    os.chmod(credentials.path(), 0o644)
    assert credentials.load() == GOOD_TOKEN
    assert stat.S_IMODE(credentials.path().stat().st_mode) == 0o600


def test_a_damaged_token_file_is_ignored(setup):
    credentials.folder().mkdir(parents=True, exist_ok=True)
    credentials.path().write_text("not a token at all !!")
    assert credentials.load() == "" and credentials.active()[0] == "demo"


# --- only this computer, only TradeLab's own page ------------------------------------------------------

def test_a_token_is_only_accepted_from_this_computer(setup):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        other = TestClient(main.app, client=("192.168.1.20", 50000))
    r = other.post("/api/connection", json={"token": GOOD_TOKEN}, headers=LOCAL)
    assert r.status_code == 403 and "from this computer" in r.json()["detail"]
    assert other.delete("/api/connection", headers=LOCAL).status_code == 403
    assert not credentials.path().exists()


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "http://127.0.0.1:9999"},                    # another program on this computer
    {"Origin": "null"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
])
def test_other_websites_cannot_connect_disconnect_or_change_anything(setup, headers):
    c = setup["client"]
    r = c.post("/api/connection", json={"token": GOOD_TOKEN}, headers=headers)
    assert r.status_code == 403 and "another website" in r.json()["detail"]
    credentials.save(GOOD_TOKEN)
    assert c.delete("/api/connection", headers=headers).status_code == 403
    assert credentials.path().exists()
    assert c.delete("/api/scoreboard", headers=headers).status_code == 403   # every change, not just tokens


def test_a_wrong_host_name_is_refused(setup):
    r = setup["client"].post("/api/connection", json={"token": GOOD_TOKEN}, headers={"Host": "evil.example"})
    assert r.status_code == 400 and not credentials.path().exists()


def test_a_form_post_cannot_carry_a_token(setup):
    r = setup["client"].post("/api/connection", content=f"token={GOOD_TOKEN}",
                             headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415 and not credentials.path().exists()


def test_reading_the_app_still_works_without_origin(setup):
    assert setup["client"].get("/api/status").status_code == 200


def test_fake_upstox_addresses_must_be_on_this_computer(monkeypatch):
    monkeypatch.setenv("UPSTOX_API_URL", "https://evil.example")
    assert providers.upstox_url("UPSTOX_API_URL", "https://api.upstox.com") == "https://api.upstox.com"
    monkeypatch.setenv("UPSTOX_API_URL", "http://127.0.0.1:5000/")
    assert providers.upstox_url("UPSTOX_API_URL", "https://api.upstox.com") == "http://127.0.0.1:5000"


# --- the public demo -----------------------------------------------------------------------------------

@pytest.fixture
def public(setup, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_DEMO", True)
    monkeypatch.setattr(config, "ENV_PROVIDER", "upstox")           # even if the server's .env has a token
    monkeypatch.setattr(config, "ENV_TOKEN", "eyJfake.server-side-token.sig")
    credentials.apply()
    return setup


def test_the_public_demo_uses_demo_prices_and_reads_no_token(public):
    c = public["client"]
    assert config.PROVIDER == "demo" and config.UPSTOX_TOKEN == ""
    s = c.get("/api/status").json()
    assert s["public_demo"] and s["provider"] == "demo"
    d = c.get("/api/connection").json()
    assert d["public_demo"] and not d["live"] and not d["env_token"]
    with pytest.raises(PermissionError):
        credentials.save(GOOD_TOKEN)


@pytest.mark.parametrize("how", ["connect", "header", "query", "json key", "jwt in text"])
def test_the_public_demo_rejects_any_token_sent_to_it(public, how):
    c = public["client"]
    if how == "connect":
        r = connect(c, GOOD_TOKEN)
    elif how == "header":
        r = c.get("/api/status", headers={"Authorization": f"Bearer {GOOD_TOKEN}"})
    elif how == "query":
        r = c.get(f"/api/status?access_token={GOOD_TOKEN}")
    elif how == "json key":
        r = c.post("/api/scoreboard", json={"symbols": ["TCS"], "upstox_token": "abc"}, headers=LOCAL)
    else:
        r = c.post("/api/paper", json={"symbol": "TCS", "note": f"my token {GOOD_TOKEN}"}, headers=LOCAL)
    assert r.status_code == 403
    assert "never accepts a token" in r.json()["detail"] and GOOD_TOKEN not in r.text
    assert public["rec"].requests == [] and not credentials.path().exists()


def test_the_public_demo_ignores_a_token_file_left_on_the_server(public, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    credentials.save(GOOD_TOKEN)
    monkeypatch.setattr(config, "PUBLIC_DEMO", True)
    assert credentials.load() == "" and credentials.apply() is None and config.PROVIDER == "demo"


def test_the_public_demo_still_works_normally(public):
    c = public["client"]
    assert c.get("/api/quotes?symbols=TCS").status_code == 200
    # the guard reads the body; the endpoint must still receive it whole (saving is refused: see test_public.py)
    r = c.post("/api/backtest", json={"symbol": "TCS", "days": 5, "settings": {"capital": 123456}}, headers=LOCAL)
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["capital"] == 123456


# --- the scoreboard never mixes demo and real prices ------------------------------------------------------

def test_the_scoreboard_pauses_when_the_data_source_changes(setup, monkeypatch):
    b = forward.Scoreboard(lambda *a: None, lambda: None)
    monkeypatch.setattr(config, "PROVIDER", "demo")
    forward.db.set_value("fw_settings", {"interval": "5m", "settings": forward.backtest.settings({}),
                                         "symbols": ["TCS"], "presets": [], "started": "2026-12-01T09:15:00+05:30",
                                         "provider": "demo"})
    monkeypatch.setattr(config, "PROVIDER", "upstox")
    assert b.step() == {"processed": 0}
    assert "started on made-up demo prices" in b.errors["All stocks"] and "Reset" in b.errors["All stocks"]
