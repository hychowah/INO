"""The one-off upgrade from the old two-file, multi-user schema (v18)."""

import sqlite3

import pytest

from scripts.upgrade_db import upgrade

OLD_KNOWLEDGE = """
CREATE TABLE topics (id INTEGER PRIMARY KEY, title TEXT, description TEXT, user_id TEXT,
    created_at DATETIME, updated_at DATETIME);
CREATE TABLE topic_relations (parent_id INTEGER, child_id INTEGER, created_at DATETIME);
CREATE TABLE concepts (id INTEGER PRIMARY KEY, title TEXT, description TEXT,
    mastery_level INTEGER, ease_factor REAL, interval_days INTEGER, next_review_at DATETIME,
    last_reviewed_at DATETIME, review_count INTEGER, user_id TEXT, created_at DATETIME,
    updated_at DATETIME, remark_summary TEXT, remark_updated_at DATETIME,
    last_quiz_generator_output TEXT);
CREATE TABLE concept_topics (concept_id INTEGER, topic_id INTEGER);
CREATE TABLE concept_remarks (id INTEGER PRIMARY KEY, concept_id INTEGER, content TEXT,
    user_id TEXT, created_at DATETIME);
CREATE TABLE review_log (id INTEGER PRIMARY KEY, concept_id INTEGER, question_asked TEXT,
    user_response TEXT, quality INTEGER, llm_assessment TEXT, user_id TEXT,
    reviewed_at DATETIME, question_type TEXT, target_facet TEXT, question_difficulty INTEGER);
CREATE TABLE concept_relations (id INTEGER PRIMARY KEY, concept_id_low INTEGER,
    concept_id_high INTEGER, relation_type TEXT, note TEXT, created_at DATETIME);
CREATE TABLE pending_proposals (id INTEGER PRIMARY KEY, user_id TEXT, proposal_type TEXT,
    payload TEXT, discord_message_id INTEGER, created_at DATETIME, expires_at DATETIME);
CREATE TABLE action_log (id INTEGER PRIMARY KEY, action TEXT, params TEXT, result_type TEXT,
    result TEXT, source TEXT, user_id TEXT, created_at DATETIME);
CREATE TABLE scheduled_review_reminders (user_id TEXT PRIMARY KEY, concept_id INTEGER,
    question_text TEXT, first_sent_at DATETIME, last_sent_at DATETIME, reminder_count INTEGER,
    status TEXT, created_at DATETIME, updated_at DATETIME);
CREATE TABLE scheduler_state (job_name TEXT PRIMARY KEY, last_run_at DATETIME,
    last_success_at DATETIME, last_error TEXT, updated_at DATETIME);
INSERT INTO topics VALUES (1, 'Metals', NULL, 'default', '2026-03-01 10:00:00',
    '2026-03-01 10:00:00');
INSERT INTO concepts VALUES (1, '316L steel', 'chloride resistant', 40, 2.5, 20,
    '2026-04-01 09:00:00', '2026-03-10 09:00:00', 3, 'default', '2026-03-01 10:00:00',
    '2026-03-10 09:00:00', 'struggles with Mo', '2026-03-10 09:00:00', NULL);
INSERT INTO concept_topics VALUES (1, 1), (1, 99);
INSERT INTO concept_remarks VALUES (1, 1, 'struggles with Mo', 'default', '2026-03-10 09:00:00');
INSERT INTO review_log VALUES (1, 1, 'Why 316L?', 'molybdenum', 4, 'good', 'default',
    '2026-03-10 09:00:00', 'mechanism', 'Mo role', 45);
INSERT INTO action_log VALUES (1, 'assess', '{}', 'reply', 'ok', 'discord', 'default',
    '2026-03-10 09:00:00');
INSERT INTO scheduled_review_reminders VALUES ('default', 1, 'Q?', '2026-03-11 09:00:00',
    '2026-03-11 09:00:00', 1, 'pending', '2026-03-11 09:00:00', '2026-03-11 09:00:00');
INSERT INTO scheduler_state VALUES ('taxonomy', '2026-03-09 00:00:00', NULL, NULL, NULL),
    ('scheduler_owner_heartbeat', '2026-03-09 00:00:00', NULL, NULL, NULL);
"""

OLD_CHAT = """
CREATE TABLE conversations (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT,
    user_id TEXT, timestamp DATETIME);
CREATE TABLE session_state (user_id TEXT, key TEXT, value TEXT, updated_at DATETIME,
    PRIMARY KEY (user_id, key));
INSERT INTO conversations VALUES (1, 'learn', 'user', 'hi', 'default', '2026-03-10 08:00:00'),
    (2, 'learn', 'assistant', 'hello', 'default', '2026-03-10 08:00:01');
INSERT INTO session_state VALUES ('default', 'persona', 'coach', '2026-03-10 08:00:00'),
    ('__runtime__', 'pipeline_turn_lease', '{}', '2026-03-10 08:00:00');
"""


@pytest.fixture
def old_install(tmp_path):
    knowledge, chat = tmp_path / "knowledge.db", tmp_path / "chat_history.db"
    for path, script in ((knowledge, OLD_KNOWLEDGE), (chat, OLD_CHAT)):
        with sqlite3.connect(path) as conn:
            conn.executescript(script)
    return knowledge, chat


def test_upgrade_copies_learning_history_and_drops_runtime_leftovers(old_install, tmp_path):
    out = tmp_path / "ino.db"
    counts = upgrade(*old_install, out)

    assert counts["concepts"] == (1, 1)
    assert counts["concept_topics"] == (2, 1)  # link to the missing topic 99 is dropped
    assert counts["scheduler_state"] == (1, 1)
    with sqlite3.connect(out) as conn:
        assert conn.execute(
            "SELECT title, mastery_level, review_count FROM concepts"
        ).fetchall() == [("316L steel", 40, 3)]
        assert conn.execute("SELECT key, value FROM session_state").fetchall() == [
            ("persona", "coach")
        ]
        assert conn.execute("SELECT role, content FROM conversations ORDER BY id").fetchall() == [
            ("user", "hi"),
            ("assistant", "hello"),
        ]
        assert conn.execute("SELECT id, status FROM scheduled_review_reminders").fetchall() == [
            (1, "pending")
        ]


def test_upgrade_refuses_to_overwrite(old_install, tmp_path):
    out = tmp_path / "ino.db"
    out.write_text("existing")
    with pytest.raises(SystemExit):
        upgrade(*old_install, out)
