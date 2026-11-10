"""
Tests for the FastAPI REST API (api.py).

Covers all CRUD endpoints: concepts, topics, relations, reviews, actions, graph.
Uses the shared test_db fixture for DB isolation and httpx AsyncClient for requests.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

import db
from api import app
from services import agent, tools

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
async def client(test_db):
    """Async HTTP client wired to the FastAPI app."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ============================================================================
# Helpers
# ============================================================================


def _make_topic(title="Test Topic", description=None, parent_ids=None):
    return db.add_topic(title=title, description=description, parent_ids=parent_ids)


def _make_concept(title="Test Concept", description=None, topic_id=None):
    topic_ids = [topic_id] if topic_id else None
    return db.add_concept(title=title, description=description, topic_ids=topic_ids)


# ============================================================================
# Chat
# ============================================================================


class TestChat:
    @pytest.mark.anyio
    async def test_empty_message_is_rejected(self, client):
        resp = await client.post("/api/chat", json={"message": "   "})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_clear_command_sets_clear_history_flag(self, client):
        db.add_chat_message("user", "hello")
        resp = await client.post("/api/chat", json={"message": "/clear"})
        assert resp.json() == {
            "type": "reply",
            "message": "Chat history cleared.",
            "pending_action": None,
            "clear_history": True,
        }
        assert db.get_chat_history() == []

    @pytest.mark.anyio
    async def test_message_goes_through_the_agent(self, client):
        turn = tools.Turn()
        with patch.object(agent, "chat_turn", AsyncMock(return_value=("Hi there", turn))) as run:
            resp = await client.post("/api/chat", json={"message": "hello"})
        run.assert_awaited_once_with("hello", source="api")
        assert resp.json()["message"] == "Hi there"

    @pytest.mark.anyio
    async def test_stream_sends_status_then_done(self, client):
        resp = await client.post("/api/chat/stream", json={"message": "/due"})
        events = [line for line in resp.text.splitlines() if line.startswith("event:")]
        assert events == ["event: status", "event: done"]

    @pytest.mark.anyio
    async def test_confirm_add_concept_creates_it(self, client):
        topic_id = db.add_topic("Metals")
        action = {
            "action": "add_concept",
            "params": {
                "title": "Passivation",
                "description": "Cr2O3 film",
                "topic_ids": [topic_id],
            },
        }
        resp = await client.post("/api/chat/confirm", json={"action_data": action})
        assert resp.status_code == 200
        concept = db.find_concept_by_title("Passivation")
        assert concept["topic_ids"] == [topic_id]

    @pytest.mark.anyio
    async def test_confirm_rejects_actions_that_need_no_confirmation(self, client):
        action = {"action": "delete_concept", "params": {"concept_id": 1}}
        resp = await client.post("/api/chat/confirm", json={"action_data": action})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_decline_is_recorded_in_history(self, client):
        action = {"action": "suggest_topic", "params": {"title": "Optics"}}
        resp = await client.post("/api/chat/decline", json={"action_data": action})
        assert resp.json()["message"] == "Declined."
        assert db.get_chat_history()[-1]["content"] == "[declined: suggest_topic]"

    @pytest.mark.anyio
    async def test_unknown_action_kind_is_a_bad_request(self, client):
        resp = await client.post("/api/chat/action", json={"action": {"kind": "teleport"}})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_bootstrap_returns_history_and_commands(self, client):
        db.add_chat_message("user", "hello")
        data = (await client.get("/api/chat/bootstrap")).json()
        assert data["history"][0]["content"] == "hello"
        assert {"label": "Review", "command": "/review"} in data["commands"]


class TestMiscEndpoints:
    @pytest.mark.anyio
    async def test_action_summary_returns_recent_counts(self, client):
        db.log_action("add_concept", {}, "success", "ok")
        db.log_action("add_concept", {}, "success", "ok")
        db.log_action("assess", {}, "success", "ok")

        resp = await client.get("/api/action-summary?days=7")

        assert resp.status_code == 200
        assert resp.json() == {
            "days": 7,
            "total": 3,
            "today_total": 3,
            "by_action": {"add_concept": 2, "assess": 1},
            "today_by_action": {"add_concept": 2, "assess": 1},
        }


# ============================================================================
# Topic CRUD
# ============================================================================


class TestTopics:
    @pytest.mark.anyio
    async def test_get_topics_flat_returns_plain_topic_list(self, client):
        _make_topic("Physics")
        _make_topic("Math")

        resp = await client.get("/api/topics/flat")

        assert resp.status_code == 200
        data = resp.json()
        assert [topic["title"] for topic in data] == ["Math", "Physics"]

    @pytest.mark.anyio
    async def test_get_topic_map_returns_flat_dag_shape(self, client):
        parent_id = _make_topic("Systems")
        child_id = _make_topic("Operating Systems", parent_ids=[parent_id])
        _make_concept("Processes", topic_id=child_id)

        resp = await client.get("/api/topic-map")

        assert resp.status_code == 200
        data = resp.json()

        parent = next(topic for topic in data if topic["id"] == parent_id)
        child = next(topic for topic in data if topic["id"] == child_id)

        assert parent["child_ids"] == [child_id]
        assert parent["parent_ids"] == []
        assert child["parent_ids"] == [parent_id]
        assert child["child_ids"] == []
        assert child["concept_count"] == 1

    @pytest.mark.anyio
    async def test_get_topic_detail(self, client):
        tid = _make_topic("Chemistry")
        resp = await client.get(f"/api/topics/{tid}")
        assert resp.status_code == 200
        assert resp.json()["title"] == "Chemistry"

    @pytest.mark.anyio
    async def test_get_topic_404(self, client):
        resp = await client.get("/api/topics/9999")
        assert resp.status_code == 404


# ============================================================================
# Concept CRUD
# ============================================================================


class TestConcepts:
    @pytest.mark.anyio
    async def test_list_concepts_empty(self, client):
        resp = await client.get("/api/concepts")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0
        assert data["page"] == 1

    @pytest.mark.anyio
    async def test_list_concepts_with_data(self, client):
        tid = _make_topic("T")
        _make_concept("Concept A", topic_id=tid)
        _make_concept("Concept B", topic_id=tid)
        resp = await client.get("/api/concepts")
        data = resp.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2

    @pytest.mark.anyio
    async def test_list_concepts_filter_by_topic(self, client):
        t1 = _make_topic("T1")
        t2 = _make_topic("T2")
        cid = _make_concept("In T1", topic_id=t1)
        db.link_concept(cid, [t2])
        _make_concept("In T2", topic_id=t2)
        resp = await client.get(f"/api/concepts?topic_id={t1}")
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["title"] == "In T1"
        assert data["items"][0]["topics"] == [
            {"id": t1, "title": "T1"},
            {"id": t2, "title": "T2"},
        ]

    @pytest.mark.anyio
    async def test_list_concepts_search(self, client):
        tid = _make_topic("T")
        _make_concept("Quantum Mechanics", topic_id=tid)
        _make_concept("Classical Mechanics", topic_id=tid)
        _make_concept("Thermodynamics", topic_id=tid)
        resp = await client.get("/api/concepts?search=Mechanics")
        data = resp.json()
        assert data["total"] >= 2
        titles = [i["title"] for i in data["items"]]
        assert "Quantum Mechanics" in titles
        assert "Classical Mechanics" in titles
        assert all(item["topics"] == [{"id": tid, "title": "T"}] for item in data["items"])

    @pytest.mark.anyio
    async def test_list_concepts_filter_by_status(self, client):
        tid = _make_topic("Status Topic")
        due_id = _make_concept("Due Concept", topic_id=tid)
        upcoming_id = _make_concept("Upcoming Concept", topic_id=tid)
        never_id = _make_concept("Never Reviewed", topic_id=tid)

        db.update_concept(
            due_id,
            review_count=3,
            next_review_at="2000-01-01 00:00:00",
            last_reviewed_at="1999-12-30 00:00:00",
        )
        db.update_concept(
            upcoming_id,
            review_count=2,
            next_review_at="2999-01-01 00:00:00",
            last_reviewed_at="1999-12-31 00:00:00",
        )
        db.update_concept(
            never_id,
            review_count=0,
            next_review_at="2999-02-01 00:00:00",
            last_reviewed_at=None,
        )

        due_resp = await client.get("/api/concepts?status=due")
        assert due_resp.status_code == 200
        due_titles = [item["title"] for item in due_resp.json()["items"]]
        assert due_titles == ["Due Concept"]

        upcoming_resp = await client.get("/api/concepts?status=upcoming")
        assert upcoming_resp.status_code == 200
        upcoming_titles = [item["title"] for item in upcoming_resp.json()["items"]]
        assert "Upcoming Concept" in upcoming_titles
        assert "Never Reviewed" in upcoming_titles
        assert "Due Concept" not in upcoming_titles

        never_resp = await client.get("/api/concepts?status=never")
        assert never_resp.status_code == 200
        never_titles = [item["title"] for item in never_resp.json()["items"]]
        assert never_titles == ["Never Reviewed"]

    @pytest.mark.anyio
    async def test_list_concepts_pagination(self, client):
        tid = _make_topic("T")
        for i in range(5):
            _make_concept(f"Concept {i}", topic_id=tid)
        resp = await client.get("/api/concepts?page=1&per_page=2")
        data = resp.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2
        assert data["page"] == 1
        assert data["per_page"] == 2

        resp2 = await client.get("/api/concepts?page=3&per_page=2")
        data2 = resp2.json()
        assert len(data2["items"]) == 1  # 5th item on page 3

    @pytest.mark.anyio
    async def test_list_concepts_supports_server_side_sort(self, client):
        tid = _make_topic("T")
        low_id = _make_concept("Low Score", topic_id=tid)
        high_id = _make_concept("High Score", topic_id=tid)
        db.update_concept(low_id, mastery_level=10)
        db.update_concept(high_id, mastery_level=80)

        resp = await client.get("/api/concepts?sort=mastery_level&order=desc")

        assert resp.status_code == 200
        data = resp.json()
        assert [item["title"] for item in data["items"][:2]] == ["High Score", "Low Score"]

    @pytest.mark.anyio
    async def test_get_concept_detail(self, client):
        tid = _make_topic("T")
        cid = _make_concept("Detail Test", topic_id=tid)
        resp = await client.get(f"/api/concepts/{cid}")
        assert resp.status_code == 200
        assert resp.json()["title"] == "Detail Test"

    @pytest.mark.anyio
    async def test_get_concept_404(self, client):
        resp = await client.get("/api/concepts/9999")
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_delete_concept(self, client):
        cid = _make_concept("To Delete")
        resp = await client.delete(f"/api/concepts/{cid}")
        assert resp.status_code == 200
        # Verify gone
        resp2 = await client.get(f"/api/concepts/{cid}")
        assert resp2.status_code == 404

    @pytest.mark.anyio
    async def test_delete_concept_404(self, client):
        resp = await client.delete("/api/concepts/9999")
        assert resp.status_code == 404


# ============================================================================
# Relations
# ============================================================================


class TestRelations:
    @pytest.mark.anyio
    async def test_get_relations_empty(self, client):
        cid = _make_concept("Lonely")
        resp = await client.get(f"/api/concepts/{cid}/relations")
        assert resp.status_code == 200
        assert resp.json() == []

    @pytest.mark.anyio
    async def test_get_relations_with_data(self, client):
        a = _make_concept("Concept A")
        b = _make_concept("Concept B")
        db.add_relation(a, b, "builds_on")
        resp = await client.get(f"/api/concepts/{a}/relations")
        assert resp.status_code == 200
        rels = resp.json()
        assert len(rels) == 1
        assert rels[0]["other_concept_id"] == b

    @pytest.mark.anyio
    async def test_get_relations_404(self, client):
        resp = await client.get("/api/concepts/9999/relations")
        assert resp.status_code == 404


# ============================================================================
# Reviews & Logs
# ============================================================================


class TestReviewsAndLogs:
    @pytest.mark.anyio
    async def test_get_reviews_without_concept_id_returns_global_log(self, client):
        cid = _make_concept("Global Review Target")
        db.add_review(cid, "What is X?", "X is Y", 4, "Correct")

        resp = await client.get("/api/reviews")

        assert resp.status_code == 200
        reviews = resp.json()
        assert len(reviews) == 1
        assert reviews[0]["concept_id"] == cid
        assert reviews[0]["concept_title"] == "Global Review Target"

    @pytest.mark.anyio
    async def test_get_reviews_with_concept_id(self, client):
        cid = _make_concept("Review Target")
        db.add_review(cid, "What is X?", "X is Y", 4, "Correct")
        resp = await client.get(f"/api/reviews?concept_id={cid}")
        assert resp.status_code == 200
        reviews = resp.json()
        assert len(reviews) == 1
        assert reviews[0]["question_asked"] == "What is X?"

    @pytest.mark.anyio
    async def test_get_actions_empty(self, client):
        resp = await client.get("/api/actions")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    @pytest.mark.anyio
    async def test_get_actions_with_entries(self, client):
        db.log_action("assess", {"concept_id": 1}, "success", "done", source="api")
        db.log_action("quiz", {"concept_id": 2}, "success", "done", source="discord")
        resp = await client.get("/api/actions")
        data = resp.json()
        assert data["total"] == 2
        assert len(data["items"]) == 2

    @pytest.mark.anyio
    async def test_get_actions_filter_by_action(self, client):
        db.log_action("assess", {}, "success", "done")
        db.log_action("quiz", {}, "success", "done")
        resp = await client.get("/api/actions?action=assess")
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["action"] == "assess"

    @pytest.mark.anyio
    async def test_get_actions_filter_by_source(self, client):
        db.log_action("assess", {}, "success", "done", source="api")
        db.log_action("quiz", {}, "success", "done", source="discord")
        resp = await client.get("/api/actions?source=api")
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["source"] == "api"

    @pytest.mark.anyio
    async def test_get_actions_pagination(self, client):
        for i in range(5):
            db.log_action(f"action_{i}", {}, "success", "done")
        resp = await client.get("/api/actions?page=1&per_page=2")
        data = resp.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2
        assert data["page"] == 1

        resp2 = await client.get("/api/actions?page=3&per_page=2")
        data2 = resp2.json()
        assert len(data2["items"]) == 1

    @pytest.mark.anyio
    async def test_get_actions_filter_by_search_query(self, client):
        db.log_action("assess", {"concept_id": 1}, "success", "ownership review")
        db.log_action("quiz", {"concept_id": 2}, "success", "done")

        resp = await client.get("/api/actions?q=ownership")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["action"] == "assess"

    @pytest.mark.anyio
    async def test_get_actions_filter_by_time_window(self, client):
        stale_id = db.log_action("assess", {}, "success", "old")
        fresh_id = db.log_action("quiz", {}, "success", "new")

        db.core.execute(
            "UPDATE action_log SET created_at = ? WHERE id = ?",
            ((datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"), stale_id),
        )

        resp = await client.get("/api/actions?time=7d")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["id"] == fresh_id

    @pytest.mark.anyio
    async def test_get_action_filters_returns_distinct_values(self, client):
        db.log_action("assess", {}, "success", "done", source="api")
        db.log_action("quiz", {}, "success", "done", source="discord")

        resp = await client.get("/api/actions/filters")

        assert resp.status_code == 200
        assert resp.json() == {
            "actions": ["assess", "quiz"],
            "sources": ["api", "discord"],
        }


# ============================================================================
# Graph
# ============================================================================


class TestGraph:
    @pytest.mark.anyio
    async def test_graph_empty(self, client):
        resp = await client.get("/api/graph")
        assert resp.status_code == 200
        data = resp.json()
        assert data["concept_nodes"] == []
        assert data["topic_nodes"] == []
        assert data["concept_edges"] == []
        assert data["topic_edges"] == []

    @pytest.mark.anyio
    async def test_graph_with_data(self, client):
        tid = _make_topic("Graph Topic")
        a = _make_concept("Graph A", topic_id=tid)
        b = _make_concept("Graph B", topic_id=tid)
        db.add_relation(a, b, "builds_on")

        resp = await client.get("/api/graph")
        data = resp.json()
        assert len(data["concept_nodes"]) == 2
        assert len(data["topic_nodes"]) >= 1
        assert len(data["concept_edges"]) == 1


# ============================================================================
# Auth
# ============================================================================
