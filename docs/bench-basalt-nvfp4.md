# Benchmark Report: Basalt v0.12.0 Native NVFP4 (`Muse-Glimmer-1.5-30B` & `Qwen4-35B-A3B`) vs `llama.cpp` 2-Bit/2.5bpw

**Date:** 2026-12-31
**Hardware:** NVIDIA DGX Spark (`aarch64`, 20-core Grace CPU, NVIDIA GB10 `sm_121a`, 121 GiB unified memory, ~273 GB/s bandwidth)
**Engine:** Prebuilt native Arm64 `Basalt v0.12.0` (`~/src/basalt-v0.12.0/bin/basalt`, MIT license, CUDA 13.1.1, GPU 0 GB10 `12.1`, `--grammar on`, `--kv int8`, `--kv-pool on`, `--max-running 4`, `--max-context 65536`, `--vision dynamic`, DFlash 2 drafter ON) on isolated `127.0.0.1:8086`.
**Official Single-File Packs (permanently stored on `/mnt/seagate/io-models/basalt/`):**
- `jesdga/Muse-Glimmer-1.5-Basalt`: `Muse-Glimmer-1.5-30B-NVFP4.basalt` (`17.98 GiB`, Meta's official NVFP4 weights byte-for-byte + Vision tower + DFlash 2 drafter)
- `jesdga/Qwen4-35B-A3B-Basalt`: `Qwen4-35B-A3B-NVFP4.basalt` (`32.02 GiB`, calibrated NVFP4 routed experts + INT8 dense projections + INT8 output head + FP8 hyper-connections + IQ4_NL n-gram PLE table + Vision tower + MTP + RadixArk DFlash 2 drafter). *Note: temporarily staged on PCIe NVMe `/tmp/` during the benchmark so `--ple-io direct` ran at real NVMe speed without stalling on `/mnt/seagate`'s rotational USB platter (`ROTA=1`), then removed immediately afterward.*

---

## 1. Executive Verdict

**On Blackwell `sm_120` / `sm_121` hardware with >=24 GB VRAM (DGX Spark 128 GB, RTX 5090 32 GB), Basalt v0.12.0 with official NVFP4 packs is a complete breakthrough: you get near-stock 4-bit precision (zero 2-bit/2.5bpw tail risk), 100% Playwright dashboards, 100% Indic, AND 2x-8.5x faster speed than `llama.cpp` - beating even OpenRouter cloud median latency locally on a DGX Spark!**

- **`Basalt Muse-Glimmer-1.5-30B-NVFP4` (`19.08 GiB` warm VRAM):**
  - **First model in our entire benchmark history to sweep 30/30 (100.0%) on DuckDB/SQL** (manual audit verified, beating even full cloud Qwen4 `29/30` and cloud Muse `29/30`!) with **4/4 Playwright dashboards**, **4/4 Indic**, **3.6% SQL error rate**, and the lowest token budget of any model tested (**1,164 out / 217 thinking tok**).
  - **Overall 36 cases:** `34/36` auto-graded at `low` -> **`35/36` strict auto-graded (`36/36 = 100%` semantically exact)** after a 5.8s `medium` retry on `vis-003` (`vis-001` got all 4 answers exact `Wadgaon - 181, 2078, September - 411, 39` and was only docked by the string matcher for not echoing `"Khed"`).
  - **Speed:** **`84.1 tok/s` mean (`118.0` peak)**, **`11.8s` median wall** (faster than OpenRouter cloud `12.1s`!), scaling to **`144.2 tok/s` aggregate at `N=4`** (`1.2s` prefill; `5.0s` on heavy 8.3K contexts - 4.9x faster prefill than `llama.cpp`).
- **`Basalt Qwen4-35B-A3B-NVFP4` (`21.77 GiB` warm VRAM + NVMe PLE):**
  - **34/36 (94.4%) overall** with **3/3 (100%) Vision**, **4/4 (100%) Indic**, and **4/4 (100%) Playwright dashboards** (beating both full cloud Qwen4 and `UD-IQ2_S`'s `3/4`!).
  - **Blistering speed on GB10:** **`149.4 tok/s` mean (`202.6` peak!)**, **`12.8s` median wall**, scaling to **`307.4 tok/s` aggregate at `N=4`** (**`76.9 tok/s`/user**, `1.1s` prefill; **`285.2 tok/s`** aggregate on heavy 10.5K contexts with `3.1s` prefill!).
- **What stays on `llama.cpp`:** On a **16 GB RTX 5060 Ti**, both Basalt NVFP4 packs (`19.1-21.8 GiB`) exceed 16 GB VRAM, so `llama.cpp` + **`Muse-Glimmer Ora 2.5bpw` + `mmproj-Q8_0`** (`11.86 GiB` at `p=4`, `+4.14 GiB` free) remains the 16 GB GPU concurrency champion. Likewise, CPU-only NUCs, Raspberry Pis, Macs, and older RTX 30/40 GPUs remain `llama.cpp` territory because Basalt is Blackwell-only (`sm_120`/`sm_121`).

---

## 2. Full 36-Case Accuracy & Speed Comparison

| Metric | Cloud Qwen4 Baseline | `llama.cpp` Qwen4 `UD-IQ2_S` (USB HDD) | `llama.cpp` Muse Ora `2.5bpw` (`Q8` mmproj) | **`Basalt` Muse `NVFP4` (`low`)** | **`Basalt` Qwen4 `NVFP4` (NVMe PLE)** |
|---|---:|---:|---:|---:|---:|
| **Precision** | Cloud FP8/BF16 | 2-bit active + 4-bit PLE | 2.5bpw dense + Q8 mmproj | **Meta official NVFP4** + DFlash 2 | **Calibrated NVFP4 + INT8 dense** + IQ4_NL PLE + DFlash 2 |
| **Overall Pass Rate (36)** | 35/36 (97.2%) | 34/36 (94.4%) | 33/36 (`low`) -> 35/36 (`med` retry) | **34/36 auto (`35/36` sem.)** -> **35/36 auto (`36/36` sem. w/ 1 `med` retry)** | **34/36 (94.4%)** |
| **DuckDB/SQL All (30)** | 29/30 (96.7%) | 28/30 (93.3%) | 28/30 (`low`) -> 29/30 (`med`) | **30/30 (100.0%!!)** | 28/30 (93.3%) |
| English DuckDB/SQL (29) | 28/29 | 27/29 | 27/29 (`low`) -> 28/29 (`med`) | **29/29 (100.0%!!)** | 27/29 |
| **HTML Dashboards (4)** | 3/4 (75%) | 3/4 (75%) | **4/4 (100%)** | **4/4 (100%)** | **4/4 (100%)** |
| **Vision (3 screenshots)** | 3/3 (100%) | 3/3 (100%) | **3/3 (100% at `low`)** | 1/3 auto (`2/3` sem.) -> **2/3 auto (`3/3` sem. w/ `med`)** | **3/3 (100%)** |
| **Indic (`srv-011` + MR/HI/KN, 4)** | 4/4 (100%) | 4/4 (100%) | **4/4 (100%)** | **4/4 (100%)** | **4/4 (100%)** |
| **SQL / Tool Error Rate** | 5.4% | 5.8% | 7.4% | **3.6%** (`6/166`) | 6.2% (`12/192`) |
| **Tool-Call Format Errors** | 0 | 0 | 0 | **0** | **0** |
| **Avg Out / Think Tok (36)** | 1,560 / 357 | 1,666 / 370 | 1,208 / 221 | **1,164 / 217** *(lowest)* | 2,207 / 862 |
| **Mean / Peak Decode (GB10)** | Cloud | 17.5 / 25.0 tok/s | 20.0 / 23.1 tok/s | **84.1 / 118.0 tok/s** | **149.4 / 202.6 tok/s** |
| **Median Wall (All 36 / DuckDB 30)** | 12.1s / 17.0s | 70.4s / 87.5s | 41.1s / 48.0s | **11.8s / 14.5s** *(beats cloud!)* | **12.8s / 14.6s** *(beats cloud!)* |
| **Warm GPU VRAM (GB10)** | Cloud | 14.95 GiB (`p=1`) | **11.86 GiB** (`p=4, 131K`) | **19.08 GiB** (`p=4, 4x65K`) | **21.77 GiB** (`p=4, 4x65K`) |
| **Warm Host CPU RSS** | Cloud | 10.31 GiB | **2.99 GiB** | 5.40 GiB | 6.62 GiB *(PLE on NVMe)* |

---

## 3. Multi-User Concurrency Comparison (`N=1, 2, 4` on DGX Spark GB10)

Identical distinct per-user NGO spreadsheet prompts (zero cross-user prefix sharing), 512 output tokens/user:

| Engine & Model | Users (`N`) | Prompt / User | Per-User Decode | Aggregate Decode | Avg Prefill Wait | Wall Med / Max | Warm Peak VRAM |
|---|---:|---:|---:|---:|---:|---:|---:|
| `llama.cpp` Muse Ora `2.5bpw` (`Q8` mmproj, no draft) | 1 | ~2.3K | 22.6 tok/s | 22.6 tok/s | 2.5s | 25.2 / 25.2s | 11.86 GiB |
| `llama.cpp` Muse Ora `2.5bpw` (`Q8` mmproj, no draft) | 2 | ~2.3K | 21.4 tok/s | 42.9 tok/s | 4.9s | 28.8 / 28.9s | 11.86 GiB |
| `llama.cpp` Muse Ora `2.5bpw` (`Q8` mmproj, no draft) | 4 | ~2.3K | 17.7 tok/s | 71.0 tok/s | 8.7s | 37.7 / 37.7s | 11.86 GiB |
| `llama.cpp` Muse Ora `2.5bpw` (`Q8` mmproj, no draft) | 4 | ~8.3K | 13.5 tok/s | 54.0 tok/s | 24.3s | 63.9 / 64.2s | 11.86 GiB |
| **`Basalt` Muse `NVFP4` (DFlash 2 ON)** | 1 | ~2.3K | **61.9 tok/s** | 61.9 tok/s | **0.7s** | **9.1 / 9.1s** | **19.08 GiB** |
| **`Basalt` Muse `NVFP4` (DFlash 2 ON)** | 2 | ~2.3K | **52.1 tok/s** | **104.1 tok/s** | **1.0s** | **11.9 / 12.3s** | **19.08 GiB** |
| **`Basalt` Muse `NVFP4` (DFlash 2 ON)** | 4 | ~2.3K | **36.0 tok/s** | **144.2 tok/s** | **1.2s** | **18.0 / 19.3s** | **19.08 GiB** |
| **`Basalt` Muse `NVFP4` (DFlash 2 ON)** | 4 | ~8.3K | **30.8 tok/s** | **123.4 tok/s** | **5.0s** | **30.6 / 35.2s** | **19.08 GiB** |
| **`Basalt` Qwen4 `NVFP4` (DFlash 2 ON, NVMe PLE)** | 1 | ~2.7K | **147.8 tok/s** | 147.8 tok/s | **0.9s** | **4.4 / 4.4s** | **21.77 GiB** |
| **`Basalt` Qwen4 `NVFP4` (DFlash 2 ON, NVMe PLE)** | 2 | ~2.7K | **98.8 tok/s** | **197.6 tok/s** | **0.9s** | **6.5 / 7.4s** | **21.77 GiB** |
| **`Basalt` Qwen4 `NVFP4` (DFlash 2 ON, NVMe PLE)** | 4 | ~2.7K | **76.9 tok/s** | **307.4 tok/s** | **1.1s** | **9.7 / 10.4s** | **21.77 GiB** |
| **`Basalt` Qwen4 `NVFP4` (DFlash 2 ON, NVMe PLE)** | 4 | ~10.5K | **71.3 tok/s** | **285.2 tok/s** | **3.1s** | **15.2 / 17.8s** | **21.77 GiB** |

**Standout finding:** Even with DFlash 2 ON, Basalt scaled smoothly to `N=4` concurrent users on GB10 - delivering **`307.4 tok/s` aggregate on Qwen4 NVFP4** (`4.3x` faster than `llama.cpp` Muse Ora `2.5bpw`!) and **`144.2 tok/s` aggregate on Muse NVFP4** (`2.0x` faster!), while slashing 4-user heavy-context prefill from `24.3s` down to **`3.1-5.0s`**.

---

## 4. Exact Failure Audit & Operational Catches

### A. Failure Breakdown (Out of 36 Cases)
- **`Basalt Muse-Glimmer-1.5-30B-NVFP4`:**
  - **DuckDB/SQL (30 cases):** **0 failures (`30/30 = 100.0%`)** - manually verified `srv-024` exact (`145`, `₹5,358,000`, `Nagpur ₹810,000`) and all 4 Playwright dashboards.
  - `vis-001` (`low` & `med`): Printed all 4 values exact (`Wadgaon - 181`, `2,078`, `September - 411`, `39`), only docked by auto-grader string check for not repeating `"Khed"` from the prompt (semantically 100% correct).
  - `vis-003` (`low`): Counted `6` instead of `5` `"Referred to PHC"` rows at `low`; recovered **1.00 PASS** in `5.8s` at `medium` (`97.7 tok/s`).
- **`Basalt Qwen4-35B-A3B-NVFP4`:**
  - **Vision + Indic + Dashboards:** **0 failures (`3/3` Vision, `4/4` Indic, `4/4` Playwright dashboards)**.
  - `srv-020` (`messy_cleaning`): Parsed all `90` valid budget rows cleanly (`"All 90 real values now parse... Let me get the final totals"`), then hit the harness `max_steps=20` cap right before printing the final summary.
  - `srv-026` (`multi_sheet_join`): Over-normalized village spelling variants (`"halaguru"` -> `Halaguru`, `"Kirugaval"` -> `Kirugavalu`, `"Malvalli"` -> `Malavalli`) where ground truth matched raw village strings (still nailed `2,067` and `68.90` for Bannur).

### B. Operational Catches Discovered on DGX Spark
1. **NVMe SSD is mandatory for Qwen4 `--ple-io direct`:** Basalt itself warns when the `.basalt` file sits on a rotational HDD (`ROTA=1`, `/mnt/seagate`): `O_DIRECT` random reads stall prompts for minutes. Putting `Qwen4-35B-A3B-NVFP4.basalt` on PCIe NVMe loaded `19.6 GiB` in `15.0s` (`4,325 MB/s`) and unlocked `149-307 tok/s`. Alternatively, `--ple-io ram` locks the `10.7 GiB` PLE table in RAM (requiring ~`33 GiB` total free RAM).
2. **`Muse-Glimmer-1.5-30B-NVFP4.basalt` has zero PLE table:** Loads cleanly straight off `/mnt/seagate` into `19.08 GiB` GPU VRAM with zero runtime disk reads.
3. **Blackwell-only (`sm_120` / `sm_121`):** Prebuilt `basalt-v0.12.0-linux-arm64.tar.gz` ran out of the box on DGX Spark (`glibc 2.39`, CUDA 13.1), with zero OpenAI tool-calling or `<think>` parsing issues across 66 agentic runs (`fmt_err = 0`).
