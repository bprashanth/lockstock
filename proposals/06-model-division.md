# Proposal 06: Model Division Across the Sovereign NGO Intelligence Stack

**Date:** 2026-12-31 (updated with Basalt v0.12.0 Native NVFP4 benchmarks for Muse 1.5 & Qwen4)
**Status:** Architecture sketch (living document - to be updated as follow-up benchmarks land)
**Empirical Inputs:**
- [Local ~30B Unredacted vs Redacted DeepSeek Benchmark](../docs/bench-local-slm-vs-redacted-deepseek.md) (2026-12-22, 120 runs across 30 real-server NGO cases)
- [NVIDIA Dory 2.0 4B (Looped) vs Qwen4 35B-A3B Benchmark](../docs/bench-dory2-4b-vs-qwen4-35b.md) (2026-12-24, 87 local DGX Spark runs across 29 English text-only cases)
- [Unsloth Dynamic 2-Bit Qwen4-35B-A3B (SSD Engram) Benchmark](../docs/bench-qwen4-2bit-ssd-engram.md) (2026-12-26, 72 local DGX Spark runs + baseline across 36 full multimodal/Indic/SQL cases)
- [Qwen4-35B-A3B-TableFree (Q3_K_XL) Ablation Benchmark](../docs/bench-qwen4-tablefree-q3kxl.md) (2026-12-27, 36 local DGX Spark runs with MTP-2, ruling out TableFree + translator in favor of keeping the PLE engram table)
- [Muse-Glimmer-1.5-30B-Ora (2.5bpw v2) Benchmark](../docs/bench-muse-glimmer-ora-2.5bpw.md) (2026-12-29, 36 `low` runs + `mmproj-Q8_0` + `--parallel 4/8` concurrency sweep, 16 GB GPU champion at `11.86 GiB` VRAM)
- [Basalt v0.12.0 Native NVFP4 Benchmark](../docs/bench-basalt-nvfp4.md) (2026-12-31, 72 local DGX Spark runs + `N=1..4` concurrency: `Muse NVFP4` **30/30 DuckDB/SQL** at `11.8s` med wall / `144 tok/s` `N=4`; `Qwen4 NVFP4` **34/36** at `149 tok/s` `N=1` / **`307 tok/s` `N=4`**)
- Sibling `silo` hybrid search stack (`idli sync`, DuckDB BM25 + `Qwen3-Embedding-0.6B-Q8_0` + `bge-reranker-v2-m3-Q8_0`)

---

## 1. Core Design Principle: Route by Data Plane and Compute Physics, Not Model Size Alone

Two empirical findings from our Dec 22-24 benchmarks plus a third hardware breakthrough on Dec 26 reset how we should divide work across local and remote models:

1. **Tool-first unredacted MoE beats redacted frontier on structured NGO data.**
   Once DuckDB + SQL handles arithmetic, cleaning, and joins, a locally hostable 35B-A3B MoE (`qwen/qwen4-35b-a3b`, ~3B active params/token) matched frontier `deepseek/deepseek-v4.1-flash-1214` at **18/18 (100%)** on non-PII SQL, cleaning, and joins, while sweeping **8/8** on private columns where redaction structurally blinds a remote model (partial names, hidden field notes, exact GPS). Overall: **29/30 (96.7%)** vs **25/30 (83.3%)**, dropping to **23/30 (76.7%)** once the `io_export` row-count side-channel is closed.
2. **A dense looped 4B model (`Dory 2.0 4B`) does NOT take load off `Qwen4 35B-A3B` on a shared 128 GB server.**
   Memory bandwidth determines GPU load on unified-memory hardware (DGX Spark GB10, 273 GB/s):
   - `Qwen4 35B-A3B` reads ~3B active weights per token and averaged **1,804 output tokens** (395 thinking) -> ~3-6 TB total memory reads per solved spreadsheet query (~17-19s).
   - `Dory 2.0 4B` reads 4B weights `k` times per token (~6.5B active at `k=2`, ~11B at `k=4`) and averaged **3,526-5,446 output tokens** -> **~23-44 TB** per query (~86-240s).
   - Routing live DGX Spark queries from Qwen4 to Dory therefore **increases** GPU time by 3x-7x. Dory's real value is **RAM capacity** (fitting in 2.6 GiB on 8-16 GB field laptops / 8 GB Jetson edge nodes), **independent cross-architecture verification** (Silo's 2-model trust goal with 0% hallucination across 87 runs), and **offline/overnight English long-context PDF digestion** (256K context, strong AA-LCR faithfulness, 2.8% SQL error rate at `k=4`).
3. **16 GB GPU single-NGO tier now has two strong local brains - with `Muse-Glimmer-1.5-30B-Ora-2.5bpw` leading on VRAM headroom and dashboards.**
   - **`Muse-Glimmer-1.5-30B-Ora-2.5bpw` (v2):** Runs 100% in GPU VRAM at **11.86 GiB warm peak** with `mmproj-Q8_0` (`1.91 GiB`, 3/3 Vision at `low`) + `--parallel 4 -c 131072` (**+4.14 GiB free** on a 16 GB RTX 5060 Ti, scaling **3.14x** to `71.0 tok/s` aggregate, or **12.94 GiB / +3.06 GiB free** at `--parallel 8 -c 262144` hitting `88.4 tok/s` at `N=6`; **zero SSD engram table**), sweeping **4/4 Playwright dashboards** and **4/4 Indic** with **33/36 at `low` reasoning** (`1,208` out / `221` thinking tok) and **35/36 manual (36/36 auto)** with targeted `medium` retries.
   - **`Qwen4-35B-A3B UD-IQ2_S`:** Runs inside **14.95 GiB warm peak GPU VRAM** (`+1.05 GiB` spare) + `10.73 GiB` disk-streamed `per_layer_token_embd` engram (`34/36` single-shot, 100% Vision & Indic). Both smaller `UD-IQ2_XXS` (`29/36`) and `TableFree Q3_K_XL` (`28/36`, `16.98 GiB` VRAM, 2.7x higher SQL error rate, Devanagari numeral & `₹` collapse) should be skipped.

---

## 2. Model Division Matrix

| Role / Component | Model & Footprint | Where It Runs | Exact Responsibility | Explicitly NOT Used For |
|---|---|---|---|---|
| **Hybrid Retrieval** | `Qwen3-Embedding-0.6B-Q8_0` + `bge-reranker-v2-m3-Q8_0` + DuckDB BM25 (`silo`) | Always-on local (~1.5 GiB) | Fast indexing & retrieval over synced Drive PDFs/Docs/Slides, Gmail, WhatsApp, and public website pages. | Corpus-wide synthesis without an Org Dossier. |
| **Deterministic Privacy & Egress Gate** | `GLiNER` (`:8899`) + regex validators + Python k-anonymity checks | Always-on local (~1 GiB) | Detecting PII, gating every table/dossier before anything leaves the server, and ensuring zero beneficiary PII escapes. | Replacing local unredacted analysis via heavy multi-turn `ccproxy` masking. |
| **Primary Interactive Local Brain** | **Blackwell Hub (DGX Spark / RTX 5090):** **`Basalt v0.12.0` NVFP4** (`Muse 1.5 NVFP4` `19.1 GiB`, **30/30 SQL**, `144 tok/s` `N=4`; or `Qwen4 NVFP4` `21.8 GiB` + NVMe PLE, **`307 tok/s` `N=4`**). **16 GB GPU / 24-32 GB Mac:** **`llama.cpp` `Muse Ora 2.5bpw` + `mmproj-Q8_0`** (`11.86 GiB`, `p=4`, `+4.14 GiB` free). **CPU-only 64 GB NUC:** `Qwen4 UD-Q4_K_M` (`32.8 GiB` RAM). | DGX Spark / RTX 5090 **OR** 16 GB RTX 5060 Ti desktop **OR** 64 GB CPU NUC | Unredacted DuckDB/SQL analysis, messy spreadsheet cleaning, interactive `io_publish` dashboards, Vision OCR on screenshots/scans, Marathi/Hindi/Kannada workbooks & voice notes, live Org Dossier assembly, and feasibility checks against internal budgets/staffing. | Pure external-world creative brainstorming where frontier CSR/funder knowledge helps. |
| **Edge / Verifier / Overnight Reader** | **`NVIDIA Dory 2.0 4B`** (`Q4_K_M` 2.6 GiB or `NVFP4` ~3.5 GiB; BF16 7.7 GiB for `k=4` audit) | (a) Offline 8-16 GB field laptops / 8 GB Jetson; (b) Spark sidecar | (1) Offline English spreadsheet assistant where 35B cannot load; (2) Independent 2nd-model fact/citation auditor against source snippets (Silo 2-model verification); (3) Overnight batch extraction of English PDF reports into structured Evidence Cards. | Load-shedding interactive Spark queries from Qwen4; Marathi/Hindi/Kannada documents. |
| **Remote Frontier Strategist** | **`DeepSeek V4.1 Flash`** (or remote Claude/frontier, aggregate/dossier-only) | Cloud API (zero raw files, zero MCP SQL tools) | High-creativity, external-world-knowledge tasks: brainstorming next-year programs, CSR/foundation partnerships, marketing, fundraising strategy, and polishing donor narratives - fed **only** public website copy + tool-verified, PII-free aggregate tables or Org Dossiers. | Touching raw spreadsheets, raw Drive files, or masked `ccproxy` SQL loops. |

---

## 3. Target Workflows

### Workflow A: Spreadsheet -> Verified Dashboard & Clean Export (100% Local)

```text
Raw .xlsx / .csv (stays local, unredacted)
  -> Lockstock DuckDB + Qwen4 35B-A3B (mode=passthrough, mask=False)
  -> Cross-file session DuckDB queries (all pinned chat files in one SQL connection)
  -> io_publish (IIFE-wrapped <script> + 400ms headless Chromium smoke check)
  -> io_export (clean .xlsx)
  -> [Optional high-stakes check] Dory 2.0 4B audits reported KPIs vs SQL outputs
```

**Platform guardrails required:**
- Wrap inline `<script>` in an IIFE and run a headless Chromium syntax/DOM gate inside `io_publish` (fixes the `const top = ...` global collision seen in 3/4 models on `srv-029`, raising `qwen4-35b` to 30/30).
- Register all pinned datasets in a chat inside one DuckDB connection so multi-file joins (`srv-023`, `srv-024`) execute as a single SQL `JOIN` instead of multi-turn pagination.
- If `mode=protect` is ever still used with a remote model, remove the unmasked `rows` count from `io_export` responses to close the row-count privacy oracle observed on `srv-010` and `srv-011`.

### Workflow B: Public Website + Messy Internal Drive -> Next-Year Strategic Brainstorming (`X`)

Where `X` is **programs, partnerships, marketing, or fundraising**, and NGOs have wildly different Drive layouts (some have baseline/endline Excel surveys, some have zero surveys and only annual report PDFs, some have one Drive folder per program full of Google Docs, decks, and chat logs):

```text
[1. ZERO-SCHEMA INGEST & EVIDENCE CARDS - Local Background]
  Public Website crawl (public) + idli sync drive/gmail/whatsapp (local DuckDB + embeddings)
    -> Auto-classify each Drive folder / file:
       - Spreadsheets -> DuckDB + Qwen4 aggregate summary cards (counts, budgets, trends)
       - English PDFs / Docs / Slides -> Overnight Dory 2.0 4B (256K ctx) Evidence Cards
       - Marathi/Indic docs & transcripts -> Qwen4 35B-A3B Evidence Cards
    -> Every Evidence Card captures:
       {program_or_theme, time_period, geography, proven_outcomes + file#page citation,
        struggles_and_gaps, existing_partners_and_funders}
    -> Deterministic Egress Gate: GLiNER (:8899) + regex + k-anonymity (n >= 5) strips/blocks
       beneficiary PII -> marks card `org_level_clean = true`

[2. ORG DOSSIER ASSEMBLY & CITATION AUDIT - Local Interactive]
  User asks: "Help me brainstorm X (e.g. fundraising / partnerships) for next year"
    -> Qwen4 35B-A3B reads compact Org Dossier (website + folder map + clean Evidence Cards)
    -> Uses silo hybrid search (BM25 + Qwen3-Embedding + bge-reranker) & DuckDB SQL to pull
       targeted evidence for X (grant history if fundraising; survey gains or program
       narratives if programs)
    -> [Optional Silo 2-model check] Dory 2.0 4B audits draft Dossier claims vs cited snippets
    -> 1-screen human preview (3-5 page clean Org Dossier, zero beneficiary PII) -> User approves

[3. STRATEGIC BRAINSTORMING - Remote Frontier, Clean Boundary]
  Remote DeepSeek (no tools, no raw Drive access) receives:
    Public website + Approved Org Dossier + Brainstorm goal X
    -> Produces externally-grounded strategic options (CSR Schedule VII fit, funder framing,
       partnership archetypes, marketing angles, next-year program bets)

[4. INTERNAL REALITY CHECK - Back to Local Qwen4]
  Local Qwen4 cross-checks remote brainstorm ideas against private internal constraints
  (actual Q3 budget sheets, staffing roster, stalled pilots in Drive) and links back to
  specific files or builds local action dashboards.
```

---

## 4. How the Deterministic Privacy Gate Works (Never Trust an LLM Promise)

Whenever data crosses from the local plane to the remote strategist (Workflow B Step 3, or donor-report writing from Workflow A):
1. **Structural allowlist (code-enforced):** Aggregate SQL exports (`io_export_aggregate`) reject any query referencing direct-ID, free-text, or GPS columns; only low-cardinality group labels and numeric aggregates (`COUNT`, `AVG`, `SUM`, `MEDIAN`) pass.
2. **k-anonymity threshold:** Any group row with `COUNT(*) < 5` is automatically suppressed.
3. **GLiNER + regex scan on Evidence Cards & Dossiers:** Any card containing detected person names (outside public leadership listed on the public website), phone numbers, emails, Aadhaar/PAN, or addresses is flagged and blocked until redacted or stripped.
4. **Human eyeball check on a small artifact:** Because the outbound payload is a 10-row table or a 3-5 page org-level summary (not 5,000 raw spreadsheet rows across 15 masked tool turns), the NGO coordinator can review and approve it in seconds.

---

## 5. Open Hypotheses & Planned Benchmarks to Update This Sketch

This sketch will be updated empirically as we run the next round of benchmarks:

1. **Dory 2.0 4B as Citation/Fact Auditor & Overnight PDF Card Extractor:** Measure Dory `BF16 k=4` / `Q4_K_M` / `NVFP4` (with `vLLM` + `loop_draft` self-speculative decoding) on real NGO annual report PDFs and Witness/Drive folders: precision/recall on extracting outcomes, funding gaps, and catching deliberate factual errors injected into a Qwen4 draft.
2. **Local `Qwen4 UD-IQ2_S` on Real NVMe SSD (vs USB HDD) & Local Q8/FP8 on Spark:** Re-measure `UD-IQ2_S` decode tok/s and `srv-027` dashboard wall-clock with its 10.73 GiB engram shard on NVMe (and verify local Spark FP8/Q8 matches the 35/36 OpenRouter baseline).
3. **Org Dossier -> Remote DeepSeek vs Local Qwen4-Only Brainstorming:** Blind-evaluate next-year strategy outputs (`programs`, `partnerships`, `fundraising`) across heterogeneous NGO folders (survey-heavy vs PDF-only vs program-folder-only) to quantify how much quality Stage 3 remote synthesis actually adds over a 100% local Qwen4 loop.
4. **Dory with `--reasoning-budget 2048` + Cross-File DuckDB:** Re-test Dory 2.0 4B on the 10 timed-out cases once reasoning length is capped and multi-file joins run in a single DuckDB session, to measure its true ceiling on 8-16 GB field laptops.
