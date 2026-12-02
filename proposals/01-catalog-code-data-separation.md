# Proposal 01: Separate Catalog (Schema), Code (SQL), and Data (Tuples)

## Problem

In the tester's session, three separate failures stemmed from treating schema metadata and protocol payloads as untrusted user prose:

1. **`count_tokens` poisoned the vault with a table name (`NAME_1237 = "vles"`).**
   - Claude Desktop sent `POST /v1/messages/count_tokens` containing the 120 KB `io_read` JSON inside a single `role: user` text message.
   - `ccproxy.Transformer.outbound` ran `privacy.Scanner` (GLiNER NER) because `i == last_user`, tagged `"vles"` as `person_name`, persisted `NAME_1237 = "vles"` to `vault/session.json`, invalidated the proxy mask cache, and then idli-remote returned `404`.
2. **Catalog queries (`information_schema.tables`) had table names masked.**
   - `Workspace.query()` ran `mask_value()` (which calls full `_redact()` + fuzzy matching) over every cell of every SQL result, turning `innovators` into `PLACE_869` (`"Innovator"` in the vault).
   - `ccproxy` (`proxy_vault`) then turned `vles` into `NAME_1237` on the wire even though `Workspace.vault()` (`active_vault`) had excluded it.
3. **Computed numbers and column names were corrupted.**
   - `mask_value()` ran on SQL aggregates (`avg(uncertainty) = 0.5032` → `GPS_008`) and column names (`"Mobile number"` → `"PLACE_762 number"`, `"Potential number of affiliated organisations"` → `"Potential number PLACE_850"`).

## Design

### 1. Local `/v1/messages/count_tokens` in `lockstock`, Read-Only in `io`
- **`gateway/gateway.py`:** Handle `POST /v1/messages/count_tokens` locally in <1 ms with a deterministic token estimate (`max(1, len(body) // 4)`), returning `{"input_tokens": n}` without calling `ccproxy`, running NER, or hitting idli-remote (which 404s on `count_tokens`).
- **`../io/desktop/lib/ccproxy.py`:** Defense-in-depth for `io` desktop app users too: when `path.rstrip('/') == '/v1/messages/count_tokens'`, run `outbound(obj, readonly=True)` which:
  - Never invokes the remote NER scanner (`scan=False`),
  - Never mints new vault tokens or saves `vault/session.json`,
  - Never invalidates `self.cache` or increments `self.revision`.

### 2. Workspace Schema Allowlist (Catalog Identifiers Are Not Private Data)
- Every approved workbook's **sheet names, DuckDB `table_name(sheet)` identifiers, and column names** are explicitly shown to the model by design (stated on the consent review page).
- Add `privacy.schema_terms(data_dir)` returning the normalised set of all table names (`table_name(sheet)` / slugified sheet names) and column names across mask-mode files.
- In `privacy.proxy_vault` and `privacy.active_vault`: exclude any vault entry whose normalised value is in `schema_terms` (unless it is a hard checksummed/structured personal identifier like phone, email, Aadhaar, PAN, etc. - columns are never named after an Aadhaar number, and checking `not regex_engine(v)` guarantees zero risk).
- In `privacy._code_frame` / `ccproxy`: never let the NER scanner mint a code for a known schema identifier.

### 3. Structured, Exact-Only `Workspace.mask_value` & Catalog-Aware `Workspace.query`
- Queries with `mask=True` already execute on **pre-coded frames**, where every hidden cell is already replaced by its code (`NAME_001`, synthetic numbers, etc.).
- Therefore, post-query `mask_value` is a belt-and-braces defense *only* for unmasked free-text columns that might accidentally echo a known private value.
- Changes in `gateway/ioservice.py`:
  - **Catalog queries (`information_schema.*`, `duckdb_tables()`, `duckdb_columns()`, `PRAGMA`/`SHOW`):** Never run `mask_value` on schema-inspection results - table and column names are catalog metadata, never row tuples.
  - **Numeric values returned by SQL (`int`, `float`):** Never run text redaction or fuzzy matching on computed numeric outputs; only mask an integer/float if its exact normalised value is a known *direct identifier* in the vault (e.g. a phone number or 8+ digit ID), never an arbitrary 4-decimal float computed by `AVG()`.
  - **String values in `mask_value`:** Run **exact known-value matching + hard regex validators only - NEVER fuzzy matching (`difflib`)**. Fuzzy matching a structured database cell (`"innovators"` → `PLACE_869`, `"West Bengal"` → `"West VALUE_1113"`) has zero privacy benefit and massive corruption cost.

## Privacy Analysis
- **Leak risk:** None for real private values. Hidden columns are already coded before DuckDB ever sees them. Visible free-text columns still get exact known-value + regex-validator masking. Hard identifiers (phone, email, Aadhaar, PAN, etc.) cannot be exempted by the schema allowlist.
- **Benefit:** Eliminates vault poisoning from `count_tokens`, prevents table/column names from ever becoming codes, and removes false-positive corruption of SQL aggregates and `information_schema`.

## Verification Plan
- Unit tests in `../io/desktop/lib/test_ccproxy.py`: `count_tokens` never calls `Scanner`, never writes to `vault/session.json`, and never bumps `revision`.
- Unit tests in `tests/test_gateway.py`:
  - `POST /v1/messages/count_tokens` returns 200 locally in <50 ms without touching upstream or vault.
  - `information_schema.tables` never returns codes even if a sheet name collides with a vault word (`vles`, `innovators`).
  - SQL aggregates like `avg(...)` with 4+ decimals are not turned into `GPS_*`.
