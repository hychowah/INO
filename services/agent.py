"""The tool-calling loop behind a chat turn and the weekly taxonomy tidy-up."""

import json
import logging

import db
from services import llm, prompts, tools

logger = logging.getLogger(__name__)

CHAT_MAX_STEPS = 6
TAXONOMY_MAX_STEPS = 15
HISTORY_MESSAGES = 12


def describe(name: str, params: dict) -> str:
    """A one-line, human-readable description of a proposed change."""

    def topic(tid):
        return f"'{(db.get_topic(tid) or {}).get('title', f'#{tid}')}'"

    def concept(cid):
        return f"'{(db.get_concept(cid) or {}).get('title', f'#{cid}')}'"

    if name == "update_topic":
        return f"Rename topic {topic(params['topic_id'])} to '{params.get('title')}'"
    if name == "unlink_topics":
        return f"Take {topic(params['child_id'])} out of {topic(params['parent_id'])}"
    if name == "delete_topic":
        return f"Delete topic {topic(params['topic_id'])}"
    if name == "unlink_concept":
        return f"Remove {concept(params['concept_id'])} from {topic(params['topic_id'])}"
    return f"{name} {json.dumps(params)}"


async def _tool_loop(
    messages: list[dict],
    tool_names: list[str],
    turn: tools.Turn,
    *,
    max_steps: int,
    final_note: str,
    needs_approval: frozenset[str] = frozenset(),
) -> str:
    """Call the model until it answers in text. The last step forbids further tool calls."""
    schemas = tools.schemas(tool_names)
    for step in range(max_steps):
        final_step = step == max_steps - 1
        if final_step:
            messages.append({"role": "user", "content": final_note})
        reply = await llm.chat(messages, tools=schemas, tool_choice="none" if final_step else None)
        if not reply.tool_calls:
            return (reply.content or "").strip()
        messages.append(reply.model_dump(exclude_none=True))
        for call in reply.tool_calls:
            name, raw_args = call.function.name, call.function.arguments
            logger.info("tool %s %s", name, raw_args[:200])
            if name in needs_approval:
                params = json.loads(raw_args or "{}")
                if not any(p["action"] == name and p["params"] == params for p in turn.proposals):
                    turn.proposals.append(
                        {"action": name, "params": params, "message": describe(name, params)}
                    )
                result = "Recorded as a proposal; the learner will approve or reject it."
            else:
                result = await tools.run(name, raw_args, turn)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})
        if turn.started_quiz:
            return turn.started_quiz["question"]
    return ""


async def chat_turn(user_text: str, *, source: str) -> tuple[str, tools.Turn]:
    """Answer one learner message. Returns the reply and what the tools did."""
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in db.get_chat_history(limit=HISTORY_MESSAGES)
    ]
    messages = [
        {"role": "system", "content": prompts.chat_system_prompt()},
        *history,
        {"role": "user", "content": f"{prompts.chat_state_block()}\n\n{user_text}"},
    ]
    turn = tools.Turn(user_text=user_text, source=source)
    reply = await _tool_loop(
        messages,
        tools.CHAT_TOOLS,
        turn,
        max_steps=CHAT_MAX_STEPS,
        final_note="No more tool calls are available this turn. Reply to the learner now.",
    )
    reply = reply or "(no reply)"
    db.add_chat_message("user", user_text)
    db.add_chat_message("assistant", reply)
    return reply, turn


async def run_taxonomy() -> tuple[str, list[dict]]:
    """Tidy the topic tree. Safe changes run now; the rest come back as proposals."""
    context = prompts.taxonomy_context()
    if context is None:
        return "", []
    messages = [
        {"role": "system", "content": prompts.taxonomy_system_prompt()},
        {"role": "user", "content": context},
    ]
    turn = tools.Turn(source="taxonomy")
    report = await _tool_loop(
        messages,
        tools.TAXONOMY_TOOLS,
        turn,
        max_steps=TAXONOMY_MAX_STEPS,
        final_note="Your step budget is used up. Summarise what you changed and proposed.",
        needs_approval=frozenset(tools.TAXONOMY_NEEDS_APPROVAL),
    )
    return report, turn.proposals
