"""Taxonomy changes that wait for the learner's approval, item by item."""

import logging

import db
from services import agent, tools

logger = logging.getLogger(__name__)

PROPOSAL_TYPE = "taxonomy"


def _with_item_ids(items: list[dict]) -> list[dict]:
    return [
        {**item, "_proposal_item_id": item.get("_proposal_item_id", f"{PROPOSAL_TYPE}-{i}")}
        for i, item in enumerate(items)
    ]


def save(items: list[dict]) -> int:
    return db.save_proposal(PROPOSAL_TYPE, _with_item_ids(items))


def review_block(proposal_id: int, items: list[dict]) -> list[dict]:
    """A proposal_review UI block with Approve / Reject per item and for all."""

    def button(label, kind, style="secondary", **extra):
        action = {"kind": kind, "proposal_id": proposal_id, "source": PROPOSAL_TYPE, **extra}
        return {"label": label, "style": style, "action": action, "ui_effect": "remove_item"}

    rows = []
    for item in _with_item_ids(items):
        item_id = item["_proposal_item_id"]
        rows.append(
            {
                "id": item_id,
                "label": item.get("message") or item["action"],
                "detail": item["action"],
                "buttons": [
                    button(
                        "Approve", "apply_proposal_actions", "primary", proposal_item_ids=[item_id]
                    ),
                    button("Reject", "reject_proposals", proposal_item_ids=[item_id]),
                ],
            }
        )
    bulk = [
        {
            **button("Approve all", "apply_proposal_actions", "primary", all=True),
            "ui_effect": "remove_block",
        },
        {**button("Reject all", "reject_proposals", all=True), "ui_effect": "remove_block"},
    ]
    return [
        {
            "type": "proposal_review",
            "title": "Taxonomy proposals",
            "items": rows,
            "bulk_buttons": bulk,
        }
    ]


async def apply_items(items: list[dict]) -> list[str]:
    """Run approved changes; returns one status line per change."""
    lines = []
    for item in items:
        result = await tools.run(item["action"], item["params"], tools.Turn(source=PROPOSAL_TYPE))
        mark = "❌" if result.startswith("Error") else "✅"
        lines.append(f"{mark} {item.get('message') or item['action']}: {result}")
    return lines


async def decide(action: dict, *, approve: bool) -> str:
    """Approve or reject some (or all) items of a stored proposal."""
    proposal = db.get_proposal(int(action["proposal_id"]))
    if proposal is None:
        raise ValueError("That proposal has expired or was already handled.")
    items = _with_item_ids(proposal["payload"])
    wanted = set(action.get("proposal_item_ids") or [])
    chosen = [i for i in items if action.get("all") or i["_proposal_item_id"] in wanted]
    rest = [i for i in items if i not in chosen]
    if not chosen:
        raise ValueError("Those proposal items are no longer available.")

    if approve:
        lines = await apply_items(chosen)
        message = "Applied taxonomy changes:\n" + "\n".join(f"- {line}" for line in lines)
    else:
        for item in chosen:
            db.log_action(item["action"], item["params"], "rejected", "", source=PROPOSAL_TYPE)
        message = f"Rejected {len(chosen)} proposal(s)."

    if rest:
        db.update_proposal_payload(proposal["id"], rest)
    else:
        db.delete_proposal(proposal["id"])
    return message


async def reorganize() -> tuple[str, list[dict]]:
    """/reorganize: the pending proposal if there is one, else a fresh taxonomy run.

    Returns the message and any proposal_review block.
    """
    pending = db.get_pending_proposal(PROPOSAL_TYPE)
    if pending:
        return (
            "Taxonomy changes from the last run are still waiting for you:",
            review_block(pending["id"], pending["payload"]),
        )
    report, proposed = await agent.run_taxonomy()
    message = report or (
        "No topics yet." if not db.get_all_topics() else "The topic tree looks fine."
    )
    return message, review_block(save(proposed), proposed) if proposed else []
