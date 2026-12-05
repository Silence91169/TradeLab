"""start.command (double-click on a Mac): plain-words checks. Runs `bash start.command --check` with fake python3
and node programs, so nothing is installed, started or opened."""
import json
import os
import socket
import stat
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "start.command"


def fake(bin_dir: Path, name: str, body: str) -> None:
    p = bin_dir / name
    p.write_text("#!/bin/bash\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(tmp_path, python="good", node="good", need_build="1", port=None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    ok = "0" if python == "good" else "1"
    for name in ("python3.13", "python3.12", "python3.11", "python3"):    # shadow any real Python
        fake(bin_dir, name, f'if [ "$1" = "-c" ]; then exit {ok}; fi\necho "Python {"3.12.4" if ok == "0" else "3.9.6"}"')
    if node != "missing":
        good = "0" if node == "good" else "1"
        version = "v22.12.0" if node == "good" else "v18.17.0"
        fake(bin_dir, "node", f'if [ "$1" = "-e" ]; then exit {good}; fi\necho {version}')
        fake(bin_dir, "npm", "echo 10.0.0")
    fake(bin_dir, "open", f'echo "$@" > "{tmp_path}/opened"')                  # never opens a real browser
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "TRADELAB_PORT": str(port or free_port()),
           "TRADELAB_NEED_BUILD": need_build}
    r = subprocess.run(["bash", str(SCRIPT), "--check"], env=env, capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout + r.stderr


def test_the_file_can_be_double_clicked():
    assert SCRIPT.exists() and os.access(SCRIPT, os.X_OK)
    assert SCRIPT.read_text().startswith("#!/bin/bash")


def test_all_good(tmp_path):
    code, out = run(tmp_path)
    assert code == 0, out
    assert "✓ Python: Python 3.12.4" in out and "✓ Node.js: v22.12.0" in out and "All set" in out
    assert not (tmp_path / "opened").exists()


def test_missing_python_is_explained(tmp_path):
    code, out = run(tmp_path, python="old")
    assert code == 1
    assert "Python 3.11 or newer is missing" in out and "python.org/downloads" in out and "start.command again" in out


def test_missing_node_is_explained_when_the_screens_need_building(tmp_path):
    code, out = run(tmp_path, node="missing")
    assert code == 1
    assert "Node.js is missing" in out and "nodejs.org" in out


def test_old_node_is_explained(tmp_path):
    code, out = run(tmp_path, node="old")
    assert code == 1
    assert "v18.17.0 is too old" in out and "22.12 or newer" in out


def test_node_is_not_needed_when_the_screens_are_built(tmp_path):
    code, out = run(tmp_path, node="missing", need_build="0")
    assert code == 0, out
    assert "Screens already built" in out


def test_a_busy_port_is_explained(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        code, out = run(tmp_path, port=s.getsockname()[1])
    assert code == 1 and "Another program is using port" in out


def test_tradelab_already_running_is_noticed_and_check_mode_opens_nothing(tmp_path):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps({"provider": "demo"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        code, out = run(tmp_path, port=httpd.server_address[1])
    finally:
        httpd.shutdown()
    assert code == 0 and "already running" in out
    assert not (tmp_path / "opened").exists()
