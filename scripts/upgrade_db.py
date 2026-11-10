"""Copy a pre-2026-11 INO install (knowledge.db + chat_history.db) into the new single-file schema.

    python scripts/upgrade_db.py --knowledge OLD/knowledge.db --chat OLD/chat_history.db
                                 [--out data/ino.db]

The old files are only read. The script refuses to overwrite an existing output file
and prints row counts for every table so the copy can be checked.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.core import SCHEMA_PATH, SCHEMA_VERSION  # noqa: E402

# (new table, source database alias, SELECT that maps old columns onto the new ones)
COPIES = [
    ("topics", "old", "SELECT id, title, description, created_at, updated_at FROM old.topics"),
    (
        "topic_relations",
        "old",
        "SELECT parent_id, child_id, created_at FROM old.topic_relations",
    ),
    (
        "concepts",
        "old",
        "SELECT id, title, description, COALESCE(mastery_level, 0), COALESCE(interval_days, 1), "
        "next_review_at, last_reviewed_at, COALESCE(review_count, 0), remark_summary, "
        "remark_updated_at, last_quiz_generator_output, created_at, updated_at FROM old.concepts",
    ),
    ("concept_topics", "old", "SELECT DISTINCT concept_id, topic_id FROM old.concept_topics"),
    (
        "concept_remarks",
        "old",
        "SELECT id, concept_id, content, created_at FROM old.concept_remarks",
    ),
    (
        "review_log",
        "old",
        "SELECT id, concept_id, question_asked, user_response, quality, llm_assessment, "
        "question_type, target_facet, question_difficulty, reviewed_at FROM old.review_log",
    ),
    (
        "concept_relations",
        "old",
        "SELECT id, concept_id_low, concept_id_high, relation_type, note, created_at "
        "FROM old.concept_relations",
    ),
    (
        "pending_proposals",
        "old",
        "SELECT id, proposal_type, payload, created_at, expires_at FROM old.pending_proposals",
    ),
    (
        "action_log",
        "old",
        "SELECT id, action, params, result_type, result, COALESCE(source, 'discord'), created_at "
        "FROM old.action_log",
    ),
    (
        "scheduled_review_reminders",
        "old",
        "SELECT 1, concept_id, question_text, first_sent_at, last_sent_at, reminder_count, "
        "status, updated_at FROM old.scheduled_review_reminders LIMIT 1",
    ),
    (
        "scheduler_state",
        "old",
        "SELECT job_name, last_run_at FROM old.scheduler_state "
        "WHERE job_name IN ('review_check', 'taxonomy', 'backup')",
    ),
    (
        "conversations",
        "chat",
        "SELECT role, COALESCE(content, ''), timestamp FROM chat.conversations "
        "WHERE role IN ('user', 'assistant') ORDER BY timestamp, id",
    ),
    (
        "session_state",
        "chat",
        "SELECT key, value, COALESCE(updated_at, datetime('now', 'localtime')) "
        "FROM chat.session_state WHERE value IS NOT NULL "
        "AND key NOT IN ('pipeline_turn_lease', 'user_activity_heartbeat', 'review_in_progress')",
    ),
]

# Rows that point at missing parents (left behind by older versions without FK enforcement).
ORPHAN_CLEANUP = [
    "DELETE FROM topic_relations WHERE parent_id NOT IN (SELECT id FROM topics) "
    "OR child_id NOT IN (SELECT id FROM topics)",
    "DELETE FROM concept_topics WHERE concept_id NOT IN (SELECT id FROM concepts) "
    "OR topic_id NOT IN (SELECT id FROM topics)",
    "DELETE FROM concept_remarks WHERE concept_id NOT IN (SELECT id FROM concepts)",
    "DELETE FROM review_log WHERE concept_id NOT IN (SELECT id FROM concepts)",
    "DELETE FROM concept_relations WHERE concept_id_low NOT IN (SELECT id FROM concepts) "
    "OR concept_id_high NOT IN (SELECT id FROM concepts)",
    "DELETE FROM scheduled_review_reminders WHERE concept_id NOT IN (SELECT id FROM concepts)",
]


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA main.table_info({table})")]


def upgrade(knowledge: Path, chat: Path, out: Path) -> dict[str, tuple[int, int]]:
    """Build `out` from the old files. Returns {table: (rows read, rows kept)}."""
    if out.exists():
        raise SystemExit(f"{out} already exists; move it away first.")
    out.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(out)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.execute("ATTACH DATABASE ? AS old", (f"file:{knowledge}?mode=ro",))
        conn.execute("ATTACH DATABASE ? AS chat", (f"file:{chat}?mode=ro",))
        read: dict[str, int] = {}
        with conn:
            for table, _source, select in COPIES:
                columns = _columns(conn, table)
                if table == "conversations":
                    columns = ["role", "content", "created_at"]
                rows = conn.execute(select).fetchall()
                marks = ",".join("?" * len(columns))
                conn.executemany(
                    f"INSERT INTO main.{table} ({', '.join(columns)}) VALUES ({marks})", rows
                )
                read[table] = len(rows)
            for statement in ORPHAN_CLEANUP:
                conn.execute(statement)
        problems = conn.execute("PRAGMA main.foreign_key_check").fetchall()
        if problems:
            raise SystemExit(f"Foreign key problems after copy: {problems[:5]}")
        return {
            table: (read[table], conn.execute(f"SELECT COUNT(*) FROM main.{table}").fetchone()[0])
            for table, _source, _select in COPIES
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--knowledge", type=Path, required=True, help="old knowledge.db")
    parser.add_argument("--chat", type=Path, required=True, help="old chat_history.db")
    parser.add_argument("--out", type=Path, default=Path("data/ino.db"), help="new database file")
    args = parser.parse_args()

    counts = upgrade(args.knowledge.resolve(), args.chat.resolve(), args.out)
    print(f"Wrote {args.out}")
    for table, (read, kept) in counts.items():
        note = "" if read == kept else f"  ({read - kept} orphaned rows dropped)"
        print(f"  {table:<28}{kept:>6}{note}")
    print("Embeddings are rebuilt automatically the first time INO starts.")


if __name__ == "__main__":
    main()
