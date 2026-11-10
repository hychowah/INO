"""Review questions: generate one, remember it while it waits for an answer, grade or skip it.

The quiz in progress is a single JSON record in session_state. It ends when the answer
is graded, the question is skipped, another quiz starts, or (for scheduled reviews)
the reminders run out.
"""

import json
import logging
import math
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

import config
import db
from services import llm, prompts

logger = logging.getLogger(__name__)

_ACTIVE_KEY = "active_quiz"
SKIP_MIN_REVIEWS = 2  # "I know this" is offered only after a couple of real reviews


class GeneratedQuestion(BaseModel):
    """What the question generator must return."""

    question: str = Field(min_length=1)
    formatted_question: str = Field(min_length=1)
    difficulty: int = Field(ge=0, le=100)
    question_type: Literal[
        "definition",
        "mechanism",
        "comparison",
        "application",
        "synthesis",
        "edge-case",
        "teach-back",
    ]
    target_facet: str
    reasoning: str
    concept_ids: list[int] = Field(min_length=1)
    choices: list[str] | None = None


# --- The quiz in progress ----------------------------------------------------


def get_active() -> dict | None:
    raw = db.get_session(_ACTIVE_KEY)
    return json.loads(raw) if raw else None


def _save_active(quiz: dict) -> None:
    db.set_session(_ACTIVE_KEY, json.dumps(quiz))


def clear_active() -> None:
    db.set_session(_ACTIVE_KEY, None)


def note_reminder_sent() -> None:
    quiz = get_active()
    if quiz:
        quiz["reminders_sent"] = quiz.get("reminders_sent", 0) + 1
        quiz["last_sent_at"] = db.now_iso()
        _save_active(quiz)


def can_skip(concept_id: int) -> bool:
    concept = db.get_concept(concept_id)
    return bool(concept) and concept["review_count"] >= SKIP_MIN_REVIEWS


# --- Generating a question ---------------------------------------------------


async def _generate(concept_id: int) -> GeneratedQuestion:
    context = prompts.question_generator_context(concept_id)
    if context is None:
        raise llm.LLMError(f"Concept #{concept_id} not found")
    messages = [
        {"role": "system", "content": prompts.question_generator_system_prompt()},
        {"role": "user", "content": context + "\n\nRespond with the JSON object only."},
    ]
    last_error: Exception | None = None
    for _attempt in range(2):
        reply = await llm.chat(messages, json_mode=True, reasoning=True)
        try:
            return GeneratedQuestion.model_validate_json(reply.content or "")
        except ValidationError as exc:
            last_error = exc
            logger.warning("Question generator returned invalid JSON: %s", exc)
    raise llm.LLMError(f"Question generator output was invalid twice: {last_error}")


async def start_quiz(concept_id: int, *, scheduled: bool = False) -> dict:
    """Generate a question for a concept and make it the quiz in progress."""
    question = await _generate(concept_id)
    concept_ids = [cid for cid in question.concept_ids if db.get_concept(cid)]
    if concept_id not in concept_ids:
        concept_ids.insert(0, concept_id)
    db.update_concept(concept_id, last_quiz_generator_output=question.model_dump_json())
    now = db.now_iso()
    quiz = {
        "concept_ids": concept_ids,
        "question": question.formatted_question.strip(),
        "difficulty": question.difficulty,
        "question_type": question.question_type,
        "target_facet": question.target_facet,
        "choices": [c.strip() for c in question.choices or [] if c.strip()],
        "scheduled": scheduled,
        "asked_at": now,
        "last_sent_at": now,
        "reminders_sent": 0,
    }
    _save_active(quiz)
    logger.info(
        "Quiz on %s: %s, difficulty %s", concept_ids, question.question_type, question.difficulty
    )
    return quiz


def next_concept_to_review() -> dict | None:
    """The most overdue concept, or the next upcoming one when nothing is due."""
    due = db.get_due_concepts(limit=1)
    return due[0] if due else db.get_next_review_concept()


# --- Scoring -----------------------------------------------------------------


def score_update(current: int, quality: int, difficulty: int) -> tuple[int, int]:
    """New (mastery, interval_days) after a graded answer.

    Asymmetric on purpose: a correct answer to a question above the learner's level
    earns more, a wrong answer to a question above their level costs nothing (it was a
    probe), and a wrong answer at or below their level costs in proportion.
    """
    gap = difficulty - current
    if quality >= 3:
        base = {3: 2, 4: 4, 5: 7}[quality]
        delta = base + gap * 0.15 if gap > 0 else max(1, base * 0.5)
        new = min(100, round(current + delta))
    else:
        penalty = 0 if gap > 0 else {0: 5, 1: 3, 2: 1}[quality] + abs(gap) * 0.2
        new = max(0, round(current - penalty))
    return new, max(1, round(math.exp(new * config.SR_INTERVAL_EXPONENT)))


def _record_review(
    concept: dict, quiz: dict, *, quality: int, difficulty: int, answer: str, assessment: str
) -> dict:
    old = concept["mastery_level"]
    new, interval = score_update(old, quality, difficulty)
    now = datetime.now()
    db.update_concept(
        concept["id"],
        mastery_level=new,
        interval_days=interval,
        next_review_at=(now + timedelta(days=interval)).isoformat(sep=" ", timespec="seconds"),
        last_reviewed_at=now.isoformat(sep=" ", timespec="seconds"),
        review_count=concept["review_count"] + 1,
    )
    db.add_review(
        concept["id"],
        quiz["question"],
        answer,
        quality,
        assessment,
        question_type=quiz.get("question_type"),
        target_facet=quiz.get("target_facet"),
        question_difficulty=difficulty,
    )
    return {
        "concept_id": concept["id"],
        "title": concept["title"],
        "quality": quality,
        "old_score": old,
        "new_score": new,
        "interval_days": interval,
    }


def grade(grades: list[dict], *, answer: str, assessment: str, source: str) -> list[dict]:
    """Score the answer to the quiz in progress, one grade per quizzed concept.

    Each grade is {concept_id, quality 0-5, remark?}. Grades for concepts that are not
    part of the quiz are rejected, so a grade can never land on the wrong concept.
    """
    quiz = get_active()
    if not quiz:
        raise ValueError("There is no quiz in progress to grade.")
    unknown = [g["concept_id"] for g in grades if g["concept_id"] not in quiz["concept_ids"]]
    if unknown:
        raise ValueError(
            f"Concepts {unknown} are not part of the current quiz {quiz['concept_ids']}."
        )

    results = []
    for g in grades:
        concept = db.get_concept(g["concept_id"])
        if concept is None:
            continue
        results.append(
            _record_review(
                concept,
                quiz,
                quality=g["quality"],
                difficulty=quiz["difficulty"],
                answer=answer,
                assessment=assessment,
            )
        )
        if g.get("remark"):
            db.add_remark(concept["id"], g["remark"])
        db.log_action("grade_answer", g, "reply", f"quality {g['quality']}", source=source)
    clear_active()
    return results


def skip(concept_id: int, *, source: str) -> dict:
    """'I know this': count the quiz in progress as a confident correct answer."""
    quiz = get_active()
    if not quiz or concept_id not in quiz["concept_ids"]:
        raise ValueError("That question is no longer waiting for an answer.")
    if not can_skip(concept_id):
        raise ValueError(f"Skipping needs at least {SKIP_MIN_REVIEWS} earlier reviews.")
    concept = db.get_concept(concept_id)
    result = _record_review(
        concept,
        quiz,
        quality=5,
        difficulty=min(100, concept["mastery_level"] + 10),
        answer="[Skipped]",
        assessment="Skipped: the learner was confident they knew the answer",
    )
    clear_active()
    db.log_action("skip_quiz", {"concept_id": concept_id}, "reply", "skipped", source=source)
    return result
