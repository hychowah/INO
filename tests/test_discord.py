import pytest

from bot import messages, views
from services import chat


class Recorder:
    def __init__(self):
        self.sent = []

    async def __call__(self, content, view=None):
        self.sent.append((content, view))
        return type("Message", (), {"id": len(self.sent)})()


def test_long_messages_are_split_on_line_breaks():
    text = "\n".join(f"line {i} " + "x" * 80 for i in range(60))
    chunks = messages.split_message(text, limit=1000)
    assert all(len(chunk) <= 1000 for chunk in chunks)
    assert "".join(chunks).replace("\n", "") == text.replace("\n", "")


@pytest.mark.anyio
async def test_payloads_get_the_matching_buttons(test_db):
    send = Recorder()
    await messages.send_payload(send, chat.payload("plain"))
    pending = chat.payload("ok?", kind="pending_confirm", pending_action={"action": "add_concept"})
    await messages.send_payload(send, pending)
    await messages.send_payload(send, chat.payload("next?", actions=chat.followup_actions(1, 2)))

    assert send.sent[0][1] is None
    assert isinstance(send.sent[1][1], views.ConfirmView)
    assert 2 in views.pending_confirmations  # typed "yes" replies can find it
    labels = [button.label for button in send.sent[2][1].children]
    assert labels == ["Explain", "Quiz again", "Next due", "Done"]
