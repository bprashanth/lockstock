# Overnight results: weakness search on IO, 2026-12-03 21:00 to 2026-12-04 02:30 IST

**For the owner.** One run, as asked. All commits are local: lockstock `master` (14 commits from `564568bf` to
`7a37a0c`, plus a hash fix after declaude), io `acumen_v0` (14 commits from `56b0c4cf` to `cd21afc4`). Nothing pushed.

## How it searched
`bench/` (see [bench/README.md](../bench/README.md)): explore real test files (351 distinct layouts in ../io and
../totalrecall) and synthetic workbooks that mix hard axes; check everything the model can get with no human;
group failures by axis; generate the next round around what failed; fix at the root with a failing test; compare
against a frozen copy of the committed code. Real chats ran with DeepSeek through the live gateway (a script playing
Desktop), and four hard workbooks went through the real Desktop app with screenshots and checked numbers.

## What changed for people (all with tests)
**Privacy**
- Typed numeric IDs (UDID, school codes) were sent uncoded: the chat vault guessed the column's kind again without
  the scanner. Tiers are now saved with the person's choice.
- A hidden ID shaped like one of our codes (`pay_86289291552`) was sent as it was. Only real codes pass now, and the
  leak check no longer strips code-shaped text before looking.
- Names under Hindi, Marathi, Kannada and Tamil headings, names in capitals, and Hindi notes holding names and phones
  are now suggested for hiding (name column suggested 71% -> 87% of synthetic cases; explicit headings 56% -> 100%).

**Fewer wrong codes (the 2026-12-02 tester failure, from other angles)**
- Headings, sheet names and file names typed in chat stay as they are, unless a longer hidden value contains them.
- Values of shown columns (including lookup sheets) are not coded by the name detector, alone, inside a longer shown
  value, or as several shown values in a row.
- A UUID no longer passes as an Aadhaar number, and coordinate decimals no longer look like phone numbers.
- Counts under people words ('Farmers trained'), Title Case phrases ('Water Structures') and 'No. of HH' are no
  longer hidden.
- The "is this private?" question no longer fires on ordinary lower-case words ('publish', 'small') or on words
  inside a typed file name.
- A hidden cell 'Role' no longer makes the leak check refuse every message (it matched the request's own "role").

**Speed**
- Known values are matched with an index instead of one regex of every value: Preview of a 16,071-row file 36 s ->
  2.1 s, io_read 25 s -> 3.8 s (0 differences from the old matcher over 35,455 texts).
- Columns are classified eight at a time: 3x faster on wide sheets, same answers.
- A CSV's table also answers to its file name (the model lost a step to this in 1 chat in 13).

## Evidence
| Measure | Before (committed code at 21:00) | After |
|---|---|---|
| Real files failing any check (344) | 82 | 13 (11 only time) |
| Real files with a leak | 9 | 0 |
| Real files with coded identifiers | 6 (24 failures) | 0 |
| Synthetic workbooks failing (150) | 87 | 20, all within the two documented limits |
| Joins on a hidden key matching the real join | not checked | 51 of 51 |
| DeepSeek chats right, final batch | | 48/49 single (the miss is fixed), 25/25 two-turn |
| Tester's 18-sheet question in real Desktop | about 40 minutes (2026-12-02) | 58 s, right |
| MIS question with dashboard and export, real Desktop | 16 min, could not rank (mid-night) | 50 s, all numbers right |
| Hidden values on the wire after the Desktop runs | | 0 of 3,321 |
| Money | | $0.19 of $10 |

Screenshots: docs/shots 143-144 and 146-151. Details and the run-by-run table:
[chronology/2026-12-04T0230-overnight-bench-results.md](../chronology/2026-12-04T0230-overnight-bench-results.md) and
[the checkpoint before it](../chronology/2026-12-03T2355-overnight-bench-checkpoint.md).

## Where it stopped, and why
The last fixes were single-file edge cases, so I stopped fixing and measured. What is left needs design, not patches:
1. **People's names as column headings** (a register with one column per person) are shared: 42 of 42 synthetic
   cases. No real file in the corpus has this layout. Design in [todos/p1/names-as-column-headings.md](../todos/p1/names-as-column-headings.md);
   documented in docs/LIMITATIONS.md.
2. **Single-word names under 'Col 1'** can't be told from places or species. Documented.
3. **Long and wide files** still go over the time budgets (io_read up to 11 s on 130,000 rows; checking 7 to 11 s on
   110 to 150 columns). Directions in [todos/p2/slow-long-and-wide-files.md](../todos/p2/slow-long-and-wide-files.md).

## Decisions for you
- **Record IDs with an 'id' heading** (visit_id, ward_id) are still hidden by default by an older rule. They are not
  personal, and hiding them costs readability only; the new over-hidden check flags them. Keep or relax?
- **An organisation's PAN** (4th letter A, T, C...) in a shown column is coded like a person's. Personal PANs have P
  as the 4th letter; narrowing is a one-line change in io's validator. Keep or narrow?
- **Spelling variants share a code** ('Upper Manamboli' and the same with a line break), so counts on coded columns
  fold case and spacing. I left this as intended.

## Notes
- One of my own fixes (eb6a8195, hide every direct-ID column) caused two regressions: count columns hidden as codes
  (found in the real Desktop run) and record ids hidden (found by the new over-hidden check). Both fixed at the root
  (io 5feb5f70, lockstock d1419925).
- codex and cursor's agent were not used.
- The live gateway on 127.0.0.1:8871 was restarted about ten times to pick up fixes; it is running the final code.
- Bench test people `bench`, `bench1` to `bench3`, `bench10`, `bench11`, `bench20` to `bench22`, `bench30`, `bench31`
  have keys with $3 to $10 budgets in ~/.config/lockstock/keys.json; their workspaces hold only test files.
