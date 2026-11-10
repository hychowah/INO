-- INO schema. One SQLite file holds knowledge, chat history and runtime state.
-- Timestamps are local time, 'YYYY-MM-DD HH:MM:SS'.

CREATE TABLE topics (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    description TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Topics form a DAG: a topic may have several parents.
CREATE TABLE topic_relations (
    parent_id  INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    child_id   INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (parent_id, child_id)
);
CREATE INDEX idx_topic_relations_child ON topic_relations(child_id);

CREATE TABLE concepts (
    id                         INTEGER PRIMARY KEY AUTOINCREMENT,
    title                      TEXT NOT NULL,
    description                TEXT,
    mastery_level              INTEGER NOT NULL DEFAULT 0,  -- 0-100
    interval_days              INTEGER NOT NULL DEFAULT 1,
    next_review_at             TEXT,
    last_reviewed_at           TEXT,
    review_count               INTEGER NOT NULL DEFAULT 0,
    remark_summary             TEXT,  -- latest remark, the tutor's note to its future self
    remark_updated_at          TEXT,
    last_quiz_generator_output TEXT,  -- JSON from the most recent generated question
    created_at                 TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at                 TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE UNIQUE INDEX idx_concepts_title ON concepts(title COLLATE NOCASE);
CREATE INDEX idx_concepts_next_review ON concepts(next_review_at);

CREATE TABLE concept_topics (
    concept_id INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    topic_id   INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    PRIMARY KEY (concept_id, topic_id)
);
CREATE INDEX idx_concept_topics_topic ON concept_topics(topic_id);

CREATE TABLE concept_remarks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX idx_concept_remarks_concept ON concept_remarks(concept_id);

CREATE TABLE review_log (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id          INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    question_asked      TEXT,
    user_response       TEXT,
    quality             INTEGER,  -- 0-5, graded by the LLM
    llm_assessment      TEXT,
    question_type       TEXT,
    target_facet        TEXT,
    question_difficulty INTEGER,
    reviewed_at         TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX idx_review_log_concept ON review_log(concept_id);
CREATE INDEX idx_review_log_reviewed ON review_log(reviewed_at);

-- Undirected concept-to-concept edges, stored with the smaller id first.
CREATE TABLE concept_relations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    concept_id_low  INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    concept_id_high INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    relation_type   TEXT NOT NULL CHECK (relation_type IN (
        'builds_on', 'contrasts_with', 'commonly_confused', 'applied_together', 'same_phenomenon'
    )),
    note            TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (concept_id_low, concept_id_high),
    CHECK (concept_id_low < concept_id_high)
);
CREATE INDEX idx_concept_relations_high ON concept_relations(concept_id_high);

-- Embeddings for semantic search: float32 vectors, L2-normalised.
CREATE TABLE concept_vectors (
    concept_id INTEGER PRIMARY KEY REFERENCES concepts(id) ON DELETE CASCADE,
    model      TEXT NOT NULL,
    vector     BLOB NOT NULL
);
CREATE TABLE topic_vectors (
    topic_id INTEGER PRIMARY KEY REFERENCES topics(id) ON DELETE CASCADE,
    model    TEXT NOT NULL,
    vector   BLOB NOT NULL
);

-- Changes an LLM job proposed that need the user's approval.
CREATE TABLE pending_proposals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_type TEXT NOT NULL,
    payload       TEXT NOT NULL,  -- JSON list of actions
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    expires_at    TEXT NOT NULL
);

CREATE TABLE action_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    action      TEXT NOT NULL,
    params      TEXT,
    result_type TEXT,
    result      TEXT,
    source      TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX idx_action_log_filter ON action_log(action, source, created_at);

CREATE TABLE conversations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Small key/value store for cross-turn state (active persona, quiz in progress).
CREATE TABLE session_state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- The one scheduled review question waiting for an answer, if any.
CREATE TABLE scheduled_review_reminders (
    id             INTEGER PRIMARY KEY CHECK (id = 1),
    concept_id     INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    question_text  TEXT NOT NULL,
    first_sent_at  TEXT NOT NULL,
    last_sent_at   TEXT NOT NULL,
    reminder_count INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'answered', 'skipped', 'expired', 'cancelled')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE scheduler_state (
    job_name    TEXT PRIMARY KEY,
    last_run_at TEXT
);
