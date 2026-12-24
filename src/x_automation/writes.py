"""Journaled writes: reply, direct message and text post. Same one-send guarantee as publish."""

import hashlib
import json
import os

from .errors import PublishError
from .models import SCHEMA, text_value
from .state import State, canonical

KINDS = {"reply", "dm", "text"}


def daily_budget() -> int:
    try:
        return max(0, int(os.environ.get("X_PUBLISH_DAILY_WRITES", "30")))
    except ValueError:
        return 30


def output(row: dict, backend_name: str) -> dict:
    result = json.loads(row["result"]) if row["result"] else None
    return {"platform": "x", "schema": SCHEMA, "account": row["account"], "request_id": row["request_id"], "kind": row["kind"],
            "backend": (result or {}).get("backend", backend_name), "status": row["status"], "post_url": row["post_url"],
            "result": result, "error": json.loads(row["error"]) if row["error"] else None}


async def _dispatch(backend, kind, target, text, before_send, dry_run):
    if kind == "reply":
        return await backend.reply(post=target["post"], text=text, before_send=before_send, dry_run=dry_run)
    if kind == "dm":
        return await backend.dm_send(to=tuple(target["to"]), text=text, before_send=before_send, dry_run=dry_run)
    return await backend.post_text(text=text, before_send=before_send, dry_run=dry_run)


async def write(state: State, account: str, request: str, kind: str, target: dict, text: str, backend, backend_name: str,
                dry_run: bool = False):
    """Returns (payload, exit code). A send is never repeated once its boundary is crossed."""
    if kind not in KINDS:
        raise PublishError("INVALID_ARGUMENTS", "Unknown write kind.")
    text = text_value(text)
    state.account(account)
    arguments = {"kind": kind, "text": text, **target}
    fingerprint = hashlib.sha256(canonical(arguments).encode()).hexdigest()
    if dry_run:
        async def never():
            raise AssertionError("dry run reached the send boundary")
        checked = await _dispatch(backend, kind, target, text, never, True)
        return {"platform": "x", "schema": SCHEMA, "account": account, "request_id": request, "kind": kind, "backend": backend_name,
                "status": "dry_run", "post_url": None, "result": checked, "error": None}, 0
    with state.lock(account, "journal.lock"):
        row = state.get(account, request)
        if row:
            if row["arguments"] != canonical(arguments) or row["kind"] != kind:
                raise PublishError("REQUEST_CONFLICT", "Request ID was already used with different arguments.")
            row = state.recover(row)
            if row["status"] in {"published", "uncertain"}:
                return output(row, backend_name), 0 if row["status"] == "published" else 4
        if state.write_count(account) >= daily_budget():
            raise PublishError("DAILY_BUDGET", "The daily write budget for this account is used up; try again later.", 3)
        state.start(account, request, arguments, fingerprint, arguments, kind)
        submitted = False

        async def before_send():
            nonlocal submitted
            # The journal commits synchronously before the one irreversible action.
            state.finish(account, request, "submitting")
            submitted = True
        try:
            sent = await _dispatch(backend, kind, target, text, before_send, False)
            state.finish(account, request, "published", post_url=sent.get("url"), result={**sent, "backend": backend_name})
        except Exception as exc:
            try:
                row = state.get(account, request)
            except Exception:
                row = None
            if row and row["status"] == "published":
                return output(row, backend_name), 0
            error = exc if isinstance(exc, PublishError) else PublishError(
                "SUBMISSION_UNCERTAIN" if submitted else "TECHNICAL_FAILURE",
                "The send failed or timed out; inspect the account before another request." if submitted else "The send failed before anything was sent.",
                4 if submitted else 3)
            status = "uncertain" if submitted else "failed"
            try:
                state.finish(account, request, status, error.json())
                return output(state.get(account, request), backend_name), 4 if submitted else error.exit_code
            except Exception:
                return {"platform": "x", "schema": SCHEMA, "account": account, "request_id": request, "kind": kind, "backend": backend_name,
                        "status": status, "post_url": None, "result": None,
                        "error": {"code": "JOURNAL_FAILURE", "message": "Could not persist the result; inspect the journal and this request manually."}}, 4 if submitted else 3
        return output(state.get(account, request), backend_name), 0
