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
from services import backup, pipeline, review_flow, state
from services.review_state import decide_scheduler_review_action, note_scheduler_reminder_delivery

logger = logging.getLogger(__name__)

_TICK_SECONDS = 60
_STARTUP_DELAY_SECONDS = 30
_task: asyncio.Task | None = None


class Notifier(Protocol):
    async def send_text(self, text: str) -> None: ...

    async def send_review(self, concept_id: int, message: str) -> None: ...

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


def _reminder_text(pending: dict) -> str:
    remaining = config.REVIEW_REMINDER_MAX - (pending.get("reminder_count", 0) + 1)
    title = pending.get("concept_title", "your review")
    if remaining > 0:
        plural = "s" if remaining != 1 else ""
        return (
            f"📚 **Reminder** — a review question on **{title}** is waiting for you. "
            f"Reply when you're ready! ({remaining} reminder{plural} left before I move on)"
        )
    return (
        f"📚 **Reminder** — last nudge about **{title}**! "
        "Reply when you're ready, or I'll pick a new concept next time."
    )


async def check_reviews(notifier: Notifier) -> None:
    """Send the next due review question, or nudge about the one still unanswered."""
    if _user_recently_active() or in_quiet_hours():
        return
    action, pending = decide_scheduler_review_action()
    if action == "wait":
        return
    if action == "remind":
        await notifier.send_text(_reminder_text(pending))
        note_scheduler_reminder_delivery(pending)
        return

    due = db.get_due_concepts(limit=1)
    payload = review_flow.build_review_payload(due[0]["id"]) if due else None
    if not payload:
        return
    quiz = await review_flow.generate_review_quiz_from_payload(
        payload, author="scheduler", source="scheduler"
    )
    if quiz.message.strip():
        await notifier.send_review(quiz.concept_id, quiz.message)


async def run_taxonomy(notifier: Notifier | None) -> None:
    """Let the taxonomy agent tidy the topic tree; risky changes become a proposal."""
    context = pipeline.handle_taxonomy()
    if not context:
        return
    report, proposed = await pipeline.call_taxonomy_loop(context)
    proposal_id = db.save_proposal("taxonomy", proposed) if proposed else None
    if notifier is None:
        return
    text = report.removeprefix("REPLY:").strip()
    if text:
        await notifier.send_text(f"🌿 **Weekly taxonomy reorganization**\n\n{text}")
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
