# Handoff: State of Lockstock After Dec 3-7 Claude Code Iteration & GitHub Push

**Date:** 2026-12-07 21:25 IST
**Audience:** Next engineering agent picking up `lockstock` (and its sibling privacy library `../io`)

---

## 1. Current Repo & Deployment State

- **`lockstock`** (`/home/beeps/src/github.com/bprashanth/lockstock`):
  - Branch `master` tracks `origin/main` at `https://github.com/bprashanth/lockstock.git` (pushed clean on 2026-12-07 at `16474b9`, 14.6 MiB).
  - Full 52-commit history was rewritten (`declaude` equivalent + `git filter-branch`) to remove all `Co-Authored-By` / `Claude-Session` trailers, all debug/tester names, and real workbook screenshots before pushing.
  - `.gitignore` now blocks secrets, keys, per-user configs (`io-*.json`), live logs (`*.jsonl`, `*.log`, `*.out`), DuckDB/SQLite files, `.prompts/`, `bench/out/`, and real `.xlsx` files (keeping only `!tests/fixtures/household_survey.xlsx`).
  - `README.md` documents all on-disk runtime state and live log locations.
  - Tests: `.venv/bin/python -m unittest tests/test_gateway.py` -> **37/37 passing**.
- **`../io`** (`/home/beeps/src/github.com/bprashanth/io`, branch `acumen_v0`, HEAD `9e4344bc`):
  - **IMPORTANT:** Contains ~22 local commits (from Dec 2 through Dec 7) that `lockstock` directly relies on. They are **not yet pushed** to `../io`'s remote.
  - Tests: `(cd ../io/desktop && .venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py -q)` (note: `tests/test_maskcopy.py` had 1 pre-existing failure noted in the Dec 5 chronology).
- **Live gateway:** Running on `127.0.0.1:8871` (`/health` -> `{"ok": true}`), exposed at `https://silo.idli.cc/lockstock` behind Cloudflare Access.
  - Restart: `setsid bash gateway/ctl.sh restart`
  - Issue a user config: `bash gateway/ctl.sh config <name> <budget_usd>` (writes `~/lockstock-data/run/io-<name>.json`).

---

## 2. Audit of Changes Landed by Claude Code (Dec 3-7)

Between 2026-12-03 night and 2026-12-07 morning, Claude Code ran an adaptive weakness-search benchmark over 344 unique real workbook layouts (`../io` + `../totalrecall`), 150+ adversarial synthetic workbooks, and the held-out `../idli-bench` suite (67 files, 64 questions), landing 22 commits in `lockstock` and 18 commits in `../io`.

### A. Adaptive Benchmark Suite (`bench/`)
- Built a full weakness-search harness in `bench/` (documented in [bench/README.md](../bench/README.md)):
  - `corpus.py`: indexes distinct layouts across `../io` and `../totalrecall` (344 layouts).
  - `gen.py`: generates adversarial multi-axis synthetic workbooks (linked sheets, multilingual headings/notes, totals rows, names-as-headings, distractors).
  - `tier0.py` + `run_round.py`: headless end-to-end checks (`leak`, `planted_leak`, `overcoded`, `planted_coded`, `ident_coded`, `overhidden`, `join`, `sql`, `slow`, `crash`, `hard_visible`) using the exact Review UI defaults (`ioservice.review_defaults`).
  - `tier2.py` + `run_chats.py`: live DeepSeek chats through the gateway (single-turn and `--followup` two-turn), scored against pandas ground truth and wire leak checks.
  - `idli.py`: compares answers on `../idli-bench` **with vs without hiding** to measure the accuracy cost of privacy coding (64 questions: no statistically significant coding penalty above run-to-run variance).
- **Measured impact (Dec 3 -> Dec 4 overnight):**
  - Real corpus files failing any check (344 layouts): **82 -> 13** (11 timing only; **0 leaks**, **0 coded identifiers**).
  - Synthetic workbooks failing (150): **87 -> 20** (all within two documented limits in `docs/LIMITATIONS.md`).
  - Linked-sheet joins on hidden keys: **51/51 exact match**.
  - Live DeepSeek chats: **48/49 single-turn**, **25/25 two-turn**, **0 of 3,321 hidden values on the wire**.
  - 18-sheet stress workbook in real Desktop: **~40 min -> 58 s**.

### B. Privacy Precision & Recall Upgrades (`../io` + `lockstock`)
- **Saved tiers & canonical review defaults (`lockstock 09b5161, ac80679, c1104b6`; `io 56b0c4cf`):** Chat vault now reads the tiers persisted at approval time instead of re-guessing without the scanner. `ioservice.review_defaults()` is the single source of truth shared by the Review UI and `bench/tier0.py`.
- **No more false leaks or over-redactions (`io 111f46d4, cc565696, 4b351da4, d0a8e3c9, 2275ea3f, 01ab8e46, cd21afc4`; `lockstock 995d56a, 8c508eb`):**
  - Only real vault codes pass through; values shaped like codes (e.g. `pay_86289291552`) are now properly masked.
  - Shown-column values (including lookup sheets), headings, sheet names, and filenames are shielded from chat NER and doubtful-PII prompts (and doubtful-PII skips ordinary lowercase words like `publish` or `small`).
  - Leak check ignores Anthropic Messages API structural keys (e.g. a hidden cell `'Role'` no longer blocks every turn).
  - UUIDs no longer match Aadhaar; coordinate decimals no longer match phone numbers.
- **Multilingual & messy-data coverage (`io 9022818c, 1e916399, 5feb5f70, a69060eb, bbaec24a, fd1a0a3e, 20d78108, 9e4344bc`; `lockstock 71205b3, f289965`):**
  - Names under Hindi/Marathi/Kannada/Tamil headings, ALL-CAPS names, and Indian-script free-text notes are now caught (explicit name-heading recall **56% -> 100%**).
  - Counts under people words (`Farmers trained`, `No. of HH`), Title Case phrases (`Water Structures`), Kobo/ODK `name` field columns, and budget `Account head` / `Head of account` columns are no longer over-hidden.
  - Phone/Aadhaar/ID numbers are keyed by canonical digits (so `+91 98220-14477`, `09822014477`, and `9822014477` get **one shared code** across sheets/files).
  - CSV reader now handles UTF-16 and `;`, `\t`, `|` delimiters.
  - Gateway appends a 1-line best-effort caveat whenever an answer queries a hidden name/place/address column (because spelling variants get distinct codes).

### C. Performance Upgrades (`../io` + `lockstock`)
- **`KnownIndex` first-word matcher (`io e39e8f48`):** Replaced the single giant alternation regex with a first-word index (verified 0 diffs across 35,455 corpus texts via `bench/diff_matcher.py`). Preview on a 16,071-row file dropped **36 s -> 2.1 s**; `io_read` dropped **25 s -> 3.8 s**.
- **8-column parallel classification (`io fc181946`):** ~3x faster suggestion scan on wide sheets.
- **CSV table aliasing (`lockstock bf46786`):** CSV tables now answer to both `csv` and their filename slug.

### D. Sheet Layout Hints & Block Tabs (`gateway/layout.py`, Dec 7)
- Triggered by a 404-column survey workbook (`lipok.xlsx`) that had 24 data rows, a totals/split block in rows 28-30, and a side table in rows 31-53 (labels in rows 28-30 turned 65 cost columns into text so `SUM` failed and DeepSeek took 67 queries):
  - **SQL number cleaning (`layout.sql_frame`):** Number columns with a few digit-free labels (`NA`, `-`, `seed`) are cast as numeric in SQL with those labels as `NULL` (values containing digits like `Rs 8,500` or `12A` remain text).
  - **Formula inspection (`layout.formulas`):** Reads Excel formulas via `openpyxl` (positions only, quoted text coded) to report `computed_columns` and `totals_rows` in `io_read`.
  - **Bottom blocks as Review tabs (`layout.blocks`, `layout.split`, `af6cf4d`):** Guessed blocks below the main table appear as dashed `"?"` tabs on the Review page with a `"Separate table"` button and original Excel column letters/row numbers. Unconfirmed -> sent as before; confirmed -> split into its own SQL table.
  - **Repeated heading rows (`layout.drop_repeated_headings`, `7cc2411`):** Rows whose filled cells exactly match the heading row (ignoring trailing spaces/periods, >=2 cells) are dropped on read (146 rows across 20 sheets in corpus + `idli-bench`, all verified real repeated headers).

---

## 3. Critical Review: Architectural Risks & Open Gaps

1. **`../io` is unpushed and unpinned:**
   - `lockstock` on GitHub `main` depends on ~22 unpushed commits in `../io` (`acumen_v0` up to `9e4344bc`). Anyone cloning `lockstock` alone against an older `../io` will break. Decide with the owner whether to push `../io`, vendor the 10 shared library files, or pin a submodule/package commit.
2. **Heuristic creep in `gateway/layout.py` (263 lines):**
   - Documented honestly in [todos/p2/layout-rules-are-small-guesses.md](../todos/p2/layout-rules-are-small-guesses.md) and [docs/LIMITATIONS.md](../docs/LIMITATIONS.md). The four rules (repeated headings, stray labels, bottom blocks, 80% formula thresholds) work cleanly on the 344-layout corpus today, but have cliff thresholds and interact with each other. **Rule for next agent:** do not add more one-off layout rules per file. If layout misses matter, replace them with a single row-outlier distance score confirmed by the user on the Review page.
3. **No browser-only chat UI yet (Intel Mac gap):**
   - The owner asked on Dec 7 whether Lockstock works on the internet without Claude Desktop (Intel Macs have poor Desktop support). Everything except the chat frontend already runs on `https://silo.idli.cc/lockstock` (`/drop`, `/consent`, `/m`, `/x`, `/v1/messages`, `/mcp/<token>`). Today Intel Mac users can use Claude Code CLI against Lockstock, or we can add a lightweight hosted `/chat` page (or wire LibreChat / Open WebUI).
4. **Two benchmark scripts exist:**
   - `bench/` is the primary comprehensive suite (`tier0.py`, `tier2.py`, `corpus.py`, `gen.py`, `idli.py`, `run_round.py`, `run_chats.py`).
   - `scripts/bench_redaction.py` is the earlier lightweight smoke benchmark from Dec 3. Consider keeping it as a fast CI smoke check or folding its assertions into `bench/`.
5. **Remaining P1/P2 todos:**
   - **P1 - People's names as column headings** ([todos/p1/names-as-column-headings.md](../todos/p1/names-as-column-headings.md)): 42/42 synthetic cases leak when a register has one column per person. Full design is already written in the todo; 0 real corpus files hit it yet, so it's documented in `docs/LIMITATIONS.md`.
   - **P2 - Long & wide files still slow** ([todos/p2/slow-long-and-wide-files.md](../todos/p2/slow-long-and-wide-files.md)): 12 of 344 real files exceed latency budgets (16k-130k rows: `io_read` 4-11 s, Preview 2-6 s; 110-150+ cols: check 7-11 s). Directions: code hidden columns by unique value, move `pseudonymise_frame`'s `known_regex` to `KnownIndex`, disk-cache `model_frames`, background suggestions.
   - **P2 - Codes in thinking summary** ([todos/p2/codes-in-thinking-summary.md](../todos/p2/codes-in-thinking-summary.md)).
   - **P1 older todos to audit/close:** `todos/p1/fuzzy-and-partial-name-matching.md` and `todos/p1/what-counts-as-distinctive.md` (largely addressed by Dec 2-5 changes; review and close/trim what's done).

---

## 4. Open Decisions Waiting on the Owner

Ask the owner before changing behavior on these:
1. **Record IDs with an `id` heading** (`visit_id`, `ward_id`): still hidden by default by an older rule (hurts readability, flagged by `bench` over-hidden check). Keep hidden or relax?
2. **Organisation PANs** (4th letter `A`/`T`/`C` vs personal `P`): currently all PANs in shown columns are coded (triggers on 80G receipt files). Keep all PANs coded or narrow to personal `P`?
3. **Browser-only chat UI for Intel Macs / zero-install users:** build a minimal `/chat/<user>?t=...` page inside Lockstock, host Open WebUI / LibreChat, or use Claude Code CLI?
4. **Syncing `../io` (`acumen_v0`):** push `../io` or vendor/pin its shared library so GitHub `lockstock` is self-contained?

---

## 5. Quick Verification Commands & Conventions

```bash
# Unit tests (lockstock: 37 tests)
.venv/bin/python -m unittest tests/test_gateway.py

# Unit tests (io: 124+ tests)
(cd ../io/desktop && .venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py -q)

# Quick smoke benchmark
.venv/bin/python scripts/bench_redaction.py

# Full corpus / synthetic weakness bench (see bench/README.md)
.venv/bin/python bench/run_round.py r-check corpus --procs 4

# Live gateway health & restart
curl -sf http://127.0.0.1:8871/health
setsid bash gateway/ctl.sh restart
```

### Conventions to Follow Strictly
- **Git hygiene:** Run `declaude` before pushing (now works automatically since `master` tracks `origin/main`). Never push without explicit user instruction. Never commit live logs, `bench/out/`, `.prompts/`, real user configs, or real spreadsheets/names.
- **Punctuation & UI copy:** Never use middle dots, em-dashes, en-dashes, or Unicode arrow symbols in UI, docs, or replies. Use `:`, `-`, and plain `<-` / `->`. Keep UI copy to one short line.
- **Naming:** Plain words; refer to the upstream provider as `idli-remote`.
- **Safety:** Never touch real user folders under `~/lockstock-data/<person>/` (use synthetic accounts like `e2e` or `bench*`) and never touch `../silo-signal-desktop`.
