"""Shared test setup. Tests never use the owner's real tokens or send real messages."""
import os
import tempfile

import pytest

# Before any app module is imported (config reads .env with setdefault, so these win over .env):
# demo data, no token from .env, a private empty token folder (never the real .tradelab/), no public mode,
# and no real Upstox. Tests that need "Upstox" use a fake one (fake_upstox.py) and say so.
os.environ["DATA_PROVIDER"] = "demo"
os.environ["UPSTOX_ANALYTICS_TOKEN"] = ""
os.environ["TRADELAB_SECRETS_DIR"] = tempfile.mkdtemp(prefix="tradelab-test-secrets-")
os.environ.pop("PUBLIC_DEMO", None)
os.environ.pop("UPSTOX_API_URL", None)
os.environ.pop("UPSTOX_ASSETS_URL", None)


@pytest.fixture(autouse=True)
def no_real_alerts(monkeypatch):
    # .env may switch Telegram on with a real token; tests must never send anything real.
    monkeypatch.setenv("TELEGRAM_ALERTS", "off")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    monkeypatch.setenv("TELEGRAM_API", "http://127.0.0.1:9")  # nothing listens here


@pytest.fixture(autouse=True)
def private_token_folder(tmp_path, monkeypatch):
    """Each test gets its own empty token folder."""
    monkeypatch.setenv("TRADELAB_SECRETS_DIR", str(tmp_path / "secrets"))


@pytest.fixture(autouse=True)
def no_leftover_background_threads():
    """An API call can start the scoreboard's 15-second loop or the live feed. Stop them after each test, or they
    keep writing into the next test's database (config.DB_PATH is shared) and change its numbers."""
    yield
    from app import feed, forward
    if forward._board is not None:
        forward._board.stop()
        forward._board = None
    f = feed.current()
    if f is not None:
        f.stop()
        feed.set_current(None)
