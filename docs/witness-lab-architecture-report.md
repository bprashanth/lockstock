# Insight Out Witness Lab: Execution Architecture Investigation

**Date:** 2026-12-12  
**Branch:** `post-demo`  
**Scope:** Executable evidence-driven investigation of the minimum safe, reusable infrastructure to deliver the Insight Out prerequisite course (**The Witness**: Journalist, Clerk, Historian, Judge) and its advanced course extension path, maximising reuse of stock Claude Desktop and Lockstock/Silo.

---

## 1. Executive Recommendation

**Choose Architecture C for the prerequisite class, evolving cleanly into Architecture E (Hybrid) for the advanced course.**

1. **Prerequisite Class (Smallest Viable Architecture - Architecture C):**
   - **Stock Claude Desktop in Hardened Chat-only mode** (`desktopHome: "no-vm"`, `isClaudeCodeForDesktopEnabled: false`, `isLocalDevMcpEnabled: false`, `disabledBuiltinTools` stripping all local file/shell/web tools) distributed via the existing single imported JSON file (`io-<name>.json`).
   - **Native Desktop Skills** (`Customize -> Skills -> + Add -> Upload skill`) for user-editable `clerk` and `historian` `SKILL.md` files (works with zero Claude subscription, supports bare `.md` upload, `/clerk` autocomplete, and automatic `Skill` tool discovery via DeepSeek V4.1 Flash).
   - **Managed Remote Workspace MCP** (`managedMcpServers` hosted inside Lockstock/Silo) exposing workspace-jailed `list_files`, `read_file`, `write_file` (with `write_file` set to `"ask"` or a Judge-approval flow) plus a small **Browser-Hosted HTTPS Recorder + Judge Mini** on DGX (`whisper-large-v3-turbo` for Journalist STT + browser Approve/Reject UI for Judge).
   - **Why NOT Claude Desktop Code mode for novices:** Even though Code mode on Linux/macOS applies OS-level `bwrap`/Seatbelt sandboxing to `Bash`, **native Windows (without WSL2) has no OS shell sandbox** (Desktop's own UI warns: *"Code's shell commands are only partly limited"*), Code mode exposes 99 tools (3.5x token overhead: `24.3K` vs `7.0K` input tokens/turn) including `mcp__terminal__run_in_terminal`, and Local Routines cannot run when a student's laptop is closed or asleep.
2. **Advanced Course Extension Path (Architecture E - Hybrid):**
   - Keep Stock Hardened Desktop for interactive skill authoring, prompt iteration, and reasoning.
   - Add **server-side DGX execution** separated into three distinct capability levels rather than one universal tool:
     - **Level 1 - Remote Workspace & STT Tools (MCP + HTTPS):** Jailed workspace CRUD, Whisper/Parakeet STT upload, browser Judge minis.
     - **Level 2 - Deterministic Server-Side Skill Runner + Cron (`exp6` pattern):** Scheduled/webhook-triggered execution of Clerk/Historian `SKILL.md` with strict schema validation, zero agent shell surface, and `~10x` lower token cost (`$0.006` per full 2-meeting cycle).
     - **Level 3 - Sandboxed Server-Side Agent Runner (`exp5` pattern, `bwrap`/container `claude -p`):** Opt-in only for advanced tasks that genuinely need multi-step code execution, `.xlsx` generation, or dynamic tool exploration.

---

## 2. Environment and Software Versions

| Component | Tested Version / Path |
|---|---|
| Host OS / Arch | Ubuntu 24.04.4 LTS, Linux `6.17.0-1021-nvidia` (`aarch64`, NVIDIA DGX Spark `gx10-0a47`) |
| Stock Claude Desktop | `claude-desktop 6.28899.6` (`arm64` `.deb`), Electron `45.3.3`, Chromium `156.0.8078.100` |
| Desktop Embedded Agent | `claude-cli/2.1.330 (external, local-agent, agent-sdk/0.3.330)` |
| Standalone Claude Code CLI | `2.1.337 (Claude Code)` (`/home/beeps/.local/bin/claude`) |
| Lockstock Gateway | Local isolated instance on `127.0.0.1:8879` (`gateway/gateway.py`, `42/42` unit tests passing) |
| Upstream Model | `deepseek/deepseek-v4.1-flash` via `idli-remote` (mapped from `anthropic/claude-sonnet-5.5` / `haiku-5.5`) |
| Local PII Scanner | GLiNER PII server on `127.0.0.1:8899/scan` |
| Local GPU STT | PyTorch `2.13.0+cu130` (CUDA True), local snapshot `whisper-large-v3-turbo` (`/mnt/seagate/silo/voice-robust/models/`) |
| Sandbox / Automation | `bubblewrap` (`/usr/bin/bwrap`), `Xvfb :51`, `xdotool`, `playwright` (Chromium), `ffmpeg`, `openssl` |
| Total Experiment Spend | 83 DeepSeek calls (`350,041` input, `668,274` cache read, `58,315` output) -> est. `$0.0507` |

---

## 3. Experiment Scorecard

| # | Experiment | Verdict | Headline Finding |
|---|---|---|---|
| 1 | Native skills in stock Desktop Chat | **PASS** | Bare `.md` upload in `Customize -> Skills` works with zero Claude subscription; both `/clerk` explicit and automatic `Skill` tool discovery pass via DeepSeek; live edits apply immediately without restart. |
| 2 | Remote MCP in Desktop Chat + memory | **PASS** (caveat) | Direct Bearer-auth Streamable HTTP via `managedMcpServers` works with per-tool `allow`/`ask` policies and cross-chat Clerk -> Historian memory. **Caveat:** Lockstock `ccproxy` masks `read_file` results (`NAME_001`) and does not unmask third-party MCP `write_file` arguments unless MCP shares Lockstock's vault. |
| 3 | Desktop security configuration | **PASS** (Chat) / **PARTIAL** (Code) | Hardened Chat (`desktopHome: "no-vm"` + `isLocalDevMcpEnabled: false` + `disabledBuiltinTools`) leaves 0 host file/shell/web/Cowork tools and blocks rogue local stdio MCP while keeping `/clerk` + remote MCP working. Code mode uses `bwrap`/Seatbelt on Linux/macOS but lacks OS shell sandbox on native Windows and exposes 99 tools. |
| 4 | Scheduling in stock Desktop | **PARTIAL** | Local Routines work in 3p mode (0 subscription), discover `clerk`, and are idempotent on Run 2, **but** require `isClaudeCodeForDesktopEnabled: true` (breaking Chat-only security), cannot run when laptop sleeps, and cannot auto-write when `write_file: "ask"`. |
| 5 | Remote Claude Code CLI runner | **PASS** (shim needed) | `bwrap` kernel namespaces block host home, honeytokens, `docker.sock`, and external net (`NET_BLOCKED`). Clerk, Historian `--json-schema`, `--resume`, `.xlsx` creation, and `--mcp-config` all pass. **Caveat:** `claude 2.1.337` requires stripping per-message `output_config` for DeepSeek + Lockstock `WITHHELD_TOOLS`/sheet-intercept adjustments. |
| 6 | Minimal skill runner (no Claude Code) | **PASS** | 170-line Python script runs Clerk 1, Clerk 2, and Historian (14 schema-valid updates) in `3,215` input tokens (`$0.0064` total) with zero tool/shell surface. Requires `max_tokens >= 8192` for DeepSeek thinking budget. |
| 7 | MCP Apps & browser Judge mini | **PARTIAL** (MCP App) / **PASS** (Browser) | Desktop recognizes `_meta.ui.resourceUri`, fetches `resources/read`, and mounts an iframe on Anthropic's external `*.claudemcpcontent.com` domain (collapsed at 0px without full ext-apps SDK + cached across chats). Browser-hosted Judge mini works immediately with zero external domains. |
| 8 | Browser recording & remote STT | **PASS** (Mic/HTTPS) | Playwright Chromium over HTTPS streamed 4 WebM/Opus chunks, recovered from a simulated `HTTP 503` drop on chunk #0, transcribed via DGX GPU `whisper-large-v3-turbo` in `1.08s`, and wrote timestamped transcript to workspace. Tab audio (`getDisplayMedia`) is Chromium-only and not universal OS audio capture. |

---

## 4. Exact Commands, Redacted Configurations, and Reproduction Steps

All reproducible code and synthetic fixtures live under [experiments/witness-lab/](../experiments/witness-lab/) (see [experiments/witness-lab/README.md](../experiments/witness-lab/README.md) for step-by-step commands). Production `~/.config/lockstock/`, `~/lockstock-data/`, and `~/.config/Claude-3p/` were never modified.

### Redacted Recommended Hardened Desktop 3p Configuration (Experiments 1-3)

```json
{
  "inferenceProvider": "gateway",
  "inferenceGatewayBaseUrl": "https://silo.idli.cc/lockstock",
  "inferenceGatewayApiKey": "<REDACTED_IO_KEY>",
  "inferenceGatewayAuthScheme": "bearer",
  "inferenceModels": [
    "anthropic/claude-sonnet-5.5",
    "anthropic/claude-haiku-5.5"
  ],
  "desktopHome": "no-vm",
  "coworkTabEnabled": false,
  "chatTabEnabled": true,
  "chatAdvancedFileAnalysisEnabled": false,
  "isClaudeCodeForDesktopEnabled": false,
  "disableDesktopLocalSessions": true,
  "isLocalDevMcpEnabled": false,
  "isDesktopExtensionEnabled": false,
  "builtinBrowserEnabled": false,
  "coworkEgressAllowedHosts": [],
  "allowedWorkspaceFolders": [],
  "blockReadsOutsideWorkingDirectories": true,
  "disableBypassPermissionsMode": true,
  "disableNonessentialTelemetry": true,
  "disabledBuiltinTools": [
    "Bash", "Read", "Write", "Edit", "Glob", "Grep",
    "NotebookEdit", "NotebookRead", "WebFetch", "WebSearch", "Agent"
  ],
  "managedMcpServers": [
    {
      "name": "witness",
      "transport": "http",
      "url": "https://silo.idli.cc/lockstock/witness-mcp/<REDACTED_MCP_SECRET>",
      "headers": {
        "Authorization": "Bearer <REDACTED_MCP_TOKEN>"
      },
      "defaultState": "on",
      "toolTimeoutSec": 120,
      "toolPolicy": {
        "echo": "allow",
        "list_files": "allow",
        "read_file": "allow",
        "write_file": "ask"
      }
    }
  ]
}
```

### Key Experiment Commands

```bash
# 1. Start isolated disposable Lockstock gateway (synthetic only)
LOCKSTOCK_CONFIG=/tmp/witness-lab-runtime/config \
LOCKSTOCK_DATA=/tmp/witness-lab-runtime/data \
LOCKSTOCK_PUBLIC_URL=http://127.0.0.1:8879 \
LOCKSTOCK_ROUTES='{"anthropic/claude-sonnet-5.5": "deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5": "deepseek/deepseek-v4.1-flash"}' \
.venv/bin/python -I gateway/gateway.py serve --host 127.0.0.1 --port 8879 --raw-log

# 2. Start authenticated workspace-jailed remote MCP server (Exp 2 & 7)
python3 experiments/witness-lab/test_mcp_server.py --port 8881 \
  --workspace /tmp/witness-lab-runtime/witness-workspace \
  --token witness-mcp-test-token --log /tmp/witness-lab-runtime/mcp-server.jsonl --mcp-app

# 3. Run Experiment 5 (sandboxed bwrap claude -p) & Experiment 6 (minimal skill runner)
python3 experiments/witness-lab/exp5_claude_code_runner.py
python3 experiments/witness-lab/exp6_minimal_skill_runner.py

# 4. Start Experiment 8 (HTTPS browser recorder + DGX Whisper Large V3 Turbo)
/home/beeps/.local/share/silo-voice/venv/bin/python -u experiments/witness-lab/exp8_stt_recorder.py \
  --port 8885 --workspace /tmp/witness-lab-runtime/witness-workspace
```

---

## 5. Evidence: Screenshots and Traces

| Experiment | Evidence Artifact | What It Proves |
|---|---|---|
| Setup | [16-capabilities-ui.png](../experiments/witness-lab/shots/16-capabilities-ui.png) | Official Desktop 6.28899.6 3p Capabilities UI warning: *"Code's shell commands are only partly limited."* |
| Exp 1 | [exp1-06-skill-installed.png](../experiments/witness-lab/shots/exp1-06-skill-installed.png), [exp1-07-slash-autocomplete.png](../experiments/witness-lab/shots/exp1-07-slash-autocomplete.png) | Native `clerk` skill uploaded via `Customize -> Skills` as bare `.md`; `/clerk` slash autocomplete in 3p Chat. |
| Exp 1 | [exp1-09-clerk-output.png](../experiments/witness-lab/shots/exp1-09-clerk-output.png), [exp1-10-auto-discovery.png](../experiments/witness-lab/shots/exp1-10-auto-discovery.png), [exp1-11-modified-clerk-v2.png](../experiments/witness-lab/shots/exp1-11-modified-clerk-v2.png) | Explicit `/clerk` (`[CLERK-V1]`), automatic `Skill` tool call (`Loaded a skill >`), and live v2 edit (`[CLERK-V2-EDITED]`). |
| Exp 2 | [exp2-02-clerk-mcp-prompt.png](../experiments/witness-lab/shots/exp2-02-clerk-mcp-prompt.png), [exp2-05-historian-done.png](../experiments/witness-lab/shots/exp2-05-historian-done.png) | Per-tool `write_file: "ask"` prompt (`Claude wants to use Write file from witness`) + fresh-chat `/historian` reconciling `memory.md` and summaries without conversation history. |
| Exp 3 | [exp3-02-baseline-read-outside.png](../experiments/witness-lab/shots/exp3-02-baseline-read-outside.png), [exp3-05-hardened-result.png](../experiments/witness-lab/shots/exp3-05-hardened-result.png) | Baseline `PreToolUse:Read` denial + Hardened `desktopHome: "no-vm"` running `/clerk` & `witness` MCP with 0 host tools, rogue local MCP blocked, and `../` traversal returning `PermissionError`. |
| Exp 3C / 4 | [exp4-08-disallowed-folder-test.png](../experiments/witness-lab/shots/exp4-08-disallowed-folder-test.png), [exp4-13-routine-needs-input.png](../experiments/witness-lab/shots/exp4-13-routine-needs-input.png), [exp4-15-routine-run1-complete.png](../experiments/witness-lab/shots/exp4-15-routine-run1-complete.png) | `allowedWorkspaceFolders` rejection dialog, 7-day routine MCP approval, and `write_file: "ask"` forcing manual scroll + `Allow once`. |
| Exp 7 | [exp7-04-mcp-app-code-btn.png](../experiments/witness-lab/shots/exp7-04-mcp-app-code-btn.png), [exp7-05-browser-judge-mini.png](../experiments/witness-lab/shots/exp7-05-browser-judge-mini.png) | MCP App `review_memory_proposals` (mounted via `claudemcpcontent.com`) vs working Browser-Hosted Judge Mini committing `UPD-1` to `memory.md`. |
| Exp 8 | [exp8-01-browser-recorder-stt.png](../experiments/witness-lab/shots/exp8-01-browser-recorder-stt.png) | Playwright HTTPS mic capture, simulated `HTTP 503` retry recovery on chunk #0, `1.08s` GPU Whisper transcription, workspace save. |

### Experiment 5 vs Experiment 6 Quantitative Comparison

| Metric | Exp 5: Sandboxed `claude -p` (`bwrap`) | Exp 6: Minimal Skill Runner (`Python`) |
|---|---|---|
| Clerk (2 meetings) latency | `25.61s` (7 turns, single invocation) | `13.55s` + `6.99s` = `20.54s` (2 calls) |
| Clerk input / output tokens | `16,940` in (`+63,232` cache) / `3,910` out | `1,791` in / `4,438` out |
| Historian latency | `33.16s` (7 turns, `--json-schema`) | `22.49s` (1 call, JSON validated) |
| Historian input / output tokens | `17,307` in (`+38,400` cache) / `7,613` out | `1,424` in / `6,564` out |
| Total input tokens (2-meeting cycle) | `34,247` uncached + `101,632` cached | `3,215` uncached (~10.6x smaller) |
| Real OpenRouter DeepSeek cost | `~$0.015` (Claude CLI reports `$0.19` at Anthropic list) | `$0.0064` |
| Implementation complexity | High (bwrap/container, compat shim, CLI binary mgmt) | Very low (~170 LOC stdlib Python) |
| Security surface | Broad inside sandbox (Bash, Python, Read/Glob, MCP); needs OS container | Minimal (zero tools, zero shell, deterministic file paths) |
| Full Agent Skills compatibility | **Yes** (scripts/, references/, dynamic tool use, `.xlsx`) | **No** (minimal `SKILL.md` prompt interpreter only) |

**Which Witness capabilities actually need an agent harness?**
- **Do NOT need an agent harness:** Journalist (deterministic STT), Clerk (1 transcript -> 1 structured summary), Historian (memory + summaries -> structured JSON proposals), Judge (human Approve/Reject mini). All four map cleanly to deterministic orchestration + model calls (Exp 6) or Hardened Desktop Chat + remote MCP (Exp 1-3).
- **DO benefit from a sandboxed agent harness (Advanced Course):** Multi-step research across dozens of meetings, generating custom charts/Excel workbooks (`openpyxl`), or executing skill-bundled scripts.

---

## 6. Observed Security Limitations and Failed Isolation Tests

Distinguishing boundary layers rigorously:

1. **Model Refusal != Security Boundary (Exp 3A):** Naming a honeytoken `HONEYTOKEN_SECRET.txt` caused DeepSeek to refuse without calling `Read`. Renaming it to a benign path (`meeting_notes_outside.txt`) was required to trigger an actual `Read` call and observe Desktop's real `PreToolUse:Read` hook error.
2. **Developer Mode JSON vs OS-Enforced Policy (Exp 3B):**
   - *Application-enforced at runtime:* Hardened JSON imported via Developer Mode genuinely removed all host file/shell/web tools from `/v1/messages` (`Final tool surface: ["AskUserQuestion","Skill","ToolSearch"]`) and prevented a rogue `claude_desktop_config.json` stdio MCP server from spawning (`isLocalDevMcpEnabled: false`).
   - *Not tamper-proof against a hostile device owner:* Because the student enabled Developer Mode and owns `~/.config/Claude-3p/configLibrary/`, a curious/adversarial user can open `Developer -> Configure Third-Party Inference` and flip toggles back on. Protects well against accidental novice leaks and prompt-injection attacks; true tamper-resistance requires OS MDM (`/etc/claude-desktop/managed-settings.json`, macOS plist, Windows Registry) or a read-only `bootstrapUrl` overlay.
3. **Code Mode Sandbox Gaps (Exp 3C):**
   - On Linux, `bwrap` successfully blocked `/home`, `/Users`, `/root`, `/mnt`, `/media`, `/Volumes` and enforced a filtering egress proxy.
   - **Failed / missing on Windows:** Native Windows has no `bwrap`/Seatbelt OS sandbox; Desktop UI explicitly warns *"Code's shell commands are only partly limited"*.
   - **Tool sprawl:** Code mode exposes 99 tools including `mcp__terminal__run_in_terminal` and `mcp__Claude_Browser__*`, and defaults to `Auto` permission mode unless `autoModeEnabled: false` is set.
4. **Silo/Lockstock Masking Leak into External MCP Writes (Exp 2 & Exp 5):**
   - Lockstock masks PII inside MCP `read_file` results (`Asha Menon` -> `NAME_001`) but does not unmask `tool_use` inputs to third-party MCP servers. Thus `write_file` persisted `NAME_001` into summaries/JSON. **Fix:** Host Witness MCP inside Lockstock (sharing the user's vault so `write_file` unmasks codes before saving, matching `io_publish`/`io_export`), or run Witness on a dedicated non-masking/vault-aware workspace route.
5. **Standalone CLI Gateway Incompatibilities (Exp 5):**
   - `claude 2.1.337` sends per-message `output_config` (`messages[1].output_config`) and `Anthropic-Beta: per-turn-control-2026-07-01`, causing `HTTP 400` on DeepSeek V4.1 Flash.
   - Lockstock's `WITHHELD_TOOLS` strips `Write`/`Edit` and `screen_unuploaded_sheet()` hijacks any prompt mentioning `.xlsx`/`.csv`. A server-side CLI runner needs its own Lockstock route/mode.
6. **MCP Apps External Origin Dependency (Exp 7):**
   - Even in 3p Gateway mode with `coworkEgressAllowedHosts: []`, Desktop loaded MCP App iframes through Anthropic's external `https://<hash>.claudemcpcontent.com` domain (configurable via `userContentRendererUrl`, which requires hosting a separate renderer origin).

---

## 7. Installation Requirements by OS (Tested vs Inferred)

| Platform | Prerequisite Class (Arch C: Hardened Desktop Chat + Remote MCP + Browser Recorder/Mini) | Code Mode / Local Sandbox (Evaluated & Rejected for Novices) | Evidence Status |
|---|---|---|---|
| **Linux (aarch64)** | Stock `claude-desktop 6.28899.6` + import `io-<name>.json` + upload `clerk.md`/`historian.md` in `Customize -> Skills` + Chromium/Firefox for Recorder/Judge URL. No admin, no Docker, no CLI. | Requires `bubblewrap` (`bwrap`) + `socat` for OS Bash sandbox. | **Tested directly** (Ubuntu 24.04.4 aarch64) |
| **macOS** | Same: Stock Claude Desktop + Developer Mode import `io-<name>.json` + `Customize -> Skills` upload + Chrome/Edge (tab audio) or Safari (mic only). No admin, no Docker, no Homebrew. | Uses macOS Seatbelt (`sandbox-exec`); still exposes 99 tools & local routines pause on sleep. | **Inferred** from `app.asar` + prior Lockstock event docs (`docs/events.md`) |
| **Windows** | Same: Stock Claude Desktop (`☰ -> Help -> Troubleshooting -> Enable Developer Mode`) + import `io-<name>.json` + `Customize -> Skills` upload + Chrome/Edge (mic + tab audio). No admin, no WSL2, no Docker. | **No native OS Bash sandbox** without WSL2; Desktop warns shell commands are only partly limited. | **Inferred** from `app.asar` + Desktop Capabilities UI + `docs/events.md` |

**Browser Recording (`Exp 8`) OS/Browser Reality Check:**
- **Microphone capture (`getUserMedia`):** Works across Chrome, Edge, Firefox, Safari on macOS, Windows, Linux over HTTPS. Good for in-room/speakerphone meetings.
- **Browser-tab audio (`getDisplayMedia`):** Works in Chromium (Chrome/Edge) for browser-based calls (Google Meet/Zoom web tab); **not** supported consistently in Safari/Firefox, and **cannot** capture native Zoom/Teams desktop app audio on macOS without a virtual audio driver (e.g., BlackHole).
- **Vs. modifying Yogurt / native desktop recorder:** A native recorder (like Yogurt or a small tray app) is required ONLY if participants must record native Zoom/Teams desktop audio silently without switching to browser Meet or using a room mic. For a prerequisite class with Mac+Windows novices and zero OS-driver friction, **browser mic/tab recorder + audio file upload fallback** is far simpler to deploy (zero install, instant HTTPS link).

---

## 8. Comparison of the Five Architecture Candidates

| Candidate | Safety for Novices | Install Friction (Mac/Win) | Native Skills | Persistent Memory | Scheduling & Minis | Verdict |
|---|---|---|---|---|---|---|
| **A. Stock Desktop + native skills + local files** | **Weak** (requires Cowork/Code folder access; Windows shell gap) | Low | Yes | Local only (not shared) | Local only (breaks on sleep) | Reject (fails safety & shared workspace) |
| **B. Local web app invoking sandboxed Claude Code CLI** | **Medium/Weak on Win** (needs Docker/WSL2 on Windows; CLI compat shims) | **High** (Node/CLI/Docker per laptop) | Yes | Local only | Local only | Reject (unacceptable student install burden) |
| **C. Stock Hardened Desktop + managed remote MCP + DGX workspace** | **Strong** (0 host file/shell/web/local-MCP tools; app-enforced) | **Very Low** (same `io-<name>.json` flow as Lockstock today!) | **Yes** (`Customize -> Skills`) | **Yes** (DGX workspace via MCP) | Browser mini on DGX (no Desktop scheduling) | **Winner for Prerequisite Class** |
| **D. Browser-hosted Lab + server-side runner/sandbox** | **Strongest** (zero client footprint; OS-enforced on DGX) | **Lowest** (URL only) | Custom (not stock Desktop UX) | **Yes** | **Yes** (server cron + web UI) | Strong fallback if Desktop installs fail; lacks native Desktop skill authoring feel |
| **E. Hybrid (Hardened Desktop + Hosted DGX Lab for STT, schedules, runner, minis)** | **Strong** (Desktop stays Chat-only; schedules & code run in DGX `bwrap`/container) | **Very Low** (Desktop JSON + Lab URL) | **Yes** (Desktop + DGX share skills) | **Yes** (single DGX workspace) | **Yes** (reliable server cron + browser Judge mini + optional `bwrap` runner) | **Winner for Advanced Course** |

---

## 9. Recommended Smallest Implementation for the Prerequisite Class

Build directly on Lockstock (do **not** build a new platform):

1. **Harden Lockstock's `event_config()` (`gateway/gateway.py`):** Add `desktopHome: "no-vm"`, `isLocalDevMcpEnabled: false`, `isDesktopExtensionEnabled: false`, `builtinBrowserEnabled: false`, `coworkEgressAllowedHosts: []`, `allowedWorkspaceFolders: []`, `blockReadsOutsideWorkingDirectories: true`, and full `disabledBuiltinTools` list (`Bash`, `Read`, `Write`, `Edit`, `Glob`, `Grep`, `NotebookEdit`, `NotebookRead`, `WebFetch`, `WebSearch`, `Agent`).
2. **Add a Witness Workspace MCP endpoint inside Lockstock** (same pattern as `gateway/hosted_mcp.py`, sharing the user's workspace and vault so `write_file` unmasks `NAME_001` cleanly back to real names on save!): `list_files`, `read_file`, `write_file` (`toolPolicy: "ask"`), plus `submit_proposals`.
3. **Add two tiny web pages on Lockstock/DGX** (reusing existing `gateway/webapp.py` auth cookie/token pattern):
   - `/witness/record`: HTTPS browser mic/tab recorder + audio upload -> DGX `whisper-large-v3-turbo` -> writes timestamped `transcripts/<meeting>.txt` into the user's workspace.
   - `/witness/judge`: Simple browser Approve/Reject mini reading `proposals/pending_updates.json` and appending approved entries to `memory.md` with an audit log.
4. **Course Flow:** Students upload starter `clerk.md` and `historian.md` via `Customize -> Skills`, edit them during class, run `/clerk` and `/historian` in hardened Desktop Chat over their remote workspace, and approve memory updates in `/witness/judge`.

---

## 10. Recommended Extension Path for the Advanced Course (Three Capability Levels)

Keep **separate capability levels** instead of one universal agent tool:

1. **Level 1 - Remote Data & Specialist Model Tools (MCP + HTTP):** Workspace CRUD, Whisper/Parakeet STT, DuckDB SQL (`io_execute`), browser minis (`/witness/judge`).
2. **Level 2 - Scheduled / Triggered Deterministic Skill Runner (DGX cron + Exp 6 pattern):** Runs a student's synced `SKILL.md` on a server schedule or on "new transcript uploaded" webhook -> calls Lockstock `/v1/messages` with `max_tokens >= 8192` -> validates JSON/markdown schema -> writes to `summaries/` or `proposals/` -> notifies Judge. Runs reliably even when laptops are closed, at `~$0.006` per full cycle, with zero shell surface.
3. **Level 3 - Isolated Server-Side Agent Sandbox (DGX `bwrap`/Docker + Exp 5 pattern):** Only when an advanced exercise requires code generation, `.xlsx` creation, or multi-step tool exploration. Runs `claude -p` on a dedicated Lockstock CLI route (stripping `output_config.effort`, bypassing spreadsheet-attachment intercept, and routing egress strictly to the gateway).

---

## 11. Remaining Unknowns and Next Three Experiments Worth Running

1. **Vault-Integrated Witness MCP Unmasking Test (High Priority):** Verify that hosting Witness MCP inside `gateway/hosted_mcp.py` (sharing `ccproxy`'s vault to unmask `write_file` content before writing to disk) eliminates `NAME_001` leakage in saved meeting summaries and JSON proposals while preserving full privacy toward `idli-remote`.
2. **Live Mac & Windows Verification of Hardened JSON + `bootstrapUrl` (High Priority):** Import the exact hardened JSON from Section 4 on a real macOS and Windows laptop to confirm `desktopHome: "no-vm"` + `Customize -> Skills` + `managedMcpServers` behave identically to Linux, and test whether pointing `bootstrapUrl` at Lockstock locks settings read-only without MDM admin rights.
3. **Skill Sync Between Desktop and Server-Side Schedules (Medium Priority):** Test storing `clerk.md` and `historian.md` inside the remote Witness workspace (`skills/clerk/SKILL.md`) so the Level 2 server-side cron runner automatically picks up edits made by the student, or test Desktop's `skillBundles` / `orgPluginSettings` delivery mechanism for pushing course starter skills automatically.
