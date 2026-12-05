"""Settings come from environment variables or the project's .env file."""
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()
# Public demo website: demo prices only; never reads, stores or accepts a token.
PUBLIC_DEMO = os.environ.get("PUBLIC_DEMO", "").strip().lower() in ("1", "true", "yes", "on")
# What .env (or the environment) asks for. credentials.apply() turns this into PROVIDER and UPSTOX_TOKEN,
# preferring a token saved from the "Connect live data" screen.
ENV_PROVIDER = os.environ.get("DATA_PROVIDER", "demo").strip().lower()
ENV_TOKEN = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "").strip()
PROVIDER = "demo" if PUBLIC_DEMO else ENV_PROVIDER
UPSTOX_TOKEN = "" if PUBLIC_DEMO else ENV_TOKEN
# Extra host names the public demo answers on (comma separated), e.g. tradelab-demo.example.org.
# On Render the service's own onrender.com name (RENDER_EXTERNAL_HOSTNAME) is added by itself.
PUBLIC_HOSTS = [h.strip() for h in (os.environ.get("PUBLIC_HOSTS", "") + "," +
                                    os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")).split(",") if h.strip()]
if PUBLIC_DEMO and not os.environ.get("DB_PATH"):
    # Never show the owner's own trades or saved strategies to visitors: a fresh, empty database every start.
    DB_PATH = Path(tempfile.mkdtemp(prefix="tradelab-public-")) / "public.db"
else:
    DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "backend" / "tradelab.db"))
