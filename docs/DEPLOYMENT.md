# Lockstock Deployment, Dependencies, and Cloudflare Setup

This guide covers how to start and stop the Lockstock gateway, every external dependency outside this repository, and the exact Cloudflare Access rules required before exposing `https://silo.idli.cc/lockstock` again.

---

## 1. Starting, Stopping, and Checking the Gateway

Lockstock runs on localhost port `8871` via `gateway/ctl.sh` (which sources `~/.config/lockstock/gateway.env` and tracks the PID in `~/lockstock-data/run/gateway.pid`).

```bash
# First-time setup (Python 3.12 + uv)
uv venv && uv pip install -r requirements.txt

# Start / restart / stop
setsid bash gateway/ctl.sh start
setsid bash gateway/ctl.sh restart
bash gateway/ctl.sh stop

# Verify local health
curl -sf http://127.0.0.1:8871/health && echo ""
# Expected when UP:   {"ok": true}
# Expected when DOWN: connection refused (and https://silo.idli.cc/lockstock/app returns 502)

# Issue a per-person Claude Desktop / Web config file (writes ~/lockstock-data/run/io-<name>.json)
bash gateway/ctl.sh config asha 3
```

### Environment File (`~/.config/lockstock/gateway.env`)

One `KEY=value` per line (outside Git, `0600` permissions):

```bash
LOCKSTOCK_PUBLIC_URL=https://silo.idli.cc/lockstock
LOCKSTOCK_ROUTES={"anthropic/claude-sonnet-5.5": "deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5": "deepseek/deepseek-v4.1-flash"}
# Optional overrides:
# LOCKSTOCK_PUBLIC_BUDGET_USD=3.0
# LOCKSTOCK_JOIN_BUDGET_USD=3.0
# IDLI_SCANNER=https://privacy.idli.cc/scan
```

---

## 2. External Dependencies Outside This Repository

Lockstock's privacy modules (`lib/`) are now vendored directly in this repo (11 modules vendored from `../io` at commit `2096b07b`), so the gateway code itself runs standalone. However, running it live on `https://silo.idli.cc/lockstock` depends on these external services and local secret files:

| Dependency | Location / Service | Purpose |
| --- | --- | --- |
| **Cloudflare Tunnel (`cloudflared`)** | System service (`cloudflared tunnel run --token-file /etc/cloudflared/tunnel-token`) | Exposes `https://silo.idli.cc` from the DGX to the internet |
| **DGX Prefix Router (`:8185`)** | `muse_prefix_proxy.py 8185 127.0.0.1:8181` (from `../io`) | Receives Cloudflare tunnel traffic for `silo.idli.cc`; forwards `/lockstock/*` to `127.0.0.1:8871` and everything else to Silo (`127.0.0.1:8181`) |
| **GLiNER PII Scanner (`:8899`)** | `../io/.venv-pii/bin/python privacy_server.py 8899` -> `https://privacy.idli.cc/scan` | Local NER model (`IDLI_SCANNER`) used for column classification and chat PII detection. If unreachable, Lockstock falls back to regex + heading heuristics only |
| **Upstream Inference (`idli-remote`)** | `https://openrouter.ai/api` + key in `~/.config/idlisseus/openrouter.json` | Upstream LLM provider (`LOCKSTOCK_UPSTREAM` / `LOCKSTOCK_UPSTREAM_KEY_FILE`) |
| **Cloudflare Access Service Token** | `~/.config/idlisseus/lockstock.json` (`{"client_id", "client_secret"}`) | Embedded by `gateway.py event-config` into `io-<name>.json` so Claude Desktop passes Cloudflare Service Auth |
| **Lockstock Keys & Config** | `~/.config/lockstock/keys.json`, `gateway.env`, `emails.json`, `public_emails.json`, optional `join_allowlist.txt` | Hashed user keys, budgets, email-to-username mappings, and optional invite allowlist |
| **Runtime User Data & Live Logs** | `~/lockstock-data/<user>/` and `~/lockstock-data/run/` | Per-user workspaces, vaults, minis, exports, `gateway.jsonl`, `usage.jsonl`, `gateway.out` (never in Git; see `README.md`) |
| **Benchmark Corpora (dev only)** | `../io`, `../totalrecall`, `../idli-bench` | Only needed if running `bench/corpus.py` or `bench/idli.py`; not needed in production |

---

## 3. Ideal Cloudflare Zero Trust / Access Configuration

> **Warning (2026-12-11):** During the demo, all `silo.idli.cc` Cloudflare Access rules were temporarily switched to **Bypass**. Do **not** restart the gateway publicly until the path-scoped Access rules below are restored (and Silo's own rules are verified!).

### Why the Demo Setup Broke

1. **Cloudflare Zero Trust seat limit:** Cloudflare Access Free plans cap at 50 seats. Every unique email that signs in via Access Email OTP consumes a seat until manually revoked in Zero Trust -> Settings -> Users.
2. **"Sign into your Cloudflare account" on `/lockstock/join`:** The Access app covered `/lockstock/app*` (or a different policy), so `/lockstock/join` did not match the Email OTP policy. We moved the route in code to `/lockstock/app/join` (and `/lockstock/app/join/keys`).
3. **`{"type": "error", "error": {"type": "authentication_error", "message": "Unknown IO key"}}` after setting Bypass everywhere:** Any path under `/lockstock/*` that is not `/health`, `/mcp/<tok>`, `/app*`, or `/drop|/consent|/m|/x` falls through to Lockstock's Anthropic API key check (`gateway/gateway.py`) and returns `401 Unknown IO key`. Navigating to `/lockstock/` or `/lockstock/join` (after moving it to `/lockstock/app/join`) hit that 401 JSON response directly once Cloudflare Bypass let the browser through.
4. **Temporary demo shortcut:** To unblock the demo without Cloudflare OTP seats, `GET /lockstock/app` was opened publicly to auto-assign a random `user-<6 hex>` ID (`$3` default budget, 30 new guests/IP/hr) and prompt the user for any email address (`POST /app/email`) before unlocking the UI.

### Ideal Rule Matrix for `silo.idli.cc`

Keep Silo's own routes on Silo's Access policies. For Lockstock, create **distinct, path-scoped** Cloudflare Access Applications (Cloudflare matches the most specific path first):

#### Option A: Recommended for Large / Public Workshops (Zero Cloudflare Seat Consumption)

| Access App Name | Path (`silo.idli.cc/...`) | Policy Action | Who / Rule | Why |
| --- | --- | --- | --- | --- |
| `lockstock-api` | `/lockstock` (and `/lockstock/*` catch-all) | **Service Auth** | Include: Service Token `lockstock` | Protects `/v1/messages`, `/v1/models`, `/mcp/*`, `/io/*` from internet scanners; Desktop configs already carry this service token |
| `lockstock-pages` | `/lockstock/drop`, `/lockstock/consent`, `/lockstock/m`, `/lockstock/x` | **Bypass** | Everyone | Browser pages already protected by unguessable per-workspace/per-dataset secret tokens (`?t=...`) |
| `lockstock-web-app` | `/lockstock/app` (covers `/lockstock/app/*`) | **Bypass** | Everyone | Browser Web UI uses Lockstock's own auth (`io_app` HttpOnly cookie). **Before re-enabling:** gate anonymous guest auto-minting behind an explicit opt-in flag (`LOCKSTOCK_PUBLIC_GUEST=1`, default OFF) so users must drop their pre-issued `io-<name>.json` key file unless a public demo is intentionally running |

#### Option B: Invite-Only Event (<= 50 People) with Cloudflare Email OTP Self-Signup

Use Option A's `lockstock-api` (Service Auth) and `lockstock-pages` (Bypass), plus:

| Access App Name | Path (`silo.idli.cc/...`) | Policy Action | Who / Rule | Why |
| --- | --- | --- | --- | --- |
| `lockstock-join` | `/lockstock/app/join` (covers `/lockstock/app/join/keys`) | **Allow** | One-time PIN (Email OTP) for invited emails or `@org.org` domains | Cloudflare verifies email and injects `Cf-Access-Authenticated-User-Email` + `Cf-Access-Jwt-Assertion`; Lockstock provisions `io-<user>.json`, sets `io_app` cookie, and enforces optional `~/.config/lockstock/join_allowlist.txt` |
| `lockstock-web-app` | `/lockstock/app` (covers `/lockstock/app/*` except `/app/join*`) | **Bypass** | Everyone | Users arrive from `/app/join` already holding their `io_app` cookie, or sign in with `io-<name>.json`. Disable anonymous `_provision_guest` in invite-only mode so unverified visitors cannot bypass `/app/join` |

> **Operational tip for Option B:** If approaching Cloudflare's 50-seat limit, revoke old workshop participants under **Zero Trust -> Settings -> Users** (or move to Option A / Lockstock-native email verification so Cloudflare seats are never consumed).

---

## 4. Pre-Launch Checklist Before Turning the Gateway Back On

1. Restore Cloudflare Access rules on `silo.idli.cc` (remove blanket Bypass; verify Silo routes are still protected).
2. Decide auth mode for `/lockstock/app`:
   - Invite-only: disable anonymous guest auto-provisioning (gate behind `LOCKSTOCK_PUBLIC_GUEST=1`), optionally populate `~/.config/lockstock/join_allowlist.txt`.
   - Public demo: set an explicit low `LOCKSTOCK_PUBLIC_BUDGET_USD` (e.g. `1.0` or `2.0`) and monitor `~/lockstock-data/*/usage.jsonl` and `~/.config/lockstock/public_emails.json`.
3. Audit `~/.config/lockstock/keys.json` and revoke any temporary demo keys you no longer want active.
4. Start the gateway (`setsid bash gateway/ctl.sh start`) and confirm:
   - `curl -sf http://127.0.0.1:8871/health` -> `{"ok": true}`
   - Unauthenticated `curl https://silo.idli.cc/lockstock/v1/models` -> blocked by Cloudflare (`403` / Access redirect)
   - `https://silo.idli.cc/lockstock/app` -> loads cleanly as intended
   - GLiNER scanner reachable (`curl -sf https://privacy.idli.cc/health` or `http://127.0.0.1:8899/health`).
