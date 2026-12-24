import json
import pytest

from x_automation import cli
from x_automation.cli import main
from x_automation.client import XClient
from x_automation.models import Page
from x_automation.state import State


@pytest.fixture
def root(tmp_path):
    State(tmp_path / "s").bind("brand", "brand", "Brand")
    return str(tmp_path / "s")


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1, out
    return json.loads(out[0]), code


class Fake:
    name = "fake"
    calls = []

    async def feed(self, **kw):
        self.calls.append(("feed", kw))
        return Page([{"id": "1"}])

    async def search(self, **kw):
        self.calls.append(("search", kw))
        return Page([])

    async def thread(self, **kw):
        self.calls.append(("thread", kw))
        return Page([])

    async def dm_list(self, **kw):
        self.calls.append(("dm_list", kw))
        return Page([])

    async def dm_read(self, **kw):
        self.calls.append(("dm_read", kw))
        return Page([])

    async def reply(self, *, post, text, before_send, dry_run):
        self.calls.append(("reply", post, text, dry_run))
        if dry_run:
            return {"dry_run": True}
        await before_send()
        return {"id": "5", "url": "https://x.com/i/status/5"}

    async def dm_send(self, *, to, text, before_send, dry_run):
        self.calls.append(("dm_send", to, text))
        return {"dry_run": True}

    async def post_text(self, *, text, before_send, dry_run):
        self.calls.append(("post_text", text))
        return {"dry_run": True}

    def capabilities(self):
        return {"feed": {"supported": True}}


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    Fake.calls = []
    instance = Fake()
    monkeypatch.setattr("x_automation.commands.XClient", lambda state, account, backend, headless=True: XClient(state, account, backend, headless, lambda *_: instance))
    return instance


def test_feed_search_thread_dm_read(capsys, root, fake):
    out, code = run(capsys, "feed", "--state-dir", root, "--account", "brand", "--following", "--limit", "5")
    assert code == 0 and out["status"] == "ok" and out["items"] == [{"id": "1"}] and out["backend"] == "browser"
    assert fake.calls[-1] == ("feed", {"following": True, "limit": 5, "cursor": None})
    run(capsys, "search", "--state-dir", root, "--account", "brand", "--query", "cats", "--latest")
    assert fake.calls[-1] == ("search", {"query": "cats", "mode": "latest", "limit": 20, "cursor": None})
    run(capsys, "thread", "--state-dir", root, "--account", "brand", "--post", "https://x.com/h/status/42")
    assert fake.calls[-1][1]["post"] == "42"
    run(capsys, "dm", "list", "--state-dir", root, "--account", "brand")
    run(capsys, "dm", "read", "--state-dir", root, "--account", "brand", "--conversation", "1-2")
    assert fake.calls[-1] == ("dm_read", {"conversation": "1-2", "limit": 20, "cursor": None})


def test_writes_use_text_file_and_dry_run(capsys, root, fake, tmp_path):
    body = tmp_path / "t.txt"
    body.write_text("hello there\n")
    out, code = run(capsys, "reply", "--state-dir", root, "--account", "brand", "--request-id", "r1", "--post", "9", "--text-file", str(body))
    assert code == 0 and out["status"] == "published" and out["post_url"] == "https://x.com/i/status/5"
    assert fake.calls[-1] == ("reply", "9", "hello there", False)
    out, code = run(capsys, "dm", "send", "--state-dir", root, "--account", "brand", "--request-id", "r2", "--to", "@bob", "--text", "yo", "--dry-run")
    assert code == 0 and out["status"] == "dry_run" and fake.calls[-1] == ("dm_send", ("handle", "bob"), "yo")
    out, code = run(capsys, "post-text", "--state-dir", root, "--account", "brand", "--request-id", "r3", "--text", "hi", "--dry-run")
    assert out["status"] == "dry_run"


def test_failures_are_one_json_line(capsys, root):
    out, code = run(capsys, "feed", "--state-dir", root, "--account", "ghost")
    assert code == 2 and out["status"] == "failed" and out["error"]["code"] == "UNKNOWN_ACCOUNT" and out["account"] == "ghost"
    out, code = run(capsys, "feed", "--state-dir", root, "--account", "brand", "--limit", "999")
    assert out["error"]["code"] == "INVALID_ARGUMENTS"
    out, code = run(capsys, "reply", "--state-dir", root, "--account", "brand", "--request-id", "r", "--post", "nope", "--text", "x")
    assert out["error"]["code"] == "INVALID_POST" and out["request_id"] == "r"
    out, code = run(capsys, "reply", "--state-dir", root, "--account", "brand", "--post", "9")
    assert out["error"]["code"] == "INVALID_ARGUMENTS"
    out, code = run(capsys, "reply", "--state-dir", root, "--account", "brand", "--request-id", "r", "--post", "9", "--text", "a", "--text-file", "b")
    assert out["error"]["code"] == "INVALID_ARGUMENTS"


def test_backend_get_set_and_accounts_list(capsys, root):
    out, _ = run(capsys, "backend", "get", "--state-dir", root, "--account", "brand")
    assert out["backend"] == "browser"
    out, _ = run(capsys, "backend", "set", "api", "--state-dir", root, "--account", "brand")
    assert out["backend"] == "api"
    out, _ = run(capsys, "accounts", "list", "--state-dir", root)
    assert out["accounts"][0]["backend"] == "api"
    out, code = run(capsys, "backend", "set", "pigeon", "--state-dir", root, "--account", "brand")
    assert out["error"]["code"] == "INVALID_ARGUMENTS"


def test_api_credentials_from_stdin(capsys, root, monkeypatch, tmp_path):
    import io
    creds = {k: f"v-{k}" for k in ("consumer_key", "consumer_secret", "access_token", "access_token_secret")}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(creds)))
    out, code = run(capsys, "api-credentials", "--state-dir", root, "--account", "brand")
    assert code == 0 and out["status"] == "ok" and "v-consumer_secret" not in json.dumps(out)
    assert State(__import__("pathlib").Path(root)).api_credentials("brand") == creds
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(creds)))
    out, _ = run(capsys, "api-credentials", "--state-dir", root, "--account", "newone")
    assert out["error"]["code"] == "UNKNOWN_ACCOUNT"
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(creds)))
    out, code = run(capsys, "api-credentials", "--state-dir", root, "--account", "apionly", "--handle", "@ApiOnly")
    assert code == 0 and State(__import__("pathlib").Path(root)).account("apionly")["handle"] == "apionly"
    monkeypatch.setattr("sys.stdin", io.StringIO("{not json"))
    out, _ = run(capsys, "api-credentials", "--state-dir", root, "--account", "brand")
    assert out["error"]["code"] == "API_CREDENTIALS_INVALID"


def test_capabilities(capsys, root):
    out, code = run(capsys, "capabilities", "--state-dir", root, "--account", "brand")
    assert code == 0 and out["capabilities"] == {"feed": {"supported": True}}
