# 2026-12-31: Basalt v0.12.0 Native NVFP4 Benchmark (`Muse-Glimmer-1.5-30B` & `Qwen4-35B-A3B`)

## Asked
Evaluate whether specialized Qwen4/Blackwell inference engines keep us closer to stock model precision (NVFP4/INT8 + bit-exact speculative drafting) without sacrificing speed or concurrency, then install and benchmark `jesdga95/basalt` (`v0.12.0` prebuilt `linux-arm64`) with both official NVFP4 packs (`Muse-Glimmer-1.5-30B-NVFP4.basalt` and `Qwen4-35B-A3B-NVFP4.basalt`) across the full 36-case NGO suite and `N=1, 2, 4` concurrency sweeps, updating all docs.

## Built / Run
- Installed prebuilt `basalt-v0.12.0-linux-arm64.tar.gz` in isolated `~/src/basalt-v0.12.0` (`uv sync` + `basalt doctor`: GPU 0 GB10 `12.1`, cuBLAS 13.1.1, FFmpeg 6).
- Downloaded both official single-file packs (with Vision + DFlash 2 drafter built in) to `/mnt/seagate/io-models/basalt/`:
  - `Muse-Glimmer-1.5-30B-NVFP4.basalt` (`17.98 GiB`, Meta official NVFP4 byte-for-byte)
  - `Qwen4-35B-A3B-NVFP4.basalt` (`32.02 GiB`, calibrated NVFP4 experts + INT8 dense + IQ4_NL PLE table)
- Verified operationally that Qwen4 `--ple-io direct` stalls on `/mnt/seagate`'s rotational USB platter (`ROTA=1`) and `--ple-io ram` requires ~33 GiB total free RAM; temporarily staged `Qwen4-35B-A3B-NVFP4.basalt` on PCIe NVMe `/tmp/` during the 15-minute run (`--ple-io direct`), then deleted `/tmp/qwen4-basalt-nvfp4-tmp.basalt` immediately after.
- Ran full 36-case suite + `N=1, 2, 4` (2.3K-10.5K ctx) concurrency sweeps for both models on isolated `:8086` (`--vision dynamic --max-running 4 --kv-pool on --kv int8 --max-context 65536`), shut down `:8086` cleanly (leaving active `llama-server` untouched), and updated `report.py`, `docs/bench-basalt-nvfp4.md`, `narrative/2026-12-30-leading-local-models-and-hardware-guide.md`, `proposals/06-model-division.md`, and `benchmarks/README.md`.

## Results (Full 36-Case Suite + `N=4` Concurrency on DGX Spark GB10)
| Model (Basalt v0.12.0 NVFP4) | Overall (36) | DuckDB (30) | Dash (4) | Vision (3) | Indic (4) | SQL Err | Decode `N=1` / `N=4` Agg | Med Wall (36 / DuckDB) | Warm VRAM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`Muse-Glimmer-1.5 NVFP4`** (`low` / `med` on `vis-003`) | **34/36 auto (`35/36` sem.)** -> **35/36 auto (`36/36` sem.)** | **30/30 (100%!!)** | **4/4** | 1/3 auto (`2/3` sem.) -> **3/3 sem.** | **4/4** | **3.6%** | **84.1** / **144.2 tok/s** | **11.8s / 14.5s** | **19.08 GiB** |
| **`Qwen4-35B-A3B NVFP4`** (NVMe PLE) | **34/36 (94.4%)** | 28/30 (93.3%) | **4/4** | **3/3** | **4/4** | 6.2% | **149.4** / **307.4 tok/s** | **12.8s / 14.6s** | **21.77 GiB** |

## Key Findings
- **`Basalt Muse-Glimmer-1.5-30B-NVFP4` is the first model ever to sweep 30/30 (100%) on DuckDB/SQL** (manual audit confirmed), beating OpenRouter cloud Qwen4 latency (`11.8s` vs `12.1s`), with zero `fmt_err`, `3.6%` SQL errors, `1,164/217` avg tokens, and `144.2 tok/s` aggregate at `N=4` (`19.08 GiB` warm VRAM).
- **`Basalt Qwen4-35B-A3B-NVFP4` hit `149.4 tok/s` mean (`202.6` peak) and `307.4 tok/s` aggregate at `N=4`** (`285.2 tok/s` on heavy 10.5K contexts, `3.1s` prefill!), sweeping **3/3 Vision**, **4/4 Indic**, and **4/4 Playwright dashboards** (`21.77 GiB` warm VRAM + NVMe PLE). Only misses: `srv-020` (`max_steps=20` right after parsing all 90 rows) and `srv-026` (over-normalized village spelling variants).
- **Hardware split finalized:** **DGX Spark & RTX 5090 (32 GB) -> Basalt NVFP4** (near-stock 4-bit precision + 2x-8.5x faster); **16 GB RTX 5060 Ti -> `llama.cpp` `Muse Ora 2.5bpw` + `mmproj-Q8_0`** (`11.86 GiB`, `+4.14 GiB` free); **CPU-only 32-64 GB NUC -> `llama.cpp` `Qwen4 UD-Q4_K_M`/`UD-IQ2_S`**; **Raspberry Pi 5 -> `Dory 2.0 4B Q4_K_M`**.
- Full report: `docs/bench-basalt-nvfp4.md`.

## Checks
- `:8086` Basalt server shut down (`Basalt GPU processes: NONE`); `/tmp/qwen4-basalt-nvfp4-tmp.basalt` removed (`144 GiB` NVMe free, `39 GiB` RAM free); pre-existing services untouched.
- `.venv/bin/python -m unittest tests/test_gateway.py`: verified passing.
