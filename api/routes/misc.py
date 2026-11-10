"""Due, stats, action summary and health endpoints."""

from fastapi import APIRouter, Depends

import db
from api.auth import verify_token

router = APIRouter()


@router.get("/api/due", dependencies=[Depends(verify_token)])
async def get_due(limit: int = 10):
    """Concepts due for review."""
    return db.get_due_concepts(limit=limit)


@router.get("/api/stats", dependencies=[Depends(verify_token)])
async def get_stats():
    """Aggregate review statistics."""
    return db.get_review_stats()


@router.get("/api/action-summary", dependencies=[Depends(verify_token)])
async def get_action_summary(days: int = 7):
    """Aggregate action counts by type for the last N days."""
    return db.get_action_summary(days=days)


@router.get("/api/health")
async def health():
    """Health check (no auth required)."""
    return {"status": "ok"}
