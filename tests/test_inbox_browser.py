"""The chat client in the real browser, against an invented page. Nothing leaves this computer.

Run with X_AUTOMATION_BROWSER_TESTS=1.
"""

import os

import pytest

from inbox_automation import InboxError
from inbox_automation.browser import browser_session

from x_automation.inbox import CHAT, X, signed_in
from x_automation.inbox_page import FIELD
from xchat_page import FIRST, HTML, ME

pytestmark = pytest.mark.skipif(not os.environ.get("X_AUTOMATION_BROWSER_TESTS"), reason="needs the browser")
ANN = "1000-2000"


async def failure(call):
    with pytest.raises(InboxError) as caught:
        await call
    return caught.value.code, caught.value.exit_code


async def test_read_and_send_in_the_real_browser(tmp_path):
    sent, opened, asks_pin = [], [], [True]

    async def answer(route):
        request = route.request
        if request.url.endswith("/sent"):
            sent.append(request.post_data)
            await route.fulfill(body="ok")
        elif request.url.endswith("/marked-read"):
            opened.append(request.post_data)
            await route.fulfill(body="ok")
        elif asks_pin[0] and "/pin/" not in request.url:
            await route.fulfill(content_type="text/html", body="<script>location.replace('/i/chat/pin/new?from=/i/chat')</script>")
        else:
            await route.fulfill(content_type="text/html", body=HTML)

    (tmp_path / "profile").mkdir()
    async with browser_session(tmp_path / "profile") as context:
        await context.route("**/*", answer)
        assert await signed_in(context) is False
        await context.add_cookies([{"name": "auth_token", "value": "invented", "url": "https://x.com"},
                                   {"name": "twid", "value": f"u%3D{ME}", "url": "https://x.com"}])
        assert await signed_in(context) is False  # the PIN page
        assert await failure(X(context, timeout=10).open()) == ("CHALLENGE", 2)
        asks_pin[0] = False
        await context.pages[0].goto("about:blank")
        assert await signed_in(context) is True

        client = await X(context, timeout=10).open()
        assert (client.me, client.handle, client.name) == (ME, "max", "Max Owner")
        look = await client.shown()
        found = await client.conversations(20)
        assert len(found) == 20 and [c["id"] for c in found[:3]] == [ANN, "g77", "1000-3000"]
        assert opened == [] and await client.shown() == look
        assert found[0]["unread"] == 2 and found[0]["title"] == "Ann" and found[1]["title"] == "Trip" and found[1]["group"]
        assert len({c["id"] for c in await client.conversations(100)}) == 43

        newest = await client.messages(ANN, 5)
        assert opened == ["1000:2000"] and client.page.url == CHAT
        # The same message has the same id in the list and in the conversation.
        assert newest[0]["id"] == found[0]["last_message"]["id"] == f"{FIRST + 59000}.m59"
        assert newest[0]["text"] == "the whole text" and newest[0]["edited"] and not newest[0]["outgoing"]
        assert newest[0]["attachments"] == [{"kind": "image", "name": "a.png"}, {"kind": "shared", "name": None}]
        assert newest[1]["attachments"][0]["name"] == "X could not decrypt this message"
        assert newest[2]["text"] == "passed on" and newest[2]["attachments"][0]["kind"] == "forwarded" and newest[2]["outgoing"]
        older = await client.messages(ANN, 30, before=newest[-1]["id"])
        assert [m["text"] for m in older] == [f"line {n}" for n in range(54, 24, -1)]
        assert [m["text"] for m in await client.messages(ANN, 100, before=f"{FIRST + 2000}.m2")] == ["line 1", "line 0"]

        # An open conversation marks what comes as read, so one that could not be left is left at the next look.
        leave, wait = client._leave, client._wait

        async def stay():
            pass

        async def never(*selectors, seconds=None):
            return None if FIELD in selectors else await wait(*selectors, seconds=seconds)

        client._leave = stay
        assert await client.messages(ANN, 1) and client.page.url != CHAT
        client._leave = leave
        assert await client.shown() and client.page.url == CHAT
        # One that opened but did not show itself in time is left too.
        client._wait = never
        assert await failure(client.messages(ANN)) == ("CONVERSATION_NOT_FOUND", 3) and client.page.url == CHAT
        assert await failure(client.send(ANN, "x", None)) == ("CONVERSATION_NOT_FOUND", 3) and client.page.url == CHAT
        client._wait = wait

        assert await client.send(ANN, "dry", None) is None and sent == []
        boundary, text = [], "Привет, Ann\n\nsecond line \U0001f334"
        done = await client.send(ANN, text, lambda: boundary.append(len(sent)))
        assert sent == [text] and boundary == [0]
        assert (await client.messages(ANN, 1))[0]["id"] == done["id"]

        before = list(sent)
        assert await failure(client.send("g77", "x", None)) == ("DRAFT_PRESENT", 3)
        assert await failure(client.send("1000-3000", "x", None)) == ("CANNOT_REPLY", 3)
        assert await failure(client.send(ANN, "x" * 1200, None)) == ("TEXT_TOO_LONG", 2)
        assert await failure(client.messages("1000-9999")) == ("CONVERSATION_NOT_FOUND", 3)
        assert sent == before
        assert await failure(client.send(ANN, "refused", lambda: None)) == ("SEND_REJECTED", 4)
        client.timeout = 2
        with pytest.raises(TimeoutError):
            await client.send(ANN, "stuck", lambda: None)
        assert sent == [*before, "refused", "stuck"]
