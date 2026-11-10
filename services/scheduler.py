"""Periodic jobs: due-review questions, the weekly taxonomy tidy-up and daily backups.

Jobs run one at a time under the shared turn lock, so they never interleave with a
conversation. Delivery goes through a Notifier (Discord today); without one, the
review job is skipped and taxonomy proposals simply wait in the database.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Protocol

import config
import db
from services import agent, backup, proposals, quiz, state

logger = logging.getLogger(__name__)

_TICK_SECONDS = 60
_STARTUP_DELAY_SECONDS = 30
_task: asyncio.Task | None = None


class Notifier(Protocol):
    async def send_text(self, text: str) -> None: ...

    async def send_review(self, active_quiz: dict) -> None: ...

    async def send_proposals(self, proposal_id: int, actions: list[dict]) -> None: ...


def in_quiet_hours(now: datetime | None = None) -> bool:
    start, end = config.QUIET_HOURS
    hour = (now or datetime.now()).hour
    return start <= hour or hour < end if start > end else start <= hour < end


def _user_recently_active() -> bool:
    last = state.get_last_user_activity()
    return last is not None and datetime.now() - last < timedelta(
        minutes=config.SESSION_TIMEOUT_MINUTES
    )


def _reminder_text(active: dict) -> str:
    remaining = config.REVIEW_REMINDER_MAX - active.get("reminders_sent", 0) - 1
    concept = db.get_concept(active["concept_ids"][0]) or {"title": "your review"}
    if remaining > 0:
        plural = "s" if remaining != 1 else ""
        return (
            f"📚 **Reminder** — a review question on **{concept['title']}** is waiting for you. "
            f"Reply when you're ready! ({remaining} reminder{plural} left before I move on)"
        )
    return (
        f"📚 **Reminder** — last nudge about **{concept['title']}**! "
        "Reply when you're ready, or I'll pick a new concept next time."
    )


async def check_reviews(notifier: Notifier) -> None:
    """Send the next due review question, or nudge about the one still unanswered."""
    if _user_recently_active() or in_quiet_hours():
        return
    active = quiz.get_active()
    if active:
        waited = datetime.now() - db.parse_datetime(active["last_sent_at"])
        if waited < timedelta(hours=config.REVIEW_NAG_COOLDOWN_HOURS):
            return
        if active.get("scheduled") and active.get("reminders_sent", 0) < config.REVIEW_REMINDER_MAX:
            await notifier.send_text(_reminder_text(active))
            quiz.note_reminder_sent()
            return
        quiz.clear_active()  # reminders used up, or an interactive quiz left unanswered

    due = db.get_due_concepts(limit=1)
    if due:
        await notifier.send_review(await quiz.start_quiz(due[0]["id"], scheduled=True))


async def run_taxonomy(notifier: Notifier | None) -> None:
    """Let the taxonomy agent tidy the topic tree; risky changes become a proposal."""
    report, proposed = await agent.run_taxonomy()
    proposal_id = proposals.save(proposed) if proposed else None
    if notifier is None:
        return
    if report:
        await notifier.send_text(f"🌿 **Weekly taxonomy reorganization**\n\n{report}")
    if proposal_id:
        await notifier.send_proposals(proposal_id, proposed)


async def run_backup() -> None:
    logger.info(await asyncio.to_thread(backup.run_backup_cycle))


def _jobs(notifier: Notifier | None) -> list[tuple[str, timedelta, Callable[[], Awaitable]]]:
    jobs = []
    if notifier is not None:
        interval = timedelta(minutes=config.REVIEW_CHECK_INTERVAL_MINUTES)
        jobs.append(("review_check", interval, lambda: check_reviews(notifier)))
    jobs.append(
        (
            "taxonomy",
            timedelta(hours=config.TAXONOMY_INTERVAL_HOURS),
            lambda: run_taxonomy(notifier),
        )
    )
    jobs.append(("backup", timedelta(hours=config.BACKUP_INTERVAL_HOURS), run_backup))
    return jobs


async def run_due_jobs(notifier: Notifier | None, now: datetime | None = None) -> None:
    """Run every job whose interval has elapsed. A busy turn lock defers the rest."""
    now = now or datetime.now()
    for name, interval, job in _jobs(notifier):
        last_run = db.parse_datetime(db.get_last_run(name))
        if last_run and now < last_run + interval:
            continue
        if state.pipeline_busy():
            return  # a conversation is in progress; try again next tick
        async with state.pipeline_serialized():
            try:
                await job()
            except Exception:
                logger.exception("Scheduled job %s failed", name)
        db.set_last_run(name, now.strftime("%Y-%m-%d %H:%M:%S"))


async def _loop(notifier: Notifier | None) -> None:
    await asyncio.sleep(_STARTUP_DELAY_SECONDS)
    while True:
        await run_due_jobs(notifier)
        await asyncio.sleep(_TICK_SECONDS)


def start(notifier: Notifier | None = None) -> None:
    global _task
    _task = asyncio.create_task(_loop(notifier), name="scheduler")


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
        _task = None
