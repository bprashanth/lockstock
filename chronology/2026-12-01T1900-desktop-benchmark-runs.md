# 2026-12-01 about 19:00 to 21:30 IST: benchmark runs in real Desktop; four slowdowns found and fixed

Follows [2026-12-01T1800](2026-12-01T1800-owner-laptop-run-slow-and-confusing.md). The owner asked for:
- a `todos/` folder, with "what counts as distinctive" as P1 (no visible-column rule yet);
- runs in the real Desktop app, checked like a human with screenshots, on my own and their Excel files, io's
  simulations and io's benchmark cases;
- checks that answers are right, it's fairly quick, it doesn't loop, and the links work. "Make it robust".

## Setup
- Stock Desktop on Xvfb :50, with a fresh test person `e2e` going through `silo.idli.cc` and Cloudflare, exactly
  as a laptop does. DeepSeek V4.1 Flash answers under the Sonnet name.
- **New harness:**
  - `tests/desktop/turn.sh` types a turn, approves publish prompts, waits until the gateway goes quiet, and records
    seconds, model calls and tool calls;
  - `tests/desktop/open_mini.py` opens the newest dashboard at its public link.

  `drop_and_share.py` now waits through the new drop page progress. The person's steps go through the public
  drop page.

## Runs (all answers checked against the benchmark answer files or computed from the file)
| Run | File | Turns | Result |
|---|---|---|---|
| 1 | `dev-xlsx-health-001` (2 sheets) | 4 + done | All correct: coverage 68/72/75, 75/78/80, 60/63/66; postnatal +5.0 / +3.0 pp; export right and downloadable. Turns 14, 45, 41, 41, 9 s |
| 2 | `dev-xlsx-headers-001` (merged headings, stacked tables) | 4 + done | Values right (secondary girls 2023: 73 vs 66, gap 7.0). Cited cells wrong (E8 for E15): fixed, see below. The table title in the hidden Block column showed as a fourth "block" |
| 3 | `dev-xlsx-regions-002` (side-by-side tables) | 4 + done | Right (2023 gap 8 pp screening, 10 referrals); cells now real (C5:C7, G5:G7); export reproduces rows 4-6, columns A-G |
| 4 | `students_2025_26.xlsx` (names, phones, Aadhaar) | 2 + done | Right (7B, 106.78, 23; 4B next; school 110.92; spotted 302 distinct names in 320 rows). Wire audit: 0 of 622 private values in 76 requests. "done" took **555 s**: found and fixed below |
| 5-7 | owner's `camera_trap_data.xlsx` | dashboard | 365 s → 378 s (after two fixes, more exploration) → **171 s** after the third. Dashboard numbers match; real event names restored |

## Found and fixed
1. **The vault was rewritten on every request, unchanged**, and each rewrite made io's proxy re-mask the whole
   conversation (21 s for 31 messages). Lockstock's new query cache and the proxy kept setting each other off.
   io `92f5a23c`: save only on change; a new `LINK_` code keeps the mask cache. Test fails without it.
2. **The leak check recompiled every vault value's pattern for every string** (re's cache holds 512; the vault had
   2,233): 50-110 s per request. io `b9448912`: build once per request, one combined search, per-value only on a
   hit. Identical results on 352 strings (118 planted leaks caught by both); 111 s → 1.7 s.
3. **Fuzzy matching rebuilt difflib's analysis 896,000 times per page.** io `85b1572f`: one matcher per value.
   Identical output on 117 texts, 1.8× faster.
4. **Cells were cited by IO's row positions, not Excel's.** io's reader already kept the real rows and columns;
   tables now carry `_row`, and `io_read` gives each column's `excel_column` (test 22).
5. **DeepSeek spent a query per column** ("SELECT x, count(*) GROUP BY x", 46 queries). `io_read` now gives each
   column's distinct count, its values with counts when there are 12 or fewer, and min/max for numbers, all from
   the coded copy. Queries 46 → 21, dashboard 378 → 171 s. Test 08 (nothing private in `io_read`) covers it.

io's tests: privacy/proxy/minisql/unmask 113, codex proxy 34, desktop 307 pass (`test_chromeprofiles` fails with
and without these changes). Lockstock's 22 gateway tests pass.

## Seen, not fixed (todos/)
- P1 "distinctive": a computed average (0.5032) went out as `GPS_008`; a hidden title row became a fake block.
- P2: codes in the thinking summary and in Desktop's tool-call labels.
- P2: masking a long conversation from scratch still costs about 22 s (after a restart or a new file).
- **Cloudflare injects its analytics script** into the private pages. Our page policy blocks it, but it should be
  switched off for `silo.idli.cc` (owner's Cloudflare setting).
- The review page says a district column "identifies someone" (io's reason wording for place headings).
- The remaining time is DeepSeek itself: 10-20 s per step, and about 100 s to write a 12,000-15,000-token page.

## Secrets in screenshots
Shots 115-128 show the test person `e2e`'s drop and dashboard links on synthetic and test data. They were rotated
before commit; an old dashboard link returns 404.

## Left running
The gateway, with all fixes. Desktop on :50 on the `e2e` config (library entry "IO via silo.idli.cc"). Nothing
pushed.
