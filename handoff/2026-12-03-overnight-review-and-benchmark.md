# Overnight Agent Handoff: Review, Excel Redaction Benchmark, and End-to-End Desktop Testing

**Date:** 2026-12-03 20:55 IST
**Repos (all commits are LOCAL ONLY - do NOT push unless the user asks):**
- `lockstock` (`master`)
- `../io` (`acumen_v0`)

---

## 1. Recap of Everything Shipped Since 2026-12-02

Use the links below to review the full design and implementation history:

- **Proposals & Architecture:**
  - `proposals/README.md` and `proposals/01` through `04` (catalog/code/data separation, loop breaker, bounded latency)
  - `docs/LIMITATIONS.md` (documented redaction boundaries, linked from `README.md`)
  - Earlier handoffs: `handoff/2026-12-02-tester-findings.md`, `handoff/2026-12-02-tester-slow-chat.md`, `handoff/2026-12-03-scoped-vault-3class-and-ui.md`
  - Chronology logs: `chronology/2026-12-03T1055-scoped-vault-3class-and-collections-ui.md` and `chronology/2026-12-03T2055-regex-split-merged-headers-and-benchmark.md`

- **Key Changes Across `../io` (`acumen_v0`) and `lockstock` (`master`):**
  1. **Catalog / Code / Data separation & Performance:**
     - Two-tier free-text vault (lookup sheets `_lists` and generic words stay cell-local), cached matchers, read-only local `/v1/messages/count_tokens`, immutable history ledger + certified tool results (`../io/desktop/lib/ccproxy.py`).
     - Fast `io_files`, compact `io_read(tables=[...])`, schema-aware SQL errors + 3-strike loop breaker (`gateway/ioservice.py`).
  2. **Human-in-the-loop doubtful PII (no blind chat fuzzy matching):**
     - Removed blind fuzzy matching in `ccproxy.py` (`fuzzy=False`).
     - Added `find_doubtful_pii()` (partial surnames, single-word surname typos like `deakmukh` -> `Deshmukh`, fuzzy place typos, uncertain NER) + `screen_doubtful_pii()` in `gateway/gateway.py` + `pii_choices.json["allowed"]`.
  3. **Scoped Vault (`active_scope.json`):**
     - `get_scope()` / `set_scope()` in `../io/desktop/lib/privacy.py` and `Transformer.refresh()` in `../io/desktop/lib/ccproxy.py`.
     - Out-of-scope file values stay dormant in `vault/session.json` (old dashboards/exports/pasted codes still rehydrate via `self.full.rehydrate`; counters stay monotonic).
  4. **3-Class Column Model (`direct_id`, `quasi_id`, `sensitive_measure`):**
     - `column_tier()` in `../io/desktop/lib/privacy.py` uses GLiNER/validator `detected_class` first, then heading/cell heuristics.
     - Review UI defaults: `direct_id`, `free-text`, and `lat`/`long` (`Donut 0.5-2 km` with click popover for `Donut` vs `Synthetic` vs `Show`) start hidden; non-geo `quasi_id` columns stay **visible by default** with a slate `quasi-id: click to hide` indicator.
     - Fixed 2-decimal synthetic float collision infinite loop (`Weight (kg)` Preview bug) and ensured no `direct_id` column (in any language, e.g. Marathi `मोबाईल नंबर`) ever becomes a synthetic number in `model_frames()`.
  5. **Root-Cause Regex Split (`HARD_REGEXES` vs `CONTEXT_REGEXES`):**
     - `../io/desktop/lib/privacy_engine/detect.py` & `columns.py`: split unconditional `HARD_REGEXES` (`email`, checksummed `aadhaar`, `pan`, `ifsc`, `upi_id`, `phone`, `vehicle_number`, `voter_id`) from `CONTEXT_REGEXES` (`gps`, `dob`).
     - Plain dates (`Visit Date`, chat date ranges) and explicitly shown GPS coordinates are never silently turned into `DOB_001` / `GPS_001`. `dob` only fires when the column heading indicates birth (`dob`, `birth`, `born`, `janma`).
  6. **Standard `openpyxl` Merged Multi-Row Excel Headers (`../io/desktop/lib/filekit.py`):**
     - `_load_xlsx_with_merges()` + `_compose_headers()` read `ws.merged_cells.ranges`, fill spanning header merges, extend vertical merges (`A3:A4 = "Block"`), skip single-cell full-width title banners, and compose `Parent / Child` headers (e.g. `Farm Inputs / pesticides / Expense per year`).
     - Verified on `lipok.xlsx` (404 cols, 70 merged ranges), `school_attendance_nested.xlsx`, `nutrition_review_side_by_side.xlsx`, and `household_survey.xlsx`.
  7. **Drop Page UI & Navigation:**
     - **Already tokenized** section below the drop zone with `132px x 132px` rounded square cards (single card for 1 file; stacked behind-only rounded borders for multi-file batches, opening an inline drawer above the grid + `Review all N`).
     - Clicking any card opens `/consent/<user>/<ds>?t=...&edit=1` with saved choices and `Update choices`.
     - Plain ASCII `<- Files` and `<- Back to files` button (`a.btn.go`) on every review/done screen, concise one-line UI copy everywhere.

---

## 2. Current Verification Baseline (Before Overnight Run)

- `lockstock` unit tests: `.venv/bin/python -m unittest tests/test_gateway.py` -> **33/33 passed**
- `../io/desktop` unit tests: `(cd ../io/desktop && .venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py -q)` -> **124/124 passed**
- Redaction benchmark tool: `.venv/bin/python scripts/bench_redaction.py --scan-dirs ../io --max-files 6` -> **13/13 passed, 0 failures**
- Live gateway running on `http://127.0.0.1:8871` (`/health` -> `{"ok": true}`).

---

## 3. Part A for Next Agent: Code Review Checklist

Before running the overnight benchmark, audit our recent commits in `lockstock` and `../io`:
1. `git log -n 8` in `lockstock` and `(cd ../io && git log -n 8)` in `../io`.
2. Verify `../io/desktop/lib/filekit.py` (`_compose_headers`) edge cases:
   - What if a sheet has **two stacked tables vertically** in one sheet (like `school_attendance_nested.xlsx`, which has `Table 1` on row 3 and `Table 2` on row 13)? Currently row 13 becomes a data row inside Table 1. Check whether that causes SQL confusion or should be split/flagged.
   - What if a sheet has **no merged cells** on Row 1, just sparse text labels above Row 2? Decide if unmerged multi-row headers occur in real corpora (`../io`, `../totalrecall`).
   - What if composed `Parent / Child` column names exceed DuckDB/UI readability (e.g. bilingual 140-char column names)? Check SQL quoting reliability in Claude Desktop.
3. Verify `gateway/ioservice.py`:
   - Check derived total columns (e.g. `Income` at col 403 when `Farming income` is hidden): should the Review UI warn or leave it to the user?
   - Check `model_frames()` synthetic numbers vs `direct_id` codes on non-English headers (Marathi, Hindi, Tamil, Kannada).
4. Verify `../io/desktop/lib/privacy_engine/columns.py` latency:
   - On wide sheets with `< 50` rows (e.g. 404 cols x 47 rows like `lipok.xlsx`), `n_rows >= 50` skips the low-cardinality categorical shortcut and runs GLiNER sequentially across ~350 columns (~35s cold scan). Benchmark lowering that threshold (e.g. `len(distinct) <= 6` for obvious Yes/No/flag columns regardless of `n_rows`, or batching GLiNER calls) without hurting name-column recall!

---

## 4. Part B for Next Agent: Automated Redaction & Latency Benchmark

Start with the harness already built at `scripts/bench_redaction.py`:

```bash
# 1. Run built-in adversarial tricky Excel suite (7 synthetic cases)
.venv/bin/python scripts/bench_redaction.py --json-out /tmp/bench-synthetic.json

# 2. Scan deduplicated real .xlsx files across ../io and ../totalrecall
.venv/bin/python scripts/bench_redaction.py --skip-synthetic --scan-dirs ../io ../totalrecall --max-files 40 --json-out /tmp/bench-corpus.json
```

### Expand the Tricky Synthetic Generator (Priority Over Repetitive Real Files)
Real folders (`../io`, `../totalrecall`) contain many repetitive survey copies. The benchmark deduplicates by header fingerprint, **but the highest-value overnight work is expanding `scripts/bench_redaction.py` with harder synthetic adversarial generators** covering real NGO failure modes:

1. **Adversarial Header Layouts:**
   - 3-row merged spanning headers (category -> product -> metric, like `lipok.xlsx`)
   - Vertical + horizontal merges with numeric year sub-headers (`2022`, `2023`)
   - Side-by-side tables on one sheet (blank separator column between Table 1 and Table 2)
   - Vertically stacked tables on one sheet (Table 1 rows 1-10, Table 2 rows 12-22)
   - Trailing summary/total rows (`Total`, `Average`, blank template rows at bottom)
   - Duplicate/blank column headings and messy whitespace/newlines inside headings
2. **Adversarial Multilingual & Format PII:**
   - Hindi / Marathi / Tamil / Kannada headings for Name, Phone, Village, Address, Income (`नाव`, `मोबाईल नंबर`, `पत्ता`, `गाव`, `उत्पन्न`)
   - Single-word names (`Asha`, `Ravi`) and ALL-CAPS names (`MEERA DESHMUKH`) under generic headings (`Col 1`, `Respondent`)
   - Mixed phone formats (`+91 98220-14477`, `09822014477`, float `9822014477.0` from Excel!)
   - Valid vs invalid Verhoeff Aadhaar numbers, PAN, UPI, IFSC, vehicle plates
   - Free-text notes (`Remarks`, `Field notes`) with embedded names, phones, emails, AND benign dates/numbers
3. **Adversarial Anti-Over-Redaction Cases (Precision):**
   - Plain dates (`Visit Date`, `Survey Date`, `Payment Date`) vs genuine `Date of Birth` / `DOB`
   - Explicit GPS modes: `Donut (0.5-2 km)` vs `Synthetic` vs `Show real` (verify `Show real` NEVER leaks `GPS_001`!)
   - Short words, boolean flags (`Yes`, `No`, `Self`, `Mobile`), lookup sheets (`_lists`, `_about`), and schema/table names (`vles`, `visits`, `distribution`) must never hijack chat redaction
   - Dense 2-decimal measures (`Weight (kg)`, `Height (cm)`, `Score`) and quoted currency (`"Rs 4,210"`, `"₹1,25,000"`)
4. **Adversarial Cross-Session / Multi-Collection Cases:**
   - Upload Collection A (approve), upload Collection B (2 files, approve), chat mentioning Collection A values -> verify zero stale collisions while Collection A old codes still rehydrate.
   - Mid-conversation edit via `/consent/<user>/<ds>?t=...&edit=1` -> verify cache invalidation on the very next `io_execute` / `io_read`.

### Metrics to Track Per Iteration
For every workbook in the benchmark, record and minimize/enforce:
- **Direct-ID Leak Rate:** MUST be `0` (zero real names/phones/emails/Aadhaar/PAN/UPI/IFSC in Preview, `io_read`, `io_execute`, or outbound `/v1/messages`).
- **Over-Redaction Count:** MUST be `0` on unhidden non-PII columns (`Visit Date`, shown `GPS`, categories, weights, table/column names).
- **Header Preservation Score:** `%` of spanning parent headers preserved in `raw_sheets()` columns.
- **Latency Budgets:** `parse_ms`, `suggest_ms` (target `< 5s` even on wide 150-400 col sheets!), `preview_ms` (target `< 1s`), `approve_ms`.

---

## 5. Part C for Next Agent: Human-Like End-to-End Claude Desktop Testing Protocol

Pick **4 to 6 of the trickiest workbooks** from Part B (at minimum: 3-row merged spanning survey, Visit Date + GPS + dense 2-decimal weight workbook, multilingual Marathi/Hindi workbook, and a 2-file multi-collection batch) and put them through **the real Claude Desktop app on `DISPLAY=:50`** using synthetic test account **`e2e`** (NEVER touch any real user's data folder!).

### Exact E2E Procedure (Act Like a Real Human)
1. **Verify live services:**
   - Gateway healthy: `curl -sf http://127.0.0.1:8871/health`
   - Synthetic test user `e2e` configured on `DISPLAY=:50` (see existing scripts/patterns in repo or `~/lockstock-data/e2e/`).
2. **Step 1 - Upload & Review in Real Chromium Browser (Playwright):**
   - Open `http://127.0.0.1:8871/drop/e2e?t=<drop_token>` in Chromium.
   - Upload the tricky workbook(s) via the real file input / drop zone (or multi-file batch).
   - Take screenshots of:
     - Loading / checking screen (verify crisp 1-line text + reasonable latency).
     - Review screen (verify merged parent headers visible, `direct_id` orange, `quasi_id` slate click-to-hide, `Visit Date` plain, `lat`/`long` Donut default).
     - Click a `sensitive_measure` (e.g. `Weight (kg)` / `Farming income`) + click **Preview** -> verify zero errors, orange masked cells, `Visit Date` untouched, `direct_id` coded (never synthetic!).
     - Click **Share with codes** -> verify Done screen shows `<- Back to files` button.
     - Click `<- Back to files` -> verify **Already tokenized** card(s) appear (single card or stacked multi-file card) and clicking a card reopens `?edit=1`.
   - **Visually inspect EVERY screenshot** with `read_file`!
3. **Step 2 - Real Analysis & Dashboard Creation in Claude Desktop (`DISPLAY=:50`):**
   - Ask Claude Desktop a concrete analytical question with a verifiable ground-truth answer (computed independently by Python on the real `.xlsx`!), PLUS ask it to publish an interactive dashboard (`io_publish`) and export a spreadsheet (`io_export`).
   - Examples:
     - On merged 3-row farm survey: *"Which 3 farm inputs (seed, pesticides, weedicides, etc.) have the highest total annual spend, and what is the median spend vs median total income? Build a dashboard."*
     - On Visit Date + GPS + Weight workbook: *"Plot weekly visit counts by Visit Date, average Weight (kg) per village, and publish a map/dashboard."*
     - On multi-collection batch: *"Summarize Collection B, then check if a typo surname like `deakmukh` triggers confirmation cleanly."*
4. **Step 3 - Verify Correctness, Privacy, and Performance:**
   - **Correctness:** Compare every number in Claude's reply, published mini dashboard (`/m/e2e/<slug>?t=...` opened in Chromium and screenshotted!), and downloaded `.xlsx` export against independent Python ground truth.
   - **Privacy:** Inspect `~/lockstock-data/e2e/gateway.jsonl` and wire logs (if enabled) to confirm:
     - Zero real direct IDs sent to `idli-remote`.
     - Zero `DOB_` / `GPS_` over-redaction on unhidden columns.
     - Reasonable turn count and wall-clock time (no SQL loops, no >10s proxy stalls).
   - **Dashboard visual inspection:** Open the published mini URL in Playwright Chromium, screenshot it, and inspect with `read_file` to verify charts/tables render with real restored names/numbers (never raw `NAME_001` codes or broken JS!).
5. **Step 4 - Iterate Overnight:**
   - For every bug, over-redaction, leak, slow scan, or broken dashboard discovered:
     1. Write a failing regression test in `tests/test_gateway.py` or `../io/desktop/lib/test_*.py` AND add the case to `scripts/bench_redaction.py`.
     2. Fix at the root cause (avoid narrow one-off rules!).
     3. Re-run unit tests + benchmark + restart gateway + re-verify in browser/Desktop.
     4. Commit cleanly locally (**never push!**) and log findings in `chronology/` + a morning summary handoff in `handoff/`.

---

## 6. Hard Constraints & Conventions

- **Never push to git remote.** Commit cleanly locally in `lockstock` and `../io` only.
- **Punctuation & UI copy:** Never use middle dots, em-dashes, en-dashes, or Unicode arrow symbols in UI, docs, or replies. Use `:`, `-`, and plain `<-` / `->`. Keep UI copy to one short line (never over-explain).
- **Privacy:** Never commit real tester names, tokens, OAuth files, chat/email contents, phone numbers, or `.duckdb` files. Never write into real user folders or touch `../silo-signal-desktop`. Do not stage untracked `.prompts/questions_redesign_v1.md`.
- **Naming:** Plain words; always refer to the upstream provider as `idli-remote`.
- **Honesty:** Visually inspect every screenshot with `read_file`, compute ground truth independently in Python, and explicitly report what was and was not verified.
