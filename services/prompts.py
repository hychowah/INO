"""Everything the models read: system prompts and the context blocks built from the database.

System prompts change only when a skill, persona or preference file changes, so the
provider's prefix cache keeps hitting. Anything that changes per turn (time, due
reviews, the quiz in progress) goes in a short state block on the newest user message.
"""

import json
import re
from datetime import datetime
from pathlib import Path

import config
import db

_SKILLS = {
    "chat": ["core", "quiz", "knowledge"],
    "taxonomy": ["taxonomy"],
    "question_generator": ["quiz_generator"],
    "preferences": ["preferences"],
}
_HTML_COMMENT = re.compile(r"<!--.*?-->\s*", re.DOTALL)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _skills(mode: str) -> str:
    texts = [_read(config.SKILLS_DIR / f"{name}.md") for name in _SKILLS[mode]]
    return _HTML_COMMENT.sub("", "\n\n".join(t for t in texts if t)).strip()


def _with_persona_and_preferences(base: str) -> str:
    parts = [base, "## Active Persona\n\n" + _HTML_COMMENT.sub("", db.get_persona_content())]
    preferences = _read(config.PREFERENCES_MD)
    if preferences:
        parts.append("## User Preferences\n\n" + preferences)
    return "\n\n".join(parts)


def chat_system_prompt() -> str:
    return _with_persona_and_preferences(_skills("chat"))


def question_generator_system_prompt() -> str:
    return _with_persona_and_preferences(_skills("question_generator"))


def taxonomy_system_prompt() -> str:
    return _skills("taxonomy")


def preferences_system_prompt() -> str:
    return _skills("preferences")


# --- Per-turn state ----------------------------------------------------------


def _ago(timestamp: str | None) -> str:
    then = db.parse_datetime(timestamp)
    if then is None:
        return "some time ago"
    minutes = int((datetime.now() - then).total_seconds() // 60)
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // (24 * 60)} days ago"


def chat_state_block() -> str:
    """Current facts the tutor needs on every turn, kept short."""
    now = datetime.now()
    lines = [f"Now: {now:%Y-%m-%d %H:%M} ({now:%A})"]

    roots = db.get_hierarchical_topic_map()
    if roots:
        lines.append("Knowledge map (root topics; call get_topic to see subtopics):")
        lines += [
            f"- [topic {t['id']}] {t['title']}: {t['total_concepts']} concepts, "
            f"{t['subtopic_count']} subtopics, avg score {t['avg_mastery']}, {t['due_count']} due"
            for t in roots
        ]
    else:
        lines.append("Knowledge map: empty, nothing tracked yet.")

    due = db.get_due_concepts(limit=5)
    if due:
        lines.append(f"Due for review: {db.get_due_count()} concepts. Most overdue:")
        lines += [f"- [concept {c['id']}] {c['title']} (score {c['mastery_level']})" for c in due]

    quiz = _active_quiz()
    if quiz:
        titles = ", ".join(
            f"[concept {cid}] {db.get_concept(cid)['title']}"
            for cid in quiz["concept_ids"]
            if db.get_concept(cid)
        )
        lines.append(
            f"Quiz in progress (asked {_ago(quiz['asked_at'])}, difficulty {quiz['difficulty']}) "
            f"on {titles}:\n  {quiz['question']}"
        )
    else:
        lines.append("No quiz in progress.")
    return "<state>\n" + "\n".join(lines) + "\n</state>"


def _active_quiz() -> dict | None:
    from services import quiz  # imported late: quiz imports this module

    return quiz.get_active()


# --- Question generator ------------------------------------------------------


def _concept_block(detail: dict, *, reviews: int = 5) -> list[str]:
    lines = [
        f"Description: {detail.get('description') or 'none'}",
        f"Score: {detail['mastery_level']}/100, interval {detail['interval_days']} days, "
        f"{detail['review_count']} reviews",
        f"Topics: {', '.join(t['title'] for t in detail.get('topics', [])) or 'none'}",
    ]
    if detail.get("remark_summary"):
        lines.append(f"Tutor's notes (updated {detail.get('remark_updated_at')}):")
        lines.append(f"  {detail['remark_summary']}")
    for review in detail.get("recent_reviews", [])[:reviews]:
        lines.append(f"- Q: {(review['question_asked'] or '')[:200]}")
        lines.append(f"  A: {(review['user_response'] or '')[:200]}")
        meta = ", ".join(
            f"{key}={review[key]}"
            for key in ("question_type", "target_facet", "question_difficulty")
            if review.get(key) is not None
        )
        lines.append(f"  Quality {review['quality']}/5. {meta}")
    return lines


def _related_concepts(concept_id: int, limit: int = 5) -> list[dict]:
    """Explicit relations first, then the nearest concepts by meaning."""
    related = [
        {"id": r["other_concept_id"], "why": r["relation_type"], "note": r.get("note")}
        for r in db.get_relations(concept_id)
    ]
    known = {concept_id, *(r["id"] for r in related)}
    related += [
        {"id": hit["id"], "why": f"similar meaning ({hit['score']:.2f})", "note": None}
        for hit in db.find_nearest_concepts(concept_id, limit=limit, min_score=0.5)
        if hit["id"] not in known
    ]
    return related[:limit]


def question_generator_context(concept_id: int) -> str | None:
    detail = db.get_concept_detail(concept_id)
    if not detail:
        return None
    lines = [f"## Primary concept: {detail['title']} (#{detail['id']})", *_concept_block(detail)]

    if detail.get("last_quiz_generator_output"):
        last = json.loads(detail["last_quiz_generator_output"])
        lines.append(
            f"Last generated question: type={last.get('question_type')}, "
            f"facet={last.get('target_facet')}, difficulty={last.get('difficulty')}. "
            f"Reasoning: {(last.get('reasoning') or '')[:300]}"
        )

    related = _related_concepts(concept_id)
    if related:
        lines.append("\n## Related concepts")
        for rel in related:
            other = db.get_concept_detail(rel["id"])
            if not other:
                continue
            lines.append(f"### {other['title']} (#{other['id']}, {rel['why']})")
            if rel["note"]:
                lines.append(f"Relation note: {rel['note'][:100]}")
            lines += _concept_block(other, reviews=2)
    return "\n".join(lines)


# --- Taxonomy ----------------------------------------------------------------


def taxonomy_context() -> str | None:
    """The whole topic tree plus renames the user already rejected."""
    topics = db.get_topic_map()
    if not topics:
        return None
    by_id = {t["id"]: t for t in topics}
    roots = [t for t in topics if not t["parent_ids"]]
    lines = [
        f"Topics: {len(topics)}, root topics: {len(roots)}, "
        f"concepts: {db.get_review_stats()['total_concepts']}",
        "",
        "## Topic tree (indent = depth; then the concepts directly in each topic)",
    ]
    seen: set[int] = set()

    def walk(topic_id: int, depth: int) -> None:
        if topic_id in seen:
            return
        seen.add(topic_id)
        topic = by_id[topic_id]
        titles = [c["title"] for c in db.get_concepts_for_topic(topic_id)]
        shown = "; ".join(titles[:8]) + (f"; +{len(titles) - 8} more" if len(titles) > 8 else "")
        lines.append(f"{'  ' * depth}[topic {topic_id}] {topic['title']}: {shown or 'no concepts'}")
        for child_id in sorted(topic["child_ids"]):
            walk(child_id, depth + 1)

    for root in roots:
        walk(root["id"], 0)

    rejected = db.get_rejected_renames(days=90)
    if rejected:
        lines += ["", "## Renames the user rejected (do not propose these again)"]
        lines += [f"- {r['action']} #{r['target_id']} -> {r['proposed_title']!r}" for r in rejected]
    return "\n".join(lines)
