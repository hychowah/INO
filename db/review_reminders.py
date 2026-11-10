"""The single scheduled review question that is waiting for an answer."""

from db.core import execute, now_iso, query_one

_STATUSES = frozenset({"pending", "answered", "skipped", "expired", "cancelled"})


def get_scheduled_review_reminder(*, include_resolved: bool = False) -> dict | None:
    sql = "SELECT * FROM scheduled_review_reminders WHERE id = 1"
    if not include_resolved:
        sql += " AND status = 'pending'"
    return query_one(sql)


def upsert_scheduled_review_reminder(
    concept_id: int,
    question_text: str,
    *,
    first_sent_at: str | None = None,
    last_sent_at: str | None = None,
    reminder_count: int = 0,
    status: str = "pending",
) -> None:
    if status not in _STATUSES:
        raise ValueError(f"Invalid reminder status: {status}")
    first_sent = first_sent_at or now_iso()
    execute(
        """
        INSERT INTO scheduled_review_reminders
            (id, concept_id, question_text, first_sent_at, last_sent_at,
             reminder_count, status, updated_at)
        VALUES (1, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            concept_id = excluded.concept_id,
            question_text = excluded.question_text,
            first_sent_at = excluded.first_sent_at,
            last_sent_at = excluded.last_sent_at,
            reminder_count = excluded.reminder_count,
            status = excluded.status,
            updated_at = excluded.updated_at
        """,
        (
            int(concept_id),
            question_text,
            first_sent,
            last_sent_at or first_sent,
            int(reminder_count),
            status,
            now_iso(),
        ),
    )


def update_scheduled_review_reminder_delivery(
    reminder_count: int, *, last_sent_at: str | None = None
) -> None:
    execute(
        "UPDATE scheduled_review_reminders SET reminder_count = ?, last_sent_at = ?, "
        "updated_at = ? WHERE id = 1 AND status = 'pending'",
        (int(reminder_count), last_sent_at or now_iso(), now_iso()),
    )


def resolve_scheduled_review_reminder(status: str) -> None:
    if status not in _STATUSES or status == "pending":
        raise ValueError(f"Invalid resolved reminder status: {status}")
    execute(
        "UPDATE scheduled_review_reminders SET status = ?, updated_at = ? "
        "WHERE id = 1 AND status = 'pending'",
        (status, now_iso()),
    )
