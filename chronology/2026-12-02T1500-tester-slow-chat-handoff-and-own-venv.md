# 2026-12-02 about 13:00 to 15:00 IST: the tester's 40-minute question diagnosed for a handoff; lockstock gets its own venv

The owner asked:
- to write down the answers on DuckDB, tables and when an agent loop is worth it → [docs/design.md](../docs/design.md);
- to find why a chat from the test account `<tester>` took about 30 minutes, after the 2026-12-01 speed fixes, and to
  write a handoff prompt for a new agent to diagnose it and propose architectural fixes, not to fix it →
  [handoff/2026-12-02-tester-slow-chat.md](../handoff/2026-12-02-tester-slow-chat.md);
- why lockstock runs on io's venv, and to break that if possible.

The owner said the tester's chat is test data and may be read in full.

## What the evidence shows (details and file locations in the handoff)
- One question, 05:38 → 06:20 UTC: 63 model calls, 85 `io_execute` queries, **63 of them failed**, and no answer.
- 56 failures were "Table with name NAME_1237 does not exist!": the table `vles` (sheet "VLEs") came back as a code
  in a query result. The model wrote the code into its SQL, tool inputs keep codes, and IO doesn't resolve codes in
  table names. Its own earlier `FROM vles` was re-coded in every later request.
- Ordinary words are in the tester's vault ("vles", "Innovator", "Mobile", "Email", "Bengali", "Yes", "No", "5") and
  coded the question, column names and the model's own words ("then I'll" → `PLACE_689'll`, "Theni").
- `io_read` on the 18-sheet workbook: 87 s and 120,707 characters. Desktop saved it to a file and the model read it
  in pieces. Almost all of the time is in `privacy._redact` per cell against 5,675 vault values
  (`_fuzzy_candidates` rebuilt on every call: 102 s of a 215 s profiled run).
- The owner's pasted errors match: `NAME_1237`, `PLACE_869`, and `duckdb_tables()` has no `name` column.
- Not explained: a 23-minute gap 05:56 → 06:19.

## Own venv
- io's `desktop/.venv` was only where the packages happened to be installed; io has no requirements file for it.
- `requirements.txt` (pandas, openpyxl, duckdb, pypdf, lxml, python-docx, at the tested versions) and
  `uv venv && uv pip install -r requirements.txt` make `.venv` here. All 23 gateway tests pass in it. `ctl.sh`,
  `gateway.py` and the test now use `.venv`; the live gateway was restarted on it and answers `/health`.
- **Still from io:** the privacy and file-reading code, 10 files in `io/desktop/lib` (143 KB: `ccproxy`, `privacy`,
  `privacy_engine/`, `filekit`, `maskcopy`, `wirelog`). Not copied in: privacy fixes land in io (five io commits on
  2026-12-01) and a copy would drift. README says which io commit was tested (`6fa3f689`).

## Not done
No fix to the slow chat (owner's instruction). Nothing pushed.
