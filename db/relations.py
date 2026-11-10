"""Undirected concept-to-concept relations.

Each pair has at most one relation, stored with the smaller id as `concept_id_low`.
A concept may have at most MAX_RELATIONS_PER_CONCEPT relations, to keep them meaningful.

Relation types:
    builds_on          one is useful context for understanding the other
    contrasts_with     alternatives or opposites
    commonly_confused  easy to mix up
    applied_together   used together in practice
    same_phenomenon    different aspects of the same thing
"""

import sqlite3

from db.core import connect, execute, query

MAX_RELATIONS_PER_CONCEPT = 5
VALID_RELATION_TYPES = frozenset(
    {"builds_on", "contrasts_with", "commonly_confused", "applied_together", "same_phenomenon"}
)


def _relation_count(conn: sqlite3.Connection, concept_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM concept_relations WHERE concept_id_low = ? OR concept_id_high = ?",
        (concept_id, concept_id),
    ).fetchone()[0]


def _insert(
    conn: sqlite3.Connection, a: int, b: int, relation_type: str, note: str | None
) -> int | None:
    """Insert one relation unless it is a self-link, duplicate, over the cap or unknown."""
    if a == b or relation_type not in VALID_RELATION_TYPES:
        return None
    low, high = sorted((a, b))
    if any(_relation_count(conn, cid) >= MAX_RELATIONS_PER_CONCEPT for cid in (low, high)):
        return None
    try:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO concept_relations "
            "(concept_id_low, concept_id_high, relation_type, note) VALUES (?, ?, ?, ?)",
            (low, high, relation_type, note),
        )
    except sqlite3.IntegrityError:  # unknown concept id
        return None
    return cursor.lastrowid if cursor.rowcount else None


def add_relation(
    concept_id_a: int,
    concept_id_b: int,
    relation_type: str = "builds_on",
    note: str | None = None,
) -> int | None:
    """Create a relation. Returns its id, or None if it was rejected."""
    with connect() as conn:
        return _insert(conn, concept_id_a, concept_id_b, relation_type, note)


def add_relations_from_assess(
    concept_id: int, related_ids: list[int], relation_type: str = "builds_on"
) -> int:
    """Relate a quizzed concept to several others. Returns how many relations were created."""
    with connect() as conn:
        return sum(
            _insert(conn, concept_id, rid, relation_type, None) is not None
            for rid in related_ids
            if isinstance(rid, int)
        )


def get_relations(concept_id: int) -> list[dict]:
    """Relations of one concept, seen from that concept."""
    return query(
        """
        SELECT cr.id, cr.relation_type, cr.note,
               other.id AS other_concept_id,
               other.title AS other_title,
               other.mastery_level AS other_mastery
        FROM concept_relations cr
        JOIN concepts other ON other.id = CASE WHEN cr.concept_id_low = ?
                                               THEN cr.concept_id_high
                                               ELSE cr.concept_id_low END
        WHERE ? IN (cr.concept_id_low, cr.concept_id_high)
        ORDER BY cr.created_at DESC
        """,
        (concept_id, concept_id),
    )


def remove_relation(concept_id_a: int, concept_id_b: int) -> bool:
    low, high = sorted((concept_id_a, concept_id_b))
    return (
        execute(
            "DELETE FROM concept_relations WHERE concept_id_low = ? AND concept_id_high = ?",
            (low, high),
        ).rowcount
        > 0
    )


def get_all_relations() -> list[dict]:
    return query(
        """
        SELECT cr.id, cr.concept_id_low, cr.concept_id_high, cr.relation_type, cr.note,
               low.title AS low_title, high.title AS high_title
        FROM concept_relations cr
        JOIN concepts low ON low.id = cr.concept_id_low
        JOIN concepts high ON high.id = cr.concept_id_high
        ORDER BY cr.created_at DESC
        """
    )
