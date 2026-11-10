"""Tests for user-scoped pending proposal persistence."""

from unittest.mock import AsyncMock, patch

import pytest

import db
from bot import commands as bot_commands
from services import chat_admin
from services.views import ProposedActionsView


def test_update_proposal_payload_replaces_payload_for_matching_user(test_db):
    proposal_id = db.save_proposal(
        "taxonomy",
        [
            {"action": "update_topic", "_proposal_item_id": "taxonomy-0"},
            {"action": "delete_topic", "_proposal_item_id": "taxonomy-1"},
        ],
    )

    db.update_proposal_payload(
        proposal_id,
        [{"action": "delete_topic", "_proposal_item_id": "taxonomy-1"}],
    )

    proposal = db.get_proposal(proposal_id)
    assert proposal is not None
    assert proposal["payload"] == [{"action": "delete_topic", "_proposal_item_id": "taxonomy-1"}]


class _FakeMessage:
    def __init__(self):
        self.edit = AsyncMock()


class _FakeInteraction:
    def __init__(self):
        self.message = _FakeMessage()


class _AsyncNullContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _MockChannel:
    def typing(self):
        return _AsyncNullContext()


class _MockAuthor:
    def __str__(self):
        return "test-author"


class _MockCtx:
    def __init__(self):
        self.interaction = None
        self.channel = _MockChannel()
        self.author = _MockAuthor()
        self.send = AsyncMock()


@pytest.mark.anyio
async def test_proposed_actions_view_finalizes_through_shared_chat_action(test_db):
    proposal_id = db.save_proposal(
        "taxonomy",
        [{"action": "update_topic", "params": {"topic_id": 1}}],
    )
    view = ProposedActionsView(
        proposal_id,
        [{"action": "update_topic", "params": {"topic_id": 1}}],
        source="taxonomy",
    )

    view.decisions[0] = False
    interaction = _FakeInteraction()

    with patch(
        "services.views.handle_chat_action",
        new=AsyncMock(return_value={"message": "Rejected 1 proposal(s)."}),
    ) as action_mock:
        await view._finalize(interaction)

    action_mock.assert_awaited_once_with(
        {
            "kind": "reject_proposals",
            "proposal_id": proposal_id,
            "proposal_item_ids": ["taxonomy-0"],
            "source": "taxonomy",
        },
        source="discord",
    )
    interaction.message.edit.assert_awaited_once()


@pytest.mark.anyio
async def test_reorganize_command_uses_shared_reorganize_request_for_proposals(test_db):
    ctx = _MockCtx()
    proposal_id = db.save_proposal(
        "taxonomy",
        [{"action": "link_topics", "params": {"parent_id": 1, "child_id": 2}}],
    )
    payload = {
        "message": "Shared taxonomy summary",
        "actions": [
            {
                "type": "proposal_review",
                "title": "Taxonomy proposals",
                "items": [
                    {
                        "id": "taxonomy-0",
                        "buttons": [
                            {
                                "action": {
                                    "kind": "apply_proposal_actions",
                                    "proposal_id": proposal_id,
                                    "proposal_item_ids": ["taxonomy-0"],
                                    "source": "taxonomy",
                                }
                            }
                        ],
                    }
                ],
            }
        ],
    }

    with (
        patch("bot.commands.send_long", new=AsyncMock()) as send_long_mock,
        patch(
            "bot.commands.chat_session.handle_reorganize_request",
            new=AsyncMock(return_value=payload),
        ) as handle_mock,
    ):
        await bot_commands.reorganize_command.callback(ctx)

    handle_mock.assert_awaited_once_with()
    send_long_mock.assert_awaited_once_with(ctx, "Shared taxonomy summary")
    ctx.send.assert_awaited_once()
    assert isinstance(ctx.send.await_args.kwargs["view"], ProposedActionsView)


@pytest.mark.anyio
async def test_execute_approved_actions_preserves_source_and_formats_results(test_db):
    with (
        patch("services.chat_admin.set_action_source") as set_source_mock,
        patch(
            "services.chat_admin.pipeline.execute_action",
            new=AsyncMock(side_effect=["REPLY: ok", "REPLY: ⚠️ failed"]),
        ) as execute_mock,
    ):
        summaries = await chat_admin.execute_approved_actions(
            [
                {"action": "link_topics", "message": "Move topic", "params": {"parent_id": 1}},
                {"action": "update_topic", "message": "Rename topic", "params": {"topic_id": 2}},
            ],
            source="taxonomy",
        )

    set_source_mock.assert_called_once_with("taxonomy")
    assert execute_mock.await_count == 2
    assert summaries == [
        "✅ `link_topics` — Move topic",
        "❌ `update_topic` — Rename topic",
    ]
