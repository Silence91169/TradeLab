import json
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles(
  symbol TEXT, interval TEXT, ts TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY(symbol, interval, ts));
CREATE TABLE IF NOT EXISTS trades(
  id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, side TEXT, qty INTEGER, product TEXT,
  entry REAL, stop REAL, target REAL, entry_ts TEXT, exit REAL, exit_ts TEXT,
  charges REAL, pnl REAL, source TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS strategies(name TEXT PRIMARY KEY, body TEXT);
"""


@contextmanager
def connect():
    con = sqlite3.connect(config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        yield con
        con.commit()
    finally:
        con.close()


def save_strategy(name: str, body: dict) -> None:
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO strategies VALUES(?,?)", (name, json.dumps(body)))


def list_strategies() -> list[dict]:
    with connect() as con:
        return [{"name": r["name"], **json.loads(r["body"])}
                for r in con.execute("SELECT * FROM strategies ORDER BY name")]


def delete_strategy(name: str) -> None:
    with connect() as con:
        con.execute("DELETE FROM strategies WHERE name=?", (name,))
