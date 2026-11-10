"""Review log and per-concept remarks."""

from datetime import datetime, timedelta

from db.core import connect, execute, now_iso, query, query_one

REMARK_SUMMARY_MAX = 4000


def add_remark(concept_id: int, content: str) -> int:
    """Append a remark and make it the concept's current summary. Returns the remark id."""
    now = now_iso()
    summary = content
    if len(summary) > REMARK_SUMMARY_MAX:
        summary = summary[: REMARK_SUMMARY_MAX - 15] + "\n…[truncated]"
    with connect() as conn:
        remark_id = conn.execute(
            "INSERT INTO concept_remarks (concept_id, content, created_at) VALUES (?, ?, ?)",
            (concept_id, content, now),
        ).lastrowid
        conn.execute(
            "UPDATE concepts SET remark_summary = ?, remark_updated_at = ? WHERE id = ?",
            (summary, now, concept_id),
        )
    return remark_id


def get_remarks(concept_id: int, limit: int = 10) -> list[dict]:
    return query(
        "SELECT id, concept_id, content, created_at FROM concept_remarks "
        "WHERE concept_id = ? ORDER BY id DESC LIMIT ?",
        (concept_id, limit),
    )


def get_latest_remark(concept_id: int) -> str | None:
    row = query_one("SELECT remark_summary FROM concepts WHERE id = ?", (concept_id,))
    return row["remark_summary"] if row else None


def add_review(
    concept_id: int,
    question_asked: str,
    user_response: str,
    quality: int,
    llm_assessment: str,
    *,
    question_type: str | None = None,
    target_facet: str | None = None,
    question_difficulty: int | None = None,
) -> int:
    return execute(
        "INSERT INTO review_log (concept_id, question_asked, user_response, quality, "
        "llm_assessment, question_type, target_facet, question_difficulty, reviewed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            question_asked,
            user_response,
            quality,
            llm_assessment,
            question_type,
            target_facet,
            question_difficulty,
            now_iso(),
        ),
    ).lastrowid


def get_recent_reviews(concept_id: int, limit: int = 5) -> list[dict]:
    return query(
        "SELECT * FROM review_log WHERE concept_id = ? ORDER BY id DESC LIMIT ?",
        (concept_id, limit),
    )


def get_recent_reviews_all(limit: int = 50) -> list[dict]:
    return query(
        "SELECT rl.*, c.title AS concept_title FROM review_log rl "
        "JOIN concepts c ON c.id = rl.concept_id "
        "ORDER BY rl.reviewed_at DESC, rl.id DESC LIMIT ?",
        (limit,),
    )


def get_review_stats() -> dict:
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    return query_one(
        """
        SELECT
            (SELECT COUNT(*) FROM concepts) AS total_concepts,
            (SELECT COUNT(*) FROM review_log) AS total_reviews,
            (SELECT COUNT(*) FROM concepts WHERE next_review_at <= ?) AS due_now,
            (SELECT COALESCE(ROUND(AVG(mastery_level), 1), 0.0) FROM concepts) AS avg_mastery,
            (SELECT COUNT(*) FROM review_log WHERE reviewed_at >= ?) AS reviews_last_7d
        """,
        (now_iso(), week_ago),
    )
