"""One entry point for every conversation surface (web UI, REST, Discord).

Each function returns a payload dict:
    {"type": "reply" | "error" | "pending_confirm", "message": str,
     "pending_action": dict | None, "actions": [UI blocks] (optional),
     "clear_history": True (optional)}
"""

import asyncio
import logging

from pydantic import BaseModel

import config
import db
from services import agent, backup, llm, prompts, proposals, quiz, state, tools

logger = logging.getLogger(__name__)

CONFIRMABLE = {"add_concept", "suggest_topic", "preference_update"}


def payload(
    message: str,
    *,
    kind: str = "reply",
    pending_action: dict | None = None,
    actions: list[dict] | None = None,
    clear_history: bool = False,
) -> dict:
    result = {"type": kind, "message": message, "pending_action": pending_action}
    if actions:
        result["actions"] = actions
    if clear_history:
        result["clear_history"] = True
    return result


def _record(user_text: str, reply: str) -> None:
    db.add_chat_message("user", user_text)
    db.add_chat_message("assistant", reply)


# --- UI blocks ---------------------------------------------------------------


def _button(label: str, action: dict, style: str = "secondary") -> dict:
    return {"label": label, "style": style, "action": action}


def question_actions(active: dict) -> list[dict]:
    """Multiple-choice options and the "I know this" button for a fresh question."""
    blocks = []
    if active.get("choices"):
        blocks.append(
            {
                "type": "multiple_choice",
                "title": "Choose an answer",
                "choices": [
                    {"label": c, "action": {"kind": "send_message", "message": f"I choose: {c}"}}
                    for c in active["choices"]
                ],
            }
        )
    concept_id = active["concept_ids"][0]
    if quiz.can_skip(concept_id):
        skip = _button("I know this", {"kind": "skip_quiz", "concept_id": concept_id})
        blocks.append({"type": "button_group", "title": "Quiz actions", "buttons": [skip]})
    return blocks


def followup_actions(concept_id: int, quality: int) -> list[dict]:
    """What to do after an answer: move on when it went well, explain when it did not."""
    next_due = _button("Next due", {"kind": "quiz_followup", "followup": "next_due"})
    again = _button(
        "Quiz again", {"kind": "quiz_followup", "followup": "quiz_again", "concept_id": concept_id}
    )
    if quality >= 3:
        next_due["style"] = "primary"
        buttons = [next_due, again]
    else:
        explain = _button(
            "Explain",
            {"kind": "quiz_followup", "followup": "explain", "concept_id": concept_id},
            "primary",
        )
        buttons = [explain, again, next_due]
    buttons.append(_button("Done", {"kind": "dismiss"}))
    return [{"type": "button_group", "title": "Quiz follow-up", "buttons": buttons}]


def question_payload(active: dict) -> dict:
    concept = db.get_concept(active["concept_ids"][0]) or {}
    footer = (
        f"\n\n📖 **{concept.get('title', '?')}** · score {concept.get('mastery_level', 0)}/100"
        f" · review #{concept.get('review_count', 0) + 1}"
    )
    return payload(active["question"] + footer, actions=question_actions(active))


# --- Quiz shortcuts that need no chat model ----------------------------------


async def _start_quiz(concept_id: int | None, user_text: str) -> dict:
    if concept_id is None:
        concept = quiz.next_concept_to_review()
        if concept is None:
            message = "Nothing to review yet. Ask me about something you want to learn!"
            _record(user_text, message)
            return payload(message)
        concept_id = concept["id"]
    try:
        active = await quiz.start_quiz(concept_id)
    except llm.LLMError as exc:
        logger.warning("Question generation failed: %s", exc)
        return payload("I couldn't write a question just now. Please try again.", kind="error")
    _record(user_text, active["question"])
    return question_payload(active)


def _skip(concept_id: int, source: str) -> dict:
    try:
        result = quiz.skip(concept_id, source=source)
    except ValueError as exc:
        return payload(str(exc), kind="error")
    message = (
        f"⏭️ Skipped — score {result['old_score']}→{result['new_score']}, "
        f"next review in {result['interval_days']} days."
    )
    return payload(message, actions=followup_actions(concept_id, 5))


# --- Slash commands ----------------------------------------------------------


def _due_summary() -> str:
    stats = db.get_review_stats()
    lines = [
        f"Due now: {stats['due_now']} · Concepts: {stats['total_concepts']} · "
        f"Avg score: {stats['avg_mastery']}/100 · Reviews this week: {stats['reviews_last_7d']}"
    ]
    due = db.get_due_concepts(limit=10)
    lines += [
        f"- {c['title']} — score {c['mastery_level']}/100, interval {c['interval_days']}d"
        for c in due
    ] or ["Nothing due right now."]
    return "\n".join(lines)


def topics_summary() -> str:
    topics = db.get_topic_map()
    if not topics:
        return "No topics yet. Ask me about something you want to learn!"
    by_id = {t["id"]: t for t in topics}
    lines: list[str] = []

    def walk(topic_id: int, depth: int, seen: set) -> None:
        if topic_id in seen:
            return
        seen.add(topic_id)
        t = by_id[topic_id]
        due = f", {t['due_count']} due" if t["due_count"] else ""
        lines.append(
            f"{'  ' * depth}- {t['title']} — {t['concept_count']} concepts, "
            f"avg score {t['avg_mastery']}{due}"
        )
        for child in t["child_ids"]:
            walk(child, depth + 1, seen)

    seen: set = set()
    for topic in topics:
        if not topic["parent_ids"]:
            walk(topic["id"], 0, seen)
    return "\n".join(lines)


def _persona(name: str) -> str:
    if not name:
        current = db.get_persona()
        names = ", ".join(
            f"{p} (active)" if p == current else p for p in db.get_available_personas()
        )
        return f"Personas: {names}. Switch with /persona <name>."
    try:
        db.set_persona(name.lower())
    except ValueError as exc:
        return str(exc)
    return f"Switched to the {name.lower()} persona."


class _PreferenceEdit(BaseModel):
    summary: str
    content: str


async def _propose_preference_edit(instruction: str) -> dict:
    current = (
        config.PREFERENCES_MD.read_text(encoding="utf-8") if config.PREFERENCES_MD.exists() else ""
    )
    reply = await llm.chat(
        [
            {"role": "system", "content": prompts.preferences_system_prompt()},
            {
                "role": "user",
                "content": f"Current file:\n{current}\n\nRequested change: {instruction}",
            },
        ],
        json_mode=True,
    )
    edit = _PreferenceEdit.model_validate_json(reply.content or "")
    message = f"Proposed preference update: {edit.summary}"
    return payload(
        message,
        kind="pending_confirm",
        pending_action={
            "action": "preference_update",
            "message": message,
            "params": {"content": edit.content},
        },
    )


async def _command(text: str, source: str) -> dict:
    command, _, args = text[1:].partition(" ")
    command, args = command.lower(), args.strip()
    if command == "learn":
        return await _agent_turn(args or "hello", source)
    if command == "review":
        return await _start_quiz(None, text)
    if command == "reorganize":
        try:
            message, actions = await proposals.reorganize()
        except llm.LLMError as exc:
            logger.warning("Taxonomy run failed: %s", exc)
            return payload(
                "The language model is unavailable right now. Please try again.", kind="error"
            )
        _record(text, message)
        return payload(message, actions=actions)
    if command == "preference" and args:
        return await _propose_preference_edit(args)
    if command == "clear":
        db.clear_chat_history()
        return payload("Chat history cleared.", clear_history=True)

    if command == "due":
        message = _due_summary()
    elif command == "topics":
        message = topics_summary()
    elif command == "persona":
        message = _persona(args)
    elif command == "preference":
        message = (
            config.PREFERENCES_MD.read_text(encoding="utf-8")
            if config.PREFERENCES_MD.exists()
            else "No preferences file yet."
        )
    elif command == "backup":
        message = await asyncio.to_thread(backup.run_backup_cycle)
    else:
        return payload(f"Unknown command /{command}.", kind="error")
    _record(text, message)
    return payload(message)


# --- Conversation ------------------------------------------------------------


async def _agent_turn(text: str, source: str) -> dict:
    try:
        reply, turn = await agent.chat_turn(text, source=source)
    except llm.LLMError as exc:
        logger.warning("Chat turn failed: %s", exc)
        return payload(
            "The language model is unavailable right now. Please try again.", kind="error"
        )
    if turn.started_quiz:
        return question_payload(turn.started_quiz)
    if turn.pending:
        turn.pending["message"] = reply
        return payload(reply, kind="pending_confirm", pending_action=turn.pending)
    if turn.graded:
        weakest = min(turn.graded, key=lambda r: r["quality"])
        return payload(reply, actions=followup_actions(weakest["concept_id"], weakest["quality"]))
    return payload(reply)


async def handle_message(text: str, *, source: str = "chat") -> dict:
    text = text.strip()
    if not text:
        return payload("Message cannot be empty.", kind="error")
    async with state.pipeline_serialized():
        state.mark_user_activity()
        if text.startswith("/"):
            return await _command(text, source)
        return await _agent_turn(text, source)


def _require_confirmable(action_data: dict) -> str:
    action = str(action_data.get("action", ""))
    if action not in CONFIRMABLE:
        raise ValueError(f"'{action}' is not something that can be confirmed")
    return action


async def confirm(action_data: dict, *, source: str = "chat") -> dict:
    action = _require_confirmable(action_data)
    params = action_data.get("params", {})
    async with state.pipeline_serialized():
        if action == "add_concept":
            result = tools.create_concept(params, source)
        elif action == "suggest_topic":
            result = tools.create_suggested_topic(params, source)
        else:
            config.PREFERENCES_MD.write_text(params.get("content", ""), encoding="utf-8")
            result = "Preferences updated."
        _record(f"[confirmed: {action}]", result)
    return payload(f"✅ {result}")


async def decline(action_data: dict, *, source: str = "chat") -> dict:
    action = _require_confirmable(action_data)
    db.add_chat_message("user", f"[declined: {action}]")
    return payload("Declined.")


async def handle_action(action: dict, *, source: str = "chat") -> dict:
    """Buttons: quiz navigation, skip, multiple choice and proposal decisions."""
    kind = str(action.get("kind", ""))
    concept_id = action.get("concept_id")
    if kind == "send_message":
        return await handle_message(str(action.get("message", "")), source=source)
    if kind == "dismiss":
        return payload("")
    if kind == "quiz_followup" and action.get("followup") == "explain":
        title = (db.get_concept(int(concept_id)) or {}).get("title", f"concept #{concept_id}")
        return await handle_message(
            f"I got the question on {title} wrong. Please explain it.", source=source
        )

    async with state.pipeline_serialized():
        state.mark_user_activity()
        if kind == "quiz_followup":
            target = int(concept_id) if action.get("followup") == "quiz_again" else None
            return await _start_quiz(target, f"[button: {action.get('followup')}]")
        if kind == "skip_quiz":
            return _skip(int(concept_id), source)
        if kind in {"apply_proposal_actions", "reject_proposals"}:
            return payload(await proposals.decide(action, approve=kind == "apply_proposal_actions"))
    raise ValueError(f"Unknown action kind '{kind}'")
