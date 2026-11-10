"""SQLite connection helpers and schema bootstrap."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

import config

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 1
DB_PATH: Path = config.DB_PATH  # tests patch this

_DT_FORMAT = "%Y-%m-%d %H:%M:%S"


def now_iso() -> str:
    return datetime.now().strftime(_DT_FORMAT)


def parse_datetime(value: Any) -> datetime | None:
    """Parse a stored or LLM-supplied timestamp into naive local time."""
    if value is None or isinstance(value, datetime):
        if isinstance(value, datetime) and value.tzinfo is not None:
            return value.astimezone().replace(tzinfo=None)
        return value
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed


def normalize_dt(value: Any) -> str | None:
    """Return a timestamp in the canonical stored format, or the input if unparseable."""
    parsed = parse_datetime(value)
    return parsed.strftime(_DT_FORMAT) if parsed else value


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a connection; commit on success, roll back on error."""
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(sql: str, params: tuple | list = ()) -> list[dict]:
    with connect() as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def query_one(sql: str, params: tuple | list = ()) -> dict | None:
    with connect() as conn:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None


def execute(sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
    """Run one write statement. The returned cursor's lastrowid/rowcount stay readable."""
    with connect() as conn:
        return conn.execute(sql, params)


def init_db() -> None:
    """Create the schema on first run."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        if conn.execute("PRAGMA user_version").fetchone()[0] == 0:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
