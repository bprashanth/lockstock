# Handoff: Tester 40-Minute Incident - Confirmed Diagnosis, Architectural Fixes, E2E Verification, and Review Checklist for Claude

Date: 2026-12-02 (IST)  
Full design specifications: [`proposals/README.md`](../proposals/README.md) (`01` through `04`).

---

## 1. Confirmed & Corrected Findings (Tester Evidence)

Every finding from [`handoff/2026-12-02-tester-slow-chat.md`](2026-12-02-tester-slow-chat.md) was verified on a scratch copy of the tester's workspace (`~/lockstock-data/<tester>/` was never modified). Four root causes turned out to be deeper than initially suspected:

1. **`NAME_1237` (`"vles"`) did NOT come from the spreadsheet's hidden columns.**
   - `io_read` returned 120,598 characters. Claude Desktop then called `POST /v1/messages/count_tokens` (`05:47:38 UTC`) with a single synthetic `role: user` message containing the entire 120 KB `io_read` JSON.
   - Because `ccproxy` treated `/v1/messages/count_tokens` like `/v1/messages`, that single message hit `i == last_user`, running the remote NER scanner over 120 KB of JSON schema.
   - The NER scanner tagged `"vles"` (inside `"vles.loginMethod"` / `"table": "vles"`) as `person_name` (`NAME_1237`), **persisted it into `vault/session.json`**, invalidated the proxy's mask cache, spent 42.5 s masking the 120 KB payload, and then got **404** from idli-remote anyway.
2. **the tester's real question was destroyed by multi-word fuzzy matching.**
   - Before the vault existed (`d942cfb0...json`), The tester asked: *"which area has the most number of affiliated organisations"*.
   - After approval, `"of affiliated organisations"` fuzzy-matched `PLACE_850` (`"Dvara - Affiliated organisation"`) via `difflib` 0.85, so the model read: *"which area has the most number PLACE_850"*.
   - The model actually queried `affiliated_organisations` by state at `msg[45]` (getting the true answer: Andhra Pradesh 6, Himachal Pradesh 5, Madhya Pradesh 5…) - and kept going for 30+ minutes because her question no longer said "affiliated organisations".
3. **The proxy gaslit the model into the 56-query loop.**
   - At `msg[42]`, the model deduced the 4-letter table was `vles` and ran `FROM vles`, which succeeded (Odisha: 344).
   - On the very next request, `ccproxy` re-coded the model's *own* past `tool_use` SQL in history from `FROM vles` to `FROM NAME_1237` (because `ioservice` used `active_vault` while `ccproxy` used `proxy_vault`, which forced `NAME_*` back in).
   - Now the model's context literally showed `FROM NAME_1237` succeeding at `msg[42]`, so it copy-pasted `FROM NAME_1237` **56 times**.
4. **`io_files` silently ran `describe()` and threw it away (88.8 s wasted).**
   - `ioservice.api` (`GET /datasets`) called `status(ws, ds, ...)` → `ws.describe(ds)` (**88.8 s**), then stripped every key except `dataset`, `file`, `approved`. Then `io_read` called `ws.describe(ds)` a second time (**86.0 s**, uncached) - **175 s** before the first SQL query.
5. **The 23-minute gap (`05:56:17` → `06:19:07 UTC`) was client-side, not a gateway hang.**
   - Comparing `gateway.jsonl` (start timestamp) against `usage.jsonl` (completion timestamp) proves request `#135` started at `05:56:06` and finished cleanly in `10.9 s` at `05:56:17` (1,059 output tokens, status 200).
   - Zero requests arrived at the gateway for 22m 50s. At `06:19:07`, Desktop re-sent the exact same 109-message payload (`128,741` bytes, `cache_read_input_tokens: 0`), pointing to laptop sleep, a dropped SSE connection, or a manual Retry.
6. **Two bonus bugs caught during diagnosis & visual human testing:**
   - `UsageTap` in `gateway/gateway.py` lacked `.closed` and `.close()`, writing an `AttributeError` traceback to `~/lockstock-data/run/gateway.out` on every `/v1/messages` request (~5,300 lines).
   - **Real privacy leak caught in the Preview screenshot (`05-preview-affiliated.png`):** `Workspace.model_frames` stripped *all* non-digit characters (`r'[^0-9.\-]'`) when checking for currency strings, so numbered organisation names like `"Sahyadri Collective 02"` parsed as numeric `02` and kept `"Sahyadri Collective "` **in clear text** (`"Sahyadri Collective 46"`), while `"Mobile number *"` became fabricated 10-digit phone numbers instead of `PHONE_*` codes.

---

## 2. Exact Time Attribution (Tester: 05:38:02 → 06:20:55 UTC, ~42.9 min)

| Bucket | Wall Time | Evidence |
|---|---:|---|
| Initial turn (`io_files` empty + `io_add_file` + title) | 31 s | `gateway.jsonl` #10-#15 |
| Human file drop, review & approve | 331 s (5.5 m) | `meta.json` added `05:39:20`, approved `05:43:37`, `"done"` `05:44:04` |
| Cold mask #1 after vault seeded (5,675 values) | 36 s | `gateway.jsonl` #16 (`dur=35.5 s`) |
| `io_files` running `describe()` and discarding it | **89 s** | `gateway.jsonl` #17 (`05:44:40` → `05:46:08`) |
| `io_read` running `describe()` a second time | **86 s** | `gateway.jsonl` #19 (`05:46:12` → `05:47:38`) |
| `count_tokens` (404 + NER vault poison) + cold mask #2 | **76 s** | `#20` (`42.5 s`) + `#21` (`33.4 s`) |
| Useful exploration (`Read`/`Glob` chunks + first ~12 SQLs) | ~120 s | `05:48:54` → `~05:51` (answer reached at `msg[45]`) |
| Failed-query gaslighting loop (pre- + post-gap) | **~430 s (7.2 m)** | 56 `NAME_1237` + 2 `PLACE_869` + 5 other failures across ~47 model calls |
| Client-side gap (`05:56:17` → `06:19:07`) | 1,370 s (22.8 m) | Zero gateway traffic; exact 109-message retry at `#136` |
| **Total** | **~2,573 s (42.9 m)** | Active machine/model spinning (excl. human review & sleep gap): **~14.5 min** |

---

## 3. Architectural Changes Implemented

Full design rationale is documented in [`proposals/`](../proposals/README.md).

### In `../io` (`desktop/lib/`)
- **`privacy_engine/pseudonymize.py`:** Monotonic `_ver` counter on `PseudonymMap` incremented on `token()` and `refresh()` for O(1) cache invalidation.
- **`privacy.py`:**
  - Cached compiled exact patterns (`_known_patterns`), fuzzy matchers (`_fuzzy_candidates`), kept sets (`_kept_set`), and `leak_patterns` per vault revision on `PseudonymMap`; eliminated redundant `known_regex` re-scans in `_redact` (`_apply_spans`).
  - Two-tier free-text hunt policy in `active_vault` and `proxy_vault`: cell-level masking still codes every cell of every hidden column, while lookup/meta sheets (`_lists`, `_about`), non-cell catalog schema identifiers (`schema_terms`), and generic boolean/form words (`NON_DISTINCTIVE`: `yes`, `no`, `self`, `mobile`, `email`, etc.) stay cell-local. Hard structured validators (phone, email, Aadhaar, PAN, etc.) are never exempted.
  - Bounded fuzzy matching (`fuzzy=True` default, `fuzzy=False` for structured DB outputs): restricted to `NAME_`/`PLACE_`/`ADDRESS_`, requires matching word count (blocks `"then I"` → `"Theni"`), requires word-by-word similarity ≥ 0.75 for multi-word phrases (blocks `"of affiliated organisations"` → `"Dvara - Affiliated organisation"`), and first/last character agreement for single words (preserves `"yearwada"` → `"Yerawada"`).
- **`ccproxy.py`:**
  - Read-only `outbound(body, readonly=True)` for `/v1/messages/count_tokens` (never calls `Scanner`, never mutates `vault/session.json`, never bumps `revision` or clears cache).
  - Scanner never mints codes for non-identifier schema terms, `NON_DISTINCTIVE` words, or user-approved `pii_choices.json["allowed"]` terms.
  - **No blind fuzzy matching on chat traffic** (`fuzzy=False` everywhere in `ccproxy.py`); non-exact matches are surfaced to the human via `privacy.find_doubtful_pii()` instead of silently rewritten.
  - **Immutable History Ledger** (`assistant_text_ledger`, `tool_use_ledger`, `certified_results`) populated by `SSE`, non-streaming `restore`, and `Proxy.certify_tool_result()`; replayed verbatim on subsequent turns with fail-closed `known_leaks` verification.

### In `lockstock` (`gateway/`, `docs/`, `todos/`)
- **`gateway/gateway.py`:**
  - Local `/v1/messages/count_tokens` responder (<1 ms, zero NER, zero upstream 404).
  - **Human-in-the-loop confirmation for doubtful/non-exact PII** (`screen_doubtful_pii`): pauses with a plain-English `Quick privacy check before I send this:` prompt for close spellings, partial name words (e.g. `"Deshmukh"`), and single-word/uncertain NER hits (`yes` to hide with codes and proceed, `no` to send as written and remember). Exact matches, hard validators, and confident multi-word names still auto-mask silently.
  - Added `closed` and `close()` to `UsageTap` (eliminates `gateway.out` traceback spam).
  - Structured timing & MCP telemetry in `gateway.jsonl` (`duration_ms`, `rpc_method`, `tool`, `is_error`, `error_kind`).
- **`docs/LIMITATIONS.md` & `todos/p1|p2|p3/`:** Added sparing user-facing limitations doc linked from `README.md`, reorganized `todos/` into `p1/`, `p2/`, `p3/` subdirectories, and added `todos/p1/fuzzy-and-partial-name-matching.md`.
- **`gateway/ioservice.py`:**
  - `status(..., include_schema=False)` for `GET /datasets` (`io_files`): drops `io_files` from **88.8 s → 0.15 ms**.
  - Cached two-level `describe(ds, tables=None)`: compact catalog (`summary_only=True`, no `sample_rows`/histograms) for large multi-sheet workbooks (>3 sheets or >40 columns), full profiles + samples on `tables=[...]` or small workbooks.
  - Exact-only `mask_value(..., fuzzy=False)` and catalog-query bypass (`_is_catalog_query`) so `information_schema.tables` / `duckdb_tables()` / `SHOW` / `DESCRIBE` never mask table or column names.
  - Self-healing schema-aware SQL errors (`CatalogException` calls out privacy codes like `NAME_999` and lists unmasked `Available tables`; `BinderException` lists `Available columns`).
  - Fixed `model_frames` synthetic-number bug: identifier/name/place/phone columns stay pseudonym codes (`PLACE_*`, `PHONE_*`), and currency parsing only matches genuine numeric/currency formats (never `"Sahyadri Collective 02"`).
- **`gateway/hosted_mcp.py`:**
  - Added `tables` parameter to `io_read` schema.
  - Certifies every IO `tools/call` text result with `gw.proxy(user).certify_tool_result(text)`.
  - 3-strike consecutive identical-error loop breaker (`LOOP DETECTED`) on `io_execute`, reset on any successful query.
  - Returns RPC telemetry metadata for `gateway.jsonl`.

---

## 4. Measured Benchmarks & Real Desktop E2E Verification

### A. Unit & Regression Suites
- `lockstock`: `.venv/bin/python -m unittest tests/test_gateway.py` → **27/27 passed** (added `test_24` through `test_27`).
- `../io/desktop`: `.venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py` → **117/117 passed** (added 4 new regression tests).

### B. Benchmark on Scratch Copy of the tester's 18-Sheet Workspace (`/tmp/tester-diag/tester-ws`)

| Metric | Before | After |
|---|---:|---:|
| `io_files` (`GET /datasets`) | 88,800 ms | **0.15 ms** |
| `io_read` cold / warm | 87,000 ms / 79,000 ms | **7,349 ms / 0.02 ms** |
| `io_read` size (18 sheets, 340 cols) | 120,707 chars (spilled to disk) | **19,502 chars** (compact catalog) |
| `io_read(tables=['affiliated_organisations'])` | N/A | **896 ms cold / 0.03 ms warm** (8,775 chars) |
| `_redact("Training of farmers", fuzzy=False)` | 127.7 ms / call | **0.85 ms / call** (150× faster) |
| `information_schema.tables` | `NAME_1237`, `PLACE_869` | Exact `vles`, `innovators`, all 18 real names |
| the tester's question after redaction | `...most number PLACE_850` | **Exact original question, uncorrupted** |

### C. Live Stock Claude Desktop End-to-End Test (Human Flow + Screenshots)
Tested on the live headless Claude Desktop (`DISPLAY=:50`, synthetic test account `e2e`) against a newly built **10-sheet synthetic Excel workbook** (`rural_network_synthetic.xlsx`) containing all of the tester's traps (`_lists` with `Theni`/`Mobile`/`Yes`/`Self`, `Affiliated Organisations` with `"Kaveri - Affiliated organisation"` & `"Innovator"`, `VLEs` with `"Bengali"`, `Innovators`, 6 extra sheets).

Screenshots saved locally in `~/lockstock-data/shots/2026-12-02-tester-fixes/` (kept out of Git):
- `02-got-drop-link.png` - Turn 1 (`18 s`): `io_files` took **2 ms**, `io_add_file` took **6 ms**, real drop link restored on screen.
- `04-review-affiliated.png` / `05-preview-affiliated.png` - Browser drop + privacy review (`14.9 s`) + Preview (`1.3 s`) + Approve (`1.3 s`); visual inspection of `05-preview-affiliated.png` caught the `model_frames` synthetic-number leak on `"Sahyadri Collective 02"` and `"Mobile number *"`.
- `07-answered-turn1.png` - `"done"` to complete accurate answer in **25 s** (`io_files` **1 ms**, `io_read` **885 ms**, 4 `io_execute` calls at **41-87 ms** each, **0 failures**, **0 spills**, exact numbers: Andhra Pradesh 18 affiliated organisations, West Bengal 23 VLEs).
- `08-followup-restored.png` - Follow-up turn asking for top 3 organisations with contact names & phones: **18 s** (1 SQL query, 98% prompt cache hit, real hidden org names, contact names, and phone numbers restored cleanly on screen).
- `09-preview-fixed.png` - Visual verification after fixing `model_frames`: `Organisation name *` shows `PLACE_036..055` and `Mobile number *` shows `PHONE_330..349` (zero leaked text prefix, zero fabricated phones).
- **Wire audit:** `python3 tests/audit_wire.py e2e ...` checked **167 forwarded requests** → **0 leaks** across all synthetic names, phones, and organisation names.
- **`gateway.out`:** **0 new tracebacks** after fixing `UsageTap.close()`.

### What Was NOT Checked
- Did not run the tester's real workbook through a live hosted model (owner rule: hosted models see real content only on synthetic test accounts; the tester's workbook was tested locally on a scratch copy without upstream calls).
- Did not test `io_publish` (mini dashboard PWA) or `io_export` (Excel download) visually in Desktop during this session - both are covered by `tests/test_gateway.py` (`test_10`, `test_11`, `test_14`, `test_18`), which passed.
- Did not test concurrent multi-user load or cross-restart ledger persistence (the history ledger is currently in-memory per `Proxy` instance; after a gateway restart it falls back safely to exact-only masking).

---

## 5. Review & Verification Checklist for Claude Before Moving Forward

Before shipping to event laptops or merging `../io` changes, Claude should review and verify:

1. **Review the two-tier vault boundary in `../io/desktop/lib/privacy.py` (`active_vault`, `proxy_vault`, `NON_DISTINCTIVE`, `schema_terms`):**
   - Confirm `_is_meta_sheet` (prefix `_`) matches the intended policy for dropdown/lookup tabs across `io`'s own desktop app as well as `lockstock`.
   - Decide whether to expand or make configurable the visible-column rule from `todos/p1/what-counts-as-distinctive.md` (currently kept strictly as `inactive - active` so `io`'s `test_minisql.py` contract stays 100% intact).
2. **Review `../io/desktop/lib/ccproxy.py` (`assistant_text_ledger`, `tool_use_ledger`, `certified_results`, `readonly=True`):**
   - Audit the fail-closed check (`self._leak_free_text(raw, patterns)` + full `self.transformer.leaks(obj)` gate) for edge cases where a user uploads a second spreadsheet mid-conversation that hides a value already mentioned in an earlier turn.
   - Check whether the ledger should be cleared or re-checked if a user explicitly un-reveals a previously revealed value (currently `known_leaks` re-checks against the current `self.vault` on every ledger hit, which handles this safely).
   - Note: `../io` now has local commits on `acumen_v0` - update the tested `io` commit hash in `lockstock/README.md` once reviewed.
3. **Review `gateway/ioservice.py` (`model_frames`, `describe`, `_is_catalog_query`, SQL error hints):**
   - Double-check `is_num_text` regex on real-world currency formats (`Rs. 4,210`, `INR 12,000`, `-$50.25`, Indian lakh commas like `1,25,000` - note `\d[\d,]*` handles Indian lakh commas!).
   - Verify whether `compact = len(frames) > 3 or total_cols > 40` is the right threshold for event workbooks (18 sheets / 340 cols produced 19.5 KB compact JSON; test a 30-sheet workbook if events have larger ones).
   - Check `mcp/io_mcp.py` (local MCP) if you also want `io_read`'s `tables` parameter exposed there (currently wired in `gateway/hosted_mcp.py` and `ioservice.handle_api` `?tables=a,b`).
4. **Run an end-to-end dashboard (`io_publish`) + export (`io_export`) check in live Desktop:**
   - Upload a multi-sheet synthetic workbook with a hidden currency column and hidden phone/org columns, ask Claude to publish a mini dashboard and export an Excel sheet, and verify real values in the browser mini and downloaded `.xlsx` + 0 leaks via `tests/audit_wire.py`.
5. **Re-run all tests after any follow-up tweaks:**
   - `lockstock`: `.venv/bin/python -m unittest tests/test_gateway.py`
   - `../io/desktop`: `.venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py`
   - Restart live gateway with `setsid bash gateway/ctl.sh restart` and verify `~/lockstock-data/run/gateway.out` stays clean.
