# 2026-12-01 about 18:00 to 19:30 IST: the owner's own laptop run, and why it was slow and confusing

Follows [2026-12-01T1700](2026-12-01T1700-review-page-like-io.md). The owner ran Desktop on their laptop (DeepSeek
V4.1 Flash under the Sonnet name) with two of their own test files, `field_vars_indicators.xlsx` and
`camera_trap_data.xlsx`, and reported:
1. after choosing a file on the drop page, a minute or two with no feedback;
2. "help me visualise this in a dashboard" took about 6 minutes, then 8+; Desktop showed "io_execute Failed" and
   "camera_trap_dashboard.html Failed", and the model said "The Edit tool isn't matching on those lines";
3. pressing the publish confirmation twice;
4. the dashboard showed "Could not load the dataset… Failed to fetch";
5. and asked whether DuckDB in the middle overcomplicates it compared with plain back-and-forth with the model.

I read their gateway log and the coded copy of the conversation (`ccproxy-wire`, what the model saw) on the DGX.
Their screenshot and file paths were on the laptop, not here.

## What happened
- **The minutes went to:**
  - 34 `io_execute` calls in a row, each about 3 s. Every call re-read and re-coded the 5,000-row workbook (2.4 s
    of 3.1 s), so about 2 minutes in total;
  - DeepSeek writing a 10,000-token page three times (a local Write, a full rewrite, then `io_publish`) at about
    a minute each;
  - its thinking.

  The two "io_execute Failed" were ordinary SQL errors the model corrected: a wrong column name, and a cast of a
  coded date.
- **"a" became `PLACE_001` everywhere.** In the first file a hidden "Block code" column held `a`. io's free-text
  check matched every word "a", in Claude's messages and in its own JavaScript, so `(a,b) =>` came back to it as
  `(PLACE_001,b) =>`. Its Edit calls then quoted text that wasn't in the file, which is the "Edit tool isn't
  matching" and the "Failed" on the .html.
- **Two dashboards.** The model published to IO (`LINK_003`) and also saved the page locally and showed it with
  Desktop's file card. The owner opened the local file, whose relative `./data/<dataset>.json` fetch can't work
  from disk. The IO link works: I opened it headless, and Elephant 1,264, Leopard 1,261 and Tiger 1,170 match the
  queries. The owner: "ah i see both, hence the confusion"; "if it needs to be different it should be different".
- **The drop page:** a cold scan of every column of the camera file took 18 s on the server (0.7 s once cached),
  plus the upload. On the live run it may have been slower; the gateway keeps no page timings. Either way, nothing
  on the page moved.
- **Publish confirmation:** our config sets `io_publish` to "ask". The owner's first run asked for a local Write
  and then the publish, so two prompts are likely; what the "2" on the button means wasn't seen from here.

## Fixed
- **io** `6ade3d6c` (`acumen_v0`, not pushed): `matched_in_text` no longer matches one- or two-letter values in
  free text, in line with `known_regex`'s existing three-character floor. Cells of hidden columns are still coded.
  The test fails without the fix. io's privacy and proxy tests (112), codex proxy (34) and desktop tests (307) pass.
  `test_chromeprofiles` fails with and without the change (it drives Chrome).
- **Queries:** the coded copy and the vault are kept per dataset until a choice, the vault or the approval
  changes. Measured on a copy of the owner's workspace: 3.1 s for the first query, 0.12 s after. Test 21 checks
  that a changed choice is never served stale.
- **The drop page:**
  - an upload progress bar;
  - then "Checking every column for names, phone numbers and IDs… Ns", with a moving bar;
  - a warning on leaving mid-way;
  - the review page is fetched in the background, so it opens at once.

  Shots 113–114 (upload slowed to 120 KB/s). "Share with codes" now disables the buttons and says it's working.
- **No local files:** in protected mode the gateway no longer offers the model `Write`, `Edit`, `NotebookEdit`,
  `present_files` or Desktop artifacts. Whatever they make holds codes, not real values, and Desktop shows it as
  the result. The model is told results go out as an answer, an `io_publish` link or an `io_export` link. Test 05
  is extended.

  A real request through the live gateway, whose history used `Write` but whose tool list no longer had it, was
  accepted by idli-remote (DeepSeek), and the model said it would give an `io_publish` link. Not yet tried against
  Claude itself.
- **Tool text:** `io_publish` says to pass the page straight to it and to give only the link. `io_files` and
  `io_add_file` say to check the list before asking for a file.
- The owner's drop link was pasted into the chat with me, so it was rotated; the old one returns 403. The live
  gateway was restarted with all of this.

## On "is DuckDB overcomplicating it?"
Answered in chat. The time and the confusion came from re-coding on every query, a masking overcatch, a model that
rewrote the page three times, and a duplicate local file. None of them came from having SQL in the middle. Without
it, the model would have to read every coded row in its context: 5,000 image rows is hundreds of thousands of
tokens, and counting by reading is unreliable. The dashboard is live with real numbers only because IO holds the
data. A cheaper middle path for small sheets (all coded rows inline in `io_read`) is noted, not built.

## Not touched
silo, Cloudflare, Docker Hub. Nothing pushed.
