"""Shared test fixtures.

Every path the app writes to is pointed at a throwaway directory before any project
module is imported, so the suite never touches ``data/`` and never needs a network.
"""

import os
import shutil
import tempfile
from pathlib import Path

_SANDBOX = Path(tempfile.mkdtemp(prefix="ino-tests-"))
os.environ.update(
    {
        "LEARN_DB_PATH": str(_SANDBOX / "ino.db"),
        "LEARN_BACKUP_DIR": str(_SANDBOX / "backups"),
        "LEARN_BOT_TOKEN": "",
    }
)
for _key, _value in {
    "LEARN_LLM_BASE_URL": "https://llm.invalid/v1",
    "LEARN_LLM_API_KEY": "test-key",
    "LEARN_LLM_MODEL": "test-model",
    "LEARN_AUTHORIZED_USER_ID": "123456789",
}.items():
    os.environ.setdefault(_key, _value)

from unittest.mock import patch  # noqa: E402

import pytest  # noqa: E402

from db import core, vectors  # noqa: E402


@pytest.fixture(autouse=True)
def _no_embedding_model(monkeypatch):
    """Semantic search is off unless a test installs a fake model."""
    monkeypatch.setattr(vectors, "_load_model", lambda: None)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
def _db_template(tmp_path_factory):
    path = tmp_path_factory.mktemp("db_template") / "ino.db"
    with patch.object(core, "DB_PATH", path):
        core.init_db()
    return path


@pytest.fixture
def test_db(tmp_path, _db_template):
    """A fresh database for one test."""
    path = tmp_path / "ino.db"
    shutil.copy2(_db_template, path)
    with patch.object(core, "DB_PATH", path):
        yield tmp_path


# --- A scripted stand-in for the LLM -----------------------------------------

import json  # noqa: E402
from types import SimpleNamespace  # noqa: E402


class _Reply(SimpleNamespace):
    def model_dump(self, exclude_none=True):
        calls = [
            {"id": c.id, "type": "function", "function": vars(c.function)}
            for c in self.tool_calls or []
        ]
        return {"role": "assistant", "content": self.content, "tool_calls": calls or None}


def text_reply(content: str) -> _Reply:
    return _Reply(content=content, tool_calls=None)


def tool_reply(*calls: tuple[str, dict]) -> _Reply:
    return _Reply(
        content=None,
        tool_calls=[
            SimpleNamespace(
                id=f"call_{i}",
                function=SimpleNamespace(name=name, arguments=json.dumps(args)),
            )
            for i, (name, args) in enumerate(calls)
        ],
    )


class ScriptedLLM:
    """Returns queued replies in order and records every request."""

    def __init__(self):
        self.replies: list = []
        self.requests: list[dict] = []

    def queue(self, *replies) -> "ScriptedLLM":
        self.replies.extend(replies)
        return self

    async def chat(self, messages, **kwargs):
        self.requests.append({"messages": [dict(m) for m in messages], **kwargs})
        if not self.replies:
            raise AssertionError("The fake LLM ran out of scripted replies")
        return self.replies.pop(0)


@pytest.fixture
def fake_llm(monkeypatch):
    from services import llm

    scripted = ScriptedLLM()
    monkeypatch.setattr(llm, "chat", scripted.chat)
    return scripted


def generated_question(concept_id: int, **overrides) -> _Reply:
    """A valid question-generator reply."""
    data = {
        "question": "Why?",
        "formatted_question": "Why does it work?",
        "difficulty": 40,
        "question_type": "mechanism",
        "target_facet": "core mechanism",
        "reasoning": "first review",
        "concept_ids": [concept_id],
        **overrides,
    }
    return text_reply(json.dumps(data))
