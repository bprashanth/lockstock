# Handoff: Scoped Vault, 3-Class Column Model, and Drop Page Collections UI

**Date:** 2026-12-03 (IST)
**Repos touched (all local commits, NOT pushed):**
- `lockstock` (`master`)
- `../io` (`acumen_v0`)

---

## 1. What Was Built in This Iteration

This handoff covers the full chain of changes since the slow-chat incident, culminating in the Scoped Vault, 3-Class Column Model, and Drop Page Tokenized Collections UI.

### A. Scoped Vault (collection-isolated free-text hunting)
- **Problem:** A user's `vault/session.json` accumulates coded values from every spreadsheet ever uploaded. Without scoping, an old dataset's places/names collide with unrelated words in a later session.
- **Design:**
  - `../io/desktop/lib/privacy.py`: Added `get_scope(data_dir)` and `set_scope(data_dir, files)` persisted in `<workspace>/active_scope.json`.
  - Updated `schema_terms()`, `active_vault()`, `code_index()`, and `proxy_vault()` to accept/read `active_scope.json`.
  - Out-of-scope file values (`stale = out_of_scope - active`) stay dormant in `vault/session.json` so old dashboards, exports, and pasted codes still rehydrate via `self.full.rehydrate` in `ccproxy.py`, while never colliding with the active chat's free-text hunting.
  - Counters are deep-copied from `session.json` into the scoped vault so newly discovered chat entities mint strictly monotonic codes and never overwrite dormant codes.
  - When `active_scope.json` is absent (standalone `../io` desktop usage), all behavior falls back to unscoped mode, preserving 100% compatibility with `../io`'s existing test suite.
  - `../io/desktop/lib/ccproxy.py`: `Transformer.refresh()` includes `active_scope.json` bytes in its cache signature so switching collections invalidates the mask cache immediately.
  - `lockstock/gateway/ioservice.py`:
    - `Workspace.add(filename, data, collection=None)` persists a `collection` ID in `meta.json` (sent via `X-IO-Collection` on multi-file/folder uploads; defaults to the dataset ID for single uploads).
    - `Workspace.approve()` sets `active_scope.json` to the approved file's collection (`merge=False`).
    - `Workspace.describe()` and `Workspace.query(mask=True)` merge the referenced dataset's collection into `active_scope.json` (`merge=True`) if the user reaches back to an older file.
    - `Workspace._state()` tracks `active_scope.json` mtime for query/describe cache invalidation.

### B. 3-Class Column Model (NIST SP 800-188 / ISO 20889)
- **Classification (`column_tier()` in `../io/desktop/lib/privacy.py`):**
  1. `direct_id`: directly identifies a person (names, phones, emails, addresses, Aadhaar/PAN/account/IDs). Hidden by default with stable tokens and actively guarded.
  2. `quasi_id`: indirect/contextual attributes (village, district, org, DOB, category, lookup sheets like `_lists`). Non-geo `quasi_id` columns stay **visible by default** in the Review UI with a slate `quasi-id: click to hide` indicator so users do not over-redact, while one click hides them. Lat/long columns default to **Donut geomasking (0.5-2 km)** with a click popover offering **Donut vs Synthetic vs Show**. Free-text note columns (e.g. `Field notes`) remain hidden by default because they can embed names/phones.
  3. `sensitive_measure`: numeric or currency measures (income, salary, payout, balance, amount, etc.). When hidden, SQL sees synthetic numbers of matching shape (`model_frames`), exports/dashboards run on real numbers, and in scoped Lockstock mode `sensitive_measure` values stay out of global free-text hunting (`active_vault` and `proxy_vault`).
- **Surfaced everywhere:**
  - Review UI (`gateway/ioservice.py`): crisp one-line labels and copy (no walls of text on drop/loading/review/done screens; plain `<-` links instead of Unicode arrows).
  - `meta.json`: records `consent.tiers` on approval.
  - `io_read` (`Workspace.describe()`): includes `'tier'` on every column entry.

### C. Drop Page "Already tokenized" Collections UI + Edit Flow
- **`/drop/<user>?t=...` (`gateway/ioservice.py`):**
  - Renders an **Already tokenized** section below the drop zone / folder picker.
  - Each collection displays as a `132px x 132px` rounded square card in the dark-grey/warm-orange theme:
    - **1-file collection:** single card (`CSV` / `XLSX` badge, filename, hidden column count). Clicking opens `/consent/<user>/<ds>?t=...&edit=1` directly.
    - **Multi-file collection:** stacked card showing only protruding rounded borders behind the front card (1 border peeking for 2 files, 2 borders peeking for 3+ files; `.cwrap` wrapper prevents CSS stacking-context inversion on hover). Clicking opens an inline drawer above the grid listing every file in that collection (click any file to update, or click **Review all N** to step through all files).
- **Editing saved decisions (`/consent/<user>/<ds>?t=...&edit=1`):**
  - `handle_public()` permits `GET` with `edit=1` on already-approved datasets.
  - `consent_page(..., editing=True, drop_url=...)` pre-loads saved `hidden` columns and `geo_modes`, shows `<- Files` back link and **Update choices** button.
  - Submitting saves updated choices, refreshes `active_scope.json` / caches, and shows `Choices updated. Go back to Claude.` with a `<- Back to files` link.

### D. Earlier Commits Included in This Branch
- **Catalog / Code / Data separation + Performance (`cc95edc`, `dc3d36a4`):**
  - Two-tier free-text vault (meta sheets `_lists` and generic words stay cell-local), cached matchers, read-only `/v1/messages/count_tokens` served locally, immutable history ledger + certified tool results, fast `io_files`, compact `io_read(tables=[...])`, schema-aware SQL errors + 3-strike loop breaker, `model_frames` synthetic-number security fix.
- **Human-in-the-loop doubtful PII + no blind chat fuzzy (`fdf47bb`, `eff47502`, `0a73ea3a`):**
  - Removed blind fuzzy matching in `ccproxy.py` (`fuzzy=False`).
  - Added `find_doubtful_pii()` (partial names, single-word surname typos like `deakmukh` -> `Deshmukh`, fuzzy place typos, uncertain NER) + `screen_doubtful_pii()` in `gateway/gateway.py` + `pii_choices.json["allowed"]`.
  - Added `docs/LIMITATIONS.md` (linked from `README.md`) and organized `todos/` into `p1/`, `p2/`, `p3/`.
- **Donut vs Synthetic geo picker (`854f7a3`):**
  - Lat/long columns default to Donut (0.5-2 km) with click popover to switch to Synthetic or Show.
- **Doc hygiene (`de75906`):**
  - Removed tester name from all docs and filenames; replaced middle dots and em-dashes with `:` and `-`.

---

## 2. Verification Done

### Automated Tests (all green)
- `lockstock`: `.venv/bin/python -m unittest tests/test_gateway.py` -> **30/30 passed**
  - Including `test_29_lat_long_defaults_to_donut_and_supports_synthetic_mode`
  - Including `test_30_scoped_vault_three_class_and_drop_collections_edit`
- `../io/desktop`: `(cd ../io/desktop && .venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py -q)` -> **122/122 passed**
  - Including `test_column_tier_three_class_model`
  - Including `test_scoped_vault_isolates_collections_and_keeps_full_restore`
  - Including `test_scoped_vault_refresh_and_old_code_rehydrate`

### Live Gateway + Real Browser Visual Verification (Playwright Chromium)
- Restarted live gateway (`127.0.0.1:8871`, `/health` returns `{"ok": true}`).
- Verified end-to-end against synthetic test account `e2e` and visually inspected every screenshot (archived outside Git at `~/lockstock-data/shots/2026-12-03-scoped-vault/`):
  - `01-drop-collections.png`: drop zone + **Already tokenized** grid showing single cards, 2-file stacked card (1 border behind), and 3-file stacked card (2 borders behind).
  - `02-drop-multi-drawer.png`: clicking the 3-file stacked card highlights card + behind borders in warm orange and opens the collection drawer above the grid with individual file links and **Review all 3**.
  - `03-edit-decision-3class.png`: clicking a card opens `?edit=1` showing `<- Files`, 3-class labels (`direct id`, `quasi-id`, `quasi-id: donut (0.5-2 km)`, `sensitive measure: synthetic`), saved selections, and **Update choices**.
  - `04-edit-toggled-village.png`: unhiding `Village` updates column styling and hidden count cleanly.
  - `05-edit-updated-done.png`: submitting displays `Choices updated. Go back to Claude.` and `<- Back to files`.

### What Was NOT Checked Yet (for the next agent)
1. **Live idli-remote chat run on the newest scoped-vault build:** Unit tests exercise `/v1/messages` with the fake upstream and verified scope isolation + old-code restore, and Playwright verified the live gateway's browser UI. A full interactive Claude Desktop (`DISPLAY=:50`, synthetic account `e2e`) multi-collection chat run against live `idli-remote` has not yet been re-run after this final commit.
2. **Editing an already-approved dataset mid-conversation:** Verify in live Claude Desktop that editing a file from `/drop` (e.g., unhiding `Village` or switching a geo column from Donut to Synthetic) immediately invalidates `io_execute` / `io_read` caches on the next MCP tool call and reflects the new masking choice cleanly.
3. **Interactive doubt-confirmation loop in Claude Desktop:** Confirm that typing a partial/typo surname (`deakmukh`) triggers the confirmation prompt cleanly in the desktop client and persists allow/mask choices into `pii_choices.json`.

---

## 3. Open Todos & Next Steps for the Next Agent

Check `todos/` in priority order:
- **`todos/p1/fuzzy-and-partial-name-matching.md`** and **`todos/p1/what-counts-as-distinctive.md`**: Review whether the implemented human-in-the-loop confirmation (`find_doubtful_pii` + `screen_doubtful_pii`), scoped vault, and 3-class model close these items or leave remaining edge cases (e.g., user-configurable custom blocklist/allowlist UI).
- **`todos/p2/codes-in-thinking-summary.md`**: Thinking summaries can show raw codes; decide if worth rehydrating or leaving as-is.
- **`todos/p2/cold-mask-cost.md`**: Profile cold-start masking cost on large multi-sheet workbooks (50k+ rows).
- **`todos/p3/README.md`**: Longer-term hardening backlog (synthetic statistical fidelity, differential privacy bounds, collection rename/delete UI).

---

## 4. Constraints & Conventions to Keep

- **Punctuation & UI copy:** Never use middle dots, em-dashes, or Unicode arrow symbols anywhere in UI, docs, or replies. Use `:`, `-`, and plain `<-` instead. Keep UI copy concise (one short line; never over-explain on loading/drop/review/done screens).
- **Privacy & Git:** Never commit real tester names, tokens, OAuth files, chat/email contents, phone numbers, or `.duckdb` files. Never touch real tester folders or `../silo-signal-desktop`. Do not stage untracked `.prompts/questions_redesign_v1.md`.
- **Naming:** Plain words; refer to the upstream provider as `idli-remote`.
- **Git workflow:** Commit locally only; **never push** without explicit user instruction. Keep both `lockstock` and `../io` test suites passing before committing.
