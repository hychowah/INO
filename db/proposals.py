"""Changes proposed by the taxonomy job that wait for the user's approval."""

import json
from datetime import datetime, timedelta

from db.core import execute, now_iso, query_one

DEFAULT_EXPIRY_HOURS = 24


def _decode(row: dict | None) -> dict | None:
    if row:
        row["payload"] = json.loads(row["payload"])
    return row


def save_proposal(
    proposal_type: str, payload: list[dict], expiry_hours: int = DEFAULT_EXPIRY_HOURS
) -> int:
    expires_at = (datetime.now() + timedelta(hours=expiry_hours)).strftime("%Y-%m-%d %H:%M:%S")
    return execute(
        "INSERT INTO pending_proposals (proposal_type, payload, created_at, expires_at) "
        "VALUES (?, ?, ?, ?)",
        (proposal_type, json.dumps(payload), now_iso(), expires_at),
    ).lastrowid


def get_proposal(proposal_id: int) -> dict | None:
    """A proposal by id, or None if it does not exist or has expired."""
    return _decode(
        query_one(
            "SELECT * FROM pending_proposals WHERE id = ? AND expires_at > ?",
            (proposal_id, now_iso()),
        )
    )


def get_pending_proposal(proposal_type: str) -> dict | None:
    """The newest unexpired proposal of a type."""
    return _decode(
        query_one(
            "SELECT * FROM pending_proposals WHERE proposal_type = ? AND expires_at > ? "
            "ORDER BY id DESC LIMIT 1",
            (proposal_type, now_iso()),
        )
    )


def update_proposal_payload(proposal_id: int, payload: list[dict]) -> None:
    execute(
        "UPDATE pending_proposals SET payload = ? WHERE id = ?", (json.dumps(payload), proposal_id)
    )


def delete_proposal(proposal_id: int) -> None:
    execute("DELETE FROM pending_proposals WHERE id = ?", (proposal_id,))
