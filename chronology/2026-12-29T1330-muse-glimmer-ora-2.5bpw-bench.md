# 2026-12-29: `Muse-Glimmer-1.5-30B-Ora` (`2.5bpw` v2) Full 36-Case Benchmark vs Qwen4 `UD-IQ2_S`

## Asked
Benchmark `oracomputing/Muse-Glimmer-1.5-30B-Ora-GGUF:2.5bpw` (8.88 GB v2) + Unsloth's `mmproj-Muse-Glimmer-1.5-30B-BF16.gguf` (3.9 GB) on stock `llama.cpp` (`:8085`, `-ngl 999 -fa on -c 65536 -ctk q8_0 -ctv q8_0 --temp 1.0 --top-p 0.95 --top-k 64 --jinja`, skipping DFlash-2) at `--reasoning-effort low` across the full 36-case NGO suite (retrying only failed cases at `medium`), verifying whether ~2.5+ GiB VRAM remains free on a 16 GB RTX 5060 Ti.

## Built / Run
- Downloaded `Muse-Glimmer-1.5-30B-Ora-2.5bpw.gguf` (`8.27 GiB`) and `mmproj-Muse-Glimmer-1.5-30B-BF16.gguf` (`3.59 GiB`) to `/mnt/seagate/io-models/Muse-Glimmer-1.5-30B-Ora-GGUF/`.
- Added `--reasoning-effort` CLI support to `benchmarks/local_vs_redacted/run_dory.py` and `benchmarks/local_vs_redacted/run_vision_indic.py` (plus `--only` to `run_vision_indic.py`) so failed cases could be retried cleanly at `medium` without restarting `llama-server`.
- Served on isolated `127.0.0.1:8085` (leaving active `:8083` `qwen4-35b-a3b` server untouched), ran all 36 cases at `low`, retried the 3 failures (`vis-002`, `srv-018`, `srv-024`) at `medium`, captured cold/warm VRAM + RSS, and shut down `:8085` cleanly.
- Updated `benchmarks/local_vs_redacted/report.py`, `benchmarks/README.md`, `narrative/2026-12-24-local-slm-and-looped-4b-frontier.md`, and `proposals/06-model-division.md`.

## Results (Full 36-Case Suite)
| Model | Overall (36) | DuckDB (30) | Vision (3) | Indic (4) | Dash (4) | Avg Out / Think (36) | Decode tok/s | Med Wall (36) | Warm GPU VRAM | Free on 16 GB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen4 Baseline | 35/36 (97.2%) | 29/30 | 3/3 | 4/4 | 3/4 | 1,560 / 357 | Cloud | 12.1s | Cloud | - |
| Qwen4 `UD-IQ2_S` | 34/36 (94.4%) | 28/30 | 3/3 | 4/4 | 3/4 | 1,666 / 370 | 17.5 *(HDD)* | 70.4s | 14.95 GiB | +1.05 GiB |
| **Ora `2.5bpw` (`low`)** | **33/36 (91.7%)** | **28/30** | 2/3 | **4/4** | **4/4** | **1,208 / 221** | **20.0** | **41.1s** | **12.95 GiB** | **+3.05 GiB** |
| **Ora `2.5bpw` (`low`+`med` retry)** | **35/36 manual** *(36/36 auto)* | **29/30** *(30/30 auto)* | **3/3** | **4/4** | **4/4** | 1,367 / 335 | 20.0 | 43.2s | **12.95 GiB** | **+3.05 GiB** |

## Key Findings
- **Confirmed `+3.05 GiB` (`3,119 MiB`) free VRAM on a 16 GB RTX 5060 Ti** (`12.50 GiB` cold / `12.95 GiB` warm peak with `mmproj-BF16` + 65K `q8_0` KV cache) and **zero SSD engram table** (`RssFile = 54 MiB`), leaving room to co-host GLiNER + embeddings or `--parallel 2` or DFlash-2.
- **Only local model to sweep 4/4 Playwright-verified HTML dashboards** and **4/4 Indic** (Marathi SQL + Marathi/Hindi/Kannada Devanagari `०-९`), with the lowest average token budget of any model tested (`1,208` out / `221` thinking at `low`) and zero timeouts or tool-format errors.
- **Medium retry recovered all 3 `low` failures cleanly on auto-grader** (`vis-002` exact `39625`, `srv-018` all 4 block gains exact to the paisa; `srv-024` nailed `Nagpur = 810,000` though manual inspection noted 2/145 names dropped in its manual 220-row cross-file join).
- **New 16 GB GPU champion** alongside Qwen4 `UD-IQ2_S`; `3.1bpw` is optional unless paired with `mmproj-Q8_0` (`1.91 GiB`) to preserve the 3 GiB co-hosting margin.
- **Follow-up (`mmproj-Q8_0` + `--parallel 4` / `--parallel 8`, DFlash-2 OFF):** Swapping `mmproj-BF16` (`3.59 GiB`) -> `mmproj-Q8_0` (`1.91 GiB`) passed **3/3 (100%) Vision on the first try at `low`** (`~23.1 tok/s`) and dropped warm peak VRAM at `--parallel 4 -c 131072` (4x32K slots) to **`11.86 GiB` (`+4.14 GiB` free on 16 GB GPU)** while scaling aggregate decode **3.14x** (`22.6 -> 71.0 tok/s`, `17.7 tok/s`/user). Scaling to `--parallel 8 -c 262144` used only **`12.94 GiB` VRAM (`+3.06 GiB` free)** and hit **`88.4 tok/s`** at `N=6` (`14.7 tok/s`/user) before saturating at **`93.7 tok/s`** at `N=8` (`43s` heavy-prefill wait). Production sweet spot: **`--parallel 6 -c 196608 --kv-unified`** (or `--parallel 4` for heavy spreadsheets).
- Full report: `docs/bench-muse-glimmer-ora-2.5bpw.md`.

## Checks
- Temporary `llama-server` on `:8085` shut down cleanly; active `:8083` `qwen4-35b-a3b` and other host services untouched.
- `.venv/bin/python -m unittest tests/test_gateway.py`: 43/43 passing.
