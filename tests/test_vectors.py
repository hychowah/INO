import numpy as np
import pytest

import db
from db import vectors

# A tiny deterministic "embedding model": one dimension per keyword.
_VOCAB = ["steel", "corrosion", "python", "async", "music"]


class FakeModel:
    def _embed(self, texts):
        for text in texts:
            vec = np.array([float(word in text.lower()) for word in _VOCAB]) + 0.01
            yield vec

    passage_embed = query_embed = _embed


@pytest.fixture
def fake_model(monkeypatch):
    monkeypatch.setattr(vectors, "_load_model", lambda: FakeModel())


def test_search_ranks_by_meaning_and_falls_back_to_substring_without_model(test_db, fake_model):
    steel = db.add_concept("Stainless steel", "resists corrosion")
    db.add_concept("Python asyncio", "async event loop")
    db.add_concept("Music theory", "chords")

    hits = vectors.search_concepts("corrosion of steel", limit=2)
    assert hits[0]["id"] == steel
    assert [c["id"] for c in db.search_concepts("corrosion")][0] == steel


def test_find_nearest_excludes_the_concept_itself(test_db, fake_model):
    a = db.add_concept("Steel corrosion", None)
    b = db.add_concept("Corrosion of steel pipes", None)
    db.add_concept("Async python", None)
    nearest = vectors.find_nearest_concepts(a, limit=2)
    assert nearest[0]["id"] == b and a not in [hit["id"] for hit in nearest]


def test_vectors_follow_edits_and_deletes(test_db, fake_model):
    cid = db.add_concept("Music theory", None)
    db.update_concept(cid, title="Steel corrosion")
    assert vectors.search_concepts("steel corrosion")[0]["id"] == cid
    db.delete_concept(cid)
    assert vectors.search_concepts("steel corrosion") == []


def test_index_missing_embeds_rows_added_while_the_model_was_unavailable(test_db, monkeypatch):
    db.add_concept("Steel corrosion", None)
    db.add_topic("Python async")
    assert vectors.search_concepts("steel") == []

    monkeypatch.setattr(vectors, "_load_model", lambda: FakeModel())
    assert vectors.index_missing() == 2
    assert vectors.index_missing() == 0
    assert len(vectors.search_concepts("steel")) == 1
    assert db.search_similar_topics("async python")[0]["title"] == "Python async"
