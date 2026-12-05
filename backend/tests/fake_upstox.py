"""A pretend Upstox for tests. Accepts only GOOD_TOKEN (made up). Never talks to the real Upstox.

Use it in-process (mock_client(), an httpx client) or as a real HTTP server on this computer (FakeUpstox().start()).
It records every request so tests can check that a token only ever travels in the Authorization header.
"""
import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx

GOOD_TOKEN = "eyJfake.GOOD-test-token-not-real.signature0123456789"
BAD_TOKEN = "eyJfake.WRONG-test-token-not-real.signature9876543210"
SYMBOLS = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "ITC", "LT", "AXISBANK", "BHARTIARTL"]
NIFTY = 24123.45


def respond(path: str, query: dict, auth: str) -> tuple[int, bytes, str]:
    """(status, body, content type) for one GET."""
    if path.endswith("/market-quote/instruments/exchange/NSE.json.gz"):
        items = [{"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": s, "name": f"{s} Ltd (fake)",
                  "instrument_key": f"NSE_EQ|FAKE{i:04d}"} for i, s in enumerate(SYMBOLS)]
        return 200, gzip.compress(json.dumps(items).encode()), "application/gzip"
    if auth != f"Bearer {GOOD_TOKEN}":
        body = {"status": "error", "errors": [{"errorCode": "UDAPI100050", "message": "Invalid token used to access API"}]}
        return 401, json.dumps(body).encode(), "application/json"
    if path.endswith("/market-quote/ltp"):
        keys = (query.get("instrument_key") or [""])[0].split(",")
        data = {}
        for k in keys:
            price = NIFTY if k == "NSE_INDEX|Nifty 50" else 1000.0 + 10 * (sum(map(ord, k)) % 50)
            data[k.replace("|", ":")] = {"last_price": price, "instrument_token": k, "cp": price - 5}
        return 200, json.dumps({"status": "success", "data": data}).encode(), "application/json"
    if path.endswith("/market/holidays"):
        return 200, json.dumps({"status": "success", "data": []}).encode(), "application/json"
    if "/historical-candle/" in path:
        return 200, json.dumps({"status": "success", "data": {"candles": []}}).encode(), "application/json"
    return 404, json.dumps({"status": "error", "errors": [{"message": "not in the fake"}]}).encode(), "application/json"


class Recorder:
    def __init__(self):
        self.requests: list[dict] = []

    def note(self, url: str, auth: str):
        self.requests.append({"url": url, "auth": auth})


def mock_client(recorder: Recorder | None = None, fail: int | None = None) -> httpx.Client:
    """An httpx client whose 'Upstox' is respond(). fail=503 makes every call fail with that status."""
    def handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        if recorder:
            recorder.note(str(request.url), auth)
        if fail:
            return httpx.Response(fail, json={"status": "error", "errors": [{"message": "fake outage"}]})
        status, body, kind = respond(request.url.path, parse_qs(request.url.query.decode()), auth)
        return httpx.Response(status, content=body, headers={"content-type": kind})
    return httpx.Client(transport=httpx.MockTransport(handler))


class FakeUpstox:
    """respond() served over real HTTP on 127.0.0.1 (for the browser tests)."""

    def __init__(self):
        self.recorder = Recorder()

    def start(self):
        recorder = self.recorder

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                u = urlparse(self.path)
                auth = self.headers.get("Authorization", "")
                recorder.note(self.path, auth)
                status, body, kind = respond(u.path, parse_qs(u.query), auth)
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self
