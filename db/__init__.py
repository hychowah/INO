"""
Database package for Learning Agent.
Re-exports all public functions for backward compatibility.

Import as `import db` — all existing `db.function()` calls continue to work.
Individual submodules can also be imported directly for focused work:
  from db.topics import add_topic, get_topic
  from db.concepts import get_due_concepts
  etc.
"""

# Core: init, helpers, connection
# Action Log (audit trail)
from db.action_log import (
    get_action_log,
    get_action_log_count,
    get_action_summary,
    get_distinct_actions,
    get_distinct_sources,
    get_rejected_renames,
    log_action,
)

# Chat & Session
from db.chat import (
    add_chat_message,
    clear_chat_history,
    clear_session,
    get_chat_history,
    get_session,
    get_session_updated_at,
    set_session,
)

# Concepts
from db.concepts import (
    add_concept,
    delete_concept,
    find_concept_by_title,
    get_all_concepts_summary,
    get_all_concepts_with_topics,
    get_concept,
    get_concept_detail,
    get_concept_topic_edges,
    get_concepts_for_topic,
    get_due_concepts,
    get_due_count,
    get_due_forecast,
    get_forecast_bucket_concepts,
    get_next_review_concept,
    link_concept,
    search_concepts,
    unlink_concept,
    update_concept,
)
from db.core import (
    CHAT_DB,
    DATA_DIR,
    KNOWLEDGE_DB,
    SCHEMA_VERSION,
    _conn,
    _connection,
    _normalize_dt_str,
    _now_iso,
    _parse_datetime,
    init_databases,
)

# Preferences (persona selection)
from db.preferences import (
    DEFAULT_PERSONA,
    PERSONAS_DIR,
    get_available_personas,
    get_persona,
    get_persona_content,
    set_persona,
)
from db.proposals import (
    cleanup_expired as cleanup_expired_proposals,
)
from db.proposals import (
    delete_proposal,
    get_pending_proposal,
    get_proposal,
    save_proposal,
    update_proposal_message_id,
    update_proposal_payload,
)

# Concept Relations (cross-concept edges)
from db.relations import (
    MAX_RELATIONS_PER_CONCEPT,
    VALID_RELATION_TYPES,
    add_relation,
    add_relations_from_assess,
    get_all_relations,
    get_relations,
    remove_relation,
)
from db.review_reminders import (
    get_scheduled_review_reminder,
    resolve_scheduled_review_reminder,
    update_scheduled_review_reminder_delivery,
    upsert_scheduled_review_reminder,
)

# Reviews & Remarks
from db.reviews import (
    add_remark,
    add_review,
    get_latest_remark,
    get_recent_reviews,
    get_recent_reviews_all,
    get_remarks,
    get_review_stats,
)

# Proposals (confirmation flows)
from db.scheduler_state import (
    acquire_scheduler_owner,
    get_scheduler_owner,
    get_scheduler_state,
    get_scheduler_states,
    heartbeat_scheduler_owner,
    release_scheduler_owner,
    upsert_scheduler_state,
)

# Topics
from db.topics import (
    add_topic,
    delete_topic,
    find_topic_by_title,
    get_all_topics,
    get_hierarchical_topic_map,
    get_topic,
    get_topic_children,
    get_topic_map,
    get_topic_parents,
    get_topic_relations,
    link_topics,
    search_topics,
    unlink_topics,
    update_topic,
)

# Vector store (semantic search)
try:
    from db.vectors import find_nearest_concepts, search_similar_concepts, search_similar_topics

    VECTORS_AVAILABLE = True
except ImportError:
    VECTORS_AVAILABLE = False
