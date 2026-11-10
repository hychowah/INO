"""Read-only topic endpoints."""

from fastapi import APIRouter, Depends, HTTPException

import db
from api.auth import verify_token

router = APIRouter()


@router.get("/api/topics/flat", dependencies=[Depends(verify_token)])
async def get_topics_flat():
    """Flat topic list for dropdowns and lightweight filters."""
    return db.get_all_topics()


@router.get("/api/topic-map", dependencies=[Depends(verify_token)])
async def get_topic_map():
    """Flat topic DAG with per-topic stats and parent/child ids."""
    return db.get_topic_map()


@router.get("/api/topics/{topic_id}", dependencies=[Depends(verify_token)])
async def get_topic(topic_id: int):
    """Topic detail with concepts."""
    topic = db.get_topic(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    concepts = db.get_concepts_for_topic(topic_id)
    children = db.get_topic_children(topic_id)
    parents = db.get_topic_parents(topic_id)

    return {
        **topic,
        "concepts": concepts,
        "children": children,
        "parents": parents,
    }
