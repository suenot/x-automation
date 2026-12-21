"""Shared shapes for the read and write commands (output schema 1)."""

from dataclasses import dataclass, field
import re

from .errors import PublishError

SCHEMA = 1
DEFAULT_LIMIT = 20
MAX_LIMIT = 100
_POST_URL = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(?:[A-Za-z0-9_]{1,15}|i(?:/web)?)/status/(\d{1,25})(?:[/?#].*)?")


@dataclass
class Page:
    items: list = field(default_factory=list)
    cursor: str | None = None
    api_calls: int = 0


def limit_value(value) -> int:
    number = DEFAULT_LIMIT if value is None else value
    if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= MAX_LIMIT:
        raise PublishError("INVALID_ARGUMENTS", f"--limit must be a whole number from 1 to {MAX_LIMIT}.")
    return number


def post_id(value: str) -> str:
    """Accept a post URL or a bare numeric id."""
    text = (value or "").strip()
    if re.fullmatch(r"\d{1,25}", text):
        return text
    match = _POST_URL.fullmatch(text)
    if not match:
        raise PublishError("INVALID_POST", "Post must be an x.com status URL or a numeric post id.")
    return match.group(1)


def post_url(handle: str | None, identifier: str) -> str:
    return f"https://x.com/{handle}/status/{identifier}" if handle else f"https://x.com/i/status/{identifier}"


def handle_value(value: str) -> str:
    text = (value or "").strip().removeprefix("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", text):
        raise PublishError("INVALID_HANDLE", "X username must contain 1-15 ASCII letters, digits or _.")
    return text


def recipient(value: str) -> tuple[str, str]:
    """A DM recipient is a numeric user id or a handle: returns (kind, value)."""
    text = (value or "").strip()
    if re.fullmatch(r"\d{1,25}", text):
        return "id", text
    return "handle", handle_value(text)


def text_value(text: str, limit: int = 280) -> str:
    if not isinstance(text, str) or not text.strip():
        raise PublishError("INVALID_TEXT", "Text must be nonempty.")
    if len(text) > 25000:
        raise PublishError("INVALID_TEXT", "Text is too long.")
    return text
