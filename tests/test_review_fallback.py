from unittest.mock import AsyncMock, patch

import pytest

import db
from services import chat_session
from services.llm import LLMError


class _AsyncNullContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _MockChannel:
    def typing(self):
        return _AsyncNullContext()


class _MockAuthor:
    id = 999

    def __str__(self):
        return "test-author"


class _MockCtx:
    def __init__(self):
        self.interaction = None
        self.channel = _MockChannel()
        self.author = _MockAuthor()
        self.send = AsyncMock()
        self.typing = AsyncMock()


@pytest.mark.anyio
async def test_chat_review_fallback_uses_review_check_mode(test_db):
    cid = db.add_concept("Fallback Chat", "Desc")
    db.update_concept(cid, review_count=2)
    fallback = AsyncMock(return_value="QUIZ")

    with (
        patch("services.review_flow.handle_review_check", return_value=[f"{cid}|context"]),
        patch("services.chat_session.set_action_source"),
        patch(
            "services.review_flow.generate_quiz_question",
            new=AsyncMock(side_effect=LLMError("boom", retryable=True)),
        ),
        patch("services.review_flow.llm_runtime.call_with_fetch_loop", new=fallback),
        patch(
            "services.chat_session.pipeline.execute_llm_response",
            new=AsyncMock(return_value="REPLY: Fallback question"),
        ),
        patch("services.review_flow.process_output", return_value=("reply", "Fallback question")),
    ):
        result = await chat_session._handle_review_command("/review")

    assert fallback.await_args.kwargs["mode"] == "review-check"
    assert result["message"] == "Fallback question"


@pytest.mark.anyio
async def test_chat_review_registers_typed_review_reminder(test_db):
    cid = db.add_concept("Review Pending", "Desc")
    db.update_concept(cid, review_count=2)

    with (
        patch("services.review_flow.handle_review_check", return_value=[f"{cid}|context"]),
        patch("services.chat_session.set_action_source"),
        patch(
            "services.review_flow.generate_quiz_question",
            new=AsyncMock(return_value={"question": "Q"}),
        ),
        patch("services.review_flow.format_quiz_action", return_value="QUIZ"),
        patch(
            "services.chat_session.pipeline.execute_llm_response",
            new=AsyncMock(return_value="REPLY: Why is Fabric smoother?"),
        ),
        patch(
            "services.review_flow.process_output", return_value=("reply", "Why is Fabric smoother?")
        ),
    ):
        result = await chat_session._handle_review_command("/review")

    assert result["message"] == "Why is Fabric smoother?"

    assert db.get_session("pending_review") is None
    reminder = db.get_scheduled_review_reminder()
    assert reminder is not None
    assert reminder["concept_id"] == cid
    assert reminder["question_text"] == "Why is Fabric smoother?"
