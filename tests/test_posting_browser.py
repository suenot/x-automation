"""The composer in the real browser, against an invented page. Nothing leaves this computer.

Run with X_AUTOMATION_BROWSER_TESTS=1.
"""

import json
import os

import pytest

from inbox_automation import InboxError, Post, Refused
from inbox_automation.browser import browser_session

from composer_page import HTML, ME, REFUSED, created
from x_automation import posting

pytestmark = pytest.mark.skipif(not os.environ.get("X_AUTOMATION_BROWSER_TESTS"), reason="needs the browser")


async def test_posts_in_the_real_browser(tmp_path, monkeypatch):
    sent, answers, page, clicks = [], [], [HTML], []

    async def answer(route):
        if "/CreateTweet" in route.request.url:
            sent.append(json.loads(route.request.post_data))
            await route.fulfill(content_type="application/json", body=answers.pop(0) if answers else created())
        else:
            await route.fulfill(content_type="text/html", body=page[0])

    def post(text="", *names):
        media = []
        for name in names:
            media.append(tmp_path / name)
            media[-1].write_bytes(b"invented")
        kind = "text" if not names else "video" if names[0].endswith(".mp4") else "photo" if len(names) == 1 else "carousel"
        return Post(kind=kind, text=text, media=tuple(media), audience="public", ai_generated=False, folder=tmp_path)

    (tmp_path / "profile").mkdir()
    async with browser_session(tmp_path / "profile") as context:
        async def publish(what, dry=False, me=ME):
            return await posting.publish(context, me, what, None if dry else lambda: clicks.append(len(sent)), timeout=10)

        async def failure(what, **options):
            with pytest.raises(InboxError) as caught:
                await publish(what, **options)
            return caught.value.code

        await context.route("**/*", answer)
        await context.add_cookies([{"name": "twid", "value": f"u%3D{ME}", "url": "https://x.com"}])

        assert await publish(post("a dry run"), dry=True) is None and sent == [] and clicks == []
        assert await failure(post("not mine"), me="2000") == "ACCOUNT_MISMATCH"
        assert await publish(post("a short one")) == "https://x.com/max/status/555"
        text = "Привет\n\nsecond line & a link https://example.com \U0001f334 #tag"
        await publish(post(text, "one.png"))
        await publish(post("typed #tag"))
        await publish(post("", "one.png", "two.jpg"))
        await publish(post("clip", "clip.mp4"))
        assert sent == [{"text": "a short one", "files": []}, {"text": text, "files": ["one.png"]}, {"text": "typed #tag", "files": []},
                        {"text": "", "files": ["one.png", "two.jpg"]}, {"text": "clip", "files": ["clip.mp4"]}]
        assert clicks == [0, 1, 2, 3, 4]

        assert await failure(post("", "broken.png")) == "MEDIA_REFUSED"
        page[0] = HTML.replace("location.search === '?draft'", "true")
        assert await failure(post("x")) == "DRAFT_PRESENT"
        page[0] = HTML.replace("const limit = 280", "const limit = 5")
        assert await failure(post("too long for this account")) == "NOT_ACCEPTED"
        page[0] = "<script>if (location.pathname !== '/i/flow/login') location.replace('/i/flow/login')</script>"
        assert await failure(post("x")) == "SIGNED_OUT"
        page[0] = HTML
        assert len(sent) == len(clicks) == 5

        answers.append(REFUSED)
        with pytest.raises(Refused):
            await publish(post("twice"))
        answers.append("{}")
        assert await failure(post("unclear")) == "POST_UNCONFIRMED"
        assert len(context.pages) == 1
