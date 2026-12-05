"""Browser tests: start a private TradeLab server on demo data and drive it with Chromium.

Run: cd backend && ../.venv/bin/python -m pytest tests_e2e
Needs: pip install -r requirements-dev.txt, `python -m playwright install chromium`, and a built frontend.
"""
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
BROWSERS = ROOT / ".venv" / "ms-playwright"
if BROWSERS.exists():
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(BROWSERS))

sync_api = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed (requirements-dev.txt)")
if not (ROOT / "frontend" / "dist" / "index.html").exists():
    pytest.skip("Frontend is not built (cd frontend && npm run build)", allow_module_level=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from fake_upstox import FakeUpstox  # noqa: E402

FAKE_UPSTOX = FakeUpstox().start()   # a pretend Upstox on this computer; accepts only fake_upstox.GOOD_TOKEN


def start_server(tmp_path_factory, extra=None):
    port = free_port()
    env = {**os.environ, "DATA_PROVIDER": "demo", "DB_PATH": str(tmp_path_factory.mktemp("db") / "e2e.db"),
           # never the real token: an empty private folder, a fake Upstox on this computer, no public mode
           "TRADELAB_SECRETS_DIR": str(tmp_path_factory.mktemp("secrets")), "PUBLIC_DEMO": "",
           "UPSTOX_ANALYTICS_TOKEN": "", "UPSTOX_API_URL": FAKE_UPSTOX.url, "UPSTOX_ASSETS_URL": FAKE_UPSTOX.url,
           # never send real alerts from tests, whatever .env says
           "TELEGRAM_ALERTS": "off", "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": "", "TELEGRAM_API": "http://127.0.0.1:9",
           **(extra or {})}
    log = tmp_path_factory.mktemp("log") / "server.log"
    out = open(log, "wb")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=ROOT / "backend", env=env, stdout=out, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(url + "/api/status", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        proc.kill()
        pytest.fail("Test server did not start: " + log.read_text()[-2000:])
    return proc, url, log


def stop_server(proc):
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    proc, url, log = start_server(tmp_path_factory)
    yield url
    stop_server(proc)


@pytest.fixture(scope="session")
def public_server(tmp_path_factory):
    """The public demo website: PUBLIC_DEMO=1."""
    # every browser test comes from 127.0.0.1, so the per-visitor limits are raised here (tests/test_public.py
    # checks the limits themselves)
    proc, url, log = start_server(tmp_path_factory, {"PUBLIC_DEMO": "1", "PUBLIC_RATE_PER_MINUTE": "100000",
                                                     "PUBLIC_HEAVY_PER_MINUTE": "100000", "PUBLIC_MAX_BUSY": "50"})
    yield url
    stop_server(proc)


@pytest.fixture
def local_server(tmp_path_factory):
    """A fresh local app with its own empty token folder (for connecting and disconnecting), and its log."""
    proc, url, log = start_server(tmp_path_factory)
    yield url, log
    stop_server(proc)


@pytest.fixture(scope="session")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # browser binary not downloaded
            pytest.skip(f"Chromium is not installed: {e}")
        yield b
        b.close()


class Page:
    """A page that records console errors and uncaught exceptions."""

    def __init__(self, page):
        self.page, self.errors, self.http_4xx = page, [], []
        page.on("console", self._console)
        page.on("pageerror", lambda e: self.errors.append(str(e)))

    def _console(self, m):
        if m.type != "error":
            return
        # Chrome logs every 4xx response as a console error. Those are expected when a test sends bad
        # input on purpose, so keep them apart; anything else (5xx, JS errors) is a real error.
        if re.match(r"Failed to load resource: the server responded with a status of 4\d\d", m.text):
            self.http_4xx.append(m.text)
        else:
            self.errors.append(m.text)


@pytest.fixture(params=[1440, 390], ids=["laptop", "phone"])
def app(request, browser, server):
    ctx = browser.new_context(viewport={"width": request.param, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(20000)
    wrapped = Page(page)
    wrapped.width, wrapped.url = request.param, server
    yield wrapped
    ctx.close()


def open_page(browser, url, width=1440):
    ctx = browser.new_context(viewport={"width": width, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(20000)
    wrapped = Page(page)
    wrapped.width, wrapped.url, wrapped.ctx = width, url, ctx
    return wrapped


@pytest.fixture(params=[1440, 390], ids=["laptop", "phone"])
def public_app(request, browser, public_server):
    p = open_page(browser, public_server, request.param)
    yield p
    p.ctx.close()


@pytest.fixture(params=[1440, 390], ids=["laptop", "phone"])
def connect_app(request, browser, local_server):
    url, log = local_server
    p = open_page(browser, url, request.param)
    p.log = log
    yield p
    p.ctx.close()
