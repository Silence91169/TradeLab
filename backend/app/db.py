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
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS candle_cache(url TEXT PRIMARY KEY, body TEXT, saved TEXT);
CREATE TABLE IF NOT EXISTS fw_runners(preset TEXT, symbol TEXT, started TEXT, active INTEGER, state TEXT,
  PRIMARY KEY(preset, symbol));
CREATE TABLE IF NOT EXISTS fw_trades(id INTEGER PRIMARY KEY AUTOINCREMENT, preset TEXT, symbol TEXT, side TEXT,
  qty INTEGER, entry_time TEXT, entry REAL, exit_time TEXT, exit REAL, charges REAL, pnl REAL, reason TEXT);
CREATE TABLE IF NOT EXISTS fw_equity(preset TEXT, ts TEXT, value REAL, PRIMARY KEY(preset, ts));
CREATE TABLE IF NOT EXISTS fw_gaps(start TEXT, end TEXT, words TEXT, PRIMARY KEY(start));
CREATE TABLE IF NOT EXISTS fw_seen(symbol TEXT, ts TEXT, seen TEXT, PRIMARY KEY(symbol, ts));
CREATE TABLE IF NOT EXISTS live_minutes(
  symbol TEXT, ts TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, source TEXT,
  PRIMARY KEY(symbol, ts));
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


def get_value(key: str, default=None):
    with connect() as con:
        row = con.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_value(key: str, value) -> None:
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (key, json.dumps(value)))
