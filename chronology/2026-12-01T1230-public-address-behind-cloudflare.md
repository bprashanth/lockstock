# 2026-12-01 about 12:30 to 13:40 IST: IO on a public address behind Cloudflare, three fixes

Follows [2026-12-01T0700](2026-12-01T0700-event-path-and-other-models.md). The owner asked:
- which harness runs here, and how it compares with io.idli.cc and silo's containers (answered in chat: Desktop's
  own agent on the laptop; IO only answers calls);
- to put lockstock behind `silo.idli.cc/lockstock` with its own Cloudflare Access token, plus a bypass for the
  browser pages. The owner set up the Cloudflare side; the token is in `~/.config/idlisseus/lockstock.json`;
- to make it testable from their laptop, and to use router option 4(b), since no silo testers were on.

## Done
- **The router:** io's `muse_prefix_proxy.py` sends `/lockstock/*` to the gateway (io `425e1f99`). Restarted the
  router; silo's `/v1/version` still answered afterwards.
- **The gateway:**
  - strips the `/lockstock` prefix from `LOCKSTOCK_PUBLIC_URL`;
  - browser links and the dashboard cookie keep the prefix;
  - `event-config` adds the Cloudflare token as `inferenceCustomHeaders` and as the MCP entry's `headers`;
  - `ctl.sh` reads `~/.config/lockstock/gateway.env`, and `ctl.sh config NAME [USD]` writes a person's file;
  - test 17.
- **Checked from outside:**
  - no token: Cloudflare 403;
  - token but no IO key: 401;
  - the four page paths open without the token.

  The lockstock token also opens silo's `/v1/version`, so silo's policy seems to accept any service token. I left
  that for the owner rather than change Cloudflare.
- **Desktop through Cloudflare:**
  - fresh users `cfdesk`, then `cfdesk2`, on DeepSeek V4.1 Flash under the Sonnet name, with
    `students_2025_26.xlsx` (3 tabs, 320 rows, a second table stacked under the first in one tab);
  - the right answer (1B, 114.29, 21);
  - the dashboard matched all 14 classes and the 10 lowest students (ties ordered differently), and the export
    was right;
  - wire audit: 0 of 1,197 values in 18 requests;
  - about 1.3 US cents in total.

## Found and fixed (general, with tests)
1. **A stacked table's header row was coded as names** (io `privacy._code_frame`). "Class" went out as
   `NAME_558`, column name included, and DeepSeek's SQL couldn't name the column (shot 101). A row where two or
   more cells are column names is now a header row. A column named after one person ("Meena Raghavan") stays
   private. io test added; it fails without the fix. io's 126 privacy, proxy, minisql and unmask tests pass.
2. **Dashboards and exports were cut at 200 rows**, the model's per-query limit. The dashboard showed 200 of 320
   students and wrong averages. They now get up to 200,000 rows (test 18, which fails with the old limit).
3. **Cloudflare cached an Excel export** and served it after its link was rotated, because it caches `.xlsx` by
   default and the export response had no `no-store`. Fixed: `no-store, private`. After the fix, Cloudflare
   showed `cf-cache-status: BYPASS`.
4. **The `io_publish` description said the data file returns `{table: {columns, rows}}`.** DeepSeek took `table`
   literally on a multi-tab file. It now says one entry per sheet, keyed by table name, in both MCPs.

## Left running / changed on this machine
- Gateway via `ctl.sh`, with `gateway.env` (public address and DeepSeek routes). Router restarted with the new
  rule.
- Desktop on Xvfb :50, on the `cfdesk2` config (library entry "IO via silo.idli.cc"). Firefox on :50 closed.
- A Playwright venv in this session's scratchpad; its headless Chromium was downloaded to `~/.cache/ms-playwright`.

## Secrets in screenshots
Shots 100 and 104 show `silo.idli.cc` drop, dashboard and export links for test users on synthetic data. They
were rotated before commit; the old dashboard and export links return 404 and the drop link 403. The export had
first come back from Cloudflare's cache (fix 3).

## Not touched
- silo's code, the production worktree, Docker Hub, and Cloudflare settings. Nothing pushed, in either repo.
