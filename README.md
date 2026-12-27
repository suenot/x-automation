# x-automation

Read and write X from your own account: from the command line, or through a small local HTTP API.
It drives X's own web page in [Camoufox](https://github.com/daijro/camoufox), so it needs no API key.

| Command | What it does |
|---|---|
| `x-automation` | Direct messages and posts: list conversations, read, send, publish, and a local HTTP service with new-message events |
| `x-publish` | Home feed, search, a post with its replies, replying, text posts, and videos published step by step with their own journal |

> **Know the risk.** X's rules restrict automated access. X may ask for a verification, limit the account or suspend it. Use this only for your own account and at a human pace. It is not a tool for mass outreach: an account sends at most 40 direct messages, publishes at most 5 posts through `x-automation` and writes 30 replies or text posts through `x-publish` a day unless you change that.

## Install

Needs Python 3.12 or 3.13 and [uv](https://docs.astral.sh/uv/). macOS or Linux; on Linux also `xvfb`.

```sh
git clone https://github.com/suenot/x-automation
cd x-automation
uv sync --locked
uv run python -m camoufox fetch
uv run x-automation --version
```

Publishing videos also needs `ffmpeg`: `ffprobe` inspects the file. Without it `x-automation` leaves the check to X.

Dependencies are pinned in `pyproject.toml` and `uv.lock`: Camoufox 0.5.7 with its paired browser 156.0.1-beta.34, Playwright 1.60.0, [inbox-automation](https://github.com/suenot/inbox-automation) 0.4.0 and metadata-automation 0.2.0. Every launch checks the browser's `version.json`. `CAMOUFOX_EXECUTABLE_PATH` selects an existing paired installation; on macOS it needs `application.ini` beside the executable, linked from `../Resources/application.ini`.

The two commands keep separate browser profiles, so sign in once for each one you use.

## Direct messages

### Sign in

```sh
uv run x-automation login --account main
```

A browser window opens. Sign in there, then enter your chat PIN, or create one if X asks for it. X encrypts chats, and without the PIN this browser cannot read them. The window closes by itself. The password and the PIN go only to X's page.

### Command line

Every command prints one line of JSON to stdout; diagnostics go to stderr.

```sh
uv run x-automation accounts
uv run x-automation conversations --account main --limit 20
uv run x-automation messages --account main --conversation 1000-2000 --limit 20
uv run x-automation send --account main --conversation 1000-2000 --request-id hello-1 --text "Hello"
uv run x-automation status --account main --request-id hello-1
uv run x-automation logout --account main
```

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 2 | Wrong input, or a sign-in is needed |
| 3 | Failed before anything was sent |
| 4 | The click on Send happened, but X did not confirm it or the result could not be saved. Look at the conversation; the same request is never sent again |

`messages --before MESSAGE_ID` reads the messages before that one.

A `--request-id` names one message. Once the message has left, repeating the command returns the first result and does not send twice; a request that failed before that (exit code 3) is tried again. `send --dry-run` enters the message, checks it, clears the field and does not click Send.

**Reading messages marks the conversation as read**, because X does that when a conversation is opened. Listing conversations and waiting for new messages open nothing and mark nothing.

### Posts

```sh
uv run x-automation publish --account main --request-id post-1 --text "Good morning" --dry-run
uv run x-automation publish --account main --request-id post-1 --text "Good morning" --media photo.jpg
```

A post is public at once. It holds a text, one to four photos (JPEG, PNG or WebP, up to 5 MB each) or one MP4 video (H.264, up to 140 seconds and 512 MB). X decides how long the text may be: 280 characters, or more with a subscription; the command fails before the click when X does not accept it.

The same rules apply as for messages: one click for each `--request-id`, and a request whose outcome is unknown (exit code 4) is never sent again. When X answers the click with a clear no, for example for a repeated text, nothing was published and the request may be tried again. `--dry-run` fills in X's composer, uploads the files and stops before the click.

### Local service

```sh
export X_AUTOMATION_TOKEN="$(openssl rand -hex 24)"
uv run x-automation serve --port 8797
```

The service keeps one headless browser open per account and listens on 127.0.0.1 only. Every request needs `Authorization: Bearer <token>`.

| Request | Answer |
|---|---|
| `GET /health` | `{status, version, core}` |
| `GET /accounts` | `{accounts: [{account, name, handle, status, error}]}`; status is `signing_in`, `starting`, `ready`, `signed_out` or `error` |
| `POST /accounts` | Opens a sign-in window for a new account: `202 {account, status}` |
| `POST /accounts/{account}/login` | Opens a sign-in window for an account that was signed out |
| `DELETE /accounts/{account}` | Deletes the session from this computer |
| `GET /accounts/{account}/conversations?limit=20` | `{conversations: [...]}`, latest first |
| `GET /accounts/{account}/conversations/{id}/messages?limit=20&before=MESSAGE_ID` | `{messages: [...]}`, newest first |
| `POST /accounts/{account}/conversations/{id}/messages` | Body `{text, request_id}`; answers `{status, message, error}` |
| `GET /publishing` | What a post may hold: `{publishing: {kinds, max_text, audiences, ai_label, daily_posts}}` |
| `POST /accounts/{account}/posts` | Multipart body: first the part `post` with JSON `{request_id, text}`, then every file as a part `media`. `202` with the post while it is being published |
| `GET /accounts/{account}/posts?limit=20` | `{posts: [...]}`, latest first |
| `GET /accounts/{account}/posts/{request_id}` | `{request_id, status, kind, text, audience, url, error, updated_at}` |
| `GET /events?after=CURSOR&wait=25` | Waits for new messages: `{events: [{account, conversation, message}], cursor, reset}`. `reset: true` means events may have been missed, so read the conversations again |

Errors are `{error: {code, message}}`. New messages are noticed by looking at the open page, which X updates itself, so waiting costs no extra requests.

[linkedin-automation](https://github.com/suenot/linkedin-automation) serves the same API for LinkedIn.

### Settings

| Variable | Default | |
|---|---|---|
| `X_AUTOMATION_STATE_DIR` | `~/.local/state/x-automation` | Browser profiles and the send journal, readable only by you |
| `X_AUTOMATION_DAILY_SENDS` | `40` | Messages an account may send in 24 hours |
| `X_AUTOMATION_DAILY_POSTS` | `5` | Posts an account may publish in 24 hours |
| `X_AUTOMATION_TOKEN` | | Secret for `serve` |

The journal keeps a digest of each message, not its text. Of a post it keeps the first 280 characters of the text, because it is public, and answers with them as `text`; the uploaded files are removed after the publish.

### Limits

Reading and sending were so far checked in the real browser against an invented page built like X's chat, not yet with a live chat.

Posts were checked on the live site up to the Post button: a short text, several lines, one photo, two photos and a video. The click itself was checked against an invented page only.

What was not checked live still needs people with real accounts: [testers wanted](https://github.com/suenot/x-automation/issues/13).

Text messages in existing conversations. Attachments are listed by kind and name; they are not downloaded or sent. Accept a message request on X before answering it. A message X cannot decrypt in this browser is shown as an attachment that says so.

## Feed, search, replies and text posts

These commands belong to `x-publish` and need an account bound as described in [Bind an account](#bind-an-account).

```sh
x-publish feed --account brand [--following] --limit 20
x-publish search --account brand --query "camoufox" [--latest]
x-publish thread --account brand --post POST_URL_OR_ID
x-publish reply --account brand --post POST_URL_OR_ID --request-id reply-1 --text "Thanks" [--dry-run]
x-publish post-text --account brand --request-id note-1 --text-file note.txt [--dry-run]
x-publish capabilities --account brand
```

A read returns up to 100 items. Replies and text posts use the same journal as video posts: a request ID is sent once. The browser runs without a window; `--headed` shows it.

Two backends answer these commands. `x-publish backend set --account brand browser|api` chooses one for the account, `--backend` for one call.

- **`browser`** (default) uses the signed-in Camoufox profile. It has no `--cursor` and no `dm` commands: direct messages belong to `x-automation`.
- **`api`** uses the paid X API v2 with your own OAuth 1.0a keys, and adds `dm list`, `dm read` and `dm send`. It is experimental: tested against mocks, never against the live service. `x-publish api-credentials --account brand --handle HANDLE < keys.json` stores the keys, readable only by you. Please [open an issue](https://github.com/suenot/x-automation/issues) if it fails for you.

`X_PUBLISH_DAILY_WRITES` (30) limits replies, text posts and API messages a day. `X_PUBLISH_MIN_INTERVAL` (10) is the pause in seconds between two browser commands of one account.

## Bind an account

`x-publish` shows its browser window by default when it signs in or publishes. `--headless` hides it (`headless="virtual"` on Linux). The first sign-in needs the window. Firefox can serve only as a source of the session; every other step uses Camoufox.

X usernames contain at most 15 ASCII letters, digits or underscores. A local alias can be longer: `caribbeanawesome` is a valid alias, but its 16 characters cannot be an X username. Supply the actual X handle explicitly; the CLI never truncates, guesses or renames it. See [X username rules](https://help.x.com/en/managing-your-account/x-username-rules).

```sh
uv run x-publish login --account brand --handle ACTUAL_X_HANDLE
uv run x-publish accounts list
```

To reuse an already authorized Firefox session, quit Firefox if its cookie DB is locked, then import into an unused Camoufox profile:

```sh
uv run x-publish login --account brand --handle ACTUAL_X_HANDLE \
  --import-firefox '/absolute/path/to/Firefox/Profiles/default-release' --headless
```

The importer takes a consistent read-only SQLite backup in memory, selects live unpartitioned `x.com` cookies, preserves cookie security and SameSite scope, and never prints cookie values. Unknown schemas and container/partition scopes are rejected or skipped. Failed imports clear imported cookies and delete that new profile. The authenticated navigation Profile link and account switcher must agree with `--handle` before the alias is bound; its display name and canonical URL are saved. An alias cannot be rebound to another handle, and a second alias cannot bind the same handle. Renew an existing profile with visible login rather than importing over it.

`--state-dir PATH` (or `X_PUBLISH_STATE_DIR`) selects state storage; default is `.local/` relative to the caller's directory. Always reuse the same state directory and account alias for the same publisher identity.

## Prepare and publish

`--metadata-file` validates the complete pinned metadata-automation schema, supports v1 and v2, and uses **`platforms.x.text` verbatim**. Hashtags are already included; their metadata array is never appended again. `--caption-file` is the alternative UTF-8 source. Supply only one source. Omitting both creates a video post without text.

Only public video posts are supported. The account's "Protect your posts" setting must be observed unchecked before preparation and immediately before Post. The active innermost composer dialog owns every text, media and Post control; background timeline controls cannot satisfy its checks. Native ASCII key events plus Unicode insertion enter the caption and DraftJS blocks are compared as exact lines before upload and again before Post. Trailing hashtag/mention completion is dismissed before leaving the editor. The visible, unobstructed Post button must pass a trial mouse action before the journal boundary and is then clicked once. Enter submission is deliberately avoided because the live X editor dispatched two create requests from one key activation (X rejected the repeated text). The CLI stops on account mismatch, unavailable settings, existing draft media, changed controls, processing errors, different composer text, or disabled Post. Clear a prepared draft manually before a subsequent request if X restored its attachment. [X public/protected posts](https://help.x.com/en/safety-and-security/public-and-protected-posts) explain account visibility. The local snapshot must be a nonempty H.264 video, at most 512 MiB and 140 seconds; X's composer performs its own final compatibility checks. [X video limits](https://help.x.com/en/using-x/x-videos) document the ordinary account limits.

```sh
uv run x-publish accept-ui --account brand \
  --video /absolute/path/video.mp4 --metadata-file /absolute/path/metadata.json \
  --visibility public --headless

uv run x-publish publish --account brand --request-id campaign-x-001 \
  --video /absolute/path/video.mp4 --metadata-file /absolute/path/metadata.json \
  --visibility public --headless --timeout-seconds 1800

uv run x-publish status --account brand --request-id campaign-x-001
uv run x-publish verify-public --account brand --request-id campaign-x-001 --headless
```

`accept-ui` exercises the actual account, visibility, media and exact-text checks, saves a private editor screenshot, and returns `submitted: false`. It creates no journal request and never presses Post. `publish` performs those same checks, commits `submitting` synchronously, and clicks Post once. It observes the response caused by that click, requiring the expected author, exact text and one video before constructing a canonical status URL. It then verifies the exact post's author, caption and video in Camoufox. A changed response schema fails closed as `uncertain`. Private `submission.json` records the activation phase and observed API paths without query strings or response bodies; private `browser-error.json` retains control/action failures with URL queries removed.

`verify-public` uses a disposable cookie-free Camoufox profile, checks the saved exact post URL/author/text, starts its video, and requires playable media. It changes no publication status and returns `public: true` and `playable: true` only after those guest checks pass. It does not guess a latest post from the profile.

The caption is included in normalized arguments before any cached return. The snapshot SHA-256 and all options form the durable request fingerprint. A different caption or video bytes at the same path conflict with an old ID, including a completed request. Cached published/uncertain results hash the local video without staging it or reopening the browser. Use `status` when an original text or video source is no longer available.

## Journal, recovery and caller contract

Every command outputs one JSON object on one stdout line; progress goes to stderr. Publication/status include `platform: "x"`, `account`, `request_id`, `status`, `post_url`, and `error`. `--help` and `--version` also return JSON. Default timeout is 1800 seconds.

| Exit | Meaning |
| --- | --- |
| 0 | Confirmed publication, cached publication, successful login/list, or existing status record. |
| 2 | Invalid arguments/media/text, unknown account, expired login, account mismatch, private account or request conflict. Post was not clicked. |
| 3 | Profile busy, unavailable browser, changed UI or other failure before submission. Post was not clicked. |
| 4 | Submission is uncertain; Post is never automatically clicked again. |

Private `.local/` contains the SQLite journal, per-account profile/fingerprint/lock, request directories and screenshots. Directories are mode 0700 and files 0600; all are ignored by Git. Per-attempt media copies are hashed/probed/uploaded and removed afterward. The alias's nonblocking process lock covers login, publication, acceptance and reconciliation. SQLite uses `synchronous=FULL`, immutable request fingerprints and guarded state transitions. A process crash after `submitting` becomes `uncertain`.

After manually comparing the exact uncertain post's video to the request, reconciliation can bind its explicit URL and verify author/text/video without upload or Post:

```sh
uv run x-publish reconcile --account brand --request-id campaign-x-001 \
  --post-url https://x.com/ACTUAL_X_HANDLE/status/POST_ID \
  --confirm-request-video --headless
```

A URL already bound to a request cannot be replaced. Reconciliation does not prove byte identity; `--confirm-request-video` records the operator's manual comparison. Keep the journal when renewing sessions. Never use another request ID to retry an uncertain submission until the old one has been inspected.

## Development

```sh
uv run pytest -q
X_AUTOMATION_BROWSER_TESTS=1 uv run pytest -q tests/test_inbox_browser.py tests/test_posting_browser.py   # messages and posts, in the real browser against invented pages
go test ./...
```

The sign-in window, send journal, HTTP service and command line of `x-automation` come from [inbox-automation](https://github.com/suenot/inbox-automation), the core shared with the packages of other networks. This repository holds what is X's own: `inbox.py` (messages), `inbox_page.py` (the scripts that read the chat page) and `posting.py` (posts).

### What was verified for publishing

The unit checks cover JSON/exit codes, full metadata validation, exact caption and video-byte changes, private snapshots, protected account/identity errors before Post, fingerprint conflicts, process locking, monotonic journal transitions, crash recovery, one Post, response author/media validation and Firefox scope filtering. The Go suite verifies the original analytics behavior and stable root import. An opt-in controlled Camoufox test (`XPUB_TEST_CAMOUFOX=1 uv run pytest -q tests/test_camoufox.py`, with the paired executable selected) intercepts every browser request and verifies real controls, zero-click acceptance, one causal Post response, cached outcomes, captionless video, cookie-free guest playback, protected-account rejection, obstructed Post rejection, nested/background composer isolation and existing-draft media rejection. Exact DraftJS line checks include blank lines and Unicode. It passed on macOS; it uses dummy locally served posts and never contacts X.

The October 7–8, 2026 macOS smoke uses paired 156.0.1-beta.34 outside the restricted sandbox; sandboxed launches abort in macOS application registration before any page. The authorized Firefox session was imported into persistent Camoufox and bound to the user's chosen **@CaribbeanAwsm / Caribbean Awesome**, with Protect your posts off.

Live publication is verified for [Key West](https://x.com/CaribbeanAwsm/status/2107954744186560681) and [Word quiz](https://x.com/CaribbeanAwsm/status/2107956203791761514). Key West was reconciled to its original request after one Enter activation generated two create requests and X rejected repeated text; the owner profile showed one Key West post. The released adapter instead dismisses hashtag completion, checks mouse actionability and clicks Post once. Its Word quiz publication produced exactly one observed CreateTweet request, an exact causal URL and successful automatic post verification.

The first Word quiz attempt remains recorded as uncertain. Repeated authenticated inspections found zero posts before Key West and exactly one Key West post afterward. After that manual inspection and the reproduced pre-click obstruction fix, an explicitly recorded recovery request published the quiz; the original journal entry was retained. This operational recovery is not an automatic retry of an uncertain ID. The CLI's cookie-free guest verification passed for both exact URLs, captions, authors and playable vertical videos (Key West 41.749 seconds; Word quiz 38.144 seconds). Linux and default browser-cache selection remain untested.

## Go analytics package

The Go analytics package stays importable at `github.com/suenot/x-automation`. Its implementation and tests live in [`analytics/`](analytics/README.md); the root package is a small compatibility facade. `Config.CamoufoxURL` is an unimplemented analytics fallback and does not configure the publisher. Analytics never writes the publication journal.

## License

MIT
