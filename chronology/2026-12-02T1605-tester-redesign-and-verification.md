# 2026-12-02 about 15:20 to 16:10 IST: Tester 40-minute diagnosis, architectural redesign, implementation, and live Desktop verification

The owner asked for an architectural review of [handoff/2026-12-02-tester-slow-chat.md](../handoff/2026-12-02-tester-slow-chat.md), design proposals in `proposals/`, full implementation across `lockstock` and `../io`, live end-to-end verification in stock Claude Desktop with screenshots, and a handoff checklist for Claude.

## New root causes uncovered from the tester's evidence
- **`NAME_1237` (`"vles"`) was minted by NER during `/v1/messages/count_tokens`**: when `io_read` spilled 120,598 chars, Desktop called `/v1/messages/count_tokens` with a single synthetic `role: user` message containing the 120 KB JSON; `ccproxy` ran the remote scanner on it, minted `NAME_1237 = "vles"` into `vault/session.json`, busted its mask cache, spent 42.5 s redacting it, and got 404 from idli-remote.
- **the tester's real question was corrupted by multi-word fuzzy matching**: `"which area has the most number of affiliated organisations"` became `"which area has the most number PLACE_850"` (`"Dvara - Affiliated organisation"`). The model had already found the true answer at `msg[45]`, then looped because her question no longer named `affiliated_organisations`.
- **History rewrite gaslighting**: at `msg[42]`, the model guessed `FROM vles` and succeeded; on the next turn `ccproxy` re-coded its own past `tool_use` SQL to `FROM NAME_1237`, so the model copy-pasted `FROM NAME_1237` 56 times.
- **`io_files` (`GET /datasets`) called `ws.describe(ds)` (88.8 s) and threw it away**, before `io_read` ran it again (86.0 s).
- **23-minute gap (`05:56:17` → `06:19:07 UTC`)**: `usage.jsonl` confirms `#135` finished cleanly in `10.9 s`; zero traffic arrived for 22m 50s, then Desktop retried the exact same 109-message payload (`128,741` bytes) - client sleep / stream drop / manual Retry.
- **Two bonus bugs caught**: `UsageTap` lacked `.closed`/`.close()` (5,300 lines of tracebacks in `gateway.out`), and live Preview screenshot inspection caught `model_frames` stripping all letters via `r'[^0-9.\-]'` so `"Sahyadri Collective 02"` leaked `"Sahyadri Collective 46"` and `"Mobile number *"` turned into fabricated phone numbers instead of `PHONE_*`.

## Proposals & Implementation
- Documented four architectural proposals in [proposals/README.md](../proposals/README.md) (`01`-`04`).
- **`../io`**: compiled cached matchers per vault revision (`PseudonymMap._ver`), two-tier free-text vault (`active_vault`/`proxy_vault` keeping `_lists`, non-cell `schema_terms`, and `NON_DISTINCTIVE` cell-local), bounded word-count/word-pair fuzzy matching, read-only `count_tokens`, and fail-closed immutable history ledger + certified tool results in `ccproxy.py`.
- **`lockstock`**: local `/v1/messages/count_tokens` (<1 ms), fast `io_files` without `describe()` (88.8 s → 0.15 ms), cached compact two-level `io_read` (`tables=[...]`), exact-only `mask_value` + catalog-query bypass (`information_schema`), schema-aware SQL errors + 3-strike loop breaker, `model_frames` synthetic-number fix, `UsageTap.closed`/`close()`, and MCP timing/error telemetry in `gateway.jsonl`.

## Verification
- Unit suites: `lockstock` **27/27 passed** (`tests/test_gateway.py`), `../io/desktop` **117/117 passed**.
- Tester scratch copy benchmark: `io_files` 0.15 ms (was 88.8 s), `io_read` catalog 7.3 s cold / 0.02 ms warm and 19.5 KB (was 87 s / 120.7 KB), `_redact` 0.85 ms/call (was 127.7 ms), `information_schema.tables` returns exact `vles` and `innovators`, question uncorrupted.
- Live headless Claude Desktop (`e2e`) with a 10-sheet synthetic stress-test workbook: upload/review/preview/approve in Chromium, `"done"` → exact answer in **25 s** (0 errors, `io_files` 1 ms, `io_read` 885 ms, 4 SQLs 41-87 ms each), follow-up hidden-org/contact/phone restoration in **18 s** (98% cache hit), Preview visually verified after synthetic-number fix, `audit_wire.py` **0 leaks across 167 requests**, `gateway.out` **0 new tracebacks**. Screenshots saved in `~/lockstock-data/shots/2026-12-02-tester-fixes/`.
- Handoff & review checklist written to [handoff/2026-12-02-tester-findings.md](../handoff/2026-12-02-tester-findings.md). Committed locally; nothing pushed.
