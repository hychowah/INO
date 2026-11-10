"""Scheduler delivery over Discord DMs to the authorized user."""

import discord

from bot.handler import _handle_user_message
from bot.messages import send_review_question
from services.formatting import truncate_for_discord
from services.review_state import register_scheduler_review_delivery
from services.views import ProposedActionsView


class DiscordNotifier:
    def __init__(self, bot: discord.Client, user_id: int):
        self._bot = bot
        self._user_id = user_id

    async def _user(self) -> discord.User:
        await self._bot.wait_until_ready()
        return await self._bot.fetch_user(self._user_id)

    async def send_text(self, text: str) -> None:
        await (await self._user()).send(truncate_for_discord(text))

    async def send_review(self, concept_id: int, message: str) -> None:
        user = await self._user()
        await send_review_question(
            user.send,
            message,
            concept_id,
            _handle_user_message,
            on_sent=register_scheduler_review_delivery,
        )

    async def send_proposals(self, proposal_id: int, actions: list[dict]) -> None:
        lines = [
            f"**{i}.** `{action.get('action', 'unknown')}` — {action.get('message', '')[:80]}"
            for i, action in enumerate(actions, 1)
        ]
        text = "⏳ **Changes needing your approval:**\n\n" + "\n".join(lines)
        view = ProposedActionsView(proposal_id, actions, source="taxonomy")
        await (await self._user()).send(content=truncate_for_discord(text), view=view)
