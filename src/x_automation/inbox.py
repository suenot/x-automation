"""Direct messages of one signed-in account, through X's own chat page.

The client reads the conversations and messages the page has decrypted, and sends through the page's composer with one
click on Send. X marks a conversation as read when it is opened, so new messages are taken from the list alone.
"""

import asyncio
from datetime import datetime, timezone
from functools import partial
import json
import re
import time
from urllib.parse import unquote, urlparse

from inbox_automation import Client, InboxError, Network, before_time, page_size
from inbox_automation.browser import one
from inbox_automation.cli import main as run
from inbox_automation.client import PAGE
from playwright.async_api import Error as BrowserError

from . import human
from . import inbox_page as page_

ORIGIN = "https://x.com"
CHAT = ORIGIN + "/i/chat"
SIGNED_OUT = re.compile(r"^/(login|logout|i/flow/|i/jf/|$)")
CHALLENGE = re.compile(r"^/account/")
PIN = re.compile(r"^/i/chat/pin(/|$)")
CONVERSATION_ID = re.compile(r"\d{1,20}-\d{1,20}|g\d{1,20}")
X_EPOCH = 1288834974657
KINDS = {"Image": "image", "Gif": "gif", "GifAsVideo": "gif", "Video": "video", "Audio": "audio", "File": "file", "": "shared",
         "PHOTOS": "image", "GIFS": "gif", "VIDEOS": "video"}
READING = 90   # seconds one page of older messages may take


def blocked(url: str) -> InboxError | None:
    path = urlparse(url).path or "/"
    if PIN.search(path):
        return InboxError("CHALLENGE", "X asks for the chat PIN; run login again and enter it in the window.")
    if CHALLENGE.search(path):
        return InboxError("CHALLENGE", "X asks for a verification; run login again and pass it in the window.")
    if SIGNED_OUT.search(path):
        return InboxError("SIGNED_OUT", "X ended this session; run login again.")
    return None


def conversation_id(value: str) -> str:
    if not isinstance(value, str) or not CONVERSATION_ID.fullmatch(value):
        raise InboxError("INVALID_CONVERSATION", "Take the conversation id from the conversations list.")
    return value


def iso(milliseconds: int) -> str | None:
    if milliseconds <= 0:
        return None
    return datetime.fromtimestamp(milliseconds / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sent_at(raw: dict, otherwise: int) -> int:
    """X's sequence number holds the time it accepted a message. The list and the conversation agree on it, unlike on other times."""
    number = raw["number"]
    return (int(number) >> 22) + X_EPOCH if number.isdigit() and int(number) >> 22 else otherwise


def person(raw: dict) -> dict:
    return {"id": raw["id"], "handle": raw["handle"], "name": raw["name"] or raw["handle"] or "X"}


def conversation(raw: dict, me: str) -> dict:
    others = [person(p) for p in raw["others"]]
    last, moment = raw["last"], raw["time"]
    message = None
    if last:
        moment = sent_at(last, raw["time"])
        kinds = ([{"kind": "forwarded", "name": None}] if last["forwarded"] else []) + ([{"kind": KINDS.get(last["kind"], "other"), "name": None}] if last["kind"] else [])
        message = {"id": f"{moment}.{last['id']}", "sender": person(last["sender"]), "outgoing": last["sender"]["id"] == me, "text": last["text"],
                   "subject": None, "created_at": iso(moment), "edited": False, "deleted": False, "attachments": kinds}
    return {"id": raw["id"].replace(":", "-"), "title": raw["title"] or ", ".join(p["name"] for p in others) or "X", "group": raw["group"],
            "participants": others, "unread": raw["unread"], "can_reply": not raw["closed"], "folder": "inbox",
            "updated_at": iso(raw["time"] or moment), "last_message": message}


def message(raw: dict, me: str) -> dict:
    moment, forwarded = sent_at(raw, raw["time"]), raw["forwarded"]
    attachments = [{"kind": KINDS.get(a["type"], "other"), "name": a["name"] or None} for a in raw["attachments"]]
    if forwarded:
        attachments.insert(0, {"kind": "forwarded", "name": None})
    if raw["unreadable"]:
        attachments.append({"kind": "other", "name": "X could not decrypt this message"})
    return {"id": f"{moment}.{raw['id']}", "sender": person(raw["sender"]), "outgoing": raw["sender"]["id"] == me if raw["sender"]["id"] else raw["mine"],
            "text": raw["text"] or (forwarded or {}).get("text", ""), "subject": None, "created_at": iso(moment),
            "edited": raw["edited"], "deleted": False, "attachments": attachments}


def older_than(found: list[dict], before: str | None) -> list[dict]:
    """Newest first, and only what comes after the cursor's place. X can accept two messages in one millisecond."""
    moment = before_time(before)
    ordered = sorted(found, key=lambda m: (int(m["id"].split(".", 1)[0]), m["id"]), reverse=True)
    place = next((i for i, m in enumerate(ordered) if m["id"] == before), None)
    return ordered[place + 1:] if place is not None else [m for m in ordered if int(m["id"].split(".", 1)[0]) < moment]


def same_text(a: str, b: str) -> bool:
    return a.split() == b.split()


class X(Client):
    reading_marks_read = True

    def __init__(self, context, timeout=45):
        self.context, self.timeout = context, timeout
        self.page, self.me, self.handle, self.name = None, None, "", ""

    async def open(self):
        """Open the chat list and learn who is signed in."""
        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        await self._goto(CHAT)
        await self._ready()
        cookie = next((c["value"] for c in await self.context.cookies(ORIGIN) if c["name"] == "twid"), "")
        owner = re.search(r"u=(\d+)", unquote(cookie))
        if not owner:
            raise InboxError("SIGNED_OUT", "X ended this session; run login again.")
        self.me = owner.group(1)
        named = next((r["me"] for r in await self._rows() if r["me"] and r["me"]["id"] == self.me), None)
        if named:
            self.handle, self.name = named["handle"], named["name"]
        else:  # an empty inbox names nobody
            self.handle = await self.page.evaluate(page_.OWNER) or self.me
            self.name = self.handle
        return self

    async def shown(self) -> str:
        """Ids and counters, not the visible text: the list rewrites "2m" to "3m" with no news."""
        error = blocked(self.page.url)
        if error:
            raise error
        await self._ready()  # a conversation left open would mark its new messages as read
        return json.dumps([[r["id"], r["last"] and r["last"]["id"], r["unread"]] for r in await self._rows()])

    async def conversations(self, limit=PAGE) -> list[dict]:
        limit, found = page_size(limit), {}
        await self._ready()
        try:
            while True:
                for raw in await self._rows():
                    found[raw["id"]] = raw
                if len(found) >= limit or not await self._more(page_.LIST_AREA, page_.ROW, 1):
                    break
        finally:
            await self.page.evaluate(page_.TO_TOP, page_.LIST_AREA)  # where new messages appear
        return sorted((conversation(raw, self.me) for raw in found.values()), key=lambda c: c["updated_at"] or "", reverse=True)[:limit]

    async def messages(self, conversation: str, limit=PAGE, before: str | None = None) -> list[dict]:
        """Newest first."""
        size, found, deadline = page_size(limit), {}, time.monotonic() + READING
        before_time(before)
        try:
            await self._enter(conversation)
            await self._settled()
            while True:
                for raw in await self._messages():
                    found[raw["id"]] = message(raw, self.me)
                page = older_than(list(found.values()), before)
                if len(page) >= size or time.monotonic() > deadline or not await self._more(page_.MESSAGE_AREA, page_.MESSAGE, -1):
                    return page[:size]
        finally:
            await self._leave()

    async def send(self, conversation: str, text: str, before_send) -> dict | None:
        """Enter the text and click Send once. Without before_send everything but the click is checked."""
        try:
            await self._enter(conversation)
            return await self._send(conversation, text, before_send)
        finally:
            await self._leave()

    async def _send(self, conversation, text, before_send):
        field = self.page.locator(page_.FIELD)
        if not await field.count():
            why = "Accept this message request on X first." if await self._present(page_.REQUEST) else "This conversation has no message field."
            raise InboxError("CANNOT_REPLY", why, 3)
        await one(field, "the message field")
        await self._settled()
        if (await field.input_value()).strip():
            raise InboxError("DRAFT_PRESENT", "This conversation holds an unsent draft; send or delete it on X first.", 3)
        try:
            await human.enter_message(self.page, field, text)
            if await field.input_value() != text:
                raise InboxError("TEXT_MISMATCH", "The message field does not hold the requested text.", 3)
            button = await self._send_button()
            self._same(conversation)
        except BaseException:
            await self._clear(field)
            raise
        if before_send is None:
            await self._clear(field)
            return None
        known = {raw["id"] for raw in await self._messages()}
        before_send()
        await button.click(timeout=self.timeout * 1000)
        return await self._sent(text, known)

    async def _send_button(self):
        if not await self._wait(page_.SEND, seconds=5):
            raise InboxError("UI_CHANGED", "The Send button did not appear.", 3)
        button = await one(self.page.locator(page_.SEND), "the Send button")
        for _ in range(8):
            if await button.is_enabled():
                return button
            await asyncio.sleep(0.25)
        if await self._present(page_.BYTES_LEFT):
            raise InboxError("TEXT_TOO_LONG", "X does not take a message this long; split it.")
        raise InboxError("UI_CHANGED", "The Send button is not active.", 3)

    async def _sent(self, text, known) -> dict:
        """Wait until the page shows the message as accepted by X."""
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            for raw in await self._messages():
                if raw["mine"] and raw["id"] not in known and same_text(raw["text"], text):
                    if raw["status"] == "failed":
                        raise InboxError("SEND_REJECTED", "X did not accept the message; look at the conversation.", 4)
                    if raw["status"] == "sent":
                        done = message(raw, self.me)
                        return {"id": done["id"], "created_at": done["created_at"]}
            if await self._present(page_.SEND_LIMIT):
                raise InboxError("RATE_LIMITED", "X limits the messages of this account; look at the conversation.", 4)
            await asyncio.sleep(0.3)
        raise TimeoutError

    # The page

    async def _goto(self, url):
        await self.page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)

    async def _present(self, *selectors) -> str | None:
        return await self.page.evaluate(page_.PRESENT, list(selectors))

    async def _wait(self, *selectors, seconds=None) -> str | None:
        """The first selector that appears, or None in time."""
        deadline = time.monotonic() + (seconds or self.timeout)
        while True:
            error = blocked(self.page.url)
            if error:
                raise error
            try:
                found = await self._present(*selectors, page_.FAILED)
            except BrowserError:
                found = None  # the page is on its way to another address
            if found == page_.FAILED:
                raise InboxError("X_ERROR", "X could not load the chats; try again later.", 3)
            if found or time.monotonic() > deadline:
                return found
            await asyncio.sleep(0.25)

    def _at(self) -> str:
        return urlparse(self.page.url).path.rstrip("/")

    async def _ready(self):
        """The list, with no conversation open."""
        if self._at() != "/i/chat":
            await self._goto(CHAT)
        if not await self._wait(page_.LIST, page_.EMPTY):
            raise InboxError("PAGE_CHANGED", "X's chat page did not load its conversations.", 3)
        await self._wait(page_.ROW, page_.EMPTY, seconds=10)  # the list is there before its conversations are decrypted

    def _same(self, conversation):
        if self._at() != f"/i/chat/{conversation}":
            raise InboxError("CONVERSATION_NOT_FOUND", "X opened another conversation.", 3)

    async def _enter(self, conversation):
        name = conversation_id(conversation).replace("-", ":")
        await self._ready()
        row = self.page.locator(f'[data-testid="dm-conversation-item-{name}"]')
        if await row.count() == 1:
            await row.click(timeout=self.timeout * 1000)
        else:
            await self._goto(f"{CHAT}/{conversation}")
        deadline = time.monotonic() + 10
        while self._at() != f"/i/chat/{conversation}" and time.monotonic() < deadline:
            error = blocked(self.page.url)
            if error:
                raise error
            await asyncio.sleep(0.1)
        self._same(conversation)
        if not await self._wait(page_.MESSAGE, page_.FIELD, page_.REQUEST, page_.READ_ONLY):
            raise InboxError("CONVERSATION_NOT_FOUND", "X did not open this conversation.", 3)

    async def _leave(self):
        """An open conversation marks every new message as read. The next look repairs a failure here."""
        try:
            if self._at() != "/i/chat":
                await self.page.go_back(wait_until="domcontentloaded", timeout=10_000)
            await self._ready()
        except Exception:
            pass

    async def _rows(self) -> list[dict]:
        return self._readable(await self.page.evaluate(page_.ROWS, [page_.ROW]))

    async def _messages(self) -> list[dict]:
        return self._readable(await self.page.evaluate(page_.MESSAGES, [page_.MESSAGE]))

    def _readable(self, items):
        if items and not any(items):
            raise InboxError("PAGE_CHANGED", "X changed its chat page; update x-automation.", 3)
        return [item for item in items if item]

    async def _settled(self):
        """Messages arrive decrypted one after another."""
        before, deadline = None, time.monotonic() + 15
        while time.monotonic() < deadline:
            now, loading = await self.page.evaluate(page_.RENDERED, [page_.MESSAGE, page_.LOADING])
            if now == before and not loading:
                return
            before = now
            await asyncio.sleep(0.4)

    async def _more(self, area, items, direction) -> bool:
        """Scroll one screen on. False when the list has come to its end."""
        before, _ = await self.page.evaluate(page_.RENDERED, [items, page_.LOADING])
        moved = await self.page.evaluate(page_.SCROLL, [area, direction])
        started = time.monotonic()
        while True:
            await asyncio.sleep(0.25)
            now, loading = await self.page.evaluate(page_.RENDERED, [items, page_.LOADING])
            if now != before:
                return True
            waited = time.monotonic() - started
            if waited > (10 if loading else 0.5 if moved else 2):
                return moved

    async def _clear(self, field):
        try:
            await field.press("ControlOrMeta+A")
            await field.press("Backspace")
        except Exception:
            pass


async def signed_in(context) -> bool:
    """Signed in and past the chat PIN: without it X shows no messages."""
    if not any(c["name"] == "auth_token" and c["value"] for c in await context.cookies(ORIGIN)):
        return False
    try:
        page = context.pages[0] if context.pages else await context.new_page()
        path = urlparse(page.url).path if page.url.startswith(ORIGIN) else ""
        if not path.startswith(("/i/chat", "/account/")):
            await page.goto(CHAT, wait_until="domcontentloaded", timeout=45_000)
            await page.wait_for_timeout(5000)  # the page decides by itself whether it asks for the PIN
        return blocked(page.url) is None and bool(await page.evaluate(page_.PRESENT, [page_.LIST, page_.EMPTY]))
    except BrowserError:
        return False


NETWORK = Network(id="x", title="X", login_url=CHAT, signed_in=signed_in, client=X, port=8797)
main = partial(run, NETWORK)
