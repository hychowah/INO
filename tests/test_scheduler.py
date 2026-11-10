from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

import db
from services import scheduler, state
from services.review_flow import ReviewQuizResult


class FakeNotifier:
    def __init__(self):
        self.texts: list[str] = []
        self.reviews: list[tuple[int, str]] = []
        self.proposals: list[tuple[int, list]] = []

    async def send_text(self, text):
        self.texts.append(text)

    async def send_review(self, concept_id, message):
        self.reviews.append((concept_id, message))

    async def send_proposals(self, proposal_id, actions):
        self.proposals.append((proposal_id, actions))


@pytest.fixture
def awake(monkeypatch):
    """Outside quiet hours and with no recent user activity."""
    monkeypatch.setattr(scheduler, "in_quiet_hours", lambda now=None: False)
    monkeypatch.setattr(state, "_last_activity_at", None)


def _due_concept(title="Due Concept") -> int:
    cid = db.add_concept(title, "desc")
    db.update_concept(cid, next_review_at=(datetime.now() - timedelta(hours=1)).isoformat())
    return cid


@pytest.mark.parametrize(
    ("hour", "quiet"), [(22, False), (23, True), (2, True), (6, True), (7, False), (12, False)]
)
def test_quiet_hours_wrap_midnight(hour, quiet):
    assert scheduler.in_quiet_hours(datetime(2026, 1, 1, hour)) is quiet


@pytest.mark.anyio
async def test_check_reviews_sends_question_for_due_concept(test_db, awake):
    cid = _due_concept()
    notifier = FakeNotifier()
    quiz = ReviewQuizResult(concept_id=cid, message="What is it?", action_data=None, choices=[])
    with patch.object(
        scheduler.review_flow, "generate_review_quiz_from_payload", AsyncMock(return_value=quiz)
    ):
        await scheduler.check_reviews(notifier)
    assert notifier.reviews == [(cid, "What is it?")]


@pytest.mark.anyio
async def test_check_reviews_does_nothing_without_due_concepts(test_db, awake):
    notifier = FakeNotifier()
    await scheduler.check_reviews(notifier)
    assert notifier.reviews == [] and notifier.texts == []


@pytest.mark.anyio
async def test_check_reviews_waits_while_user_is_active(test_db, awake):
    _due_concept()
    state.mark_user_activity()
    notifier = FakeNotifier()
    await scheduler.check_reviews(notifier)
    assert notifier.reviews == []


@pytest.mark.anyio
async def test_unanswered_review_gets_a_reminder_after_cooldown(test_db, awake):
    cid = _due_concept("Pending Concept")
    sent = (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    db.upsert_scheduled_review_reminder(cid, "Q?", first_sent_at=sent, last_sent_at=sent)
    notifier = FakeNotifier()
    await scheduler.check_reviews(notifier)
    assert len(notifier.texts) == 1 and "Pending Concept" in notifier.texts[0]
    assert db.get_scheduled_review_reminder()["reminder_count"] == 1


@pytest.mark.anyio
async def test_run_due_jobs_records_runs_and_respects_intervals(test_db, monkeypatch):
    ran = []
    monkeypatch.setattr(
        scheduler,
        "_jobs",
        lambda notifier: [
            ("weekly", timedelta(days=7), AsyncMock(side_effect=lambda: ran.append(1)))
        ],
    )
    now = datetime(2026, 1, 1, 12)
    await scheduler.run_due_jobs(None, now)
    await scheduler.run_due_jobs(None, now + timedelta(days=1))
    await scheduler.run_due_jobs(None, now + timedelta(days=8))
    assert len(ran) == 2
    assert db.get_last_run("weekly") == "2026-01-09 12:00:00"


@pytest.mark.anyio
async def test_busy_turn_lock_defers_jobs_without_recording_a_run(test_db, monkeypatch):
    job = AsyncMock()
    monkeypatch.setattr(scheduler, "_jobs", lambda notifier: [("job", timedelta(hours=1), job)])
    async with state.pipeline_serialized():
        await scheduler.run_due_jobs(None)
    job.assert_not_called()
    assert db.get_last_run("job") is None


@pytest.mark.anyio
async def test_failing_job_is_still_recorded_so_it_does_not_retry_every_tick(test_db, monkeypatch):
    job = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(scheduler, "_jobs", lambda notifier: [("job", timedelta(hours=1), job)])
    await scheduler.run_due_jobs(None)
    assert db.get_last_run("job") is not None


def test_review_job_only_exists_with_a_notifier():
    assert "review_check" not in [name for name, _, _ in scheduler._jobs(None)]
    assert "review_check" in [name for name, _, _ in scheduler._jobs(FakeNotifier())]


@pytest.mark.anyio
async def test_taxonomy_proposals_are_saved_and_sent(test_db, monkeypatch):
    db.add_topic("Topic")
    proposed = [{"action": "update_topic", "params": {"topic_id": 1, "title": "New"}}]
    monkeypatch.setattr(
        scheduler.pipeline,
        "call_taxonomy_loop",
        AsyncMock(return_value=("REPLY: Tidied.", proposed)),
    )
    notifier = FakeNotifier()
    await scheduler.run_taxonomy(notifier)
    proposal = db.get_pending_proposal("taxonomy")
    assert proposal["payload"] == proposed
    assert notifier.proposals == [(proposal["id"], proposed)]
    assert "Tidied." in notifier.texts[0]
