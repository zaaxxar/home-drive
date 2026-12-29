"""SQLite storage for accounts, permissions, trash records and the activity log."""

from __future__ import annotations

import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS folders (
    name TEXT PRIMARY KEY,
    color INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS access (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    folder TEXT NOT NULL,
    can_read INTEGER NOT NULL,
    can_write INTEGER NOT NULL,
    PRIMARY KEY (user_id, folder)
);
CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    folder TEXT NOT NULL,
    relpath TEXT NOT NULL,
    size INTEGER NOT NULL,
    modified REAL NOT NULL,
    touched REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS trash (
    id TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    name TEXT NOT NULL,
    is_dir INTEGER NOT NULL,
    size INTEGER NOT NULL,
    access TEXT NOT NULL,
    deleted_by TEXT NOT NULL,
    deleted REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    who TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    count INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS activity_at ON activity (at);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """One short transaction: commits on success, rolls back on error."""
    con = sqlite3.connect(config.DB, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA synchronous = NORMAL")
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def query(sql: str, *args) -> list[sqlite3.Row]:
    """Read-only lookup. Does not wait for writers."""
    con = sqlite3.connect(config.DB, timeout=15)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def one(sql: str, *args) -> sqlite3.Row | None:
    rows = query(sql, *args)
    return rows[0] if rows else None


def setup() -> None:
    config.make_folders()
    con = sqlite3.connect(config.DB, timeout=15)
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    con.commit()
    con.close()
    if not get_setting("instance_id"):
        set_setting("instance_id", secrets.token_hex(8))


def get_setting(key: str, default: str = "") -> str:
    row = one("SELECT value FROM settings WHERE key = ?", key)
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as con:
        con.execute(
            "INSERT INTO settings VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def log(who: str, action: str, target: str, detail: str = "", group: bool = False) -> None:
    """Record something in the activity log.

    With group=True, a burst of the same action on the same target becomes one line
    with a count, so 300 photos do not bury everything else.
    """
    now = time.time()
    with connect() as con:
        if group:
            last = con.execute(
                "SELECT id FROM activity WHERE who = ? AND action = ? AND target = ? "
                "AND at > ? ORDER BY id DESC LIMIT 1",
                (who, action, target, now - 900),
            ).fetchone()
            if last:
                con.execute(
                    "UPDATE activity SET count = count + 1, at = ?, detail = ? WHERE id = ?",
                    (now, detail, last["id"]),
                )
                return
        con.execute(
            "INSERT INTO activity (at, who, action, target, detail) VALUES (?, ?, ?, ?, ?)",
            (now, who, action, target, detail),
        )
