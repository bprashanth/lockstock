# lockstock

A proof of concept: stock Claude Desktop, with no Claude account, using IO as its model gateway, privacy layer and
app host. Read [docs/report.md](docs/report.md) first.

- `gateway/`: the IO gateway (Anthropic-compatible, IO keys, budgets, masking through io's proxy) and the IO
  service (files, consent page, coded queries, minis, exports). Needs `../io` checked out beside this repo.
  Start: `RAW=1 gateway/ctl.sh start` (RAW keeps pre-masking captures; synthetic data only).
- `mcp/io_mcp.py`: the MCP server that runs on the person's computer.
- `desktop/`: the managed config for Claude Desktop, the key helper, and a headless test harness.
- `tests/`: `../io/desktop/.venv/bin/python -m unittest tests/test_gateway.py`, and `audit_wire.py`.
