"""In-process coordination shared by the web API, Discord and the scheduler.

Everything runs in one process and one event loop, so a single asyncio.Lock is
enough to keep one conversational turn (or background job) at a time.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime

import db

_turn_lock = asyncio.Lock()
_last_activity_at: datetime | None = None


@asynccontextmanager
async def pipeline_serialized():
    """Hold the turn lock for the duration of the block."""
    async with _turn_lock:
        yield


def pipeline_busy() -> bool:
    return _turn_lock.locked()


def mark_user_activity() -> None:
    global _last_activity_at
    _last_activity_at = datetime.now()


def get_last_user_activity() -> datetime | None:
    return _last_activity_at


def begin_interactive_turn() -> None:
    """Common preamble for a user turn: note the activity and clear the answered flag."""
    mark_user_activity()
    db.set_session("quiz_answered", None)
