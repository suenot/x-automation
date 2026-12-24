import json

import pytest

from inbox_automation import InboxError

from x_automation.inbox import NETWORK, blocked, conversation, conversation_id, main, message, older_than, same_text

ME, ANN = "1000", "2000"
AT = 1_700_000_000_123
NUMBER = str((AT - 1288834974657) << 22 | 5)


def person(id_, name="Ann"):
    return {"id": id_, "handle": name.lower(), "name": name}


def raw_message(**changes):
    return {"id": "m1", "number": NUMBER, "time": AT + 900, "status": "sent", "mine": False, "text": "hello", "sender": person(ANN),
            "forwarded": None, "attachments": [], "edited": False, "unreadable": False} | changes


def raw_conversation(**changes):
    last = {"id": "m1", "number": NUMBER, "sender": person(ME, "Max"), "text": "hi", "kind": "", "forwarded": False}
    return {"id": "1000:2000", "group": False, "title": "", "me": person(ME, "Max"), "others": [person(ANN)], "unread": 0, "closed": False,
            "time": AT + 5000, "last": last} | changes


def test_the_id_and_time_come_from_the_sequence_number():
    parsed = message(raw_message(), ME)
    assert parsed["id"] == f"{AT}.m1" == conversation(raw_conversation(), ME)["last_message"]["id"]
    assert parsed["created_at"] == "2023-11-14T22:13:20.123Z" and not parsed["outgoing"]
    assert message(raw_message(number=""), ME)["id"] == f"{AT + 900}.m1"
    # A sender X does not name: the side of the chat tells whose message it is.
    assert message(raw_message(sender=person(""), mine=True), ME)["outgoing"]


def test_what_a_message_carries():
    parsed = message(raw_message(text="", forwarded={"text": "passed on"}, attachments=[{"type": "GifAsVideo", "name": ""}, {"type": "Hologram", "name": "h"}],
                                 unreadable=True, edited=True), ME)
    assert parsed["text"] == "passed on" and parsed["edited"]
    assert [a["kind"] for a in parsed["attachments"]] == ["forwarded", "gif", "other", "other"]


def test_conversations():
    parsed = conversation(raw_conversation(), ME)
    assert parsed["id"] == "1000-2000" and parsed["title"] == "Ann" and parsed["can_reply"]
    assert parsed["last_message"]["outgoing"] and parsed["last_message"]["attachments"] == []
    group = conversation(raw_conversation(id="g7", group=True, title="Trip", closed=True, last=None, unread=3), ME)
    assert (group["id"], group["title"], group["can_reply"], group["last_message"], group["unread"]) == ("g7", "Trip", False, None, 3)
    picture = conversation(raw_conversation(last=raw_conversation()["last"] | {"kind": "PHOTOS", "text": ""}), ME)
    assert picture["last_message"]["attachments"] == [{"kind": "image", "name": None}]


def test_paging_does_not_lose_messages_of_the_same_millisecond():
    found = [message(raw_message(id=name), ME) for name in ("a", "b", "c")]
    newest = older_than(found, None)
    assert [m["id"][-1] for m in newest] == ["c", "b", "a"]
    assert [m["id"][-1] for m in older_than(found, newest[0]["id"])] == ["b", "a"]
    assert older_than(found, f"{AT}.gone") == [] and len(older_than(found, f"{AT + 1}.gone")) == 3


@pytest.mark.parametrize("path,code", [("", "SIGNED_OUT"), ("login", "SIGNED_OUT"), ("i/flow/login", "SIGNED_OUT"), ("i/jf/onboarding/web", "SIGNED_OUT"),
                                       ("account/access", "CHALLENGE"), ("i/chat/pin/new?from=/i/chat", "CHALLENGE")])
def test_pages_that_are_not_the_chat(path, code):
    assert blocked("https://x.com/" + path).code == code


def test_chat_pages_are_not_blocked():
    assert blocked("https://x.com/i/chat") is None and blocked("https://x.com/i/chat/1000-2000") is None


@pytest.mark.parametrize("value", ["", "../home", "1000:2000", "pin", "g1/../..", "1000-2000\n", None])
def test_a_conversation_id_cannot_change_the_address(value):
    with pytest.raises(InboxError) as failure:
        conversation_id(value)
    assert failure.value.code == "INVALID_CONVERSATION"


def test_a_page_may_change_spaces_but_not_words():
    assert same_text("a  b\nc", "a b c") and not same_text("a b", "a b c")


def test_the_command_is_xs(capsys, tmp_path, monkeypatch):
    assert main(["--state-dir", str(tmp_path / "state"), "accounts"]) == 0
    assert json.loads(capsys.readouterr().out) == {"platform": "x", "schema": 1, "status": "ok", "error": None, "accounts": []}
    assert main(["--version"]) == 0
    assert json.loads(capsys.readouterr().out)["version"] == NETWORK.version != "0"
    monkeypatch.setenv("X_AUTOMATION_DAILY_SENDS", "7")
    assert (NETWORK.daily_budget(), NETWORK.setting("TOKEN")) == (7, "X_AUTOMATION_TOKEN")
