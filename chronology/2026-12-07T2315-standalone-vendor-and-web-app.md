# 2026-12-07: repo cleanup, standalone lib/, and browser-only Web UI at /app

## Asked
How to issue a $3 config for a new person (`bash gateway/ctl.sh config <name> 3`), whether Lockstock works on the
internet without Claude Desktop (Intel Macs have poor Desktop support), cleaning sensitive/large files + stripping
Claude commit trailers (`declaude`) and pushing both `lockstock` and `../io`, fixing the cross-repo dependency risk,
and building a dark-mode browser Web UI at `https://silo.idli.cc/lockstock/app`.

## Changed

### 1. Repo hygiene, declaude, and standalone vendoring (`lockstock 2181549`, `io 2096b07b`)
- Hardened `.gitignore` in `lockstock` to block secrets, keys, per-user configs (`io-*.json`), live logs (`*.jsonl`,
  `*.log`, `*.out`), DuckDB/SQLite files, `.prompts/`, `bench/out/`, and real spreadsheets (keeping only the synthetic
  fixture `!tests/fixtures/household_survey.xlsx`). Documented all on-disk runtime state and log paths in `README.md`.
- Removed real-workbook screenshot `docs/shots/145-sanvi-question-58s.png`, scrubbed debug names and all
  `Co-Authored-By` / `Claude-Session` trailers across history in both `lockstock` (52 commits) and `../io` (34 commits),
  and pushed `lockstock` (`origin/main`) and `../io` (`origin/acumen_v0`).
- Vendored the 11 shared privacy modules (`ccproxy.py`, `privacy.py`, `filekit.py`, `maskcopy.py`, `wirelog.py`, and
  `privacy_engine/`) from `../io` (`2096b07b`) into `lockstock/lib/`. `gateway/gateway.py` now defaults to `lockstock`'s
  own root (`IO_DESKTOP` env var still overrides for cross-repo testing), making `lockstock` standalone.

### 2. Browser-only dark-mode Web UI at `/app` (`lockstock 7f145c4`)
- Added `gateway/webapp.py`: a self-contained vanilla HTML/CSS/JS SPA (no external CDNs) and backend under `/app`
  (works both at `https://silo.idli.cc/lockstock/app` and unprefixed on `127.0.0.1:8871/app`).
- **Landing & auth**: `GET /app` serves only a dark drop-zone (`Drop your io-<name>.json file to start`, plus paste-key
  fallback) with zero user data. The browser parses `inferenceGatewayApiKey` locally and posts to `POST /app/auth`.
  The gateway verifies against hashed `keys.json` (rate-limited at 10 failed attempts / 60 s per IP -> `429`), sets an
  `HttpOnly; SameSite=Strict` cookie (`io_app`, `Secure` on HTTPS, path-scoped to `<prefix>/app`), and checks
  `X-IO-App: 1` on state-mutating `POST`/`DELETE` routes. Added `/lockstock/app` to Cloudflare Access `lockstock-pages`
  Bypass rule so anyone with a config file can sign in without a Cloudflare account.
- **Privacy parity**: `POST /app/chat` runs a server-side `hosted_mcp` tool loop (up to 20 steps) by posting to the
  gateway's own loopback `127.0.0.1:<port>/v1/messages` with `Authorization: Bearer <key>`, streaming SSE progress
  events (`status`, `step`, `artifact`, `doubt`, `answer`, `done`). Before calling `hosted_mcp.call`, it pulls the raw
  coded `tool_use` input from `ccproxy`'s `tool_use_ledger` (so SQL and mini HTML stay coded, matching Desktop) and
  certifies tool results via `proxy.certify_tool_result`. Chats persist per user in `workspace/web_chats/<id>.json`
  (mode `0600`).
- **Inline flows**:
  - **Review modal**: Uploading via `+ Add file` or drag-and-drop posts directly to `/drop/<user>?t=...` and opens
    `/consent/<user>/<ds>?t=...&embed=1` in a modal `<iframe>` over chat; Save/Cancel/Back notifies the parent via
    `postMessage({type: 'io-review-done'})` to advance queued files or close and refresh state.
  - **Doubtful-PII check**: Before contacting upstream, `POST /app/chat` checks `privacy.find_doubtful_pii` and pauses
    with an inline one-click confirmation card (candidate buttons for ambiguous surnames, hide with code, or send as
    written), saving choices to `pii_choices.json` via `POST /app/pii-choice` and resending immediately.
  - **Docked live dashboards**: Updated mini CSP in `gateway/ioservice.py` from `frame-ancestors 'none'` to
    `frame-ancestors 'self'` so `/app` can open published minis in a right-hand split pane alongside chat while still
    blocking third-party framing.
- **Theme**: Dark charcoal default (`#212329` / `#2a2d34`, warm ember `#e2a05f`) with a persistent Field Journal light
  mode toggle (`#f7f5f0` / `#fffdfa`, pine `#1d5c45`).

## Checks
- `../io` pytest: 145/145 passed.
- `lockstock` unit tests: 38/38 passed (new `test_38_web_app_auth_chat_tools_doubt_and_minis` covers public shell,
  401/429 rate limiting, `HttpOnly; SameSite=Strict` cookie, CSRF header check, file drop + `embed=1` consent,
  doubtful-PII pause + one-click choice + masked upstream/restored answer, `io_files` -> `io_publish` tool loop,
  `frame-ancestors 'self'`, chat persistence/delete, and logout; `SharedHostname` also verifies `/lockstock/app`).
- Live gateway (`127.0.0.1:8871`, restarted after clearing an old untracked PID): `GET https://silo.idli.cc/lockstock/app`
  returns `HTTP/2 200`; unauthenticated `GET https://silo.idli.cc/lockstock/app/state` returns `HTTP/2 401` (confirming
  Cloudflare Bypass covers `/lockstock/app` and its API subpaths).
- Playwright Chromium visual check against the live gateway using synthetic `e2e` (5 screenshots inspected): dark login,
  dark workspace, inline review modal + `postMessage` close, light mode with expanded multi-file drawer, and split-pane
  live dashboard all rendered with 0 console/page errors. Fixed two visual glitches caught in the first pass (multi-file
  card pseudo-element overlapping its open drawer, and split-pane topbar pill clipping).
- Not tested yet: a real end-to-end live LLM chat turn from the browser UI against `idli-remote` (tested against the
  fake upstream in unit tests so no live budget was spent).
