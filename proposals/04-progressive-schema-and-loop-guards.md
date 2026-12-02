# Proposal 04: Progressive Schema Discovery, Loop Guards, and Observability

## Problem

Even with clean redaction, four lockstock-level bottlenecks made multi-sheet workbooks painfully slow and fragile compared to stock Claude Desktop:

1. **`io_files` (`GET /datasets`) called `ws.describe(ds)` and threw the result away (88.8 s wasted).**
   - `ioservice.py:906` called `status(ws, ds, ...)` - which builds the full 18-sheet profile - just to extract `dataset`, `file`, and `approved`.
2. **`io_read` dumped 120,598 chars for an 18-sheet workbook and was uncached (86.0 s wasted + Desktop spill).**
   - Claude Desktop refused the 120 KB tool result as over its token limit, saved it to disk, called `count_tokens`, and forced the model to spend 5 `Read` + 2 `Glob` turns just to discover table names.
3. **Opaque SQL errors and no loop breaker.**
   - DuckDB's `CatalogException: Table with name NAME_1237 does not exist!` gave the model no list of valid tables and no hint that `NAME_1237` was a privacy code, allowing 56 identical retries.
4. **Blind observability & `UsageTap` bug.**
   - `gateway.jsonl` logged `/mcp` with no tool name, no duration, and no error status.
   - `UsageTap` lacked a `.closed` attribute, throwing `AttributeError` into `gateway.out` on every `/v1/messages` request.

## Design

### 1. Fast `io_files` & Cached `describe()` (`gateway/ioservice.py`)
- Add `status(ws, ds, user, base_url, include_schema=True)` (default `True` for `GET /io/datasets/<ds>`, `False` for `GET /io/datasets` listing).
  - `io_files` now returns `{dataset, file, approved, sheets: [...table_names...], review_link}` in **<5 ms** without touching pandas or `describe()`.
- Cache `Workspace.describe(ds, tables=None)` inside `Workspace._cached` keyed by `(('describe', tuple(tables or ())), ds)` - automatically invalidated whenever `privacy.json`, `vault/session.json`, or `meta.json` changes.

### 2. Progressive Two-Level `io_read` (`gateway/ioservice.py` + `gateway/hosted_mcp.py`)
- Extend `io_read` tool input schema with an optional `tables: list[str]` parameter (backwards compatible: calling `io_read(dataset=ds)` with no `tables` still works).
- Behaviour of `Workspace.describe(ds, tables=None)`:
  - **Small workbooks** (≤ 3 sheets and ≤ 40 total columns) or when **`tables` is explicitly specified**: return the full rich description (columns with `excel_column`, `coded`, `synthetic`, `numbers`/`text`/`empty`/`distinct`/`values`/`min`/`max`, and 5 `sample_rows`) - preserving 100% compatibility with all existing tests and single-sheet CSVs/workbooks.
  - **Large multi-sheet workbooks** (> 3 sheets or > 40 total columns) when `tables` is omitted: return a **compact catalog** (<12 KB) containing, for every sheet: `sheet`, `table`, `rows`, `columns` (compact: `name`, `excel_column`, `coded`, `synthetic`), plus `summary_only: true` and a clear note: *"This workbook has N sheets. Pass tables=['table_a', 'table_b'] to io_read to inspect column profiles and sample rows for the sheets you need, or query any table directly with io_execute."*
- Result: Desktop **never** spills `io_read` to disk; the model sees all 18 table names and column names in 1 instant call (<0.5 s) and drills into only the 1-2 sheets relevant to the question.

### 3. Self-Healing Schema-Aware Errors & 3-Strike Circuit Breaker (`gateway/ioservice.py` + `gateway/hosted_mcp.py`)
- In `ioservice.api` error handling for `datasets/<ds>/query`:
  - List the dataset's valid `table_names = [table_name(s) for s in ws.sheets(ds)]` (unmasked - catalog metadata!).
  - If the error is a `CatalogException` (table not found):
    - If `TOKEN_RE` matches a code in the error message (e.g. `NAME_1237`), return:
      `CatalogException: Table "NAME_1237" does not exist. Note: NAME_1237 is a privacy code, not a table name. Available tables: [...]`
    - Otherwise append `Available tables: [...]`.
  - If the error is a `BinderException` (column not found):
    - Include the available column names for any table referenced in the query (unmasked).
- **3-strike loop breaker** in `hosted_mcp`:
  - Track recent `(user, dataset, normalized_error)` failure counts per workspace (reset on any successful query).
  - On ≥ 3 consecutive failures with the same error signature, append a clear directive:
    `LOOP DETECTED (repeated N times): Stop retrying this broken query. Use only exact table/column names from Available tables/columns above, or answer the user now with the data you already have.`

### 4. Structured Timing Logs & `UsageTap.closed` Fix (`gateway/gateway.py`)
- Add `closed` property (delegating to `getattr(self.raw, 'closed', False)`) to `UsageTap`, eliminating the thousands of `AttributeError` tracebacks in `gateway.out`.
- Record `duration_ms` on every `gateway.jsonl` entry, and for `/mcp` calls record `rpc_method`, `tool`, `is_error`, and `error_kind` (never logging arguments or private values).

## Verification Plan
- Unit tests in `tests/test_gateway.py`:
  - `io_files` does not invoke `describe()`.
  - Large multi-sheet workbook returns compact `io_read` catalog (<15 KB, `summary_only: true`), and `io_read(dataset, tables=[...])` returns full profiles + samples.
  - Querying a bogus table or code (`FROM NAME_999`) returns available table names and explicitly flags the privacy code; 3 identical failures trigger the loop-breaker message.
  - `gateway.jsonl` logs `tool`, `duration_ms`, and `is_error` for `/mcp` calls; `UsageTap.closed` works without raising.
- Benchmark on a scratch copy of the tester's 18-sheet workspace: measure `io_files` and `io_read` cold/warm latency before vs. after.
- Real Desktop end-to-end tests with screenshots (both a synthetic workbook and a multi-sheet workbook modeled on the tester's scenario).
