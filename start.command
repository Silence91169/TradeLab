#!/bin/bash
# TradeLab for Mac: double-click this file to start TradeLab and open it in your browser.
# The first time, macOS may ask you to confirm: right-click start.command, choose Open, then Open again.
# Keep the window open while you use TradeLab. To stop it, close the window (or press Ctrl+C).
#
#   bash start.command --check   only checks what is needed and says what is missing (opens nothing)

cd "$(dirname "$0")" || exit 1
PORT="${TRADELAB_PORT:-8000}"
URL="http://127.0.0.1:$PORT"
CHECK_ONLY=0
[ "${1:-}" = "--check" ] && CHECK_ONLY=1

say() { printf '%s\n' "$@"; }
problem() {
  say "" "✗ $1" "" "  $2" ""
  if [ "$CHECK_ONLY" = 0 ] && [ -t 0 ]; then read -r -p "Press Return to close this window. " _; fi
  exit 1
}

say "TradeLab: checking what your Mac needs…"

# 1. Python 3.11 or newer
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  problem "Python 3.11 or newer is missing." \
    "Download the macOS installer from https://www.python.org/downloads/ and run it (or, with Homebrew: brew install python@3.12). Then double-click start.command again."
fi
say "✓ Python: $("$PY" --version 2>&1)"

# 2. Node.js, needed only to build the dashboard (first run, or after an update)
NEED_BUILD="${TRADELAB_NEED_BUILD:-}"
if [ -z "$NEED_BUILD" ]; then
  if [ ! -f frontend/dist/index.html ] || [ -n "$(find frontend/src frontend/index.html frontend/package.json -newer frontend/dist/index.html 2>/dev/null | head -1)" ]; then
    NEED_BUILD=1
  else
    NEED_BUILD=0
  fi
fi
NODE_OK=0
if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 \
  && node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit((a===20&&b>=19)||(a===22&&b>=12)||a>22?0:1)' >/dev/null 2>&1; then
  NODE_OK=1
fi
if [ "$NEED_BUILD" = 1 ] && [ "$NODE_OK" = 0 ]; then
  if command -v node >/dev/null 2>&1; then
    problem "Node.js $(node --version 2>/dev/null) is too old to build the TradeLab screens." \
      "Install the LTS version (22.12 or newer) from https://nodejs.org (or: brew install node). Then double-click start.command again."
  fi
  problem "Node.js is missing. TradeLab needs it once, to build its screens." \
    "Install the LTS version from https://nodejs.org (or: brew install node). Then double-click start.command again."
fi
if [ "$NEED_BUILD" = 1 ]; then say "✓ Node.js: $(node --version)"; else say "✓ Screens already built"; fi

# 3. Already running? Port free?
if curl -s --max-time 2 "$URL/api/status" 2>/dev/null | grep -q '"provider"'; then
  say "✓ TradeLab is already running at $URL"
  if [ "$CHECK_ONLY" = 0 ]; then open "$URL"; fi
  exit 0
fi
if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then   # something answers on the port (bash built-in check)
  problem "Another program is using port $PORT, which TradeLab needs." \
    "Close that program (or restart your Mac), then double-click start.command again."
fi
say "✓ Port $PORT is free"

if [ "$CHECK_ONLY" = 1 ]; then
  say "" "All set. Double-click start.command to start TradeLab."
  exit 0
fi

# 4. Start, and open the browser as soon as TradeLab answers
say "" "Starting TradeLab… The first time this takes a few minutes (it installs what it needs)." \
    "Keep this window open while you use TradeLab. To stop it, close this window." ""
(
  for _ in $(seq 1 900); do
    if curl -s --max-time 1 "$URL/api/status" >/dev/null 2>&1; then open "$URL"; exit 0; fi
    sleep 1
  done
) &
exec bash start.sh
