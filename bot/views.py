"""Discord buttons. Every click goes through services.chat, the same as the web UI."""

import logging

import discord

from bot.messages import send_payload, truncate
from services import chat

logger = logging.getLogger(__name__)

TIMEOUT = 24 * 3600
_STYLES = {"primary": discord.ButtonStyle.primary, "secondary": discord.ButtonStyle.secondary}

# Pending confirmations by Discord message id, so a typed "yes" / "no" reply also works.
pending_confirmations: dict[int, "ConfirmView"] = {}


class _Button(discord.ui.Button):
    def __init__(self, label: str, style: discord.ButtonStyle, on_click, row: int | None = None):
        super().__init__(label=label[:80], style=style, row=row)
        self._on_click = on_click

    async def callback(self, interaction: discord.Interaction):
        await self._on_click(interaction, self)


class ConfirmView(discord.ui.View):
    """Approve or decline something the tutor proposed (a concept, a topic, preferences)."""

    LABELS = {"add_concept": "Add concept", "suggest_topic": "Add topic"}

    def __init__(self, action_data: dict):
        super().__init__(timeout=TIMEOUT)
        self.action_data = action_data
        self.message: discord.Message | None = None
        self.decided = False
        label = self.LABELS.get(action_data.get("action"), "Apply")
        self.add_item(_Button(label, discord.ButtonStyle.success, self._accept))
        self.add_item(_Button("Skip", discord.ButtonStyle.secondary, self._decline))

    def track(self, message: discord.Message) -> None:
        self.message = message
        pending_confirmations[message.id] = self

    async def resolve(self, approve: bool) -> str:
        """Confirm or decline once; returns the note to show."""
        if self.decided:
            return ""
        self.decided = True
        self.stop()
        if self.message:
            pending_confirmations.pop(self.message.id, None)
        if approve:
            return (await chat.confirm(self.action_data, source="discord"))["message"]
        await chat.decline(self.action_data, source="discord")
        return "Skipped."

    async def _finish(self, interaction: discord.Interaction, approve: bool) -> None:
        await interaction.response.defer()
        note = await self.resolve(approve)
        for item in self.children:
            item.disabled = True
        original = interaction.message.content or ""
        await interaction.message.edit(content=truncate(f"{original}\n\n{note}"), view=self)

    async def _accept(self, interaction, _button):
        await self._finish(interaction, True)

    async def _decline(self, interaction, _button):
        await self._finish(interaction, False)


class ActionsView(discord.ui.View):
    """Quiz buttons (multiple choice, skip, next due, explain...). Single use."""

    def __init__(self, blocks: list[dict]):
        super().__init__(timeout=TIMEOUT)
        for block in blocks:
            if block["type"] == "multiple_choice":
                for choice in block["choices"]:
                    self._add(choice["label"], "secondary", choice["action"])
            elif block["type"] == "button_group":
                for button in block["buttons"]:
                    self._add(button["label"], button.get("style", "secondary"), button["action"])

    def _add(self, label: str, style: str, action: dict) -> None:
        async def on_click(interaction: discord.Interaction, _button):
            for item in self.children:
                item.disabled = True
            await interaction.response.edit_message(view=self)
            self.stop()
            if action.get("kind") == "dismiss":
                return
            async with interaction.channel.typing():
                result = await chat.handle_action(action, source="discord")
            if result["message"] or result.get("actions"):
                await send_payload(interaction.followup.send, result)

        self.add_item(_Button(label, _STYLES.get(style, discord.ButtonStyle.secondary), on_click))


class ProposalView(discord.ui.View):
    """Approve or reject each taxonomy change, or all at once."""

    def __init__(self, proposal_id: int, items: list[dict]):
        super().__init__(timeout=TIMEOUT)
        self.proposal_id = proposal_id
        for index, item in enumerate(items[:10]):  # Discord allows 25 buttons per message
            row = min(index // 2, 3)
            for approve in (True, False):
                label = f"{'✅' if approve else '❌'} {index + 1}"
                style = discord.ButtonStyle.success if approve else discord.ButtonStyle.danger
                self.add_item(
                    _Button(label, style, self._decide([item["_proposal_item_id"]], approve), row)
                )
        for approve in (True, False):
            label = "Approve all" if approve else "Reject all"
            style = discord.ButtonStyle.success if approve else discord.ButtonStyle.danger
            self.add_item(_Button(label, style, self._decide(None, approve), row=4))

    @classmethod
    def from_block(cls, block: dict) -> "ProposalView":
        proposal_id = block["bulk_buttons"][0]["action"]["proposal_id"]
        items = [{"_proposal_item_id": item["id"]} for item in block["items"]]
        return cls(proposal_id, items)

    def _decide(self, item_ids: list[str] | None, approve: bool):
        async def on_click(interaction: discord.Interaction, button: discord.ui.Button):
            action = {
                "kind": "apply_proposal_actions" if approve else "reject_proposals",
                "proposal_id": self.proposal_id,
            }
            action.update({"proposal_item_ids": item_ids} if item_ids else {"all": True})
            targets = (
                self.children
                if item_ids is None
                else [b for b in self.children if b.label.endswith(f" {button.label.split()[-1]}")]
            )
            for item in targets:
                item.disabled = True
            await interaction.response.edit_message(view=self)
            try:
                result = await chat.handle_action(action, source="discord")
            except ValueError as exc:
                result = {"message": str(exc)}
            await interaction.followup.send(truncate(result["message"]))

        return on_click
