"""The Upstox Analytics Token saved from the "Connect live data" screen.

* Kept in its own file, `.tradelab/upstox_token` (git-ignored), readable and writable only by you (mode 600, in a
  folder with mode 700). Not in .env, so connecting never rewrites your settings file.
* Never logged, never sent back to the browser, never put in an error message or a URL.
* An existing .env setup (DATA_PROVIDER=upstox + UPSTOX_ANALYTICS_TOKEN) keeps working. A token saved here wins.
* On the public demo (PUBLIC_DEMO=1) no token is ever read, saved or accepted.
Tests point TRADELAB_SECRETS_DIR at a temporary folder so they never touch a real token.
"""
import os
import re
import threading
from pathlib import Path

from . import config

# Upstox tokens are JWTs: letters, digits, dots, dashes and underscores.
TOKEN_RE = re.compile(r"^[A-Za-z0-9._\-]{20,4096}$")
_lock = threading.Lock()


def folder() -> Path:
    return Path(os.environ.get("TRADELAB_SECRETS_DIR") or config.ROOT / ".tradelab")


def path() -> Path:
    return folder() / "upstox_token"


def format_problem(token: str) -> str:
    """A plain sentence if the text cannot be a token, else ''. Never repeats the text itself."""
    if not token:
        return "Paste your Upstox Analytics Token first."
    if any(c.isspace() for c in token):
        return "The token has spaces or line breaks in it. Copy it again with the copy icon in Upstox and paste it."
    if len(token) < 20:
        return "That is too short to be an Upstox Analytics Token. Copy the whole token with the copy icon in Upstox."
    if len(token) > 4096:
        return "That is too long to be an Upstox Analytics Token."
    if not TOKEN_RE.match(token):
        return "That does not look like an Upstox Analytics Token (it should only have letters, digits, dots, - and _)."
    return ""


def load() -> str:
    """The saved token, or '' if there is none (or it is damaged). Tightens loose file permissions."""
    if config.PUBLIC_DEMO:
        return ""
    p = path()
    try:
        if p.stat().st_mode & 0o077:
            os.chmod(p, 0o600)
        text = p.read_text().strip()
    except OSError:
        return ""
    return text if TOKEN_RE.match(text) else ""


def save(token: str) -> None:
    if config.PUBLIC_DEMO:
        raise PermissionError("The public demo never stores a token.")
    with _lock:
        d = folder()
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        tmp = d / ".upstox_token.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path())           # atomic: never a half-written token


def delete() -> bool:
    """Delete the saved token. True if there was one."""
    with _lock:
        try:
            path().unlink()
            return True
        except FileNotFoundError:
            return False


def active() -> tuple[str, str, str | None]:
    """(data provider, token, where the token came from: 'app', 'env' or None)."""
    if config.PUBLIC_DEMO:
        return "demo", "", None
    saved = load()
    if saved:
        return "upstox", saved, "app"
    if config.ENV_PROVIDER == "upstox" and config.ENV_TOKEN:
        return "upstox", config.ENV_TOKEN, "env"
    return config.ENV_PROVIDER, config.ENV_TOKEN if config.ENV_PROVIDER == "upstox" else "", None


def apply() -> str | None:
    """Make the running app use the active token. Returns its source."""
    provider, token, source = active()
    config.PROVIDER, config.UPSTOX_TOKEN = provider, token
    return source


def describe() -> dict:
    """What the browser may know: never the token itself."""
    provider, _, source = active()
    return {"public_demo": config.PUBLIC_DEMO, "provider": provider, "live": provider == "upstox",
            "source": source, "can_disconnect": source == "app",
            "env_token": bool(config.ENV_PROVIDER == "upstox" and config.ENV_TOKEN) and not config.PUBLIC_DEMO}
