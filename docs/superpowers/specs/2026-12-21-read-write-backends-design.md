# x-automation 0.2.0: read and write X through two backends

Date: 2026-12-21. Status: built and released in 0.2.0.

One change since: X now serves direct messages only in its encrypted chat page, whose requests carry no readable text. The `browser` backend therefore has no `dm` commands; `x-automation` (`src/x_automation/inbox.py`) reads and sends messages through that page with the core shared by the inbox packages. The `api` backend keeps `dm`.

## Intent

x-automation today publishes one kind of thing: a public video post through a signed-in Camoufox profile. The owner also needs to work with X as a person does: read the home feed, search and open the posts found, read the comments under a post, leave a comment, read and send direct messages. VasyaApp will call these commands later, so they must be small, scriptable and follow the contract the other *-automation tools already share.

## Goals

- New read commands: `feed`, `search`, `thread` (a post and the replies under it), `dm list`, `dm read`.
- New write commands: `reply` (a comment under a post), `dm send`, `post-text` (a text-only post).
- Two interchangeable backends behind one command set, chosen by the user:
  - `browser`: the Camoufox profile already used for publishing. Free. Reads the JSON that x.com itself requests while the page is driven like a person would drive it, and writes through the interface.
  - `api`: the official X API v2 with user-context credentials. Paid per call. Implemented against the public documentation and mocked tests only: the owner has no API access to verify it live, so it ships labelled experimental and users report breakage as issues.
- The same output schema from both backends, so a caller does not care which one answered.
- Usable as a CLI (one JSON line on stdout, as now) and as a Python library (`XClient`), so the owner can pick the form that suits the caller.
- Every write keeps the existing guarantee: one request id, one journal row, one send, no automatic retry after the send boundary.

## Non-goals

- No automatic fallback between backends. A failed browser read must never silently start spending API money, and the other way round.
- No OAuth consent flow in this release. API credentials are created by the user in the X developer portal and stored by a command that reads them from stdin.
- No likes, reposts, follows, media in replies or DMs, group DM management, scheduling or queues. The caller owns the queue.
- No other platform tools are changed.

## Anti-goals

- The tool must not become a bulk scraper or a growth bot. Hard caps on items per call and a daily write budget per account are part of the design, not options to remove.
- A change in X's page markup must fail loudly (`UI_CHANGED`), never return partial or guessed data.

## Constraints

- Python 3.12, existing dependencies. New runtime dependencies only if they are small (an HTTP client is allowed; no browser-driving library other than the pinned Camoufox and Playwright).
- Camoufox only, headless by default, a visible window only for login.
- Secrets (API credentials, cookies) live in the private state directory with mode 0600 and never appear in argv, logs or the JSON output.
- A read command writes nothing to the journal. A write command follows the publish pattern exactly.

## Approaches considered

1. Parse the page markup (DOM scraping) only. Simplest, but breaks on every markup change.
2. Drive the page like a person and read the JSON responses X's own web app requests (home timeline, search, post detail, DM inbox), with the interface used only for writes. More stable data than markup; the same observation pattern already exists in the code for the CreateTweet response. The response format is internal and can change, so parsers are covered by recorded fixtures.
3. The official API v2. Stable and documented, paid, needs a developer account.

The owner chose 2 and 3 together, as a user-selectable backend (2 is `browser`, 3 is `api`), with 3 shipped unverified. Approach 1 is kept only as a fallback inside `browser` for a field that is missing from the JSON.

## Design

### Commands and output

Common arguments stay: `--account`, `--state-dir`, `--headless`, `--timeout-seconds`. New: `--backend browser|api` (overrides the account setting), `--limit N` (default 20, hard cap 100), `--cursor TOKEN` for the next page.

```
x-publish feed    --account A [--following] [--limit N] [--cursor C]
x-publish search  --account A --query Q [--latest|--top] [--limit N] [--cursor C]
x-publish thread  --account A --post URL_OR_ID [--limit N] [--cursor C]
x-publish dm list --account A [--limit N]
x-publish dm read --account A --conversation ID [--limit N] [--cursor C]
x-publish reply     --account A --request-id R --post URL_OR_ID (--text-file F | --text T) [--dry-run]
x-publish dm send   --account A --request-id R --to HANDLE_OR_ID (--text-file F | --text T) [--dry-run]
x-publish post-text --account A --request-id R --text-file F [--dry-run]
x-publish backend get|set --account A [browser|api]
x-publish api-credentials --account A      # reads the four OAuth 1.0a values from stdin
x-publish capabilities --account A         # what the chosen backend supports right now
```

Read output, one JSON line: `{"platform":"x","schema":1,"account":A,"backend":"browser","status":"ok","items":[...],"cursor":C|null,"usage":{"api_calls":0},"error":null}`.

Item shapes (schema 1):
- post: `id, url, author{id,handle,name}, text, created_at (ISO 8601 UTC), in_reply_to (id|null), conversation_id, counts{replies,reposts,likes,views|null}, media[{type,url}], lang`.
- conversation: `id, participants[{id,handle,name}], last_message{text,created_at,sender}, unread, encrypted`.
- message: `id, sender{id,handle}, text, created_at`.

A field the backend cannot provide is `null`, never invented.

### Backend contract

One internal interface `Backend` with async methods `feed, search, thread, dm_list, dm_read, reply, dm_send, post_text, capabilities`, returning the item shapes above. `XClient(state_dir, account, backend=None)` resolves the backend (argument, then the account setting, then `browser`) and is the library entry point; the CLI is a thin wrapper over it.

`browser` backend: opens the page for the command, listens for the app's own JSON responses, scrolls like a person until `--limit` items or the end, and parses them with tolerant parsers (unknown fields ignored, a missing required field raises `UI_CHANGED`). Writes use the interface: type with `human.py`, compare the field text with the request, one native click on the send control, and observe the app's own response (CreateTweet for posts and replies, the DM send call for messages) to confirm and extract the id. Direct messages may be end-to-end encrypted or behind a passcode on some accounts; the first release detects this and returns `DM_ENCRYPTED` or `DM_PASSCODE_REQUIRED` instead of trying to defeat it. If live inspection shows browser DMs cannot work at all, `dm *` on `browser` returns `DM_UNSUPPORTED` and DMs stay `api`-only.

`api` backend: HTTPS calls to X API v2 signed with OAuth 1.0a user context (stdlib HMAC-SHA1, no new signing dependency). Reads: reverse-chronological home timeline, recent search, post lookup plus a `conversation_id` search for replies, DM events. Writes: `POST /2/tweets` (with `reply.in_reply_to_tweet_id` for replies) and `POST /2/dm_conversations/with/:id/messages`. A handle is resolved to a numeric id first. Every command reports `usage.api_calls` so cost is visible. A page of results counts as one call. Credentials are stored in `accounts/<alias>/api.json` (mode 0600). The README marks the backend experimental and unverified against the live service and points to the issue tracker.

### Backend selection

The account row gets a `backend` column (default `browser`), set with `backend set`. `--backend` overrides it for one call. The choice is explicit and visible: every output names the backend that answered. `capabilities` lists, per backend, which commands are available and why not (no credentials, no signed-in profile, DMs encrypted).

### Journal

The `requests` table gains `kind` (`video`, `reply`, `dm`, `text`; default `video`) and `result` (JSON: post id and URL, or message id). Migration is additive and idempotent, like the existing `display_name` one. The state machine is unchanged: preparing, submitting, then published or uncertain. For `dm send` the output status is `published` when sent, `uncertain` when the send boundary was crossed without confirmation; the same reconcile idea applies (a later `dm read` can confirm). Arguments are canonicalised and hashed, so the same request id with different text is `REQUEST_CONFLICT`. `--dry-run` runs every check up to the send control and stops, like `accept-ui` does now.

### Limits and pacing

Reads: cap 100 items per call; human-like pauses between page actions in `browser`; a minimum interval between two browser commands on one account (default 10 s, env override). Writes: a daily budget per account across `reply`, `dm send` and `post-text` (default 30, env override), counted from the journal; over the budget returns `DAILY_BUDGET` without opening a browser. Browser automation of an account can violate X's terms and can lead to rate limits or suspension; the README says so once, plainly.

### Errors

New codes join the existing set: `DM_ENCRYPTED`, `DM_PASSCODE_REQUIRED`, `DM_UNSUPPORTED`, `DAILY_BUDGET`, `API_CREDENTIALS_MISSING`, `API_ERROR` (with the HTTP status and X's error title, never the credentials), `POST_NOT_FOUND`, `BACKEND_UNSUPPORTED`, `UI_CHANGED` (existing). Exit codes follow the current scheme.

### Testing

- Parsers for `browser` are tested on recorded and sanitised response fixtures (no real handles, ids or text from private accounts).
- The `api` backend is tested against a mocked HTTP layer, including OAuth signature vectors from the OAuth 1.0a specification.
- Journal, budget, backend selection, conflict and dry-run paths have contract tests like `test_contract.py`.
- Live acceptance, in this order and only on the owner's own bound profile: read-only `feed`, `search`, `thread`; then `reply` with `--dry-run`; then one real reply under the owner's own post, with the owner's go-ahead. Signing in, if no profile is bound yet, sends a code or needs 2FA, so the owner is warned first.
- `api` is not run live. Its first live run belongs to whoever has access; failures come back as issues.

### Release

x-automation 0.2.0 (minor: new commands, a journal migration, new output schema), CHANGELOG and README updated in the same pull request, annotated tag `v0.2.0`, then the submodule pointer in automation-workspace and the architecture scheme in arch-workspace are updated.

## Left to the builder

- Exact internal endpoint names and response paths for `browser` parsers (found by live inspection of the owner's profile, read-only).
- Which HTTP client the `api` backend uses.
- Wording of messages and the README layout.
- Order of work suggested: (1) client, models, journal migration, CLI skeleton, backend selection; (2) `api` backend with mocks; (3) `browser` reads after live recording of fixtures; (4) writes; (5) docs and release.

## Next after this release

The VasyaApp side: a way to run tools like this one from the agent dock and the extension slots, and optionally X as a channel through the `browser` or `api` backend. Designed separately.
