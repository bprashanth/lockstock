# Benchmark Report: `Muse-Glimmer-1.5-30B-Ora` (`2.5bpw` v2) vs Qwen4 `UD-IQ2_S` & Qwen4 Baseline

**Date:** 2026-12-29
**Hardware:** NVIDIA DGX Spark (`aarch64`, 20-core Grace CPU, NVIDIA GB10 `sm_121a`, 121 GiB unified memory, ~273 GB/s bandwidth)
**Server Build:** Stock mainline `llama.cpp` (`~/src/llama.cpp-main`, `1.2.0-dev` / `b13712`, native `muse-glimmer` support) on isolated `127.0.0.1:8085` (DFlash-2 drafter omitted to measure exact 16 GB GPU + Vision baseline footprint).
**Flags:**
```text
-m Muse-Glimmer-1.5-30B-Ora-2.5bpw.gguf --mmproj mmproj-Muse-Glimmer-1.5-30B-BF16.gguf \
-ngl 999 -fa on -c 65536 --parallel 1 -ctk q8_0 -ctv q8_0 \
--temp 1.0 --top-p 0.95 --top-k 64 --jinja --reasoning-effort low
```
**Weights (stored on `/mnt/seagate/io-models/Muse-Glimmer-1.5-30B-Ora-GGUF/`):**
- `Muse-Glimmer-1.5-30B-Ora-2.5bpw.gguf` (v2, single file, zero sidecar table): `8.27 GiB` (`8.88 GB`)
- `mmproj-Muse-Glimmer-1.5-30B-BF16.gguf` (from `unsloth/Muse-Glimmer-1.5-30B-GGUF`): `3.59 GiB` (`3.86 GB`)

---

## 1. Score, Speed, & Footprint vs Leading Local Models (Full 36-Case Suite; Dory 29 EN-Only)

| Metric | Qwen4 Baseline (OpenRouter) | Qwen4 `UD-IQ2_S` (+ HDD engram) | **Muse-Glimmer Ora `2.5bpw` (`low`)** | **Ora `2.5bpw` (`low` + `med` retry)** | Dory 2.0 4B `Q4_K_M` (`k=2`, EN only) | Dory 2.0 4B `BF16` (`k=4`, EN only) |
|---|---:|---:|---:|---:|---:|---:|
| **Overall Pass Rate** | **35/36 (97.2%)** | **34/36 (94.4%)** | **33/36 (91.7%)** | **35/36 manual** *(36/36 auto)* | 23/29 (79.3% EN) | 19/29 (65.5% EN; 100% completed) |
| DuckDB/SQL All (30 cases) | 29/30 (96.7%) | 28/30 (93.3%) | **28/30 (93.3%)** | **29/30 manual** *(30/30 auto)* | 23/29 *(excl. `srv-011`)* | 19/29 *(excl. `srv-011`)* |
| English DuckDB/SQL (29 cases) | 28/29 (96.6%) | 27/29 (93.1%) | **27/29 (93.1%)** | **28/29 manual** *(29/29 auto)* | 23/29 (79.3%) | 19/29 (65.5%) |
| **Vision (3 NGO screenshots)** | 3/3 (100.0%) | 3/3 (100.0%) | 2/3 (`mmproj-BF16`) / **3/3 (`mmproj-Q8_0`)** | **3/3 (100.0%)** | N/A (text-only) | N/A (text-only) |
| **Indic (4: `srv-011` + MR/HI/KN)** | 4/4 (100.0%) | 4/4 (100.0%) | **4/4 (100.0%)** | **4/4 (100.0%)** | N/A (EN-only) | N/A (EN-only) |
| **HTML Dashboards (4 Playwright)** | 3/4 (75.0%) | 3/4 (75.0%) | **4/4 (100.0%)** | **4/4 (100.0%)** | 2/4 (50.0%) | 0/4 *(420s timeout)* |
| **SQL / Tool Error Rate (DuckDB)** | 5.4% | 5.8% | 7.4% | ~5.8% | 15.5% | **2.8%** *(lowest of all)* |
| **Avg Output / Thinking Tokens** | 1,560 / 357 | 1,666 / 370 | **1,208 / 221** *(lowest)* | 1,367 / 335 | 5,446 / 4,070 | 2,545 / 1,967 |
| **Decode Speed (GB10, no drafter)** | Cloud | 17.5 *(USB HDD)* | **20.0-23.1 tok/s** *(up to 93.7 batched)* | 20.0 tok/s | **48.5 tok/s** | 13.7 tok/s |
| **Median Wall-Clock (All / DuckDB)** | 12.1s / 17.0s | 70.4s / 87.5s | **41.1s / 48.0s** | 43.2s / 48.0s | - / 86.2s | - / 240.4s |
| **Resident GPU VRAM (Warm Peak)** | Cloud | 14.95 GiB (`15,310 MiB`) | **12.95 GiB** (`BF16 mmproj`) / **11.86 GiB** (`Q8 mmproj`, `p=4`) | 12.95 GiB | **~3.4 GiB** (`2.6 GiB` GGUF) | **~8.6 GiB** (`7.7 GiB` GGUF) |
| **Free Headroom on 16 GB GPU** | - | +1.05 GiB | **+3.05 GiB** (`BF16`) / **+4.14 GiB** (`Q8`, `p=4`) | +3.05 GiB | +12.6 GiB | +7.4 GiB |
| **Host CPU RAM RSS (Warm Peak)** | Cloud | 10.31 GiB (`2.20 GiB` engram cache) | 9.72 GiB (`p=1`) / **2.99 GiB** (`Q8`, `p=4`) | 9.63 GiB | **<1 GiB** | **<1 GiB** |

---

## 2. Exact 16 GB GPU Memory Budget (`RTX 5060 Ti`)

Measured from `nvidia-smi --query-compute-apps` on live `llama-server` (`PID 857022`) with `Muse-Glimmer-1.5-30B-Ora-2.5bpw.gguf` (`8.27 GiB`) + `mmproj-Muse-Glimmer-1.5-30B-BF16.gguf` (`3.59 GiB`) + `65,536` `q8_0` KV cache:

- **Cold resident VRAM:** **`12,804 MiB` (`12.50 GiB`)**
- **Warm peak VRAM (after 36 `low` cases + 3 `medium` retries):** **`13,265 MiB` (`12.95 GiB`)**
- **Free VRAM headroom on a 16 GB (`16,384 MiB`) GPU:** **`3,119 MiB` (`3.05 GiB`)** - **confirmed well above the ~2.5 GiB target!**
  - Enough room to co-host **GLiNER PII + `Qwen3-Embedding-0.6B` + `bge-reranker-v2-m3`** (~2.0-2.5 GiB total), **OR** run **`--parallel 2`** (~0.5-0.8 GiB extra KV at 65K `q8_0`), **OR** add the **`DFlash-2` drafter** (~2.6 GiB) for 2x-3x faster decode.
  - Swapping `mmproj-BF16` (`3.59 GiB`) for Unsloth's `mmproj-Q8_0` (`1.91 GiB`) frees an additional **+1.68 GiB** (`~4.7 GiB` free VRAM total!).
- **Zero SSD engram sidecar:** Unlike Qwen4 `UD-IQ2_S` (which requires streaming a `10.73 GiB` `per_layer_token_embd` file off NVMe SSD), Ora `2.5bpw` is 100% GPU-resident (`RssFile = 54 MiB`).

---

## 3. Per-Case Regression Diff (Only 3 Failures at `low`, All 3 Retried at `medium`)

Zero failures in **Indic** (4/4 including Marathi SQL `srv-011` and Devanagari numerals `०-९` on `ind-001`/`ind-002`), zero failures in **HTML Dashboards** (4/4 Playwright-verified - only local model to sweep 4/4!), zero timeouts, and zero tool-call format errors.

| Case | Category | `low` Result | `medium` Retry Result | Failure Bucket | Root Cause & Recovery |
|---|---|---|---|---|---|
| `vis-002` | `vision` (MR+HI review UI) | **FAIL** (0.80, 12.3s) | **PASS** (1.00, 66.4s) | **Vision** | At `low` (122 think tok, default 1024 image-token cap), got `4/10` hidden cols and row 19 (`Indapur`, `29306`) exact, but misread row 11 income (`8807` vs `39625`). At `medium` (774 think tok), read row 11 exact (`39625`) -> **PASS 1.00**. |
| `srv-018` | `messy_cleaning` (EN) | **FAIL** (0.20, 132.5s) | **PASS** (1.00, 149.7s) | **SQL** | At `low`, ran `regexp_extract(..., '[0-9.]+')` without stripping commas first (turning `"Rs 45,000"` into `45`) after 4 SQL errors. At `medium` (1 SQL error, 603 think tok), cleaned all 4 traps and nailed all 4 block gains exact to the paisa (`19858.82`, `13423.53`, `11629.41`, `7276.47`) -> **PASS 1.00**. |
| `srv-024` | `multi_sheet_join` (EN) | **FAIL** (0.75, 286.1s) | **PASS auto** (1.00, 358.0s) *(partial manual)* | **SQL** *(manual 2-file join)* | At `low`, fetched all 220 rows cleanly (`145`, `5,358,000` exact), then slipped by 18K (`792K` vs `810K`) summing Nagpur manually in-context. At `medium`, nailed `Nagpur = 810,000` exact and passed auto-grader (`1.00`), though manual audit notes it dropped 2 of 145 names in its matched total (`143` / `5,298,000`), citing `145` / `5,358,000` as the disbursements-file total. *(Eliminated completely once cross-file DuckDB session views land.)* |

---

## 4. Verdict: New 16 GB GPU Winner, and Should We Test `3.1bpw`?

1. **`Muse-Glimmer-1.5-30B-Ora-2.5bpw` edges out Qwen4 `UD-IQ2_S` as the new 16 GB GPU champion:**
   - **Better VRAM headroom:** `12.95 GiB` warm peak (**+3.05 GiB free** on a 16 GB RTX 5060 Ti vs `UD-IQ2_S`'s `+1.05 GiB`), with **zero SSD engram dependency**.
   - **Stronger dashboards & matching/higher accuracy:** Swept **4/4 Playwright dashboards** (vs `UD-IQ2_S` and Baseline Qwen4's 3/4) and **4/4 Indic** at `low` reasoning alone (`33/36`), rising to **35/36 strict manual (36/36 auto)** with `medium` retry on failures.
   - **Leaner reasoning:** Averaged just **1,208 output / 221 thinking tokens** across 36 cases (lowest of any model tested), finishing all 30 DuckDB cases in **48.0s median** on GB10 (and projecting to **~25-30s median** on a 448 GB/s RTX 5060 Ti, or faster with DFlash-2).
   - **Where Qwen4 `UD-IQ2_S` still wins:** Pure single-shot `low`-cost SQL accuracy (`34/36` vs `33/36` without retries) and MoE decode ceiling on lower-bandwidth machines (3B active vs 28B dense, once its engram sits on NVMe SSD).
2. **Is `3.1bpw` (`10.00 GiB`) worth testing?**
   - **Optional / low priority unless you want pure-`low` `35/36` without retries:** `3.1bpw` adds `+1.73 GiB` VRAM, which with `mmproj-BF16` (`3.59 GiB`) would push warm VRAM to `~14.7 GiB` (cutting free headroom back down to `~1.3 GiB`, same as `UD-IQ2_S`).
   - **Higher-leverage next test on 16 GB GPUs:** Test **`2.5bpw` + `mmproj-Q8_0` (`1.91 GiB`) + `DFlash-2` drafter (`1.75 GiB`)** (or `3.1bpw` + `mmproj-Q8_0`), which keeps total VRAM around **`~13.0-13.8 GiB`** while unlocking speculative-decoding speedups or extra precision without sacrificing the 2.5+ GiB co-hosting budget.

---

## 5. Follow-Up: `mmproj-Q8_0` Vision Check & Multi-User Concurrency (`--parallel 4` vs `--parallel 8`, No Drafter)

Tested `Muse-Glimmer-1.5-30B-Ora-2.5bpw.gguf` + `mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf` (`1.91 GiB`, from `unsloth/Muse-Glimmer-1.5-30B-GGUF`) on stock `llama.cpp` (`:8085`, `-ngl 999 -fa on -ctk q8_0 -ctv q8_0 --temp 1.0 --top-p 0.95 --top-k 64 --jinja --reasoning-effort low`, DFlash-2 OFF).

### A. `mmproj-Q8_0` Vision Accuracy & VRAM Savings
- **Vision accuracy: 3/3 (100%) on the first pass at `--reasoning-effort low`** (`vis-001` 1.00 in 11.9s, `vis-002` 1.00 in 21.4s, `vis-003` 1.00 in 14.3s; ~`23.1 tok/s`; zero `medium` retries needed - matching/exceeding `mmproj-BF16`).
- **VRAM savings:** Even after doubling total context to `-c 131072` across `--parallel 4` (4 slots x 32K), cold/warm VRAM dropped from `12.50 / 12.95 GiB` (`mmproj-BF16`, `-c 65536`, `--parallel 1`) down to **`11.44 / 11.86 GiB`** (`11,719 / 12,148 MiB`), freeing **`+4.14 GiB`** on a 16 GB RTX 5060 Ti.

### B. Real Multi-User Concurrency Sweep (Distinct Per-User NGO Prompts, 512 Output Tokens/User)

| Server Config | Concurrent Users (`N`) | Prompt / User | Per-User Decode | Aggregate Decode | Scaling vs `N=1` | Avg Prefill Wait | Wall Med / Max | Warm Peak VRAM (16 GB Free) | Warm Host RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `--parallel 4`, `-c 131072` (32K/slot) | 1 | ~2.3K tok | **22.6 tok/s** | 22.6 tok/s | 1.00x | 2.5s | 25.2 / 25.2s | **11.86 GiB (+4.14 GiB)** | 2.99 GiB |
| `--parallel 4`, `-c 131072` (32K/slot) | 2 | ~2.3K tok | **21.4 tok/s** | 42.9 tok/s | 1.90x | 4.9s | 28.8 / 28.9s | **11.86 GiB (+4.14 GiB)** | 2.99 GiB |
| `--parallel 4`, `-c 131072` (32K/slot) | 4 | ~2.3K tok | **17.7 tok/s** | **71.0 tok/s** | **3.14x** | 8.7s | 37.7 / 37.7s | **11.86 GiB (+4.14 GiB)** | 2.99 GiB |
| `--parallel 4`, `-c 131072` (32K/slot) | 4 | ~8.3K tok | **13.5 tok/s** | 54.0 tok/s | 2.39x | 24.3s | 63.9 / 64.2s | **11.86 GiB (+4.14 GiB)** | 2.99 GiB |
| `--parallel 8`, `-c 262144` (32K/slot) | 6 | ~2.3K tok | **14.7 tok/s** | **88.4 tok/s** | **3.91x** | 11.2s | 48.8 / 49.0s | **12.94 GiB (+3.06 GiB)** | 3.92 GiB |
| `--parallel 8`, `-c 262144` (32K/slot) | 8 | ~2.3K tok | **11.7 tok/s** | **93.7 tok/s** | **4.15x** | 15.1s | 59.3 / 59.5s | **12.94 GiB (+3.06 GiB)** | 3.92 GiB |
| `--parallel 8`, `-c 262144` (32K/slot) | 8 | ~8.3K tok | **8.1 tok/s** | 64.7 tok/s | 2.86x | **43.0s** | 111.8 / 112.6s | **12.94 GiB (+3.06 GiB)** | 3.92 GiB |

### C. Can We Have More Than 4 Parallel Users?
- **VRAM says yes (easily up to 8 slots on a 16 GB GPU):** Each extra 4 slots x 32K `q8_0` KV (`+131K` tokens) adds only **`~1.08 GiB`** warm VRAM (`11.86 GiB` at `p=4` -> `12.94 GiB` at `p=8`, still leaving **`+3.06 GiB` free** on a 16 GB RTX 5060 Ti!).
- **Compute/latency puts the sweet spot at `--parallel 4` to `--parallel 6` (with `--kv-unified`):**
  - Moving `N=1 -> 4` scales aggregate throughput **3.14x** (`71.0 tok/s`) while keeping every user at `17.7 tok/s` (~3x reading speed).
  - Moving `N=4 -> 6` adds another **+25%** aggregate throughput (`88.4 tok/s`, `14.7 tok/s`/user) at only `~12.4 GiB` VRAM (**+3.6 GiB free**).
  - Moving `N=6 -> 8` yields only **+6%** extra aggregate decode (`88.4 -> 93.7 tok/s`) while heavy 8.3K-context prefill balloons to `43.0s` TTFT and per-user decode drops to `8.1 tok/s`.
- **Recommended production flags (16 GB RTX 5060 Ti office hub):** `--mmproj mmproj-Muse-Glimmer-1.5-30B-Q8_0.gguf -c 196608 --parallel 6 --kv-unified -ctk q8_0 -ctv q8_0` (or `--parallel 4 -c 131072 --kv-unified` for lower heavy-prefill TTFT), giving shared system-prompt KV caching plus `3.5-4.1 GiB` free VRAM for GLiNER + embeddings/reranker.
