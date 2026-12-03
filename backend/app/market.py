"""NSE session helpers. All times are Asia/Kolkata."""
from datetime import datetime, time
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
OPEN, CLOSE = time(9, 15), time(15, 30)
INTERVALS = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1d": 375}


def now() -> datetime:
    return datetime.now(IST)


def is_open(at: datetime | None = None) -> bool:
    """Weekday and clock check only. Exchange holidays are NOT known here."""
    at = at or now()
    return at.weekday() < 5 and OPEN <= at.time() < CLOSE
