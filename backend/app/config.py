"""Settings come from environment variables or the project's .env file."""
import os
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
PROVIDER = os.environ.get("DATA_PROVIDER", "demo").lower()
UPSTOX_TOKEN = os.environ.get("UPSTOX_ANALYTICS_TOKEN", "")
DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "backend" / "tradelab.db"))
