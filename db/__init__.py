"""Persistence layer. Import as `import db` and call `db.<function>()`."""

from db.action_log import (
    get_action_log,
    get_action_log_count,
    get_action_summary,
    get_distinct_actions,
    get_distinct_sources,
    get_rejected_renames,
    log_action,
)
from db.chat import (
    add_chat_message,
    clear_chat_history,
    get_chat_history,
    get_session,
    get_session_updated_at,
    set_session,
)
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
from db.core import init_db, normalize_dt, now_iso, parse_datetime
from db.preferences import (
    get_available_personas,
    get_persona,
    get_persona_content,
    set_persona,
)
from db.proposals import (
    delete_proposal,
    get_pending_proposal,
    get_proposal,
    save_proposal,
    update_proposal_payload,
)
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
from db.reviews import (
    add_remark,
    add_review,
    get_latest_remark,
    get_recent_reviews,
    get_recent_reviews_all,
    get_remarks,
    get_review_stats,
)
from db.scheduler_state import get_last_run, set_last_run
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
    search_similar_topics,
    search_topics,
    unlink_topics,
    update_topic,
)
from db.vectors import find_nearest_concepts, index_missing
