"""Shared test setup. Tests never use the owner's real tokens or send real messages."""
import pytest


@pytest.fixture(autouse=True)
def no_real_alerts(monkeypatch):
    # .env may switch Telegram on with a real token; tests must never send anything real.
    monkeypatch.setenv("TELEGRAM_ALERTS", "off")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    monkeypatch.setenv("TELEGRAM_API", "http://127.0.0.1:9")  # nothing listens here
