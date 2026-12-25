# lockstock

Stock Claude Desktop, with no Claude account, using IO as its model gateway, privacy layer and app host. People
ask questions about their spreadsheets and get dashboards; the AI model sees codes in place of the private values.

- **Why and what we learnt:** [narrative/2026-12-01-stock-desktop-opening.md](narrative/2026-12-01-stock-desktop-opening.md)
- **Full findings, with screenshots:** [docs/report.md](docs/report.md)
- **Installing at an event (the authority):** [docs/events.md](docs/events.md)
- **Deployment, external dependencies & Cloudflare rules:** [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- **Design notes (DuckDB, tables, agent or not):** [docs/design.md](docs/design.md)
- **What IO can and can't hide (limitations):** [docs/LIMITATIONS.md](docs/LIMITATIONS.md)
- **What happened when:** [chronology/](chronology/)
- **Handoffs to other agents:** [handoff/](handoff/)

## Quickstart (Mac and Windows)

You need your own `io-<your name>.json` from the organisers. It holds your key, so keep it to yourself.

1. Install Claude from [claude.com/download](https://claude.com/download), open it, and don't sign in.
2. **Help -> Troubleshooting -> Enable Developer Mode… -> Enable.** (On Windows the menus are under ☰, top left.)
3. **Developer -> Configure Third-Party Inference… -> Default v (top right) -> Import configuration…**, choose your
   file, then **Apply Changes -> Relaunch -> Continue**.
4. Ask Claude about your spreadsheet. Open the link it gives you and drop the file in (or several, or a whole
   folder: only its Excel and CSV files are added). Each opens as a sheet with the columns we suggest hiding in
   orange: click a column to hide or show it, **Preview** to see what the AI model gets, then **Share with codes**;
   the next file opens by itself. Then say **done** in Claude.

Organiser steps and what is and isn't tested yet: [docs/events.md](docs/events.md). Open questions: [todos/](todos/).

## Running IO (organisers and developers)

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/). Lockstock is standalone: its own `.venv` and the 11 privacy
and file-reading modules vendored in `lib/` (copied from `../io` `acumen_v0` at `2096b07b`; set `IO_DESKTOP` to test
against another `io/desktop` checkout).

```
uv venv && uv pip install -r requirements.txt     # once: makes .venv here
gateway/ctl.sh restart            # start / stop / restart; settings in ~/.config/lockstock/gateway.env
gateway/ctl.sh config NAME 3      # NAME's Desktop file, US$3 budget: ~/lockstock-data/run/io-NAME.json
```

- Public address: `https://silo.idli.cc/lockstock`, behind Cloudflare Access (setup in
  [docs/events.md](docs/events.md)). `gateway.env` sets `LOCKSTOCK_PUBLIC_URL` and `LOCKSTOCK_ROUTES`.

- Upstream: idli-remote, key in `~/.config/idlisseus/openrouter.json`. To answer Desktop's Claude names with
  another model: `LOCKSTOCK_ROUTES='{"anthropic/claude-sonnet-5.5": "deepseek/deepseek-v4.1-flash"}'` in
  `gateway.env`.
- State per person (not in Git): `~/lockstock-data/<person>/` holds the workspace (files, vault, minis,
  exports), `gateway.jsonl` and `usage.jsonl`. Keys are in `~/.config/lockstock/keys.json`, stored hashed.
- `RAW=1 gateway/ctl.sh start` also keeps pre-masking captures. Use it only with synthetic data.

### Runtime State & Live Logs (Outside Git)

All live logs, user files, vaults, and credentials stay outside this repository (and are ignored in `.gitignore` so
no PII or large runtime output can be committed):

| On-disk path | Written by | Contents |
| --- | --- | --- |
| `~/lockstock-data/<person>/gateway.jsonl` | `gateway/gateway.py` (`Gateway.log`) | Per-request timing, token counts, HTTP/MCP tool telemetry (no raw prompt text) |
| `~/lockstock-data/<person>/usage.jsonl` | `gateway/gateway.py` (`UsageTap`) | Per-turn upstream token usage and USD spend against budget |
| `~/lockstock-data/<person>/workspace/` | `gateway/ioservice.py` (`Workspace`) | Uploaded spreadsheets (`datasets/`), consent `meta.json`, `vault/session.json`, `active_scope.json`, `pii_choices.json`, published `minis/`, and `exports/` |
| `~/lockstock-data/<person>/raw/` | `gateway/gateway.py` (`--raw-log` / `RAW=1`) | Pre-masking wire captures (synthetic test accounts only) |
| `~/lockstock-data/run/gateway.out` & `gateway.pid` | `gateway/ctl.sh` | Background gateway stdout/stderr log and PID file |
| `~/lockstock-data/run/io-<person>.json` | `gateway/ctl.sh config` / `gateway/gateway.py event-config` | Per-person Claude Desktop config holding their IO key and Cloudflare token |
| `~/.config/lockstock/keys.json` & `gateway.env` | `gateway/gateway.py` (`Keys`) / operator | Hashed user keys, budgets, and gateway environment settings |
| `~/.config/idlisseus/openrouter.json` | Operator | Upstream `idli-remote` API key |
| `benchmarks/out/` (local only, gitignored) | `benchmarks/` scripts | Benchmark JSONL logs and run outputs |

## Layout

- `gateway/gateway.py`: the gateway. It speaks Anthropic's API, checks IO keys and budgets, routes models, and
  masks through io's proxy. Also the `event-config` and `issue-key` commands.
- `gateway/ioservice.py`: the IO service. Files, the drop and review pages, coded queries, minis and Excel exports.
- `gateway/hosted_mcp.py`: IO's tools for Claude, hosted on IO (what event laptops use).
- `mcp/io_mcp.py`: the same tools as a local MCP that reads attached files. It needs Python on the computer, so
  it's for IT-managed installs and development.
- `desktop/`: the IT-managed config (`managed-settings.json`) and its key helper.
- `tests/`:
  - `test_gateway.py`: run with `.venv/bin/python -m unittest tests/test_gateway.py`. It uses a fake
    model and a fake scanner, so it needs no internet.
  - `audit_wire.py`: checks private values against what left the gateway.
  - `fixtures/`: synthetic data.
  - `desktop/`: the headless Desktop harness, `drop_and_share.py` (one file) and `drop_many.py` (a folder).
- `docs/`, `narrative/`, `chronology/`: as in io and silo.
