import pytest

import db
from services import llm, quiz
from tests.conftest import generated_question, text_reply


@pytest.mark.parametrize(
    ("current", "quality", "difficulty", "expected_score"),
    [
        (40, 5, 70, 52),  # correct above level: big gain
        (40, 4, 30, 42),  # correct below level: small reinforcement
        (40, 1, 70, 40),  # wrong above level: a probe, no penalty
        (40, 1, 30, 35),  # wrong at/below level: proportional loss
        (99, 5, 100, 100),  # capped at 100
        (2, 0, 0, 0),  # floored at 0
    ],
)
def test_score_update(current, quality, difficulty, expected_score):
    score, interval = quiz.score_update(current, quality, difficulty)
    assert score == expected_score
    assert interval >= 1


@pytest.mark.anyio
async def test_start_quiz_stores_the_generated_question(test_db, fake_llm):
    cid = db.add_concept("Passivation", "Cr2O3 film")
    other = db.add_concept("Pitting", "local attack")
    fake_llm.queue(generated_question(cid, concept_ids=[cid, other, 999]))

    active = await quiz.start_quiz(cid)

    assert active["concept_ids"] == [cid, other]  # unknown ids dropped
    assert quiz.get_active()["question"] == "Why does it work?"
    assert db.get_concept(cid)["last_quiz_generator_output"]
    request = fake_llm.requests[0]
    assert request["json_mode"] and request["reasoning"]


@pytest.mark.anyio
async def test_invalid_generator_output_is_retried_once_then_fails(test_db, fake_llm):
    cid = db.add_concept("Passivation", "Cr2O3 film")
    fake_llm.queue(text_reply("not json"), generated_question(cid))
    assert (await quiz.start_quiz(cid))["concept_ids"] == [cid]

    fake_llm.queue(text_reply("{}"), text_reply('{"question": ""}'))
    with pytest.raises(llm.LLMError):
        await quiz.start_quiz(cid)


def _active(concept_ids, difficulty=60):
    quiz._save_active(
        {
            "concept_ids": concept_ids,
            "question": "Q?",
            "difficulty": difficulty,
            "question_type": "mechanism",
            "target_facet": "f",
            "scheduled": False,
            "asked_at": db.now_iso(),
            "last_sent_at": db.now_iso(),
        }
    )


def test_grade_scores_each_concept_logs_and_ends_the_quiz(test_db):
    a = db.add_concept("A", None)
    b = db.add_concept("B", None)
    _active([a, b])

    results = quiz.grade(
        [{"concept_id": a, "quality": 5, "remark": "solid"}, {"concept_id": b, "quality": 1}],
        answer="my answer",
        assessment="partly right",
        source="test",
    )

    assert [r["new_score"] > r["old_score"] for r in results] == [True, False]
    assert db.get_concept(a)["remark_summary"] == "solid"
    assert db.get_recent_reviews(a)[0]["user_response"] == "my answer"
    assert db.get_recent_reviews(a)[0]["question_difficulty"] == 60
    assert quiz.get_active() is None


def test_grade_rejects_concepts_outside_the_quiz(test_db):
    a = db.add_concept("A", None)
    _active([a])
    with pytest.raises(ValueError, match="not part of the current quiz"):
        quiz.grade([{"concept_id": a + 1, "quality": 3}], answer="", assessment="", source="t")
    with pytest.raises(ValueError):
        quiz.clear_active()
        quiz.grade([{"concept_id": a, "quality": 3}], answer="", assessment="", source="t")


def test_skip_needs_earlier_reviews_and_counts_as_confident(test_db):
    cid = db.add_concept("A", None)
    _active([cid])
    with pytest.raises(ValueError, match="at least"):
        quiz.skip(cid, source="t")

    db.update_concept(cid, review_count=2, mastery_level=50)
    result = quiz.skip(cid, source="t")
    assert result["new_score"] > 50
    assert db.get_recent_reviews(cid)[0]["user_response"] == "[Skipped]"
    assert db.get_concept(cid)["remark_summary"] is None  # the tutor's notes are kept as they were
    with pytest.raises(ValueError):
        quiz.skip(cid, source="t")  # nothing left to skip
