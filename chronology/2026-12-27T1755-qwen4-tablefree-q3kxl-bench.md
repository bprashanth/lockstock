# 2026-12-27: `Qwen4-35B-A3B-TableFree` (`Q3_K_XL`) Full 36-Case Benchmark vs Baseline & `UD-IQ2_S`

## Asked
Benchmark `wolledotai/Qwen4-35B-A3B-TableFree-GGUF:Q3_K_XL` (with `mmproj-BF16.gguf`) on stock `llama.cpp` (`:8084`, no SSD engram offload, real MTP-2 enabled) across the full 36-case NGO suite and determine whether regressions from removing Qwen4's 41 GB per-layer token-embedding (PLE) table stay isolated to Indic/proper-noun cases or also degrade core English SQL, Vision, and HTML/JS dashboards.

## Built / Run
- Downloaded `wolle-one-checkpoint-Q3_K_XL.gguf` (`14.46 GiB`) and `mmproj-BF16.gguf` (`0.84 GiB`) to `/mnt/seagate/io-models/Qwen4-35B-A3B-TableFree-GGUF/`.
- Served on isolated `127.0.0.1:8084` via stock `~/src/llama.cpp-main` (`b13712`) with `--ctx-size 65536 --cache-type-k q8_0 --cache-type-v q8_0 --spec-type draft-mtp --spec-draft-n-max 2 --jinja --reasoning on --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.01 --presence-penalty 1.5`.
- Ran all 6 Vision+Indic cases (`run_vision_indic.py`, 51s total) and all 30 DuckDB/SQL cases (`run_dory.py --exclude ""`, 22m total, 0 timeouts, 0 format errors), then shut down `:8084` cleanly.
- Updated `benchmarks/local_vs_redacted/report.py` (`MODEL_ORDER`), `benchmarks/README.md`, `narrative/2026-12-24-local-slm-and-looped-4b-frontier.md`, and `proposals/06-model-division.md`.

## Results (Full 36-Case Suite)
| Model | Overall (36) | EN SQL (29) | Vision (3) | Indic (4) | Dash (4) | SQL Err | Decode tok/s | Med Wall (36) | Warm GPU VRAM | Warm Host RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline `qwen4-35b` | **35/36 (97.2%)** | **28/29** | **3/3** | **4/4** | **3/4** | **5.4%** | Cloud | 12.1s | Cloud | Cloud |
| Unsloth `UD-IQ2_S` | **34/36 (94.4%)** | **27/29** | **3/3** | **4/4** | **3/4** | **5.8%** | 17.5 *(HDD)* | 70.4s | **14.95 GiB** | 10.31 GiB |
| `TableFree Q3_K_XL` | **28/36 (77.8%)** | 25/29 | 2/3 | **1/4** | 2/4 | **15.5%** | **91.7** *(MTP-2)* | **16.0s** | **16.98 GiB** | 8.40 GiB |

## Key Findings
- **Verdict: Regressions are NOT isolated to Indic/proper nouns.** While removing the PLE table shattered Devanagari numerals `०-९` (`ind-001`, `ind-002`), garbled `₹` (`srv-011` dropped `9` in `₹9,65,881`; `srv-027` emitted subscript `₉`), and drifted `Wadgaon -> Vadgaon` (`vis-001`), **core English SQL and JS also degraded**: `srv-021` (comma regex bug), `srv-024` (missed `OFFSET 200`, burned 17.8K tokens), `srv-027` (broken JS syntax in Playwright, 18.6K tokens), `srv-029` (`const top` collision), **SQL error rate nearly tripled (`5.8% -> 15.5%`)**, and **output/thinking tokens doubled (`1,666/370 -> 2,885/729`)**.
- **VRAM exceeds 16 GB with Vision + 64K KV + MTP-2:** `16.98 GiB` warm peak (`+2.03 GiB` above `UD-IQ2_S`'s `14.95 GiB`).
- **Recommendation:** Stick with `UD-IQ2_S` (engram kept intact on NVMe SSD + real `--spec-type draft-mtp`) rather than TableFree + translator.
- Full report: `docs/bench-qwen4-tablefree-q3kxl.md`.

## Checks
- Temporary `llama-server` on `:8084` shut down cleanly (`pgrep -af "port 808[234]"` empty).
- `.venv/bin/python -m unittest tests/test_gateway.py`: 43/43 passing.
