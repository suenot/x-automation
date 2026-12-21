# x-automation read and write backends: implementation plan

> For agentic workers: execute task by task (superpowers:executing-plans). Steps use checkboxes.

**Goal:** x-automation 0.2.0: feed, search, thread, comments, DMs and text posts through a user-selectable `browser` or `api` backend.

**Architecture:** one `Backend` interface, two implementations, an `XClient` that resolves the backend, a journaled write flow shared by every write, a thin CLI on top.

**Tech Stack:** Python 3.12, Camoufox and Playwright (existing), stdlib HTTP and HMAC for the API backend, pytest with pytest-asyncio.

**Spec:** docs/superpowers/specs/2026-12-21-read-write-backends-design.md

## Global Constraints

- Camoufox only, headless by default. Secrets in the state directory with mode 0600, never in argv, logs or output.
- Reads write nothing to the journal. Writes follow the publish pattern: one request id, one journal row, `submitting` committed before the irreversible action, no retry after it.
- Limits: at most 100 items per call (default 20); daily write budget 30 per account (env `X_PUBLISH_DAILY_WRITES`); minimum 10 s between browser commands on one account (env `X_PUBLISH_MIN_INTERVAL`).
- Output is one JSON line, `schema: 1`; a field a backend cannot provide is `null`.

## Review Focus

- Same request id with other text: `REQUEST_CONFLICT`, no second send.
- Send boundary crossed then the call fails: `uncertain`, exit 4, no retry on the next call.
- `--dry-run` never calls `before_send`, never writes the journal, never counts against the budget.
- Budget exhausted: `DAILY_BUDGET` before any browser or HTTP work.
- A response that lacks required fields raises `UI_CHANGED`, never partial items.
- API credentials missing or malformed: `API_CREDENTIALS_MISSING`; no secret in any error text.

## Task 1: state migration, budget, pacing, backend setting

**Files:** modify `src/x_automation/state.py`; test `tests/test_state_ext.py`.

**Produces:** `State.backend(account) -> str`; `State.set_backend(account, name)`; `State.write_count(account, since_seconds=86400) -> int`; `State.start(..., kind="video")`; `State.finish(..., result=None)`; `State.api_credentials(account) -> dict` and `State.save_api_credentials(account, dict)` (file `accounts/<alias>/api.json`, 0600); `State.pace(account, minimum: float)` (async-free helper returning seconds to wait and stamping the account).

- [ ] Tests: old database migrates without losing rows; `write_count` counts only non-video rows in `submitting|published|uncertain` updated in the window; credentials file mode is 0600; `set_backend` rejects names other than `browser`, `api`.
- [ ] Implement additive, idempotent `ALTER TABLE` migrations (`accounts.backend` default `browser`; `requests.kind` default `video`; `requests.result` nullable).
- [ ] Run `uv run pytest -q`; commit.

## Task 2: models, Backend interface, XClient

**Files:** create `src/x_automation/models.py`, `backends/__init__.py`, `backends/base.py`, `client.py`; test `tests/test_client.py`.

**Produces:** `Page(items: list, cursor: str|None, api_calls: int = 0)`; `post_id(value: str) -> str`; `Backend` with async `feed, search, thread, dm_list, dm_read` (return `Page`) and `reply, dm_send, post_text` (take `before_send` and `dry_run`, return a dict), `capabilities() -> dict`; `XClient(state, account, backend=None)` with the same methods plus `backend_name`.

- [ ] Tests: `post_id` accepts `https://x.com/h/status/123`, `https://twitter.com/h/status/123?s=20`, `123`, rejects other text; limit above 100 is rejected with `INVALID_ARGUMENTS`; backend resolution order is argument, account setting, `browser`.
- [ ] Implement; commit.

## Task 3: API backend

**Files:** create `backends/api.py`; test `tests/test_api_backend.py`.

**Produces:** `oauth1_header(method, url, params, creds, nonce=None, timestamp=None) -> str`; `ApiBackend(creds, transport=default_transport)` where `transport(method, url, headers, body) -> (status: int, data: dict)`.

- [ ] Tests: the OAuth 1.0a signature of the published Twitter documentation example equals `hCtSmYh+iHYCEqBWrE7C7hYmtUk=`; each command builds the expected endpoint and query against a recording transport; a 429 and a 403 become `API_ERROR` with status and title only; `api_calls` equals the number of requests; `feed` without `following` raises `BACKEND_UNSUPPORTED`.
- [ ] Implement endpoints listed in the spec; map responses to the schema-1 shapes; commit.

## Task 4: browser backend reads

**Files:** create `backends/browser_parse.py` (pure parsers) and `backends/browser.py` (driver); test `tests/test_browser_parse.py`, `tests/fixtures/`.

**Produces:** `parse_tweets(payload) -> list[dict]`, `parse_cursor(payload) -> str|None`, `parse_dm_inbox(payload)`, `parse_dm_conversation(payload)`; `BrowserBackend(state, account, session_factory=browser_session, headless=True)`.

- [ ] Tests on synthetic fixtures in X's timeline format: tweets found anywhere in the payload, the wrapped visibility result unwrapped, handle and name read from both the old and the new user layout, a missing id or text raises `UI_CHANGED`, duplicates collapse, counts and media mapped.
- [ ] Implement the driver: verify account, listen for the app's own responses, scroll with human pauses until the limit, `--cursor` returns `BACKEND_UNSUPPORTED`; detect the DM passcode and encrypted states.
- [ ] Commit.

## Task 5: journaled writes

**Files:** create `src/x_automation/writes.py`; extend both backends with reply, DM and text-post actions; test `tests/test_writes.py`.

**Produces:** `async def write(state, args, kind, backend) -> (payload: dict, code: int)` for `kind` in `reply|dm|text`.

- [ ] Tests with a fake backend: cached result without a second send; `REQUEST_CONFLICT`; `uncertain` after a failure past `before_send`; `failed` before it; dry-run leaves no row; budget stops at the limit; the `before_send` hook sees status `submitting`.
- [ ] Implement; browser writes use `human.py`, one native click, and read the app's own response for the id; commit.

## Task 6: CLI

**Files:** modify `src/x_automation/cli.py`; test `tests/test_cli_ext.py`.

- [ ] Tests: `feed`, `search`, `thread`, `dm list`, `dm read`, `reply`, `dm send`, `post-text`, `backend get|set`, `api-credentials`, `capabilities` parse; every failure prints one JSON line with the error code; stdout holds only that line.
- [ ] Implement with an injectable backend factory; commit.

## Task 7: docs and release

- [ ] README: commands, backends, selection, limits, risk note, experimental API backend. CHANGELOG `[0.2.0]`; bump `pyproject.toml` and `uv.lock`.
- [ ] PR `Closes #1`, merge, annotated tag `v0.2.0`, bump the submodule in automation-workspace, update the arch scheme.
