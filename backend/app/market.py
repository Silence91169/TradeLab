"""NSE session helpers. All times are Asia/Kolkata.

Holidays and special sessions are NEVER typed in here from memory. They come from the exchange calendar that
Upstox publishes (GET /v2/market/holidays), saved in the database. Until a calendar is loaded TradeLab only
knows weekdays and the normal 09:15-15:30 session, and says so.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
OPEN, CLOSE = time(9, 15), time(15, 30)
INTERVALS = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1d": 375}


def now() -> datetime:
    return datetime.now(IST)


@dataclass
class Calendar:
    source: str                                   # where it came from, e.g. "Upstox market holidays API"
    fetched: str                                  # ISO time it was fetched
    years: list[int]
    holidays: dict[str, str] = field(default_factory=dict)                  # "2026-01-26" -> "Republic Day"
    special: dict[str, tuple[str, str, str]] = field(default_factory=dict)  # date -> (start, end, description)

    def to_json(self) -> dict:
        return {"source": self.source, "fetched": self.fetched, "years": self.years,
                "holidays": self.holidays, "special": {k: list(v) for k, v in self.special.items()}}

    @classmethod
    def from_json(cls, d: dict) -> "Calendar":
        return cls(d["source"], d["fetched"], list(d["years"]), dict(d["holidays"]),
                   {k: tuple(v) for k, v in d["special"].items()})


_calendar: Calendar | None = None


def set_calendar(cal: Calendar | None) -> None:
    global _calendar
    _calendar = cal


def calendar() -> Calendar | None:
    return _calendar


def _hhmm(ms) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, IST).strftime("%H:%M")


def parse_upstox_holidays(data: list, fetched: str) -> Calendar:
    """Turn Upstox's holiday list into NSE closed days and NSE special sessions.

    TRADING_HOLIDAY with NSE in closed_exchanges -> closed. NSE listed in open_exchanges (with times) on any
    entry -> a session with those times (e.g. a Muhurat or a special Saturday session). Settlement holidays
    are trading days, so they are ignored.
    """
    holidays, special, years = {}, {}, set()
    for item in data:
        day = str(item.get("date", ""))[:10]
        try:
            years.add(date.fromisoformat(day).year)
        except ValueError:
            continue
        desc = str(item.get("description") or "")
        nse_open = [x for x in item.get("open_exchanges") or [] if x.get("exchange") == "NSE"]
        if nse_open and nse_open[0].get("start_time") and nse_open[0].get("end_time"):
            special[day] = (_hhmm(nse_open[0]["start_time"]), _hhmm(nse_open[0]["end_time"]), desc)
        elif item.get("holiday_type") == "TRADING_HOLIDAY" and "NSE" in (item.get("closed_exchanges") or []):
            holidays[day] = desc
    return Calendar("Upstox market holidays API (exchange calendar)", fetched, sorted(years), holidays, special)


def session(day: date) -> tuple[time, time] | None:
    """Trading hours on a day, or None if NSE is closed. Without a calendar: weekdays 09:15-15:30."""
    key = day.isoformat()
    cal = _calendar
    if cal and key in cal.special:
        s, e, _ = cal.special[key]
        return time.fromisoformat(s), time.fromisoformat(e)
    if day.weekday() >= 5:
        return None
    if cal and key in cal.holidays:
        return None
    return OPEN, CLOSE


def is_trading_day(day: date) -> bool:
    return session(day) is not None


def is_open(at: datetime | None = None) -> bool:
    """Is NSE open at this moment? Uses the loaded holiday calendar when there is one."""
    at = (at or now()).astimezone(IST)
    hours = session(at.date())
    return bool(hours) and hours[0] <= at.time() < hours[1]


def calendar_status(today: date | None = None) -> dict:
    today = today or now().date()
    cal = _calendar
    if not cal:
        return {"known": False, "words": "NSE holidays are not loaded, so TradeLab only knows weekends. "
                "With real data (Upstox) the exchange holiday calendar is loaded automatically."}
    covers = today.year in cal.years
    upcoming = sorted(d for d in cal.holidays if d >= today.isoformat())
    nxt = {"date": upcoming[0], "name": cal.holidays[upcoming[0]]} if upcoming else None
    specials = sorted((d, *v) for d, v in cal.special.items() if d >= today.isoformat())
    words = (f"{len(cal.holidays)} NSE holidays for {', '.join(map(str, cal.years))} from the {cal.source}."
             + (f" Next: {nxt['name']} on {nxt['date']}." if nxt else "")
             + ("" if covers else f" It does not cover {today.year} yet, so this year only weekends are known."))
    return {"known": covers, "source": cal.source, "fetched": cal.fetched, "years": cal.years,
            "holidays": len(cal.holidays), "next_holiday": nxt,
            "special_sessions": [{"date": d, "start": s, "end": e, "name": n} for d, s, e, n in specials],
            "words": words}
