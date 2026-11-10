"""Discord events: plain messages from the authorized user are chat turns."""

import logging

from discord.ext import commands

import config
from bot.app import bot
from bot.messages import send_payload
from bot.views import pending_confirmations
from services import chat

logger = logging.getLogger(__name__)

_YES = {"yes", "y", "yeah", "yep", "sure", "ok", "okay", "add", "add it", "go ahead", "do it"}
_NO = {"no", "n", "nah", "nope", "skip", "no thanks", "pass"}


@bot.event
async def on_ready():
    logger.info("Discord connected as %s", bot.user)
    try:
        synced = await bot.tree.sync()
        logger.info("Synced %d slash command(s)", len(synced))
    except Exception:
        logger.exception("Failed to sync slash commands")


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, (commands.CheckFailure, commands.CommandNotFound)):
        return
    logger.error("Command error: %s", error, exc_info=error)
    await ctx.send(f"Error: {error}")


async def _answer_confirmation(message) -> bool:
    """A typed yes/no reply to a message with Add/Skip buttons resolves it."""
    if not message.reference:
        return False
    view = pending_confirmations.get(message.reference.message_id)
    word = message.content.lower().strip().rstrip(".!")
    if view is None or (word not in _YES and word not in _NO):
        return False
    note = await view.resolve(approve=word in _YES)
    for item in view.children:
        item.disabled = True
    if view.message:
        await view.message.edit(view=view)
    await message.reply(note)
    return True


@bot.event
async def on_message(message):
    if (
        message.author.bot
        or message.author.id != config.AUTHORIZED_USER_ID
        or message.content.startswith(("!", "/"))
        or not message.content.strip()
    ):
        await bot.process_commands(message)
        return
    if await _answer_confirmation(message):
        return
    try:
        async with message.channel.typing():
            result = await chat.handle_message(message.content, source="discord")
        await send_payload(message.reply, result)
    except Exception as exc:
        logger.exception("Message handler error")
        await message.reply(f"Error: {exc}")
