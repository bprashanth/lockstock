# P2: long and wide files are still slow to check, preview and read

After the 2026-12-03/04 fixes (value index instead of one regex, columns classified 8 at a time), the corpus still
has 12 of 344 files over budget (check 5 s, preview 1 s, io_read 2 s):
- **Long files** (16k-130k rows): io_read 4-11 s and preview 2-6 s, spent coding every row of hidden columns in
  `model_frames` (and the free-text pass in `pseudonymise_frame`, whose `known_regex` is still one alternation).
- **Wide files** (110-150 columns): checking 7-11 s, the name model called per column window.
- **A01_2011.xlsx** (20k rows, census): all four steps over budget.

Directions: code hidden columns by unique value (most hidden columns repeat values), move `known_regex` to the
KnownIndex, cache `model_frames` on disk per dataset+choice, and run suggestions in the background while the drop
page shows the list (the person rarely reviews the widest sheet first).
