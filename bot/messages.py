"""Turn a chat payload (services.chat) into Discord messages with buttons."""

import discord

import config

DISCORD_LIMIT = 2000


def truncate(text: str, limit: int = DISCORD_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def split_message(text: str, limit: int = config.MAX_MESSAGE_LENGTH) -> list[str]:
    """Split long text into Discord-sized chunks, preferring line breaks."""
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", limit - 200, limit)
        cut = cut if cut > 0 else limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return [*chunks, text]


async def send_text(send, text: str, view: discord.ui.View | None = None) -> discord.Message:
    """Send text in as many messages as needed; the view goes on the last one."""
    chunks = split_message(text or "(empty response)")
    for chunk in chunks[:-1]:
        await send(chunk)
    return await send(chunks[-1], view=view) if view else await send(chunks[-1])


async def send_payload(send, payload: dict, *, heading: str = "") -> discord.Message:
    """Send a chat payload, attaching confirm / quiz / proposal buttons as needed."""
    from bot.views import ActionsView, ConfirmView, ProposalView

    text = f"{heading}\n{payload['message']}" if heading else payload["message"]
    view: discord.ui.View | None = None
    if payload.get("pending_action"):
        view = ConfirmView(payload["pending_action"])
    else:
        blocks = payload.get("actions") or []
        proposal = next((b for b in blocks if b["type"] == "proposal_review"), None)
        if proposal:
            view = ProposalView.from_block(proposal)
        elif blocks:
            view = ActionsView(blocks)
    message = await send_text(send, text or "Done.", view)
    if isinstance(view, ConfirmView):
        view.track(message)
    return message
