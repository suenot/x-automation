import argparse
import asyncio
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys

from .errors import PublishError
from .commands import is_write, run as run_new
from .service import accept_ui, login, publish, reconcile, verify_public_post
from .state import State, account_name, request_id, result


NEW_COMMANDS = {"feed", "search", "thread", "dm", "reply", "post-text", "capabilities", "backend", "api-credentials"}


class VersionRequested(Exception):
    pass


class HelpRequested(Exception):
    def __init__(self, text):
        self.text = text


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise PublishError("INVALID_ARGUMENTS", message)

    def print_help(self, file=None):
        raise HelpRequested(self.format_help())


def timeout_seconds(value):
    try:
        number = int(value)
        if number < 1:
            raise ValueError()
        return number
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be a positive number of seconds") from exc


def parser():
    root = Parser(prog="x-publish", description="Publish video, read the feed, search, threads and direct messages, and reply or send, through persistent Camoufox or the X API.")
    root.add_argument("--version", action="store_true")
    commands = root.add_subparsers(dest="command", required=True)
    common = Parser(add_help=False)
    common.add_argument("--state-dir", type=Path, default=Path(os.environ.get("X_PUBLISH_STATE_DIR", Path(".local"))))
    common.add_argument("--account", required=True)
    runtime = Parser(add_help=False)
    runtime.add_argument("--timeout-seconds", type=timeout_seconds, default=1800)
    runtime.add_argument("--headless", action="store_true")
    log = commands.add_parser("login", parents=[common])
    log.add_argument("--timeout-seconds", type=timeout_seconds, default=1800)
    log.add_argument("--handle", help="Expected X username; required when importing Firefox.")
    log.add_argument("--import-firefox", type=Path)
    log.add_argument("--headless", action="store_true")
    pub = commands.add_parser("publish", parents=[common, runtime])
    pub.add_argument("--request-id", required=True)
    pub.add_argument("--video", required=True)
    pub.add_argument("--visibility", required=True, choices=["public"])
    captions = pub.add_mutually_exclusive_group()
    captions.add_argument("--caption-file")
    captions.add_argument("--metadata-file")
    accept = commands.add_parser("accept-ui", parents=[common])
    accept.add_argument("--timeout-seconds", type=timeout_seconds, default=1800)
    accept.add_argument("--headless", action="store_true")
    accept.add_argument("--video", required=True)
    accept.add_argument("--visibility", required=True, choices=["public"])
    acceptance_caption = accept.add_mutually_exclusive_group()
    acceptance_caption.add_argument("--caption-file")
    acceptance_caption.add_argument("--metadata-file")
    status = commands.add_parser("status", parents=[common])
    status.add_argument("--request-id", required=True)
    rec = commands.add_parser("reconcile", parents=[common, runtime])
    rec.add_argument("--request-id", required=True)
    rec.add_argument("--post-url")
    rec.add_argument("--confirm-request-video", action="store_true")
    guest = commands.add_parser("verify-public", parents=[common, runtime])
    guest.add_argument("--request-id", required=True)
    net = Parser(add_help=False)
    net.add_argument("--backend", choices=["browser", "api"], help="Override the account's backend for this call.")
    net.add_argument("--timeout-seconds", type=timeout_seconds, default=600)
    net.add_argument("--headed", action="store_true", help="Show the browser window (default is headless).")
    paging = Parser(add_help=False)
    paging.add_argument("--limit", type=int, help="Items to return, 1-100 (default 20).")
    paging.add_argument("--cursor", help="Next-page token from a previous call (api backend).")
    message = Parser(add_help=False)
    message.add_argument("--request-id", required=True)
    message.add_argument("--dry-run", action="store_true", help="Check everything up to the send and stop.")
    body = message.add_mutually_exclusive_group(required=True)
    body.add_argument("--text-file")
    body.add_argument("--text")
    feed = commands.add_parser("feed", parents=[common, net, paging])
    feed.add_argument("--following", action="store_true", help="Following timeline instead of For you.")
    find = commands.add_parser("search", parents=[common, net, paging])
    find.add_argument("--query", required=True)
    find.add_argument("--latest", action="store_true")
    thread = commands.add_parser("thread", parents=[common, net, paging])
    thread.add_argument("--post", required=True, help="Post URL or numeric id.")
    dm = commands.add_parser("dm")
    dm_actions = dm.add_subparsers(dest="action", required=True)
    dm_actions.add_parser("list", parents=[common, net, paging])
    dm_read = dm_actions.add_parser("read", parents=[common, net, paging])
    dm_read.add_argument("--conversation", required=True)
    dm_send = dm_actions.add_parser("send", parents=[common, net, message])
    dm_send.add_argument("--to", required=True, help="Username or numeric user id.")
    reply = commands.add_parser("reply", parents=[common, net, message])
    reply.add_argument("--post", required=True, help="Post URL or numeric id.")
    commands.add_parser("post-text", parents=[common, net, message])
    commands.add_parser("capabilities", parents=[common, net])
    backend = commands.add_parser("backend")
    backend_actions = backend.add_subparsers(dest="action", required=True)
    backend_actions.add_parser("get", parents=[common])
    backend_set = backend_actions.add_parser("set", parents=[common])
    backend_set.add_argument("name", choices=["browser", "api"])
    creds = commands.add_parser("api-credentials", parents=[common])
    creds.add_argument("--handle", help="X username; binds the account when it is not bound yet (API-only use).")
    accounts = commands.add_parser("accounts")
    actions = accounts.add_subparsers(dest="action", required=True)
    listing = actions.add_parser("list")
    listing.add_argument("--state-dir", type=Path, default=common.get_default("state_dir"))
    return root


def failure(args, error, raw):
    payload = {"platform": "x", "status": "failed", "error": error.json()}
    command = args.command if args else (raw[0] if raw else None)
    if command in {"publish", "status", "reconcile", "verify-public", "reply", "post-text"} or (command == "dm" and getattr(args, "action", None) == "send"):
        payload.update({"account": getattr(args, "account", None), "request_id": getattr(args, "request_id", None), "post_url": None})
    elif command in {"login", "accept-ui", "feed", "search", "thread", "dm", "capabilities", "backend", "api-credentials"}:
        payload["account"] = getattr(args, "account", None)
    return payload


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    args, state = None, None
    try:
        # Includes library diagnostics. Only the final JSON line writes to stdout.
        with redirect_stdout(sys.stderr):
            if raw == ["--version"]:
                raise VersionRequested()
            args = parser().parse_args(raw)
            if hasattr(args, "account"):
                account_name(args.account)
            if hasattr(args, "request_id"):
                request_id(args.request_id)
            old_umask = os.umask(0o077)
            try:
                state = State(args.state_dir.expanduser().absolute())
                if args.command == "accounts":
                    payload, code = {"platform": "x", "status": "ok", "accounts": state.accounts(), "error": None}, 0
                elif args.command == "status":
                    row = state.get(args.account, args.request_id)
                    if row is None:
                        raise PublishError("REQUEST_NOT_FOUND", "No journal entry for this account and request ID.")
                    # Read-only status reports a crashed boundary as uncertain without writing.
                    if row["status"] == "submitting":
                        row["status"] = "uncertain"
                        row["error"] = json.dumps({"code": "INTERRUPTED_SUBMISSION", "message": "Submission was interrupted; inspect this post manually."})
                    payload, code = result(row), 0
                elif args.command in NEW_COMMANDS:
                    payload, code = asyncio.run(run_new(state, args))
                else:
                    handler = {"login": login, "publish": publish, "reconcile": reconcile, "accept-ui": accept_ui, "verify-public": verify_public_post}[args.command]
                    payload, code = asyncio.run(handler(state, args))
            finally:
                os.umask(old_umask)
    except VersionRequested:
        from importlib.metadata import version
        payload, code = {"platform": "x", "status": "ok", "version": version("x-automation"), "error": None}, 0
    except HelpRequested as exc:
        payload, code = {"platform": "x", "status": "ok", "help": exc.text, "error": None}, 0
    except PublishError as exc:
        payload, code = failure(args, exc, raw), exc.exit_code
    except KeyboardInterrupt:
        error = PublishError("INTERRUPTED", "Command interrupted; read status before trying to publish again.", 3)
        payload, code = failure(args, error, raw), 3
        if args and state and (args.command == "publish" or is_write(args)):
            try:
                row = state.get(args.account, args.request_id)
                if row and row["status"] in {"submitting", "uncertain"}:
                    payload, code = result(state.recover(row)), 4
            except Exception:
                payload, code = failure(args, PublishError("INTERRUPTED_UNCERTAIN", "Interrupted with unavailable journal; inspect this request manually.", 4), raw), 4
                payload["status"] = "uncertain"
    except Exception:
        payload, code = failure(args, PublishError("TECHNICAL_FAILURE", "Local state or browser operation failed.", 3), raw), 3
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
