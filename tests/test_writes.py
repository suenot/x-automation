import json
import pytest

from x_automation.client import XClient
from x_automation.errors import PublishError
from x_automation.state import State


@pytest.fixture
def state(tmp_path):
    result = State(tmp_path / "state")
    result.bind("brand", "brand", "Brand")
    return result


class Fake:
    name = "fake"

    def __init__(self, state):
        self.state, self.sends, self.seen_status, self.fail = state, 0, [], None

    async def _act(self, before_send, dry_run, result):
        if dry_run:
            return {"dry_run": True}
        if self.fail == "before":
            raise PublishError("UI_CHANGED", "Cannot locate the field.", 3)
        await before_send()
        with self.state.connect() as db:
            self.seen_status.append([r[0] for r in db.execute("SELECT status FROM requests WHERE status='submitting'")])
        self.sends += 1
        if self.fail == "after":
            raise RuntimeError("connection closed")
        return result

    async def reply(self, *, post, text, before_send, dry_run):
        return await self._act(before_send, dry_run, {"id": "55", "url": "https://x.com/i/status/55"})

    async def dm_send(self, *, to, text, before_send, dry_run):
        return await self._act(before_send, dry_run, {"id": "e1", "conversation_id": "c1"})

    async def post_text(self, *, text, before_send, dry_run):
        return await self._act(before_send, dry_run, {"id": "56", "url": "https://x.com/i/status/56"})


def make(state, fake=None):
    fake = fake or Fake(state)
    return XClient(state, "brand", "browser", backend_factory=lambda *_: fake), fake


@pytest.mark.asyncio
async def test_reply_is_sent_once_and_cached(state):
    client, fake = make(state)
    first, code = await client.reply("r1", "https://x.com/h/status/9", "nice")
    assert code == 0 and first["status"] == "published" and first["kind"] == "reply" and first["post_url"] == "https://x.com/i/status/55"
    assert first["result"] == {"id": "55", "url": "https://x.com/i/status/55", "backend": "browser"}
    second, code = await client.reply("r1", "9", "nice")
    assert code == 0 and second == first and fake.sends == 1
    assert fake.seen_status == [["submitting"]]


@pytest.mark.asyncio
async def test_same_request_with_other_text_or_target_conflicts(state):
    client, fake = make(state)
    await client.reply("r1", "9", "nice")
    for call in (client.reply("r1", "9", "other text"), client.reply("r1", "10", "nice"), client.post_text("r1", "nice")):
        with pytest.raises(PublishError) as error:
            await call
        assert error.value.code == "REQUEST_CONFLICT"
    assert fake.sends == 1


@pytest.mark.asyncio
async def test_failure_after_boundary_is_uncertain_and_never_retried(state):
    client, fake = make(state)
    fake.fail = "after"
    first, code = await client.dm_send("r1", "bob", "hi")
    assert code == 4 and first["status"] == "uncertain" and first["error"]["code"] == "SUBMISSION_UNCERTAIN"
    fake.fail = None
    second, code = await client.dm_send("r1", "bob", "hi")
    assert code == 4 and second["status"] == "uncertain" and fake.sends == 1


@pytest.mark.asyncio
async def test_failure_before_boundary_is_failed_and_can_be_retried(state):
    client, fake = make(state)
    fake.fail = "before"
    first, code = await client.reply("r1", "9", "nice")
    assert code == 3 and first["status"] == "failed" and first["error"]["code"] == "UI_CHANGED" and fake.sends == 0
    fake.fail = None
    second, code = await client.reply("r1", "9", "nice")
    assert code == 0 and second["status"] == "published" and fake.sends == 1


@pytest.mark.asyncio
async def test_dry_run_leaves_no_trace(state, monkeypatch):
    client, fake = make(state)
    payload, code = await client.reply("r1", "9", "nice", dry_run=True)
    assert code == 0 and payload["status"] == "dry_run" and fake.sends == 0
    assert state.get("brand", "r1") is None and state.write_count("brand") == 0
    monkeypatch.setenv("X_PUBLISH_DAILY_WRITES", "0")
    payload, _ = await client.reply("r1", "9", "nice", dry_run=True)
    assert payload["status"] == "dry_run"


@pytest.mark.asyncio
async def test_daily_budget_stops_before_any_work(state, monkeypatch):
    monkeypatch.setenv("X_PUBLISH_DAILY_WRITES", "2")
    client, fake = make(state)
    for number in ("a", "b"):
        await client.post_text(number, f"text {number}")
    with pytest.raises(PublishError) as error:
        await client.post_text("c", "text c")
    assert error.value.code == "DAILY_BUDGET" and fake.sends == 2 and state.get("brand", "c") is None
    cached, code = await client.post_text("a", "text a")
    assert code == 0 and cached["status"] == "published"


@pytest.mark.asyncio
async def test_text_must_be_nonempty_and_account_bound(state):
    client, _ = make(state)
    with pytest.raises(PublishError) as error:
        await client.reply("r1", "9", "   ")
    assert error.value.code == "INVALID_TEXT"


@pytest.mark.asyncio
async def test_interrupted_submission_reads_as_uncertain(state):
    client, fake = make(state)
    state.start("brand", "r1", {"kind": "reply", "text": "nice", "post": "9"}, "f", {}, "reply")
    state.finish("brand", "r1", "submitting")
    payload, code = await client.reply("r1", "9", "nice")
    assert code == 4 and payload["status"] == "uncertain" and fake.sends == 0
    assert json.loads(state.get("brand", "r1")["error"])["code"] == "INTERRUPTED_SUBMISSION"
