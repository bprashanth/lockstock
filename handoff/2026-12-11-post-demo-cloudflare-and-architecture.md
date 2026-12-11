# Post-Demo Handoff: Cloudflare Cleanup, Auth Hardening, and Architecture Map

**Date:** 2026-12-11 18:25 IST
**Current Server Status:** **STOPPED** (`127.0.0.1:8871` down, `https://silo.idli.cc/lockstock/app` verified returning `502`). Do **not** restart publicly until Cloudflare Access rules and `/app` auth mode are sorted out.
**Git State:** Merged/pushed cleanly to `origin/main` (declauded), local branch **`post-demo`** checked out from `main`.
**Tests:** `.venv/bin/python -m unittest tests/test_gateway.py` -> **42/42 passing**.

---

## 1. What Happened During the Dec 11 Demo (The Cloudflare Issue & Shortcut Taken)

We ran a live demo of Lockstock's browser Web UI (`/lockstock/app`) and hit four sequential Cloudflare / auth issues:

1. **Cloudflare Zero Trust seat limit:** Hit Cloudflare Access's free-tier seat limit (50 unique authenticated users) while trying to onboard people via Cloudflare Email OTP.
2. **"Sign into your Cloudflare account" block on `silo.idli.cc/lockstock/join`:** Navigating to `/lockstock/join` was rejected by Cloudflare Access because the path did not match the `/lockstock/app*` Access policy. We moved the join route in code from `/join` to `/app/join` (and `/app/join/keys`).
3. **`{"type": "error", "error": {"type": "authentication_error", "message": "Unknown IO key"}}` after setting Bypass everywhere:** After switching all `silo.idli.cc` Cloudflare Access rules to Bypass to unblock the demo, requests to `/lockstock/` or `/lockstock/join` (no longer a valid route after moving to `/app/join`) fell through directly to Lockstock's Anthropic API key check (`gateway/gateway.py`) and returned `401 Unknown IO key`.
4. **Demo shortcut taken (currently active in code!):** To let demo users in immediately without issuing `io-<name>.json` files or consuming Cloudflare seats, we made `GET /lockstock/app` auto-provision a unique random username (`user-<6 hex>`, `$3` default budget, 30 new guests/IP/hr) with a `SameSite=Lax` `io_app` cookie, and gated platform usage behind an **unverified** email prompt (`POST /app/email` -> `~/lockstock-data/<user>/guest.json` + `~/.config/lockstock/public_emails.json`). Any user (including any Gmail address) can type an email and start using the platform.

### Immediate Next Steps on Branch `post-demo` (Before Re-Exposing)

1. **Fix Cloudflare Access rules on `silo.idli.cc` (currently ALL Bypass!):**
   - Follow the exact rule matrix in [docs/DEPLOYMENT.md](../docs/DEPLOYMENT.md#3-ideal-cloudflare-zero-trust--access-configuration) (restore Silo's Access rules, put `/lockstock` API/MCP back on Service Auth, keep `/drop`, `/consent`, `/m`, `/x` on Bypass).
2. **Gate public guest auto-provisioning behind an explicit opt-in flag:**
   - Right now `GET /app` in `gateway/webapp.py` calls `_provision_guest()` unconditionally whenever a visitor has no cookie.
   - Change it so anonymous guest auto-minting only runs when `LOCKSTOCK_PUBLIC_GUEST=1` is explicitly set in `gateway.env` (default **OFF** -> shows the `io-<name>.json` login screen).
   - If you want self-signup without Cloudflare's 50-seat limit, consider adding Lockstock-native email verification (magic link / 6-digit OTP via SMTP/Resend + domain/email allowlist) instead of relying on Cloudflare Access seats.
3. **Audit demo guest keys before reopening:**
   - Review `~/.config/lockstock/public_emails.json` and `~/.config/lockstock/keys.json` and prune temporary demo accounts if needed.

---

## 2. External Dependencies Outside This Repo

Lockstock's privacy modules (`lib/`) are now vendored directly into this repo (standalone from `../io` as of commit `2181549`, sourced from `../io` `2096b07b`), **but live operation still depends on external host services and config files**. Full table and commands are in [docs/DEPLOYMENT.md](../docs/DEPLOYMENT.md):

- **Cloudflare Tunnel (`cloudflared`):** System daemon tunneling `silo.idli.cc` to DGX port `8185`.
- **DGX Prefix Router (`:8185`, from `../io`):** `muse_prefix_proxy.py 8185 127.0.0.1:8181` routing `/lockstock/*` -> `127.0.0.1:8871` and everything else -> Silo (`127.0.0.1:8181`).
- **GLiNER PII Scanner (`:8899`, from `../io`):** `privacy_server.py 8899` exposed as `https://privacy.idli.cc/scan` (`IDLI_SCANNER`). If down, Lockstock falls back to regex + heuristics only.
- **Upstream Inference (`idli-remote`):** API key in `~/.config/idlisseus/openrouter.json`.
- **Cloudflare Service Token:** `~/.config/idlisseus/lockstock.json` (embedded into `io-<name>.json` for Desktop configs).
- **Runtime State & Logs (outside Git):** `~/.config/lockstock/` (`gateway.env`, `keys.json`, `emails.json`, `public_emails.json`, optional `join_allowlist.txt`) and `~/lockstock-data/` (per-user workspaces, vaults, `gateway.jsonl`, `usage.jsonl`, `run/gateway.out`).
- **Benchmark Corpora (dev only):** `../io`, `../totalrecall`, `../idli-bench`.

---

## 3. Architecture, Key Pivots, and Benchmarks (Quick Map)

### Deployment & Core Architecture
- **Deployment, Cloudflare rules & external deps:** [docs/DEPLOYMENT.md](../docs/DEPLOYMENT.md)
- **System design (DuckDB, tables, masking):** [docs/design.md](../docs/design.md)
- **What IO can and cannot hide:** [docs/LIMITATIONS.md](../docs/LIMITATIONS.md)
- **Original POC report with screenshots:** [docs/report.md](../docs/report.md)
- **Event install guide (Claude Desktop):** [docs/events.md](../docs/events.md)

### Architecture Proposals (Implemented Designs)
- [proposals/README.md](../proposals/README.md)
- [01-catalog-code-data-separation.md](../proposals/01-catalog-code-data-separation.md)
- [02-two-tier-vault-and-fuzzy-bounds.md](../proposals/02-two-tier-vault-and-fuzzy-bounds.md)
- [03-immutable-history-ledger.md](../proposals/03-immutable-history-ledger.md)
- [04-progressive-schema-and-loop-guards.md](../proposals/04-progressive-schema-and-loop-guards.md)
- [05-strict-per-chat-file-boundary.md](../proposals/05-strict-per-chat-file-boundary.md) (strict per-chat file isolation, landed on `voice` and merged into `main`)

### Important Pivots & Chronology
- **Narrative arc:**
  - [narrative/2026-12-01-stock-desktop-opening.md](../narrative/2026-12-01-stock-desktop-opening.md) (stock Claude Desktop behind IO gateway)
  - [narrative/2026-12-07-bench-standalone-and-web-app.md](../narrative/2026-12-07-bench-standalone-and-web-app.md) (vendoring `lib/` standalone + building browser-only `/app`)
- **Key chronology milestones:**
  - [2026-12-02T1605-tester-redesign-and-verification.md](../chronology/2026-12-02T1605-tester-redesign-and-verification.md) (catalog/code/data separation, 40m -> 25s speedup)
  - [2026-12-03T1055-scoped-vault-3class-and-collections-ui.md](../chronology/2026-12-03T1055-scoped-vault-3class-and-collections-ui.md) (scoped vault, 3-class column model, drop page collection cards)
  - [2026-12-03T2055-regex-split-merged-headers-and-benchmark.md](../chronology/2026-12-03T2055-regex-split-merged-headers-and-benchmark.md) (`HARD_REGEXES` vs `CONTEXT_REGEXES`, `openpyxl` merged multi-row headers)
  - [2026-12-04T0230-overnight-bench-results.md](../chronology/2026-12-04T0230-overnight-bench-results.md) (`KnownIndex` 15x speedup, 344-layout corpus -> 0 leaks)
  - [2026-12-05T0100-idli-bench-and-spelling-note.md](../chronology/2026-12-05T0100-idli-bench-and-spelling-note.md) (`idli-bench` held-out eval, phone digit-keying, best-effort spelling note)
  - [2026-12-07T1130-layout-hints-and-block-tabs.md](../chronology/2026-12-07T1130-layout-hints-and-block-tabs.md) (`gateway/layout.py`: formulas, stray labels -> NULL, bottom-block tabs)
  - [2026-12-07T2315-standalone-vendor-and-web-app.md](../chronology/2026-12-07T2315-standalone-vendor-and-web-app.md) (vendoring `lib/` + dark-mode `/app` Web UI)
  - [2026-12-11T1825-demo-public-app-and-shutdown.md](../chronology/2026-12-11T1825-demo-public-app-and-shutdown.md) (Dec 11 demo shortcut, Cloudflare issues, post-demo shutdown)

### Benchmarks & Prior Handoffs
- **Adaptive weakness-search benchmark:** [bench/README.md](../bench/README.md) (344 real layouts, synthetic generator, `idli-bench` held-out set, live DeepSeek tier-2 chat runner)
- **Lightweight smoke benchmark:** [scripts/bench_redaction.py](../scripts/bench_redaction.py)
- **Overnight benchmark results:** [handoff/2026-12-04-overnight-results.md](2026-12-04-overnight-results.md)
- **Pre-webapp state & open owner decisions:** [handoff/2026-12-07-state-of-lockstock-and-next-steps.md](2026-12-07-state-of-lockstock-and-next-steps.md)
- **Web app & standalone vendor handoff:** [handoff/2026-12-07-web-app-and-current-state.md](2026-12-07-web-app-and-current-state.md)

### Open Todos
- **P1:** `todos/p1/names-as-column-headings.md`, `todos/p1/desktop-builtin-cowork-and-webfetch.md`, `todos/p1/slm-repetition-loop-guard.md`, `todos/p1/fuzzy-and-partial-name-matching.md`, `todos/p1/what-counts-as-distinctive.md`
- **P2:** `todos/p2/slow-long-and-wide-files.md`, `todos/p2/layout-rules-are-small-guesses.md`, `todos/p2/codes-in-thinking-summary.md`, `todos/p2/cold-mask-cost.md`
- **P3:** `todos/p3/README.md`

---

## 4. Verification Commands & Conventions

```bash
# Run full gateway + web app test suite (42 tests)
.venv/bin/python -m unittest tests/test_gateway.py

# Run smoke redaction benchmark
.venv/bin/python scripts/bench_redaction.py

# Run full corpus benchmark (requires ../io and ../totalrecall)
.venv/bin/python bench/run_round.py r-check corpus --procs 4
```

- **Git:** Run `declaude` before pushing. Never commit live logs, `bench/out/`, `.prompts/`, real user configs, or real spreadsheets/names.
- **Punctuation & UI copy:** Use `:`, `-`, and plain `<-` / `->` (never middle dots, em-dashes, en-dashes, or Unicode arrow symbols). Keep UI copy concise (one short line).
- **Naming:** Refer to the upstream provider as `idli-remote`.
- **Safety:** Never touch real user folders under `~/lockstock-data/<person>/` (use synthetic accounts like `e2e` or `bench*`) and never touch `../silo-signal-desktop`.
