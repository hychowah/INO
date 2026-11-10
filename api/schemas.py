"""Pydantic request/response models for the Learning Agent API."""

from typing import Any

from pydantic import BaseModel, ConfigDict

# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    message: str
    pending_action: dict[str, Any] | None = None
    actions: list[dict[str, Any]] | None = None
    clear_history: bool | None = None


class ConfirmRequest(BaseModel):
    action_data: dict


class ChatActionRequest(BaseModel):
    action: dict
