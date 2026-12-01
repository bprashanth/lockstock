# 2026-12-01 about 17:00 to 18:00 IST: the review page looks like io's, with Preview and remembered choices

Follows [2026-12-01T1230](2026-12-01T1230-public-address-behind-cloudflare.md). The owner:
- imported their own file on their laptop through `silo.idli.cc/lockstock`. Desktop warned that the header
  `cf-access-client-secret` "looks like a credential" and suggested a helper script. It was only a warning: the
  import went through and the flow "works great". I advised against the helper script for now: the file holds
  other secrets anyway (the IO key, the MCP link), and it would need a script on every laptop;
- asked for the review page to look like the old io review screen (an Excel-like grid, grey and orange, hide a
  whole column, preview the coding);
- asked how Claude finds a file added before the question, and whether io's way of not re-coding the same files
  could be reused.

## Done
- **Where the look came from:** io's own review sheet, still in `../io/app/io/ui/index.html` (its colours, the grid,
  orange hidden columns with "why:" under the heading, Preview / Back / Cancel / "Looks right"), and the 09-14 shots
  in `../io/benchmarks/runs/2026-09-14-io-codex/drive-walled/` (05, 06). I didn't need to run an old release.
- **The review page** (`gateway/ioservice.py`):
  - the file as a grid, with column letters, row numbers, and one tab per sheet;
  - the first 100 rows, with a note when there are more;
  - a click on a column heading or letter hides or shows it;
  - the button stays **Share with codes**, because the docs and Claude's tool text use that name.
- **Preview:** a JSON POST to the same secret link returns the first 100 rows of every sheet as the model would get
  them. It uses `model_frames` (with a new `preview=` mode) and `mask_value`, so it's the same code path as the real
  view, on a scratch copy of the vault whose path is cleared so it can never be saved. Changed cells are orange.
  Test 19: nothing private in the preview, a column shown again comes back as it is, and no `.json` in the
  workspace changes.
- **Remembered choices:** on approval, each sheet's layout key (a hash of its sorted, lower-cased column names, as
  in io's `header_key`) is stored in the dataset's `meta.json`. A later file with a sheet of the same layout starts
  with that person's earlier choices ("you hid it last time"); other layouts get our suggestions. Test 20 fails
  without it.
- **The drop and done pages** use the same dark style.
- **Checked in a browser:** a second gateway on port 8872 with its own data folder in the scratchpad, driven by
  Playwright with `household_survey.xlsx` and `students_2025_26.xlsx`. Clicking hid Gender and showed Village, and
  the saved choice matched. Shots 106–112; 110 was taken before the row-number fix in 111.
- The live gateway was restarted with the new page. All 20 gateway tests pass.

## Found
- **Preview made an old problem visible** (shot 109): the Assessment sheet's second table, shifted one column
  left, puts 292 class labels ("5A") in the hidden Student Name column. They become `NAME_5xx`, and so does every
  "5A" in the visible Class columns. Nothing private leaks, and answers come back right because codes are
  consistent. But SQL the model writes against a coded class (`WHERE Class = 'NAME_558'`) would find nothing on a
  sheet where Class is visible. Already listed in events.md's rough edges; not fixed here.
- **Hidden number columns look odd in Preview:** dates become plain numbers (24220876), and some made-up Aadhaar
  numbers are negative, because the made-up range is widened by 20% either side. That is what the model already
  got; the preview just shows it.
- **Row numbers didn't cover the cells when scrolled sideways.** Fixed (opaque, fixed-width gutter; shot 111).
- `pkill`/`pgrep -f` with the serve command in the pattern again killed my own shell once. The live gateway was
  unaffected.

## How a file is found (answered in chat)
- Each person has their own workspace. A dropped file's id is the first 12 hex characters of the SHA-256 of its
  bytes. The same file dropped again is the same dataset, with the same link, approval and codes; it is never
  coded twice.
- Claude finds files with `io_files` (every file the person added, newest first, and whether it's approved), so a
  file dropped before the question is found.
- But `io_add_file`'s text told Claude to hand out a drop link whenever a file was wanted, so it might ask for a
  file that was already there. Dropping it again is harmless (same bytes, same dataset, "Already approved"), but
  it's a needless step. `io_files` and `io_add_file` now say to check the list first (hosted MCP; the local MCP
  opens files by path instead). This is a tool-text change, not yet tried with a model.
- Codes come from one vault per person (`vault/session.json`), keyed by the normalised value. The same name gets
  the same code in every file. It is a lookup table, not a hash.

## Not touched
- io's code, silo, Cloudflare, Docker Hub. Nothing pushed.
