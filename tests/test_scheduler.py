from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

import db
from services import quiz, scheduler, state
from tests.conftest import generated_question


class FakeNotifier:
    def __init__(self):
        self.texts: list[str] = []
        self.reviews: list[tuple[int, str]] = []
        self.proposals: list[tuple[int, list]] = []

    async def send_text(self, text):
        self.texts.append(text)

    async def send_review(self, active_quiz):
        self.reviews.append(active_quiz)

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
async def test_check_reviews_sends_question_for_due_concept(test_db, awake, fake_llm):
    cid = _due_concept()
    fake_llm.queue(generated_question(cid))
    notifier = FakeNotifier()
    await scheduler.check_reviews(notifier)
    assert [q["concept_ids"] for q in notifier.reviews] == [[cid]]
    assert quiz.get_active()["scheduled"] is True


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


def _waiting_quiz(cid: int, *, hours_ago: float, scheduled=True, reminders=0) -> None:
    sent = (datetime.now() - timedelta(hours=hours_ago)).strftime("%Y-%m-%d %H:%M:%S")
    quiz._save_active(
        {
            "concept_ids": [cid],
            "question": "Q?",
            "difficulty": 30,
            "scheduled": scheduled,
            "asked_at": sent,
            "last_sent_at": sent,
            "reminders_sent": reminders,
        }
    )


@pytest.mark.anyio
async def test_unanswered_review_waits_then_gets_reminders(test_db, awake):
    cid = _due_concept("Pending Concept")
    notifier = FakeNotifier()
    _waiting_quiz(cid, hours_ago=0.5)
    await scheduler.check_reviews(notifier)
    assert notifier.texts == []

    _waiting_quiz(cid, hours_ago=3)
    await scheduler.check_reviews(notifier)
    assert "Pending Concept" in notifier.texts[0]
    assert quiz.get_active()["reminders_sent"] == 1


@pytest.mark.anyio
async def test_reminders_run_out_and_a_new_question_is_sent(test_db, awake, fake_llm):
    cid = _due_concept()
    _waiting_quiz(cid, hours_ago=3, reminders=3)
    fake_llm.queue(generated_question(cid))
    notifier = FakeNotifier()
    await scheduler.check_reviews(notifier)
    assert notifier.texts == [] and len(notifier.reviews) == 1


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
    proposed = [{"action": "delete_topic", "params": {"topic_id": 1}, "message": "Delete X"}]
    monkeypatch.setattr(
        scheduler.agent, "run_taxonomy", AsyncMock(return_value=("Tidied.", proposed))
    )
    notifier = FakeNotifier()
    await scheduler.run_taxonomy(notifier)
    proposal = db.get_pending_proposal("taxonomy")
    assert proposal["payload"][0]["message"] == "Delete X"
    assert notifier.proposals[0][0] == proposal["id"]
    assert "Tidied." in notifier.texts[0]
