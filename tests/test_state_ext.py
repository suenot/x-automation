import json
import sqlite3
import pytest

from x_automation.errors import PublishError
from x_automation.state import State, API_KEYS


@pytest.fixture
def state(tmp_path):
    result = State(tmp_path / "state")
    result.bind("brand", "brand", "Brand")
    return result


def test_old_database_migrates_without_losing_rows(tmp_path):
    root = tmp_path / "state"
    root.mkdir()
    db = sqlite3.connect(root / "journal.sqlite3")
    db.executescript("""
        CREATE TABLE accounts (account TEXT PRIMARY KEY, handle TEXT NOT NULL UNIQUE, profile_url TEXT NOT NULL, display_name TEXT NOT NULL);
        CREATE TABLE requests (account TEXT NOT NULL, request_id TEXT NOT NULL, arguments TEXT NOT NULL, fingerprint TEXT NOT NULL,
            details TEXT NOT NULL, status TEXT NOT NULL, post_url TEXT, error TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (account, request_id));
        INSERT INTO accounts VALUES ('brand', 'brand', 'https://x.com/brand', 'Brand');
        INSERT INTO requests (account, request_id, arguments, fingerprint, details, status) VALUES ('brand', 'old', '{}', 'f', '{}', 'published');
    """)
    db.commit(); db.close()
    state = State(root)
    State(root)  # a second open is idempotent
    assert state.backend("brand") == "browser"
    row = state.get("brand", "old")
    assert row["kind"] == "video" and row["result"] is None and row["status"] == "published"


def test_set_backend_validates(state):
    state.set_backend("brand", "api")
    assert state.backend("brand") == "api"
    with pytest.raises(PublishError) as error:
        state.set_backend("brand", "carrier-pigeon")
    assert error.value.code == "INVALID_BACKEND"
    with pytest.raises(PublishError) as error:
        state.set_backend("ghost", "api")
    assert error.value.code == "UNKNOWN_ACCOUNT"


def test_write_count_counts_only_sent_non_video_rows(state):
    for request, kind, status in [("a", "reply", "published"), ("b", "dm", "uncertain"), ("c", "text", "submitting"),
                                  ("d", "reply", "failed"), ("e", "video", "published")]:
        state.start("brand", request, {"r": request}, request, {}, kind)
        if status != "failed":
            state.finish("brand", request, "submitting")
        if status in {"published", "uncertain"}:
            state.finish("brand", request, status, post_url=None)
        if status == "failed":
            state.finish("brand", request, "failed")
    assert state.write_count("brand") == 3


def test_finish_stores_result(state):
    state.start("brand", "r", {"x": 1}, "f", {}, "reply")
    state.finish("brand", "r", "submitting")
    state.finish("brand", "r", "published", post_url="https://x.com/brand/status/9", result={"id": "9"})
    assert json.loads(state.get("brand", "r")["result"]) == {"id": "9"}


def test_api_credentials_roundtrip_and_mode(state):
    with pytest.raises(PublishError) as error:
        state.api_credentials("brand")
    assert error.value.code == "API_CREDENTIALS_MISSING"
    creds = {k: f"value-{k}" for k in API_KEYS}
    state.save_api_credentials("brand", creds)
    assert state.api_credentials("brand") == creds
    path = state.root / "accounts" / "brand" / "api.json"
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    with pytest.raises(PublishError) as error:
        state.save_api_credentials("brand", {"consumer_key": "x"})
    assert error.value.code == "API_CREDENTIALS_INVALID"


def test_pace_waits_between_runs(state):
    assert state.pace("brand", 10) == 0.0
    wait = state.pace("brand", 10)
    assert 9 < wait <= 10
