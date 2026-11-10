"""Concepts: CRUD, due queues, forecast and search."""

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta

from db import vectors
from db.core import connect, execute, normalize_dt, now_iso, query, query_one

_UPDATABLE = {
    "title",
    "description",
    "mastery_level",
    "interval_days",
    "next_review_at",
    "last_reviewed_at",
    "review_count",
    "last_quiz_generator_output",
}

# Concept rows joined with a comma-separated list of their topic ids.
_WITH_TOPIC_IDS = """
    SELECT c.*, c.remark_summary AS latest_remark, GROUP_CONCAT(ct.topic_id) AS topic_id_list
    FROM concepts c LEFT JOIN concept_topics ct ON ct.concept_id = c.id
"""


# Links a concept to a topic; silently skips unknown topic ids.
_LINK_TOPIC = (
    "INSERT OR IGNORE INTO concept_topics (concept_id, topic_id) "
    "SELECT ?, id FROM topics WHERE id = ?"
)


def _with_topic_ids(rows: list[dict]) -> list[dict]:
    for row in rows:
        ids = row.pop("topic_id_list", None)
        row["topic_ids"] = [int(x) for x in ids.split(",")] if ids else []
    return rows


def add_concept(
    title: str,
    description: str | None = None,
    topic_ids: list[int] | None = None,
    next_review_at: str | None = None,
) -> int:
    """Create a concept (first review defaults to tomorrow). Returns its id.

    A concept whose title already exists (case-insensitive) is not duplicated;
    the existing id is returned instead.
    """
    now = now_iso()
    first_review = normalize_dt(next_review_at) or (datetime.now() + timedelta(days=1)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with connect() as conn:
        try:
            concept_id = conn.execute(
                "INSERT INTO concepts (title, description, next_review_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (title, description, first_review, now, now),
            ).lastrowid
        except sqlite3.IntegrityError:
            return conn.execute(
                "SELECT id FROM concepts WHERE title = ? COLLATE NOCASE", (title,)
            ).fetchone()["id"]
        for topic_id in topic_ids or []:
            conn.execute(_LINK_TOPIC, (concept_id, topic_id))
    vectors.index_concept(concept_id, title, description)
    return concept_id


def get_concept(concept_id: int) -> dict | None:
    rows = _with_topic_ids(query(f"{_WITH_TOPIC_IDS} WHERE c.id = ? GROUP BY c.id", (concept_id,)))
    return rows[0] if rows else None


def find_concept_by_title(title: str) -> dict | None:
    rows = _with_topic_ids(
        query(f"{_WITH_TOPIC_IDS} WHERE c.title = ? COLLATE NOCASE GROUP BY c.id", (title,))
    )
    return rows[0] if rows else None


def update_concept(concept_id: int, **fields) -> bool:
    """Update the given columns. Returns True if the concept exists."""
    fields = {k: v for k, v in fields.items() if k in _UPDATABLE and v is not None}
    if not fields:
        return False
    for key in ("next_review_at", "last_reviewed_at"):
        if key in fields:
            fields[key] = normalize_dt(fields[key])
    fields["updated_at"] = now_iso()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    updated = execute(
        f"UPDATE concepts SET {assignments} WHERE id = ?", [*fields.values(), concept_id]
    ).rowcount
    if updated and ("title" in fields or "description" in fields):
        concept = get_concept(concept_id)
        vectors.index_concept(concept_id, concept["title"], concept["description"])
    return bool(updated)


def delete_concept(concept_id: int) -> bool:
    """Delete a concept with its remarks, reviews, relations and topic links."""
    return execute("DELETE FROM concepts WHERE id = ?", (concept_id,)).rowcount > 0


def link_concept(concept_id: int, topic_ids: list[int]) -> int:
    """Add a concept to more topics. Returns how many links were new."""
    with connect() as conn:
        return sum(
            conn.execute(_LINK_TOPIC, (concept_id, topic_id)).rowcount for topic_id in topic_ids
        )


def unlink_concept(concept_id: int, topic_id: int) -> bool:
    return (
        execute(
            "DELETE FROM concept_topics WHERE concept_id = ? AND topic_id = ?",
            (concept_id, topic_id),
        ).rowcount
        > 0
    )


def get_concepts_for_topic(topic_id: int) -> list[dict]:
    return query(
        "SELECT c.*, c.remark_summary AS latest_remark FROM concepts c "
        "JOIN concept_topics ct ON ct.concept_id = c.id WHERE ct.topic_id = ? "
        "ORDER BY c.next_review_at",
        (topic_id,),
    )


def get_due_concepts(limit: int = 10, offset: int = 0) -> list[dict]:
    """Concepts whose review is due, most overdue first."""
    return _with_topic_ids(
        query(
            f"{_WITH_TOPIC_IDS} WHERE c.next_review_at <= ? GROUP BY c.id "
            "ORDER BY c.next_review_at LIMIT ? OFFSET ?",
            (now_iso(), limit, offset),
        )
    )


def get_due_count() -> int:
    row = query_one("SELECT COUNT(*) AS n FROM concepts WHERE next_review_at <= ?", (now_iso(),))
    return row["n"]


def get_next_review_concept() -> dict | None:
    """The concept with the earliest scheduled review, due or not."""
    rows = _with_topic_ids(
        query(
            f"{_WITH_TOPIC_IDS} WHERE c.next_review_at IS NOT NULL GROUP BY c.id "
            "ORDER BY c.next_review_at LIMIT 1"
        )
    )
    return rows[0] if rows else None


def get_all_concepts_summary() -> list[dict]:
    """Compact concept list with topic names, for the graph view."""
    rows = query(
        """
        SELECT c.id, c.title, c.description, c.review_count, c.mastery_level,
               c.next_review_at, c.interval_days,
               GROUP_CONCAT(DISTINCT t.title) AS topic_names,
               GROUP_CONCAT(DISTINCT ct.topic_id) AS topic_id_list
        FROM concepts c
        LEFT JOIN concept_topics ct ON ct.concept_id = c.id
        LEFT JOIN topics t ON t.id = ct.topic_id
        GROUP BY c.id ORDER BY c.id
        """
    )
    return _with_topic_ids(rows)


def get_concept_topic_edges() -> list[dict]:
    return query("SELECT concept_id, topic_id FROM concept_topics")


def get_all_concepts_with_topics() -> list[dict]:
    """Every concept with a `topics` list of {id, title}, for the concepts page."""
    concepts = query(
        "SELECT c.*, c.remark_summary AS latest_remark FROM concepts c ORDER BY c.next_review_at"
    )
    topics_by_concept = defaultdict(list)
    for link in query(
        "SELECT ct.concept_id, t.id, t.title FROM concept_topics ct "
        "JOIN topics t ON t.id = ct.topic_id ORDER BY t.title"
    ):
        topics_by_concept[link["concept_id"]].append({"id": link["id"], "title": link["title"]})
    for concept in concepts:
        concept["topics"] = topics_by_concept.get(concept["id"], [])
    return concepts


def search_concepts(text: str, limit: int = 20) -> list[dict]:
    """Semantic matches (when embeddings are available) followed by substring matches."""
    ranked = [hit["id"] for hit in vectors.search_concepts(text, limit=limit)]
    pattern = f"%{text}%"
    ranked += [
        row["id"]
        for row in query(
            "SELECT id FROM concepts WHERE title LIKE ? OR description LIKE ? ORDER BY title",
            (pattern, pattern),
        )
    ]
    ids = list(dict.fromkeys(ranked))[:limit]
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    by_id = {
        row["id"]: row
        for row in _with_topic_ids(
            query(f"{_WITH_TOPIC_IDS} WHERE c.id IN ({marks}) GROUP BY c.id", ids)
        )
    }
    return [by_id[i] for i in ids if i in by_id]


def get_concept_detail(concept_id: int) -> dict | None:
    """A concept with its remarks, last five reviews and topics."""
    concept = get_concept(concept_id)
    if not concept:
        return None
    concept["remarks"] = query(
        "SELECT id, content, created_at FROM concept_remarks WHERE concept_id = ? "
        "ORDER BY id DESC LIMIT 10",
        (concept_id,),
    )
    concept["recent_reviews"] = query(
        "SELECT id, question_asked, user_response, quality, llm_assessment, reviewed_at, "
        "question_type, target_facet, question_difficulty FROM review_log "
        "WHERE concept_id = ? ORDER BY id DESC LIMIT 5",
        (concept_id,),
    )
    concept["topics"] = query(
        "SELECT t.id, t.title FROM topics t JOIN concept_topics ct ON ct.topic_id = t.id "
        "WHERE ct.concept_id = ?",
        (concept_id,),
    )
    return concept


# --- Review forecast ---------------------------------------------------------

_WINDOW_DAYS = {"days": 1, "weeks": 7, "months": 30}
_BUCKET_NAMES = {
    "days": ("Today", "Tomorrow", "Day"),
    "weeks": ("This week", "Next week", "Week"),
    "months": ("This month", "Next month", "Month"),
}
_BUCKETS = 7


def _window_days(range_type: str) -> int:
    if range_type not in _WINDOW_DAYS:
        raise ValueError(f"range_type must be one of {sorted(_WINDOW_DAYS)}, got {range_type!r}")
    return _WINDOW_DAYS[range_type]


def get_due_forecast(range_type: str = "weeks") -> dict:
    """Reviews due per rolling window (7 windows from today), plus the overdue count."""
    window = _window_days(range_type)
    today = datetime.now().date().isoformat()
    overdue = query_one(
        "SELECT COUNT(*) AS n FROM concepts WHERE DATE(next_review_at) < DATE(?)", (today,)
    )["n"]
    first, second, prefix = _BUCKET_NAMES[range_type]
    buckets = []
    for i in range(_BUCKETS):
        row = query_one(
            "SELECT COUNT(*) AS n, COALESCE(AVG(mastery_level), 0) AS avg_mastery FROM concepts "
            "WHERE DATE(next_review_at) >= DATE(?, ? || ' days') "
            "AND DATE(next_review_at) < DATE(?, ? || ' days')",
            (today, str(i * window), today, str((i + 1) * window)),
        )
        buckets.append(
            {
                "label": first if i == 0 else second if i == 1 else f"{prefix} +{i}",
                "bucket_key": str(i),
                "count": row["n"],
                "avg_mastery": round(row["avg_mastery"], 1),
            }
        )
    return {"range_type": range_type, "overdue_count": overdue, "buckets": buckets}


def get_forecast_bucket_concepts(range_type: str, bucket_key: str) -> list[dict]:
    """Concepts in one forecast bucket ("overdue" or "0".."6"), weakest first."""
    window = _window_days(range_type)
    today = datetime.now().date().isoformat()
    columns = "id, title, mastery_level, next_review_at, interval_days, review_count"
    if bucket_key == "overdue":
        return query(
            f"SELECT {columns} FROM concepts WHERE DATE(next_review_at) < DATE(?) "
            "ORDER BY mastery_level",
            (today,),
        )
    if not bucket_key.isdigit():
        return []
    i = int(bucket_key)
    return query(
        f"SELECT {columns} FROM concepts "
        "WHERE DATE(next_review_at) >= DATE(?, ? || ' days') "
        "AND DATE(next_review_at) < DATE(?, ? || ' days') ORDER BY mastery_level",
        (today, str(i * window), today, str((i + 1) * window)),
    )
