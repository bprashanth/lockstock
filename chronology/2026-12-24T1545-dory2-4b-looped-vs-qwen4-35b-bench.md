# 2026-12-24: NVIDIA Dory 2.0 4B (Looped) Local DGX Spark Benchmark vs Qwen4 35B-A3B

## Asked
Benchmark NVIDIA's new looped 4B language model (`NVIDIA-Nemotron-Labs-Dory2.0-4B`) locally on this DGX Spark (`aarch64` + GB10 `sm_121a`) against our saved `Qwen4 35B-A3B` NGO DuckDB/SQL benchmark results on the English, text-only task subset (testing `k=2` and `k=4` loops on BF16, plus 4-bit `Q4_K_M` for 8-16 GB laptops), keeping everything completely isolated from existing servers and storing weights on `/mnt/seagate`.

## Built
- Cloned and compiled patched `llama.cpp` (`ggml-org/llama.cpp#32766`, commit `c7a2009584dce855eb7dece379010e89f1ceb521`) in isolated `~/src/llama.cpp-dory` with `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=121a-real` (verified `CUDA0: NVIDIA GB10`, ~2,400 tok/s prefill, CUDA graphs active).
- Downloaded official `NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16.gguf` (7.7 GiB) and community `NVIDIA-Nemotron-Labs-Dory2.0-4B-Q4_K_M.gguf` (2.6 GiB) to `/mnt/seagate/io-models/NVIDIA-Nemotron-Labs-Dory2.0-4B-GGUF/`.
- Added `bench/local_vs_redacted/run_dory.py` driving an isolated local gateway on `:8878` (`mode=passthrough`, `mask=False`, identical DuckDB MCP tools & prompts) against temporary `llama-server` on `:8082` (`--ctx-size 65536 --parallel 1 --flash-attn on --no-context-shift --jinja --reasoning on --temp 1.0 --top-p 0.95`).
- Fixed two minor grader edge cases discovered during manual audit: Unicode narrow no-break space (`\u202f`) thousands separators in `extract_numbers()` (`srv-022`), and separating `TimeoutError` from `tool_format_error` in `classify_failures()`.

## Results (29 English Text-Only Cases; Excluded `srv-011` Marathi Devanagari)
| Model | Precision / Loops | Strict Pass | Acc on Completed | Dashboards | Median Latency | Decode tok/s | Avg Out / Think Tok | SQL Err Rate |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `qwen4-35b` (baseline) | 35B-A3B MoE | 28/29 (96.6%) | 28/29 (96.6%) | 3/4 | 18.8s | - | 1,804 / 395 | 5.5% |
| `deepseek-v4.1-1214` (redacted) | Frontier (redacted) | 24/29 (82.8%) | 24/29 (82.8%) | 3/4 | 18.8s | - | 3,154 / 960 | 3.4% |
| `dory2-4b-q4km-k2` | 4B Q4_K_M (2.6 GiB), k=2 | 23/29 (79.3%) | 23/23 (100.0%) | 2/4 | 86.2s | 48.5 | 5,446 / 4,070 | 15.5% |
| `dory2-4b-bf16-k2` | 4B BF16 (7.7 GiB), k=2 | 20/29 (69.0%) | 20/21 (95.2%) | 1/4 | 154.2s | 21.4 | 3,526 / 2,640 | 7.7% |
| `dory2-4b-bf16-k4` | 4B BF16 (7.7 GiB), k=4 | 19/29 (65.5%) | 19/19 (100.0%) | 0/4 | 240.4s | 13.7 | 2,545 / 1,967 | 2.8% |

## Key Findings
- **Zero hallucinations & zero tool-call parse failures across 87 runs:** Every Dory config swept `exact_agg` (6/6) and unredacted `pii_column_query` (7/7, beating redacted DeepSeek's 3/7). Across all 63 completed runs across the 3 configs, Dory scored **62/63 (98.4%)** strict pass.
- **`k=4` improved reasoning efficiency & SQL precision, but lost on GB10 wall clock:** Moving `k=2 -> k=4` on BF16 cut SQL errors from `7.7% -> 2.8%` (lowest of all 7 models), cut output tokens by 28% (`3,526 -> 2,545`), and fixed `srv-026` + `srv-018`. Because GB10 bandwidth capped BF16 `k=4` at 13.7 tok/s, 10 complex cases (including all 4 dashboards) hit the 420s timeout.
- **Q4_K_M quantization paradox:** 4-bit quantization doubled SQL errors (`7.7% -> 15.5%`, triggering 4 loop-breakers on irrigation cleaning) and increased tokens (`3,526 -> 5,446`), yet boosted net 420s pass rate to **23/29 (79.3%)** via 2.3x faster decode (48.5 tok/s) in just 2.6 GiB RAM - making it genuinely viable for offline 8-16 GB English NGO laptops, while `Qwen4 35B-A3B` remains decisively better on the DGX Spark.
- Full report: `docs/bench-dory2-4b-vs-qwen4-35b.md`.

## Checks
- Temporary `llama-server` on `:8082` shut down cleanly; pre-existing services (`8291`, `8293`, `8294`, `8899`) untouched.
- `.venv/bin/python -m unittest tests/test_gateway.py`: 43/43 passing.
