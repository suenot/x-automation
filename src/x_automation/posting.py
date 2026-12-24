"""A post of the signed-in account through X's own composer, with one click on Post.

It works in the browser of the running service, on a page of its own. `x-publish` keeps its own adapter and journal.
"""

import asyncio
import re
import time

from inbox_automation import InboxError, Kind, Publishing, Refused
from inbox_automation.browser import one

from . import human
from .backends.browser_parse import parse_tweets
from .browser import close_suggestions, composer_text
from .errors import PublishError
from .media import probe_video
from .session import ORIGIN, blocked, owner

COMPOSER = '[role="dialog"]:has([data-testid="tweetTextarea_0"]):not(:has([role="dialog"]))'
FIELD = '[data-testid="tweetTextarea_0"]'
FILES = 'input[data-testid="fileInput"]'
ATTACHED = 'video, [data-testid="attachments"] img'
POST = '[data-testid="tweetButton"]'
TOAST = '[data-testid="toast"]'
CREATED = re.compile(r"/graphql/[^/]+/Create(Note)?Tweet(?:\?|$)")
PHOTOS = (".jpg", ".jpeg", ".png", ".webp")
SLOWEST = 250_000   # bytes a second an upload may be slow at before it counts as stuck


def check(post):
    if post.kind != "video":
        return
    try:
        probe_video(post.media[0])
    except PublishError as error:
        if error.code != "FFPROBE_MISSING":  # without ffprobe X decides about the file, still before the click
            raise InboxError("INVALID_MEDIA", "X takes MP4 videos with H.264 of up to 140 seconds.") from None


# X itself decides how long a text the account may post: 280 characters, or more with a subscription.
PUBLISHING = Publishing(
    kinds=(Kind("text", needs_text=True), Kind("photo", (1, 1), PHOTOS, 5 * 1024**2), Kind("carousel", (2, 4), PHOTOS, 5 * 1024**2),
           Kind("video", (1, 1), (".mp4",), 512 * 1024**2)),
    max_text=25_000, check=check)


async def publish(context, me: str, post, before_send, timeout=45) -> str | None:
    """Fill in the composer and click Post once. Without before_send everything but the click is checked. Returns the address of the post."""
    page = await context.new_page()
    try:
        await page.goto(f"{ORIGIN}/compose/post", wait_until="domcontentloaded", timeout=timeout * 1000)
        composer = page.locator(COMPOSER).filter(visible=True)
        await _opened(page, composer, timeout)
        if await owner(context) != me:
            raise InboxError("ACCOUNT_MISMATCH", "This browser is signed in to another X account; run login again.")
        field, attached = await one(composer.locator(FIELD), "the text field of the post"), composer.locator(ATTACHED)
        if await attached.count() or (await composer_text(field)).strip():
            raise InboxError("DRAFT_PRESENT", "X's composer holds an unsent draft; post or delete it on X first.", 3)
        if post.text:
            await human.enter_post(page, field, post.text)
            await close_suggestions(page, field, post.text)
            await field.evaluate("element => element.blur()")
            if await composer_text(field) != post.text:
                raise InboxError("TEXT_MISMATCH", "X's composer does not hold the requested text.", 3)
        if post.media:
            await (await one(composer.locator(FILES), "the file field of the post")).set_input_files([str(path) for path in post.media])
        button = await one(composer.locator(POST), "the Post button")
        await _ready(page, button, attached, post)
        await human.settle(page)
        await button.click(trial=True, timeout=30_000)
        if before_send is None:
            return None
        async with page.expect_response(lambda r: CREATED.search(r.url) and r.request.method == "POST", timeout=60_000) as answer:
            before_send()
            await button.click(no_wait_after=True, timeout=30_000)
        return await _created(await answer.value, me)
    finally:
        await page.close()


async def _opened(page, composer, timeout):
    deadline = time.monotonic() + timeout
    while not await composer.count():
        if error := blocked(page.url):
            raise error
        if time.monotonic() > deadline:
            raise InboxError("PAGE_CHANGED", "X's composer did not open.", 3)
        await asyncio.sleep(0.25)


async def _ready(page, button, attached, post):
    """X enables Post when it holds the files and the text is not too long."""
    deadline = time.monotonic() + (60 + sum(path.stat().st_size for path in post.media) / SLOWEST if post.media else 10)
    while time.monotonic() < deadline:
        if await attached.count() >= len(post.media) and await button.is_enabled():
            return
        if post.media and await page.locator(TOAST).count():
            said = " ".join((await page.locator(TOAST).first.inner_text()).split())[:200]
            raise InboxError("MEDIA_REFUSED", f"X did not take the file: {said}", 3)
        await asyncio.sleep(0.5)
    if post.media and await attached.count() < len(post.media):
        raise InboxError("UPLOAD_FAILED", "The files did not arrive at X in time.", 3)
    raise InboxError("NOT_ACCEPTED", "X did not enable the Post button; the text may be too long for this account.", 3)


async def _created(answer, me) -> str:
    if 400 <= answer.status < 500:
        raise Refused("POST_REFUSED", f"X did not take the post (HTTP {answer.status}).")
    payload = await answer.json()
    posts = [post for post in parse_tweets(payload) if post["author"]["id"] == me]
    if posts:
        return posts[0]["url"]
    said = next((e["message"] for e in payload.get("errors") or [] if isinstance(e, dict) and isinstance(e.get("message"), str)), None)
    if said:
        raise Refused("POST_REFUSED", f"X did not take the post: {said[:200]}")
    raise InboxError("POST_UNCONFIRMED", "X did not show the new post; look at the profile before another request.", 4)
