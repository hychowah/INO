"""The FastAPI app. Its lifespan also runs the scheduler and, when configured, Discord."""

import asyncio
import logging
import shutil
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import config
import db
from api import routes
from services import scheduler

logger = logging.getLogger(__name__)

FRONTEND_DIST = config.BASE_DIR / "frontend" / "dist"


def _ensure_preferences_file() -> None:
    if not config.PREFERENCES_MD.exists() and config.PREFERENCES_TEMPLATE_MD.exists():
        shutil.copy(config.PREFERENCES_TEMPLATE_MD, config.PREFERENCES_MD)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    _ensure_preferences_file()
    indexing = asyncio.create_task(asyncio.to_thread(db.index_missing))

    notifier = None
    if config.BOT_TOKEN:
        from bot import bot
        from bot.notifier import DiscordNotifier

        app.state.discord = asyncio.create_task(bot.start(config.BOT_TOKEN))
        notifier = DiscordNotifier(bot, config.AUTHORIZED_USER_ID)
    else:
        logger.info("LEARN_BOT_TOKEN not set: running without Discord")

    scheduler.start(notifier)
    try:
        yield
    finally:
        await scheduler.stop()
        indexing.cancel()
        if config.BOT_TOKEN:
            from bot import bot

            await bot.close()


app = FastAPI(title="INO", lifespan=lifespan)
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")
routes.register_routes(app)
