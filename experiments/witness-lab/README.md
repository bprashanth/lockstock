# Witness Lab Architecture Investigation - Reproducible Experiments

Reproducible scripts, synthetic fixtures, skills, and screenshot evidence supporting [docs/witness-lab-architecture-report.md](../../docs/witness-lab-architecture-report.md).

All experiments use synthetic data only and isolated temporary runtime directories under `/tmp/witness-lab-runtime/`. They never modify production `~/.config/lockstock/`, `~/lockstock-data/`, or `~/.config/Claude-3p/`.

## Layout

- `fixtures/`: Synthetic meeting transcripts (`transcript_01_watershed.txt`, `transcript_02_watershed.txt`).
- `skills/`: Minimal Witness skills (`clerk/SKILL.md`, `historian/SKILL.md`).
- `test_mcp_server.py`: Authenticated Streamable HTTP MCP server (`echo`, `list_files`, `read_file`, `write_file`, plus `--mcp-app` `review_memory_proposals` widget) jailed to a synthetic workspace (Experiments 2 & 7).
- `exp5_claude_code_runner.py`: Sandboxed `bwrap` runner executing `claude -p` through Lockstock (with a local `output_config` compatibility shim) verifying isolation, `/clerk`, `/historian --json-schema`, `--resume`, `.xlsx` creation, and `--mcp-config` (Experiment 5).
- `exp6_minimal_skill_runner.py`: Minimal ~170-line Python `SKILL.md` runner calling Lockstock `/v1/messages` directly with schema validation and zero agent tools (Experiment 6).
- `exp7_browser_judge_mini.py`: Minimal browser-hosted Judge Approve/Reject mini writing approved updates to `memory.md` (Experiment 7B).
- `exp8_stt_recorder.py`: Self-signed HTTPS browser audio recorder + DGX GPU `whisper-large-v3-turbo` STT service with chunk retry recovery and workspace transcript saving (Experiment 8).
- `bench_generate_audio.py`: Generates the 3 benchmark audio corpora (`scripted` via `indic-parler-tts`, `agent_roleplay` improvised by `codex exec` + `claude -p` via Lockstock passthrough, and `human_edacc` real Indian-English speech) plus degraded distant-mic `*_userB.wav` files.
- `bench_witness_e2e.py`: End-to-end single-user (all 3 corpora) and 2-user sync/conflict/messy-bucket benchmark (`GPU Whisper STT -> /clerk -> /historian -> history.xlsx` via Lockstock `mode=passthrough`), reported in [docs/witness-lab-benchmark-report.md](../../docs/witness-lab-benchmark-report.md).
- `bench_review_ui.py`: Local/Tailscale read-only web reviewer (`--host 0.0.0.0 --port 8891`) with 6 tabs (3 original single-user arms, Part 2 conflict case, 180-clip Real EDACC Parakeet v3 vs Whisper comparison, and the v2 Reconciler + Thematic Brief flow), raw audio players, and `SKILL.md` viewers.
- `bench_parakeet_edacc.py`: Benchmarks `parakeet-tdt-0.6b-v3` vs `whisper-large-v3-turbo` vs `whisper-large-v3` on all 180 real Indian-English EDACC clips (`clean`, `gsm`, `farm_phone`) and stitches multi-channel conversations.
- `bench_v2_reconciler_historian.py`: Runs the simplified Witness v2 2-skill loop (Reconciler `/clerk` -> Thematic Report `/historian` + edit-and-rerun proof) using the winning STT model (`parakeet-tdt-0.6b-v3`).
- `build_starter_kits.py`: Builds the participant starter folders and ZIPs under `starter-kits/` (`The-Witness.zip` and `Blank-Lab.zip`).
- `test_novice_zip_e2e.py`: Unzips `starter-kits/The-Witness.zip` and runs the full 7-step novice progression (explain skill -> v0 Clerk -> edit Clerk -> 2-pass Journalist/Clerk with glossary -> Historian false-consensus check -> offline HTML mini `minis/courtroom.html` -> `additionalDirectories` two-folder test).
- `starter-kits/`: Source folders and built `The-Witness.zip` + `Blank-Lab.zip` ready for participants (see [docs/witness-lab-participant-test-guide.md](../../docs/witness-lab-participant-test-guide.md)).
- `shots/`: Screenshots captured during live Claude Desktop and Playwright runs (including `novice-mini-courtroom.png`).

## Quick Reproduction

```bash
# 1. Start disposable local Lockstock gateway on 127.0.0.1:8879
mkdir -p /tmp/witness-lab-runtime/{config,data}
LOCKSTOCK_CONFIG=/tmp/witness-lab-runtime/config \
LOCKSTOCK_DATA=/tmp/witness-lab-runtime/data \
LOCKSTOCK_PUBLIC_URL=http://127.0.0.1:8879 \
LOCKSTOCK_ROUTES='{"anthropic/claude-sonnet-5.5": "deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5": "deepseek/deepseek-v4.1-flash"}' \
.venv/bin/python -I gateway/gateway.py serve --host 127.0.0.1 --port 8879 --raw-log

# 2. Issue disposable config
LOCKSTOCK_CONFIG=/tmp/witness-lab-runtime/config \
LOCKSTOCK_DATA=/tmp/witness-lab-runtime/data \
LOCKSTOCK_PUBLIC_URL=http://127.0.0.1:8879 \
.venv/bin/python -I gateway/gateway.py event-config witness_exp --budget-usd 5 --out /tmp/witness-lab-runtime/io-witness_exp.json

# 3. Start Witness MCP server
python3 experiments/witness-lab/test_mcp_server.py --port 8881 \
  --workspace /tmp/witness-lab-runtime/witness-workspace \
  --token witness-mcp-test-token --log /tmp/witness-lab-runtime/mcp-server.jsonl --mcp-app

# 4. Run Experiments 5 & 6
python3 experiments/witness-lab/exp5_claude_code_runner.py
python3 experiments/witness-lab/exp6_minimal_skill_runner.py

# 5. Start Experiment 8 HTTPS STT recorder
/home/beeps/.local/share/silo-voice/venv/bin/python -u experiments/witness-lab/exp8_stt_recorder.py \
  --port 8885 --workspace /tmp/witness-lab-runtime/witness-workspace
```
