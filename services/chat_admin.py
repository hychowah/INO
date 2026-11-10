import json
from typing import Callable

import db
from services import pipeline
from services.chat_payload import build_chat_payload
from services.tools import set_action_source

_PROPOSAL_ITEM_ID_KEY = "_proposal_item_id"


def _button(label: str, action: dict, style: str = "secondary") -> dict:
    return {
        "label": label,
        "style": style,
        "action": action,
    }


def _proposal_button(
    label: str,
    action: dict,
    style: str = "secondary",
    ui_effect: str = "remove_item",
) -> dict:
    button = _button(label, action, style=style)
    button["ui_effect"] = ui_effect
    return button


def _proposal_review_block(
    title: str,
    items: list[dict],
    bulk_buttons: list[dict] | None = None,
    description: str | None = None,
) -> list[dict]:
    if not items:
        return []
    block = {"type": "proposal_review", "title": title, "items": items}
    if bulk_buttons:
        block["bulk_buttons"] = bulk_buttons
    if description:
        block["description"] = description
    return [block]


def _format_action_detail(action_data: dict) -> str:
    action_name = action_data.get("action", "unknown")
    params = action_data.get("params", {})

    if action_name in {"update_topic", "update_concept"}:
        target = params.get("title") or params.get("new_title") or "(untitled)"
        return f"Rename target: {target}"
    if action_name in {"unlink_topics", "unlink_concept", "delete_topic", "delete_concept"}:
        return json.dumps(params, default=str)
    return json.dumps(params, default=str) if params else ""


def _log_rejected_proposals(items: list[dict], source: str = "taxonomy") -> None:
    for item in items:
        db.log_action(
            action=item.get("action", "unknown"),
            params=item.get("params", {}),
            result_type="rejected",
            result="",
            source=source,
        )


def _proposal_item_id(item: dict, index: int, *, prefix: str) -> str:
    raw = item.get(_PROPOSAL_ITEM_ID_KEY)
    return str(raw) if raw else f"{prefix}-{index}"


def _with_proposal_item_ids(items: list[dict], *, prefix: str) -> list[dict]:
    prepared = []
    for index, item in enumerate(items):
        prepared_item = dict(item)
        prepared_item.setdefault(_PROPOSAL_ITEM_ID_KEY, f"{prefix}-{index}")
        prepared.append(prepared_item)
    return prepared


def _persist_proposal(proposal_type: str, items: list[dict]) -> tuple[int, list[dict]]:
    prepared_items = _with_proposal_item_ids(items, prefix=proposal_type)
    proposal_id = db.save_proposal(proposal_type, prepared_items)
    return proposal_id, prepared_items


def _proposal_type_from_source(source: str | None) -> str | None:
    normalized = str(source or "").lower().strip()
    return normalized if normalized == "taxonomy" else None


def _resolve_proposal_items(
    action: dict, *, expected_type: str | None = None
) -> tuple[dict, list[dict], list[dict]]:
    proposal_id_raw = action.get("proposal_id")
    if proposal_id_raw is None:
        raise ValueError("Action requires proposal_id")

    try:
        proposal_id = int(proposal_id_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("proposal_id must be an integer") from exc

    proposal = db.get_proposal(proposal_id)
    if proposal is None:
        raise ValueError("Proposal is no longer available")

    proposal_type = proposal["proposal_type"]
    if expected_type and proposal_type != expected_type:
        raise ValueError(f"Proposal #{proposal_id} is not a {expected_type} proposal")

    payload = proposal["payload"]
    if action.get("all"):
        return proposal, _with_proposal_item_ids(payload, prefix=proposal_type), []

    selected_ids = {
        str(item_id).strip()
        for item_id in action.get("proposal_item_ids", [])
        if str(item_id).strip()
    }
    if not selected_ids:
        raise ValueError("Action requires proposal_item_ids or all=true")

    selected = []
    remaining = []
    for index, item in enumerate(payload):
        normalized_item = dict(item)
        item_id = _proposal_item_id(normalized_item, index, prefix=proposal_type)
        normalized_item.setdefault(_PROPOSAL_ITEM_ID_KEY, item_id)
        if item_id in selected_ids:
            selected.append(normalized_item)
        else:
            remaining.append(normalized_item)

    if not selected:
        raise ValueError("Selected proposal items are no longer available")

    return proposal, selected, remaining


def _store_remaining_proposal_items(proposal: dict, remaining_items: list[dict]) -> None:
    proposal_id = int(proposal["id"])
    proposal_type = proposal["proposal_type"]
    if remaining_items:
        db.update_proposal_payload(
            proposal_id,
            _with_proposal_item_ids(remaining_items, prefix=proposal_type),
        )
        return
    db.delete_proposal(proposal_id)


def _action_proposal_actions(
    title: str,
    proposal_id: int,
    actions: list[dict],
    *,
    source: str = "taxonomy",
) -> list[dict]:
    items = []
    for idx, action_data in enumerate(actions):
        item_id = _proposal_item_id(action_data, idx, prefix=source)
        items.append(
            {
                "id": item_id,
                "label": action_data.get("message", action_data.get("action", "proposal")),
                "detail": _format_action_detail(action_data),
                "buttons": [
                    _proposal_button(
                        "Approve",
                        {
                            "kind": "apply_proposal_actions",
                            "proposal_id": proposal_id,
                            "proposal_item_ids": [item_id],
                            "source": source,
                        },
                        style="primary",
                    ),
                    _proposal_button(
                        "Reject",
                        {
                            "kind": "reject_proposals",
                            "proposal_id": proposal_id,
                            "proposal_item_ids": [item_id],
                            "source": source,
                        },
                    ),
                ],
            }
        )

    bulk_buttons = [
        _proposal_button(
            "Approve all",
            {
                "kind": "apply_proposal_actions",
                "proposal_id": proposal_id,
                "all": True,
                "source": source,
            },
            style="primary",
            ui_effect="remove_block",
        ),
        _proposal_button(
            "Reject all",
            {
                "kind": "reject_proposals",
                "proposal_id": proposal_id,
                "all": True,
                "source": source,
            },
            ui_effect="remove_block",
        ),
    ]
    return _proposal_review_block(title, items, bulk_buttons=bulk_buttons)


def _taxonomy_review_actions(proposed_actions: tuple[int, list[dict]]) -> list[dict]:
    proposal_id, proposal_payload = proposed_actions
    return _action_proposal_actions(
        "Taxonomy proposals",
        proposal_id,
        proposal_payload,
        source="taxonomy",
    )


def _format_applied_changes(label: str, summaries: list[str]) -> str:
    if summaries:
        return f"Applied {label} changes:\n" + "\n".join(f"- {line}" for line in summaries)
    return f"No {label} changes were applied."


async def execute_approved_actions(actions: list[dict], *, source: str = "taxonomy") -> list[str]:
    """Execute approved proposal actions while preserving their policy source."""
    set_action_source(source)

    summaries = []
    for action_data in actions:
        action_name = action_data.get("action", "unknown")
        action_msg = action_data.get("message", "")
        result = await pipeline.execute_action(action_data)

        result_clean = result
        for pfx in ("REPLY: ", "REPLY:", "FETCH: "):
            if result_clean.startswith(pfx):
                result_clean = result_clean[len(pfx) :]
                break

        is_error = "⚠️" in result_clean or result_clean.startswith("⚠")
        status = "❌" if is_error else "✅"
        summaries.append(f"{status} `{action_name}` — {action_msg[:80]}")

    return summaries


async def handle_reorganize_command(
    raw_text: str, *, record_exchange: Callable[[str, str], None]
) -> dict:
    existing_taxonomy = db.get_pending_proposal("taxonomy")
    if existing_taxonomy:
        message = "Taxonomy — pending proposal already exists in the database."
        record_exchange(raw_text, message)
        return build_chat_payload(
            message,
            actions=_taxonomy_review_actions(
                (
                    int(existing_taxonomy["id"]),
                    _with_proposal_item_ids(existing_taxonomy["payload"], prefix="taxonomy"),
                )
            ),
        )

    taxonomy_context = pipeline.handle_taxonomy()
    if not taxonomy_context:
        message = "Taxonomy — no topics found yet."
        record_exchange(raw_text, message)
        return build_chat_payload(message)

    final_result, proposed_actions = await pipeline.call_taxonomy_loop(taxonomy_context)
    msg = final_result.removeprefix("REPLY: ").removeprefix("REPLY:").strip()
    message = f"Taxonomy Reorganization\n\n{msg}" if msg else "Taxonomy Reorganization — complete."

    record_exchange(raw_text, message)
    if proposed_actions:
        taxonomy_proposal = _persist_proposal("taxonomy", proposed_actions)
        return build_chat_payload(message, actions=_taxonomy_review_actions(taxonomy_proposal))
    return build_chat_payload(message)


async def handle_proposal_action(action: dict) -> dict | None:
    kind = str(action.get("kind", "")).lower().strip()

    if kind == "apply_proposal_actions":
        action_source = str(action.get("source", "taxonomy")).lower().strip() or "taxonomy"
        proposal, actions, remaining_actions = _resolve_proposal_items(
            action,
            expected_type=_proposal_type_from_source(action_source),
        )
        summaries = await execute_approved_actions(actions, source=action_source)
        _store_remaining_proposal_items(proposal, remaining_actions)
        summary = _format_applied_changes(action_source.lower(), summaries)
        return build_chat_payload(summary)

    if kind == "reject_proposals":
        reject_source = str(action.get("source", "taxonomy"))
        proposal, items, remaining_items = _resolve_proposal_items(
            action,
            expected_type=_proposal_type_from_source(reject_source),
        )
        _log_rejected_proposals(items, source=reject_source)
        _store_remaining_proposal_items(proposal, remaining_items)
        return build_chat_payload(f"Rejected {len(items)} proposal(s).")

    return None
