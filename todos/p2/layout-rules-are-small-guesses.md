# P2: sheet layout is a pile of small rules

`gateway/layout.py` now guesses a sheet's shape with several small rules, each added for a file we saw:
- a row that repeats the heading row is dropped (every filled cell equals its heading, ends' spaces and full stops
  ignored, at least two cells);
- a number column with a few labels without digits is numbers, the labels empty in SQL (at most max(3, 10%) labels,
  numbers 3 to 1);
- rows at the bottom are a separate block when the main columns are empty, labels sit in 2 or 3 number columns, or
  the file's formulas say they total the rows above; blocks part where filled columns overlap under half;
- computed columns and totals rows from formulas (80% thresholds).

Each one is measured on the corpus (344 layouts) and makes no wrong call there, but the owner's point stands: tiny
rules make it brittle. Each threshold is a cliff, and the rules interact (dropping repeated headings changes which
columns have labels, which changes which rows look like a block).

Known misses: a repeated heading with other case or wording, or with renamed duplicate columns (`Total_2`); tables
side by side (the field-data workbook's Read me tab); a second table in the middle of a tab; a heading row repeated
with one cell.

Directions, before adding any rule: stop adding rules per file. If misses matter, replace the row rules with one
measure (how far a row's filled columns and value types are from the table's usual row) and let the review page show
the guess for the person to confirm, as blocks do now. Keep the corpus scan (`bench/out/corpus.jsonl` plus
../idli-bench) as the check that a change makes no new wrong calls.
