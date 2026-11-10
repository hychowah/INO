"""Scheduler delivery over Discord DMs to the authorized user."""

import discord

from bot.messages import send_payload, send_text
from bot.views import ProposalView
from services import chat


class DiscordNotifier:
    def __init__(self, bot: discord.Client, user_id: int):
        self._bot = bot
        self._user_id = user_id

    async def _user(self) -> discord.User:
        await self._bot.wait_until_ready()
        return await self._bot.fetch_user(self._user_id)

    async def send_text(self, text: str) -> None:
        await send_text((await self._user()).send, text)

    async def send_review(self, active_quiz: dict) -> None:
        user = await self._user()
        await send_payload(
            user.send, chat.question_payload(active_quiz), heading="📚 **Review time**"
        )

    async def send_proposals(self, proposal_id: int, items: list[dict]) -> None:
        lines = [f"**{i}.** {item['message']}" for i, item in enumerate(items, 1)]
        text = "⏳ **Topic changes needing your approval:**\n" + "\n".join(lines)
        view = ProposalView(
            proposal_id, [{"_proposal_item_id": f"taxonomy-{i}"} for i in range(len(items))]
        )
        await send_text((await self._user()).send, text, view)
