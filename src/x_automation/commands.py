"""Handlers for the read and write commands; thin glue between the CLI and XClient."""

import asyncio
import json
import sys
from pathlib import Path

from .client import XClient
from .errors import PublishError
from .state import API_KEYS, State
from .writes import output

READS = {"feed", "search", "thread", "capabilities"}
WRITES = {"reply", "post-text"}


def is_write(args) -> bool:
    return args.command in WRITES or (args.command == "dm" and args.action == "send")


def text_of(args) -> str:
    if args.text_file:
        try:
            text = Path(args.text_file).expanduser().read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise PublishError("INVALID_TEXT", "Cannot read the text file as UTF-8.") from None
    else:
        text = args.text
    return text.rstrip("\n")


def stdin_json() -> dict:
    try:
        data = json.loads(sys.stdin.read())
    except ValueError:
        raise PublishError("API_CREDENTIALS_INVALID", "Standard input must hold one JSON object.") from None
    if not isinstance(data, dict):
        raise PublishError("API_CREDENTIALS_INVALID", "Standard input must hold one JSON object.")
    return data


def set_credentials(state: State, args):
    data = stdin_json()
    try:
        state.account(args.account)
    except PublishError:
        if not args.handle:
            raise PublishError("UNKNOWN_ACCOUNT", "Account is not bound; pass --handle to bind it for API use.") from None
        from .models import handle_value
        state.bind(args.account, handle_value(args.handle).lower(), "")
    state.save_api_credentials(args.account, data)
    return {"platform": "x", "status": "ok", "account": args.account, "keys": list(API_KEYS), "error": None}, 0


async def run(state: State, args, client_factory=None):
    if args.command == "api-credentials":
        return set_credentials(state, args)
    if args.command == "backend":
        if args.action == "set":
            state.set_backend(args.account, args.name)
        return {"platform": "x", "status": "ok", "account": args.account, "backend": state.backend(args.account), "error": None}, 0
    client = (client_factory or XClient)(state, args.account, args.backend, headless=not args.headed)
    try:
        async with asyncio.timeout(args.timeout_seconds):
            return await dispatch(client, args)
    except TimeoutError:
        if is_write(args):
            row = state.get(args.account, args.request_id)
            if row and row["status"] in {"submitting", "uncertain"}:
                return output(state.recover(row), client.backend_name), 4
        raise PublishError("TIMEOUT", "The command ran out of time.", 3) from None


async def dispatch(client: XClient, args):
    command = args.command
    if command == "capabilities":
        return client.capabilities(), 0
    if command == "feed":
        return await client.feed(args.following, args.limit, args.cursor), 0
    if command == "search":
        return await client.search(args.query, "latest" if args.latest else "top", args.limit, args.cursor), 0
    if command == "thread":
        return await client.thread(args.post, args.limit, args.cursor), 0
    if command == "dm":
        if args.action == "list":
            return await client.dm_list(args.limit), 0
        if args.action == "read":
            return await client.dm_read(args.conversation, args.limit, args.cursor), 0
        return await client.dm_send(args.request_id, args.to, text_of(args), args.dry_run)
    if command == "reply":
        return await client.reply(args.request_id, args.post, text_of(args), args.dry_run)
    return await client.post_text(args.request_id, text_of(args), args.dry_run)
