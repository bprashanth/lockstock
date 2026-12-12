# Handoff: Witness Lab "Jugaad" Baseline (Claude Desktop Code + Existing Sync/STT Tools)

**Date:** 2026-12-12
**Branch:** `post-demo` (latest commit includes gateway `passthrough` mode, 8-experiment investigation, 3-corpus + multi-user conflict benchmark, and Tailscale review UI)
**Audience:** The agent (or engineer) picking up Witness Lab implementation & student-laptop testing next.

---

## 1. Strategic Decision (READ THIS FIRST)

After executing all 8 requested architecture experiments (`docs/witness-lab-architecture-report.md`), **we explicitly decided NOT to build a custom Witness backend platform, custom sandboxed server runner, or custom MCP courtroom server for the prerequisite class baseline.**

Instead, we are going with a **pragmatic "jugaad" baseline that reuses existing tools as much as possible**:

1. **Allow stock Claude Desktop in Code mode** (not Chat-only):
   - We will be transparent with students about the local-folder security tradeoffs of Code mode and let them choose, rather than relying on soft UI restrictions (Experiment 3 proved Desktop developer JSON cannot hard-enforce Chat-only sandboxing anyway).
   - Code mode gives students native `.claude/skills/<name>/SKILL.md` discovery, direct reading/writing of local transcripts, summaries, `memory.md`, and `history.xlsx` with zero custom Python given to students.
2. **Route Claude Desktop Code through Lockstock's new `mode=passthrough` -> DeepSeek V4.1 Flash (`idli-remote`):**
   - Already implemented and unit-tested (`43/43` tests passing in `tests/test_gateway.py`).
   - **Zero disruption to next week's Excel-masking class:** existing keys default to `mode=protect` (unchanged). Witness keys use `--mode passthrough` (keeps IO auth, budget caps, usage logging, and DeepSeek routing; skips PII `NAME_00` masking, skips `WITHHELD_TOOLS`, skips unuploaded-sheet screening, and strips `output_config.effort` / `per-turn-control-2026-07-01` for `deepseek/*` so `claude 2.1.337` works natively with no external shim).
3. **Reuse existing desktop folder sync (Google Drive desktop app) + existing recording/STT tools, with a simplified 3-folder / 2-skill Witness v2 loop:**
   - Students install the Google Drive desktop app (Mac/Windows), sign in, mount a shared team Drive folder to a local path (e.g. `~/WitnessTeam/`), and point **both** their recorder/STT app and Claude Desktop Code at that same folder.
   - **STT Backend Decision (verified on 180 real Indian-English EDACC human clips):** Use **`parakeet-tdt-0.6b-v3`** on the DGX behind Silo as the default English STT engine (`7.75%` clean / `13.62%` GSM / `25.45%` noisy `farm_phone` WER at `60ms` p50 — beating `whisper-large-v3-turbo`'s `13.12% / 20.58% / 45.63%` WER and `whisper-large-v3`'s `14.31% / 20.38% / 35.88%` WER while running 2.3x-5.3x faster). Keep `whisper-large-v3` only as a fallback if a class mixes Hindi/regional languages (or external Sarvam/Gemini via Silo if speaker diarization or heavy code-switching is needed).
   - **Simplified Witness v2 Folder & Skill Flow (NO Excel state machine, NO JSON diff fragility, NO binary Drive merge conflicts):**
     - `transcripts/` — Everyone records and saves append-only `YYYY-MM-DD_<name>.txt` (zero file overwrite conflicts).
     - `meetings/` — **Reconciler `/clerk`** reads ALL accounts of the same meeting and writes ONE `YYYY-MM-DD_reconciled.md` split into **`## 1. Agreed Across Accounts`** (corroborated by >= 2 recordings) and **`## 2. Needs Judge Check (Single-Source or Disputed)`**. The human Judge only reviews the short disputed box.
     - `reports/` — **Thematic `/historian`** reads ONLY `meetings/*.md` in chronological order and regenerates a fresh, concise Markdown briefing report (`reports/latest_brief.md`) under broad thematic headings (*Executive Summary*, *Active Decisions*, *Open Risks*, *Action Items*, *Open Questions*, *What Changed Since Last Meeting*). Students can edit `historian/SKILL.md` (e.g., add a `Budget & Vendor Ledger` section) and re-run statelessly in ~25 seconds with zero risk of corrupting historical state.
   - **Immediate next test for recording apps:** Evaluate **Meetily** (and compare against modifying Yogurt to disable local LLM + point at Silo Parakeet/Whisper, or a lightweight browser/Silo STT helper) for Mac & Windows (both Zoom audio and in-person mic) writing directly into `transcripts/`.

---

## 2. What Is Already Built and Proven

### A. Lockstock Gateway (`mode=passthrough`)
- Files: `gateway/gateway.py`, `tests/test_gateway.py`
- Issue a Witness passthrough config with:
  ```bash
  .venv/bin/python -I gateway/gateway.py event-config witness_demo --mode passthrough --budget-usd 5 --out io-witness_demo.json
  ```
- Existing Excel-masking keys (`--mode protect`, the default) behave identically to before.

### B. 8 Architecture Experiments (Evidence Base)
- Full report: `docs/witness-lab-architecture-report.md`
- Chronology: `chronology/2026-12-12T1415-witness-lab-exp1-exp2.md`, `1438-witness-lab-exp3-exp4.md`, `1450-witness-lab-exp5-exp6.md`, `1500-witness-lab-exp7-exp8-and-report.md`
- Reproducible scripts & 21 screenshots: `experiments/witness-lab/`
- Key verdicts: Exp 1 (Native Chat Skills: PASS), Exp 2 (Remote MCP: PASS), Exp 3 (Desktop Hard Sandboxing: PARTIAL/FAIL — cannot enforce Chat-only via JSON), Exp 4 (Desktop Schedules: PARTIAL — needs Code mode + hits approval gate), Exp 5 (`bwrap` Remote Claude Code: PASS), Exp 6 (Minimal Skill Runner: PASS), Exp 7 (MCP Apps: FAIL in 3P Chat / Browser Mini: PASS), Exp 8 (Browser Recorder + DGX GPU Whisper: PASS).

### C. End-to-End Audio, Skill, and Multi-User Conflict Benchmark
- Full report: `docs/witness-lab-benchmark-report.md`
- Chronology: `chronology/2026-12-12T2100-witness-lab-passthrough-and-audio-benchmark.md`
- Scripts: `experiments/witness-lab/bench_generate_audio.py`, `experiments/witness-lab/bench_witness_e2e.py`, `experiments/witness-lab/bench_review_ui.py`
- Live results on `deepseek/deepseek-v4.1-flash` + DGX `whisper-large-v3-turbo`:
  - **Arm 1 (`scripted`, 3 Indian-English voices):** `18.0% / 17.5%` WER (`~0.015x` realtime), `19/19` critical facts in STT & `/clerk`, `0` masked tokens, `12` Historian updates into `history.xlsx`.
  - **Arm 2 (`agent_roleplay`, `codex exec` + `claude -p`):** `27.5% / 27.2%` WER, resolved mid-sentence self-correction (`10,000 -> 12,000 INR`), `12` Historian updates into `history.xlsx`.
  - **Arm 3 (`human_edacc`, real Indian-English speech):** `16.1%` clean / `67.7%` noisy WER, **`0` hallucinated updates** (clean empty Excel).
  - **Part 2 (Multi-User Sync + Conflict + Messy Buckets on `scripted`):**
    - User A (clean mic + standard 4-bucket `/clerk`) vs User B (degraded distant mic + messy custom `/clerk` buckets `Money & Vendors`, `Who Does What`, `Worries & Misc`, `Random Notes`) + simultaneous edit collision creating `memory.conflict_userB.md`.
    - Historian deduplicated 4 summaries -> 2 meetings, mapped messy buckets -> canonical buckets, rescued a start date User A omitted, caught that **both** users' manual notes assumed a deposit refund that never existed (since the `15,000 INR` advance was never released), and synced byte-for-byte identical `history.xlsx` to both users.
  - **Total cost for all 14 `claude -p` runs (74 API turns):** `~$0.043 USD`.

### D. Real EDACC Parakeet v3 vs Whisper Verification & Witness v2 Flow
- Scripts: `experiments/witness-lab/bench_parakeet_edacc.py`, `experiments/witness-lab/bench_v2_reconciler_historian.py`
- **180-Clip Real EDACC Human Audio Benchmark (`60 clean + 60 gsm + 60 farm_phone`):**
  - `parakeet-tdt-0.6b-v3` (WINNER): `7.75%` clean / `13.62%` GSM / `25.45%` noisy WER (`60ms` p50, `0.012x` RTF).
  - `whisper-large-v3-turbo`: `13.12%` clean / `20.58%` GSM / `45.63%` noisy WER (`140ms` p50).
  - `whisper-large-v3`: `14.31%` clean / `20.38%` GSM / `35.88%` noisy WER (`320ms` p50).
- **Witness v2 Flow (`Reconciler /clerk` -> `Thematic /historian`, using `parakeet-tdt-0.6b-v3`):**
  - Track A (Real multi-channel human EDACC conversations `EDACC-C05` & `EDACC-C36`, 3 mics each): Reconciler Clerk separated agreed conversation facts from audio garbles (`28-32s`); Thematic Historian produced a clean report (`17s`) with **0 hallucinated decisions/actions/risks** (and even caught a case where 2 noisy mics outvoted 1 clean mic on a pronoun).
  - Track B (Pinecrest 3-mic meetings): Reconciler Clerk cleanly reconciled all 3 accounts (`16-34s`); Thematic Historian generated `reports/latest_brief.md` (`27s`); adding a 1-line `## Budget & Vendor Ledger` section to `historian/SKILL.md` and re-running regenerated a complete vendor/savings markdown ledger (`31s`) with zero Excel/JSON fragility.

---

## 3. Current Runtime State (DGX Host)

- **Production Silo / Lockstock gateway:** STOPPED (Cloudflare rules were deleted by the owner; do not re-expose publicly without explicit instruction).
- **Isolated benchmark data:** Preserved at `/tmp/witness-lab-runtime/bench/` (audio WAVs, transcripts, summaries, proposals, `history.xlsx`, `benchmark_results.json`, `usage.jsonl`).
- **Benchmark Review UI:** Running via `experiments/witness-lab/bench_review_ui.py` on port `8891` (accessible over Tailscale at `http://100.82.28.38:8891/`) with 6 tabs (3 original single-user arms, Part 2 conflict case, 180-clip Real EDACC Parakeet v3 vs Whisper comparison with playable human audio, and the v2 Reconciler + Thematic Brief flow).

---

## 4. Required Reading List for the Next Agent

Supply these exact files to bring another agent fully up to speed:

1. `handoff/2026-12-12-witness-lab-jugaad-baseline.md` (this file — current decision and baseline plan)
2. `narrative/2026-12-12-witness-lab-and-jugaad-baseline.md` (plain-English story of the pivot and proof)
3. `docs/witness-lab-architecture-report.md` (Experiments 1-8 findings and why Chat-only + custom backend was deferred)
4. `docs/witness-lab-benchmark-report.md` (3-corpus audio + 2-user conflict benchmark numbers and lessons)
5. `gateway/gateway.py` (search `passthrough` to see how Witness keys coexist cleanly with `protect` Excel keys)
6. `experiments/witness-lab/bench_v2_reconciler_historian.py` (current canonical v2 `clerk` Reconciler and `historian` Thematic Report `SKILL.md` prompts)
7. `experiments/witness-lab/bench_parakeet_edacc.py` (180-clip real EDACC Parakeet v3 vs Whisper benchmark)
8. `docs/DEPLOYMENT.md` (existing Lockstock deployment conventions)

---

## 5. Immediate Next Steps (In Priority Order)

1. **Test Meetily (and compare vs Yogurt / Silo Parakeet-v3 endpoint):**
   - Check Meetily on Mac & Windows: can it (a) skip downloading a local summarizer LLM, (b) point STT at a remote OpenAI-compatible transcription endpoint on Silo backed by **`parakeet-tdt-0.6b-v3`** (with `whisper-large-v3` fallback for mixed Indic/Hindi), (c) capture both Zoom audio AND in-person microphone audio, and (d) auto-save transcripts as `.txt`/`.md` directly into `transcripts/` inside the mounted Google Drive folder?
   - If Meetily cannot point at remote STT or forces a heavy local LLM, check whether modifying Yogurt (disable local summarizer + remote Silo STT URL + custom output path) or shipping a tiny Silo STT endpoint + browser/desktop helper is simpler.
2. **Test real Google Drive desktop app sync on Mac/Windows (and Linux `rclone bisync` if needed):**
   - Note: `~/.config/idlisseus/google-tokens/87profligate@gmail.com.json` on the DGX currently has `drive.readonly` scope only; if testing live Drive writes from Linux, re-auth with Drive read/write scope (provide a Tailscale OAuth link if the owner is AFK).
   - Validate the v2 conflict-free 3-folder layout: `transcripts/YYYY-MM-DD_<name>.txt` (append-only per person) -> `meetings/YYYY-MM-DD_reconciled.md` (Reconciler `/clerk` + Judge check) -> `reports/latest_brief.md` (Thematic `/historian` Markdown report).
3. **Add optional phrase boosting (`vocab_boost`) on DGX Parakeet v3:**
   - Prior DGX voice-robust runs showed Parakeet v3 with phrase boosting cuts proper-noun errors even further while keeping 0 noise hallucinations and ~50-60ms latency.
4. **Live human dry-run in stock Claude Desktop Code mode:**
   - Drop a `mode=passthrough` JSON into Claude Desktop on a Mac and a Windows laptop, open the mounted Google Drive team folder in Code mode, run `/clerk` (Reconciler) and `/historian` (Thematic Brief), edit `historian/SKILL.md` once and re-run, and document exact click-by-click student setup instructions.
