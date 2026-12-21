"""The contract both backends implement."""

from ..errors import PublishError


def unsupported(what: str, backend: str) -> PublishError:
    return PublishError("BACKEND_UNSUPPORTED", f"The {backend} backend does not support {what}.")


class Backend:
    name = "base"

    async def feed(self, *, following: bool, limit: int, cursor: str | None):
        raise unsupported("feed", self.name)

    async def search(self, *, query: str, mode: str, limit: int, cursor: str | None):
        raise unsupported("search", self.name)

    async def thread(self, *, post: str, limit: int, cursor: str | None):
        raise unsupported("thread", self.name)

    async def dm_list(self, *, limit: int):
        raise unsupported("dm list", self.name)

    async def dm_read(self, *, conversation: str, limit: int, cursor: str | None):
        raise unsupported("dm read", self.name)

    async def reply(self, *, post: str, text: str, before_send, dry_run: bool) -> dict:
        raise unsupported("reply", self.name)

    async def dm_send(self, *, to: tuple, text: str, before_send, dry_run: bool) -> dict:
        raise unsupported("dm send", self.name)

    async def post_text(self, *, text: str, before_send, dry_run: bool) -> dict:
        raise unsupported("post-text", self.name)

    def capabilities(self) -> dict:
        raise unsupported("capabilities", self.name)
