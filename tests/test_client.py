import pytest

from x_automation.client import XClient
from x_automation.errors import PublishError
from x_automation.models import Page, handle_value, limit_value, post_id, recipient
from x_automation.state import State


@pytest.fixture
def state(tmp_path):
    result = State(tmp_path / "state")
    result.bind("brand", "brand", "Brand")
    return result


class Fake:
    name = "fake"

    def __init__(self):
        self.calls = []

    async def feed(self, **kw):
        self.calls.append(("feed", kw))
        return Page([{"id": "1"}], "next", 2)

    async def search(self, **kw):
        self.calls.append(("search", kw))
        return Page([])

    async def thread(self, **kw):
        self.calls.append(("thread", kw))
        return Page([])

    def capabilities(self):
        return {"feed": True}


def client(state, backend=None, fake=None):
    fake = fake or Fake()
    names = []

    def factory(name, *_):
        names.append(name)
        return fake
    return XClient(state, "brand", backend, backend_factory=factory), fake, names


@pytest.mark.parametrize("value", ["https://x.com/h/status/123", "https://twitter.com/h/status/123?s=20", "https://x.com/i/status/123", "123"])
def test_post_id_accepts(value):
    assert post_id(value) == "123"


@pytest.mark.parametrize("value", ["hello", "https://example.com/h/status/1", "", "https://x.com/h"])
def test_post_id_rejects(value):
    with pytest.raises(PublishError) as error:
        post_id(value)
    assert error.value.code == "INVALID_POST"


@pytest.mark.parametrize("value", [0, 101, -1, "5", True])
def test_limit_rejects(value):
    with pytest.raises(PublishError) as error:
        limit_value(value)
    assert error.value.code == "INVALID_ARGUMENTS"


def test_limit_default_and_bounds():
    assert limit_value(None) == 20 and limit_value(100) == 100 and limit_value(1) == 1


def test_handle_and_recipient():
    assert handle_value("@Some_One") == "Some_One"
    assert recipient("123") == ("id", "123") and recipient("@bob") == ("handle", "bob")
    with pytest.raises(PublishError):
        handle_value("not a handle!")


@pytest.mark.asyncio
async def test_backend_resolution_order(state):
    c, _, names = client(state)
    await c.feed()
    assert c.backend_name == "browser" and names == ["browser"]
    state.set_backend("brand", "api")
    c, _, names = client(state)
    await c.feed()
    assert c.backend_name == "api" and names == ["api"]
    c, _, names = client(state, backend="browser")
    await c.feed()
    assert c.backend_name == "browser" and names == ["browser"]


@pytest.mark.asyncio
async def test_read_payload_shape_and_limit(state):
    c, fake, _ = client(state)
    out = await c.feed(following=True, limit=5)
    assert out == {"platform": "x", "schema": 1, "account": "brand", "backend": "browser", "status": "ok",
                   "items": [{"id": "1"}], "cursor": "next", "usage": {"api_calls": 2}, "error": None}
    assert fake.calls[0] == ("feed", {"following": True, "limit": 5, "cursor": None})
    with pytest.raises(PublishError):
        await c.feed(limit=500)
    with pytest.raises(PublishError):
        await c.search("  ")
    with pytest.raises(PublishError):
        await c.search("x", mode="weird")
    await c.thread("https://x.com/h/status/42")
    assert fake.calls[-1] == ("thread", {"post": "42", "limit": 20, "cursor": None})


def test_unknown_account(tmp_path):
    with pytest.raises(PublishError) as error:
        XClient(State(tmp_path / "s"), "ghost")
    assert error.value.code == "UNKNOWN_ACCOUNT"
