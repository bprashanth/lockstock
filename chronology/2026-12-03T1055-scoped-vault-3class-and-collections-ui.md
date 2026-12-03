# 2026-12-03 10:55 IST - Scoped Vault, 3-Class Column Model, and Drop Page Collections UI

## Summary
Implemented the three-part privacy and UX upgrade across `../io` (`acumen_v0`) and `lockstock` (`master`):

1. **Scoped Vault (`active_scope.json`):**
   - Added `get_scope()` / `set_scope()` in `../io/desktop/lib/privacy.py` and wired scope filtering through `schema_terms()`, `active_vault()`, `code_index()`, and `proxy_vault()`.
   - Updated `Transformer.refresh()` in `../io/desktop/lib/ccproxy.py` to hash `active_scope.json` into its cache signature.
   - Out-of-scope file values stay dormant in `vault/session.json` so old exports, dashboards, and pasted codes still rehydrate cleanly via `self.full.rehydrate`, while never colliding with the active collection's free-text hunting.
   - `Workspace.approve()` scopes to the newly approved collection; `Workspace.describe()` and `Workspace.query(mask=True)` merge referenced older collections into scope on demand.

2. **3-Class Column Model (NIST SP 800-188 / ISO 20889):**
   - Added `column_tier()` in `../io/desktop/lib/privacy.py` classifying columns into `direct_id`, `quasi_id`, and `sensitive_measure`.
   - Kept `sensitive_measure` columns out of global free-text hunting in scoped mode (caught and fixed a bug in `proxy_vault()` where `code_index()`'s `'personal'` catch-all had re-added numeric measures).
   - Surfaced the three tiers in the Review UI, `meta.json` (`consent.tiers`), and `io_read` (`describe()`).

3. **Drop Page Tokenized Collections UI + Edit Flow (`gateway/ioservice.py`):**
   - Added the **Already tokenized** section below the drop zone showing rounded square cards (`132px x 132px`) in the dark-grey/warm-orange theme: single cards for 1-file uploads, stacked cards with protruding behind-only borders for multi-file batches (using a `.cwrap` wrapper to avoid CSS stacking-context issues on hover).
   - Clicking a single card opens `/consent/<user>/<ds>?t=...&edit=1` pre-loaded with saved choices, `<- Files` back link, and **Update choices** button.
   - Clicking a multi-file stacked card opens an inline drawer above the grid listing every file in the collection plus a **Review all N** button.

## Verification
- `lockstock`: `.venv/bin/python -m unittest tests/test_gateway.py` -> **30/30 passed**.
- `../io/desktop`: `.venv/bin/pytest lib/test_privacy.py lib/test_ccproxy.py tests/test_minisql.py tests/test_unmask.py -q` -> **122/122 passed**.
- Live gateway restarted on `127.0.0.1:8871` (`/health` -> `{"ok": true}`).
- Visually verified in Chromium (Playwright) against synthetic account `e2e` with 5 screenshots inspected (`~/lockstock-data/shots/2026-12-03-scoped-vault/01..05*.png`).
- Wrote handoff document: `handoff/2026-12-03-scoped-vault-3class-and-ui.md`.
