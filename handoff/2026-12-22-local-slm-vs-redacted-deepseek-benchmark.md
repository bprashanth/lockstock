# Handoff: Local-Hostable ~30B Models (Unredacted) vs Remote DeepSeek (Redacted) over DuckDB + SQL

**Date:** 2026-12-22
**Goal:** Benchmark whether a self-hostable ~30B-class open-weights model given **full unredacted data** through IO's DuckDB + SQL tool loop outperforms a frontier remote model (`deepseek/deepseek-v4.1-flash-1214`) given **redacted data** through the same DuckDB + SQL tool loop, evaluated on real queries and real consented/simulated datasets collected on this server.

---

## 1. Current System State (2026-12-22)

- **Repo & Tests:** Standalone `lib/` (no runtime dependency on `../io`). `.venv/bin/python -m unittest tests/test_gateway.py` -> **43/43 passing**.
- **Public Gateway (`127.0.0.1:8871`):** **STOPPED** intentionally after the Dec 11 demo. Do **not** restart publicly on `:8871`. Run the benchmark against an **isolated local gateway instance** on a dedicated localhost port (e.g., `127.0.0.1:8879`) with isolated `LOCKSTOCK_DATA` and `LOCKSTOCK_CONFIG` directories so production user data under `~/lockstock-data/` is strictly read-only.
- **GLiNER PII Scanner (`127.0.0.1:8899/scan`):** **UP** and serving. Point the benchmark gateway at `IDLI_SCANNER=http://127.0.0.1:8899/scan` for realistic redaction behavior in the DeepSeek arm.
- **OpenRouter Key:** `~/.config/idlisseus/openrouter.json` (`{"api_key": "..."}`).
- **Gateway Modes Already Built:**
  - `mode='protect'` (default): full `ccproxy` PII masking/unmasking, `CODES_NOTE`, `SPELLING_NOTE`, `WITHHELD_TOOLS`, `drop_unsigned_thinking`, and wire capture (`ccproxy-wire/*.json`) for leak checks.
  - `mode='passthrough'` (added in commit `3da6eea`, `gateway/gateway.py`): bypasses `ccproxy`, PII masking, `WITHHELD_TOOLS`, and `CODES_NOTE` completely, forwarding requests straight to upstream while preserving IO key auth and usage logging.
- **Two Gateway Gotchas to Handle in Benchmark Setup:**
  1. `gateway/gateway.py` checks `ALLOWED_MODELS` (`LOCKSTOCK_MODELS` env var JSON list) and silently rewrites unknown model IDs to `MODELS[0]['id']`. Always pass all 4 target model IDs via `LOCKSTOCK_MODELS` when launching the isolated benchmark gateway.
  2. `Usage.spent_usd()` prices models not in `PRICES` at a conservative `$15/$75` per 1M tokens. Set a high internal gateway key budget (e.g., `budget_usd=500.0`) on the isolated bench gateway and enforce your real USD spend cap directly from OpenRouter's returned `usage.cost` field.

---

## 2. Target Models (Verified on OpenRouter `/api/v1/messages` on 2026-12-22)

All 4 models were smoke-tested directly on `https://openrouter.ai/api/v1/messages` with Anthropic-format `tools` and all 4 returned valid `thinking` + `tool_use` blocks:

| Arm | Model Slug | OpenRouter URL | Context | List Price (in / out per 1M) | Redaction Arm |
|---|---|---|---|---|---|
| Local-hostable 1 | `qwen/qwen4-35b-a3b` | https://openrouter.ai/qwen/qwen4-35b-a3b | 1M | $0.02 / $0.15 | **Unredacted** (full data + DuckDB/SQL) |
| Local-hostable 2 | `thinkingmachines/inkling-2-mini` | https://openrouter.ai/thinkingmachines/inkling-2-mini | 1M | $0.02475 / $0.099 | **Unredacted** (full data + DuckDB/SQL) |
| Local-hostable 3 | `meta/muse-glimmer-1.5` | https://openrouter.ai/meta/muse-glimmer-1.5 | 1M | $0.30 / $1.20 | **Unredacted** (full data + DuckDB/SQL) |
| Remote frontier | `deepseek/deepseek-v4.1-flash-1214` | https://openrouter.ai/deepseek/deepseek-v4.1-flash-1214 | 1M | $0.15 / $0.60 (peak $0.30 / $1.20) | **Redacted** (`review_defaults` + `ccproxy` + DuckDB/SQL) |

**API notes verified in smoke testing:**
- Every model emits unsigned `thinking` blocks before `tool_use`. Always use `max_tokens >= 16384` (or `32768` for dashboard/publish tasks): `qwen/qwen4-35b-a3b` returns HTTP 502 (`Incomplete Qwen4 tool call: the output ended inside a <tool_call> block`) if `max_tokens` is too small.
- Strip unsigned `thinking` blocks from prior assistant messages before sending the next turn in `passthrough` mode (`gateway.py` only strips them in `protect` mode).
- OpenRouter includes exact `usage.cost` (USD) and `usage.output_tokens_details.thinking_tokens` in `/api/v1/messages` responses.

---

## 3. Where Datasets and Real Queries Live on This Server (Outside Git)

Never copy live workspaces, user names, raw spreadsheets, or wire logs into tracked Git paths. Read them strictly read-only from disk and keep benchmark artifacts under `bench/out/` (gitignored):

- **Server user workspaces (read-only):** `~/lockstock-data/<workspace>/workspace/`
  - Currently holds **23 non-bench workspaces with datasets** (83 dataset dirs, 55 unique filenames), **20 workspaces with `web_chats/*.json`** (26 web chat threads), and **34 workspaces with `ccproxy-wire/*.json`** (1,325 wire captures containing real multi-turn user prompts and tool calls).
  - Owner and synthetic test workspaces include the owner's primary Desktop/Web workspaces plus `e2e`, `fieldtest`, `tester1`, `tester2`.
  - Uploaded raw workbooks live under `~/lockstock-data/<workspace>/workspace/datasets/<ds_id>/raw/` alongside `meta.json` (original filename and consent/column choices).
  - Real user queries live in:
    - Web UI chats: `~/lockstock-data/<workspace>/workspace/web_chats/*.json` (`messages` array with `role: "user"`).
    - Desktop wire captures: `~/lockstock-data/<workspace>/workspace/ccproxy-wire/*.json` (`messages` array with `role: "user"`, ignoring `tool_result` blocks and title-generation prompts).
- **Synthetic NGO experiment workbook:** `~/lockstock-data/run/irrigation_grant_impact_2026.xlsx` (72 households across 4 blocks, 2 tabs, 5 planted NGO data-cleaning traps: mixed currency/monthly income strings, duplicate uploads, subtotal rows, migrated control households, masked names).
- **Held-out synthetic NGO benchmark corpus (secondary/control set if needed):** `../idli-bench/datasets/` (4 packs: `household-dev`, `livelihoods-dev`, `fundraising-dev`, `office-dev`, with `evaluator/tasks.json` expected numbers/labels; indexed by `bench/idli.py`).
- **Additional layout corpora:** `../io` and `../totalrecall` (indexed by `bench/corpus.py`).

---

## 4. Relevant Code, Benchmarks, and Chronology (Only What Fits This Goal)

### Core Architecture & DuckDB + SQL Tool Loop
- [docs/design.md](../docs/design.md) - How `ioservice.py` loads spreadsheets into DuckDB tables, what `io_read`/`io_execute`/`io_publish`/`io_export` expose, and why SQL beats stuffing sheets into context.
- [docs/LIMITATIONS.md](../docs/LIMITATIONS.md) - Known privacy and redaction boundaries (spelling variants, single-word names, etc.) that affect the redacted DeepSeek arm.
- [gateway/ioservice.py](../gateway/ioservice.py) - `Workspace`, `review_defaults`, `approve(ds, choice, geo)`, `query` (DuckDB), `publish`, `export`.
- [gateway/hosted_mcp.py](../gateway/hosted_mcp.py) - Exact `TOOLS` schemas (`io_add_file`, `io_files`, `io_read`, `io_execute`, `io_publish`, `io_export`), `call()`, and 3-strike loop breaker.
- [gateway/gateway.py](../gateway/gateway.py) - `protect` vs `passthrough` routing, `LOCKSTOCK_MODELS`, `drop_unsigned_thinking`, `SPELLING_NOTE`.

### Prior Benchmarks & Harnesses to Reuse / Extend
- [bench/README.md](../bench/README.md) - Overview of the existing benchmark suite and `bench/out/` conventions.
- [bench/tier2.py](../bench/tier2.py) - Reusable Desktop-style tool-calling chat harness (`share`, `chat`, `check_answer`, `wire_leaks`).
- [bench/idli.py](../bench/idli.py) - Prior paired **coded vs plain** experiment on `../idli-bench` (`share_all(task, user, hide=True|False)`, numeric/label scoring, JSONL checkpointing).

### Relevant Proposals & Chronology (Why Redaction Hurts or Helps)
- [proposals/01-catalog-code-data-separation.md](../proposals/01-catalog-code-data-separation.md) - Schema/catalog vs coded data plane separation.
- [proposals/04-progressive-schema-and-loop-guards.md](../proposals/04-progressive-schema-and-loop-guards.md) - Compact multi-sheet catalog, `tables=[...]` progressive `io_read`, and SQL loop breaker.
- [proposals/05-strict-per-chat-file-boundary.md](../proposals/05-strict-per-chat-file-boundary.md) - Per-chat dataset pinning (`session_id` isolation).
- [handoff/2026-12-04-overnight-results.md](2026-12-04-overnight-results.md) - Baseline redacted DeepSeek accuracy (48/49 single-turn, 25/25 two-turn, 0 wire leaks) and known edge cases.
- [chronology/2026-12-05T0100-idli-bench-and-spelling-note.md](../chronology/2026-12-05T0100-idli-bench-and-spelling-note.md) - Prior DeepSeek coded vs plain gap on `idli-bench` (0.67 coded vs 0.77 plain), why `max_tokens` must be >= 16k for thinking models, and best-effort spelling notes.
- [chronology/2026-12-07T1130-layout-hints-and-block-tabs.md](../chronology/2026-12-07T1130-layout-hints-and-block-tabs.md) - `gateway/layout.py` spreadsheet cleaning (formulas, stray labels, multi-block tabs) shared by both arms.

*(Intentionally omitted as irrelevant to this benchmark: Witness Lab audio/transcription experiments from Dec 12-13, starter-kit ZIPs, and Cloudflare Access deployment debugging.)*

---

## 5. Conventions & Hygiene Rules

- **Git hygiene:** Never commit `bench/out/`, `.prompts/`, raw spreadsheets, live logs, user emails/names, or API keys. Keep reports written into `docs/` or `chronology/` strictly anonymized (no real tester names or raw private cell values).
- **Punctuation:** Use `:`, `-`, and plain `<-` / `->` (never em-dashes, en-dashes, middle dots, or Unicode arrow symbols).
- **Safety:** Treat `~/lockstock-data/` as strictly read-only. Create all benchmark workspaces under `bench/out/<run-name>/runtime/`.
