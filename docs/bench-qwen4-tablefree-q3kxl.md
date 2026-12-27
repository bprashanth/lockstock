# Benchmark Report: `Qwen4-35B-A3B-TableFree` (`Q3_K_XL`) vs Baseline Qwen4 & Unsloth `UD-IQ2_S`

**Date:** 2026-12-27
**Hardware:** NVIDIA DGX Spark (`aarch64`, 20-core Grace CPU, NVIDIA GB10 `sm_121a`, 121 GiB unified memory)
**Server Build:** Stock mainline `llama.cpp` (`~/src/llama.cpp-main`, `b13712` / `0376b39`) on isolated `127.0.0.1:8084`.
**Flags (no SSD engram offload; real MTP-2 enabled):**
```text
-m wolle-one-checkpoint-Q3_K_XL.gguf --mmproj mmproj-BF16.gguf -ngl 999 \
--ctx-size 65536 --parallel 1 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 \
--spec-type draft-mtp --spec-draft-n-max 2 --jinja --reasoning on \
--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.01 --presence-penalty 1.5
```
**Weights (stored on `/mnt/seagate/io-models/Qwen4-35B-A3B-TableFree-GGUF/`):**
- `wolle-one-checkpoint-Q3_K_XL.gguf`: `14.46 GiB` (`15.52 GB`, single file, zero PLE/engram table)
- `mmproj-BF16.gguf`: `0.84 GiB` (`861 MiB`)

---

## 1. Score, Speed, & Memory Table (Full 36-Case NGO Suite)

| Metric | Baseline `qwen4-35b` (OpenRouter) | Unsloth `UD-IQ2_S` (+ USB HDD engram) | **`TableFree Q3_K_XL` (+ MTP-2)** |
|---|---:|---:|---:|
| **Overall Pass Rate (36 cases)** | **35/36 (97.2%)** | **34/36 (94.4%)** | **28/36 (77.8%)** |
| DuckDB/SQL All (30 cases) | 29/30 (96.7%) | 28/30 (93.3%) | 25/30 (83.3%) |
| English DuckDB/SQL (29 cases) | 28/29 (96.6%) | 27/29 (93.1%) | 25/29 (86.2%) |
| Vision (3 NGO screenshots) | 3/3 (100.0%) | 3/3 (100.0%) | 2/3 (66.7%) |
| Indic / Multilingual (4: `srv-011` + MR/HI/KN) | 4/4 (100.0%) | 4/4 (100.0%) | **1/4 (25.0%)** |
| HTML Dashboards (4 Playwright-verified) | 3/4 (75.0%) | 3/4 (75.0%) | 2/4 (50.0%) |
| **SQL / Tool Error Rate (DuckDB 30)** | **5.4%** | **5.8%** | **15.5%** (2.7x higher) |
| **Avg Output / Thinking Tokens (All 36)** | 1,560 / 357 | 1,666 / 370 | 2,885 / 729 (2x higher) |
| **Decode Speed (Mean / Median / Peak)** | Cloud | 17.5 / 17.0 / 25.0 tok/s *(USB HDD)* | **91.7 / 91.3 / 100.7 tok/s** |
| **Median / Mean Wall-Clock (All 36)** | 12.1s / 20.1s | 70.4s / 124.9s | **16.0s / 38.3s** |
| **Median / Mean Wall-Clock (DuckDB 30)** | 17.0s / 23.5s | 87.5s / 139.7s | **25.1s / 44.3s** |
| **Resident GPU VRAM (Cold / Warm Peak)** | Cloud | **14.78 / 14.95 GiB** (`15,310 MiB`) | **16.73 / 16.98 GiB** (`17,384 MiB`) |
| **Headroom vs 16 GB RTX 5060 Ti (`16,384 MiB`)** | - | **+1.05 GiB spare** | **-1.00 GiB OVER** *(+2.03 GiB vs `UD-IQ2_S`)* |
| **Host CPU RAM RSS (Cold / Warm Peak)** | Cloud | 0.92 / 10.31 GiB (`2.20 GiB RssFile`) | **1.14 / 8.40 GiB** (`0.14 GiB RssFile`) |

*VRAM note:* With `mmproj-BF16.gguf` (0.84 GiB) + 64K `q8_0` KV cache + MTP-2 (~0.37 GiB), `TableFree Q3_K_XL` reaches **16.98 GiB** warm peak VRAM, overflowing a 16 GB GPU unless `mmproj`, MTP-2, or context length is trimmed (e.g., 32K KV or text-only brings it to ~15.4-15.9 GiB). On unified-memory GB10, warm `RssAnon` reflects shared CUDA runtime/graph allocations; file-backed `RssFile` dropped 94% (`2.20 -> 0.14 GiB`) due to removing the engram file.

---

## 2. Exact Regression Breakdown (All 8 `TableFree Q3_K_XL` Failures)

| Case | Category | Baseline | `UD-IQ2_S` | `TableFree Q3_K_XL` | Regression Bucket | Exact Root Cause |
|---|---|---|---|---|---|---|
| `ind-001` | `indic` (Marathi) | PASS | PASS | **FAIL** (0.75) | **Indic-only** | Understood Marathi words (`Wai`, `Koregaon`, 3 completed), but **garbled Devanagari numerals `०-९`** (`45,000 -> 28,600`, `62,500 -> 29,500`, total `1,40,700` vs `2,29,000`). |
| `ind-002` | `indic` (Hindi) | PASS | PASS | **FAIL** (0.33) | **Indic-only** | Understood Hindi text (`Hilsa` stockout), but **garbled Devanagari numerals `०-९`** (`115 -> 78`, `3 -> 9`, sums `28` vs `22` and `293` vs `330`). *(By contrast, Kannada `ind-003` used ASCII digits and passed 1.00.)* |
| `srv-011` | `pii_column_query` (Marathi SQL) | PASS | PASS | **FAIL** (0.67) | **Indic-only** (currency/symbol token) | DuckDB SQL computed exact `202` and `Indapur = 965881`, then final answer **dropped the leading `9` right after `₹`** (`₹,65,881` -> `₹65,881`). |
| `vis-001` | `vision` (EN dashboard) | PASS | PASS | **FAIL** (0.86) | **Proper nouns / Indian villages** (Vision OCR) | All 4 KPI numbers exact (`181`, `2,078`, `411`, `39`) + `September` + `Khed`, but spelled village **`Vadgaon`** instead of **`Wadgaon`** (`W`/`V` transliteration drift). |
| `srv-021` | `messy_cleaning` (EN) | PASS | PASS | **FAIL** (0.50) | **SQL / DuckDB logic** | Pure English failure: ran `regexp_extract(stipend, '\d+')` **without stripping commas first**, turning `"Rs. 3,000"` into `3` (`61,208` vs `72,000`, wrong top district) after 4 SQL errors. |
| `srv-024` | `multi_sheet_join` (EN) | PASS | PASS | **FAIL** (0.75) | **SQL / DuckDB logic** | Pure English failure: queried only `LIMIT 200 OFFSET 0` on a 220-row applicants table, burned **17,848 output / 8,952 thinking tokens** reconciling manually, and silently dropped the 15 recipients in rows 201-220 (`130` vs `145`, `750K` vs `810K`). |
| `srv-027` | `dashboard_export` (EN) | PASS | FAIL *(HDD timeout)* | **FAIL** (0.83) | **HTML / JS dashboard** + symbol garble | Burned **18,579 tokens**, emitted broken JS syntax (`Invalid shorthand property initializer` in Playwright), omitted overall Control avg (`64,365`), and corrupted `₹` into subscript `₉` (`+₉7,842`). |
| `srv-029` | `dashboard_export` (EN) | **FAIL** (0.86) | **PASS** (1.00) | **FAIL** (0.93) | **HTML / JS dashboard** *(shared w/ baseline)* | Same Chromium `Identifier 'top' has already been declared` JS global collision as Baseline (`UD-IQ2_S` avoided it). |

---

## 3. Explicit Verdict

**No - regressions are NOT isolated to Indic and proper nouns. Core English DuckDB/SQL and HTML/JS agentic discipline also degrade materially.**

1. **Why Indic & currency broke so sharply:** Removing Qwen4's 41 GB per-layer token-embedding (PLE) table shattered rare non-ASCII token representations - specifically Devanagari digits (`०-९` on `ind-001`/`ind-002`) and the Rupee symbol (`₹` -> `,` on `srv-011` and `₹` -> `₉` on `srv-027`), while Kannada `ind-003` (which used ASCII digits) still passed.
2. **Why an Indic->English translator would NOT rescue TableFree:** Even if a local translator fixed all 3 Indic/symbol cases (`ind-001`, `ind-002`, `srv-011`) and `vis-001`, TableFree still regressed on pure English SQL (`srv-021` comma regex bug, `srv-024` forgot `OFFSET 200`), broke JS syntax on `srv-027`, **nearly tripled SQL error rate (`5.8% -> 15.5%`)**, and **doubled token verbosity (`1,666 -> 2,885` avg output tokens)**, all while consuming **+2.03 GiB MORE VRAM (`16.98` vs `14.95 GiB`)** than `UD-IQ2_S`.
3. **Practical takeaway for Lockstock:** Keep **Unsloth `UD-IQ2_S`** (not TableFree) as the 16 GB GPU champion (`34/36` native accuracy, `14.95 GiB` VRAM, 100% Vision & Indic). What TableFree *did* prove is that **eliminating HDD seek stalls + enabling `--spec-type draft-mtp --spec-draft-n-max 2` yields ~91 tok/s on GB10** - confirming that running `UD-IQ2_S` with its `10.73 GiB` engram shard on a real NVMe SSD + real MTP-2 is the right production configuration.
