"""Topics and the topic DAG."""

import sqlite3

from db import vectors
from db.core import connect, execute, now_iso, query, query_one


def add_topic(
    title: str, description: str | None = None, parent_ids: list[int] | None = None
) -> int:
    """Create a topic, optionally under parent topics. Returns its id."""
    now = now_iso()
    with connect() as conn:
        topic_id = conn.execute(
            "INSERT INTO topics (title, description, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (title, description, now, now),
        ).lastrowid
        for parent_id in parent_ids or []:
            if parent_id != topic_id:
                conn.execute(
                    "INSERT OR IGNORE INTO topic_relations (parent_id, child_id) "
                    "SELECT id, ? FROM topics WHERE id = ?",
                    (topic_id, parent_id),
                )
    vectors.index_topic(topic_id, title, description)
    return topic_id


def get_topic(topic_id: int) -> dict | None:
    return query_one("SELECT * FROM topics WHERE id = ?", (topic_id,))


def find_topic_by_title(title: str) -> dict | None:
    return query_one("SELECT * FROM topics WHERE title = ? COLLATE NOCASE", (title,))


def update_topic(topic_id: int, **fields) -> bool:
    fields = {k: v for k, v in fields.items() if k in {"title", "description"} and v is not None}
    if not fields:
        return False
    fields["updated_at"] = now_iso()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    updated = execute(
        f"UPDATE topics SET {assignments} WHERE id = ?", [*fields.values(), topic_id]
    ).rowcount
    if updated:
        topic = get_topic(topic_id)
        vectors.index_topic(topic_id, topic["title"], topic["description"])
    return bool(updated)


def delete_topic(topic_id: int) -> bool:
    """Delete a topic and its edges. Its concepts are kept."""
    return execute("DELETE FROM topics WHERE id = ?", (topic_id,)).rowcount > 0


def link_topics(parent_id: int, child_id: int) -> bool:
    """Add a parent->child edge. Rejects self-links and edges that would form a cycle."""
    if parent_id == child_id:
        return False
    with connect() as conn:
        creates_cycle = conn.execute(
            """
            WITH RECURSIVE ancestors(id) AS (
                SELECT parent_id FROM topic_relations WHERE child_id = ?
                UNION
                SELECT tr.parent_id FROM topic_relations tr JOIN ancestors a ON tr.child_id = a.id
            )
            SELECT 1 FROM ancestors WHERE id = ?
            """,
            (parent_id, child_id),
        ).fetchone()
        if creates_cycle:
            return False
        try:
            conn.execute(
                "INSERT OR IGNORE INTO topic_relations (parent_id, child_id) VALUES (?, ?)",
                (parent_id, child_id),
            )
        except sqlite3.IntegrityError:  # unknown topic id
            return False
    return True


def unlink_topics(parent_id: int, child_id: int) -> bool:
    return (
        execute(
            "DELETE FROM topic_relations WHERE parent_id = ? AND child_id = ?",
            (parent_id, child_id),
        ).rowcount
        > 0
    )


def get_all_topics() -> list[dict]:
    return query("SELECT * FROM topics ORDER BY title")


def get_topic_relations() -> list[dict]:
    return query("SELECT parent_id, child_id FROM topic_relations")


def get_topic_children(topic_id: int) -> list[dict]:
    return query(
        "SELECT t.* FROM topics t JOIN topic_relations tr ON t.id = tr.child_id "
        "WHERE tr.parent_id = ? ORDER BY t.title",
        (topic_id,),
    )


def get_topic_parents(topic_id: int) -> list[dict]:
    return query(
        "SELECT t.* FROM topics t JOIN topic_relations tr ON t.id = tr.parent_id "
        "WHERE tr.child_id = ? ORDER BY t.title",
        (topic_id,),
    )


def search_topics(text: str, limit: int = 20) -> list[dict]:
    """Semantic search when embeddings are available, plus plain substring matches."""
    ranked = [hit["id"] for hit in vectors.search_topics(text, limit=limit)]
    pattern = f"%{text}%"
    ranked += [
        row["id"]
        for row in query(
            "SELECT id FROM topics WHERE title LIKE ? OR description LIKE ? ORDER BY title",
            (pattern, pattern),
        )
    ]
    ids = list(dict.fromkeys(ranked))[:limit]
    by_id = {t["id"]: t for t in _topics_by_ids(ids)}
    return [by_id[i] for i in ids if i in by_id]


def search_similar_topics(text: str, limit: int = 10, min_score: float = 0.3) -> list[dict]:
    """Topics semantically close to `text`, each with a `score`. Empty without embeddings."""
    hits = vectors.search_topics(text, limit=limit, min_score=min_score)
    by_id = {t["id"]: t for t in _topics_by_ids([hit["id"] for hit in hits])}
    return [{**by_id[hit["id"]], "score": hit["score"]} for hit in hits if hit["id"] in by_id]


def _topics_by_ids(ids: list[int]) -> list[dict]:
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return query(f"SELECT * FROM topics WHERE id IN ({marks})", ids)


def get_topic_map() -> list[dict]:
    """Every topic with concept stats and its parent/child ids."""
    now = now_iso()
    topics = query("SELECT id, title, description FROM topics ORDER BY title")
    stats = {
        row["topic_id"]: row
        for row in query(
            """
            SELECT ct.topic_id,
                   COUNT(*) AS concept_count,
                   ROUND(AVG(c.mastery_level), 1) AS avg_mastery,
                   SUM(c.next_review_at <= ?) AS due_count
            FROM concept_topics ct JOIN concepts c ON c.id = ct.concept_id
            GROUP BY ct.topic_id
            """,
            (now,),
        )
    }
    parents: dict[int, list[int]] = {}
    children: dict[int, list[int]] = {}
    for edge in get_topic_relations():
        parents.setdefault(edge["child_id"], []).append(edge["parent_id"])
        children.setdefault(edge["parent_id"], []).append(edge["child_id"])

    result = []
    for topic in topics:
        stat = stats.get(topic["id"], {})
        result.append(
            {
                **topic,
                "concept_count": stat.get("concept_count", 0),
                "avg_mastery": stat.get("avg_mastery") or 0.0,
                "due_count": stat.get("due_count") or 0,
                "parent_ids": parents.get(topic["id"], []),
                "child_ids": children.get(topic["id"], []),
            }
        )
    return result


def get_hierarchical_topic_map() -> list[dict]:
    """Root topics only, with stats aggregated over their whole subtree."""
    return query(
        """
        WITH RECURSIVE
        roots AS (
            SELECT id FROM topics WHERE id NOT IN (SELECT child_id FROM topic_relations)
        ),
        subtree(root_id, topic_id) AS (
            SELECT id, id FROM roots
            UNION
            SELECT s.root_id, tr.child_id
            FROM subtree s JOIN topic_relations tr ON tr.parent_id = s.topic_id
        ),
        root_concepts AS (
            SELECT DISTINCT s.root_id, ct.concept_id
            FROM subtree s JOIN concept_topics ct ON ct.topic_id = s.topic_id
        )
        SELECT t.id, t.title, t.description,
               (SELECT COUNT(*) - 1 FROM subtree s WHERE s.root_id = t.id) AS subtopic_count,
               COUNT(rc.concept_id) AS total_concepts,
               COALESCE(ROUND(AVG(c.mastery_level), 1), 0.0) AS avg_mastery,
               COALESCE(SUM(c.next_review_at <= ?), 0) AS due_count
        FROM roots r
        JOIN topics t ON t.id = r.id
        LEFT JOIN root_concepts rc ON rc.root_id = r.id
        LEFT JOIN concepts c ON c.id = rc.concept_id
        GROUP BY t.id
        ORDER BY t.title
        """,
        (now_iso(),),
    )
