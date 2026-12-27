# Local Unredacted MoEs and Looped 4B Models: Rethinking the Sovereign NGO Stack

Between 2026-12-22 and 2026-12-27 we ran four connected benchmarks on real NGO spreadsheets, screenshots, and multilingual field notes harvested from this server (`~/lockstock-data/`), testing two core architectural assumptions behind Lockstock: **(1) is a remote frontier model behind Lockstock's PII redaction proxy still necessary once DuckDB + SQL handles exact computation, and (2) how small and affordable can the local hardware get while keeping full unredacted accuracy across English, Indic scripts, and Vision?**

[Previous chapter](2026-12-12-witness-lab-and-jugaad-baseline.md), [chronology](../chronology/), [~30B unredacted vs redacted DeepSeek report](../docs/bench-local-slm-vs-redacted-deepseek.md), [Dory 2.0 4B vs Qwen4 35B-A3B report](../docs/bench-dory2-4b-vs-qwen4-35b.md), [Qwen4 2-bit SSD-engram report](../docs/bench-qwen4-2bit-ssd-engram.md), [Qwen4 TableFree Q3_K_XL report](../docs/bench-qwen4-tablefree-q3kxl.md), [Model Division architecture sketch](../proposals/06-model-division.md).

## 1. Local ~30B Unredacted Beats Remote Redacted DeepSeek (2026-12-22)

We curated 30 deduplicated server-real NGO spreadsheet tasks (`srv-001` .. `srv-030`) across 23 workbooks spanning exact aggregations, PII-column lookups, messy data cleaning (including 4 planted-trap queries on `irrigation_grant_impact_2026.xlsx`), multi-sheet/multi-file joins, and Playwright-verified interactive dashboards + Excel exports. All four models used the exact same isolated Lockstock gateway and DuckDB MCP tool loop; only remote `deepseek/deepseek-v4.1-flash-1214` ran behind `mode=protect` (`review_defaults` + `ccproxy` + GLiNER), while three self-hostable ~30B models (`qwen/qwen4-35b-a3b`, `meta/muse-glimmer-1.5`, `thinkingmachines/inkling-2-mini`) ran in `mode=passthrough` with full unredacted access (after wiring `mask=False` through `/mcp/<secret>` so passthrough queries never regex-masked phones or emails).

The result flipped the usual "bigger cloud model wins" intuition:

- **`qwen/qwen4-35b-a3b` (unredacted):** **29/30 (96.7%)** strict pass, **100%** on all 26 analytical cases, **4-0 head-to-head** against redacted DeepSeek, lowest tool count (5.6/query), and only 383 average thinking tokens.
- **`meta/muse-glimmer-1.5` (unredacted):** **29/30 (96.7%)** strict pass, fastest median latency (15.0s), and the only model to pass **4/4** Playwright-verified dashboards.
- **`thinkingmachines/inkling-2-mini` (unredacted):** **27/30 (90.0%)** strict pass.
- **`deepseek/deepseek-v4.1-flash-1214` (redacted):** **25/30 (83.3%)** strict pass, **0 wire leaks**, and **18/18 (100%)** on non-PII analytical queries - yet only **4/8 (50%)** on `pii_column_query`.

DuckDB + SQL acted as a **reasoning equalizer**: once SQL handled arithmetic, cleaning, and joins, a 3B-active MoE matched frontier DeepSeek 18/18 on messy cleaning and joins while sweeping 8/8 on partial-name lookups, hidden free-text field notes, and exact village GPS coordinates where redaction structurally blinds a remote model.

Manual inspection of the 120 transcripts also uncovered two high-impact product lessons:
1. **`io_export` row-count privacy oracle:** On two masked free-text cases (`srv-010`, `srv-011`), redacted DeepSeek discovered that `io_export` runs SQL against unmasked data and returns `{"rows": N}` - and used `WHERE ... LIKE ...` export calls to read back exact unmasked row counts. Closing that side-channel drops redacted DeepSeek to **23/30 (76.7%)** overall.
2. **Shared Chromium JS global collision (`const top = ...`):** On `srv-029`, three of four models (`qwen4-35b`, `inkling-2-mini`, `deepseek-v4.1-1214`) declared `const top = ...` at top-level `<script>` scope, colliding with Chromium's read-only `window.top`. Wrapping inline `<script>` blocks in an IIFE (plus a 400 ms headless Chromium smoke gate in `io_publish`) eliminates this failure class completely.

## 2. How Far Down Can We Go? NVIDIA's Looped 4B (`Dory2.0-4B`) on DGX Spark (2026-12-24)

If a 35B-A3B MoE wins on a 128 GB server box, what about a **4B model** that could fit on an ordinary 8-16 GB NGO laptop? We compiled NVIDIA's patched `llama.cpp` (`ggml-org/llama.cpp#32766`) for the DGX Spark's GB10 (`sm_121a`) and benchmarked **`NVIDIA-Nemotron-Labs-Dory2.0-4B`** locally across the 29 English text-only cases (excluding `srv-011` Marathi Devanagari) in three configurations: official BF16 at `k=2` loops, official BF16 at `k=4` loops, and 4-bit `Q4_K_M` (2.6 GiB) at `k=2` loops.

The 87 local GPU runs revealed a sharp split between **capability** and **latency budget**:

- **Shockingly clean agentic accuracy when it finishes:** Across all 87 runs, Dory 2.0 4B had **0 tool-call parser errors** and **0 hallucinated numbers**, swept **6/6 `exact_agg`** and **7/7 `pii_column_query`** in every configuration, and achieved **62/63 (98.4%)** strict pass across all completed runs (**19/19 = 100%** at BF16 `k=4`, **23/23 = 100%** at Q4_K_M `k=2`).
- **Looping (`k=2 -> k=4`) worked scientifically, but hit GB10's memory-bandwidth wall:** Raising loops from 2 to 4 cut SQL error rate from `7.7%` down to **2.8%** (the lowest of all 7 models tested, beating both DeepSeek and Qwen4!) and cut mean output tokens by **28%** (`3,526 -> 2,545`). Yet because 4 loops over 7.7 GiB BF16 weights reads ~20 GB/token on GB10's 273 GB/s bus, decode slowed to **13.7 tok/s** and 10 multi-step cleaning/join/dashboard cases timed out at 420s (`19/29 = 65.5%` net pass).
- **The Q4_K_M quantization paradox:** Dropping to a **2.6 GiB** 4-bit GGUF doubled SQL errors (`7.7% -> 15.5%`) and inflated reasoning length, yet **raised net pass rate to 23/29 (79.3%)** (just 1 case shy of redacted frontier DeepSeek!) because decode jumped 2.3x to **48.5 tok/s**, rescuing complex multi-file joins (`srv-023`) and interactive Playwright-verified dashboards (`srv-030`).

## 3. Fitting Full Qwen4 (Vision + Indic + SQL) Into a 16 GB GPU via 2-Bit + Disk-Streamed Engrams (2026-12-26)

If `Qwen4 35B-A3B` needs ~40 GiB at FP8/Q8 (a ~$4,000 DGX Spark or Mac Studio), and `Dory2.0-4B` fits in 2.6 GiB but is English-only and text-only, what fills the middle for an ordinary ~$1,000 NGO office desktop with a **16 GB RTX 5060 Ti**? We built mainline `llama.cpp` (>= PR #33626) and benchmarked Unsloth's Dynamic 2-bit `Qwen4-35B-A3B` GGUFs (`UD-IQ2_XXS` and `UD-IQ2_S`) with `mmproj-BF16.gguf` and disk-streamed 20B token embeddings (`-ot per_layer_token_embd=CPU --load-mode mmap --lazy-mode on`) plus Unsloth's anti-looping sampling (`--presence-penalty 1.5 --min-p 0.01 --top-k 20`) across the **full 36-case suite** (all 30 DuckDB/SQL cases including Marathi `srv-011`, plus 3 real NGO Vision screenshots and 3 Marathi/Hindi/Kannada Indic extraction tasks):

- **`UD-IQ2_S` (14.95 GiB warm peak GPU VRAM + 10.31 GiB host RSS): 34/36 (94.4%) overall** - just 1 single case behind full-precision baseline Qwen4 (**35/36 = 97.2%**)!
  - Swept **3/3 (100%) Vision**, **4/4 (100%) Indic** (Marathi SQL + Marathi/Hindi/Kannada text), **6/6 `exact_agg`**, **8/8 `pii_column_query`**, **5/5 `multi_sheet_join`**, and **3/4 Playwright-verified dashboards** (actually beating full-precision baseline on `srv-029` by avoiding `const top = ...`).
  - Kept SQL error rate at **5.8%** (vs baseline **5.4%**) and thinking tokens at **415** (vs baseline **383**), with **0 hallucinations**, **0 repetition loops**, and **0 tool-call format errors**.
  - Its only two misses were a tiny regex alternation typo (`(/mo|/month)` instead of `(/month|/mo)`) on `srv-016` and an I/O-bound timeout on `srv-027` while streaming a 3,774-token HTML dashboard off our host's spinning USB HDD (`/mnt/seagate`, `ROTA=1`) - a bottleneck that disappears on a real NVMe SSD.
- **`UD-IQ2_XXS` (12.96 GiB warm peak GPU VRAM): 29/36 (80.6%) overall** - saving only 2.0 GiB VRAM crossed a sharp SQL accuracy cliff (`10.1%` SQL error rate, 4 cleaning/join/dashboard failures plus a `"Wagdaon"` Vision OCR typo on `vis-001`), while still preserving **4/4 (100%) Indic** because the `10.73 GiB` `per_layer_token_embd` engram shard stays intact on disk.
- **Follow-up ablation: `Qwen4-35B-A3B-TableFree` (`Q3_K_XL`, 2026-12-27): 28/36 (77.8%) overall at 91.7 tok/s (MTP-2) and 16.98 GiB VRAM.** Testing WolleAI's table-free QAD distill (which removes the 41 GB per-layer token-embedding table completely) proved that keeping the engram table is essential: without it, Devanagari numerals (`०-९`) collapsed on `ind-001`/`ind-002`, `₹` garbled on `srv-011`/`srv-027`, `vis-001` drifted `Wadgaon -> Vadgaon`, **and** core English SQL/JS discipline degraded (`15.5%` SQL error rate vs `5.8%` on `UD-IQ2_S`, 2x higher output/thinking tokens, failures on `srv-021`, `srv-024`, `srv-027`, `srv-029`). It also used `+2.03 GiB` more VRAM than `UD-IQ2_S`. `UD-IQ2_S` with its engram shard on NVMe SSD + MTP-2 therefore remains the clear low-VRAM winner.

## 4. Emerging Architecture for the NGO Intelligence Stack

Together, these three experiments clarify a clean **three-tier** local hardware map for Indian NGOs:

1. **Cooperative Hub / Multi-NGO Server (64-128 GB unified RAM, e.g. DGX Spark or Mac Studio): Self-host `Qwen4 35B-A3B` (FP8/Q8) unredacted.**
   - Best of every axis: **97.2%** accuracy across English, Indic, and Vision, ~17s interactive latency, concise ~380-token reasoning, zero data egress, and RAM headroom for concurrent users plus Parakeet STT and GLiNER.
2. **Single-NGO Office Desktop (~$1,000: 16 GB RTX 5060 Ti + 32 GB RAM + NVMe SSD): Self-host `Qwen4 35B-A3B UD-IQ2_S` + `mmproj-BF16` + SSD-streamed engram.**
   - **94.4%** accuracy (**28/30** DuckDB/SQL, **3/3** Vision, **4/4** Marathi/Hindi/Kannada) in **14.95 GiB** VRAM with 64K KV cache - decisively beating cloud-redacted DeepSeek (**25/30**) at zero API cost and zero data egress, slashing the entry price for full multimodal + Indic sovereignty by ~4x.
3. **Offline 8-16 GB Field Laptop (English-only, no dedicated GPU): `Dory2.0-4B` (`Q4_K_M` or `NVFP4`) as a sovereign edge tier & 2nd-model verifier.**
   - At 2.6 GiB, it cannot replace Qwen4 on heavy multi-trap cleaning, Vision, or Indic workbooks, but it handles 100% of routine English aggregations and private-column lookups offline and serves as an independent cross-architecture citation auditor.
4. **High-leverage Lockstock platform upgrades that multiply small local models:**
   - **Cross-file DuckDB session views:** Register all datasets pinned to a chat in one DuckDB connection so multi-file joins (`srv-023`, `srv-024`) take 1 SQL query instead of 10 turns of manual pagination.
   - **Self-verifying `io_publish`:** Wrap inline `<script>` in an IIFE and run a fast headless browser syntax/render gate before returning a mini link.
   - **Deterministic aggregate release gate (`io_export_aggregate`):** When an NGO genuinely wants a remote frontier model to draft a polished funder report, let the local unredacted model compute a k-anonymous (`n >= 5`) column-allowlisted aggregate table verified by Python code (never by LLM promise), eliminating redaction friction and `io_export` side-channels altogether.
