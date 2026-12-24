"""Browser backend: reads the JSON the x.com web app itself requests, writes through the interface.

Reads drive the page like a person (open, wait, scroll) and parse the app's own responses.
Writes type with human.py, click once, and read the app's own response to confirm.
"""

import asyncio
from contextlib import asynccontextmanager
import os
import random
import re
from urllib.parse import quote

from .. import human
from ..browser import browser_session, composer_text, one, verify_account
from ..errors import PublishError
from ..models import Page
from .base import Backend
from .browser_parse import parse_tweets

MAX_ROUNDS = 30
MESSAGES_ELSEWHERE = "X shows direct messages only in its chat page; read and send them with the x-automation command."
PATTERNS = {
    "home": re.compile(r"/graphql/[^/]+/HomeTimeline(?:\?|$)"),
    "following": re.compile(r"/graphql/[^/]+/HomeLatestTimeline(?:\?|$)"),
    "search": re.compile(r"/graphql/[^/]+/SearchTimeline(?:\?|$)"),
    "detail": re.compile(r"/graphql/[^/]+/TweetDetail(?:\?|$)"),
    "create": re.compile(r"/graphql/[^/]+/CreateTweet(?:\?|$)"),
}


class Capture:
    """Collects the JSON bodies of matching responses as the page loads and scrolls."""

    def __init__(self, page, pattern):
        self.pattern, self.payloads, self._tasks = pattern, [], []
        page.on("response", self._on_response)

    def _on_response(self, response):
        if self.pattern.search(response.url):
            self._tasks.append(asyncio.ensure_future(self._read(response)))

    async def _read(self, response):
        try:
            self.payloads.append(await response.json())
        except Exception:
            pass

    async def flush(self):
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()


def merge(lists) -> list:
    seen, merged = set(), []
    for items in lists:
        for item in items:
            if item["id"] not in seen:
                seen.add(item["id"])
                merged.append(item)
    return merged


async def field_text(editor) -> str:
    try:
        return await editor.input_value()
    except Exception:
        return await composer_text(editor)


class BrowserBackend(Backend):
    name = "browser"

    def __init__(self, state, account, headless=True, session_factory=browser_session, minimum=None, sleep=asyncio.sleep,
                 rng=random, timeout=300):
        self.state, self.account, self.headless = state, account, headless
        self.session_factory, self.sleep, self.rng, self.timeout = session_factory, sleep, rng, timeout
        self.minimum = float(os.environ.get("X_PUBLISH_MIN_INTERVAL", "10")) if minimum is None else minimum

    @asynccontextmanager
    async def _session(self):
        handle = self.state.account(self.account)["handle"]
        with self.state.lock(self.account):
            wait = self.state.pace(self.account, self.minimum)
            if wait:
                await self.sleep(wait)
            async with asyncio.timeout(self.timeout):
                async with self.session_factory(self.state.profile(self.account), self.headless) as context:
                    await verify_account(context, handle)
                    yield context

    async def _gather(self, page, capture, parse, limit, delta=1000):
        merged, stalls = [], 0
        for _ in range(MAX_ROUNDS):
            await page.wait_for_timeout(self.rng.randint(1500, 3000))
            await capture.flush()
            now = merge(parse(p) for p in capture.payloads)
            if len(now) >= limit:
                merged = now
                break
            stalls = stalls + 1 if len(now) == len(merged) and capture.payloads else 0
            merged = now
            if stalls >= 3:
                break
            await page.mouse.wheel(0, delta * self.rng.uniform(0.7, 1.3))
        if not capture.payloads:
            await self._explain_empty(page)
        return merged[:limit]

    async def _explain_empty(self, page):
        if await page.get_by_text(re.compile(r"rate limit exceeded", re.I)).count():
            raise PublishError("RATE_LIMITED", "X is rate limiting this account; wait before reading again.", 3)
        raise PublishError("UI_CHANGED", "The page produced no response of the expected kind; X may have changed.", 3)

    def _no_cursor(self, cursor):
        if cursor is not None:
            raise PublishError("BACKEND_UNSUPPORTED", "The browser backend has no cursor; raise --limit instead.")

    async def feed(self, *, following, limit, cursor):
        self._no_cursor(cursor)
        async with self._session() as context:
            page = await context.new_page()
            try:
                capture = Capture(page, PATTERNS["following" if following else "home"])
                await page.goto("https://x.com/home", wait_until="domcontentloaded")
                if following:
                    tab = await one(page.get_by_role("tab", name="Following", exact=True), "Following tab")
                    await tab.wait_for(state="visible", timeout=30000)
                    await human.click(page, tab)
                return Page(await self._gather(page, capture, parse_tweets, limit), None)
            finally:
                await page.close()

    async def search(self, *, query, mode, limit, cursor):
        self._no_cursor(cursor)
        async with self._session() as context:
            page = await context.new_page()
            try:
                capture = Capture(page, PATTERNS["search"])
                await page.goto(f"https://x.com/search?q={quote(query)}&src=typed_query" + ("&f=live" if mode == "latest" else ""),
                                wait_until="domcontentloaded")
                return Page(await self._gather(page, capture, parse_tweets, limit), None)
            finally:
                await page.close()

    async def thread(self, *, post, limit, cursor):
        self._no_cursor(cursor)
        async with self._session() as context:
            page = await context.new_page()
            try:
                capture = Capture(page, PATTERNS["detail"])
                await page.goto(f"https://x.com/i/status/{post}", wait_until="domcontentloaded")
                items = await self._gather(page, capture, parse_tweets, limit + 20)
            finally:
                await page.close()
        focal = next((i for i, item in enumerate(items) if item["id"] == post), None)
        if focal is None:
            raise PublishError("POST_NOT_FOUND", "The post was not found or is not visible.")
        return Page(items[focal:][:limit], None)

    async def _send(self, page, button, editor, text, before_send, dry_run, pattern, label):
        """Type, verify the field, then one native click whose response is observed."""
        await human.click(page, editor)
        await editor.press("ControlOrMeta+A")
        await editor.press("Backspace")
        await human.enter_text(page, editor, text, read_back=lambda: field_text(editor))
        if (await field_text(editor)).strip() != text.strip():
            raise PublishError("TEXT_MISMATCH", f"The {label} field differs from the request text.", 3)
        if dry_run:
            await editor.press("ControlOrMeta+A")
            await editor.press("Backspace")
            return None
        await human.settle(page)
        if not await button.is_enabled():
            raise PublishError("SEND_DISABLED", f"X has not enabled the {label} send control.", 3)
        await before_send()
        async with page.expect_response(lambda r: pattern.search(r.url) and r.request.method == "POST", timeout=60000) as pending:
            await button.click(no_wait_after=True, timeout=30000)
        response = await pending.value
        if response.status != 200:
            raise PublishError("SEND_REJECTED", f"X answered {response.status} to the {label}.", 3)
        return await response.json()

    async def reply(self, *, post, text, before_send, dry_run):
        async with self._session() as context:
            page = await context.new_page()
            try:
                await page.goto(f"https://x.com/i/status/{post}", wait_until="domcontentloaded")
                field = page.locator('[data-testid="tweetTextarea_0"]').filter(visible=True)
                await field.first.wait_for(state="visible", timeout=30000)
                editor = await one(field, "reply text field")
                button = await one(page.locator('[data-testid="tweetButtonInline"]'), "reply button")
                payload = await self._send(page, button, editor, text, before_send, dry_run, PATTERNS["create"], "reply")
            finally:
                await page.close()
        if payload is None:
            return {"dry_run": True, "checked": "reply field accepted the text"}
        created = parse_tweets(payload)
        if not created or created[0]["in_reply_to"] != post:
            raise PublishError("REPLY_UNCONFIRMED", "X's response does not show a reply to this post.", 4)
        return {"id": created[0]["id"], "url": created[0]["url"]}

    async def post_text(self, *, text, before_send, dry_run):
        async with self._session() as context:
            page = await context.new_page()
            try:
                await page.goto("https://x.com/compose/post", wait_until="domcontentloaded")
                scope = page.locator('[role="dialog"]:has([data-testid="tweetTextarea_0"]):not(:has([role="dialog"]))').filter(visible=True)
                await scope.first.wait_for(state="visible", timeout=30000)
                dialog = await one(scope, "composer dialog")
                editor = await one(dialog.locator('[data-testid="tweetTextarea_0"]'), "post text field")
                button = await one(dialog.locator('[data-testid="tweetButton"]'), "Post button")
                payload = await self._send(page, button, editor, text, before_send, dry_run, PATTERNS["create"], "post")
            finally:
                await page.close()
        if payload is None:
            return {"dry_run": True, "checked": "composer accepted the text"}
        created = parse_tweets(payload)
        if not created:
            raise PublishError("POST_UNCONFIRMED", "X's response does not show the new post.", 4)
        return {"id": created[0]["id"], "url": created[0]["url"]}

    async def _no_messages(self, **_):
        raise PublishError("BACKEND_UNSUPPORTED", MESSAGES_ELSEWHERE)

    dm_list = dm_read = dm_send = _no_messages

    def capabilities(self) -> dict:
        note = "reads the web app's own responses"
        dm = {"supported": False, "note": MESSAGES_ELSEWHERE}
        return {"feed": {"supported": True, "note": note + "; --following selects the Following tab"},
                "search": {"supported": True, "note": note},
                "thread": {"supported": True, "note": note + "; the post and the replies X loads"},
                "dm list": dm, "dm read": dm, "dm send": dm,
                "reply": {"supported": True, "note": "through the page, one click"},
                "post-text": {"supported": True, "note": "through the composer, one click"}}
