"""Chat history and the session key/value store."""

from datetime import datetime, timedelta

from db.core import connect, execute, now_iso, query, query_one

MAX_CHAT_HISTORY = 100
CHAT_RETENTION_DAYS = 7


def add_chat_message(role: str, content: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO conversations (role, content, created_at) VALUES (?, ?, ?)",
            (role, content, now_iso()),
        )
        cutoff = (datetime.now() - timedelta(days=CHAT_RETENTION_DAYS)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        conn.execute(
            "DELETE FROM conversations WHERE created_at < ? OR id <= "
            "(SELECT id FROM conversations ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (cutoff, MAX_CHAT_HISTORY),
        )


def get_chat_history(limit: int = 10) -> list[dict]:
    """Most recent messages, oldest first."""
    rows = query(
        "SELECT role, content, created_at AS timestamp FROM conversations ORDER BY id DESC LIMIT ?",
        (limit,),
    )
    return rows[::-1]


def clear_chat_history() -> None:
    execute("DELETE FROM conversations")


def set_session(key: str, value: str | None) -> None:
    """Set a session key; None deletes it."""
    if value is None:
        execute("DELETE FROM session_state WHERE key = ?", (key,))
    else:
        execute(
            "INSERT INTO session_state (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (key, value, now_iso()),
        )


def get_session(key: str) -> str | None:
    row = query_one("SELECT value FROM session_state WHERE key = ?", (key,))
    return row["value"] if row else None


def get_session_updated_at(key: str) -> str | None:
    row = query_one("SELECT updated_at FROM session_state WHERE key = ?", (key,))
    return row["updated_at"] if row else None
