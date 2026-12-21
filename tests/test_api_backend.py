import json
import pytest
from urllib.parse import parse_qs, urlparse

from x_automation.backends.api import ApiBackend, oauth1_header, oauth1_signature
from x_automation.errors import PublishError

CREDS = {"consumer_key": "KEY-aaa111", "consumer_secret": "SECRET-bbb222", "access_token": "TOKEN-ccc333", "access_token_secret": "TOKSECRET-ddd444"}


def test_oauth1_signature_matches_published_example():
    params = {"include_entities": "true", "status": "Hello Ladies + Gentlemen, a signed OAuth request!",
              "oauth_consumer_key": "xvz1evFS4wEEPTGEFPHBog", "oauth_nonce": "kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg",
              "oauth_signature_method": "HMAC-SHA1", "oauth_timestamp": "1318622958",
              "oauth_token": "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb", "oauth_version": "1.0"}
    signature = oauth1_signature("POST", "https://api.twitter.com/1.1/statuses/update.json", params,
                                 "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw", "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE")
    assert signature == "hCtSmYh+iHYCEqBWrE7C7hYmtUk="


def test_header_lists_oauth_fields_without_secrets():
    header = oauth1_header("GET", "https://api.x.com/2/users/me", {}, CREDS, nonce="n", timestamp=1)
    assert header.startswith("OAuth ") and 'oauth_consumer_key="KEY-aaa111"' in header and 'oauth_token="TOKEN-ccc333"' in header
    assert "SECRET-bbb222" not in header and "TOKSECRET-ddd444" not in header


class Recorder:
    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def __call__(self, method, url, headers, body):
        parsed = urlparse(url)
        self.requests.append({"method": method, "path": parsed.path, "query": {k: v[0] for k, v in parse_qs(parsed.query).items()},
                              "body": json.loads(body) if body else None, "auth": headers.get("Authorization")})
        status, data = self.responses.pop(0)
        return status, data


TWEET = {"id": "10", "text": "hello", "author_id": "7", "created_at": "2026-12-01T00:00:00.000Z", "conversation_id": "10", "lang": "en",
         "public_metrics": {"reply_count": 1, "retweet_count": 2, "like_count": 3, "impression_count": 4},
         "referenced_tweets": [{"type": "replied_to", "id": "9"}], "attachments": {"media_keys": ["m1"]}}
INCLUDES = {"users": [{"id": "7", "username": "bob", "name": "Bob"}], "media": [{"media_key": "m1", "type": "photo", "url": "https://img/x.jpg"}]}


@pytest.mark.asyncio
async def test_feed_maps_posts_and_counts_calls():
    rec = Recorder((200, {"data": {"id": "1"}}), (200, {"data": [TWEET], "includes": INCLUDES, "meta": {"next_token": "N"}}))
    page = await ApiBackend(CREDS, rec).feed(following=True, limit=5, cursor=None)
    assert [r["path"] for r in rec.requests] == ["/2/users/me", "/2/users/1/timelines/reverse_chronological"]
    assert rec.requests[1]["query"]["max_results"] == "5"
    assert page.cursor == "N" and page.api_calls == 2
    assert page.items == [{"id": "10", "url": "https://x.com/bob/status/10", "author": {"id": "7", "handle": "bob", "name": "Bob"},
                           "text": "hello", "created_at": "2026-12-01T00:00:00.000Z", "in_reply_to": "9", "conversation_id": "10",
                           "counts": {"replies": 1, "reposts": 2, "likes": 3, "views": 4},
                           "media": [{"type": "photo", "url": "https://img/x.jpg"}], "lang": "en"}]


@pytest.mark.asyncio
async def test_feed_requires_following():
    with pytest.raises(PublishError) as error:
        await ApiBackend(CREDS, Recorder()).feed(following=False, limit=5, cursor=None)
    assert error.value.code == "BACKEND_UNSUPPORTED"


@pytest.mark.asyncio
async def test_search_minimum_page_is_trimmed_and_cursor_dropped():
    rec = Recorder((200, {"data": [dict(TWEET, id=str(i)) for i in range(10)], "includes": INCLUDES, "meta": {"next_token": "N"}}))
    page = await ApiBackend(CREDS, rec).search(query="cats", mode="latest", limit=3, cursor=None)
    assert rec.requests[0]["query"]["max_results"] == "10" and rec.requests[0]["query"]["sort_order"] == "recency"
    assert len(page.items) == 3 and page.cursor is None


@pytest.mark.asyncio
async def test_thread_returns_root_then_replies():
    reply = dict(TWEET, id="11")
    rec = Recorder((200, {"data": dict(TWEET, id="10"), "includes": INCLUDES}), (200, {"data": [reply, dict(TWEET, id="10")], "includes": INCLUDES}))
    page = await ApiBackend(CREDS, rec).thread(post="10", limit=20, cursor=None)
    assert [i["id"] for i in page.items] == ["10", "11"]
    assert rec.requests[1]["query"]["query"] == "conversation_id:10"


@pytest.mark.asyncio
async def test_thread_missing_post():
    with pytest.raises(PublishError) as error:
        await ApiBackend(CREDS, Recorder((200, {"errors": [{}]}))).thread(post="10", limit=5, cursor=None)
    assert error.value.code == "POST_NOT_FOUND"


@pytest.mark.asyncio
async def test_dm_list_groups_by_conversation():
    events = [{"id": "e2", "dm_conversation_id": "c1", "sender_id": "7", "text": "two", "participant_ids": ["7", "8"], "created_at": "t2"},
              {"id": "e1", "dm_conversation_id": "c1", "sender_id": "8", "text": "one", "participant_ids": ["7", "8"], "created_at": "t1"},
              {"id": "e3", "dm_conversation_id": "c2", "sender_id": "9", "text": "other", "created_at": "t0"}]
    page = await ApiBackend(CREDS, Recorder((200, {"data": events, "includes": INCLUDES}))).dm_list(limit=10)
    assert [c["id"] for c in page.items] == ["c1", "c2"]
    assert page.items[0]["last_message"]["text"] == "two" and page.items[0]["participants"][0]["handle"] == "bob"


@pytest.mark.asyncio
async def test_dm_read_maps_messages():
    rec = Recorder((200, {"data": [{"id": "e1", "sender_id": "7", "text": "hi", "created_at": "t"}], "includes": INCLUDES, "meta": {"next_token": "P"}}))
    page = await ApiBackend(CREDS, rec).dm_read(conversation="c1", limit=5, cursor="Q")
    assert rec.requests[0]["path"] == "/2/dm_conversations/c1/dm_events" and rec.requests[0]["query"]["pagination_token"] == "Q"
    assert page.items == [{"id": "e1", "sender": {"id": "7", "handle": "bob"}, "text": "hi", "created_at": "t"}] and page.cursor == "P"


@pytest.mark.asyncio
async def test_reply_posts_once_after_before_send():
    order = []
    rec = Recorder((200, {"data": {"id": "55"}}))

    async def before():
        order.append("before")
    result = await ApiBackend(CREDS, rec).reply(post="10", text="nice", before_send=before, dry_run=False)
    assert order == ["before"] and result == {"id": "55", "url": "https://x.com/i/status/55"}
    assert rec.requests[0]["method"] == "POST" and rec.requests[0]["body"] == {"text": "nice", "reply": {"in_reply_to_tweet_id": "10"}}


@pytest.mark.asyncio
async def test_dry_run_never_sends():
    async def before():
        raise AssertionError("must not run")
    rec = Recorder((200, {"data": {"id": "1"}}))
    result = await ApiBackend(CREDS, rec).reply(post="10", text="x", before_send=before, dry_run=True)
    assert result["dry_run"] is True and [r["method"] for r in rec.requests] == ["GET"]


@pytest.mark.asyncio
async def test_dm_send_resolves_handle_then_posts():
    async def before(): pass
    rec = Recorder((200, {"data": {"id": "8"}}), (201, {"data": {"dm_event_id": "e9", "dm_conversation_id": "c9"}}))
    result = await ApiBackend(CREDS, rec).dm_send(to=("handle", "bob"), text="yo", before_send=before, dry_run=False)
    assert [r["path"] for r in rec.requests] == ["/2/users/by/username/bob", "/2/dm_conversations/with/8/messages"]
    assert result == {"id": "e9", "conversation_id": "c9"}


@pytest.mark.parametrize("status, payload", [(429, {"title": "Too Many Requests"}), (403, {"detail": "Forbidden by tier"})])
@pytest.mark.asyncio
async def test_http_errors_become_api_error_without_secrets(status, payload):
    with pytest.raises(PublishError) as error:
        await ApiBackend(CREDS, Recorder((status, payload))).search(query="x", mode="top", limit=5, cursor=None)
    assert error.value.code == "API_ERROR" and str(status) in error.value.message
    assert all(secret not in error.value.message for secret in CREDS.values())


@pytest.mark.asyncio
async def test_post_without_id_is_rejected():
    with pytest.raises(PublishError):
        await ApiBackend(CREDS, Recorder((200, {"data": [{"text": "no id"}], "includes": {}}))).search(query="x", mode="top", limit=5, cursor=None)


def test_capabilities_name_every_command():
    assert set(ApiBackend(CREDS, Recorder()).capabilities()) == {"feed", "search", "thread", "dm list", "dm read", "reply", "dm send", "post-text"}
