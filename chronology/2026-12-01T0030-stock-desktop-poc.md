# 2026-11-30 22:50 to 2026-12-01 00:30 IST: stock Claude Desktop with IO behind it

Goal (.prompts/v0_claude_desktop.md): stock Claude Desktop, no Claude account, IO controls what the model sees.
Full write-up: [docs/report.md](../docs/report.md).

## Done
- Installed Claude Desktop 6.28899.6 (arm64 .deb from Anthropic's apt repo) on the DGX. Ran it headless on Xvfb :50
  with its own dbus and an empty-password keyring (`desktop/run-headless.sh`); drove it with xdotool, screenshots.
- Managed config at `/etc/claude-desktop/managed-settings.json`: gateway, IO key helper, Claude models, IO MCP, Code
  off, shell tool off, telemetry off. Opens with "No Claude.ai account needed".
- Gateway (`gateway/gateway.py`, port 8871) on io's masking proxy (`io/desktop/lib/ccproxy.py`, imported), upstream
  idli-remote. IO service (`gateway/ioservice.py`) on io's `privacy.py`. Local IO MCP (`mcp/io_mcp.py`).
- In Desktop: attach .xlsx, review page, real-name answers, follow-ups, dashboard mini with 5 versions, Excel
  export, CSV path, mini with Claude closed. Wire audit: 46 requests, 0 of 130 private values.
- 14 tests (`tests/test_gateway.py`), fake upstream.

## Found
- Attachments go only as a local path; xlsx can't be read in Chat without the shell; CSV can (now withheld).
- Desktop drops non-Claude model IDs from the picker, even with `behavesAs`.
- Secret links were passing through the model; now vault codes (`LINK_001`).
- Running the model's SQL on originals would leak through `substr`; it now runs on the coded copy.
- Mixed "Rs 4,210" cells broke Claude's averages; `io_read` now profiles columns.
- Native artifacts show codes (tool inputs keep codes); minis are the real-data path.

## Left running
- Gateway: `gateway/ctl.sh stop|restart` (pidfile in `~/lockstock-data/run/`).
- Desktop on Xvfb :50 (`pgrep -f /usr/lib/claude-desktop`), Firefox on :50, Xvfb :50 and openbox.

## Not touched
- io and silo repos (read only), production worktree, Docker Hub. Nothing pushed.
