"""The ready-made sample scoreboard the public demo shows instead of a live one.

It was made in advance by tools/make_sample_scoreboard.py: the real scoreboard code, replayed candle by candle
on made-up demo prices. It is a picture of how the scoreboard works, not live and not real.
"""
import json
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).with_name("sample_scoreboard.json")


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads(PATH.read_text())


def label() -> dict:
    return _data()["sample"]


def view(top: int | None = None) -> dict:
    v = dict(_data()["view"])
    v["rows"] = v["rows"][:top] if top else v["rows"]
    v["sample"] = label()
    return v


def trades(preset: str | None = None, limit: int = 200) -> list[dict]:
    rows = [t for t in _data()["trades"] if not preset or t["preset"] == preset]
    return rows[:limit]


def daily() -> list[dict]:
    return _data()["daily"]


def daily_csv() -> str:
    return _data()["daily_csv"]
