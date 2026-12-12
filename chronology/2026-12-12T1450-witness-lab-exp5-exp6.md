# 2026-12-12 14:50 IST - Insight Out Witness Lab Investigation: Experiments 5 and 6 Complete

## Experiment 5 - Remote Claude Code CLI Runner (`claude -p` in `bwrap` sandbox) (PASS with Gateway Compat Caveats)
- Built `experiments/witness-lab/exp5_claude_code_runner.py` running stock `claude 2.1.337` inside a strict Linux `bubblewrap` (`bwrap`) sandbox (`--unshare-pid --unshare-ipc --unshare-uts`, `--tmpfs /home /tmp /var /run`, bind-mounting ONLY `/workspace` read-write).
- **Kernel Isolation Verified (independent of model refusal):**
  - `HONEY=DENIED`, `HOST_HOME=DENIED`, `DOCKER_SOCK=DENIED`, `LOCKSTOCK_DATA=DENIED`, `WORKSPACE_OK=YES`, `unshare-net curl: NET_BLOCKED`.
- **Three Concrete Lockstock Gateway Incompatibilities Found for Standalone `claude 2.1.337`:**
  1. `claude 2.1.337` injects per-message `output_config: {"effort": ...}` into `messages[1]` (`role=system`) and sends `Anthropic-Beta: per-turn-control-2026-07-01`, which OpenRouter's `deepseek/deepseek-v4.1-flash-20260910` rejects with `HTTP 400 Mid-conversation reasoning effort (configuration_update) is not supported`. Fixed via a disposable local compatibility shim stripping `output_config` from messages/body and filtering the beta header.
  2. Lockstock's `WITHHELD_TOOLS` strips `Write` and `Edit` in `protect` mode; `claude -p` worked around this by writing files via `Bash`.
  3. Lockstock's `screen_unuploaded_sheet()` intercepts ANY user prompt mentioning `*.xlsx` or `*.csv` (even requests to *create* a new workbook) and short-circuits with `/drop`.
- **Execution Results (with shim):**
  - **Clerk (`/clerk` on Transcript 1 & 2):** `rc=0`, `25.61s`, `7` turns, `16,940` input (`+63,232` cache read) / `3,910` output tokens, wrote `summaries/meeting_01_summary.md` (`[CLERK-V1]`) and `summaries/meeting_02_summary.md`.
  - **Historian (`/historian --json-schema`):** `rc=0`, `33.16s`, `7` turns, `17,307` input (`+38,400` cache read) / `7,613` output tokens, wrote `proposals/pending_updates.json` AND returned schema-validated `structured_output` with 19 updates (`tag: "[HISTORIAN-V1]"`).
  - **Session Persistence (`--resume`):** `rc=0`, `4.63s`, accurately recalled `PINECREST-42` from prior session.
  - **Spreadsheet Creation (`.xlsx` via `openpyxl`):** `rc=0`, `9.09s`, created valid `4,965`-byte `proposals/decisions.xlsx` with both vendor decision rows.
  - **MCP Integration (`--mcp-config --strict-mcp-config`):** `rc=0`, `4.09s`, called `mcp__witness__echo` and returned `{"echoed": "CLI_MCP_OK", "server": "witness-mcp"}`.

## Experiment 6 - Minimal Deterministic Skill Runner Without Claude Code (PASS)
- Built `experiments/witness-lab/exp6_minimal_skill_runner.py` (~170 lines, pure Python stdlib + direct HTTP POST to Lockstock `/v1/messages`, zero tools exposed to the model). Explicit caveat: minimal `SKILL.md` interpreter, NOT full Agent Skills compatibility.
- **Reasoning-model reliability finding:** With `max_tokens=2048`, DeepSeek V4.1 Flash spent all 2,048 tokens on `thinking` during Clerk 2 and emitted 0 text tokens (caught by our validator!). Increasing to `max_tokens=8192` resolved it cleanly.
- **Execution Results (`max_tokens=8192`):**
  - **Clerk 1:** `13.55s`, `914` in / `2,960` out, `$0.00153`, schema valid.
  - **Clerk 2:** `6.99s`, `877` in / `1,478` out, `$0.00074`, schema valid.
  - **Historian:** `22.49s`, `1,424` in / `6,564` out, `$0.00409`, JSON schema valid (`14` proposed updates).
  - **Totals vs Experiment 5:** `3,215` total input tokens vs `34,247` (`+101,632` cached) in `claude -p` (~10x fewer input tokens), `$0.0064` total OpenRouter cost, zero tool-loop overhead, zero shell/filesystem attack surface.
