import pytest

from x_automation.backends.browser_parse import parse_tweets
from x_automation.errors import PublishError


def tweet(id_, text="hello", handle="bob", new_layout=False, **extra):
    user = {"rest_id": "7"}
    if new_layout:
        user["core"] = {"screen_name": handle, "name": "Bob"}
    else:
        user["legacy"] = {"screen_name": handle, "name": "Bob"}
    result = {"__typename": "Tweet", "rest_id": id_, "core": {"user_results": {"result": user}},
              "legacy": {"full_text": text, "created_at": "Wed Oct 10 20:19:24 +0000 2018", "conversation_id_str": id_,
                         "in_reply_to_status_id_str": None, "favorite_count": 3, "reply_count": 1, "retweet_count": 2, "lang": "en"},
              "views": {"count": "40"}}
    result.update(extra)
    return {"itemContent": {"itemType": "TimelineTweet", "tweet_results": {"result": result}}}


def wrap(*items):
    return {"data": {"home": {"home_timeline_urt": {"instructions": [{"type": "TimelineAddEntries", "entries": [
        {"entryId": f"tweet-{i}", "content": item} for i, item in enumerate(items)]}]}}}}


def test_tweets_found_anywhere_with_both_user_layouts_and_dedupe():
    payload = wrap(tweet("1"), tweet("2", new_layout=True), tweet("1"))
    items = parse_tweets(payload)
    assert [i["id"] for i in items] == ["1", "2"]
    assert items[0] == {"id": "1", "url": "https://x.com/bob/status/1", "author": {"id": "7", "handle": "bob", "name": "Bob"},
                        "text": "hello", "created_at": "2018-10-10T20:19:24Z", "in_reply_to": None, "conversation_id": "1",
                        "counts": {"replies": 1, "reposts": 2, "likes": 3, "views": 40}, "media": [], "lang": "en"}
    assert items[1]["author"]["handle"] == "bob"


def test_visibility_wrapper_note_tweet_media_and_retweet():
    inner = tweet("5", legacy_extra=None)["itemContent"]["tweet_results"]["result"]
    inner["note_tweet"] = {"note_tweet_results": {"result": {"text": "long text"}}}
    inner["legacy"]["extended_entities"] = {"media": [{"type": "video", "media_url_https": "https://p/x.jpg", "video_info": {"variants": [
        {"content_type": "video/mp4", "bitrate": 1, "url": "https://v/low.mp4"}, {"content_type": "video/mp4", "bitrate": 9, "url": "https://v/high.mp4"},
        {"content_type": "application/x-mpegURL", "url": "https://v/list.m3u8"}]}}]}
    wrapped = {"itemContent": {"tweet_results": {"result": {"__typename": "TweetWithVisibilityResults", "tweet": inner}}}}
    retweet = tweet("6", "RT @bob: cut")
    retweet["itemContent"]["tweet_results"]["result"]["legacy"]["retweeted_status_result"] = {"result": inner}
    items = parse_tweets(wrap(wrapped, retweet))
    assert [i["id"] for i in items] == ["5"]
    assert items[0]["text"] == "long text" and items[0]["media"] == [{"type": "video", "url": "https://v/high.mp4"}]


def test_promoted_and_unavailable_posts_are_skipped():
    promoted = tweet("8")
    promoted["itemContent"]["promotedMetadata"] = {"advertiser_results": {}}
    gone = {"itemContent": {"tweet_results": {"result": {"__typename": "TweetTombstone"}}}}
    assert [i["id"] for i in parse_tweets(wrap(promoted, gone, tweet("9")))] == ["9"]


@pytest.mark.parametrize("break_it", [lambda r: r.pop("rest_id"), lambda r: r["legacy"].pop("full_text"),
                                      lambda r: r["core"]["user_results"]["result"].pop("legacy"), lambda r: r["legacy"].update(created_at="yesterday")])
def test_missing_required_fields_raise_ui_changed(break_it):
    item = tweet("1")
    break_it(item["itemContent"]["tweet_results"]["result"])
    with pytest.raises(PublishError) as error:
        parse_tweets(wrap(item))
    assert error.value.code == "UI_CHANGED"


def test_no_tweets_is_an_empty_list():
    assert parse_tweets({"data": {}}) == []
