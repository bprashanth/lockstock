# 2026-12-01 about 20:50 to 21:40 IST: CSVs from Excel on Windows, and adding many files or a folder

Follows [2026-12-01T1900](2026-12-01T1900-desktop-benchmark-runs.md). The owner, on their laptop:
- dropping their restoration CSVs (`regen_data.csv`, `Resto_site_info.csv`) showed
  "Checking the file failed. Drop it again…";
- the drop page took one file at a time; asked for several at once, or a folder as in old io's "sheltered" folders,
  with a confirmation when a folder holds many spreadsheets;
- asked whether redaction runs on every kind of file, and suggested Excel/CSV only, other files passing through.

## Why the CSVs failed
They are Windows-1252, not UTF-8 (byte 0xFC is "ü", 0xA0 a non-breaking space): what Excel's "Save as CSV" writes
on Windows. io's reader assumed UTF-8. The error is a `ValueError`, which the page handler answers as "Not found",
so the drop page could only say the check failed. Their three uploads (`regen_data`, `species_traits`,
`tree_data`) all failed the same way. I ran the check on them on this machine and printed only shapes, timings and
the error; no cell values.

## Fixed
- **io** (`acumen_v0`, not pushed): `filekit.csv_encoding` tries UTF-8 (with or without Excel's byte-order mark),
  then Windows-1252, then Latin-1, which takes any byte. `raw_sheets` and `maskcopy` use it. The owner's three
  files now open: 247, 600 and 3,430 rows, checked in 5, 4 and 10 s. io desktop tests: 307 pass.
- **A file that isn't a table** is refused at upload with "IO couldn't read it as a table" and not kept, so Claude
  never lists it. Old `.xls` files are refused with "save it as .xlsx" (io has no `.xls` reader installed; the page
  used to accept them and fail later).
- **Several files or a folder** (`drop_page`): choose several files, drop several, drop a folder, or "Choose a
  folder instead". Only `.xlsx`, `.xlsm` and `.csv` are added; other files are counted as skipped. Above 5
  spreadsheets the page asks "Add N spreadsheets? … You review each one before Claude sees it."; at most 100 at a
  time. Each is uploaded and checked in turn, then a list shows each file (couldn't read, already shared) with
  **Review N files**. Each review opens the next by itself ("file 3 of 6"); the queue lives in the browser tab
  (`sessionStorage`), so the server hands out no link to another file.
- **A hidden column's reason** read "nothing that identifies a person found" when io's scanner hid it (most cells
  look like names). It now says so.
- Test 23: a Windows-1252 CSV opens, reads right and still codes its hidden column; a broken workbook gets 422 and
  isn't listed; `.xls` gets 415; the page after a review continues the queue. Fails without the io change. 23 pass.

## Checked like a person
- Browser through `silo.idli.cc`: a made-up field-work folder (two Windows-1252 CSVs with ü/é/non-breaking spaces,
  io benchmark files `anc4_coverage.csv`, `maternal_health.xlsx`, `school_attendance_nested.xlsx`,
  `nutrition_review_side_by_side.xlsx`, a broken `.xlsx`, an old `.xls`, a PDF and a text file in a subfolder).
  A fresh person: the confirmation came up for 7, all checked in 6 s, six reviews in a row. The same folder again
  for the `e2e` person: every file "already shared". Shots 129–132.
- Desktop (`e2e`, DeepSeek under the Sonnet name): "Joining regen_data and Resto_site_info on Site, total Count
  per site Type? In Restored sites, which species has the highest total?" Right in 66 s (8 model calls): Restored
  1,282, Benchmark 903, Naturally regenerating 380; Cullenia exarillata and Syzygium cumini tied at 191, both named.
  Species, forest and surveyor names were hidden: none of them is in what was sent to the model, while visible
  values are. Shots 133–134.

## Answered, not changed
- **Which files are coded:** only Excel and CSV files added through IO are reviewed and coded. Lockstock doesn't
  try to code PDFs or images: in protected mode it withholds them from the model entirely (an image or a PDF in
  the chat is replaced by a note). Letting them pass to the model as they are would be a one-line change and a
  privacy decision, left to the owner.
- New P1 example: the heading rule hides `acc_name` and `Forest_name` (species and site names) because of "name".

## Not touched
silo, Cloudflare, Docker Hub. Nothing pushed. The live gateway was restarted with these changes. A test person
`fieldtest` was made for the folder run.
