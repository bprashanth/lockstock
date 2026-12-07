# Handoff: Lockstock Web UI Live & Current State

**Date:** 2026-12-07 23:25 IST
**Supersedes:** [2026-12-07-state-of-lockstock-and-next-steps.md](2026-12-07-state-of-lockstock-and-next-steps.md)
**Audience:** Next engineering agent picking up `lockstock`

---

## 1. Current Repo & Live Deployment State

- **`lockstock`** (`/home/beeps/src/github.com/bprashanth/lockstock`):
  - Branch `master` tracks `origin/main` at `https://github.com/bprashanth/lockstock.git`, clean and pushed at `7f145c4`.
  - 100% standalone: the 11 privacy modules (`ccproxy.py`, `privacy.py`, `filekit.py`, `maskcopy.py`, `wirelog.py`, `privacy_engine/`) are vendored in `lib/` (from `../io` at `2096b07b`). `IO_DESKTOP` env var still overrides for cross-repo testing.
  - `.gitignore` blocks secrets, keys, `io-*.json`, live logs (`*.jsonl`, `*.log`, `*.out`), DuckDB/SQLite files, `.prompts/`, `bench/out/`, and real spreadsheets (`!tests/fixtures/household_survey.xlsx` allowed).
  - Unit tests: `.venv/bin/python -m unittest tests/test_gateway.py` -> **38/38 passing**.
- **`../io`** (`/home/beeps/src/github.com/bprashanth/io`, branch `acumen_v0`, HEAD `2096b07b`):
  - Cleaned with `declaude`, 145/145 pytest passing, pushed to `origin/acumen_v0`.
  - Keep `../io/desktop/lib` and `lockstock/lib` in sync if privacy fixes land in either repo.
- **Live gateway:**
  - Running on `127.0.0.1:8871` (`/health` -> `{"ok": true}`), exposed at `https://silo.idli.cc/lockstock`.
  - **Public Browser Web UI:** `https://silo.idli.cc/lockstock/app` (HTTP/2 200; Cloudflare Access `lockstock-pages` Bypass covers `/lockstock/app` and its `/lockstock/app/*` API subpaths).
  - Restart: `setsid bash gateway/ctl.sh restart` (note: if an untracked gateway PID is holding `:8871`, check `ps aux | grep gateway.py` and kill it before starting).
  - Issue a user config (works for both Claude Desktop and Web UI): `bash gateway/ctl.sh config <name> <budget_usd>` (writes `~/lockstock-data/run/io-<name>.json`).

---

## 2. What Changed Today (Dec 7 Evening)

1. **Git hygiene & GitHub push (`2181549`):**
   - Purged debug names, real workbook screenshots, and all Claude commit trailers across history; documented runtime state and log paths in `README.md`; pushed both `lockstock` (`origin/main`) and `../io` (`origin/acumen_v0`).
2. **Standalone `lib/` vendoring (`2181549`):**
   - Vendored the 11 shared privacy modules from `../io` into `lockstock/lib/` so `lockstock` no longer depends on a sibling `../io` checkout.
3. **Browser-only Dark-mode Web UI at `/app` (`7f145c4`):**
   - **`gateway/webapp.py`:** Self-contained SPA (zero CDNs) + API routes:
     - `GET /app`: public dark drop-zone login (`Drop your io-<name>.json file to start`, plus paste-key fallback, Light/Dark toggle, inline SVG favicon, `data-auth` boot flag so unauthenticated visits produce 0 console errors).
     - `POST /app/auth` & `POST /app/logout`: validates key via `gw.keys.lookup()`, rate-limits failed logins per IP (10/60s -> `429`), sets `io_app` cookie (`HttpOnly; SameSite=Strict`, `Secure` on HTTPS, `Path=<prefix>/app`).
     - `GET /app/state`, `POST/GET/DELETE /app/chats`, `POST /app/pii-choice`: require valid `io_app` cookie + `X-IO-App: 1` header on mutating methods; persist chats in `workspace/web_chats/c_*.json` (`0600`).
     - `POST /app/chat`: SSE stream (`start`, `doubt`, `status`, `step`, `artifact`, `answer`, `error`, `done`). Runs `privacy.find_doubtful_pii` before calling upstream and renders one-click candidate/hide/allow buttons. Routes every model turn through loopback `http://127.0.0.1:<port>/v1/messages` with `Authorization: Bearer <key>`, runs `hosted_mcp.call` using raw coded inputs from `ccproxy`'s `tool_use_ledger`, certifies tool results, and emits structured cards for `io_publish` dashboards and `io_export` Excel files.
   - **`gateway/gateway.py`:** Wired `/app` and `/app/*` to `webapp.handle` and saved `_raw_path` before prefix stripping so cookie paths match both `/lockstock/app` and localhost `/app`.
   - **`gateway/ioservice.py`:** Added `?embed=1` support on `/consent/<user>/<ds>` (`<- Back to chat` button + `postMessage({type: 'io-review-done'})` on Save/Cancel/Already approved) and relaxed mini CSP `frame-ancestors` from `'none'` to `'self'` so `/app` can dock dashboards in a right-hand split pane.
   - **`tests/test_gateway.py`:** Added `test_38_web_app_auth_chat_tools_doubt_and_minis` and prefixed `/lockstock/app` checks in `SharedHostname`.

---

## 3. Verified vs Not Yet Verified

### Verified
- `lockstock` unit tests: **38/38 passing** (including auth, rate limit, CSRF, upload + `embed=1` consent, doubtful-PII pause + one-click choice + masked upstream/restored answer, `io_files` -> `io_publish` server-side tool loop, `frame-ancestors 'self'`, chat persistence/delete, logout, and `/lockstock/app` prefix routing).
- Live public URLs: `GET https://silo.idli.cc/lockstock/app` -> `200`, `GET https://silo.idli.cc/lockstock/app/state` (signed out) -> `401 {"error": "Not signed in"}`.
- Playwright Chromium visual check on live `127.0.0.1:8871/lockstock/app` using synthetic `e2e` (screenshots saved outside Git in `~/lockstock-data/shots/2026-12-07-webapp/`): dark login, dark workspace, inline review modal + `postMessage` auto-close, light mode with expanded multi-file drawer, and split-pane live dashboard all verified with 0 console/page errors.

### Not Yet Verified
- **Live LLM turn from `/app` against `idli-remote`:** End-to-end tool loop was verified against the fake upstream in `test_38`, not yet with a real live model turn from Chromium (skipped to avoid spending budget without asking). First thing to smoke-test with synthetic `e2e` before an event!
- **Mobile / narrow-screen sidebar drawer:** On `<680px` screens, `#rail` currently hides (`display: none`) without a hamburger button yet. Fine for laptops/tablets; add a small mobile menu toggle if phones need to access the sidebar.

---

## 4. Open Decisions & Next Steps

1. **Live smoke test of `/app` with `e2e`:** Upload a synthetic spreadsheet on `https://silo.idli.cc/lockstock/app`, ask a real question, test doubtful-PII one-click confirmation, generate a live dashboard and Excel export, and verify zero real values in `~/lockstock-data/e2e/workspace/wire/` logs.
2. **Optional polish for `/app`:**
   - Stream assistant text tokens live (currently loopback `/v1/messages` uses `stream: False` per tool step while emitting live `status` / `step` / `artifact` SSE events).
   - Add a mobile drawer toggle (`<680px`) and a "Review all N" button inside the sidebar's multi-file drawer.
   - Support uploading a folder from `/app` (currently `/drop` supports folders, `/app` supports multi-file drop/picker).
3. **Remaining backlog from earlier audit** (details in [docs/LIMITATIONS.md](../docs/LIMITATIONS.md) and `todos/`):
   - Owner decisions still open: `visit_id`/`ward_id` default hiding; organisation PANs vs personal `P` PANs.
   - **P1:** Names as column headings ([todos/p1/names-as-column-headings.md](../todos/p1/names-as-column-headings.md)).
   - **P2:** Long/wide file latency ([todos/p2/slow-long-and-wide-files.md](../todos/p2/slow-long-and-wide-files.md)), layout heuristic consolidation ([todos/p2/layout-rules-are-small-guesses.md](../todos/p2/layout-rules-are-small-guesses.md)), codes in thinking summary ([todos/p2/codes-in-thinking-summary.md](../todos/p2/codes-in-thinking-summary.md)).

---

## 5. Quick Commands & Conventions

```bash
# Run all 38 unit tests
.venv/bin/python -m unittest tests/test_gateway.py

# Restart live gateway and check health + public /app
setsid bash gateway/ctl.sh restart
curl -sf http://127.0.0.1:8871/health
curl -sS -o /dev/null -w "%{http_code}\n" https://silo.idli.cc/lockstock/app

# Issue a config file for a person (works for Desktop and Web UI)
bash gateway/ctl.sh config <name> <budget_usd>
```

### Conventions
- **Punctuation:** Never use middle dots, em-dashes, en-dashes, or Unicode arrows in UI, docs, or replies. Use `:`, `-`, and plain `<-` / `->`.
- **Naming:** Plain words; refer to the upstream provider as `idli-remote`.
- **Git hygiene:** Run `declaude` before pushing; never push without explicit user instruction; never commit secrets, live logs, `bench/out/`, `.prompts/`, or real spreadsheets/names.
- **Safety:** Never touch real user folders under `~/lockstock-data/<person>/` (use synthetic `e2e` or `bench*`) and never touch `../silo-signal-desktop`.
