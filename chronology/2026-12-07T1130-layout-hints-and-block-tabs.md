# 2026-12-07: layout hints, labels in number columns, blocks below a table as their own tabs

## Asked
Why "hi" took 15 s (first request after four idle days; later ones 1 to 2 s; the log can't split gateway from
idli-remote time). Whether the box can take 10 people (about 30 GB free, the gateway peaked at 410 MB with four
people; swap is nearly full because of the training jobs) and what a person costs (DeepSeek: $0.01 to $0.08 a day of
normal use, $0.33 for a heavy bench day). Then why "help me understand" on lipok.xlsx ran over 5 minutes.

## What lipok showed
67 queries, 11 failed. Sheet2 is 24 households (rows 4 to 27), a totals row and a within/outside-village split in the
same columns (28 to 30), then a side table in R:S (31 to 53). The labels in rows 28 to 30 made 65 cost columns text, so
`SUM` failed; the model rebuilt `Expenditure` by hand though the file says `=SUM(O4:OK4)`. IO's own time was 17 s of
the 5 minutes.

## Changed (lockstock 5578a96, b9a8d1f)
- SQL: a number column with a few labels without digits (`NA`, `-`, `seed`, a repeated heading) is numbers, the labels
  NULL. Values with digits keep a column text, as before.
- io_read: `computed_columns` and `totals_rows` from the file's formulas (openpyxl; positions only, quoted text coded),
  `other_blocks` below the table, `labels_in_number_columns`.
- Review page: each guessed block gets its own tab (dashed, "?") with a "Separate table" button; its rows are tinted in
  the sheet; labels in number columns are shaded red; row numbers and column letters are the sheet's own. Not
  confirmed: sent as before. Confirmed: its own SQL table (same coding), and it leaves the sheet.
- Standard libraries don't find tables in a sheet (pandas and openpyxl read rectangles; Excel's Tables objects are
  rare in survey exports; Textract-style tools work on page images in the cloud). The file's formulas are the
  library-backed signal; the shape rule (main columns empty, labels in number columns) covers files without them.

- A row that repeats the heading row (every filled cell equals its heading, ends' spaces and full stops ignored, at
  least two cells) is dropped when the file is read, so it never reaches SQL, counts or the review page. Corpus plus
  idli-bench (473 files): 146 rows on 20 sheets, all looked at and all real repeated headings (survey batches, ledger
  pages, a finance template's section headings). The field workbook's 48 repeated rows go and its number columns have
  no labels left. The owner noted tiny rules make this brittle: todos/p2/layout-rules-are-small-guesses.md, and a
  line in docs/LIMITATIONS.md.

## Checks
- Corpus (344 layouts, 438 sheets): blocks guessed on 15 sheets, all looked at: footnotes, Source lines, TOTAL rows,
  a district sub-table, a notes row, a checks row. A first version also flagged 12 real rows with `NA` coordinates;
  missing-value marks no longer count. Labels in number columns on 37 sheets, mostly `NA`, `-`, `NULL` and repeated
  headings.
- The owner's field-data workbook: repeated heading rows in two data tabs are found and their columns become
  numbers; `Density = D{row}/100` found. Its Read me tab has tables side by side, which this does not detect.
- Corpus file checks (tier 0/1): no new privacy or correctness failures; the same 2 files as on 12-05 (80G receipts'
  organisation PAN, icmc small-number IDs). The check now knows labels in number columns are NULL in SQL (it first
  counted those 64 cells as overcoded). 52 files over the time budgets against 11 on 12-05, with io's untouched
  scanner 3x slower: the training jobs keep load at 6 to 7. Not separable from this change on this run; the formula
  read is 0.4 s on lipok and cached.
- Tests: lockstock 37 (new: repeated heading rows); (new: a survey workbook with formulas, totals, labels and a footnote, split and not split).
- Live gateway restarted twice; once my restart command killed itself and the gateway was down for about a minute.
