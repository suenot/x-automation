"""Library entry point: the same commands the CLI exposes, backend chosen by the user."""

from .backends import make_backend
from .errors import PublishError
from .models import SCHEMA, limit_value, post_id, recipient
from .state import State
from .writes import write


class XClient:
    def __init__(self, state: State, account: str, backend: str | None = None, headless: bool = True, backend_factory=make_backend):
        self.state, self.account = state, account
        row = state.account(account)
        self.backend_name = backend or row["backend"]
        self._factory, self._headless, self._backend = backend_factory, headless, None

    @property
    def backend(self):
        if self._backend is None:
            self._backend = self._factory(self.backend_name, self.state, self.account, self._headless)
        return self._backend

    def _read(self, page) -> dict:
        return {"platform": "x", "schema": SCHEMA, "account": self.account, "backend": self.backend_name, "status": "ok",
                "items": page.items, "cursor": page.cursor, "usage": {"api_calls": page.api_calls}, "error": None}

    async def feed(self, following: bool = False, limit: int | None = None, cursor: str | None = None) -> dict:
        return self._read(await self.backend.feed(following=following, limit=limit_value(limit), cursor=cursor))

    async def search(self, query: str, mode: str = "top", limit: int | None = None, cursor: str | None = None) -> dict:
        if not (query or "").strip():
            raise PublishError("INVALID_ARGUMENTS", "Search query must be nonempty.")
        if mode not in {"top", "latest"}:
            raise PublishError("INVALID_ARGUMENTS", "Search mode must be top or latest.")
        return self._read(await self.backend.search(query=query.strip(), mode=mode, limit=limit_value(limit), cursor=cursor))

    async def thread(self, post: str, limit: int | None = None, cursor: str | None = None) -> dict:
        return self._read(await self.backend.thread(post=post_id(post), limit=limit_value(limit), cursor=cursor))

    async def dm_list(self, limit: int | None = None) -> dict:
        return self._read(await self.backend.dm_list(limit=limit_value(limit)))

    async def dm_read(self, conversation: str, limit: int | None = None, cursor: str | None = None) -> dict:
        if not (conversation or "").strip():
            raise PublishError("INVALID_ARGUMENTS", "Conversation id must be nonempty.")
        return self._read(await self.backend.dm_read(conversation=conversation.strip(), limit=limit_value(limit), cursor=cursor))

    async def reply(self, request_id: str, post: str, text: str, dry_run: bool = False):
        return await write(self.state, self.account, request_id, "reply", {"post": post_id(post)}, text, self.backend, self.backend_name, dry_run)

    async def dm_send(self, request_id: str, to: str, text: str, dry_run: bool = False):
        return await write(self.state, self.account, request_id, "dm", {"to": list(recipient(to))}, text, self.backend, self.backend_name, dry_run)

    async def post_text(self, request_id: str, text: str, dry_run: bool = False):
        return await write(self.state, self.account, request_id, "text", {}, text, self.backend, self.backend_name, dry_run)

    def capabilities(self) -> dict:
        return {"platform": "x", "schema": SCHEMA, "account": self.account, "backend": self.backend_name,
                "status": "ok", "capabilities": self.backend.capabilities(), "error": None}
