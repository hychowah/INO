import json

import pytest

import db
from services import tools


async def run(name, **args):
    turn = tools.Turn(user_text="answer", source="test")
    return await tools.run(name, args, turn), turn


def test_every_tool_has_a_provider_ready_schema():
    for schema in tools.schemas(list(tools.TOOLS)):
        text = json.dumps(schema)
        assert "$ref" not in text and "$defs" not in text
        assert schema["function"]["parameters"]["type"] == "object"


@pytest.mark.anyio
async def test_invalid_arguments_go_back_to_the_model_as_text(test_db):
    result, _ = await run("get_concept", concept_id="not a number")
    assert result.startswith("Error: invalid arguments for get_concept")
    result, _ = await run("no_such_tool")
    assert result.startswith("Error: unknown tool")


@pytest.mark.anyio
async def test_reads_are_not_logged_and_writes_are(test_db):
    await run("search", query="anything")
    assert db.get_action_log_count() == 0
    await run("add_topic", title="Metals")
    assert db.get_action_log()[0]["action"] == "add_topic"


@pytest.mark.anyio
async def test_add_concept_only_proposes_and_refuses_duplicates(test_db):
    result, turn = await run("add_concept", title="Passivation", description="Cr2O3 film")
    assert "Proposal recorded" in result
    assert turn.pending["action"] == "add_concept"
    assert db.find_concept_by_title("Passivation") is None

    db.add_concept("Passivation", "Cr2O3 film")
    result, turn = await run("add_concept", title="passivation", description="again")
    assert result.startswith("Error") and turn.pending is None


@pytest.mark.anyio
async def test_delete_topic_refuses_non_empty_topics(test_db):
    topic = db.add_topic("Metals")
    db.add_concept("Steel", None, [topic])
    result, _ = await run("delete_topic", topic_id=topic)
    assert "still has concepts" in result
    assert db.get_topic(topic)


def test_create_concept_resolves_and_creates_topics(test_db, monkeypatch):
    parent = db.add_topic("Python")
    hit = {**db.get_topic(parent), "score": 0.6}
    monkeypatch.setattr(db, "search_similar_topics", lambda *a, **k: [hit])
    message = tools.create_concept(
        {"title": "ast.parse", "description": "parse source", "topic_titles": ["Python AST"]},
        source="test",
    )
    assert "Added 'ast.parse'" in message
    concept = db.find_concept_by_title("ast.parse")
    new_topic = db.find_topic_by_title("Python AST")
    assert concept["topic_ids"] == [new_topic["id"]]
    assert [p["id"] for p in db.get_topic_parents(new_topic["id"])] == [parent]  # "Python" in title


def test_create_suggested_topic_adds_its_concepts(test_db):
    tools.create_suggested_topic(
        {"title": "Optics", "concepts": [{"title": "Snell's law", "description": "refraction"}]},
        source="test",
    )
    topic = db.find_topic_by_title("Optics")
    assert [c["title"] for c in db.get_concepts_for_topic(topic["id"])] == ["Snell's law"]


def test_candidate_parents_prefers_broader_titles(test_db, monkeypatch):
    hits = [
        {"id": 1, "title": "Machine Learning", "score": 0.7},
        {"id": 2, "title": "Deep Learning Optimization Tricks", "score": 0.8},
        {"id": 3, "title": "Cooking", "score": 0.55},
    ]
    monkeypatch.setattr(db, "search_similar_topics", lambda *a, **k: hits)
    assert tools.candidate_parents("Deep Learning Optimization") == [1]


def test_title_similarity():
    assert tools.title_similarity("Bootloader", "Bootloader in Embedded Systems") == 1.0
    assert tools.title_similarity("Steel corrosion", "Music theory") == 0.0
