# 2026-12-11 18:25 IST - Demo Public /app Shortcut, Cloudflare Issues, and Post-Demo Shutdown

## What Happened
- During the live demo on `https://silo.idli.cc/lockstock`, onboarding ran into Cloudflare Access issues:
  1. Hit Cloudflare Zero Trust seat limits.
  2. Navigating to `silo.idli.cc/lockstock/join` returned Cloudflare's "sign into your Cloudflare account" block. We moved the join route in code to `/app/join` (and `/app/join/keys`).
  3. Switching all `silo.idli.cc` Cloudflare Access rules to Bypass caused non-`/app` routes (such as `/lockstock/` and the old `/lockstock/join`) to hit Lockstock's IO key check and return `401 {"type": "error", "error": {"type": "authentication_error", "message": "Unknown IO key"}}`.
  4. As a live demo shortcut, we opened `GET /lockstock/app` publicly: new visitors receive a unique auto-assigned `user-<6 hex>` ID (`$3` default budget, 30 new guests/IP/hr, `SameSite=Lax` cookie) and must enter an email address (`POST /app/email`, saved to `guest.json` and `~/.config/lockstock/public_emails.json`, accepting any email including Gmail without OTP verification) before using chat/files/keys.

## Post-Demo Actions
- Stopped the exposed Lockstock gateway (`bash gateway/ctl.sh stop`; verified `127.0.0.1:8871` unreachable and `https://silo.idli.cc/lockstock/app` returns `502`).
- Documented start/stop steps, external host dependencies (`cloudflared`, DGX router `:8185`, GLiNER scanner `:8899`, `idli-remote`, local config/log paths), and the ideal Cloudflare Access rule matrix in `docs/DEPLOYMENT.md`.
- Wrote the post-demo handoff with links to architecture, proposals, pivots, benchmarks, and todos in `handoff/2026-12-11-post-demo-cloudflare-and-architecture.md`.
- Verified all 42 tests in `tests/test_gateway.py` pass, ran `declaude`, pushed to `origin/main`, rebased `main`, and created branch `post-demo`.
