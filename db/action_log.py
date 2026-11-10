"""Audit trail of every action the tutor executed (shown on the Activity page)."""

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from db.core import execute, now_iso, query, query_one

logger = logging.getLogger(__name__)

_MAX_PARAMS_LEN = 2000
_MAX_RESULT_LEN = 500


def _truncate(text: str | None, limit: int) -> str | None:
    if text is None or len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def log_action(
    action: str, params: Any, result_type: str, result: str, source: str = "discord"
) -> int:
    params_str = json.dumps(params, default=str) if isinstance(params, dict) else params
    return execute(
        "INSERT INTO action_log (action, params, result_type, result, source, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            action,
            _truncate(None if params_str is None else str(params_str), _MAX_PARAMS_LEN),
            result_type,
            _truncate(str(result or ""), _MAX_RESULT_LEN),
            source,
            now_iso(),
        ),
    ).lastrowid


def _filters(
    action_filter: str | None,
    source_filter: str | None,
    since: datetime | None,
    search: str | None,
) -> tuple[str, list]:
    clauses, params = [], []
    if action_filter:
        clauses.append("action = ?")
        params.append(action_filter)
    if source_filter:
        clauses.append("source = ?")
        params.append(source_filter)
    if since:
        clauses.append("created_at >= ?")
        params.append(since.strftime("%Y-%m-%d %H:%M:%S"))
    if search:
        clauses.append("(action LIKE ? OR params LIKE ? OR result LIKE ?)")
        params.extend([f"%{search}%"] * 3)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def get_action_log(
    limit: int = 50,
    offset: int = 0,
    action_filter: str | None = None,
    source_filter: str | None = None,
    since: datetime | None = None,
    search: str | None = None,
) -> list[dict]:
    where, params = _filters(action_filter, source_filter, since, search)
    return query(
        f"SELECT * FROM action_log{where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        [*params, limit, offset],
    )


def get_action_log_count(
    action_filter: str | None = None,
    source_filter: str | None = None,
    since: datetime | None = None,
    search: str | None = None,
) -> int:
    where, params = _filters(action_filter, source_filter, since, search)
    return query_one(f"SELECT COUNT(*) AS n FROM action_log{where}", params)["n"]


def get_action_summary(days: int = 7) -> dict:
    """Action counts by type for the last `days` days and for today."""
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    today = datetime.now().strftime("%Y-%m-%d 00:00:00")

    def counts(start: str) -> dict[str, int]:
        rows = query(
            "SELECT action, COUNT(*) AS n FROM action_log WHERE created_at >= ? "
            "GROUP BY action ORDER BY n DESC",
            (start,),
        )
        return {row["action"]: row["n"] for row in rows}

    by_action, today_by_action = counts(since), counts(today)
    return {
        "days": days,
        "total": sum(by_action.values()),
        "today_total": sum(today_by_action.values()),
        "by_action": by_action,
        "today_by_action": today_by_action,
    }


def get_rejected_renames(days: int = 90) -> list[dict]:
    """Renames the user rejected recently, so the taxonomy job does not propose them again."""
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    rows = query(
        "SELECT id, action, params, created_at FROM action_log "
        "WHERE action IN ('update_topic', 'update_concept') AND result_type = 'rejected' "
        "AND created_at >= ? ORDER BY created_at DESC",
        (since,),
    )
    results = []
    for row in rows:
        try:
            params = json.loads(row["params"] or "{}")
        except json.JSONDecodeError:
            logger.warning("Skipping action_log #%s: params are not valid JSON", row["id"])
            continue
        results.append(
            {
                "action": row["action"],
                "target_id": params.get("topic_id") or params.get("concept_id"),
                "proposed_title": params.get("title") or params.get("new_title"),
                "rejected_at": row["created_at"],
            }
        )
    return results


def get_distinct_actions() -> list[str]:
    return [row["action"] for row in query("SELECT DISTINCT action FROM action_log ORDER BY 1")]


def get_distinct_sources() -> list[str]:
    return [row["source"] for row in query("SELECT DISTINCT source FROM action_log ORDER BY 1")]
