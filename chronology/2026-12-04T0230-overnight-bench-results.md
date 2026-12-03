# 2026-12-04 about 00:00 to 02:30 IST: overnight bench, second half and results

Follows [2026-12-03T2355](2026-12-03T2355-overnight-bench-checkpoint.md). Same request: search for weaknesses, fix at
the root, grow the harness, stop when fixes stop being real. The morning summary is
[handoff/2026-12-04-overnight-results.md](../handoff/2026-12-04-overnight-results.md).

## What the second half found
| Found by | Weakness | Fix | Commit |
|---|---|---|---|
| tier 2 chats | The model wrote FROM <file name> for a CSV (table 'csv') and lost a step (5 of 63 chats) | file name works as a view of csv | lockstock e98902b8 |
| corpus | A shown 'Yerawada Ward' lost its 'Ward' to a heading 'ward'; the detector then coded 'Yerawada' | longer shown values beat headings | io d0a8e3c9 |
| corpus | A 'PAN' column was tier direct_id but shown by default (three heading rules disagreed) | hide by tier when the tier is solid | lockstock eb6a8195, narrowed in d1419925 |
| real Desktop review page | Hindi notes with names and phones shown by default | sentences counted by spaces; an ID inside notes is enough | io 1e916399 |
| real Desktop | 'publish' and 'small' asked about as parts of hidden product names | ordinary lower-case words are not asked about | io 2275ea3f |
| real Desktop | 'Farmers trained' (counts) hidden as codes after eb6a8195: the model could not rank villages | counts under people words are measures | io 5feb5f70 |
| real Desktop | 'Indicator' phrases hidden as names; 'No. of HH' as an ID heading | Title Case is the name model's call when it ran; 'no'/'number' alone with short values is a count | io a69060eb |
| corpus, over-hidden check | eb6a8195 also hid record ids (V001) and words under *_id/*_name ('revenue', 'base'), which then entered the chat hunt | tier rule needs a credential heading or a person heading over names | lockstock d1419925 |
| tier 2 chats | 'Jan Dhan' from a shown _lists column asked about as a person | shown values include lookup sheets | io 01ab8e46 |
| corpus | 'Disha, Ward 02' (two shown values) tagged as one address | a hit made only of shown values is left alone | io cd21afc4 |

One of the night's fixes caused a regression (eb6a8195 hid count columns and record ids). The real Desktop run found
the first; the new over-hidden check and a before/after count of hidden columns found the second. Both are fixed at
the root (column_tier, and a narrower rule), not by reverting.

## Harness additions
- Over-hidden check (small counts hidden by default), join check on linked sheets (a join on a hidden key must match
  the real join), Indian-script notes, numeric and code-shaped IDs, names as headings.
- Two-turn chats: the first answer's value typed back in the second question.
- The checker accepts number words and the count of values folded for case and spacing (codes are per folded value,
  so 'Upper Manamboli' and 'Upper\nManamboli' share one; the model's 13 for 14 is that, not an error).

## Real Desktop (tier 3, `e2e` on :50, files shared through the browser drop page)
| Run | File | Asked | Result |
|---|---|---|---|
| A | the 18-sheet workbook from the 2026-12-02 tester chat | which area has the most VLEs | 58 s, 8 model calls, 0 tool errors: Odisha 344 of 948, Balasore 159: all match pandas. Was about 40 minutes |
| B | krishi MIS (6 monthly sheets, drifting headings) | top village by farmers trained, dashboard, export | first try 16 min and could not rank (counts coded); after fixes 50 s with dashboard and export, 0 tool errors. Wadgaon 181, monthly totals 368/358/317/295/329/411 = 2,078, export rows match |
| C | synthetic Marathi workbook, visits sheet keyed by hidden phones | village with most visits | 25 s: Velhe 21, full ranking right, 60 of 60 visits matched through codes |
| D | visits with GPS, DOB, weights | average weight per village, visits per month, map dashboard | 44 s: all averages and months right; map and charts render with real values |

Wire audit after the four runs: 3,321 hidden values from the four files against 218 forwarded requests, no leak (5
flags, all explained: multi-line cell fragments, a word inside a heading, a word inside the file name).

## Final numbers (committed code at 01:00 IST against the frozen code from before the night)
- Corpus, 344 layouts: files failing 82 -> 13 (11 of them only time budgets); leaks 9 -> 0; coded identifiers
  24 -> 0; overcoding 57 -> 2 (an organisation's PAN in a shown column, coded on purpose; one fixed afterwards).
- Synthetic, 150 workbooks: failing 87 -> 20; planted leaks outside the two documented limits 24 -> 0; overcoding
  52 -> 0; must-stay values coded 24 -> 0. Name column suggested 71% -> 87% (explicit headings 56% -> 100%).
- Synthetic, 160 newer workbooks: every failure is one of the two documented limits; 51 of 51 joins on coded keys
  match the real join.
- Chats with DeepSeek: 233 across the night. Final batch 48/49 single questions right (the one: fixed afterwards),
  25/25 two-turn follow-ups; median 5 s and 4 model calls. Spend $0.19 of the $10 budget.

## Not done
- Names as column headings (todos/p1), single-word names under 'Col 1' (documented), long and wide files still over
  the time budgets (todos/p2).
- codex and cursor's agent were not used: the generator and checks were quicker to write directly.
- The live gateway was restarted about ten times during the night to pick up fixes.
- Nothing pushed.
