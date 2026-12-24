"""What X's addresses say about the session: the same for messages and posts."""

import re
from urllib.parse import unquote, urlparse

from inbox_automation import InboxError

ORIGIN = "https://x.com"
SIGNED_OUT = re.compile(r"^/(login|logout|i/flow/|i/jf/|$)")
CHALLENGE = re.compile(r"^/account/")
PIN = re.compile(r"^/i/chat/pin(/|$)")


def blocked(url: str) -> InboxError | None:
    path = urlparse(url).path or "/"
    if PIN.search(path):
        return InboxError("CHALLENGE", "X asks for the chat PIN; run login again and enter it in the window.")
    if CHALLENGE.search(path):
        return InboxError("CHALLENGE", "X asks for a verification; run login again and pass it in the window.")
    if SIGNED_OUT.search(path):
        return InboxError("SIGNED_OUT", "X ended this session; run login again.")
    return None


async def owner(context) -> str:
    """The id of the account this browser is signed in to."""
    cookie = next((c["value"] for c in await context.cookies(ORIGIN) if c["name"] == "twid"), "")
    found = re.search(r"u=(\d+)", unquote(cookie))
    if not found:
        raise InboxError("SIGNED_OUT", "X ended this session; run login again.")
    return found.group(1)
