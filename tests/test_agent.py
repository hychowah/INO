import pytest

import db
from services import agent, quiz
from tests.conftest import generated_question, text_reply, tool_reply


@pytest.mark.anyio
async def test_tool_results_are_fed_back_until_the_model_answers(test_db, fake_llm):
    db.add_concept("Passivation", "Cr2O3 film")
    fake_llm.queue(tool_reply(("search", {"query": "passivation"})), text_reply("It is a film."))

    reply, turn = await agent.chat_turn("what is passivation?", source="test")

    assert reply == "It is a film."
    second = fake_llm.requests[1]["messages"]
    assert second[-2]["tool_calls"][0]["function"]["name"] == "search"
    assert second[-1]["role"] == "tool" and "Passivation" in second[-1]["content"]
    assert [m["role"] for m in db.get_chat_history()] == ["user", "assistant"]


@pytest.mark.anyio
async def test_state_block_goes_on_the_newest_message_and_system_prompt_is_stable(
    test_db, fake_llm
):
    fake_llm.queue(text_reply("one"), text_reply("two"))
    await agent.chat_turn("first", source="test")
    await agent.chat_turn("second", source="test")
    first, second = (r["messages"] for r in fake_llm.requests)
    assert first[0] == second[0]  # identical system prompt: provider prefix cache can hit
    assert second[-1]["content"].startswith("<state>") and second[-1]["content"].endswith("second")
    assert second[1:3] == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "one"},
    ]


@pytest.mark.anyio
async def test_start_quiz_ends_the_turn_with_the_generated_question(test_db, fake_llm):
    cid = db.add_concept("Passivation", "Cr2O3 film")
    fake_llm.queue(tool_reply(("start_quiz", {"concept_id": cid})), generated_question(cid))

    reply, turn = await agent.chat_turn("quiz me", source="test")

    assert reply == "Why does it work?"
    assert quiz.get_active()["concept_ids"] == [cid]
    assert len(fake_llm.requests) == 2  # no extra chat call after the question


@pytest.mark.anyio
async def test_the_last_step_forbids_more_tool_calls(test_db, fake_llm):
    loops = [tool_reply(("list_due", {}))] * (agent.CHAT_MAX_STEPS - 1)
    fake_llm.queue(*loops, text_reply("done"))
    reply, _ = await agent.chat_turn("go", source="test")
    assert reply == "done"
    assert fake_llm.requests[-1]["tool_choice"] == "none"
    assert all(r["tool_choice"] is None for r in fake_llm.requests[:-1])


@pytest.mark.anyio
async def test_taxonomy_runs_safe_changes_and_proposes_risky_ones(test_db, fake_llm):
    a = db.add_topic("Python")
    b = db.add_topic("Py")
    fake_llm.queue(
        tool_reply(
            ("add_topic", {"title": "Programming"}),
            ("update_topic", {"topic_id": b, "title": "Python basics"}),
        ),
        text_reply("Grouped and proposed one rename."),
    )

    report, proposals = await agent.run_taxonomy()

    assert db.find_topic_by_title("Programming")  # executed
    assert db.get_topic(b)["title"] == "Py"  # only proposed
    assert proposals == [
        {
            "action": "update_topic",
            "params": {"topic_id": b, "title": "Python basics"},
            "message": "Rename topic 'Py' to 'Python basics'",
        }
    ]
    assert report == "Grouped and proposed one rename."
    assert db.get_topic(a)
