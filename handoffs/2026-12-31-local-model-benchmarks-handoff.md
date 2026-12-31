# Handoff: Local Model Benchmarking on DGX Spark (`lockstock`)

**Date:** 2026-12-31
**Workspace:** `/home/beeps/src/github.com/bprashanth/lockstock`
**Hardware:** NVIDIA DGX Spark (`aarch64`, 20-core Grace CPU, NVIDIA GB10 `sm_121a`, 121 GiB unified memory, ~273 GB/s bandwidth, Ubuntu glibc 2.39, CUDA 13.1)

---

## 1. Where Everything Lives

- **Benchmark harness (tracked in Git):** `benchmarks/local_vs_redacted/`
  - `curate_cases.py` - builds verified ground truth from read-only `~/lockstock-data/` into gitignored `benchmarks/out/local-vs-redacted/cases.jsonl` (30 curated NGO DuckDB/SQL cases `srv-001`..`srv-030`, including Marathi Devanagari `srv-011` and 4 Playwright-verified HTML dashboards + `.xlsx` exports `srv-027`..`srv-030`).
  - `run_dory.py` - isolated Lockstock gateway (`:8878`, `mode=passthrough`, `mask=False`) runner for any local OpenAI-compatible server (`llama-server` or `Basalt`). Supports `--label`, `--slug`, `--llm-url`, `--model-alias`, `--temp`, `--top-p`, `--top-k`, `--min-p`, `--presence-penalty`, `--reasoning-effort`, `--only`, `--exclude`, `--force`.
  - `run_vision_indic.py` - 6-case Vision + Indic supplement (`vis-001`..`vis-003` real NGO screenshots + `ind-001` Marathi Devanagari `०-९`, `ind-002` Hindi Devanagari `०-९`, `ind-003` Kannada). Supports `--reasoning-effort` and `--only`.
  - `grader.py` - deterministic grading with headless Chromium Playwright verification for dashboards (includes `/bench/out/` -> `/benchmarks/out/` fallback for older checkpoints). Writes `benchmarks/out/local-vs-redacted/grades.jsonl` and `summary.json`.
  - `report.py` - renders side-by-side markdown scorecards (`MODEL_ORDER` controls columns).
- **Checkpoints & logs (gitignored):** `benchmarks/out/local-vs-redacted/` (`checkpoints/<label>/`, `vision_indic/<label>/`, `*-server.log`).
- **Installed local engines (outside repo, isolated):**
  - `~/src/llama.cpp-main/build/bin/llama-server` - mainline `llama.cpp` (`b13712` / `1.2.0-dev`, built with `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=121a-real`, native Qwen4, Muse-Glimmer-1.5, `--spec-type draft-mtp`, `--reasoning-effort`).
  - `~/src/llama.cpp-dory/build/bin/llama-server` - patched PR #32766 fork for NVIDIA Dory 2.0 4B (`--loop-count`).
  - `~/src/basalt-v0.12.0/bin/basalt` - prebuilt `basalt-v0.12.0-linux-arm64` (native GB10 `sm_121`, NVFP4 + DFlash 2 + dynamic Vision + elastic INT8 KV + OpenAI/Anthropic API).
- **Model weights (ALWAYS store large files on `/mnt/seagate/io-models/`, 2.9 TB free):**
  - `/mnt/seagate/io-models/NVIDIA-Nemotron-Labs-Dory2.0-4B-GGUF/` (`BF16` 7.7 GiB, `Q4_K_M` 2.6 GiB)
  - `/mnt/seagate/io-models/Qwen4-35B-A3B-GGUF/` (`UD-IQ2_XXS`, `UD-IQ2_S`, `mmproj-BF16.gguf`)
  - `/mnt/seagate/io-models/Qwen4-35B-A3B-TableFree-GGUF/` (`Q3_K_XL` 14.5 GiB, `mmproj-BF16.gguf`)
  - `/mnt/seagate/io-models/Muse-Glimmer-1.5-30B-Ora-GGUF/` (`2.5bpw` v2 8.3 GiB, `mmproj-BF16` 3.6 GiB, `mmproj-Q8_0` 1.9 GiB)
  - `/mnt/seagate/io-models/basalt/` (`Muse-Glimmer-1.5-30B-NVFP4.basalt` 18.0 GiB, `Qwen4-35B-A3B-NVFP4.basalt` 32.0 GiB)

---

## 2. Current Leaderboard (389+ Graded Runs Across 36 NGO Cases)

| Model & Engine | Overall (36) | DuckDB (30) | Dash (4) | Vision (3) | Indic (4) | SQL Err | GB10 Decode (`N=1` / `N=4` agg) | Med Wall (36 / DuckDB) | Warm VRAM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`Basalt` Muse 1.5 `NVFP4`** (`low` / `med` on `vis-003`) | **34/36 auto (`35/36` sem.)** -> **35/36 (`36/36` sem.)** | **30/30 (100%!!)** | **4/4** | 1/3 auto (`2/3` sem.) -> **3/3 sem.** | **4/4** | **3.6%** | **84.1** / **144.2 tok/s** | **11.8s / 14.5s** | **19.08 GiB** (`p=4`) |
| **`Basalt` Qwen4 `NVFP4`** (NVMe PLE) | **34/36 (94.4%)** | 28/30 (93.3%) | **4/4** | **3/3** | **4/4** | 6.2% | **149.4** / **307.4 tok/s** | **12.8s / 14.6s** | **21.77 GiB** (`p=4`) |
| Cloud `qwen4-35b` (OpenRouter baseline) | 35/36 (97.2%) | 29/30 (96.7%) | 3/4 | 3/3 | 4/4 | 5.4% | Cloud | 12.1s / 17.0s | Cloud |
| **`llama.cpp` Muse Ora `2.5bpw` + `mmproj-Q8_0`** | 33/36 (`low`) -> **35/36** (`med`) | 28/30 -> 29/30 | **4/4** | **3/3** (`low`, Q8) | **4/4** | 7.4% | 22.6 / 71.0 (`p=4`) / 93.7 (`p=8`) | 41.1s / 48.0s | **11.86 GiB** (`p=4`) |
| **`llama.cpp` Qwen4 `UD-IQ2_S`** (USB HDD engram) | **34/36 (94.4%)** | 28/30 (93.3%) | 3/4 | **3/3** | **4/4** | 5.8% | 17.5 tok/s *(HDD)* | 70.4s / 87.5s | 14.95 GiB (`p=1`) |
| `llama.cpp` Qwen4 `UD-IQ2_XXS` (USB HDD engram) | 29/36 (80.6%) | 24/30 (80.0%) | 2/4 | 2/3 | 4/4 | 10.1% | 16.7 tok/s *(HDD)* | 74.7s / 92.4s | 12.96 GiB (`p=1`) |
| `llama.cpp` Qwen4 `TableFree Q3_K_XL` (MTP-2) | 28/36 (77.8%) | 25/30 (83.3%) | 2/4 | 2/3 | **1/4** | 15.5% | 91.7 tok/s | 16.0s / 25.1s | 16.98 GiB (`p=1`) |
| `llama.cpp` `Dory 2.0 4B Q4_K_M` (`k=2`, EN only) | 23/29 (79.3% EN) | 23/29 (100% done) | 2/4 | N/A | N/A | 15.5% | 48.5 tok/s | - / 86.2s | ~3.4 GiB |
| `llama.cpp` `Dory 2.0 4B BF16` (`k=4`, EN only) | 19/29 (65.5% EN) | 19/29 (100% done) | 0/4 | N/A | N/A | **2.8%** | 13.7 tok/s | - / 240.4s | ~8.6 GiB |
| Cloud `deepseek-v4.1-1214` (redacted `ccproxy`) | - | 25/30 (83.3%, 0 leaks) | 3/4 | - | - | 3.3% | Cloud | - / 18.9s | Cloud |

**Published reports & narrative:**
- `docs/bench-local-slm-vs-redacted-deepseek.md`
- `docs/bench-dory2-4b-vs-qwen4-35b.md`
- `docs/bench-qwen4-2bit-ssd-engram.md`
- `docs/bench-qwen4-tablefree-q3kxl.md`
- `docs/bench-muse-glimmer-ora-2.5bpw.md`
- `docs/bench-basalt-nvfp4.md`
- `narrative/2026-12-24-local-slm-and-looped-4b-frontier.md`
- `narrative/2026-12-30-leading-local-models-and-hardware-guide.md`
- `proposals/06-model-division.md`

---

## 3. Hard Operational Rules & DGX Spark Gotchas

1. **NEVER touch pre-existing host services:**
   - Check `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv` and `ss -tlnp` before starting anything.
   - Active host services include GLiNER (`:8899`), Silo Docker llama-servers (`:8291`, `:8293`, `:8294`), `silo-voice`, `:8871`, `:8080`, and any user-managed `llama-server` (currently running at ~12 GiB VRAM).
   - Always use isolated ports (e.g., `:8085`/`:8086` for LLM, `:8878` for benchmark gateway) and **shut down your temporary server** (including child `basalt` engine PIDs!) when finished.
2. **Evict GGUF / `.basalt` page cache before launching on DGX Spark:**
   - On GB10 unified memory, downloading 15-35 GB of weights swells Linux page cache and drops uncached `free` RAM, causing `ggml_cuda_init()` / CUDA allocation failures even when `available` RAM looks high.
   - Always evict without needing root:
     ```python
     import os
     fd = os.open(path, os.O_RDONLY)
     try: os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
     finally: os.close(fd)
     ```
3. **`/mnt/seagate` is a rotational USB HDD (`sda`, `ROTA=1`, exFAT), NOT an NVMe SSD:**
   - Store all permanent model downloads under `/mnt/seagate/io-models/`.
   - Models loaded 100% into VRAM (`Muse Ora 2.5bpw`, `Muse NVFP4`, `Dory 2.0`, `TableFree`) load cleanly off `/mnt/seagate` with zero runtime disk seeks.
   - Models that stream an N-gram/PLE table off disk (`Qwen4` `mmap` or Basalt `--ple-io direct`) **stall on `/mnt/seagate`** (Basalt `O_DIRECT` will hang for minutes on `ROTA=1`). For true NVMe speed on disk-streamed models, temporarily copy to `/tmp/` (`/dev/nvme0n1p2`, ~144 GiB free), run the benchmark, and `rm -f` immediately after.
4. **CUDA compat library path:**
   - Prepend `/usr/local/cuda-13/compat` (and `~/src/llama.cpp-main/build/bin` for `llama-server`) to `LD_LIBRARY_PATH` when launching native binaries.
5. **Running a new model end-to-end:**
   ```bash
   # 1. Vision + Indic (6 cases)
   .venv/bin/python benchmarks/local_vs_redacted/run_vision_indic.py \
     --label <label> --url http://127.0.0.1:8086/v1/chat/completions --model <alias> \
     --temp 1.0 --top-p 0.95 --top-k 64 --reasoning-effort low

   # 2. Full 30-case DuckDB/SQL suite (use --exclude srv-011 for English-only models)
   .venv/bin/python benchmarks/local_vs_redacted/run_dory.py \
     --label <label> --slug "<repo>:<quant>" \
     --llm-url http://127.0.0.1:8086/v1/chat/completions --model-alias <alias> \
     --temp 1.0 --top-p 0.95 --top-k 64 --reasoning-effort low --exclude ""

   # 3. Grade (Playwright dashboard checks) + render tables
   .venv/bin/python benchmarks/local_vs_redacted/grader.py
   .venv/bin/python benchmarks/local_vs_redacted/report.py
   ```
   - Also run the standard `N=1, 2, 4` concurrency sweep (distinct 2.3K-token and 8.3K-token NGO MIS prompts, 512 output tokens/user) to measure per-user decode, aggregate decode, prefill wait, and warm peak VRAM via `nvidia-smi` + `/proc/<pid>/status`.

---

## 4. High-Value Next Benchmarks

1. **`NVIDIA Hyperflare` (`sm_121` Rust/Helios + Ignition NVFP4)** vs **`Basalt v0.12.0` NVFP4** on DGX Spark for `Qwen4-35B-A3B`.
2. **`Basalt` `Qwen4-35B-A3B` STQ 16 GB packs** (`florian862-art/Qwen4-35B-A3B-STQ-Basalt`) vs **`llama.cpp` `Muse Ora 2.5bpw` + `mmproj-Q8_0`** (`11.86 GiB`) to see if Basalt can also beat `llama.cpp` on 16 GB RTX 5060 Ti cards.
3. **`llama.cpp` `Muse Ora 2.5bpw` + `mmproj-Q8_0` + `DFlash-2` drafter (`1.75 GiB`)** on 16 GB GPU budget (`~13.8 GiB` warm VRAM) to measure `N=1` speedup vs `N=4` batching.
4. **Workflow B ("NGO Drive + Public Website -> Brainstorm X") open-ended eval:** Test `Basalt Muse NVFP4` vs `Basalt Qwen4 NVFP4` vs `Qwen3.5-9B` vs `Ora 2.5bpw` on unverified long-context PDF synthesis & Evidence Cards where 2-bit/2.5bpw errors are not caught by DuckDB.

---

## 5. Documentation & Git Hygiene Checklist

- Write a focused report in `docs/bench-<name>.md` and a chronology note in `chronology/YYYY-MM-DDTHHMM-<name>.md`.
- Update `narrative/2026-12-30-leading-local-models-and-hardware-guide.md`, `proposals/06-model-division.md`, `benchmarks/README.md`, and `MODEL_ORDER` in `benchmarks/local_vs_redacted/report.py`.
- Use **ASCII punctuation only** (`-`, `:`, `->`, `<-`; no Unicode em-dashes/en-dashes/middle-dots/arrows) and keep tracked docs strictly anonymized (zero real beneficiary names, phones, or raw spreadsheets).
- Verify `.venv/bin/python -m unittest tests/test_gateway.py` (43/43 OK), confirm zero large files (`*.gguf`, `*.basalt`, `benchmarks/out/`) are staged, and run `declaude` (strips AI commit trailers) before pushing.
