# Benchmark Report: NVIDIA Dory 2.0 4B (Looped, Local DGX Spark) vs Qwen4 35B-A3B on Real NGO Spreadsheets

**Date:** 2026-12-24
**Hardware:** NVIDIA DGX Spark (`aarch64`, 20-core Grace CPU, NVIDIA GB10 `sm_121a`, 121 GiB unified memory, ~273 GB/s bandwidth)
**Server Build:** Isolated `~/src/llama.cpp-dory` (`ggml-org/llama.cpp#32766`, pinned commit `c7a2009584dce855eb7dece379010e89f1ceb521`, built with `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=121a-real`) serving on `127.0.0.1:8082` (`--ctx-size 65536 --parallel 1 --flash-attn on --no-context-shift --jinja --reasoning on --temp 1.0 --top-p 0.95 --top-k 0 --min-p 0 --repeat-penalty 1`).
**Weights (stored on `/mnt/seagate/io-models/NVIDIA-Nemotron-Labs-Dory2.0-4B-GGUF/`):**
- Official BF16 GGUF: `NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16.gguf` (7.7 GiB / 8.24 GB)
- Community 4-bit GGUF: `NVIDIA-Nemotron-Labs-Dory2.0-4B-Q4_K_M.gguf` (2.6 GiB, from `maternion/Nemotron-Labs-Dory2.0-4B-GGUF`)

---

## 1. Executive Verdict

**NVIDIA's looped 4B model (`Dory2.0-4B`) is shockingly accurate per completed task - hitting 100% accuracy on every run it finished at BF16 `k=4` (19/19) and Q4_K_M `k=2` (23/23), with zero hallucinations and zero tool-call parser errors across 87 runs - but on this DGX Spark it still trails `Qwen4 35B-A3B` sharply on end-to-end pass rate and latency because it burns 5x-10x more thinking tokens and hits wall-clock limits on complex multi-step NGO spreadsheets.**

- **Head-to-head on the 29 English text-only cases (420s per-case wall budget):**
  - **`Qwen4 35B-A3B` (unredacted baseline):** **28/29 (96.6%)** strict pass, **0.995** mean partial, **18.8s** median latency, **395** avg thinking tokens.
  - **`Dory2.0-4B Q4_K_M (k=2)` (2.6 GiB local):** **23/29 (79.3%)** strict pass (**23/23 = 100%** on completed runs), **86.2s** median latency, **48.5 tok/s** decode, **4,070** avg thinking tokens. Nearly matches redacted frontier DeepSeek V4.1 Flash (**24/29, 82.8%**) in a **2.6 GiB** laptop footprint!
  - **`Dory2.0-4B BF16 (k=2)` (7.7 GiB local):** **20/29 (69.0%)** strict pass (**20/21 = 95.2%** on completed runs), **154.2s** median latency, **21.4 tok/s** decode, **2,640** avg thinking tokens, **8** timeouts.
  - **`Dory2.0-4B BF16 (k=4)` (7.7 GiB local):** **19/29 (65.5%)** strict pass (**19/19 = 100.0%** on completed runs), **240.4s** median latency, **13.7 tok/s** decode, **1,967** avg thinking tokens (**-25.5%** vs `k=2`), lowest SQL error rate of all 7 models (**2.8%**), **10** timeouts.
- **What looping (`k=2 -> k=4`) actually did:** Moving from 2 loops to 4 loops validated NVIDIA's scientific claim on SQL quality and token compression - SQL error rate dropped **2.75x** (`7.7% -> 2.8%`), mean output tokens dropped **27.8%** (`3,526 -> 2,545`), and `k=4` fixed `k=2`'s only wrong completed answer (`srv-026` Cartesian join) plus solved `srv-018` cleanly. However, because GB10's 273 GB/s unified memory bandwidth makes BF16 `k=4` decode at **13.7 tok/s** (1.56x slower than `k=2`), total wall-clock time increased and 10 complex cases timed out at 420s (including all 4 interactive dashboards).
- **The Q4_K_M quantization paradox:** Quantizing Dory 2.0 4B from BF16 (7.7 GiB) to Q4_K_M (2.6 GiB) **degraded SQL discipline** (SQL error rate doubled from `7.7% -> 15.5%`, triggering 4 loop-breaker events and inflating average tokens `3,526 -> 5,446`), yet **increased net 420s pass rate by +10.3 pp (`69.0% -> 79.3%`)** because the **2.27x decode speedup (`21.4 -> 48.5 tok/s`)** let it finish 4 previously timed-out cleaning/join/dashboard cases with 100% accuracy.

---

## 2. Shared English, Text-Only Case Filter

From the 30-case real-server NGO benchmark (`bench/out/local-vs-redacted/cases.jsonl`, all text-only / 0 vision cases):

| Status | Case ID(s) | Count | Reason |
|---|---|---:|---|
| **Excluded** | `srv-011` (`beneficiaries_pune_marathi.xlsx`) | 1 | Non-English: Devanagari Marathi sheet name, column headers, and cell text (Dory 2.0 4B is English-only). |
| **Included (with note)** | `srv-010` (`visits.csv`) | 1 | English prompt and English headers; searches for two explicit ASCII literal substrings in `note` plus `caseworker` counts (pure ASCII SQL `LIKE`, zero Hindi/Marathi comprehension needed). All 3 Dory runs passed `srv-010` in 24-86s. |
| **Included** | `srv-001`..`srv-009`, `srv-012`..`srv-030` | 28 | Pure English text-only NGO spreadsheets (`exact_agg`, `pii_column_query`, `messy_cleaning`, `multi_sheet_join`, `dashboard_export`). |
| **Shared Evaluation Set** | **29 English text-only cases** | **29** | Identical DuckDB + SQL hosted MCP backend (`mode=passthrough`, `mask=False`, 0 hidden columns), identical system prompt, identical `grader.py` + Playwright dashboard verification. |

---

## 3. Side-by-Side Scorecard (29 Shared English Cases)

| Model | Weights / Setup | Strict Pass | Completed | Acc on Completed | Mean Partial | Dashboards (Playwright) | Median / Mean Latency (s) | Median Decode tok/s | Avg Output / Think Tok | SQL Error Rate | Format Errors |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`qwen4-35b`** | 35B-A3B MoE (OpenRouter, unredacted) | **28/29 (96.6%)** | 29/29 | 96.6% | **0.995** | 3/4 | 18.8 / 24.0 | - | 1,804 / **395** | 5.5% | 0 |
| `muse-glimmer-1.5` | ~30B (OpenRouter, unredacted) | **28/29 (96.6%)** | 29/29 | 96.6% | 0.991 | **4/4** | **17.2 / 19.9** | - | 2,080 / 606 | 5.4% | 0 |
| `inkling-2-mini` | ~30B (OpenRouter, unredacted) | 26/29 (89.7%) | 28/29 | 92.9% | 0.943 | 3/4 | 22.7 / 33.7 | - | 5,203 / 2,203 | 9.6% | 0 |
| `deepseek-v4.1-1214` | Frontier (OpenRouter, **redacted**) | 24/29 (82.8%) | 29/29 | 82.8% | 0.886 | 3/4 | 18.8 / 25.3 | - | 3,154 / 960 | 3.4% | 0 |
| **`dory2-4b-q4km-k2`** | **4B Q4_K_M (2.6 GiB, local GB10, k=2)** | **23/29 (79.3%)** | 23/29 | **100.0%** | **0.793** | 2/4 | 86.2 / 140.1 | **48.5** | 5,446 / 4,070 | 15.5% | **0** |
| **`dory2-4b-bf16-k2`** | **4B BF16 (7.7 GiB, local GB10, k=2)** | 20/29 (69.0%) | 21/29 | 95.2% | 0.703 | 1/4 | 154.2 / 201.7 | 21.4 | 3,526 / 2,640 | 7.7% | **0** |
| **`dory2-4b-bf16-k4`** | **4B BF16 (7.7 GiB, local GB10, k=4)** | 19/29 (65.5%) | 19/29 | **100.0%** | 0.658 | 0/4 | 240.4 / 251.7 | 13.7 | 2,545 / 1,967 | **2.8%** | **0** |

*Note on tool-call parsing:* Across all **87 local Dory 2.0 4B runs**, `--jinja --reasoning on` achieved **0 unparsed `<tool_call>` blocks and 0 malformed tool JSON arguments**. Every single failure was verified manually from checkpoints and server logs.

---

## 4. Category Breakdown (29 English Cases)

| Category | n | `qwen4-35b` | `deepseek-v4.1` (redacted) | `dory2-4b-q4km-k2` | `dory2-4b-bf16-k2` | `dory2-4b-bf16-k4` |
|---|---:|---:|---:|---:|---:|---:|
| `exact_agg` | 6 | 6/6 (100%) | 6/6 (100%) | **6/6 (100%)** | **6/6 (100%)** | **6/6 (100%)** |
| `pii_column_query` | 7 | 7/7 (100%) | 3/7 (43%) | **7/7 (100%)** | **7/7 (100%)** | **7/7 (100%)** |
| `messy_cleaning` | 7 | **7/7 (100%)** | **7/7 (100%)** | 4/7 (57%) | 4/7 (57%) | 4/7 (57%) |
| `multi_sheet_join` | 5 | **5/5 (100%)** | **5/5 (100%)** | **4/5 (80%)** | 2/5 (40%) | 2/5 (40%) |
| `dashboard_export` | 4 | **3/4 (75%)** | **3/4 (75%)** | 2/4 (50%) | 1/4 (25%) | 0/4 (0%) |

**Where Dory 2.0 4B matches or beats larger/frontier baselines:**
- **`exact_agg` (6/6 across all 3 Dory configs):** 100% parity with Qwen4 35B-A3B and DeepSeek, including 10-sheet compact catalog inspection (`srv-006`) and Razorpay paise-to-INR conversion (`srv-005`).
- **`pii_column_query` (7/7 across all 3 Dory configs):** All three 4B configurations **crushed redacted DeepSeek (3/7)** on partial-name lookups (`srv-007`, `srv-008`), hidden free-text field-note keyword search (`srv-009`, `srv-010`), contact/donor retrieval (`srv-012`, `srv-013`), and exact GPS averages (`srv-014`).
- **SQL first-try accuracy (`dory2-4b-bf16-k4`):** `k=4` achieved the **lowest SQL error rate of all 7 models tested (2.8%)**, beating even frontier DeepSeek (3.4%) and Qwen4 35B-A3B (5.5%).

**Where Qwen4 35B-A3B clearly wins:**
- **Complex multi-trap cleaning (`messy_cleaning` 7/7 vs 4/7):** On heavy regex/case-normalization spreadsheets (`irrigation_grant_impact_2026.xlsx` and `ngo_partners_messy.xlsx`), Qwen4 wrote concise SQL in 14-71s with ~400 thinking tokens, whereas Dory spent 3,000-17,000 tokens overthinking edge cases and timing out (BF16) or hitting regex syntax loops (Q4_K_M).
- **Interactive dashboards (`dashboard_export` 3/4 vs 0-2/4):** Generating a clean 8-15 KB inline HTML+JS+SVG dashboard plus an Excel export inside one multi-turn session routinely exceeds 5,000-8,000 tokens. At Qwen4's speed that takes 20-36s; at Dory BF16 `k=4` (13.7 tok/s) it blows past 420s. Notably, when Dory *did* finish dashboards (`srv-028` on BF16 `k=2` and Q4_K_M `k=2`; `srv-030` on Q4_K_M `k=2`), **Playwright verified 100% clean renders with 0 JS console errors**!

---

## 5. Per-Case Diff: Every Case Where Qwen4 and Dory Differed

All 4 models passed the 17 cases `srv-001`..`srv-010`, `srv-012`..`srv-015`, `srv-019`, `srv-021`, `srv-025` (100% agreement across `qwen4-35b` and all 3 Dory configs). The 12 cases with any failure across `qwen4-35b` or Dory are listed below:

| Case | Category | `qwen4-35b` | `dory2-4b-bf16-k2` | `dory2-4b-bf16-k4` | `dory2-4b-q4km-k2` | Primary Failure Cause (Dory) |
|---|---|---|---|---|---|---|
| `srv-016` | `messy_cleaning` | PASS (19s) | PASS (208s) | TIMEOUT (434s) | MAX_STEPS (288s, 8 err) | BF16 `k=4` timed out at 4,865 tok; Q4_K_M hit `ParserException` loop |
| `srv-017` | `messy_cleaning` | PASS (29s) | TIMEOUT (434s) | TIMEOUT (424s) | MAX_STEPS (381s, 8 err) | BF16 verbose thinking (5,700-7,700 tok); Q4_K_M bad `REPLACE` (`'s 90,200'`, `'5500nth'`) |
| `srv-018` | `messy_cleaning` | PASS (14s) | TIMEOUT (462s) | **PASS (427s)** | **PASS (222s)** | `k=4` cut tokens 9,656 -> 5,521 (0 err); Q4_K_M finished via 2.3x speedup |
| `srv-020` | `messy_cleaning` | PASS (71s) | TIMEOUT (434s) | TIMEOUT (434s) | TIMEOUT (435s) | Messy crore/lakh/rupee budget regex overthinking (0 SQL errors on all 3 configs!) |
| `srv-022` | `multi_sheet_join` | PASS (12s) | PASS (314s) | TIMEOUT (459s) | **PASS (121s)** | `k=4` timed out on final synthesis at 13.6 tok/s despite 0 SQL errors |
| `srv-023` | `multi_sheet_join` | PASS (30s) | TIMEOUT (437s) | TIMEOUT (434s) | **PASS (177s)** | Multi-file join on 2 CSVs: BF16 timed out; Q4_K_M solved in 177s (8,119 tok) |
| `srv-024` | `multi_sheet_join` | PASS (37s) | TIMEOUT (434s) | TIMEOUT (434s) | TIMEOUT (441s) | Large 220x223 multi-file join without single-query SQL join -> huge token budget |
| `srv-026` | `multi_sheet_join` | PASS (24s) | FAIL (0.40, 167s) | **PASS (230s)** | **PASS (86s)** | Only wrong completed Dory run: `k=2` BF16 Cartesian fan-out join (30 -> 270); `k=4` & Q4 fixed it |
| `srv-027` | `dashboard_export` | PASS (33s) | TIMEOUT (423s) | TIMEOUT (434s) | MAX_STEPS (412s, 10 err) | Cleaning + dashboard + export: BF16 timed out; Q4 hit `ParserException` loop (3 loop-breakers) |
| `srv-028` | `dashboard_export` | PASS (36s) | PASS (301s) | TIMEOUT (420s) | **PASS (202s)** | BF16 `k=4` timed out mid-HTML at 13.7 tok/s; `k=2` BF16 & Q4 passed Playwright 100% |
| `srv-029` | `dashboard_export` | FAIL (0.86, `const top`) | TIMEOUT (435s) | TIMEOUT (435s) | TIMEOUT (434s) | 6-sheet UNION + dashboard + export timed out during long HTML generation on all 3 Dory runs |
| `srv-030` | `dashboard_export` | PASS (20s) | TIMEOUT (435s) | TIMEOUT (434s) | **PASS (105s)** | Q4_K_M finished Playwright-verified 40-row interactive dashboard in 105s (4,685 tok) |

---

## 6. Failure Taxonomy Summary (29 English Cases)

| Failure Mode | `qwen4-35b` | `dory2-4b-bf16-k2` | `dory2-4b-bf16-k4` | `dory2-4b-q4km-k2` | Notes |
|---|---:|---:|---:|---:|---|
| Wall-clock timeout (`420s`) | 0 | **8** | **10** | **3** | Primary bottleneck for BF16 on GB10 (13.7-21.4 tok/s x 5k-9k reasoning/HTML tokens) |
| `max_steps` (20) / SQL syntax loop | 0 | 0 | 0 | **3** | Q4_K_M quantization regression on complex irrigation cleaning SQL (`srv-016, 017, 027`) |
| Wrong SQL logic (completed) | 0 | **1** (`srv-026`) | **0** | **0** | `k=2` BF16 Cartesian join before `GROUP BY`; fixed by `k=4` |
| Dashboard JS runtime error | **1** (`srv-029`) | 0 | 0 | 0 | Every Dory dashboard that completed passed headless Chromium Playwright with 0 JS errors |
| Tool-call / JSON format error | 0 | 0 | 0 | 0 | `--jinja --reasoning on` was 100% reliable across all 87 local runs |
| Hallucinated number | 0 | 0 | 0 | 0 | Zero fabricated numbers across all 87 Dory runs |

---

## 7. Where Dory 2.0 4B Fits in the NGO Intelligence Stack

1. **On the DGX Spark (121 GiB unified RAM), `Qwen4 35B-A3B` remains the clear primary server model:**
   - **96.6% vs 79.3%** English strict pass, **100%** on Marathi Devanagari (`srv-011`, which Dory cannot run), **4.6x-12.8x faster**, and **5x-10x fewer thinking tokens**. On a box that already has 121 GiB unified memory, a 35B-A3B MoE (3B active params) is strictly superior to a dense 4B looped model running 2-4 full passes over 4B params (effectively 6.5B-11B active weight reads per token!).
2. **Where Dory 2.0 4B is genuinely compelling - offline 8-16 GB NGO field laptops & edge boxes:**
   - `Qwen4 35B-A3B` requires **>= 28-32 GB RAM** even at Q4_K_M. An 8 GB or 16 GB field laptop simply cannot load it.
   - **`Dory2.0-4B Q4_K_M` is only 2.6 GiB on disk**, fits effortlessly alongside DuckDB + browser on an **8-16 GB MacBook Air / Windows laptop**, ran **0 tool-format errors**, swept **13/13 (100%)** on standard aggregations and unredacted PII queries, and hit **23/29 (79.3%)** overall (**100% accuracy on every completed run**).
   - For an offline English-language field-office laptop with no GPU server and strict local-only privacy, Dory 2.0 4B (`Q4_K_M` or `Q6_K_XL` / `NVFP4`) is the first 4B-class model we have seen that can credibly drive Lockstock's real DuckDB + SQL tool loop without hallucinating or breaking JSON schemas.
3. **Two concrete optimizations if deploying Dory 2.0 4B locally:**
   - **Use `vLLM` with NVIDIA's `NVFP4` checkpoint (~3.5 GB) + `loop_draft` self-speculative decoding** (draft at `k=1`, verify at `k=4`): gives `k=4`'s 2.8% SQL error rate at near-`Q4` / `k=1` decode speed, directly attacking the bandwidth bottleneck that caused BF16 `k=4`'s 10 timeouts!
   - **Cap reasoning budget (`--reasoning-budget 2048`)** on routine spreadsheet turns (or pass `--no-reasoning-preserve` on multi-turn tool calls) so a 4B model does not burn 7,000 tokens overthinking a 5-row SQL cleaning query.
4. **Add cross-file DuckDB attachment in `ioservice.py`:** Notice both `srv-023` and `srv-024` forced Dory to spend 7,000-17,000 tokens manually paginating/joining two separate datasets across two `io_execute` calls because `ws.query(ds, sql)` registers only one dataset per query. Registering all pinned datasets in the active chat session under namespaced tables (e.g. `households`, `milestones`) would turn 10-turn multi-file workarounds into a single 1-turn SQL `JOIN` - cutting Dory's tokens and latency by >5x on multi-file NGO tasks!

---

## 8. Reproducibility

- Isolated Dory runner (tracked in Git): `bench/local_vs_redacted/run_dory.py`
- Local checkpoints (gitignored):
  - `bench/out/local-vs-redacted/checkpoints/dory2-4b-bf16-k2/` (29 runs)
  - `bench/out/local-vs-redacted/checkpoints/dory2-4b-bf16-k4/` (29 runs)
  - `bench/out/local-vs-redacted/checkpoints/dory2-4b-q4km-k2/` (29 runs)
- Re-generate grades and tables anytime:
  ```bash
  .venv/bin/python bench/local_vs_redacted/grader.py
  .venv/bin/python bench/local_vs_redacted/report.py
  ```
