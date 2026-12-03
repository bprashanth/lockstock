# 2026-12-03 20:55 IST - Regex Split, Standard openpyxl Merged Headers, Non-English direct_id Fix, and Redaction Benchmark

## Summary
Completed a root-cause sweep across `../io` (`acumen_v0`) and `lockstock` (`master`) driven by live testing on `field_visits_q3.xlsx` and `lipok.xlsx`, and built a reusable benchmark + overnight agent handoff:

1. **GLiNER `detected_class` wired into `column_tier()` (`../io/desktop/lib/privacy.py`, `gateway/ioservice.py`):**
   - `_suggest()` passes `classify_columns()`'s entity class (`person_name`, `bank_account`, `village`, `dob`, etc.) into `column_tier()`, removing reliance on hardcoded column headings alone.

2. **Fixed 2-decimal synthetic float infinite loop (`gateway/ioservice.py`):**
   - `model_frames()` previously resolved synthetic float collisions with `x += 0.0001; x = round(x, 2)`, which looped forever on 2-decimal measures (`Weight (kg)`) until Cloudflare timed out with HTML (`Unexpected token '<'`).
   - Replaced with `step = 1 if ints else 10 ** (-dec_places)` and a bounded loop, plus JSON error responses on `Content-Type: application/json` requests.

3. **Root-cause regex split (`../io/desktop/lib/privacy_engine/detect.py` & `columns.py`):**
   - Split unconditional `HARD_REGEXES` (`email`, checksummed `aadhaar`, `pan`, `ifsc`, `upi_id`, `phone`, `vehicle_number`, `voter_id`) from `CONTEXT_REGEXES` (`gps`, `dob`).
   - Plain dates (`Visit Date`, chat date ranges) and explicitly shown GPS coordinates are never silently rewritten into `DOB_001` or `GPS_001`. `dob` only fires when the heading indicates birth (`dob`, `birth`, `born`, `janma`).

4. **Standard `openpyxl` merged multi-row Excel headers (`../io/desktop/lib/filekit.py`):**
   - Added `_load_xlsx_with_merges()` and `_compose_headers()` reading `ws.merged_cells.ranges` to fill spanning header merges, extend vertical header merges (`A3:A4 = "Block"`), skip single-cell full-width title banners, and compose `Parent / Child` names (`Farm Inputs / pesticides / Expense per year`).
   - Verified on `lipok.xlsx`, `school_attendance_nested.xlsx`, `nutrition_review_side_by_side.xlsx`, and `household_survey.xlsx`.

5. **Non-English `direct_id` never becomes synthetic (`gateway/ioservice.py`):**
   - `model_frames()` now checks `column_tier == 'direct_id'` (in addition to English heading regexes) so Marathi `मोबाईल नंबर` and any other non-English phone/ID column stays coded instead of turning into a synthetic number.

6. **UI navigation (`gateway/ioservice.py`):**
   - Always render `<- Files` on the review top bar and a styled `<- Back to files` button (`a.btn.go`) on every done screen (both brand-new uploads and edits).

7. **Benchmark harness & overnight agent handoff:**
   - Added `scripts/bench_redaction.py` (7 adversarial synthetic Excel/CSV cases + deduplicated real corpus scanner `--scan-dirs ../io ../totalrecall`).
   - Wrote overnight review, benchmark, and Claude Desktop E2E testing handoff: `handoff/2026-12-03-overnight-review-and-benchmark.md`.

## Verification
- `lockstock`: `.venv/bin/python -m unittest tests/test_gateway.py` -> **33/33 passed**.
- `../io/desktop`: `.venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py -q` -> **124/124 passed**.
- `scripts/bench_redaction.py --scan-dirs ../io --max-files 6` -> **13/13 passed, 0 failures**.
- Live gateway restarted on `127.0.0.1:8871` (`/health` -> `{"ok": true}`).
- Visually verified merged 3-row header Review + Preview screens in Chromium (`~/lockstock-data/shots/2026-12-03-merged-headers/01..02*.png`) and new-file Done screen `<- Back to files` button (`~/lockstock-data/shots/2026-12-03-ui-polish/07-new-file-done-back-button.png`).
