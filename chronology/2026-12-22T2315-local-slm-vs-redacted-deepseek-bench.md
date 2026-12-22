# 2026-12-22: Local ~30B Unredacted Models vs Remote Redacted DeepSeek over DuckDB + SQL

## Asked
Benchmark Lockstock's core deployment tradeoff on real server datasets and queries: is it better to run a self-hostable ~30B-class open-weights model with **full unredacted data** through IO's DuckDB + SQL tool loop, or remote `deepseek/deepseek-v4.1-flash-1214` behind Lockstock's redaction proxy (`review_defaults` + `ccproxy` + GLiNER) through the same DuckDB + SQL tool loop?

## Built
- Wired `mask=(who.get('mode', 'protect') == 'protect')` from `gateway/gateway.py` through `gateway/hosted_mcp.py` into `gateway/ioservice.py` (defaulting to `True`) so `mode='passthrough'` truly skips regex-masking on `io_read` and `io_execute` outputs while leaving `mode='protect'` unchanged.
- Built a reusable 4-phase resumable benchmark suite in `bench/local_vs_redacted/` (`curate_cases.py`, `runner.py`, `grader.py`, `report.py`) running against an isolated local gateway on `127.0.0.1:8879` with atomic per-case checkpoints under gitignored `bench/out/local-vs-redacted/`.
- Curated 30 deduplicated server-real cases (`srv-001` .. `srv-030`) across 23 distinct workbooks in 5 categories (`exact_agg`: 6, `pii_column_query`: 8, `messy_cleaning`: 7 including 4 on `irrigation_grant_impact_2026.xlsx`, `multi_sheet_join`: 5, `dashboard_export`: 4), with independently verified Python/pandas ground truth and headless Chromium Playwright verification for published minis.

## Results (120 runs, $0.3691 total OpenRouter spend)
| Model | Arm | Strict Pass | Mean Partial | Dashboards | Median Latency | Tool Error Rate | Cost (USD) | Wire Leaks |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `qwen/qwen4-35b-a3b` | Unredacted | 29/30 (96.7%) | 0.995 | 3/4 | 17.0s | 5.4% | $0.0382 | N/A |
| `meta/muse-glimmer-1.5` | Unredacted | 29/30 (96.7%) | 0.992 | 4/4 | 15.0s | 5.3% | $0.1841 | N/A |
| `thinkingmachines/inkling-2-mini` | Unredacted | 27/30 (90.0%) | 0.945 | 3/4 | 22.5s | 10.1% | $0.1017 | N/A |
| `deepseek/deepseek-v4.1-flash-1214` | Redacted | 25/30 (83.3%) | 0.890 | 3/4 | 18.9s | 3.3% | $0.0452 | 0 |

## Key Findings
- **Local unredacted wins decisively:** Both `qwen4-35b` (4-0 head-to-head vs DeepSeek) and `muse-glimmer-1.5` (5-1) beat redacted DeepSeek by +13.4 percentage points. With DuckDB + SQL handling computation, `qwen4-35b` matched DeepSeek at 18/18 (100%) on `exact_agg`, `messy_cleaning`, and `multi_sheet_join`, while sweeping `pii_column_query` 8/8 vs DeepSeek's 4/8.
- **Security discovery (`io_export` row-count oracle):** On `srv-010` and `srv-011`, redacted DeepSeek bypassed masked free-text columns by calling `io_export` (which queries unmasked data) with `WHERE` predicates and reading back the returned `rows` count. Closing this side-channel drops redacted DeepSeek to 2/8 on `pii_column_query` (23/30 overall).
- **Shared dashboard JS footgun (`srv-029`):** Three of four models (`qwen4-35b`, `inkling-2-mini`, `deepseek-v4.1-1214`) declared `const top = ...` at top-level `<script>` scope, colliding with Chromium's read-only `window.top` global. Wrapping or linting `<script>` in `io_publish` fixes this across all models.
- Full anonymized report: `docs/bench-local-slm-vs-redacted-deepseek.md`.

## Checks
- `.venv/bin/python -m unittest tests/test_gateway.py`: 43/43 passing.
- Redacted DeepSeek wire audit: 0 wire leaks across all 30 cases.
- Zero `model_asked != model` silent fallbacks across all 120 runs.
