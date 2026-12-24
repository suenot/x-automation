# Changelog

All notable changes to this project are documented here.

## [Unreleased]

## [0.3.0] - 2026-12-25

### Added

- Posts in `x-automation`: a text, one to four photos or a video, from the command line (`publish`, also with `--dry-run`) and through the local service (`GET /publishing`, `POST` and `GET /accounts/{account}/posts`). One click for each request ID; a request whose outcome is unknown is never sent again. At most 5 posts a day unless `X_AUTOMATION_DAILY_POSTS` says otherwise.

### Fixed

- `x-publish` pressed Escape after every caption that ends with a hashtag or a mention. When X showed no suggestions, as after a pasted caption, that opened X's "Save post?" question instead, and the publication failed before the click. Escape is now pressed only when the list of suggestions is open.

### Changed

- The shared core is inbox-automation 0.4.0.

## [0.2.3] - 2026-12-25

### Fixed

- One conversation that cannot be read no longer drops the events of all those after it. The service opens the mailbox again and repeats the read; if it fails again, only the newest message of that conversation is reported.

### Changed

- The shared core is inbox-automation 0.3.4.

## [0.2.2] - 2026-12-24

### Fixed

- A conversation that opened but did not load in time stayed open in the watched window, and X marks every new message in an open conversation as read. It is now left in every case, and each look for news first makes sure that the list stands open.
- After a full page load the client did not wait for the rows of the list and loaded the page again to open a conversation. It waits for them now.
- From inbox-automation 0.3.3: more than 20 conversations with news at one look are all reported, deleting a recent conversation no longer reports an old one as new, and a journal that fails after the send ends with `SUBMISSION_UNCERTAIN` and exit code 4 instead of 3.
- The README names `xvfb`, which Linux needs.

## [0.2.1] - 2026-12-24

### Fixed

- Ctrl+C during `x-automation send`: once the message may have left, the exit code is 4. Before, it was 3, which means that nothing was sent.
- The README says when a repeated `--request-id` is tried again, and its commands work as written after `uv sync`.

## [0.2.0] - 2026-12-24

### Added

- `x-automation`: direct messages of your own account from the command line (`login`, `accounts`, `conversations`, `messages`, `send`, `status`, `logout`) and through a local HTTP service with new-message events (`serve`). It reads the chat page X itself decrypts, sends with one click, and never repeats a send whose result is unknown. The commands and the API are the same as in linkedin-automation; both use the inbox-automation core.
- `x-publish` reads the home feed, searches posts, and shows a post with its replies (`feed`, `search`, `thread`), and writes replies and text posts (`reply`, `post-text`) with the journal that already protects video posts.
- Two backends for these commands: the signed-in browser profile, or the paid X API with your own keys (`backend`, `api-credentials`, `capabilities`). The API backend, which also has `dm list`, `dm read` and `dm send`, is experimental and was tested only against mocks.

### Fixed

- Type the caption at a pace a hand produces. `press_sequentially(delay=5)` left the same 5 ms between every keystroke, and the Unicode runs went in through `execCommand("insertText")`, which puts text in with no keystroke at all. The composer text is still compared with the request before the upload, so input that does not land fails there.

### Added

- `human` module for input that leaves the trace a person leaves: an eased approach to a control, a pause before pressing, typing with a varying interval, insertion for what a keyboard cannot produce, and a real clipboard paste. The paste is the default for text a person would not retype from memory (long, multi-line or outside ASCII), because nobody composes a caption in an upload form; short single-line ASCII is typed. `allow_clipboard=False` turns the paste off. The clipboard is global, so it is re-read immediately before the paste key and the paste is abandoned if it is no longer ours. Kept in step with the copies in the other publishers, which are standalone repositories sharing no package. The measurements behind it are in `docs-site/@docs/guides/what-a-page-sees-when-we-type.md`.
- Test that fails the build if any module in the package dispatches a browser event or puts text in without keystrokes through `execCommand`, `fill`, `insert_text` or `press_sequentially`.

## [0.1.3] - 2026-10-08

### Fixed

- Scope text, media, readiness, errors and the sole Post click to the visible innermost composer dialog, excluding the background timeline composer.
- Dismiss trailing hashtag/mention completion before leaving the text editor; avoid the empty popover backdrop created by Tab. Require the exposed Post button to pass trial mouse checks before the journal boundary, then click it once; avoid Enter because the live X editor dispatched two create requests from one key activation.
- Preserve private submission phases, API paths without query strings, and browser action diagnostics for uncertain results.
- Bound guest media readiness even when the browser's play promise never settles.
- Verify X's separate signed-out article layout using the exact permalink, first author link, caption block and playable video.
- Compare permalink and author handles without case sensitivity while retaining the exact post ID.
- Enter captions with native ASCII key events and Unicode insertion, and read DraftJS blocks as exact lines, preventing duplicated text and false mismatches on blank lines.

## [0.1.2] - 2026-10-07

### Fixed

- Report `FIREFOX_PROFILE_BUSY` when a cookie snapshot reaches its deadline because SQLite is locked, with the correct quit-and-retry instruction.

### Changed

- Verify a newly authorized Firefox session in persistent Camoufox and confirm its exact X identity and public account setting. Publication still requires the intended account to be confirmed.

## [0.1.1] - 2026-10-07

### Fixed

- Reject a completed request ID when its local video file has different bytes at the same path, without reopening Camoufox or clicking Post.
- Confirm and guest-check video-only posts when X omits the empty post-text element.

## [0.1.0] - 2026-10-07

### Added

- Primary Python `x-publish` CLI with persistent Camoufox account binding, Firefox session import, full metadata schema validation, public video preparation and one-click publication.
- Private SQLite journal, process locks, immutable normalized caption/media fingerprint, crash recovery, cached outcomes, diagnostics, status, manual reconciliation and cookie-free guest playback verification.
- Pinned Python/browser dependencies, automated contract checks and documented macOS/Linux setup.

### Changed

- The project's primary purpose and interface are the reusable Camoufox publisher.
- Historical Go analytics implementation and tests are isolated under `analytics/`; the root compatibility facade preserves existing imports and exported types/methods.

### Known limitations

- Live X publication and guest verification await a verified brand session. Audited Firefox profiles contain no X session, and the desired 16-character cross-platform nickname exceeds X's 15-character handle limit.
- Live composer/response selectors, Linux runtime and default browser cache selection remain unverified.
