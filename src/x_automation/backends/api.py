"""Official X API v2 backend (OAuth 1.0a user context). Experimental: tested against mocked HTTP only."""

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from ..errors import PublishError
from ..models import Page, post_url
from .base import Backend, unsupported

BASE = "https://api.x.com"
TWEET_FIELDS = "created_at,public_metrics,conversation_id,referenced_tweets,lang,attachments,author_id"
EXPANSIONS = "author_id,attachments.media_keys"
USER_FIELDS = "username,name"
MEDIA_FIELDS = "type,url,preview_image_url"
DM_FIELDS = "created_at,dm_conversation_id,sender_id,text,participant_ids"


def _enc(value) -> str:
    return quote(str(value), safe="-._~")


def oauth1_signature(method: str, url: str, params: dict, consumer_secret: str, token_secret: str) -> str:
    """RFC 5849 HMAC-SHA1 over every oauth and query parameter."""
    pairs = sorted((_enc(k), _enc(v)) for k, v in params.items())
    normalized = "&".join(f"{k}={v}" for k, v in pairs)
    base = "&".join([method.upper(), _enc(url), _enc(normalized)])
    key = f"{_enc(consumer_secret)}&{_enc(token_secret)}".encode()
    return base64.b64encode(hmac.new(key, base.encode(), hashlib.sha1).digest()).decode()


def oauth1_header(method: str, url: str, params: dict, creds: dict, nonce: str | None = None, timestamp: int | None = None) -> str:
    oauth = {"oauth_consumer_key": creds["consumer_key"], "oauth_nonce": nonce or secrets.token_hex(16),
             "oauth_signature_method": "HMAC-SHA1", "oauth_timestamp": str(timestamp or int(time.time())),
             "oauth_token": creds["access_token"], "oauth_version": "1.0"}
    oauth["oauth_signature"] = oauth1_signature(method, url, {**params, **oauth}, creds["consumer_secret"], creds["access_token_secret"])
    return "OAuth " + ", ".join(f'{_enc(k)}="{_enc(v)}"' for k, v in sorted(oauth.items()))


def default_transport(method: str, url: str, headers: dict, body: bytes | None):
    """Blocking call run in a worker thread: returns (status, parsed JSON object)."""
    request = Request(url, data=body, method=method, headers=headers)
    try:
        with urlopen(request, timeout=30) as response:
            status, raw = response.status, response.read()
    except HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (URLError, TimeoutError, OSError) as exc:
        raise PublishError("API_NETWORK", f"Could not reach the X API ({type(exc).__name__}).", 3) from None
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return status, data if isinstance(data, dict) else {}


def _users(payload: dict) -> dict:
    return {u["id"]: u for u in (payload.get("includes") or {}).get("users", []) if "id" in u}


def _media(payload: dict) -> dict:
    return {m["media_key"]: m for m in (payload.get("includes") or {}).get("media", []) if "media_key" in m}


def post_item(tweet: dict, users: dict, media: dict) -> dict:
    if "id" not in tweet or "text" not in tweet:
        raise PublishError("API_ERROR", "The X API returned a post without id or text.", 3)
    author = users.get(tweet.get("author_id"), {})
    metrics = tweet.get("public_metrics") or {}
    reply_to = next((r["id"] for r in tweet.get("referenced_tweets", []) if r.get("type") == "replied_to"), None)
    keys = (tweet.get("attachments") or {}).get("media_keys", [])
    return {"id": tweet["id"], "url": post_url(author.get("username"), tweet["id"]),
            "author": {"id": tweet.get("author_id"), "handle": author.get("username"), "name": author.get("name")},
            "text": tweet["text"], "created_at": tweet.get("created_at"), "in_reply_to": reply_to,
            "conversation_id": tweet.get("conversation_id"),
            "counts": {"replies": metrics.get("reply_count"), "reposts": metrics.get("retweet_count"),
                       "likes": metrics.get("like_count"), "views": metrics.get("impression_count")},
            "media": [{"type": media[k].get("type"), "url": media[k].get("url") or media[k].get("preview_image_url")} for k in keys if k in media],
            "lang": tweet.get("lang")}


def message_item(event: dict, users: dict) -> dict:
    sender = users.get(event.get("sender_id"), {})
    return {"id": event.get("id"), "sender": {"id": event.get("sender_id"), "handle": sender.get("username")},
            "text": event.get("text"), "created_at": event.get("created_at")}


class ApiBackend(Backend):
    name = "api"

    def __init__(self, creds: dict, transport=default_transport):
        self.creds, self.transport, self.calls, self._me = creds, transport, 0, None

    async def _call(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        url = BASE + path
        headers = {"Authorization": oauth1_header(method, url, params, self.creds), "User-Agent": "x-automation"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        self.calls += 1
        status, payload = await asyncio.to_thread(self.transport, method, url + ("?" + urlencode(params) if params else ""), headers, data)
        if status >= 400:
            title = payload.get("title") or payload.get("detail") or "request failed"
            raise PublishError("API_ERROR", f"X API answered {status}: {str(title)[:200]}", 3)
        return payload

    async def _me_id(self) -> str:
        if self._me is None:
            self._me = ((await self._call("GET", "/2/users/me")).get("data") or {}).get("id")
            if not self._me:
                raise PublishError("API_ERROR", "The X API did not return the authenticated user.", 3)
        return self._me

    async def _user_id(self, kind: str, value: str) -> str:
        if kind == "id":
            return value
        found = (await self._call("GET", f"/2/users/by/username/{value}")).get("data") or {}
        if "id" not in found:
            raise PublishError("USER_NOT_FOUND", "No X user with this handle.")
        return found["id"]

    def _page(self, payload: dict, limit: int) -> Page:
        users, media = _users(payload), _media(payload)
        items = [post_item(t, users, media) for t in payload.get("data", [])]
        cursor = (payload.get("meta") or {}).get("next_token")
        if len(items) > limit:
            items, cursor = items[:limit], None
        return Page(items, cursor, self.calls)

    async def feed(self, *, following, limit, cursor):
        if not following:
            raise PublishError("BACKEND_UNSUPPORTED", "The api backend has only the reverse-chronological timeline; pass --following.")
        payload = await self._call("GET", f"/2/users/{await self._me_id()}/timelines/reverse_chronological", {
            "max_results": limit, "pagination_token": cursor, "tweet.fields": TWEET_FIELDS, "expansions": EXPANSIONS,
            "user.fields": USER_FIELDS, "media.fields": MEDIA_FIELDS})
        return self._page(payload, limit)

    async def search(self, *, query, mode, limit, cursor):
        payload = await self._call("GET", "/2/tweets/search/recent", {
            "query": query, "max_results": max(10, limit), "next_token": cursor, "sort_order": "recency" if mode == "latest" else "relevancy",
            "tweet.fields": TWEET_FIELDS, "expansions": EXPANSIONS, "user.fields": USER_FIELDS, "media.fields": MEDIA_FIELDS})
        return self._page(payload, limit)

    async def thread(self, *, post, limit, cursor):
        root = []
        if cursor is None:
            payload = await self._call("GET", f"/2/tweets/{post}", {"tweet.fields": TWEET_FIELDS, "expansions": EXPANSIONS,
                                                                    "user.fields": USER_FIELDS, "media.fields": MEDIA_FIELDS})
            if "data" not in payload:
                raise PublishError("POST_NOT_FOUND", "The post was not found or is not visible.")
            root = [post_item(payload["data"], _users(payload), _media(payload))]
        payload = await self._call("GET", "/2/tweets/search/recent", {
            "query": f"conversation_id:{post}", "max_results": max(10, limit), "next_token": cursor, "sort_order": "recency",
            "tweet.fields": TWEET_FIELDS, "expansions": EXPANSIONS, "user.fields": USER_FIELDS, "media.fields": MEDIA_FIELDS})
        replies = self._page(payload, max(1, limit - len(root)))
        return Page(root + [i for i in replies.items if i["id"] != post], replies.cursor, self.calls)

    async def dm_list(self, *, limit):
        payload = await self._call("GET", "/2/dm_events", {"max_results": limit, "event_types": "MessageCreate", "dm_event.fields": DM_FIELDS,
                                                           "expansions": "sender_id,participant_ids", "user.fields": USER_FIELDS})
        users, seen = _users(payload), {}
        for event in payload.get("data", []):
            key = event.get("dm_conversation_id")
            if key and key not in seen:
                ids = event.get("participant_ids") or [event.get("sender_id")]
                seen[key] = {"id": key, "participants": [{"id": i, "handle": users.get(i, {}).get("username"), "name": users.get(i, {}).get("name")} for i in ids],
                             "last_message": message_item(event, users), "unread": None, "encrypted": False}
        return Page(list(seen.values())[:limit], None, self.calls)

    async def dm_read(self, *, conversation, limit, cursor):
        payload = await self._call("GET", f"/2/dm_conversations/{conversation}/dm_events", {
            "max_results": limit, "pagination_token": cursor, "event_types": "MessageCreate", "dm_event.fields": DM_FIELDS,
            "expansions": "sender_id", "user.fields": USER_FIELDS})
        users = _users(payload)
        return Page([message_item(e, users) for e in payload.get("data", [])][:limit], (payload.get("meta") or {}).get("next_token"), self.calls)

    async def reply(self, *, post, text, before_send, dry_run):
        if dry_run:
            return {"dry_run": True, "user_id": await self._me_id()}
        await before_send()
        data = (await self._call("POST", "/2/tweets", body={"text": text, "reply": {"in_reply_to_tweet_id": post}})).get("data") or {}
        if "id" not in data:
            raise PublishError("API_ERROR", "The X API did not confirm the reply.", 3)
        return {"id": data["id"], "url": post_url(None, data["id"])}

    async def post_text(self, *, text, before_send, dry_run):
        if dry_run:
            return {"dry_run": True, "user_id": await self._me_id()}
        await before_send()
        data = (await self._call("POST", "/2/tweets", body={"text": text})).get("data") or {}
        if "id" not in data:
            raise PublishError("API_ERROR", "The X API did not confirm the post.", 3)
        return {"id": data["id"], "url": post_url(None, data["id"])}

    async def dm_send(self, *, to, text, before_send, dry_run):
        target = await self._user_id(*to)
        if dry_run:
            return {"dry_run": True, "user_id": target}
        await before_send()
        data = (await self._call("POST", f"/2/dm_conversations/with/{target}/messages", body={"text": text})).get("data") or {}
        if "dm_event_id" not in data:
            raise PublishError("API_ERROR", "The X API did not confirm the message.", 3)
        return {"id": data["dm_event_id"], "conversation_id": data.get("dm_conversation_id")}

    def capabilities(self) -> dict:
        return {"feed": {"supported": True, "note": "reverse-chronological timeline only; pass --following"},
                "search": {"supported": True, "note": "recent search, last 7 days"},
                "thread": {"supported": True, "note": "replies from recent search, last 7 days"},
                "dm list": {"supported": True, "note": "needs DM scopes on the app"},
                "dm read": {"supported": True, "note": "needs DM scopes on the app"},
                "reply": {"supported": True, "note": "experimental, unverified against the live service"},
                "dm send": {"supported": True, "note": "experimental, unverified against the live service"},
                "post-text": {"supported": True, "note": "experimental, unverified against the live service"}}
