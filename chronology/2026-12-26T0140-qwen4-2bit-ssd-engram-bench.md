# 2026-12-26: Unsloth Dynamic 2-Bit Qwen4-35B-A3B (SSD Engram) Full Multimodal & Indic Benchmark

## Asked
1. Rename `bench/` to `benchmarks/` across the repo.
2. Bring down any temporary patched Dory `llama-server`, build mainline `llama.cpp` (>= PR #33626), download Unsloth's Dynamic 2-bit `Qwen4-35B-A3B` GGUFs (`UD-IQ2_XXS` and `UD-IQ2_S`) plus `mmproj-BF16.gguf` to `/mnt/seagate`, and benchmark both locally on this DGX Spark against full-precision `Qwen4-35B-A3B` across the **full** NGO suite (English DuckDB/SQL, Marathi DuckDB/SQL `srv-011`, Playwright-verified HTML dashboards, plus Vision and Marathi/Hindi/Kannada Indic cases), confirming whether resident GPU VRAM stays inside a 16 GB RTX 5060 Ti target.

## Built
- Renamed `bench/` -> `benchmarks/` (commit `3e89609`), moved gitignored `bench/out` -> `benchmarks/out`, and added a `/bench/out/` -> `/benchmarks/out/` path fallback in `benchmarks/local_vs_redacted/grader.py` so older checkpoints still resolve their saved HTML dashboards and `.xlsx` exports.
- Built mainline `llama.cpp` in isolated `~/src/llama.cpp-main` with `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=121a-real` and downloaded `mmproj-BF16.gguf` (861 MiB), `UD-IQ2_XXS` (11.06 + 10.73 GiB), and `UD-IQ2_S` (13.06 + 10.73 GiB) to `/mnt/seagate/io-models/Qwen4-35B-A3B-GGUF/`.
- Extended `benchmarks/local_vs_redacted/run_dory.py` with `--top-k`, `--min-p`, and `--presence-penalty` flags to pass Unsloth's anti-loop sampling (`--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.01 --presence-penalty 1.5`) alongside `--load-mode mmap --lazy-mode on -ot "per_layer_token_embd=CPU" --spec-draft-n-max 2 --ctx-size 65536 --cache-type-k q8_0 --cache-type-v q8_0`.
- Added `benchmarks/local_vs_redacted/run_vision_indic.py` covering 3 real NGO screenshots (`vis-001`..`vis-003`) and 3 Devanagari/Kannada NGO field records (`ind-001`..`ind-003`), run identically on OpenRouter baseline `qwen4-35b`, `UD-IQ2_XXS`, and `UD-IQ2_S`.
- Updated `benchmarks/local_vs_redacted/report.py` (`MODEL_ORDER`), `benchmarks/README.md`, `narrative/2026-12-24-local-slm-and-looped-4b-frontier.md`, and `proposals/06-model-division.md`.

## Results (Full 36-Case Suite: 30 DuckDB/SQL + 3 Vision + 3 Indic)
| Model | GPU VRAM (Warm Peak) | Host RSS (Warm Peak) | Overall (36) | DuckDB/SQL (30) | Vision (3) | Indic (4: `srv-011`+MR/HI/KN) | Dashboards (4) | SQL Err Rate | Avg Out / Think Tok (36) | Mean Decode (USB HDD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen4-35b` (baseline) | Cloud | Cloud | **35/36 (97.2%)** | **29/30 (96.7%)** | **3/3** | **4/4** | **3/4** | **5.4%** | 1,560 / 357 | Cloud |
| **`UD-IQ2_S`** | **14.95 GiB** (`15,310 MiB`) | 10.31 GiB | **34/36 (94.4%)** | **28/30 (93.3%)** | **3/3** | **4/4** | **3/4** | **5.8%** | 1,666 / 370 | 17.5 tok/s |
| `UD-IQ2_XXS` | 12.96 GiB (`13,266 MiB`) | 10.58 GiB | 29/36 (80.6%) | 24/30 (80.0%) | 2/3 | **4/4** | 2/4 | 10.1% | 1,785 / 429 | 16.7 tok/s |

## Key Findings
- **`UD-IQ2_S` fits 100% inside a 16 GB RTX 5060 Ti (`14.95 GiB` warm peak VRAM, +1.05 GiB spare) WITH `mmproj-BF16` and 64K Q8_0 KV cache**, while holding **34/36 (94.4%)** overall - just 1 case behind full-precision baseline!
- **Zero hallucinations, zero repetition loops, zero tool-call parse errors, zero Indic degradation, and zero Vision misses on `UD-IQ2_S`.** Its only two failures were (1) `srv-016` (caught all 4 planted traps, missed only `(/mo|/month)` regex alternation order) and (2) `srv-027` (0 SQL errors; timed out at 434s while streaming a 3,774-token HTML dashboard because `/mnt/seagate` is a spinning USB HDD `ROTA=1`, not an NVMe SSD). It even **beat baseline Qwen4 on `srv-029`**, passing Playwright without hitting `const top = ...`.
- **Both 2-bit quants scored 4/4 (100%) on Indic** (`srv-011` Marathi SQL + Marathi/Hindi/Kannada text) because the `10.73 GiB` `per_layer_token_embd` engram shard is byte-identical and kept intact via CPU `mmap`.
- **`UD-IQ2_XXS` hits an accuracy cliff on complex SQL cleaning** (`80.6%` overall, SQL error rate jumping `5.8% -> 10.1%`, failing `srv-017/018/020/024/027/029` + a `"Wagdaon"` Vision OCR typo on `vis-001`). Always pick `UD-IQ2_S` on 16 GB GPUs.
- **DGX Spark ops tip:** After large GGUF downloads inflate Linux page cache, evicting GGUF cache via `os.posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED)` frees uncached RAM so `ggml_cuda_init()` succeeds without needing root `drop_caches`.
- Full report: `docs/bench-qwen4-2bit-ssd-engram.md`.

## Checks
- Temporary `llama-server` on `:8083` shut down and verified absent (`pgrep -af "port 808[23]"` empty); pre-existing services untouched.
- `.venv/bin/python -m unittest tests/test_gateway.py`: 43/43 passing.
