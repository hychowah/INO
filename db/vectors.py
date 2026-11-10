"""Semantic index: embeddings stored next to the data, searched by cosine similarity.

The embedding model runs locally through fastembed (ONNX, no PyTorch). With a few
hundred concepts a brute-force numpy scan is instant, so there is no vector database.
When the model cannot load, every function here degrades to "no semantic results"
and callers fall back to substring search.
"""

import logging
import threading

import numpy as np

import config
from db.core import execute, query

logger = logging.getLogger(__name__)

_model = None
_model_failed = False
_model_lock = threading.Lock()


def _load_model():
    global _model, _model_failed
    with _model_lock:
        if _model is None and not _model_failed:
            try:
                from fastembed import TextEmbedding

                _model = TextEmbedding(
                    config.EMBEDDING_MODEL, cache_dir=str(config.MODEL_CACHE_DIR)
                )
            except Exception as exc:
                _model_failed = True
                logger.warning("Embedding model unavailable, semantic search is off: %s", exc)
    return _model


def embed(texts: list[str], *, is_query: bool = False) -> np.ndarray | None:
    """L2-normalised float32 embeddings, or None when the model is unavailable."""
    model = _load_model()
    if model is None or not texts:
        return None
    raw = model.query_embed(texts) if is_query else model.passage_embed(texts)
    vectors = np.array(list(raw), dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def _text(title: str, description: str | None) -> str:
    return f"{title} — {description}" if description else title


def _store(table: str, key: str, item_id: int, vector: np.ndarray) -> None:
    execute(
        f"INSERT INTO {table} ({key}, model, vector) VALUES (?, ?, ?) "
        f"ON CONFLICT({key}) DO UPDATE SET model = excluded.model, vector = excluded.vector",
        (item_id, config.EMBEDDING_MODEL, vector.tobytes()),
    )


def index_concept(concept_id: int, title: str, description: str | None) -> None:
    vectors = embed([_text(title, description)])
    if vectors is not None:
        _store("concept_vectors", "concept_id", concept_id, vectors[0])


def index_topic(topic_id: int, title: str, description: str | None) -> None:
    vectors = embed([_text(title, description)])
    if vectors is not None:
        _store("topic_vectors", "topic_id", topic_id, vectors[0])


def _load(table: str, key: str) -> tuple[list[int], np.ndarray | None]:
    rows = query(
        f"SELECT {key} AS id, vector FROM {table} WHERE model = ?", (config.EMBEDDING_MODEL,)
    )
    if not rows:
        return [], None
    return [r["id"] for r in rows], np.stack([np.frombuffer(r["vector"], np.float32) for r in rows])


def _rank(
    ids: list[int], matrix: np.ndarray, target: np.ndarray, limit: int, min_score: float
) -> list[dict]:
    scores = matrix @ target
    order = np.argsort(-scores)
    return [
        {"id": ids[i], "score": round(float(scores[i]), 4)}
        for i in order[:limit]
        if scores[i] >= min_score
    ]


def _search(table: str, key: str, text: str, limit: int, min_score: float) -> list[dict]:
    ids, matrix = _load(table, key)
    if matrix is None:
        return []
    target = embed([text], is_query=True)
    return [] if target is None else _rank(ids, matrix, target[0], limit, min_score)


def search_concepts(text: str, limit: int = 10, min_score: float = 0.3) -> list[dict]:
    """[{id, score}] of concepts semantically close to `text`, best first."""
    return _search("concept_vectors", "concept_id", text, limit, min_score)


def search_topics(text: str, limit: int = 10, min_score: float = 0.3) -> list[dict]:
    return _search("topic_vectors", "topic_id", text, limit, min_score)


def find_nearest_concepts(
    concept_id: int, limit: int = 5, min_score: float = 0.4, exclude_ids: list[int] = ()
) -> list[dict]:
    """[{id, score}] of the concepts closest to an indexed concept, excluding itself."""
    ids, matrix = _load("concept_vectors", "concept_id")
    if concept_id not in ids:
        return []
    skip = {concept_id, *exclude_ids}
    target = matrix[ids.index(concept_id)]
    hits = _rank(ids, matrix, target, limit + len(skip), min_score)
    return [hit for hit in hits if hit["id"] not in skip][:limit]


def index_missing() -> int:
    """Embed every concept and topic that has no vector for the current model."""
    total = 0
    for table, key, source in (
        ("concept_vectors", "concept_id", "concepts"),
        ("topic_vectors", "topic_id", "topics"),
    ):
        rows = query(
            f"SELECT s.id, s.title, s.description FROM {source} s "
            f"LEFT JOIN {table} v ON v.{key} = s.id AND v.model = ? WHERE v.{key} IS NULL",
            (config.EMBEDDING_MODEL,),
        )
        vectors = embed([_text(r["title"], r["description"]) for r in rows])
        if vectors is None:
            return total
        for row, vector in zip(rows, vectors):
            _store(table, key, row["id"], vector)
        total += len(rows)
    return total
