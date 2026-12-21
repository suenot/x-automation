import pytest
from contextlib import asynccontextmanager
from types import SimpleNamespace

from x_automation.backends import browser as module
from x_automation.backends.browser import BrowserBackend, sent_message
from x_automation.errors import PublishError
from x_automation.state import State
from test_browser_parse import message, tweet, wrap, USERS


class Resp:
    def __init__(self, url, payload):
        self.url, self.payload = url, payload

    async def json(self):
        return self.payload


class Mouse:
    def __init__(self, page):
        self.page = page

    async def wheel(self, dx, dy):
        self.page.emit(self.page.script("wheel", self.page.url))

    async def move(self, x, y):
        pass


class Text:
    def __init__(self, found):
        self.found = found

    async def count(self):
        return 1 if self.found else 0


class Page:
    viewport_size = {"width": 1000, "height": 800}

    def __init__(self, script, passcode=False):
        self.script, self.handlers, self.url, self.mouse, self.passcode, self.closed = script, [], "", Mouse(self), passcode, False

    def on(self, event, handler):
        self.handlers.append(handler)

    def emit(self, responses):
        for url, payload in responses or []:
            for handler in self.handlers:
                handler(Resp(url, payload))

    async def goto(self, url, **kw):
        self.url = url
        self.emit(self.script("goto", url))

    async def wait_for_timeout(self, ms):
        pass

    def get_by_text(self, pattern):
        return Text(self.passcode and "passcode" in pattern.pattern)

    async def close(self):
        self.closed = True


class Context:
    def __init__(self, page):
        self.page = page

    async def new_page(self):
        return self.page


@pytest.fixture
def state(tmp_path):
    result = State(tmp_path / "state")
    result.bind("brand", "brand", "Brand")
    return result


def backend(state, page, monkeypatch):
    @asynccontextmanager
    async def session(*_):
        yield Context(page)

    async def accept(*_):
        pass
    monkeypatch.setattr(module, "verify_account", accept)

    async def sleep(_):
        pass
    return BrowserBackend(state, "brand", session_factory=session, minimum=0, sleep=sleep)


HOME = "https://x.com/i/api/graphql/abc/HomeTimeline"
SEARCH = "https://x.com/i/api/graphql/abc/SearchTimeline"
DETAIL = "https://x.com/i/api/graphql/abc/TweetDetail"


@pytest.mark.asyncio
async def test_search_scrolls_until_limit(state, monkeypatch):
    pages = iter([wrap(tweet("1"), tweet("2")), wrap(tweet("3"), tweet("4"))])

    def script(action, url):
        if action == "goto":
            return [(SEARCH, next(pages))]
        return [(SEARCH, next(pages, wrap()))]
    page = Page(script)
    result = await backend(state, page, monkeypatch).search(query="cats", mode="latest", limit=3, cursor=None)
    assert [i["id"] for i in result.items] == ["1", "2", "3"]
    assert "q=cats" in page.url and "f=live" in page.url and page.closed


@pytest.mark.asyncio
async def test_scrolling_stops_when_nothing_new(state, monkeypatch):
    page = Page(lambda action, url: [(SEARCH, wrap(tweet("1")))] if action == "goto" else [])
    result = await backend(state, page, monkeypatch).search(query="x", mode="top", limit=50, cursor=None)
    assert [i["id"] for i in result.items] == ["1"]


@pytest.mark.asyncio
async def test_no_response_is_ui_changed(state, monkeypatch):
    with pytest.raises(PublishError) as error:
        await backend(state, Page(lambda *_: []), monkeypatch).search(query="x", mode="top", limit=5, cursor=None)
    assert error.value.code == "UI_CHANGED"


@pytest.mark.asyncio
async def test_cursor_is_unsupported(state, monkeypatch):
    with pytest.raises(PublishError) as error:
        await backend(state, Page(lambda *_: []), monkeypatch).search(query="x", mode="top", limit=5, cursor="abc")
    assert error.value.code == "BACKEND_UNSUPPORTED"


@pytest.mark.asyncio
async def test_thread_drops_ancestors_and_puts_post_first(state, monkeypatch):
    page = Page(lambda action, url: [(DETAIL, wrap(tweet("1"), tweet("2"), tweet("3")))] if action == "goto" else [])
    result = await backend(state, page, monkeypatch).thread(post="2", limit=10, cursor=None)
    assert [i["id"] for i in result.items] == ["2", "3"]
    with pytest.raises(PublishError) as error:
        await backend(state, Page(lambda a, u: [(DETAIL, wrap(tweet("1")))] if a == "goto" else []), monkeypatch).thread(post="9", limit=10, cursor=None)
    assert error.value.code == "POST_NOT_FOUND"


INBOX = "https://x.com/i/api/1.1/dm/inbox_initial_state.json"
CONVERSATION = "https://x.com/i/api/1.1/dm/conversation/1-2.json"


@pytest.mark.asyncio
async def test_dm_list_and_read(state, monkeypatch):
    inbox = {"inbox_initial_state": {"users": USERS, "conversations": {"c1": {"conversation_id": "c1", "sort_timestamp": "1", "participants": []}},
                                     "entries": [message("m1", "1000", "hi", "7")]}}
    result = await backend(state, Page(lambda a, u: [(INBOX, inbox)] if a == "goto" else []), monkeypatch).dm_list(limit=10)
    assert result.items[0]["id"] == "c1"
    convo = {"conversation_timeline": {"users": USERS, "entries": [message("m1", "1000", "a", "7"), message("m2", "2000", "b", "8")]}}
    result = await backend(state, Page(lambda a, u: [(CONVERSATION, convo)] if a == "goto" else []), monkeypatch).dm_read(conversation="1-2", limit=10, cursor=None)
    assert [m["id"] for m in result.items] == ["m2", "m1"]
    with pytest.raises(PublishError):
        await backend(state, Page(lambda *_: []), monkeypatch).dm_read(conversation="bad/id", limit=5, cursor=None)


@pytest.mark.parametrize("passcode, code", [(True, "DM_PASSCODE_REQUIRED"), (False, "DM_UNSUPPORTED")])
@pytest.mark.asyncio
async def test_dm_without_response_explains_why(state, monkeypatch, passcode, code):
    with pytest.raises(PublishError) as error:
        await backend(state, Page(lambda *_: [], passcode=passcode), monkeypatch).dm_list(limit=5)
    assert error.value.code == code


def test_sent_message_finds_ids():
    payload = {"entries": [{"message": {"id": "9", "conversation_id": "1-2", "message_data": {"id": "9", "text": "x"}}}]}
    assert sent_message(payload) == {"id": "9", "conversation_id": "1-2"}
    assert sent_message({"data": {"ok": True}}) == {"id": None, "conversation_id": None}


@pytest.mark.asyncio
async def test_profile_lock_and_pacing(state, monkeypatch):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
    page = Page(lambda a, u: [(SEARCH, wrap(tweet("1")))] if a == "goto" else [])
    b = backend(state, page, monkeypatch)
    b.minimum, b.sleep = 10, sleep
    await b.search(query="x", mode="top", limit=1, cursor=None)
    await b.search(query="x", mode="top", limit=1, cursor=None)
    assert len(slept) == 1 and 9 < slept[0] <= 10
