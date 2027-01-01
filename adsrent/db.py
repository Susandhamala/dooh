"""SQLite access. Writes that check before they change something run inside tx()."""

import sqlite3
from contextlib import contextmanager

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('user','superadmin')), active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS boards (
  id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, owner_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('digital','print')), place TEXT NOT NULL,
  width INTEGER NOT NULL, height INTEGER NOT NULL, price INTEGER NOT NULL CHECK (price > 0),
  about TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
  setting TEXT NOT NULL DEFAULT '', lat REAL, lng REAL);
CREATE TABLE IF NOT EXISTS ads (
  id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, board_id INTEGER NOT NULL REFERENCES boards(id),
  user_id INTEGER NOT NULL REFERENCES users(id), brand TEXT NOT NULL, category TEXT NOT NULL,
  first_day TEXT NOT NULL, last_day TEXT NOT NULL, total INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','cancelled','removed')),
  reason TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ads_board ON ads(board_id, status, last_day);
CREATE TABLE IF NOT EXISTS enrol_codes (
  code_hash TEXT PRIMARY KEY, board_id INTEGER NOT NULL REFERENCES boards(id), expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS devices (
  id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, board_id INTEGER NOT NULL REFERENCES boards(id),
  public_key TEXT NOT NULL, enrolled_at INTEGER NOT NULL, last_seen INTEGER, revoked_at INTEGER);
CREATE TABLE IF NOT EXISTS reports (
  device_id INTEGER PRIMARY KEY REFERENCES devices(id), at INTEGER NOT NULL, model TEXT NOT NULL,
  temperature INTEGER, version INTEGER NOT NULL, showing TEXT NOT NULL, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS manifests (
  board_id INTEGER NOT NULL REFERENCES boards(id), version INTEGER NOT NULL, items TEXT NOT NULL,
  payload TEXT NOT NULL, signature TEXT NOT NULL, expires_at INTEGER NOT NULL,
  PRIMARY KEY (board_id, version));
CREATE TABLE IF NOT EXISTS plays (
  id TEXT PRIMARY KEY, device_id INTEGER NOT NULL REFERENCES devices(id),
  ad_id INTEGER NOT NULL REFERENCES ads(id), played_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS plays_ad ON plays(ad_id);
CREATE TABLE IF NOT EXISTS failures (bucket TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS failures_bucket ON failures(bucket, at);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  target TEXT NOT NULL, detail TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_keys (
  id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, user_id INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL,
  hint TEXT NOT NULL, secret TEXT NOT NULL UNIQUE, scopes TEXT NOT NULL, created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL, last_used INTEGER, revoked_at INTEGER);
CREATE TABLE IF NOT EXISTS api_usage (
  key_id INTEGER PRIMARY KEY REFERENCES api_keys(id), minute INTEGER NOT NULL, used INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS api_answers (
  user_id INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL, request TEXT NOT NULL, answer TEXT NOT NULL,
  at INTEGER NOT NULL, PRIMARY KEY (user_id, name));
CREATE TABLE IF NOT EXISTS uploads (
  uid TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), width INTEGER NOT NULL, height INTEGER NOT NULL,
  created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lab_runs (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, results TEXT NOT NULL);
"""


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATA"] / "adsrent.db", isolation_level=None, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close(_error=None) -> None:
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def prepare() -> None:
    """Make the tables, and add the columns that databases from earlier versions lack."""
    db().executescript(SCHEMA)
    have = {row["name"] for row in rows("PRAGMA table_info(boards)")}
    for column in ("setting TEXT NOT NULL DEFAULT ''", "lat REAL", "lng REAL"):
        if column.split()[0] not in have:
            db().execute(f"ALTER TABLE boards ADD COLUMN {column}")


def one(sql: str, *args):
    return db().execute(sql, args).fetchone()


def rows(sql: str, *args) -> list:
    return db().execute(sql, args).fetchall()


@contextmanager
def tx():
    """One writer at a time, so a check and the change that depends on it can't be split."""
    connection = db()
    if connection.in_transaction:
        yield connection
        return
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")
