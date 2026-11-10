import json

import db
from services import prompts, quiz


def test_chat_prompt_has_skills_persona_and_preferences_but_no_dev_comments(test_db):
    prompt = prompts.chat_system_prompt()
    assert "Grading answers" in prompt and "Keeping the knowledge base useful" in prompt
    assert "## Active Persona" in prompt
    assert "<!--" not in prompt


def test_state_block_shows_map_due_concepts_and_the_quiz(test_db):
    topic = db.add_topic("Metals")
    cid = db.add_concept("Passivation", "film", [topic], next_review_at="2020-01-01 00:00:00")
    quiz._save_active(
        {"concept_ids": [cid], "question": "Why?", "difficulty": 30, "asked_at": db.now_iso()}
    )
    block = prompts.chat_state_block()
    assert "[topic " in block and "Metals" in block
    assert f"[concept {cid}] Passivation" in block
    assert "Quiz in progress" in block and "Why?" in block


def test_generator_context_includes_history_and_related_concepts(test_db):
    a = db.add_concept("Passivation", "film")
    b = db.add_concept("Pitting", "local attack")
    db.add_relation(a, b, "builds_on")
    db.update_concept(b, review_count=1)
    db.add_remark(a, "Confuses passivation with painting")
    db.update_concept(
        a, last_quiz_generator_output=json.dumps({"question_type": "definition", "difficulty": 10})
    )
    context = prompts.question_generator_context(a)
    assert "Confuses passivation with painting" in context
    assert "type=definition" in context
    assert "Pitting" in context and "builds_on" in context


def test_taxonomy_context_shows_tree_and_rejected_renames(test_db):
    parent = db.add_topic("Science")
    child = db.add_topic("Chemistry", parent_ids=[parent])
    db.log_action("update_topic", {"topic_id": child, "title": "Chem"}, "rejected", "", "taxonomy")
    context = prompts.taxonomy_context()
    assert f"[topic {parent}] Science" in context
    assert f"  [topic {child}] Chemistry" in context
    assert "'Chem'" in context
