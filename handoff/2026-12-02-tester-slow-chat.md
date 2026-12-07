# Handoff: why one question from a tester took ~40 minutes, and what to change in the architecture

Paste everything below the line into a new agent session started in `~/src/github.com/bprashanth/lockstock`.

---

You are picking up **lockstock**: stock Claude Desktop (no Claude account) using **IO** as its model gateway, privacy
layer and app host. People ask about their spreadsheets; the model sees codes (`NAME_001`, `PLACE_012`, ...) in place
of private values. Your first task is **diagnosis and an architecture proposal, not a fix**. Write your findings to
`handoff/2026-12-02-tester-findings.md`; the owner will bring them back to the previous agent to discuss. Do not
change code in lockstock, `../io` or `../silo` for this task.

## Owner rules (in force)
- Never print tokens, OAuth client files, `catalog.source()` or silo headers. Keep chat and email content, phone
  numbers, tokens and `.duckdb` files out of Git. Hosted models see real content: use them only on test accounts.
- Don't touch the production worktree `../silo-signal-desktop`. Don't read testers' data **except the tester's**: the
  owner said the tester's chat is test data and may be read in full for this task. Copy it to a scratch folder before
  experimenting; never write into `~/lockstock-data/<tester>/`.
- Fixes must be general (no special case for this file). Measure honestly; say what you didn't check.
- Plain words. Say "idli-remote" for the upstream model provider, never its company name.
- Commit as you go (only your findings file and any scratch scripts worth keeping under `tests/`). Never push.
- Add a `chronology/` entry (`YYYY-MM-DDTHHMM-topic.md`, IST) for your session.

## The system in one page
```
Claude Desktop (person's laptop, third-party inference config)
   │  HTTPS, Cloudflare Access: https://silo.idli.cc/lockstock
   ▼
gateway/gateway.py  (127.0.0.1:8871; restart: setsid bash gateway/ctl.sh restart)
   ├─ /v1/messages  → io's proxy (../io/desktop/lib/ccproxy.py): codes private values in the WHOLE outgoing chat,
   │                  forwards to idli-remote (DeepSeek V4.1 Flash answers under the Claude name, see LOCKSTOCK_ROUTES),
   │                  restores codes in the streamed reply (except inside tool-call inputs: see below)
   ├─ /mcp          → gateway/hosted_mcp.py: the io_* tools Claude sees (io_files, io_add_file, io_read,
   │                  io_execute, io_publish, io_export)
   └─ /drop, /review, /m/...  → gateway/ioservice.py: drop and review pages, coded queries, minis, exports
```
- **Coding**: each person has a vault (`workspace/vault/session.json`: `forward` real→code, `display` code→real).
  Values go in when the person reviews a file and hides columns. Outgoing text is coded by
  `privacy._redact` (`../io/desktop/lib/privacy.py`): exact matches (`_known`), then fuzzy matches of word fragments
  of 5+ letters (`_fuzzy_candidates`, difflib), plus a remote scanner (`privacy.Scanner`, HTTP).
- **Queries**: `Workspace.query(mask=True)` registers each sheet as a DuckDB table (`table_name()`, the sheet name
  lower-cased) on the **coded** copy, in a fresh in-memory connection, and runs the model's SQL. Result cells then
  go through `Workspace.mask_value` again. Codes in the SQL are **not** translated for the model's queries (they
  are for exports and minis, `mask=False`).
- **Tool inputs keep codes**: `ccproxy.SSE.process` restores codes in reply text but not in tool-call inputs,
  except `DISPLAY_TOOLS` (`AskUserQuestion`, `TodoWrite`, `ExitPlanMode`). So `io_execute` receives the SQL with
  codes exactly as the model wrote it.
- **Desktop re-sends the whole chat on every request**, and the proxy re-codes all of it, including the model's own
  earlier text and tool inputs.
- Design rationale (DuckDB, tables, agent vs chatbot): `docs/design.md`. Full findings with screenshots:
  `docs/report.md`. Event install: `docs/events.md`. History: `chronology/` (read the 2026-12-01 entries).
  Known open problems: `todos/` (P1 "what counts as distinctive" is closely related to this task).

## Where things are
| What | Where |
|---|---|
| Gateway, IO service, tools | `gateway/gateway.py`, `gateway/ioservice.py` (`describe` ≈ l.342, `mask_value` ≈ l.259, `query` ≈ l.371, `profile` l.49), `gateway/hosted_mcp.py` |
| io's privacy code (used by lockstock) | `../io/desktop/lib/`: `ccproxy.py` (`Transformer.string` l.99, `StreamRestorer` l.226, `SSE` l.267, `DISPLAY_TOOLS` l.56), `privacy.py` (`matched_in_text` l.509, `_known` l.559, `_fuzzy_candidates` l.591, `_redact` l.605, `NEVER_PRIVATE`), `privacy_engine/` (`pseudonymize.py`, `columns.py`, `detect.py`), `filekit.py`, `maskcopy.py`, `wirelog.py` |
| io's tests | `../io/desktop/lib/test_privacy.py`, `../io/desktop/lib/test_ccproxy.py`, `../io/desktop/tests/test_minisql.py`, `test_unmask.py` (run with `../io/desktop/.venv/bin/python -m unittest ...` from `../io/desktop`) |
| io background | `../io/docs/ARCHITECTURE.md`, `../io/docs/agent-handoff.md` |
| silo (hosting) | `../silo/AGENTS.md` (how to record work), `../silo/deployment/alpha/signal.agent.md` (the public route and tunnel), `../silo/handoff/` (handoff examples). Lockstock is served at `silo.idli.cc/lockstock` through the same Cloudflare tunnel; setup in `docs/events.md` |
| Lockstock tests | `.venv/bin/python -m unittest tests/test_gateway.py` (23 tests, fake model and scanner, no internet). Make `.venv` with `uv venv && uv pip install -r requirements.txt` |
| Desktop harness (real app, headless on Xvfb :50) | `tests/desktop/`: `turn.sh` (types a turn, times it, counts model and tool calls), `drop_and_share.py`, `drop_many.py`, `open_mini.py`, `drive.sh` |
| Wire audit | `tests/audit_wire.py` (private values vs what left the gateway) |

### the tester's evidence (test data, readable in full)
| File | Holds |
|---|---|
| `~/lockstock-data/<tester>/gateway.jsonl` | one line per request: time, path, status, model, token usage (163 lines). No durations, no tool names |
| `~/lockstock-data/<tester>/usage.jsonl` | tokens per model call |
| `~/lockstock-data/<tester>/workspace/ccproxy.log` | per model call: status, how many values were coded, scanner status |
| `~/lockstock-data/<tester>/workspace/ccproxy-wire/*.json` | the coded request bodies as sent to the model (66). The newest, `a60098d1eee984552febf0bf.json`, has the whole chat: 131 messages |
| `~/lockstock-data/<tester>/workspace/vault/session.json` | the vault: 5,675 values (2,232 VALUE, 1,237 NAME, 1,210 PLACE, 745 PHONE, 249 EMAIL) |
| `~/lockstock-data/<tester>/workspace/datasets/<dataset_id>/` | the tester's multi-sheet workbook `<workbook>.xlsx` (18 sheets, up to 1,000 rows each) and `meta.json` (the hide choices) |
| `~/lockstock-data/<tester>/workspace/privacy.json` | the person's privacy settings |

## What the previous agent found (verify, don't trust)
Timeline (UTC, 2026-12-02): question 05:38:02 → drop link → "done" 05:44:04 → `io_read` → 85 `io_execute` calls
from 05:48 to 05:56 → a 23-minute gap → 11 more calls 06:19-06:20, ending on a failed query with no answer.
63 model calls; each step took 7-10 s; prompts grew to ~33,000 tokens (mostly cache hits).

1. **The question itself was coded.** The end of the tester's question reached the model as
   "which area has the most number PLACE_850" (`PLACE_850` = "Dvara - Affiliated organisation", a fuzzy match).
2. **Table names reached the model as codes, and IO couldn't resolve them.** The model listed tables
   (`information_schema.tables`); result cells go through `mask_value`, so `vles` (sheet "VLEs") came back as
   `NAME_1237` and `innovators` as `PLACE_869` ("Innovator" in the vault, fuzzy). The model then wrote
   `FROM NAME_1237`; tool inputs keep codes, `query(mask=True)` doesn't translate them, so DuckDB said
   "Table with name NAME_1237 does not exist!" **56 times** (+2 for `PLACE_869`). When the model did write `vles`,
   it worked, but the next request re-coded its own earlier SQL to `NAME_1237`, so it kept copying the code.
3. **Ordinary words are in the vault**: "vles", "Innovator", "Mobile", "Email", "Bengali", "Gujarati", "Fisherman",
   "Yes", "No", "Self", "5", "10", "20" (probably from the `_lists` sheet of drop-down values and category columns
   the person hid). They code column names ("PLACE_762 number" = "Mobile number"), values ("West VALUE_1113" =
   "West Bengal") and even the model's own words ("then I'll" → "PLACE_689'll"; `PLACE_689` = "Theni").
4. **No loop breaker.** 63 of 85 queries failed, mostly the same error; nothing in IO's error text or tools told
   the model what the code meant or stopped the repetition.
5. **`io_read` is slow and huge.** On a copy of the workspace: `describe` takes **87 s cold, 79 s warm** and returns
   120,707 characters for 18 sheets. Desktop refused it as too large, saved it to a file, and the model read it in
   four chunks with `Read`. A profile of one warm call: 213 of 215 s in `mask_value` → `privacy._redact`
   (1,021 strings, ~0.2 s each); `_fuzzy_candidates` (rebuilt on every call, 578 calls) 102 s; `_known` 72 s;
   `matched_in_text` 15 million calls. Queries themselves take 0.2-0.7 s.
6. **Unexplained**: the 23-minute gap 05:56 → 06:19 (no new person text in the chat; Desktop's own
   "The user hasn't heard from you" system notes appear 9 times), and the count_tokens 404 at 05:47:38.

## Your task
1. **Confirm or correct each finding above** from the evidence. Reproduce 2 and 5 on a scratch copy of the
   workspace (`cp -r ~/lockstock-data/<tester>/workspace /tmp/.../tester-ws`, then `ioservice.Workspace(path)`). Explain
   the 23-minute gap if you can (gateway.out in `~/lockstock-data/run/`, Desktop behaviour).
2. **Attribute the ~40 minutes**: person's time (drop and review), `io_read`, model time per step, failed-query
   loop, the gap. A table with seconds per bucket.
3. **Propose architectural fixes**, each with: what changes, where (file and function), what it costs, what it
   risks for privacy, and how to test it. At least consider:
   - Identifiers are not data: table and column names (and IO's own JSON keys and error text) should never be
     coded, or IO should accept codes for them. Which is safer?
   - Should tool inputs to IO's own tools be restored, or should `query(mask=True)` resolve codes in identifier
     positions?
   - What belongs in the vault: drop-down/list sheets, category values, short and common words. Relation to
     `todos/P1-what-counts-as-distinctive.md`. A stop-list vs a frequency rule vs per-column "categorical" flag.
   - Don't re-code the model's own earlier output (it only ever saw codes, so anything real in it came from IO's
     restore; could the proxy remember what it restored?). Privacy argument either way.
   - Coding cost: build the matchers once per vault revision, not per string; cache `describe` per dataset and vault
     revision; compare with io `9015d4af` (the same fix for the leak check).
   - `io_read` size: a summary for many-sheet workbooks and a per-sheet call, so Desktop never spills it to a file.
   - A loop breaker: IO's error text that names the cause ("NAME_1237 is a code, not a table; tables are …"), and
     a cap on repeated identical failures.
   - Logging: tool name, duration and error per `/mcp` call in `gateway.jsonl`, so the next diagnosis doesn't need
     the wire copies.
4. Rank the fixes by time saved and privacy risk. Say which are lockstock changes and which belong in io
   (io's privacy code is shared with io's desktop app, so a change there must keep io's tests passing).

## Output
`handoff/2026-12-02-tester-findings.md`: the confirmed timeline, the time table, the ranked proposals, the open
questions. Plus your chronology entry. Commit both; don't push.
