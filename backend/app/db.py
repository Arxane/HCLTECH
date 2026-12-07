"""SQLite access via the standard-library sqlite3 module.

- connect():     opens a connection (rows behave like dicts, foreign keys on).
- get_db():      FastAPI dependency, one connection per request.
- transaction(): BEGIN IMMEDIATE ... COMMIT / ROLLBACK, used for every
                 multi-statement business operation (atomicity).
"""
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from .config import settings

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def connect() -> sqlite3.Connection:
    # isolation_level=None -> autocommit; we open explicit transactions ourselves.
    conn = sqlite3.connect(settings.DB_PATH, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db() -> None:
    conn = connect()
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    conn.close()


def get_db():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE takes the write lock up front, so read-check-write
    sequences (budget commit, payment) cannot interleave with other writers."""
    if conn.in_transaction:          # nested use: join the outer transaction
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def fetch_all(conn, sql: str, params=()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def fetch_one(conn, sql: str, params=()) -> dict | None:
    r = conn.execute(sql, params).fetchone()
    return dict(r) if r else None


def next_number(conn, table: str, prefix: str) -> str:
    """Human-readable document number, e.g. PO-2026-00012 (call inside the transaction)."""
    n = conn.execute(f"SELECT COALESCE(MAX(id), 0) + 1 FROM {table}").fetchone()[0]
    return f"{prefix}-{date.today().year}-{n:05d}"
