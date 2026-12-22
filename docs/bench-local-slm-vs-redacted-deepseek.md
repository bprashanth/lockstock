# Benchmark Report: Local-Hostable ~30B Models (Unredacted + DuckDB/SQL) vs Remote DeepSeek (Redacted + DuckDB/SQL)

**Date:** 2026-12-22
**Benchmark Suite:** 30 deduplicated, real-server NGO spreadsheet cases (`srv-001` .. `srv-030`) across 23 distinct workbooks harvested read-only from this server (`~/lockstock-data/`, 42 non-bench workspaces with activity, 83 dataset dirs, 26 web chats, 1,325 wire captures), evaluated across 4 models = **120 total runs** ($0.3691 total OpenRouter spend).

---

## 1. Executive Answer

**Yes: self-hosting a ~30B-class open-weights model (`qwen/qwen4-35b-a3b` or `meta/muse-glimmer-1.5`) with FULL UNREDACTED data over IO's DuckDB + SQL tool loop decisively beats calling remote `deepseek/deepseek-v4.1-flash-1214` behind Lockstock's redaction proxy.**

- **Headline result:** Both `qwen4-35b` (**29/30, 96.7% strict pass, 0.995 mean partial**) and `muse-glimmer-1.5` (**29/30, 96.7% strict pass, 0.992 mean partial**) outperformed redacted `deepseek-v4.1-1214` (**25/30, 83.3% strict pass, 0.890 mean partial**) by **+13.4 percentage points** in strict pass rate and **+0.10 to +0.11** in mean partial score. Even the weakest local candidate, `inkling-2-mini` (**27/30, 90.0% strict pass, 0.945 mean partial**), beat redacted DeepSeek overall.
- **Why local unredacted won:** Once DuckDB + SQL handles exact arithmetic, grouping, joins, and cleaning, ~30B MoE models no longer lose to frontier models on spreadsheet reasoning: `qwen4-35b` matched DeepSeek at **100% (18/18)** across `exact_agg` (6/6), `messy_cleaning` (7/7), and `multi_sheet_join` (5/5). Meanwhile, redacted DeepSeek lost **4 of 8 cases** in `pii_column_query` (50% vs 100% for all three local models) strictly because redaction blinds SQL to partial names, hidden free-text notes, and exact GPS coordinates.
- **Unexpected security finding (redacted DeepSeek `io_export` oracle):** Redacted DeepSeek passed 2 of its 4 passing `pii_column_query` cases (`srv-010`, `srv-011`) only by spontaneously discovering that `io_export` executes SQL on the **unmasked** dataset and returns `{"rows": N}` to the model. DeepSeek ran `io_export` with `WHERE lower("note") LIKE ...` and `WHERE regexp_matches(..., '\d{10}')` purely to read back the unmasked row counts! If Lockstock closes this row-count side-channel oracle (recommended), redacted DeepSeek drops to **2/8 (25%)** on `pii_column_query` and **23/30 (76.7%)** overall.
- **Privacy guarantee check:** Redacted DeepSeek recorded **0 wire leaks** across all 30 cases (every hidden direct identifier stayed tokenized on the wire). Local-hostable models achieve zero data egress by architecture (no data leaves the NGO server at all).
- **Clear winner for self-hosting:** **`qwen/qwen4-35b-a3b`** is the top recommendation for local deployment on this box: tied for #1 accuracy (**29/30**, **100%** on all 26 analytical cases), fewest tool calls (**5.6/query**), lowest thinking-token overhead (**383 avg**), zero analytical errors, and an active 3B MoE footprint that is far cheaper and faster to serve locally than dense alternatives. `meta/muse-glimmer-1.5` is a close runner-up and was the only model to score **4/4** on Playwright-verified interactive dashboards.

---

## 2. Experimental Setup & Fairness Controls

- **Isolated local gateway:** All 120 runs executed through an isolated `gateway/gateway.py serve --port 8879` instance (`LOCKSTOCK_DATA` and `LOCKSTOCK_CONFIG` under gitignored `bench/out/local-vs-redacted/runtime/`), leaving port `8871` untouched and `~/lockstock-data/` strictly read-only.
- **Identical DuckDB + SQL backend:** All 4 models used the exact same hosted MCP tools (`io_files`, `io_read`, `io_execute`, `io_publish`, `io_export`), identical base system prompt, per-case isolated workspaces and `session_id` pinning (Proposal 05), `max_tokens=16384` (or `32768` for `dashboard_export`), and unsigned `thinking` block stripping between turns.
- **Controlled asymmetry:**
  - `deepseek/deepseek-v4.1-flash-1214` ran with `mode='protect'`, `ioservice.review_defaults()` hiding suggested PII columns (using live GLiNER at `127.0.0.1:8899/scan`), `ccproxy` masking/unmasking, `CODES_NOTE`, `SPELLING_NOTE`, and post-run `wire_leaks()` verification.
  - `qwen/qwen4-35b-a3b`, `thinkingmachines/inkling-2-mini`, and `meta/muse-glimmer-1.5` ran with `mode='passthrough'`, 0 hidden columns (`choice = {col: False}`, `geo_modes = {}`), and `mask=False` forwarded to hosted MCP so regex validators do not mask phones/emails in passthrough tool outputs.
- **Dashboard & export grading:** Both arms were graded identically on workspace artifacts (`minis/<slug>/v*.html` restored via `ws.restore()` and `exports/*/*.xlsx`), including headless Chromium Playwright rendering (serving `./data/<dataset_id>.json` for live-fetch minis) to catch runtime JS errors and verify rendered DOM numbers.

---

## 3. Overall Scorecard

| Model | Arm | Strict Pass | Mean Partial | Dashboard Pass | Median / p90 Latency (s) | Avg Tools | SQL/Tool Error Rate | Avg Thinking Tok | Total Cost (USD) | Cost / Query | Wire Leaks |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen4-35b` | unredacted | 29/30 (96.7%) | 0.995 | 3/4 | 17.0 / 36.2 | 5.6 | 5.4% | 383 | $0.0382 | $0.00127 | N/A (local) |
| `muse-glimmer-1.5` | unredacted | 29/30 (96.7%) | 0.992 | 4/4 | 15.0 / 27.4 | 6.3 | 5.3% | 597 | $0.1841 | $0.00614 | N/A (local) |
| `inkling-2-mini` | unredacted | 27/30 (90.0%) | 0.945 | 3/4 | 22.5 / 77.7 | 7.9 | 10.1% | 2,164 | $0.1017 | $0.00339 | N/A (local) |
| `deepseek-v4.1-1214` | redacted | 25/30 (83.3%) | 0.890 | 3/4 | 18.9 / 47.4 | 7.1 | 3.3% | 1,132 | $0.0452 | $0.00151 | 0 |

**Token & reliability totals across all 30 cases:**
- `qwen4-35b`: 30/30 ok, 167 tool calls (9 errors, 0 loop-breakers), 359,196 uncached input / 519,199 cached / 52,838 output / 11,496 thinking tokens.
- `muse-glimmer-1.5`: 30/30 ok, 190 tool calls (10 errors, 0 loop-breakers), 298,671 uncached input / 525,056 cached / 61,233 output / 17,903 thinking tokens.
- `inkling-2-mini`: 29/30 ok (1 `max_steps` timeout on `srv-020`), 238 tool calls (24 errors, 0 loop-breakers), 361,813 uncached input / 1,438,336 cached / 152,830 output / 64,933 thinking tokens.
- `deepseek-v4.1-1214`: 30/30 ok, 214 tool calls (7 errors, 0 loop-breakers), 264,197 uncached input / 747,486 cached / 99,219 output / 33,964 thinking tokens, 0 wire leaks.

---

## 4. Category Breakdown (Strict Pass % / Mean Partial)

| Category | n | `qwen4-35b` | `muse-glimmer-1.5` | `inkling-2-mini` | `deepseek-v4.1-1214` |
|---|---:|---:|---:|---:|---:|
| `exact_agg` | 6 | 6/6 (100% / 1.00) | 6/6 (100% / 1.00) | 5/6 (83% / 0.92) | 6/6 (100% / 1.00) |
| `pii_column_query` | 8 | 8/8 (100% / 1.00) | 8/8 (100% / 1.00) | 8/8 (100% / 1.00) | 4/8 (50% / 0.61) |
| `messy_cleaning` | 7 | 7/7 (100% / 1.00) | 6/7 (86% / 0.96) | 6/7 (86% / 0.86) | 7/7 (100% / 1.00) |
| `multi_sheet_join` | 5 | 5/5 (100% / 1.00) | 5/5 (100% / 1.00) | 5/5 (100% / 1.00) | 5/5 (100% / 1.00) |
| `dashboard_export` | 4 | 3/4 (75% / 0.96) | 4/4 (100% / 1.00) | 3/4 (75% / 0.96) | 3/4 (75% / 0.96) |

Key takeaways by category:
1. **`exact_agg` & `multi_sheet_join` are solved by DuckDB + SQL:** `qwen4-35b`, `muse-glimmer-1.5`, and `deepseek-v4.1-1214` all scored **11/11 (100%)** across single-sheet aggregations, 10-sheet compact catalogs (`io_read` progressive loading), 5,000-row camera-trap joins, and multi-file joins requiring cross-dataset pagination (`srv-022`, `srv-023`, `srv-024`).
2. **`messy_cleaning` (including all 4 irrigation trap queries) is also solved by `qwen4-35b`:** Both `qwen4-35b` and `deepseek-v4.1-1214` scored **7/7 (100%)**, handling mixed currency prefixes (`Rs 4,210`, `Rs. 3,000`), monthly-to-annual x12 conversions, duplicate tablet uploads, subtotal/grand-total rows, migrated attrition rows, inconsistent state spellings, and crore/lakh/rupee unit normalization.
3. **`pii_column_query` is the decisive wedge:** All 3 unredacted local models went **8/8 (100%)**, while redacted DeepSeek went **4/8 (50%)** (and would drop to **2/8, 25%** without the `io_export` row-count oracle).
4. **`dashboard_export` exposed a shared browser-JS footgun:** All 4 models generated valid data, charts, and Excel exports on all 4 cases, but 3 of 4 models (`qwen4-35b`, `inkling-2-mini`, `deepseek-v4.1-1214`) hit the exact same Chromium JS `SyntaxError` (`const top = ...` colliding with read-only `window.top`) on `srv-029`. Only `muse-glimmer-1.5` avoided it and went **4/4**.

---

## 5. Head-to-Head Win/Loss Matrix vs Redacted DeepSeek

| Local Unredacted Model | Local Wins (Strict) | DeepSeek Wins (Strict) | Both Pass | Both Fail | Mean Partial Delta (Local - DeepSeek) |
|---|---:|---:|---:|---:|---:|
| `qwen4-35b` | **4** (`srv-007, 008, 009, 014`) | **0** | 25 | 1 (`srv-029`) | **+0.105** |
| `muse-glimmer-1.5` | **5** (`srv-007, 008, 009, 014, 029`) | **1** (`srv-020`) | 24 | 0 | **+0.101** |
| `inkling-2-mini` | **4** (`srv-007, 008, 009, 014`) | **2** (`srv-005, 020`) | 23 | 1 (`srv-029`) | **+0.055** |

Notice the asymmetry:
- **`qwen4-35b` had ZERO losses to redacted DeepSeek** (4 wins, 0 losses, 25 ties passing, 1 shared JS bug on `srv-029`).
- Every local win on `srv-007`, `srv-008`, `srv-009`, and `srv-014` was caused by **structural redaction friction** that no amount of frontier reasoning can overcome without seeing the underlying strings or exact coordinates.
- DeepSeek's wins over `muse-glimmer-1.5` (`srv-020`) and `inkling-2-mini` (`srv-005`, `srv-020`) were caused by minor SQL regex escaping (`\\.` in DuckDB) and verbose regex debugging hitting `max_steps` - issues that `qwen4-35b` completely avoided.

---

## 6. Failure Taxonomy & Anonymized Walkthroughs

| Failure Tag | `qwen4-35b` | `muse-glimmer-1.5` | `inkling-2-mini` | `deepseek-v4.1-1214` |
|---|---:|---:|---:|---:|
| `redaction_loss` | 0 | 0 | 0 | **4** |
| `cleaning_miss` | 0 | 1 | 2 | 0 |
| `dashboard_broken` | 1 | 0 | 1 | 1 |
| `truncation_or_timeout` | 0 | 0 | 1 | 0 |
| `sql_error_or_loop` | 0 | 0 | 0 | 0 |
| `hallucinated_number` | 0 | 0 | 0 | 0 |
| `tool_format_error` | 0 | 0 | 0 | 0 |

Manual inspection of all 10 failed runs (out of 120) reveals 5 concrete failure mechanisms:

1. **Partial-name lookup dead-end (`redaction_loss` - DeepSeek on `srv-007`, `srv-008`):**
   - *Scenario:* Real NGO queries asking for all households headed by first name `GivenName-A` (`srv-007`, 3 matching households) or all enrolled students with surname `Surname-B` (`srv-008`, 7 matching students, 6 female).
   - *What happened:* In `protect` mode, every full name is coded as an opaque token (`NAME_039`, `NAME_040`, `NAME_058`). When the user typed a partial name, the gateway's `screen_doubtful_pii` prompted confirmation; replying `yes` minted a brand-new token (`NAME_075` / `NAME_592`) that matched zero rows in DuckDB. DeepSeek ran multiple fallback `LIKE` queries and concluded **0 matches**. All 3 unredacted local models ran `WHERE "Head_Name" LIKE '%...%'` and got 100% in 11-22s.
2. **Hidden free-text search (`redaction_loss` - DeepSeek on `srv-009`; `io_export` oracle on `srv-010`, `srv-011`):**
   - *Scenario:* Searching hidden `Field notes` for a keyword (`"ration card"`, 5 matching households in `srv-009`), searching hidden visit notes for 2 keywords (`srv-010`), and counting hidden Marathi remarks containing a 10-digit phone number (`srv-011`).
   - *What happened:* On `srv-009`, `LIKE '%ration card%'` returned 0 rows because each note was coded as `VALUE_###`. DeepSeek honestly reported it could not search masked text and creatively published an `io_publish` browser-side search page (`datasets=[...]`) so the user's browser could search restored notes locally, but could not return the count or names in chat. On `srv-010` and `srv-011`, DeepSeek instead called `io_export` with `WHERE lower("note") LIKE ...` / `WHERE regexp_matches(..., '\d{10}')` and read back the exact unmasked row counts (`21`, `13`, `202`) from `io_export`'s `rows` return field.
3. **Donut-geo coordinate perturbation (`redaction_loss` - DeepSeek on `srv-014`):**
   - *Scenario:* Exact mean latitude of health visits in `Village-X` (true mean `19.1993`).
   - *What happened:* IO's default 0.5-2 km donut shift moved coordinates enough that DeepSeek computed `19.1974` (~210 m offset from true mean), while all 3 unredacted local models computed the exact `19.1993`.
4. **Top-level `const top = ...` browser JS global collision (`dashboard_broken` - `qwen4-35b`, `inkling-2-mini`, `deepseek-v4.1-1214` on `srv-029`):**
   - *Scenario:* Multi-month dashboard highlighting the top village by farmers trained.
   - *What happened:* All 3 models computed exact numbers and valid Excel exports (16 rows), but declared `const top = ...` at top-level `<script>` scope. In Chromium, `window.top` is a non-configurable global property, causing `SyntaxError: Identifier 'top' has already been declared` and aborting script execution before rendering charts. `muse-glimmer-1.5` avoided the identifier and passed 4/4.
5. **Regex escaping & step-budget exhaustion (`cleaning_miss` / `truncation_or_timeout` - `muse-glimmer-1.5` on `srv-020`; `inkling-2-mini` on `srv-005`, `srv-020`):**
   - On `srv-020` (messy crore/lakh/rupee budgets), `muse-glimmer-1.5` wrote `regexp_extract(bc, '([0-9]+(?:\\.[0-9]+)?)')` in DuckDB SQL, where `\\.` matches a literal backslash instead of a decimal point, truncating `1.2 Cr` -> `1 Cr` and `2.5 Cr` -> `2 Cr` (7,190.5 vs 7,401.0 lakhs). `inkling-2-mini` burned 25 steps debugging DuckDB regex extraction and hit `max_steps` with no final reply. On `srv-005`, `inkling-2-mini` ran the exact SQL accurately (378 captured, 2,201,000 INR, top campaign 495,500 INR) but stopped mid-sentence right after `**Campaign with the most captured INR:` (`stop_reason: end_turn`).

---

## 7. Deployment Recommendations & Product Improvements

1. **Self-host `qwen/qwen4-35b-a3b` locally as the primary unredacted NGO workhorse:**
   - Delivers **29/30 (96.7%)** strict accuracy (**100%** on all 26 analytical queries), lowest tool count (5.6/query), lowest thinking overhead (383 tokens/query), zero data egress, and zero redaction friction on names, notes, and GPS.
   - Because it is a 35B-A3B MoE (only ~3B active parameters per token), it runs comfortably on a single workstation GPU / unified-memory box at high tokens/sec with low memory bandwidth pressure.
   - Always configure `max_tokens >= 16384` (and `32768` for `io_publish` dashboards) to avoid mid-`<tool_call>` truncation.
2. **Use `meta/muse-glimmer-1.5` as an optional dashboard/UI specialist (or keep `qwen4-35b` + JS guard):**
   - `muse-glimmer-1.5` was fastest overall (15.0s median, 27.4s p90) and scored 4/4 on dashboards, though it had 1 DuckDB regex-escaping slip (`srv-020`). With the `io_publish` IIFE guard below, `qwen4-35b` reaches **30/30** on this suite without needing a second model.
3. **Close the `io_export` row-count privacy oracle in `protect` mode (`gateway/ioservice.py`):**
   - When `mode='protect'` is used with any remote model, `io_export` should **not** return exact unmasked `rows` counts from arbitrary `WHERE` predicates over hidden columns (or should require explicit user approval before running, or return only the opaque `LINK_###` code without row count). Otherwise a remote model can probe hidden columns via `WHERE` predicates.
4. **Wrap or lint `<script>` blocks in `io_publish` (`gateway/ioservice.py`):**
   - Automatically wrap inline `<script>` bodies in an IIFE (`(() => { ... })();`) or reject top-level `const`/`let` declarations colliding with browser globals (`top`, `name`, `status`, `location`, `parent`, `self`, `frames`) with a clear error message so models fix it in 1 retry. This single guard would have raised `qwen4-35b` to **30/30 (100%)** and `deepseek-v4.1-1214` to **26/30**.
5. **Keep `mask=False` wired through `/mcp/<secret>` in `passthrough` mode:**
   - Ensuring `gateway/gateway.py` passes `mask=(who.get('mode', 'protect') == 'protect')` into `hosted_mcp` and `ioservice` guarantees unredacted local deployments never accidentally regex-mask phones/emails/IDs in DuckDB query results.
6. **Hybrid routing only where needed:**
   - For structured spreadsheet work over DuckDB + SQL, local unredacted `qwen4-35b` needs **no** remote fallback. Reserve remote redacted frontier calls strictly for tasks outside ~30B capabilities (e.g., long unstructured document synthesis, complex multilingual grant writing, or open-ended strategic narrative reports where no PII filtering is required).

---

## 8. Reproducibility

- Harness code (tracked in Git):
  - `bench/local_vs_redacted/curate_cases.py`
  - `bench/local_vs_redacted/runner.py`
  - `bench/local_vs_redacted/grader.py`
  - `bench/local_vs_redacted/report.py`
- Raw checkpoints, grades, and runtime workspaces live under gitignored `bench/out/local-vs-redacted/`.
- Re-run grading and tables without spending API credits:
  ```bash
  .venv/bin/python bench/local_vs_redacted/grader.py
  .venv/bin/python bench/local_vs_redacted/report.py
  ```
