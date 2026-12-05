"""The public demo website (PUBLIC_DEMO=1): nothing shared is written, everything is limited, runs are private,
errors say nothing internal, and security headers are on. The app on your own computer must not change."""
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from fnmatch import fnmatch
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import backtest, config, credentials, finder, jobs, main, public, sample

ROOT = Path(__file__).resolve().parents[2]
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
# Exactly what a visitor may change. A new write route must be refused, or added here on purpose.
EXPECTED_ALLOWED = {("POST", "/api/backtest"), ("POST", "/api/chart"), ("POST", "/api/optimize"),
                    ("POST", "/api/compare"), ("POST", "/api/finder"), ("POST", "/api/across"),
                    ("POST", "/api/scan"), ("POST", "/api/screen"), ("POST", "/api/size"),
                    ("DELETE", "/api/jobs/{job_id}")}
# Realistic, valid bodies, so a refusal is the public rule and not a validation error.
BODIES = {
    ("POST", "/api/paper"): {"symbol": "TCS", "qty": 1, "side": "LONG"},
    ("PUT", "/api/paper/rules"): {"daily_loss_limit": 100, "max_trades": 3},
    ("POST", "/api/paper/{trade_id}/close"): {},
    ("POST", "/api/import"): {"symbol": "TCS", "interval": "5m", "text": "ts,open,high,low,close,volume\n"},
    ("POST", "/api/strategies"): {"name": "mine", "strategy": "ema_cross"},
    ("DELETE", "/api/strategies/{name:path}"): None,
    ("POST", "/api/scoreboard"): {"symbols": ["TCS"], "presets": ["orb"]},
    ("POST", "/api/scoreboard/step"): {},
    ("DELETE", "/api/scoreboard"): None,
    ("POST", "/api/alerts/test"): {},
    ("POST", "/api/connection"): {"token": "x" * 30},
    ("DELETE", "/api/connection"): None,
}


def write_routes():
    for r in main.app.routes:
        if isinstance(r, APIRoute):
            for m in sorted(r.methods & UNSAFE):
                yield m, r.path


def fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


def rows_saved(db: Path) -> dict:
    if not db.exists():
        return {}
    with sqlite3.connect(db) as con:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {n: con.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names
                if con.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0]}


@pytest.fixture(autouse=True)
def fresh_limits():
    public.limits.clear()
    public.busy["now"] = 0
    jobs._jobs.clear()
    yield
    for j in list(jobs._jobs.values()):
        j.cancel()
    jobs._jobs.clear()
    public.limits.clear()
    public.busy["now"] = 0


@pytest.fixture
def local(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    monkeypatch.setattr(config, "ENV_PROVIDER", "demo")
    monkeypatch.setattr(config, "ENV_TOKEN", "")
    credentials.apply()
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture
def pub(local, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_DEMO", True)
    credentials.apply()
    return TestClient(main.app, raise_server_exceptions=False)


def stranger():
    """Another visitor: no cookie of the first one."""
    return TestClient(main.app, raise_server_exceptions=False)


# --- 1. nothing shared is written ---------------------------------------------------------------------------

def test_the_allowed_list_is_exactly_the_read_test_compare_routes():
    allowed = {(m, p) for m, p in write_routes() if public.allowed(m, fill(p))}
    assert allowed == EXPECTED_ALLOWED


def test_every_write_route_is_refused_on_the_public_demo(pub):
    refused = []
    for m, p in write_routes():
        if (m, p) in EXPECTED_ALLOWED:
            continue
        body = BODIES.get((m, p), {})
        r = pub.request(m, fill(p), json=body) if body is not None else pub.request(m, fill(p))
        assert r.status_code == 403, (m, p, r.status_code, r.text)
        words = r.json()["detail"]
        assert ("Available when you run it yourself" in words or "never accepts a token" in words), (m, p, words)
        refused.append((m, p))
    # the writes the task names are all among them
    for must in [("POST", "/api/paper"), ("PUT", "/api/paper/rules"), ("POST", "/api/paper/{trade_id}/close"),
                 ("POST", "/api/import"), ("POST", "/api/strategies"), ("DELETE", "/api/strategies/{name:path}"),
                 ("POST", "/api/scoreboard"), ("DELETE", "/api/scoreboard"), ("POST", "/api/scoreboard/step"),
                 ("POST", "/api/alerts/test"), ("POST", "/api/connection"), ("DELETE", "/api/connection")]:
        assert must in refused, must
    assert rows_saved(config.DB_PATH) == {}


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_any_other_change_is_refused_too(pub, method):
    for path in ("/api/paper", "/api/whatever", "/api/backtest/x", "/api/jobs", "/"):
        if method == "POST" and path == "/api/backtest/x":
            continue
        r = pub.request(method, path, json={})
        assert r.status_code == 403 and "run it yourself" in r.text, (method, path, r.status_code)


def test_reading_testing_and_comparing_still_work_and_save_nothing(pub):
    spec = {"strategy": "ema_cross", "symbol": "TCS", "days": 10, "interval": "5m"}
    assert pub.post("/api/backtest", json=spec).status_code == 200
    assert pub.post("/api/chart", json=spec).status_code == 200
    assert pub.post("/api/optimize", json={**spec, "days": 20, "grid": {"fast": [5, 9]}}).status_code == 200
    assert pub.post("/api/compare", json={"symbol": "TCS", "days": 10, "items": [
        {"strategy": "ema_cross"}, {"strategy": "orb"}]}).status_code == 200
    assert pub.post("/api/scan", json={"symbols": ["TCS", "INFY"]}).status_code == 200
    assert pub.post("/api/screen", json={"conditions": [{"left": {"type": "close"}, "op": ">",
                                                         "right": {"type": "value", "value": 1}}],
                                         "symbols": ["TCS"]}).status_code == 200
    assert pub.post("/api/size", json={"capital": 1e5, "risk_pct": 1, "entry": 100, "stop": 99}).status_code == 200
    job = pub.post("/api/finder", json={"symbol": "TCS", "interval": "1d", "days": 120,
                                        "settings": {"product": "delivery"}}).json()["job"]
    for _ in range(200):
        v = pub.get(f"/api/jobs/{job}").json()
        if v["state"] != "running":
            break
        time.sleep(0.1)
    assert v["state"] == "done", v
    for path in ("/api/status", "/api/meta", "/api/candles?symbol=TCS", "/api/paper", "/api/strategies",
                 "/api/paper/rules", "/api/data-check?symbol=TCS", "/api/feed", "/api/alerts"):
        assert pub.get(path).status_code == 200, path
    assert rows_saved(config.DB_PATH) == {}


def test_the_public_demo_uses_its_own_empty_database_and_sends_no_alerts(tmp_path):
    code = ("from app import config, notify; import os; "
            "print(config.DB_PATH); print(notify.settings()['on']); print(config.PUBLIC_HOSTS)")
    env = {"PATH": "/usr/bin:/bin", "PUBLIC_DEMO": "1", "TELEGRAM_ALERTS": "on", "RENDER_EXTERNAL_HOSTNAME": "x.onrender.com",
           "PUBLIC_HOSTS": "demo.example.org", "TRADELAB_SECRETS_DIR": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "backend", env=env, capture_output=True, text=True,
                         check=True).stdout.splitlines()
    assert out[0] != str(ROOT / "backend" / "tradelab.db") and "tradelab-public-" in out[0]
    assert out[1] == "False"
    assert out[2] == "['demo.example.org', 'x.onrender.com']"


# --- the app on your own computer is unchanged --------------------------------------------------------------

def test_at_home_saving_still_works_and_nothing_is_limited(local):
    assert local.post("/api/strategies", json={"name": "mine", "strategy": "ema_cross"}).status_code == 200
    assert local.put("/api/paper/rules", json={"daily_loss_limit": 100, "max_trades": 3}).status_code == 200
    assert local.post("/api/backtest", json={"strategy": "ema_cross", "symbol": "TCS", "days": 61}).status_code == 200
    r = local.get("/api/status")
    assert "content-security-policy" not in r.headers and "set-cookie" not in r.headers
    for path in ("/docs", "/openapi.json"):
        assert local.get(path).status_code == 200


# --- 2. limits ---------------------------------------------------------------------------------------------

def test_days_are_limited(pub):
    r = pub.post("/api/backtest", json={"strategy": "ema_cross", "symbol": "TCS", "days": public.MAX_DAYS + 1})
    assert r.status_code == 400 and f"up to {public.MAX_DAYS} days" in r.json()["detail"]
    for path, body in [("/api/chart", {"days": 61}), ("/api/compare", {"days": 61, "items": [{}, {}]}),
                       ("/api/optimize", {"days": 61, "grid": {"fast": [5]}}), ("/api/finder", {"days": 61}),
                       ("/api/across", {"days": 61, "symbols": ["TCS"]})]:
        r = pub.post(path, json={"symbol": "TCS", **body})
        assert r.status_code == 400 and "public demo allows up to" in r.text, path
    assert pub.get("/api/candles?symbol=TCS&days=61").status_code == 400
    ok = pub.post("/api/backtest", json={"strategy": "ema_cross", "symbol": "TCS", "interval": "1d", "days": 400,
                                         "settings": {"product": "delivery"}})
    assert ok.status_code == 200      # daily candles are cheap


def test_stocks_are_limited(pub):
    many = [f"S{i}" for i in range(public.MAX_STOCKS + 1)]
    for path, body in [("/api/scan", {"symbols": many}), ("/api/across", {"symbols": many}),
                       ("/api/screen", {"symbols": many, "conditions": [{"left": {"type": "close"}, "op": ">",
                                                                          "right": {"type": "value", "value": 1}}]})]:
        r = pub.post(path, json=body)
        assert r.status_code == 400 and f"up to {public.MAX_STOCKS} stocks" in r.text, path


def test_big_requests_are_refused(pub):
    r = pub.post("/api/backtest", json={"strategy": "ema_cross", "custom": {"x": "a" * (public.MAX_BODY + 10)}})
    assert r.status_code == 413 and "too big" in r.text

    def chunks():
        yield b'{"strategy": "ema_cross"}'
    r = pub.post("/api/backtest", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 411


def test_the_size_is_checked_before_the_body_is_read(pub):
    # this body also carries a token: a 413 (not the token refusal) shows nothing read it first
    r = pub.post("/api/backtest", json={"token": "eyJabc.defghijk.lmn", "pad": "a" * (public.MAX_BODY + 10)})
    assert r.status_code == 413


def test_too_many_requests_are_slowed_down(pub, monkeypatch):
    monkeypatch.setattr(public, "RATE", 5)
    codes = [pub.get("/api/status").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    r = pub.get("/api/status")
    assert int(r.headers["retry-after"]) >= 1 and "Too many requests" in r.json()["detail"]
    assert pub.get("/healthz").status_code == 200        # the health check is not an API request


def test_heavy_requests_have_their_own_lower_limit_and_a_busy_limit(pub, monkeypatch):
    monkeypatch.setattr(public, "HEAVY_RATE", 2)
    body = {"strategy": "ema_cross", "symbol": "TCS", "days": 5}
    assert [pub.post("/api/backtest", json=body).status_code for _ in range(3)] == [200, 200, 429]
    assert pub.get("/api/status").status_code == 200     # light requests still work
    public.limits.clear()
    public.busy["now"] = public.MAX_BUSY
    r = pub.post("/api/backtest", json=body)
    assert r.status_code == 503 and "busy" in r.json()["detail"]


def test_the_visitor_address_comes_from_the_trusted_proxy_only(monkeypatch):
    class Req:
        def __init__(self, xff):
            self.headers = {"x-forwarded-for": xff} if xff else {}
            self.client = type("C", (), {"host": "10.0.0.1"})()
    monkeypatch.setattr(public, "PROXY_HOPS", 0)
    assert public.client_ip(Req("6.6.6.6, 1.2.3.4")) == "10.0.0.1"      # no proxy: the header is ignored
    monkeypatch.setattr(public, "PROXY_HOPS", 1)
    assert public.client_ip(Req("6.6.6.6, 1.2.3.4")) == "1.2.3.4"       # made-up entries on the left are ignored
    assert public.client_ip(Req(None)) == "10.0.0.1"
    monkeypatch.setattr(public, "PROXY_HOPS", 2)
    assert public.client_ip(Req("6.6.6.6, 1.2.3.4, 5.5.5.5")) == "1.2.3.4"


# --- jobs: private to their visitor, limited, time-boxed -------------------------------------------------------

@pytest.fixture
def slow_finder(monkeypatch):
    release = threading.Event()

    def find(df, interval, settings, symbol, job):
        while not release.is_set():
            job.progress(0, 1, "working")
            time.sleep(0.01)
        return {"ok": True}
    monkeypatch.setattr(finder, "find", find)
    yield release
    release.set()


FINDER = {"symbol": "TCS", "interval": "1d", "days": 120, "settings": {"product": "delivery"}}


def test_one_visitor_cannot_see_or_stop_another_visitors_run(pub, slow_finder):
    job = pub.post("/api/finder", json=FINDER).json()["job"]
    assert not re.match(r"^finder-\d+$", job) and len(job) > 20            # not guessable by counting
    other = stranger()
    for r in (other.get(f"/api/jobs/{job}"), other.delete(f"/api/jobs/{job}")):
        assert r.status_code == 400 and "not known" in r.json()["detail"]
    assert pub.get(f"/api/jobs/{job}").json()["state"] == "running"     # still running: the stranger did nothing
    assert pub.delete(f"/api/jobs/{job}").status_code == 200            # its owner can stop it


def test_one_long_run_per_visitor_and_a_few_in_total(pub, slow_finder, monkeypatch):
    monkeypatch.setattr(public, "MAX_JOBS", 2)
    assert pub.post("/api/finder", json=FINDER).status_code == 200
    r = pub.post("/api/across", json={"symbols": ["TCS"], "days": 5})
    assert r.status_code == 429 and "already have a long run" in r.json()["detail"]
    b = stranger()
    assert b.post("/api/finder", json=FINDER).status_code == 200
    r = stranger().post("/api/finder", json=FINDER)
    assert r.status_code == 429 and "busy with other visitors" in r.json()["detail"]


def test_a_long_run_is_stopped_after_its_time():
    def forever(job):
        while True:
            job.progress(0, 1)
            time.sleep(0.01)
    job = jobs.start("test", forever, seconds=0.05)
    for _ in range(100):
        if job.state != "running":
            break
        time.sleep(0.02)
    assert job.state == "cancelled" and "Stopped after" in job.message


def test_the_visitor_cookie_is_random_and_private(pub):
    r = pub.get("/api/status")
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{public.COOKIE}=") and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "Secure" not in cookie
    assert "Secure" in stranger().get("/api/status", headers={"x-forwarded-proto": "https"}).headers["set-cookie"]
    assert "set-cookie" not in pub.get("/api/status").headers           # kept, not renewed


# --- docs, errors, headers --------------------------------------------------------------------------------------

def test_api_docs_are_hidden(pub):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert pub.get(path).status_code == 404


def test_internal_errors_say_nothing_internal(pub, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("/Users/someone/secret/path exploded")
    monkeypatch.setattr(backtest, "run", boom)
    r = pub.post("/api/backtest", json={"strategy": "ema_cross", "symbol": "TCS", "days": 5})
    assert r.status_code == 500 and r.json()["detail"] == public.INTERNAL and "secret" not in r.text
    monkeypatch.setattr(finder, "find", boom)
    job = pub.post("/api/finder", json=FINDER).json()["job"]
    for _ in range(100):
        v = pub.get(f"/api/jobs/{job}").json()
        if v["state"] != "running":
            break
        time.sleep(0.02)
    assert v["state"] == "error" and v["error"] == public.INTERNAL


def test_security_headers_on_every_answer(pub):
    for r in (pub.get("/api/status"), pub.post("/api/paper", json={}), pub.get("/api/nothing-here"),
              pub.get("/healthz")):
        h = r.headers
        assert "frame-ancestors 'none'" in h["content-security-policy"] and "script-src 'self'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "no-referrer" and "camera=()" in h["permissions-policy"]
        assert "strict-transport-security" not in h
    assert pub.get("/api/status").headers["cache-control"] == "no-store"
    https = pub.get("/api/status", headers={"x-forwarded-proto": "https"})
    assert https.headers["strict-transport-security"].startswith("max-age=")


# --- the sample scoreboard --------------------------------------------------------------------------------------

def test_the_public_scoreboard_is_the_labelled_sample(pub):
    v = pub.get("/api/scoreboard").json()
    assert v["running"] and "made-up demo prices" in v["sample"]["words"] and "Not live" in v["sample"]["words"]
    assert [r["rank"] for r in v["rows"]] == list(range(1, len(v["rows"]) + 1))
    assert len(pub.get("/api/scoreboard?top=5").json()["rows"]) == 5
    top = v["rows"][0]["preset"]
    assert {t["preset"] for t in pub.get(f"/api/scoreboard/trades?preset={top}").json()} == {top}
    assert pub.get("/api/scoreboard/daily").json()
    csv = pub.get("/api/scoreboard/daily.csv")
    assert csv.status_code == 200 and csv.text.startswith("date,strategy")


def test_the_sample_adds_up():
    v, daily = sample.view(), sample.daily()
    assert v["settings"]["symbols"] == sample.label()["stocks"]
    by_preset: dict = {}
    for d in daily:
        by_preset[d["preset"]] = round(by_preset.get(d["preset"], 0) + d["result"], 2)
    for r in v["rows"]:
        assert r["closed_result"] == pytest.approx(by_preset.get(r["preset"], 0), abs=0.05), r["preset"]
        assert r["open_trades"] == 0                       # whole days: every intraday trade was closed
    assert v["rows"] == sorted(v["rows"], key=lambda r: -r["result"])


def test_at_home_the_scoreboard_is_your_own_not_the_sample(local):
    v = local.get("/api/scoreboard").json()
    assert "sample" not in v and v["running"] is False


def test_the_sample_is_made_by_the_real_scoreboard_on_demo_prices():
    code = ("import json, sys; sys.path.insert(0, 'tools'); import make_sample_scoreboard as m; "
            "d = m.build(['TCS'], 1, ['orb']); print(json.dumps({'s': d['sample'], 'n': len(d['view']['rows']), "
            "'p': [r['preset'] for r in d['view']['rows']]}))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "backend", capture_output=True, text=True,
                         timeout=300, env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())})
    assert out.returncode == 0, out.stderr[-2000:]
    d = json.loads(out.stdout.strip().splitlines()[-1])
    assert d["p"] == ["orb"] and d["s"]["days"] == 1 and "made-up demo prices" in d["s"]["words"]


# --- 3. the strategy suggestion template ---------------------------------------------------------------------

def test_the_issue_form_has_the_fields_the_suggest_link_fills():
    form = (ROOT / ".github" / "ISSUE_TEMPLATE" / "strategy_suggestion.yml").read_text()
    assert form.startswith("name:") and "\ndescription:" in form and "\nbody:" in form
    ids = set(re.findall(r"^\s+id: (\w+)$", form, re.M))
    page = (ROOT / "frontend" / "src" / "MyStrategy.jsx").read_text()
    link = page[page.index("new URLSearchParams({"):page.index("if (result)")]
    keys = set(re.findall(r"^\s+(\w+):", link, re.M)) - {"template", "title"}
    assert keys and keys <= ids and "results" in ids
    assert "template: 'strategy_suggestion.yml'" in page
    assert "eval(" not in page and "new Function" not in page


# --- 4. Docker --------------------------------------------------------------------------------------------------

def docker_context() -> set[str]:
    """Files `docker build` would send, using .dockerignore's rule: the last matching line wins, and a line that
    matches a folder also matches everything in it."""
    rules = []
    for line in (ROOT / ".dockerignore").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rules.append((line.startswith("!"), line.lstrip("!").rstrip("/")))

    def matches(pattern, path):
        parts = path.split("/")
        prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
        if pattern.startswith("**/"):
            tail = pattern[3:]
            return any(fnmatch(p.split("/")[-1], tail) or fnmatch(p, tail) for p in prefixes)
        return any(fnmatch(p, pattern) and p.count("/") == pattern.count("/") for p in prefixes)

    sent = set()
    for f in ROOT.rglob("*"):
        rel = f.relative_to(ROOT).as_posix()
        if not f.is_file() or rel.startswith((".git/", ".venv/", "frontend/node_modules/")):
            continue
        keep = True
        for include, pattern in rules:
            if matches(pattern, rel):
                keep = include
        if keep:
            sent.add(rel)
    return sent


def test_docker_gets_no_secrets_databases_or_private_notes():
    sent = docker_context()
    for must in ("Dockerfile", "backend/requirements.txt", "backend/app/main.py", "backend/app/sample_scoreboard.json",
                 "frontend/package.json", "frontend/package-lock.json", "frontend/src/App.jsx", "frontend/index.html"):
        assert must in sent, must
    bad = [f for f in sent if f.endswith((".db", ".sqlite", ".csv")) or "/.env" in f"/{f}" or ".tradelab" in f
           or f.split("/")[-1] in {"CLAUDE.md", "GUIDE.md", "UI_PROMPT.md", "BUILD_PROMPT.md", "BUILD2_PROMPT.md",
                                   "PROGRESS.md", "REVIEW.md"} or "__pycache__" in f or "/dist/" in f]
    assert bad == []
    assert not any(f.startswith(("backend/tests", ".run/", "screenshots/", "docs/")) for f in sent)


def test_the_dockerfile_builds_the_dashboard_and_serves_the_public_demo_on_port():
    d = (ROOT / "Dockerfile").read_text()
    assert "npm run build" in d and "COPY --from=web /src/frontend/dist frontend/dist" in d
    assert "PUBLIC_DEMO=1" in d and "DATA_PROVIDER=demo" in d
    assert '--host 0.0.0.0 --port \\"${PORT:-10000}\\"' in d
    assert "USER tradelab" in d
    assert not re.search(r"COPY\s+\.\s", d)                     # never the whole folder
    assert "UPSTOX" not in d and "TOKEN" not in d
