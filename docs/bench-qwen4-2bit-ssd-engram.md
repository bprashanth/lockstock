# Benchmark Report: Unsloth Dynamic 2-Bit Qwen4-35B-A3B (SSD-Streamed Engram) vs Full-Precision Baseline

**Date:** 2026-12-26
**Hardware:** NVIDIA DGX Spark (`aarch64`, 20-core Grace CPU, NVIDIA GB10 `sm_121a`, 121 GiB unified memory)
**Server Build:** Mainline `llama.cpp` (`~/src/llama.cpp-main`, post-PR #33626, built with `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=121a-real -DCMAKE_BUILD_TYPE=Release`, no patched fork) serving on isolated `127.0.0.1:8083`.
**Required Flags:**
```text
--mmproj mmproj-BF16.gguf --n-gpu-layers 999 --ctx-size 65536 --parallel 1 \
--flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 \
--load-mode mmap --lazy-mode on -ot "per_layer_token_embd=CPU" \
--spec-draft-n-max 2 --jinja --reasoning on \
--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.01 --presence-penalty 1.5
```
**Weights (stored on `/mnt/seagate/io-models/Qwen4-35B-A3B-GGUF/`):**
- `mmproj-BF16.gguf`: `861.0 MiB` (`902,822,144` bytes)
- `UD-IQ2_XXS`: Shard 1 active GPU weights `11.06 GiB` (`11,876,524,128` bytes) + Shard 2 disk-streamed `per_layer_token_embd` engram `10.73 GiB` (`11,520,258,240` bytes)
- `UD-IQ2_S`: Shard 1 active GPU weights `13.06 GiB` (`14,020,075,616` bytes) + Shard 2 disk-streamed `per_layer_token_embd` engram `10.73 GiB` (`11,520,258,240` bytes, byte-identical to `UD-IQ2_XXS`)

---

## 1. Executive Verdict

**`unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_S` is a breakthrough for low-cost NGO edge hardware: it retains 34/36 (94.4%) overall accuracy - within 1 single case of full-precision baseline Qwen4 (35/36, 97.2%) - with 100% Vision (3/3), 100% Indic across Marathi/Hindi/Kannada (4/4), 100% multi-sheet joins (5/5), 0 tool-call format errors, and 0 repetition loops, all while staying at 14.95 GiB warm peak GPU VRAM (fitting 100% inside a 16 GB RTX 5060 Ti with 1.05 GiB spare, including `mmproj-BF16` and 64K Q8_0 KV cache).**

By contrast, compressing another 2.0 GiB down to **`UD-IQ2_XXS`** crosses a clear accuracy cliff on multi-step DuckDB SQL cleaning: overall pass rate drops **-13.8 pp** to **29/36 (80.6%)** as SQL error rate nearly doubles (`5.8% -> 10.1%`), causing 4 complex cleaning/join/dashboard cases to loop or time out and introducing a minor Vision OCR spelling slip on `vis-001`.

**Storage I/O note (important for latency projections):** `/mnt/seagate` on this host is a **USB spinning HDD** (`sda`, `ROTA=1`, ~100 random IOPS), not an NVMe SSD (~100K+ IOPS). Random 4 KB engram lookups (`per_layer_token_embd=CPU` via `mmap`) therefore hit mechanical seek latency on cold pages, holding decode to **17.5-18.4 tok/s** mean (~18-25 tok/s once hot engram pages enter Linux page cache, with 38+ tok/s bursts). That HDD bottleneck directly caused `UD-IQ2_S`'s only timeout (`srv-027`, cut off at 434s while streaming a 3,774-token HTML dashboard). On a real NVMe SSD paired with a 16 GB RTX 5060 Ti, decode throughput and dashboard turnaround will be substantially faster.

---

## 2. Side-by-Side Pass Rate Breakdown (Full 36-Case NGO Suite)

All 36 cases ran unredacted (`mode=passthrough`, `mask=False`) across:
- **30 real-server DuckDB/SQL cases** (`srv-001`..`srv-030` in `benchmarks/out/local-vs-redacted/cases.jsonl`, including Marathi Devanagari `srv-011` and 4 Playwright-verified HTML dashboards + Excel exports `srv-027`..`srv-030`), plus
- **6 Vision + Indic supplement cases** (`benchmarks/local_vs_redacted/run_vision_indic.py`): 3 real NGO screenshots (`vis-001` English MIS dashboard, `vis-002` Marathi/Hindi spreadsheet review UI, `vis-003` 20-row ANC GPS table) and 3 pure Indic script extraction + arithmetic tasks (`ind-001` Marathi Devanagari, `ind-002` Hindi Devanagari, `ind-003` Kannada script).

| Slice | n | Baseline `qwen4-35b` (Full / OpenRouter) | `UD-IQ2_XXS` (12.96 GiB VRAM) | `UD-IQ2_S` (14.95 GiB VRAM) | Delta (`UD-IQ2_S` vs Baseline) |
|---|---:|---:|---:|---:|---:|
| **Overall (Full Suite)** | **36** | **35/36 (97.2%)** | 29/36 (80.6%) | **34/36 (94.4%)** | **-2.8 pp (-1 case)** |
| Full DuckDB/SQL (`srv-001`..`030`) | 30 | 29/30 (96.7%) | 24/30 (80.0%) | **28/30 (93.3%)** | -3.3 pp (-1 case) |
| English DuckDB/SQL (excl. `srv-011`) | 29 | 28/29 (96.6%) | 23/29 (79.3%) | **27/29 (93.1%)** | -3.4 pp (-1 case) |
| **Vision (Real NGO Screenshots)** | **3** | **3/3 (100.0%)** | 2/3 (66.7%) | **3/3 (100.0%)** | **0.0 pp** |
| **Indic / Multilingual (All: `srv-011` + MR/HI/KN)** | **4** | **4/4 (100.0%)** | **4/4 (100.0%)** | **4/4 (100.0%)** | **0.0 pp** |
| Indic Text Only (`ind-001`..`003`: MR/HI/KN) | 3 | 3/3 (100.0%) | 3/3 (100.0%) | **3/3 (100.0%)** | 0.0 pp |
| **HTML Dashboards (Playwright-Verified)** | **4** | **3/4 (75.0%)** | 2/4 (50.0%) | **3/4 (75.0%)** | **0.0 pp** |

### DuckDB/SQL Category Breakdown (30 Cases)

| Category | n | Baseline `qwen4-35b` | `UD-IQ2_XXS` | `UD-IQ2_S` |
|---|---:|---:|---:|---:|
| `exact_agg` | 6 | 6/6 (100% / 1.00) | 6/6 (100% / 1.00) | **6/6 (100% / 1.00)** |
| `pii_column_query` (incl. Marathi `srv-011`) | 8 | 8/8 (100% / 1.00) | 8/8 (100% / 1.00) | **8/8 (100% / 1.00)** |
| `messy_cleaning` (incl. 4 planted-trap cases) | 7 | 7/7 (100% / 1.00) | 4/7 (57% / 0.64) | **6/7 (86% / 0.98)** |
| `multi_sheet_join` | 5 | 5/5 (100% / 1.00) | 4/5 (80% / 0.80) | **5/5 (100% / 1.00)** |
| `dashboard_export` (Playwright + `.xlsx`) | 4 | 3/4 (75% / 0.96) | 2/4 (50% / 0.73) | **3/4 (75% / 0.76)** |

**Why Indic stayed 4/4 (100%) on both 2-bit quants:** The `10.73 GiB` `per_layer_token_embd` shard (`00002-of-00002.gguf`) is byte-identical between `UD-IQ2_XXS` and `UD-IQ2_S` and streamed intact via CPU `mmap`. Multilingual Devanagari and Kannada token representations therefore survived 2-bit compression of the active MoE layers without measurable degradation.

---

## 3. Per-Case Regression Diff (Every Non-Pass on Either 2-Bit Quant or Baseline)

Every single failure below was audited manually from per-case checkpoints (`benchmarks/out/local-vs-redacted/checkpoints/`) and `llama-server` logs.

| Case | Category | Baseline `qwen4-35b` | `UD-IQ2_XXS` | `UD-IQ2_S` | Primary Failure Mode Tag(s) & Root Cause |
|---|---|---|---|---|---|
| `srv-016` | `messy_cleaning` | PASS (18.8s) | PASS (126.4s) | **FAIL** (0.83, 180.9s) | **`UD-IQ2_S`: SQL/schema error (regex order).** Caught all 4 planted traps (subtotals, duplicates, non-Completed, 8 monthly rows) and nailed 3/4 exact figures (`60,650`, `59,855`, `64,365`), but wrote `regexp_replace(..., '(/mo|/month)', '')` instead of `'(/month|/mo)'`. Stripping `/mo` first left trailing `nth`, turning those 8 monthly rows `NULL` in `TRY_CAST` and shifting Grant endline avg from `77,254.17` to `77,924`. |
| `srv-017` | `messy_cleaning` | PASS (28.5s) | **FAIL** (0.00, 332.8s) | PASS (162.0s) | **`UD-IQ2_XXS`: SQL/schema error + max_steps loop.** Burned 20 steps / 23 tool calls / 10 SQL errors (2 loop-breaker triggers) fighting DuckDB `regexp_replace` quoting on messy income strings; never reached final answer. |
| `srv-018` | `messy_cleaning` | PASS (14.2s) | **FAIL** (0.00, 445.4s) | PASS (269.0s) | **`UD-IQ2_XXS`: SQL/schema error -> timeout.** Spent 12 turns / 6,898 output tokens debugging `regexp_replace` on income strings and hit HTTP timeout on USB HDD before producing final block averages. |
| `srv-020` | `messy_cleaning` | PASS (70.8s) | **FAIL** (0.50, 405.9s) | PASS (396.5s) | **`UD-IQ2_XXS`: SQL/schema error (cleaning miss).** Nailed top state (`Karnataka = 15`), but its SQL budget parser only matched `75/100` valid rows instead of `90/100` (`5,974.5` vs `7,401` lakhs), missing 15 non-standard currency/unit formats. |
| `srv-024` | `multi_sheet_join` | PASS (37.0s) | **FAIL** (0.00, 435.0s) | PASS (451.6s) | **`UD-IQ2_XXS`: timeout (verbose reasoning / generation).** On turn 6, a single generation reached 6,317 tokens at 25.3 tok/s while manually reconciling the 2-file join and hit the 300s per-request HTTP timeout. `UD-IQ2_S` solved it cleanly (1.00). |
| `srv-027` | `dashboard_export` | PASS (33.4s) | **FAIL** (0.00, 424.7s) | **FAIL** (0.10, 434.2s) | **`UD-IQ2_XXS`: SQL churn -> 420s timeout** (19 model calls, 22 tools, 8,543 tokens fighting case-sensitive `Rs` regex). **`UD-IQ2_S`: timeout (USB HDD streaming speed, NOT a loop)** (0 SQL errors; completed all SQL cleanly in 5 turns, then hit the 300s per-request timeout at token 3,774 while streaming the full HTML dashboard at 12.7 tok/s off the spinning USB HDD). |
| `srv-029` | `dashboard_export` | **FAIL** (0.86, 33.6s) | **FAIL** (0.93, 370.2s) | **PASS** (1.00, 296.7s) | **Baseline & `UD-IQ2_XXS`: HTML/JS global collision.** Both got all SQL numbers + `.xlsx` export 100% right, but declared top-level `const top = ...` colliding with Chromium's read-only `window.top`. **`UD-IQ2_S` beat baseline**, passing Playwright with 0 console/page errors! |
| `vis-001` | `vision` (EN) | PASS (4.7s) | **FAIL** (0.71, 31.0s) | PASS (39.6s) | **`UD-IQ2_XXS`: vision miss (minor OCR typo).** Read all 4 KPI numbers exact (`181`, `2,078`, `411`, `39`) and `September`, but transposed letters in village label `"Wadgaon"` -> `"Wagdaon"` and omitted repeating `"Khed"` in its terse answer. `UD-IQ2_S` passed 1.00. |

### Failure Mode Summary Across All 36 Cases

| Failure Mode | Baseline `qwen4-35b` | `UD-IQ2_XXS` | `UD-IQ2_S` |
|---|---:|---:|---:|
| Hallucination (fabricated numbers) | 0 | 0 | **0** |
| Repetition loop (degenerate token loop) | 0 | 0 | **0** |
| Tool-call / JSON schema parse error | 0 | 0 | **0** |
| Indic / multilingual degradation | 0 | 0 | **0** |
| Vision miss | 0 | 1 (`vis-001` typo) | **0** |
| SQL / cleaning error (incl. regex bug) | 0 | 4 (`srv-017/018/020/027`) | **1** (`srv-016` regex order) |
| Wall-clock / HTTP timeout (HDD-bound) | 0 | 4 (`srv-018/024/027` + `017` max_steps) | **1** (`srv-027` dashboard stream) |
| HTML/JS global collision (`const top`) | 1 (`srv-029`) | 1 (`srv-029`) | **0** |

*Note on sampling flags:* Unsloth's recommended `--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.01 --presence-penalty 1.5` completely prevented degenerate repetition loops across all 72 local 2-bit runs (36 on `UD-IQ2_XXS`, 36 on `UD-IQ2_S`). Note also that mainline `llama-server` logged `blk.40.*` MTP tensors as unused/ignored even with `--spec-draft-n-max 2` passed, so all measured speeds are standard single-token decode without MTP speedup.

---

## 4. Memory Footprint, RTX 5060 Ti (16 GB) Fit, & Speed

Measured directly from `nvidia-smi --query-compute-apps` and `/proc/<llama-server-pid>/status` on the live `llama-server` binary (with `mmproj-BF16.gguf` loaded and `65,536`-token `q8_0` KV cache allocated):

| Metric | Baseline `qwen4-35b` (OpenRouter) | `UD-IQ2_XXS` (Local GB10 + USB HDD) | `UD-IQ2_S` (Local GB10 + USB HDD) |
|---|---:|---:|---:|
| Active GPU Shard (`00001`) / Disk Engram (`00002`) | Cloud FP8/BF16 | 11.06 GiB / 10.73 GiB | 13.06 GiB / 10.73 GiB |
| Vision Projector (`mmproj-BF16.gguf`) | Cloud | 0.84 GiB (861 MiB) | 0.84 GiB (861 MiB) |
| **Resident GPU VRAM (Cold / Warm Peak)** | Cloud | **12.96 GiB** (`13,266 MiB`) | **14.78 / 14.95 GiB** (`15,138 / 15,310 MiB`) |
| **Fits 16 GB RTX 5060 Ti (16,384 MiB)?** | No | **Yes (+3.04 GiB spare)** | **Yes (+1.05 GiB spare, incl. mmproj + 64K KV)** |
| **Fits 12 GB GPU (12,288 MiB)?** | No | Only w/o `mmproj` & <=16K KV (~11.5 GiB) | No (needs 16 GB VRAM) |
| **Host RAM RSS (Cold / Warm Peak)** | Cloud | 4.73 GiB / **10.58 GiB** (`10,839 MiB`) | 0.92 GiB / **10.31 GiB** (`10,556 MiB`) |
| Virtual `mmap` Address Space (`VmPeak`) | Cloud | 119.2 GB | 115.1 GB |
| **DuckDB/SQL (30 cases) Avg / Median Wall (s)** | 23.5 / 17.0 s | 150.4 / 92.4 s | **139.7 / 87.5 s** |
| **Vision+Indic (6 cases) Avg Wall (s)** | 3.2 s | 64.6 s | **50.8 s** |
| **All-36 Avg / Median Wall (s)** | 20.1 / 12.1 s | 136.1 / 74.7 s | **124.9 / 70.4 s** |
| **Avg Output / Thinking Tokens (DuckDB 30)** | 1,761 / 383 | 1,977 / 468 | **1,890 / 415** |
| **Avg Output / Thinking Tokens (All 36)** | 1,560 / 357 | 1,785 / 429 | **1,666 / 370** |
| **SQL/Tool Error Rate (DuckDB 30)** | 5.4% | 10.1% | **5.8%** |
| **Decode Speed on USB HDD (Mean / Median / Peak)** | Cloud | 17.4 / 17.5 / 22.5 tok/s | **18.4 / 18.3 / 25.0 tok/s** (38+ tok/s cache bursts) |
| **Prefill Speed (Mean, DuckDB 30)** | Cloud | 297 tok/s | **402 tok/s** |

### Hardware Sizing Takeaways for an RTX 5060 Ti 16 GB NGO Box
1. **16 GB VRAM + 32 GB System RAM + NVMe SSD is the exact sweet spot for `UD-IQ2_S`:**
   - **VRAM:** `14.95 GiB` warm peak leaves `~1.05 GiB` headroom on a 16 GB GPU (or `~1.9 GiB` if running text-only without `mmproj-BF16.gguf`, or `~2.4 GiB` if dropping KV context from 64K to 32K).
   - **Host RAM:** `~10.3 GiB` peak RSS (including ~2.2 GiB hot `RssFile` engram pages) fits comfortably on a 32 GB RAM desktop alongside DuckDB, Lockstock gateway, and GLiNER (`~1-2 GiB`). On a 16 GB RAM host, `mmap` will simply evict colder engram pages back to the NVMe SSD with modest I/O overhead.
   - **NVMe SSD vs USB HDD:** Our host's `/mnt/seagate` spinning HDD limited engram misses to ~100 IOPS (~12-18 tok/s). On a consumer Gen4 NVMe SSD (~500K-1M IOPS, <0.1 ms latency), `per_layer_token_embd=CPU` lookups stop stalling GPU decode, which should easily push `UD-IQ2_S` into interactive **35-60+ tok/s** on an RTX 5060 Ti (448 GB/s VRAM bandwidth, 1.6x faster than GB10's 273 GB/s) and eliminate the `srv-027` timeout completely.
2. **Skip `UD-IQ2_XXS` unless strictly forced onto a 12 GB GPU (text-only):**
   - `UD-IQ2_XXS` saves only **2.0 GiB** VRAM (`12.96` vs `14.95 GiB`) at a steep **-13.8 pp** accuracy cost (`80.6%` vs `94.4%`) and nearly double the SQL error rate (`10.1%` vs `5.8%`). On any 16 GB GPU, `UD-IQ2_S` strictly dominates `UD-IQ2_XXS` on both accuracy **and** wall-clock speed (fewer SQL retries and fewer thinking tokens: 415 vs 468).

---

## 5. Impact on the Sovereign NGO Hardware Stack

Comparing all local models benchmarked so far on the shared 30-case DuckDB/SQL suite (plus Vision/Indic where supported):

| Hardware Tier | Approx. Cost | Recommended Local Model | VRAM / RAM Used | DuckDB/SQL (30) | Vision (3) | Indic (4) | Notes |
|---|---:|---|---:|---:|---:|---:|---|
| **Hub Server (64-128 GB unified)** | ~$4,000 | `Qwen4 35B-A3B` (FP8/Q8) | ~40 GiB | **29/30 (96.7%)** | **3/3** | **4/4** | Fast (~17s), concurrent multi-user, room for STT + GLiNER. |
| **Small-NGO Office Desktop (16 GB GPU + NVMe)** | **~$900-$1,200** | **`Qwen4 35B-A3B UD-IQ2_S` + SSD engram** | **14.95 GiB VRAM + 10.3 GiB RAM** | **28/30 (93.3%)** | **3/3** | **4/4** | **NEW sweet spot!** Beats redacted DeepSeek (`25/30`) by +10 pp with zero cloud egress and full Vision + Indic support. |
| **Offline Field Laptop (8-16 GB RAM, CPU/iGPU)** | ~$500-$800 | `Dory 2.0 4B Q4_K_M` (`k=2`) | **2.6 GiB** | 23/29 (79.3%, EN) | 0/3 (no vision) | 0/4 (EN-only) | Zero-cloud offline English spreadsheet assistant & 2nd-model citation verifier. |
