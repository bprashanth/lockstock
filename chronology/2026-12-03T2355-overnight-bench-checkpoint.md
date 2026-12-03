# 2026-12-03 about 21:00 to 24:00 IST: overnight bench, checkpoint 1

The owner asked for one overnight run that searches for weaknesses instead of looping over the same files: tricky
cases, find flaws, follow the directions of weakness, fix at the root, then grow the harness and look again. Stop
when fixes stop being real. Data in `../io` and `../totalrecall` is test data and may go to DeepSeek, codex and
cursor's agent; budget $10.

## The harness (`bench/`)
- `corpus.py`: 351 distinct layouts across ../io and ../totalrecall (same bytes or same layout count once).
- `gen.py`: synthetic workbooks mixing axes (layout, language, heading kind, name style, phone style, extra ID, free
  text, distractors, size, format; later numeric/code-shaped IDs and names as headings). Each knows its private and
  must-stay values.
- `tier0.py`: one file the way a person uses it (review page defaults, share), then everything the model can get
  (io_read, every table, the catalog, a coded chat message) checked without a human: leaks, overcoding, coded
  identifiers, SQL, time budgets.
- `run_round.py`: runs a round in parallel, ranks axis values by failure lift, appends `out/ledger.jsonl`.
- `tier2.py`, `run_chats.py`: real chats with DeepSeek through the live gateway, a script playing Desktop, answers
  checked against pandas, one budgeted test person per worker, wire checked for hidden values.
- `diff_matcher.py`: the new matcher against the old one; `name_rate.py`: name-column detection rate.
- Baselines run against a frozen copy of the committed code (`BENCH_GATEWAY`, `IO_DESKTOP`).

## Weaknesses found and fixed at the root (io unless noted)
| Found by | Weakness | Fix | Commit |
|---|---|---|---|
| corpus | Typed numeric IDs (UDID, school code) went out uncoded: the chat vault re-guessed the column as a measure | tiers saved with the choice | io 56b0c4cf, lockstock 564568bf |
| corpus | Headings typed in chat were coded ('SHGs formed' -> VALUE_034, 'State Code' -> 'PLACE_003 Code') | identifiers shielded; a longer hidden value still wins | io 56b0c4cf |
| corpus | A UUID segment passed the Aadhaar check; coordinate decimals looked like phones | digit IDs only as whole tokens | io 56b0c4cf |
| corpus | Shown values ('Thane', 'Monsoon', site names) coded by the name detector in chat | detector skips shown values, and hits inside them | io cc565696, 111f46d4 |
| synthetic | Names under नाव/नाम/ಹೆಸರು/பெயர் headings and ALL-CAPS names not suggested | Indian-language headings, title case for the model, backstop | io 9022818c |
| corpus | Preview 36 s, io_read 25 s on a 16,000-row file: one regex of 49,000 values rebuilt 7 times | index by first word, grows with the vault | io e39e8f48 |
| corpus | A hidden id shaped like a code ('pay_86289291552') went out as it was | only this vault's codes pass through | io 111f46d4 |
| chats | A hidden 'Role' cell matched the request's "role" key: every message refused | protocol keys are structure, not content | io 4b351da4 |
| chats | A typed file name set off the "is this private?" question | file names are identifiers | io 4b351da4 |
| corpus | Checking a wide sheet took 10-17 s, one web call after another | columns classified eight at a time (same answers) | io fc181946 |
| bench | The bench hid every suggested column; the page shows quasi-identifiers | one `review_defaults` for both | lockstock a4196731 |

## Numbers so far
- Corpus, committed code -> round 2: files with failures 82 -> 43; leaks 9 -> 2 (both false alarms of the check);
  coded identifiers 24 -> 0; overcoding 57 -> 16 (mostly intended: hidden values inside shown cells).
- Synthetic: workbooks with failures 87/150 -> 28/150; name column suggested 71% -> 87% (explicit headings 56% ->
  100%).
- Matcher: 0 differences against the old one over 35,455 texts from 60 corpus files.
- Chats (DeepSeek, real gateway): pilot 10/10 correct; batch 2 50/54 (the 4: a question-generator bug, the file-name
  question, two refused chats; all fixed). Median 4.75 s and 4 model calls. Spend so far $0.06.

## Seen, not fixed
- Names as column headings (attendance by person) leak through io_read: 32/32 synthetic cases. No real corpus file
  has the layout. Documented in docs/LIMITATIONS.md; a design is in the morning handoff.
- Single-word names under 'Col 1' headings: ambiguous without a heading. Documented.
- io_read on a 130,000-row file still takes ~10 s (coding every row).
