# 2026-12-12 15:00 IST - Insight Out Witness Lab Investigation: Experiments 7, 8, and Final Report

## Experiment 7 - MCP Interfaces and Minis (PARTIAL for MCP Apps; PASS for Browser-Hosted Mini)
- Extended `experiments/witness-lab/test_mcp_server.py --mcp-app` with `review_memory_proposals` returning `_meta.ui.resourceUri = "ui://witness/proposals-widget"` and `resources/read` serving `text/html;profile=mcp-app`.
- **Native MCP Apps in 3p Chat:**
  - Verified Claude Desktop 6.28899.6 recognizes `_meta.ui.resourceUri` on `managedMcpServers` with zero Claude subscription, automatically called `resources/read` on `ui://witness/proposals-widget`, and mounted a sandboxed iframe.
  - **External dependency caught in `main.log`:** Desktop loaded the widget inside Anthropic's hosted sandbox origin (`https://<hash>.claudemcpcontent.com`) rather than locally unless overridden via `userContentRendererUrl`.
  - Inline iframe stayed collapsed (`0px`) without the full `@modelcontextprotocol/ext-apps` handshake; Desktop also cached the first `resources/read` response across chats until restart.
- **Browser-Hosted Alternative (`experiments/witness-lab/exp7_browser_judge_mini.py`):**
  - 90-line local/Silo-hosted HTML Judge review page tested via Playwright: displayed 3 proposed updates, Approve clicked on `UPD-1` immediately persisted to `memory.md`, Reject clicked on `UPD-2` updated badge cleanly, zero external domains or subscriptions required.

## Experiment 8 - Browser Recording and Remote STT (PASS for Mic + Chunked Retry + DGX Whisper; Browser/OS Caveats Documented for Tab Capture)
- Built `experiments/witness-lab/exp8_stt_recorder.py`: self-signed HTTPS server (`127.0.0.1:8885`) + local GPU `whisper-large-v3-turbo` (`/mnt/seagate/silo/voice-robust/models/whisper-large-v3-turbo`) writing timestamped transcripts straight into the shared Witness workspace.
- Tested live in headless Chromium via Playwright using synthetic speech replay (`edacc000.clean.wav`) and an armed `HTTP 503` drop on Chunk #0:
  - Browser reported `isSecureContext=true | getUserMedia=true | getDisplayMedia=true | MediaRecorder=true`.
  - Chunk #0 failed with `HTTP 503`, automatically retried after 500ms, and succeeded (`duplicate=false`); all 4 WebM/Opus chunks uploaded cleanly.
  - DGX GPU Whisper transcribed the merged audio in `1.08s` and saved `transcripts/recorded_20261212_092701_a4d504.txt` with `[00:00 - 00:07]` timestamps.
- Documented browser/OS limits: `getDisplayMedia` tab audio works in Chromium on Windows/macOS/Linux for *browser tabs*, is unsupported in Safari/Firefox for system audio, and is NOT universal OS/Zoom/Meet desktop audio capture.

## Report and Cleanup
- Shut down all disposable local experiment daemons (gateway `:8879`, Xvfb `:51`, Witness MCP `:8881`, HTTPS Whisper STT `:8885`, isolated Claude Desktop).
- Total inference spend across all 83 DeepSeek V4.1 Flash calls in all 8 experiments: `350,041` input tokens (`+668,274` cache read), `58,315` output tokens, estimated `$0.0507`.
- Verified existing Lockstock test suite passes (`42/42`).
- Published full investigation report in `docs/witness-lab-architecture-report.md` and reproduction guide in `experiments/witness-lab/README.md`.
