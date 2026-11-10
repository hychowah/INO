import pytest

import config
import db
from services import chat, proposals, quiz
from tests.conftest import generated_question, text_reply, tool_reply


@pytest.mark.anyio
async def test_commands_need_no_model(test_db):
    db.add_topic("Metals")
    assert "Metals" in (await chat.handle_message("/topics"))["message"]
    assert "Nothing due" in (await chat.handle_message("/due"))["message"]
    assert "coach" in (await chat.handle_message("/persona coach"))["message"]
    assert db.get_persona() == "coach"
    assert (await chat.handle_message("/nope"))["type"] == "error"


@pytest.mark.anyio
async def test_review_command_asks_a_question_with_quiz_buttons(test_db, fake_llm):
    cid = db.add_concept("Passivation", "Cr2O3 film")
    db.update_concept(cid, review_count=3)
    fake_llm.queue(generated_question(cid, choices=["Cr2O3", "Fe2O3"]))

    result = await chat.handle_message("/review")

    assert result["message"].startswith("Why does it work?")
    assert "Passivation" in result["message"]
    kinds = [block["type"] for block in result["actions"]]
    assert kinds == ["multiple_choice", "button_group"]
    assert result["actions"][1]["buttons"][0]["action"] == {"kind": "skip_quiz", "concept_id": cid}


@pytest.mark.anyio
async def test_add_concept_proposal_returns_a_pending_confirmation(test_db, fake_llm):
    fake_llm.queue(
        tool_reply(("add_concept", {"title": "Snell's law", "description": "refraction"})),
        text_reply("Light bends at boundaries. Want me to track it?"),
    )
    result = await chat.handle_message("why does light bend in water?")
    assert result["type"] == "pending_confirm"
    assert result["pending_action"]["action"] == "add_concept"

    confirmed = await chat.confirm(result["pending_action"])
    assert confirmed["message"].startswith("✅ Added")
    assert db.find_concept_by_title("Snell's law")


@pytest.mark.anyio
async def test_graded_answer_offers_follow_ups(test_db, fake_llm):
    cid = db.add_concept("Passivation", "Cr2O3 film")
    fake_llm.queue(generated_question(cid))
    await chat.handle_message("/review")
    fake_llm.queue(
        tool_reply(
            ("grade_answer", {"grades": [{"concept_id": cid, "quality": 1}], "assessment": "no"})
        ),
        text_reply("Not quite: it is a chromium oxide film."),
    )

    result = await chat.handle_message("rust paint?")

    labels = [b["label"] for b in result["actions"][0]["buttons"]]
    assert labels == ["Explain", "Quiz again", "Next due", "Done"]
    assert quiz.get_active() is None


@pytest.mark.anyio
async def test_skip_and_quiz_again_buttons(test_db, fake_llm):
    cid = db.add_concept("Passivation", "Cr2O3 film")
    db.update_concept(cid, review_count=2)
    fake_llm.queue(generated_question(cid))
    await chat.handle_message("/review")

    skipped = await chat.handle_action({"kind": "skip_quiz", "concept_id": cid})
    assert skipped["message"].startswith("⏭️ Skipped")

    fake_llm.queue(generated_question(cid))
    again = await chat.handle_action(
        {"kind": "quiz_followup", "followup": "quiz_again", "concept_id": cid}
    )
    assert quiz.get_active()["concept_ids"] == [cid]
    assert again["message"].startswith("Why does it work?")


@pytest.mark.anyio
async def test_model_errors_become_a_friendly_message(test_db, monkeypatch):
    from services import llm

    async def broken(*args, **kwargs):
        raise llm.LLMError("down")

    monkeypatch.setattr(llm, "chat", broken)
    result = await chat.handle_message("hello")
    assert result["type"] == "error" and "unavailable" in result["message"]


@pytest.mark.anyio
async def test_preference_edit_is_proposed_then_applied(test_db, fake_llm, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PREFERENCES_MD", tmp_path / "preferences.md")
    config.PREFERENCES_MD.write_text("- Reply in English\n")
    fake_llm.queue(text_reply('{"summary": "Shorter replies", "content": "- Reply briefly\\n"}'))

    result = await chat.handle_message("/preference keep replies short")
    assert result["type"] == "pending_confirm"
    await chat.confirm(result["pending_action"])
    assert config.PREFERENCES_MD.read_text() == "- Reply briefly\n"


@pytest.mark.anyio
async def test_proposals_can_be_approved_item_by_item(test_db):
    a, b = db.add_topic("A"), db.add_topic("B")
    proposal_id = proposals.save(
        [
            {
                "action": "update_topic",
                "params": {"topic_id": a, "title": "Alpha"},
                "message": "Rename A",
            },
            {
                "action": "update_topic",
                "params": {"topic_id": b, "title": "Beta"},
                "message": "Rename B",
            },
        ]
    )
    block = proposals.review_block(proposal_id, db.get_proposal(proposal_id)["payload"])[0]
    approve_first = block["items"][0]["buttons"][0]["action"]

    result = await chat.handle_action(approve_first)

    assert "✅ Rename A" in result["message"]
    assert db.get_topic(a)["title"] == "Alpha" and db.get_topic(b)["title"] == "B"
    reject_rest = {**approve_first, "kind": "reject_proposals", "proposal_item_ids": ["taxonomy-1"]}
    await chat.handle_action(reject_rest)
    assert db.get_proposal(proposal_id) is None
    assert db.get_rejected_renames()[0]["proposed_title"] == "Beta"
