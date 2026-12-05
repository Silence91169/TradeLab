"""Optional Telegram alerts. OFF unless TELEGRAM_ALERTS=on and a bot token and chat id are in .env.

The token is a secret: it is never logged, never returned by the API and never put in an error message.
Messages say what the user's own rule shows. They are not advice and nothing is ever traded.
"""
import logging
import os

import httpx

from . import config

log = logging.getLogger("tradelab")
# httpx logs every request URL at INFO, and a Telegram URL contains the bot token: keep those logs quiet.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)
_sent: set[str] = set()  # each alert once per server run


def settings() -> dict:
    from . import config   # the public demo never sends alerts: they would go to the owner's chat
    return {"on": not config.PUBLIC_DEMO and
            os.environ.get("TELEGRAM_ALERTS", "off").strip().lower() in ("on", "1", "true", "yes"),
            "token": os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
            "chat": os.environ.get("TELEGRAM_CHAT_ID", "").strip(),
            "base": os.environ.get("TELEGRAM_API", "https://api.telegram.org").rstrip("/")}


def status() -> dict:
    s = settings()
    return {"enabled": s["on"] and bool(s["token"]) and bool(s["chat"]), "switched_on": s["on"],
            "token_set": bool(s["token"]), "chat_set": bool(s["chat"])}


class AlertError(Exception):
    pass


def send(text: str, client: httpx.Client | None = None) -> None:
    """Send one message. Raises AlertError with a message that never contains the token."""
    s = settings()
    if not (s["on"] and s["token"] and s["chat"]):
        raise AlertError("Telegram alerts are off. Set TELEGRAM_ALERTS=on, TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID "
                         "in .env and restart (see README).")
    http = client or httpx.Client(timeout=10)
    try:
        r = http.post(f"{s['base']}/bot{s['token']}/sendMessage", json={"chat_id": s["chat"], "text": text[:4000]})
    except httpx.HTTPError as e:
        raise AlertError(f"Could not reach Telegram ({e.__class__.__name__}).") from None
    if r.status_code != 200:
        hint = {401: "the bot token is wrong", 400: "the chat id is wrong or the bot was never messaged",
                403: "the bot is blocked in that chat", 429: "too many messages, wait a minute"}.get(r.status_code, "")
        raise AlertError(f"Telegram refused the message ({r.status_code}{': ' + hint if hint else ''}).")


def once(key: str, text: str, client: httpx.Client | None = None) -> bool:
    """Send an alert only if it is on and this exact alert was not sent before. Never raises."""
    if not status()["enabled"] or key in _sent:
        return False
    _sent.add(key)
    try:
        send(text, client)
        return True
    except AlertError as e:
        log.warning("Telegram alert not sent: %s", e)  # the message never contains the token
        return False


def signal_text(row: dict, demo: bool) -> str:
    words = {"BUY": "says BUY", "SHORT": "says SELL SHORT"}.get(row["action"], row["action"])
    lines = [f"TradeLab: your rule {words} {row['symbol']} at {row['price']}"]
    if row.get("stop"):
        lines.append(f"Stop {row['stop']}" + (f", target {row['target']}" if row.get("target") else ""))
    if demo:
        lines.append("DEMO DATA: made-up prices.")
    lines.append("Not advice. Nothing was traded.")
    return "\n".join(lines)


_ = config  # .env is loaded by config before these settings are read
