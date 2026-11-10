"""Slash commands. Each forwards to the same command handling the web chat uses."""

from discord.ext import commands

from bot.app import bot
from bot.auth import authorized_only
from bot.messages import send_payload
from services import chat


async def _run(ctx: commands.Context, text: str) -> None:
    if ctx.interaction:
        await ctx.interaction.response.defer()
        send = ctx.interaction.followup.send
    else:
        send = ctx.send
    async with ctx.channel.typing():
        result = await chat.handle_message(text, source="discord")
    await send_payload(send, result)


@bot.hybrid_command(name="learn", description="Ask a question, get quizzed, track what you learn")
@authorized_only()
async def learn(ctx, *, text: str = "hello"):
    await _run(ctx, text)


@bot.hybrid_command(name="review", description="Get a review question for your next due concept")
@authorized_only()
async def review(ctx):
    await _run(ctx, "/review")


@bot.hybrid_command(name="due", description="Show concepts due for review")
@authorized_only()
async def due(ctx):
    await _run(ctx, "/due")


@bot.hybrid_command(name="topics", description="Show your knowledge map")
@authorized_only()
async def topics(ctx):
    await _run(ctx, "/topics")


@bot.hybrid_command(name="persona", description="Show or switch the tutor's persona")
@authorized_only()
async def persona(ctx, name: str = ""):
    await _run(ctx, f"/persona {name}")


@bot.hybrid_command(name="preference", description="Show your preferences, or describe a change")
@authorized_only()
async def preference(ctx, *, change: str = ""):
    await _run(ctx, f"/preference {change}")


@bot.hybrid_command(name="reorganize", description="Tidy up the topic tree now")
@authorized_only()
async def reorganize(ctx):
    await _run(ctx, "/reorganize")


@bot.hybrid_command(name="backup", description="Back up the database now")
@authorized_only()
async def backup(ctx):
    await _run(ctx, "/backup")


@bot.hybrid_command(name="clear", description="Clear the chat history")
@authorized_only()
async def clear(ctx):
    await _run(ctx, "/clear")


@bot.hybrid_command(name="sync", description="Register slash commands with Discord")
@authorized_only()
async def sync(ctx):
    synced = await bot.tree.sync()
    await ctx.send(f"Synced {len(synced)} commands.")
