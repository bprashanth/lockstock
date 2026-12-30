# benchmarks: looking for weaknesses instead of re-running the same files

The loop: **explore -> check -> group -> dig in -> fix -> lock in**, then explore again.

1. **Explore.** Real test files (`corpus.py` indexes ../io and ../totalrecall, one per distinct layout) and synthetic
   workbooks (`gen.py`) that mix hard axes: layout, language, heading kind, name style, phone format, IDs, free
   text, distractors, size, linked sheets, names as headings. Each synthetic case knows its private values, the
   values that must stay visible and, for linked sheets, the join answer.
2. **Check, with no human** (`tier0.py`). One file the way a person uses it: the review page's starting choices
   (`ioservice.review_defaults`), share, then everything the model can get (io_read whole and per table, every table
   through io_execute, the catalog, a chat message coded by io's proxy).
   Failure kinds: `leak`, `planted_leak`, `overcoded`, `planted_coded`, `ident_coded`, `overhidden`, `join`, `sql`,
   `slow`, `crash`, `hard_visible`. "Shared" (a hidden value inside a shown cell, coded on purpose) is not a failure.
3. **Group.** `run_round.py` ranks axis values by how much more often their cases fail (lift) and appends every
   failure, with its axes, to `out/ledger.jsonl`.
4. **Dig in.** Generate the next round around the axes that fail (`gen.py --weights` or `--fix AXIS=VALUE`), and add
   new axes when a real file shows a layout the generator can't make.
5. **Fix at the root, then lock in** with a failing test in lockstock or io, and compare against a frozen copy of the
   committed code (`BENCH_GATEWAY=... IO_DESKTOP=...`).

Real chats: `tier2.py` plays Claude Desktop against the live gateway with DeepSeek (idli-remote), on a budgeted test
person per worker (`bench<N>`, $3 each; the gateway refuses requests past the budget). `run_chats.py` runs batches
and checks answers against pandas, steps, tool errors, time, and hidden values on the wire; `--followup` asks a
second question with the first answer's value typed back.

Other tools: `diff_matcher.py` (io's value matcher against the old regex, on corpus text), `name_rate.py` (how often
a name column is suggested for hiding).

```
.venv/bin/python benchmarks/corpus.py                                   # -> out/corpus.jsonl
cd benchmarks && ../.venv/bin/python gen.py g4 160 --seed 4 && cd ..     # -> out/cases/g4.jsonl
.venv/bin/python benchmarks/run_round.py r-corpus corpus --procs 4       # tier 0/1 on the corpus
.venv/bin/python benchmarks/run_round.py r-g4 benchmarks/out/cases/g4.jsonl  # tier 0/1 on synthetic cases
.venv/bin/python benchmarks/run_chats.py c benchmarks/out/chat-files.txt --n 50 --parallel 3 [--followup]
```

### Local Unredacted Models vs Redacted DeepSeek, Dory 2.0 4B & 2-Bit Qwen4 (`benchmarks/local_vs_redacted/`)

Resumable DuckDB + SQL benchmark over 30 curated real-server NGO cases (`srv-001`..`srv-030`, 29 English text-only excluding `srv-011` Marathi), plus a 6-case Vision + Indic (Marathi/Hindi/Kannada) supplement, graded deterministically with headless Chromium Playwright verification for published dashboards:

- `local_vs_redacted/curate_cases.py`: harvests server datasets read-only and builds verified ground truth (`benchmarks/out/local-vs-redacted/cases.jsonl`).
- `local_vs_redacted/runner.py`: isolated gateway (`:8879`) runner comparing 3 unredacted ~30B models (`qwen4-35b`, `muse-glimmer-1.5`, `inkling-2-mini`) vs redacted `deepseek-v4.1-1214` (report: [docs/bench-local-slm-vs-redacted-deepseek.md](../docs/bench-local-slm-vs-redacted-deepseek.md)).
- `local_vs_redacted/run_dory.py`: isolated gateway (`:8878`) runner against local OpenAI-compatible servers (`llama-server` `:8082`..`:8085`, `Basalt v0.12.0` `:8086`) for NVIDIA `Dory2.0-4B` ([docs/bench-dory2-4b-vs-qwen4-35b.md](../docs/bench-dory2-4b-vs-qwen4-35b.md)), Unsloth Dynamic 2-bit `Qwen4-35B-A3B` ([docs/bench-qwen4-2bit-ssd-engram.md](../docs/bench-qwen4-2bit-ssd-engram.md)), `Qwen4-35B-A3B-TableFree` (`Q3_K_XL`, [docs/bench-qwen4-tablefree-q3kxl.md](../docs/bench-qwen4-tablefree-q3kxl.md)), `Muse-Glimmer-1.5-30B-Ora` (`2.5bpw`, [docs/bench-muse-glimmer-ora-2.5bpw.md](../docs/bench-muse-glimmer-ora-2.5bpw.md)), and `Basalt v0.12.0` Native NVFP4 `Muse 1.5` & `Qwen4` ([docs/bench-basalt-nvfp4.md](../docs/bench-basalt-nvfp4.md)).
- `local_vs_redacted/run_vision_indic.py`: 6-case Vision (3 real NGO screenshots via `mmproj`) + Indic (Marathi/Hindi/Kannada) supplement benchmark.
- `local_vs_redacted/grader.py` & `report.py`: deterministic grading, Playwright dashboard rendering, and side-by-side markdown tables.

```
.venv/bin/python benchmarks/local_vs_redacted/curate_cases.py
.venv/bin/python benchmarks/local_vs_redacted/runner.py --parallel 4 --max-usd 15.0
.venv/bin/python benchmarks/local_vs_redacted/run_dory.py --label dory2-4b-bf16-k2 --slug nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16@k=2 --loop-count 2 --exclude srv-011
.venv/bin/python benchmarks/local_vs_redacted/run_vision_indic.py --label qwen4-35b-iq2-s --url http://127.0.0.1:8083/v1/chat/completions --model qwen4-iq2-s
.venv/bin/python benchmarks/local_vs_redacted/grader.py && .venv/bin/python benchmarks/local_vs_redacted/report.py
```

`out/` is not in Git (it holds copies of test files, raw checkpoints, and wire captures).
