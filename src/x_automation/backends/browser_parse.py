"""Pure parsers for the JSON that the x.com web app itself requests.

The formats are internal and change without notice, so every required field is checked and a
response that does not fit raises UI_CHANGED instead of yielding guessed or partial items.
"""

from datetime import datetime, timezone

from ..errors import PublishError
from ..models import post_url

SKIPPED_TYPES = {"TweetTombstone", "TweetUnavailable"}


def _changed(what: str) -> PublishError:
    return PublishError("UI_CHANGED", f"X changed its response format: {what}. Update the parser.", 3)


def _walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _iso(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%a %b %d %H:%M:%S %z %Y").astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise _changed("unreadable post date") from None


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _user(result: dict) -> dict:
    result = result.get("result") if isinstance(result, dict) and "result" in result else result
    if isinstance(result, dict) and result.get("__typename") == "UserUnavailable":
        raise _changed("post author unavailable")
    result = result or {}
    new, old = result.get("core") or {}, result.get("legacy") or {}
    handle = new.get("screen_name") or old.get("screen_name")
    if not result.get("rest_id") or not handle:
        raise _changed("post author has no id or username")
    return {"id": result["rest_id"], "handle": handle, "name": new.get("name") or old.get("name")}


def _media(legacy: dict) -> list:
    found = []
    for item in ((legacy.get("extended_entities") or legacy.get("entities") or {}).get("media") or []):
        url = item.get("media_url_https")
        variants = [v for v in (item.get("video_info") or {}).get("variants", []) if v.get("content_type") == "video/mp4" and v.get("url")]
        if variants:
            url = max(variants, key=lambda v: v.get("bitrate") or 0)["url"]
        found.append({"type": item.get("type"), "url": url})
    return found


def tweet_item(result: dict) -> dict | None:
    """One post item from a tweet result, or None for a deleted or unavailable post."""
    if result.get("__typename") == "TweetWithVisibilityResults":
        result = result.get("tweet") or {}
    if result.get("__typename") in SKIPPED_TYPES:
        return None
    legacy = result.get("legacy") or {}
    retweeted = (legacy.get("retweeted_status_result") or {}).get("result")
    if retweeted:
        return tweet_item(retweeted)
    note = (((result.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}).get("text")
    text = note or legacy.get("full_text")
    if not result.get("rest_id") or text is None:
        raise _changed("post has no id or text")
    author = _user((result.get("core") or {}).get("user_results") or {})
    return {"id": result["rest_id"], "url": post_url(author["handle"], result["rest_id"]), "author": author, "text": text,
            "created_at": _iso(legacy.get("created_at")), "in_reply_to": legacy.get("in_reply_to_status_id_str"),
            "conversation_id": legacy.get("conversation_id_str"),
            "counts": {"replies": _int(legacy.get("reply_count")), "reposts": _int(legacy.get("retweet_count")),
                       "likes": _int(legacy.get("favorite_count")), "views": _int((result.get("views") or {}).get("count"))},
            "media": _media(legacy), "lang": legacy.get("lang")}


def parse_tweets(payload) -> list:
    """Every non-promoted post anywhere in the payload, in order, without duplicates."""
    seen, items = set(), []
    for node in _walk(payload):
        if "tweet_results" not in node or "promotedMetadata" in node:
            continue
        result = (node.get("tweet_results") or {}).get("result")
        if not isinstance(result, dict):
            continue
        item = tweet_item(result)
        if item and item["id"] not in seen:
            seen.add(item["id"])
            items.append(item)
    return items


def _ms_iso(value) -> str | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError):
        return None


def _dm_user(users: dict, user_id) -> dict:
    user = users.get(str(user_id)) or {}
    return {"id": str(user_id) if user_id is not None else None, "handle": user.get("screen_name"), "name": user.get("name")}


def _dm_message(entry: dict, users: dict) -> dict | None:
    message = entry.get("message")
    if not message:
        return None
    data = message.get("message_data") or {}
    if "id" not in message and "id" not in data:
        raise _changed("direct message has no id")
    sender = _dm_user(users, data.get("sender_id"))
    return {"id": str(data.get("id") or message["id"]), "sender": {"id": sender["id"], "handle": sender["handle"]},
            "text": data.get("text"), "created_at": _ms_iso(data.get("time") or message.get("time")),
            "_conversation": message.get("conversation_id"), "_ms": _int(data.get("time") or message.get("time")) or 0}


def parse_dm_inbox(payload: dict) -> list:
    state = (payload or {}).get("inbox_initial_state")
    if not isinstance(state, dict) or "conversations" not in state:
        raise _changed("no direct message inbox in the response")
    users = state.get("users") or {}
    last = {}
    for entry in state.get("entries") or []:
        message = _dm_message(entry, users)
        if message and (message["_conversation"] not in last or message["_ms"] > last[message["_conversation"]]["_ms"]):
            last[message["_conversation"]] = message
    conversations = []
    for key, conversation in state["conversations"].items():
        message = dict(last[key]) if key in last else None
        if message:
            message.pop("_conversation", None)
            message.pop("_ms", None)
        conversations.append({"id": conversation.get("conversation_id") or key,
                              "participants": [_dm_user(users, p.get("user_id")) for p in conversation.get("participants", [])],
                              "last_message": message, "unread": None,
                              "encrypted": bool(conversation.get("encrypted") or conversation.get("is_encrypted")),
                              "_sort": conversation.get("sort_timestamp") or "0"})
    conversations.sort(key=lambda c: int(c["_sort"]) if str(c["_sort"]).isdigit() else 0, reverse=True)
    for conversation in conversations:
        conversation.pop("_sort")
    return conversations


def parse_dm_conversation(payload: dict) -> list:
    timeline = (payload or {}).get("conversation_timeline")
    if not isinstance(timeline, dict) or "entries" not in timeline:
        raise _changed("no conversation in the response")
    users = timeline.get("users") or {}
    messages = []
    for entry in timeline["entries"]:
        message = _dm_message(entry, users)
        if message:
            messages.append(message)
    messages.sort(key=lambda m: m["_ms"], reverse=True)
    for message in messages:
        message.pop("_conversation", None)
        message.pop("_ms", None)
    return messages
