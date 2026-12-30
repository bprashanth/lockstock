# Leading Local Models for Sovereign NGO Infrastructure: Hardware Fit, Concurrency, Speed & Context Guide

**Date:** 2026-12-30
**Previous chapter:** [Local Unredacted MoEs and Looped 4B Models](2026-12-24-local-slm-and-looped-4b-frontier.md)
**Underlying Reports:** [~30B Unredacted vs Redacted DeepSeek](../docs/bench-local-slm-vs-redacted-deepseek.md), [Dory 2.0 4B Looped](../docs/bench-dory2-4b-vs-qwen4-35b.md), [Unsloth 2-Bit Qwen4 + SSD Engram](../docs/bench-qwen4-2bit-ssd-engram.md), [Qwen4 TableFree Q3_K_XL Ablation](../docs/bench-qwen4-tablefree-q3kxl.md), [Muse-Glimmer-1.5 Ora 2.5bpw + Concurrency](../docs/bench-muse-glimmer-ora-2.5bpw.md), [Proposal 06: Model Division](../proposals/06-model-division.md).

After 327+ real-server NGO benchmark runs across 30 DuckDB/SQL spreadsheet cases (including Marathi Devanagari and 4 Playwright-verified HTML dashboards), 3 Vision screenshot OCR cases, 3 Indic script tasks (Marathi/Hindi/Kannada), and live multi-user concurrency sweeps (`N=1..8`), **three open-weights local models** stand out as the clear leaders - each winning a different physical hardware regime because of **compute physics** (dense vs sparse MoE vs looped weights, and KV cache density):

1. **`Muse-Glimmer-1.5-30B-Ora` (`2.5bpw` v2 + `mmproj-Q8_0`):** Dense 28B, ultra-compact VRAM, tiny KV cache, zero disk streaming -> **best for 16 GB & 32 GB discrete GPUs and high-concurrency office hubs.**
2. **`Unsloth Qwen4-35B-A3B` (`UD-IQ2_S` / `UD-Q4_K_M` / `Q8_0` + `mmproj-BF16`):** Sparse 35B-A3B MoE (~3B active params/token) + `10.73 GiB` per-layer token-embedding (PLE/engram) table -> **best for CPU-only DDR5 NUCs, 32-64 GB RAM machines, and maximum single-shot accuracy on 32-128 GB hubs.** *(Note: our TableFree ablation proved the PLE engram table must stay intact; removing it broke Devanagari numerals `०-९`, garbled `₹`, and nearly tripled SQL errors.)*
3. **`NVIDIA Dory 2.0 4B` (Looped: `Q4_K_M` at `k=2` and `BF16` at `k=4`):** Dense looped 4B (2.6 GiB Q4 / 7.7 GiB BF16), 256K native context, English text-only -> **only viable DuckDB/SQL agent for 8-16 GB Raspberry Pi / field laptops, plus an independent 0%-hallucination 2nd-model citation verifier.**

---

## 1. Master Comparison of the Three Leading Local Models

All local metrics below were measured on our NVIDIA DGX Spark (`aarch64`, GB10 `sm_121a`, 121 GiB unified memory, ~273 GB/s bandwidth) using identical Lockstock DuckDB MCP tools (`mode=passthrough`, `mask=False`). OpenRouter `qwen4-35b` and redacted `deepseek-v4.1-1214` are shown as reference anchors.

| Dimension | `Muse-Glimmer-1.5 Ora 2.5bpw` + `mmproj-Q8_0` | `Unsloth Qwen4-35B-A3B` (`UD-IQ2_S` / `UD-Q4_K_M` / `Q8_0`) | `NVIDIA Dory 2.0 4B` (Looped `Q4_K_M k=2` / `BF16 k=4`) | Reference: Qwen4 Full / Redacted DeepSeek |
|---|---|---|---|---|
| **Architecture** | Dense 28B (no engram table) | Sparse MoE 35B (**~3B active**) + 20B PLE engram | Dense 4B looped `k` times (`k=2..4`) | 35B-A3B / Cloud Frontier |
| **Disk / Weight Footprint** | **8.27 GiB** LLM + **1.91 GiB** `mmproj-Q8_0` = **10.18 GiB** | `UD-IQ2_S`: **13.06 + 10.73 GiB** (`+0.84` mmproj)<br>`UD-Q4_K_M`: **22.04 + 10.73 GiB**<br>`Q8_0`: **35.61 + 20.27 GiB** | `Q4_K_M`: **2.6 GiB**<br>`BF16`: **7.7 GiB** | Cloud API |
| **Active Bytes Read / Token** | ~**8.3 GB/tok** (all 28B weights) | **~1.0 GB/tok** (`UD-IQ2_S`) / **~1.5 GB/tok** (`Q4_K_M`) | **~4.3 GB/tok** (`Q4 k=2`) / **~20 GB/tok** (`BF16 k=4`) | - |
| **Overall NGO Score (36 cases)** | **33/36 (91.7%)** at `low` -> **35/36 manual (36/36 auto)** w/ `med` retry | **`UD-IQ2_S`: 34/36 (94.4%)** single-shot *(Full: 35/36 = 97.2%)* | `Q4 k=2`: **23/29 (79.3% EN)**<br>`BF16 k=4`: 19/29 (100% on completed) | 35/36 (97.2%) / 25/30 (83.3% redacted) |
| **English DuckDB/SQL (29)** | **27/29** (`low`) -> **28/29** (`med` retry) | **27/29** (`UD-IQ2_S`) / **28/29** (Full) | 23/29 (`Q4 k=2`) / 19/29 (`BF16 k=4`) | 28/29 / 24/29 |
| **Vision OCR (3 screenshots)** | **3/3 (100%)** at `low` (`mmproj-Q8_0`) | **3/3 (100%)** (`mmproj-BF16`) | **None** (text-only) | 3/3 / - |
| **Indic (4: Marathi SQL + MR/HI/KN)** | **4/4 (100%)** (incl. Devanagari `०-९`) | **4/4 (100%)** (incl. Devanagari `०-९`) | **None** (English-only) | 4/4 / - |
| **HTML Dashboards (4 Playwright)** | **4/4 (100%)** *(only local model to sweep 4/4!)* | **3/4 (75%)** (`UD-IQ2_S` & Full) | 2/4 (`Q4 k=2`) / 0/4 (`BF16 k=4` timeout) | 3/4 / 3/4 |
| **SQL Error Rate / Hallucinations** | 7.4% (`low`) / ~5.8% (`med`) / **0** | **5.8%** (`UD-IQ2_S`) / **0** | 15.5% (`Q4 k=2`) / **2.8% (`BF16 k=4`, lowest!)** / **0** | 5.4% / 3.3% |
| **Avg Output / Thinking Tok** | **1,208 / 221** *(most concise!)* | 1,666 / 370 (`UD-IQ2_S`) | 5,446 / 4,070 (`Q4 k=2`) / 2,545 / 1,967 (`BF16 k=4`) | 1,560 / 357 |
| **Measured GB10 Decode (`N=1`)** | **20.0-23.1 tok/s** *(up to **93.7 tok/s** at `N=8`)* | 17.5 tok/s *(USB HDD engram)* / ~60-90 tok/s *(RAM + MTP-2)* | **48.5 tok/s** (`Q4 k=2`) / 13.7 tok/s (`BF16 k=4`) | Cloud |
| **KV Cache Cost (`q8_0`)** | **~7 KB/token** *(131K = ~0.9 GiB; 262K = ~1.8 GiB!)* | **~24-32 KB/token** *(64K = ~1.5-2.0 GiB)* | **~16-24 KB/token** *(last-loop KV caching -> 256K native)* | - |
| **Warm VRAM (Measured, GB10)** | **11.86 GiB** (`p=4, 131K`) / **12.94 GiB** (`p=8, 262K`) | **14.95 GiB** (`UD-IQ2_S, p=1, 64K`) + 10.3 GiB host RSS | **~3.4 GiB** (`Q4 k=2, 64K`) / **~8.6 GiB** (`BF16 k=4, 64K`) | - |

---

## 2. Which Model Fits Each Hardware Tier?

Numbers labeled **(measured)** come directly from our DGX Spark GB10 benchmarks; hardware figures for Raspberry Pi 5, CPU-only NUCs, RTX 5060 Ti, and RTX 5090 are bandwidth- and memory-grounded engineering projections based on each model's exact measured byte footprint and active bytes/token.

### Tier 1: Raspberry Pi 5 (8 GB or 16 GB RAM, CPU-Only, ~17 GB/s LPDDR4X)

| Model | Fits? | Practical Verdict | Est. Speed (`N=1`) | Max Concurrency | Practical Context |
|---|---|---|---|---|---|
| **`Dory 2.0 4B Q4_K_M` (`k=2`, 2.6 GiB)** | **Yes (8 GB & 16 GB Pi 5)** | **ONLY viable agentic model.** Handles English `exact_agg` (6/6) & `pii_column_query` (7/7) completely offline. | **~2.5-3.5 tok/s** | **1 user** (strictly single-user / batch) | **8K-16K** (8 GB Pi) / **32K-64K** (16 GB Pi) |
| `Muse-Glimmer Ora 2.5bpw` (10.2 GiB) | No on 8 GB; barely loads on 16 GB (text-only) | **Not practical:** 8.3 GB/tok on 17 GB/s bus = **~1.2-1.8 tok/s** (~8-15 min/query). | ~1.2-1.8 tok/s | 1 (unusable interactively) | <=8K (16 GB Pi, no vision) |
| `Unsloth Qwen4` (`23.8-32.8 GiB`) | **No** | Cannot fit in 8-16 GB RAM; swapping to SD/NVMe stalls to <0.5 tok/s. | N/A | N/A | N/A |

**Pi 5 Reality Check:** Because Dory 2.0 4B averages ~5,400 output tokens on messy spreadsheets (though only ~600-1,500 tokens on simple `exact_agg` / `pii_column_query`), a 2.5-3.5 tok/s Raspberry Pi 5 is **not** an interactive dashboard box. Set `--reasoning-budget 1024` (or use it for **offline single-user English lookups and overnight PDF/field-log extraction** at ultra-low power ~12W). If a Pi 5 needs Indic text, pair Dory with a tiny 1B-3B multilingual model or upgrade to a 32-64 GB NUC.

---

### Tier 2: ASUS NUC / Mini-PC, CPU-Only (No Discrete GPU; Dual-Channel DDR5 @ ~65-85 GB/s)

On a CPU-only mini-PC, **active weight bytes per token** completely flips the ranking from GPUs: **Qwen4's sparse 3B-active MoE crushes dense 28B Muse-Glimmer by 3x-5x on decode speed!**

| NUC RAM | Best Model | Why It Wins Here | Est. Decode Speed (`N=1`) | Est. Prefill (CPU) | Max Concurrency | Practical Context |
|---|---|---|---|---|---|---|
| **16 GB NUC** (CPU-only) | **`Dory 2.0 4B Q4_K_M` (`k=2`, 2.6 GiB)** | Only benchmarked leader that fits cleanly beside OS + DuckDB + Lockstock. (Add `Qwen3.5-9B Q4` ~6 GiB if basic Indic is needed.) | **~10-15 tok/s** | ~80-150 tok/s | **1-2 users** | **32K-64K** (`--parallel 1..2`) |
| **32 GB NUC** + NVMe SSD (CPU-only) | **`Unsloth Qwen4 UD-IQ2_S`** (`13.06 GiB` in RAM + `10.73 GiB` NVMe-mmap engram) | Sparse 3B active (~1.0 GB/tok) decodes fast on DDR5 CPU while keeping **94.4%** accuracy, Vision, and 4/4 Indic. Dense Muse Ora (`8.3 GB/tok`) crawls at ~6-8 tok/s on CPU. | **~22-35 tok/s** *(NVMe engram)* | ~40-90 tok/s *(8K sheet = ~1.5-3 min)* | **1-2 users** *(CPU prefill caps concurrency)* | **32K-64K** (`-c 65536 --parallel 1..2`) |
| **64 GB NUC** (~INR 85k-1.1L, CPU-only) | **`Unsloth Qwen4 UD-Q4_K_M`** (`22.04 + 10.73 = 32.77 GiB`, 100% RAM-resident!) | **Best zero-GPU NGO office box.** Entire 4-bit Qwen4 + 10.7 GiB engram + `mmproj` fits in 64 GB DDR5 RAM with **zero disk paging**, full **~97%** accuracy, Vision + Indic, and ~1.5 GB/tok MoE reads. | **~18-28 tok/s** *(~25-40 w/ MTP-2)* | ~40-90 tok/s | **1-2 active users** *(3-4 light chat users w/ queueing)* | **64K-131K** (`-c 131072 --parallel 2 --kv-unified`) |

**CPU-Only NUC Caveat (Prefill vs Decode):** While Qwen4 MoE decodes surprisingly fast on a 64 GB DDR5 NUC (18-28 tok/s, faster than reading speed!), **CPU prompt prefill** is 10x-20x slower than a GPU (~40-90 tok/s vs 1,000+ tok/s). A single 2K-token query feels snappy (~25s prefill), whereas 3 users simultaneously uploading 8K-token spreadsheets will queue for minutes. Keep CPU-only NUCs at **`--parallel 1` or `--parallel 2`**.

---

### Tier 3: 16 GB GPU Desktop (RTX 5060 Ti 16 GB GDDR7 @ 448 GB/s + 32-64 GB DDR5; ~INR 1.3L-1.8L)

*(Included as the bridge between CPU-only NUCs and a 5090 rig.)*

| Model | Warm VRAM (16 GB Spare) | Est. Speed (`N=1` / Batched) | Max Practical Concurrency | Practical Context | Verdict |
|---|---|---|---|---|---|
| **`Muse-Glimmer Ora 2.5bpw` + `mmproj-Q8_0`** | **11.86 GiB (+4.14 GiB free)** at `p=4, 131K`<br>**12.94 GiB (+3.06 GiB free)** at `p=8, 262K` | **~34-42 tok/s** (`N=1`, no drafter)<br>**~105-140 tok/s agg** (`N=4-6`)<br>*(~70-100+ `N=1` w/ DFlash-2)* | **4-6 simultaneous users** *(serves a 15-30 staff NGO office!)* | **131K-196K total** (`--parallel 4..6 --kv-unified`, 32K/slot) | **16 GB GPU Champion:** zero SSD engram, 4/4 dashboards, 4/4 Indic, 3/3 Vision, +3-4 GiB free for GLiNER + embeddings. |
| `Unsloth Qwen4 UD-IQ2_S` + NVMe engram | **14.95 GiB (+1.05 GiB free)** at `p=1, 64K` | **~55-85+ tok/s** (`N=1`, NVMe + MTP-2) | **1-2 users** *(VRAM tight for KV)* | **32K-64K** (`--parallel 1..2`) | Best single-user 16 GB option if you prioritize single-shot `34/36` SQL over multi-user concurrency. |
| `Unsloth Qwen4 UD-Q4_K_M` *(hybrid GPU+64 GB DDR5)* | ~14.5 GiB GPU (attn+KV+half experts) + ~20 GiB DDR5 RAM | **~22-35 tok/s** (`N=1`) | **1-2 users** | **64K-96K** | Full 4-bit Qwen4 quality on the same 5060 Ti rig if you have 64 GB system RAM. |

---

### Tier 4: RTX 5090 Rig (32 GB GDDR7 @ 1,792 GB/s + 64-128 GB DDR5)

At **1,792 GB/s** VRAM bandwidth (**6.56x faster than our DGX Spark GB10** and **4x faster than an RTX 5060 Ti**) and **32 GB VRAM**, the RTX 5090 removes every single compromise we hit on 16 GB cards and GB10:

| Configuration on RTX 5090 (32 GB VRAM + 64-128 GB RAM) | VRAM / Host RAM Used | Est. Decode Speed (`N=1` -> Batched) | Max Practical Concurrency | Practical Context (`q8_0` KV, `--kv-unified`) | Best Role |
|---|---|---|---|---|---|
| **Option A (Max Concurrency Hub): `Muse-Glimmer Ora 3.1bpw`** (`10.00 GiB`) or **`2.5bpw`** (`8.27 GiB`) + `mmproj-Q8_0` (`1.91 GiB`) + optional `DFlash-2` (`1.75 GiB`) | **13-16 GiB VRAM** (**16-19 GiB FREE** for KV + GLiNER + Silo + STT!) / <4 GiB RAM | **~115-165 tok/s** (`N=1`, no drafter)<br>**~250-350+ tok/s** (`N=1` w/ DFlash-2)<br>**~450-700+ tok/s agg** (`N=8-16`) | **8-16 simultaneous active users** *(easily serves 50-100+ NGO staff / multi-NGO cooperative!)* | **512K-1M total KV** (only ~3.6-7.2 GiB at 7 KB/tok -> **8 x 64K** or **16 x 32K** slots!) | **Best multi-NGO cooperative server:** huge concurrency, instant ~1s prefill on 8K sheets, 4/4 dashboards, zero disk streaming, room for full stack on 1 GPU. |
| **Option B (Zero-Compromise Qwen4): `Unsloth Qwen4 UD-Q4_K_M`** (`22.04 GiB` 100% in VRAM + `10.73 GiB` engram pinned in 64 GB DDR5 RAM) + `mmproj-BF16` (`0.84 GiB`) + MTP-2 | **~24-29 GiB VRAM** (incl. 128K-256K KV) + **~12 GiB DDR5 RAM** *(zero disk I/O!)* | **~180-260+ tok/s** (`N=1` w/ MTP-2)<br>**~500-800+ tok/s agg** (`N=4-8`) | **4-8 simultaneous active users** | **196K-262K total KV** (`--parallel 4..8 --kv-unified`, 32K-64K/slot) | **Highest single-shot accuracy (~97%)** with full 4-bit weights, 100% Vision & Indic, and zero 2-bit quant risk. |
| **Option C (Silo 2-Model Verified Hub): `Muse Ora 2.5bpw` (`12 GiB`) + `Dory 2.0 4B BF16 k=4` (`8.6 GiB`) side-by-side on ONE 5090!** | **~21 GiB VRAM total** (11 GiB still free for KV + GLiNER + embeddings!) | Muse: **~140-165 tok/s**<br>Dory `BF16 k=4`: **~85-105 tok/s** *(6.5x faster than GB10 - 0 timeouts!)* | **4-8 users** on Muse + concurrent Dory citation audits | Muse: **262K** (`p=4..8`)<br>Dory: **128K-256K** (`p=1..2`, full PDF auditing!) | **Ultimate sovereign trust stack on a single GPU:** Muse runs live dashboards/Indic/Vision while Dory `BF16 k=4` (2.8% SQL error, 0% hallucination) audits claims & digests 256K English PDFs overnight. |

*(For reference, our **DGX Spark 128 GB** at 273 GB/s sits between the 5060 Ti and 5090 on speed - `20-23 tok/s` single-user / `71-94 tok/s` batched on Muse, or `~60-90 tok/s` on RAM-cached Qwen4 - while beating the 5090 on raw RAM capacity so it can hold `Qwen4 Q8_0` `55.9 GiB` + Muse + Dory + GLiNER + Parakeet STT all simultaneously with 196K-512K+ context.)*

---

## 3. Deep-Dive: Concurrency, Speed, and Context Length Trade-Offs

### A. Why Concurrency Scales So Well on `Muse-Glimmer Ora 2.5bpw` (Measured on GB10)

Because dense decode at `N=1` is memory-bandwidth bound (reading `8.27 GiB` weights for 1 token), batching multiple users amortizes the exact same weight read across all active slots. Measured on GB10 (`mmproj-Q8_0`, DFlash-2 OFF, distinct per-user prompts):

| Concurrency (`N`) | Config | Per-User Decode | Aggregate Decode | Scaling | Avg Prefill (2.3K / 8.3K ctx) | Warm VRAM (16 GB Free) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `p=4, -c 131072` | **22.6 tok/s** | 22.6 tok/s | 1.00x | 2.5s / - | 11.86 GiB (+4.14 GiB) |
| 2 | `p=4, -c 131072` | **21.4 tok/s** | 42.9 tok/s | 1.90x | 4.9s / - | 11.86 GiB (+4.14 GiB) |
| **4** | `p=4, -c 131072` | **17.7 tok/s** | **71.0 tok/s** | **3.14x** | 8.7s / 24.3s | **11.86 GiB (+4.14 GiB)** |
| **6** | `p=8, -c 262144` | **14.7 tok/s** | **88.4 tok/s** | **3.91x** | 11.2s / - | ~12.4 GiB (+3.6 GiB) |
| 8 | `p=8, -c 262144` | 11.7 tok/s | **93.7 tok/s** | **4.15x** | 15.1s / **43.0s** | 12.94 GiB (+3.06 GiB) |

**Three operational rules from this curve:**
1. **Always turn on `--kv-unified` when `--parallel > 1`:** Without it, `llama-server` hard-slices `-c` evenly across slots and disables cross-slot prompt caching. With `--kv-unified`, all NGO users share the Lockstock system prompt + MCP tool schemas (~1.5K tokens) in KV cache and dynamically borrow unused context when one user loads a 40K-token report.
2. **Drafters (`DFlash-2` / `MTP-2`) shine at `N=1..2`, not `N=6..8`:** Speculative decoding multiplies single-user speed (`2x-3x`) when GPU compute is idle, but once 4-6 concurrent users already saturate compute via continuous batching, turning the drafter OFF saves `~1.8-2.6 GiB` VRAM and keeps multi-user throughput higher.
3. **Match `--parallel` to peak *simultaneous* clickers, not total headcount:** In a typical 25-person NGO office, at most 3-5 people are actively mid-generation at the exact same second. `--parallel 4` to `--parallel 6` on a 16 GB RTX 5060 Ti (or `--parallel 8` to `--parallel 12` on an RTX 5090) keeps every user above human reading speed (~15-40+ tok/s) with low prefill wait.

### B. Context Length Physics Across the Three Leaders

| Model | `q8_0` KV Cost per 64K Tokens | Native Max Context | Practical Multi-User Context Budget |
|---|---:|---:|---|
| **`Muse-Glimmer Ora 2.5bpw`** | **~0.45-0.55 GiB** (~7 KB/tok!) | 256K | **Best long-context density:** 131K (`p=4`) takes ~1 GiB; 262K (`p=8`) takes ~2 GiB; 512K fits easily on a 5090! |
| **`Unsloth Qwen4-35B-A3B`** | **~1.5-2.0 GiB** (~24-32 KB/tok) | 256K | 64K on 16 GB GPU (`UD-IQ2_S`); 196K-262K on 32 GB 5090 (`UD-Q4_K_M`) or 128 GB Spark (`-c 196608 --parallel 3`). |
| **`Dory 2.0 4B` (Looped)** | **~1.0-1.5 GiB** *(last-loop KV cache only!)* | **256K** | Exceptional long-context English PDF digestion (`64K-256K`) in tiny RAM because loops `1..k-1` discard intermediate KV states. |

---

## 4. Quick Decision Cheat Sheet

- **Raspberry Pi 5 (8-16 GB, ~$80-$120):** **`Dory 2.0 4B Q4_K_M` (`k=2`)** - offline English lookups / overnight batch only (`~3 tok/s`, `N=1`, `8K-32K` ctx).
- **ASUS NUC CPU-Only (32-64 GB DDR5, ~INR 85k-1.1L):** **`Unsloth Qwen4-35B-A3B`** (`UD-IQ2_S` on 32 GB + NVMe; **`UD-Q4_K_M`** 100% in RAM on 64 GB) - sparse 3B-active MoE gives `~20-35 tok/s` decode with zero GPU (`N=1-2`, `64K-131K` ctx).
- **16 GB GPU Office PC (RTX 5060 Ti 16 GB, ~INR 1.3L-1.8L):** **`Muse-Glimmer-1.5 Ora 2.5bpw` + `mmproj-Q8_0`** (`11.86 GiB` at `--parallel 4 -c 131072 --kv-unified`, `+4.14 GiB` free for GLiNER + embeddings, `N=4-6` concurrent users, 4/4 dashboards, 4/4 Indic, 3/3 Vision).
- **32 GB GPU Powerhouse (RTX 5090 Rig):** **`Muse-Glimmer Ora 3.1bpw` (`p=8..16`, `512K` ctx, `450-700+ tok/s` agg)** for maximum multi-NGO concurrency, **OR `Qwen4 UD-Q4_K_M` (`p=4..8`, `256K` ctx, `180-260 tok/s` single-user)** for zero-compromise 4-bit accuracy, **OR `Muse Ora 2.5bpw` + `Dory BF16 k=4` side-by-side** on the same 32 GB card for live 2-model verified intelligence.
