# Proposal 05: Strict Per-Chat File Boundary (Desktop & Web App)

**Date:** 2026-12-08
**Status:** Implemented and verified (39/39 unit tests passing)
**Trigger:** On 2026-12-08, a user started a brand-new Claude Desktop chat referencing a new spreadsheet that had not been
uploaded to IO yet. The model (`mistralai/ministral-3b-2512`) called `io_files`, saw two older spreadsheets in the
user's workspace, called `io_read` on the oldest one (from Dec 2), and blended its contents into a muddled answer about
the new spreadsheet. `io_read` also merged the Dec 2 workbook back into `active_scope.json`.

---

## 1. Root Cause: Conflating Storage with Chat Scope

Today Lockstock mixes two separate concepts:
1. **Durable workspace library (`workspace/datasets/<hash>/`):** Every uploaded spreadsheet is stored permanently so
   published live dashboards (`/m/.../data/<ds>.json`) keep working days later and users can edit privacy choices or
   reuse files without re-uploading.
2. **Active chat scope:** Which spreadsheet(s) the model is allowed to see, read, query, and redact against *in this
   specific chat*.

Because there is no hard boundary between them:
- `io_files` returns **every** dataset the user has ever shared across all chats.
- `io_read`, `io_execute`, and `io_export` accept **any** dataset ID in the user's workspace.
- `active_scope.json` (which controls which files' hidden values `ccproxy` hunts for in outgoing chat text) only resets
  when a new upload is approved, and *merges* (`merge=True`) whenever `io_read` / `io_execute` touches any dataset.
- When a user attaches an `.xlsx` in Claude Desktop, Desktop does not send the file bytes to the gateway - it puts the
  filename/path in text and lets the LLM decide whether to call `io_add_file` or read an old file.

Relying on prompt prose ("only read the file the user asked for") fails reliably on small models and occasionally on
frontier models, breaking user trust.

---

## 2. Verified Fact: Claude Desktop DOES Send a Per-Chat `session_id`

Inspected real Claude Desktop wire payloads (`ccproxy-wire/*.json`) across multiple chats on 2026-12-08:
- Every real chat request to `POST /v1/messages` carries:
  ```json
  "metadata": {
    "user_id": "{\"device_id\":\"...\",\"account_uuid\":\"\",\"session_id\":\"0e8e1165-db12-4fb3-8e78-fa048520f949\"}"
  }
  ```
- Verified across consecutive chats from the same user:
  - Chat 1 (18 turns, `messages` growing from 5 -> 56): constant `session_id = 4ecffd0d-...`
  - Title-generation call (`messages = 1`): `metadata = null` (no `session_id`, easily skipped)
  - Chat 2 (new chat, `messages` growing from 2 -> 17): brand-new UUID `session_id = 0e8e1165-...`
- In `/lockstock/app` (our browser Web UI), every chat already has an explicit `chat_id` (`c_...`).

This means **we do NOT need fragile turn-counting or history-parsing tricks** on Claude Desktop either: every chat has a
stable, server-visible `session_id`.

---

## 3. Proposed Design: Hard Server-Enforced Per-Chat Pinning

### Data Model (per user workspace)
Add `workspace/chat_pins.json` (`0600`):
```json
{
  "active_session": "0e8e1165-db12-4fb3-8e78-fa048520f949",
  "sessions": {
    "4ecffd0d-a969-4943-9a4c-6bf06a800a69": ["a8b78ef312e7"],
    "0e8e1165-db12-4fb3-8e78-fa048520f949": []
  }
}
```
- **No files are copied.** Each entry is just an array of 12-char dataset hashes currently pinned to that chat.
- **`/lockstock/app`** uses its own `chat_id` (`c_...`) as the key (stored directly in `web_chats/c_...json` as
  `"datasets": [...]` and synced with the exact same pinning helper).

### Hard Rules Enforced in Code (Zero Prose Reliance)

1. **New chat starts with `[]` (empty):**
   - When `POST /v1/messages` arrives with a `session_id` `S` not yet in `sessions`, initialize `sessions[S] = []`, set
     `active_session = S`, and set `active_scope.json` to `[]` (so zero old spreadsheet hidden terms are hunted in chat
     text; only hard regexes + NER run on newly typed text).
   - When `POST /v1/messages` arrives for an *existing* `session_id` `S_old` (user clicked back into an earlier chat),
     set `active_session = S_old` and immediately switch `active_scope.json` to **only** the file keys in
     `sessions[S_old]`.
   - Requests without a `session_id` (title generation, startup probes) do not alter `active_session` or `active_scope`.

2. **`io_files` returns ONLY pinned datasets for the active session:**
   - If `sessions[S]` is empty -> `io_files` returns `{"datasets": [], "note": "No files attached to this chat yet. Call io_add_file."}`.
   - Old files in `workspace/datasets/` are **never listed** to the model unless explicitly pinned to `S`.

3. **`io_read`, `io_execute`, `io_export` hard-reject unpinned datasets:**
   - Any call referencing a dataset not in `sessions[S]` is rejected with a clear error (`Dataset is not attached to this chat`).
   - **Single-file ergonomic fallback:** If `len(sessions[S]) == 1` and a weak model passes the filename (e.g.
     `"irrigation_grant_impact_2026"`) instead of the 12-char hash, the server safely resolves it to that single pinned
     dataset instead of failing with `Unknown dataset` (eliminating the error seen in Screenshots 3 & 4).
   - `io_read` and `io_execute` **no longer call `activate_scope(..., merge=True)`** on arbitrary datasets; `active_scope`
     is strictly derived from `sessions[S]`.

4. **Pre-model intercept for unuploaded spreadsheets (Claude Desktop):**
   - If the newest user message on `/v1/messages` references/attaches an `.xlsx`, `.xlsm`, or `.csv` filename that does
     not match any dataset in `sessions[S]`, the gateway short-circuits **before calling the model** (same path as
     `warning_reply`) and returns the direct `/drop/<user>?t=...&s=<S>` link immediately. The model never runs until
     the user uploads or selects the file.

5. **Pinning via `/drop` and `/lockstock/app`:**
   - `io_add_file` (and the pre-model intercept) generates `/drop/<user>?t=<drop_token>&s=<S>`, carrying the exact
     `session_id`.
   - Approving an upload (or re-dropping an already-approved file matching by SHA-256) automatically pins that upload's
     dataset(s) to `sessions[S]` (or `active_session` if `s` was omitted) and updates `active_scope.json`.
   - Every "Already tokenized" card on `/drop` and in `/lockstock/app` gets an explicit **"Use in this chat"** button
     (and an **`x` unpin** chip in `/lockstock/app`), plus a **"Hide from list"** / archive option for stale files.

---

## 4. Assumptions, Storage Semantics & Known Edge Cases

1. **Edited files with the same filename:**
   - Today `ws.add()` keys folders by `sha256(bytes)[:12]`. Re-uploading an *identical* file hits the existing folder
     and skips review; uploading an *edited* file creates a new folder (new hash, same filename) so old published minis
     pointing to the old hash do not break. Both exist on disk; only the newly approved version is pinned to the current
     chat. (We should display a short upload date/time on `/drop` cards so two versions with the same filename are easy
     to tell apart.)
2. **`vault/session.json` growth:**
   - `vault/session.json` stays append-only per user so old dashboards (`/m/...`) can always unmask their codes when
     reopened later, and the same person across files gets a consistent code.
   - At ~50 bytes/entry, 10,000 hidden values is ~0.5 MB on disk. Because outbound chat redaction ONLY loads values from
     `active_scope` (the current chat's pinned files), `vault/session.json` size does **not** cause false masking or
     slowdowns in unrelated chats.
3. **Simultaneous Desktop chats (known remaining limit on Desktop):**
   - `/v1/messages` carries `session_id`, but `/mcp/<secret>` currently receives no `session_id` from Desktop unless we
     also issue an `Mcp-Session-Id` header on `initialize` (to be verified whether Desktop creates one MCP connection
     per chat or shares one across the app). If a single user actively runs *two* Desktop chats at the exact same second,
     `active_session` follows the most recent `/v1/messages` call.
   - For sequential Desktop use (new chat -> upload -> switch back to old chat -> start another new chat), `session_id`
     isolation is exact.
   - In **`/lockstock/app`**, every tool call executes inside `_handle_chat` with the explicit `chat_id`, so even
     simultaneous tabs are 100% isolated.
4. **If Claude Desktop ever changes `metadata.user_id` format:**
   - Fall back cleanly: if `session_id` is absent on a real chat turn (`len(messages) >= 1` and not title-gen), treat
     `prior_assistant_turns == 0` as a new session key (`"default"` reset to `[]`).
5. **Upload-before-new-chat flow:**
   - No special `used` flag is needed. If a user uploads a file on `/drop` *before* clicking New Chat, the new chat
     starts empty (`[]`), redirects them to `/drop`, and they click **"Use in this chat"** once (zero re-upload, zero
     re-review).

---

## 5. Planned Verification (Once Approved)

- Unit test in `tests/test_gateway.py`:
  1. Chat A (`session_id = s1`) approves file 1 -> `io_files` returns `[file 1]`, `io_read(file 1)` succeeds, `active_scope` has file 1 only.
  2. Chat B (`session_id = s2`) starts -> `io_files` returns `[]`, `io_read(file 1)` is hard-rejected (`not attached to this chat`), `active_scope` is empty (hidden terms from file 1 are NOT masked in Chat B).
  3. Chat B mentions `file2.xlsx` before uploading -> gateway short-circuits with `/drop/...&s=s2` without calling upstream (`SENT` unchanged).
  4. User approves `file2.xlsx` with `&s=s2` -> Chat B sees ONLY `file2.xlsx` (and passing `"file2"` as dataset resolves safely to the single pinned dataset).
  5. User switches back to Chat A (`session_id = s1`) -> `io_files` and `active_scope` automatically switch back to `[file 1]`.
  6. Same isolation verified across two chats in `/lockstock/app` (`chat_1` vs `chat_2`).
