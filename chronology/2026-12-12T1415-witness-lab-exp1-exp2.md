# 2026-12-12 14:15 IST - Insight Out Witness Lab Investigation: Experiments 1 and 2 Complete

## Setup
- Built an isolated, synthetic-only experiment harness without touching production `~/.config/lockstock/`, `~/lockstock-data/`, or `~/.config/Claude-3p/`:
  - Disposable Lockstock gateway on `http://127.0.0.1:8879` routing `anthropic/claude-sonnet-5.5` and `anthropic/claude-haiku-5.5` to `deepseek/deepseek-v4.1-flash` via `idli-remote`, with `--raw-log` enabled.
  - Headless `Xvfb :51` (`1600x1000x24`) running stock `claude-desktop 6.28899.6` (arm64 `.deb`, Electron 45.3.3, embedded `claude-cli/2.1.330` local-agent SDK `0.3.330`) inside an isolated `$HOME=/tmp/witness-lab-runtime/home`.
  - Note: Claude Desktop refuses `--remote-debugging-port` (`refusing to start - a debugging or network-override switch is present`), so all Desktop tests are driven via `xdotool` + screenshots.

## Experiment 1 - Native Skills in Stock Desktop Chat (PASS)
- `Customize -> Skills -> + Add -> Upload skill` works natively in 3p Gateway mode with **zero Claude subscription**. Accepts bare `.md` files with YAML frontmatter (`name`, `description`) as well as `.zip` / `.skill`.
- Installed skills are stored in `~/.config/Claude-3p/local-agent-mode-sessions/skills-plugin/00000000-0000-4000-8000-000000000001/<org-uuid>/skills/<name>/SKILL.md`.
- Dropping skills into `~/.claude/skills/` is **not** discovered by Desktop Chat; UI upload is required to register a skill in Desktop's plugin manifest.
- Verified both **explicit invocation** (`/clerk` autocomplete popup -> `[CLERK-V1]` output) and **automatic discovery** (without `/clerk`, DeepSeek autonomously called the native `Skill` tool `anthropic-skills:clerk`, shown as `Loaded a skill >` -> `[CLERK-V1]` output).
- Verified live skill modification: editing `clerk/SKILL.md` to `[CLERK-V2-EDITED]` + 5th bucket `Budget Impact` took effect immediately in the next chat with no Desktop restart.
- Wire trace finding: in default Unified Claude mode (`desktopHome` unset), Desktop launches `local-agent` (`claude-cli/2.1.330`) and still offers host `Read` and `Glob` tools alongside `Skill` and MCP tools.

## Experiment 2 - Remote MCP in Desktop Chat + Persistent Memory (PASS, with Silo masking caveat)
- Deployed `experiments/witness-lab/test_mcp_server.py` on `http://127.0.0.1:8881/mcp` (Streamable HTTP JSON-RPC 2.0, Bearer auth header, workspace-jailed `echo`, `list_files`, `read_file`, `write_file`).
- Configured via `managedMcpServers` with `headers: {"Authorization": "Bearer ..."}` and per-tool `toolPolicy` (`echo`/`list_files`/`read_file`: `"allow"`, `write_file`: `"ask"`).
- Verified direct connection from Desktop (`Claude/6.28899.6`, `127.0.0.1`) with Bearer header sent on every RPC (`server/discover`, `initialize`, `notifications/initialized`, `tools/list`, `tools/call`) and zero Claude subscription.
- Verified per-tool approval enforcement: `echo`, `list_files`, `read_file` executed without prompting; `write_file` paused with native `Claude wants to use Write file from witness` (`Deny` / `Allow once`) prompt.
- Demonstrated cross-chat persistent memory without conversation history:
  - Chat 1 (Clerk): read `transcripts/transcript_01_watershed.txt` and `transcript_02_watershed.txt` via MCP, wrote `summaries/meeting_01_summary.md` and `summaries/meeting_02_summary.md`.
  - Chat 2 (fresh chat, Historian): `/historian` read `memory.md` + both summaries via MCP, reconciled the vendor switch (Riverstone -> Hilltop), valve inspection closure, and risk change, and wrote structured `proposals/pending_updates.json` without modifying `memory.md`.
- **Important Silo/ccproxy finding:** Lockstock masks PII inside MCP `read_file` tool results going out to DeepSeek (`Asha Menon` -> `NAME_001`), and intentionally does not unmask `tool_use` inputs coming back. Consequently, `write_file` to an external MCP server persisted `NAME_001`/`NAME_002`/`NAME_003` in the saved summaries and JSON proposals unless the MCP server shares Lockstock's vault or Lockstock selectively restores arguments for trusted workspace tools.
