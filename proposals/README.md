# Lockstock & IO Architecture Proposals (2026-12-02)

These proposals address the root causes behind the 2026-12-02 tester incident (one spreadsheet question taking ~42.5 minutes and failing with no answer) and the broader class of recurring redaction failures documented in `todos/p1/what-counts-as-distinctive.md`.

## Why Architecture, Not Whack-a-Mole

Every recent incident has followed the same pattern: a real data value (`"a"`, `"5A"`, `"Class"`, `"Innovator"`, `"Theni"`, `"Dvara - Affiliated organisation"`, `"vles"`) leaked *upward* from the data plane into the schema, SQL, English prose, or JSON protocol envelope, breaking the model's reasoning or triggering infinite retry loops.

The underlying flaw is **collapsing three distinct planes into one flat text stream**:

1. **Catalog / Schema plane** - table names, column names, `information_schema`, JSON protocol keys, SQL error messages.
2. **Code / History plane** - the model's own past replies, `tool_use` SQL statements, and IO-generated `tool_result` payloads.
3. **Data / Tuple plane** - private cell values inside hidden columns and newly typed user free text.

Running stateful, lossy, fuzzy string substitution over all three planes on every turn causes **redaction injection**, breaks prompt caching, burns minutes of CPU recompiling matchers per cell, and gaslights the model by rewriting its own past working SQL into broken SQL.

## Proposals

| # | Document | Scope | Primary Impact |
|---|---|---|---|
| 01 | [01-catalog-code-data-separation.md](01-catalog-code-data-separation.md) | `lockstock` + `io` | Schema allowlist, structured/exact-only `mask_value`, read-only/local `count_tokens` (eliminates vault poisoning & `NAME_1237` loop) |
| 02 | [02-two-tier-vault-and-fuzzy-bounds.md](02-two-tier-vault-and-fuzzy-bounds.md) | `io` | Cell-local vs. global free-text vault tiers, bounded single-word typo fuzzy matching, compiled cached matchers per vault revision (87 s → <0.5 s) |
| 03 | [03-immutable-history-ledger.md](03-immutable-history-ledger.md) | `io` + `lockstock` | Exact round-trip ledger for model-emitted blocks & IO-certified tool results (eliminates history drift, gaslighting, and cold re-masking) |
| 04 | [04-progressive-schema-and-loop-guards.md](04-progressive-schema-and-loop-guards.md) | `lockstock` | Stop `io_files` calling `describe()` (-89 s), compact two-level `io_read`, cached `describe()`, schema-aware SQL errors + 3-strike loop breaker, timing logs & `UsageTap.closed` fix |
| 05 | [05-strict-per-chat-file-boundary.md](05-strict-per-chat-file-boundary.md) | `lockstock` | Hard server-enforced per-chat dataset pinning keyed by Claude Desktop `metadata.user_id.session_id` and `/app` `chat_id`; ties `io_files`/`io_read`/`io_execute` and `active_scope` strictly to the active chat's files, plus pre-model upload intercept |
| 06 | [06-model-division.md](06-model-division.md) | `lockstock` + `silo` | Architecture sketch dividing roles across local `Qwen4 35B-A3B` (primary unredacted hub brain), `Dory 2.0 4B` (8-16 GB edge laptops, 2nd-model citation auditor, overnight PDF cards), `silo` hybrid search, deterministic GLiNER/k-anon egress gate, and remote `DeepSeek` (Org Dossier -> next-year brainstorming) |

## Confirmed 42.5-Minute Attribution (tester, 2026-12-02)

| Phase | Wall Time | Root Cause | Fixed By |
|---|---:|---|---|
| Initial turn + drop link | ~31 s | Title gen + `io_files` + `io_add_file` | - |
| Human upload & column review | 331 s | Person reviewing 18 sheets (normal human time) | - |
| Cold mask #1 after vault seeded | ~33 s | Proxy masking chat against 5,675-value vault with per-call regex/fuzzy rebuild | P02, P03 |
| `io_files` running `describe()` and throwing it away | **89 s** | `GET /datasets` calls `status()` → `ws.describe(ds)` then strips all schema keys | P04 |
| `io_read` running `describe()` a second time | **86 s** | `describe()` uncached; `_known` + `_fuzzy_candidates` rebuilt per cell (~128 ms/cell) | P02, P04 |
| `count_tokens` (404) + cache-bust cold mask #2 | **76 s** | 42.5 s running NER over 120 KB `io_read` JSON (minting `NAME_1237 = "vles"`!) + 33 s re-masking chat | P01, P02 |
| Useful exploration (`Read` chunks + first ~12 SQLs) | ~120 s | Spilled 120 KB `io_read` forced 5 `Read` + 2 `Glob` turns; actual answer found at `msg[45]` | P04 |
| Failed-query gaslighting loop | **~430 s** | Corrupted question (`PLACE_850`) + `NAME_1237` history rewrite → 56 identical `Table does not exist` failures | P01, P02, P03, P04 |
| Client-side gap (`05:56:17` → `06:19:07`) | 1,370 s | Zero gateway requests; exact 109-message retry at `06:19:07` (laptop sleep / dropped stream / Retry) | - |

With Proposals 01-04 in place, the tester's post-review turnaround drops from **~14 minutes of active machine/model spinning (excluding human review and the client sleep gap)** to **~15-25 seconds** (2-4 model calls, <1 s total IO time, zero failed queries).
