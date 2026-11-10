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
        "LEARN_DB_PATH": str(_SANDBOX / "knowledge.db"),
        "LEARN_CHAT_DB_PATH": str(_SANDBOX / "chat_history.db"),
        "LEARN_VECTOR_STORE_PATH": str(_SANDBOX / "vectors"),
        "LEARN_LLM_FAILURE_LOG_DIR": str(_SANDBOX / "llm_failures"),
        "LEARN_BACKUP_DIR": str(_SANDBOX / "backups"),
        "LEARN_DISABLE_VECTOR_SYNC": "1",
        "HF_HUB_OFFLINE": "1",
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

from db import core  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
def _db_template(tmp_path_factory):
    """Initialise the schema once per worker; test_db copies the result."""
    base = tmp_path_factory.mktemp("db_template")
    knowledge = base / "knowledge.db"
    chat = base / "chat_history.db"
    with (
        patch.object(core, "KNOWLEDGE_DB", knowledge),
        patch.object(core, "CHAT_DB", chat),
        patch("db.core._init_vector_store"),
    ):
        core.init_databases()
    return knowledge, chat


@pytest.fixture
def test_db(tmp_path, _db_template):
    """Fresh, fully migrated databases for one test."""
    template_knowledge, template_chat = _db_template
    knowledge = tmp_path / "knowledge.db"
    chat = tmp_path / "chat_history.db"
    shutil.copy2(template_knowledge, knowledge)
    shutil.copy2(template_chat, chat)
    with (
        patch.object(core, "KNOWLEDGE_DB", knowledge),
        patch.object(core, "CHAT_DB", chat),
        patch("db.core._init_vector_store"),
    ):
        yield tmp_path
