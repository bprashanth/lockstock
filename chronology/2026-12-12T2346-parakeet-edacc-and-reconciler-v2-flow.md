# 2026-12-12 23:46 - Parakeet v3 Real EDACC Verification and Reconciler/Thematic v2 Flow

## What Was Done

1. **Benchmarked 3 local DGX GPU STT models on ALL 180 real Indian-English EDACC human clips (`experiments/witness-lab/bench_parakeet_edacc.py`):**
   - `parakeet-tdt-0.6b-v3` (WINNER): `7.75%` clean / `13.62%` GSM / `25.45%` noisy `farm_phone` WER (`60ms` p50, `0.012x` RTF).
   - `whisper-large-v3-turbo`: `13.12%` clean / `20.58%` GSM / `45.63%` noisy WER (`140ms` p50).
   - `whisper-large-v3`: `14.31%` clean / `20.38%` GSM / `35.88%` noisy WER (`320ms` p50).
   - Parakeet v3 cut clean WER nearly in half and beat Whisper Turbo by 20 percentage points on noisy audio at 2.3x the speed.

2. **Verified the simplified 2-skill Witness v2 workflow (`experiments/witness-lab/bench_v2_reconciler_historian.py`) using `parakeet-tdt-0.6b-v3` + Lockstock `mode=passthrough`:**
   - **Step 1 (Everyone records):** append-only `transcripts/<meeting>_<user>.txt` (3 mics: clean, noisy, gsm).
   - **Step 2 (Reconciler `/clerk`):** reconciles all accounts of the same meeting into one `meetings/<date>_<meeting>_reconciled.md` with `## 1. Agreed Across Accounts` and `## 2. Needs Judge Check`.
   - **Step 3 (Thematic `/historian`):** statelessly reads `meetings/*.md` chronologically and writes a fresh Markdown briefing report (`reports/latest_brief.md`) under broad thematic headings (no Excel binary conflicts, no JSON diff fragility).
   - **Track A (Real human EDACC conversations `EDACC-C05`, `EDACC-C36`):** `0` hallucinated business decisions/actions/risks; caught real multi-mic divergence insights.
   - **Track B (Pinecrest 3-mic meetings):** cleanly reconciled M1 & M2, generated `reports/latest_brief.md` (`27.2s`), and after adding a 1-line `## Budget & Vendor Ledger` section to `historian/SKILL.md`, regenerated a full vendor & net-savings ledger (`31.4s`).

3. **Upgraded the Tailscale Benchmark Review UI (`http://100.82.28.38:8891/`):**
   - Added Tab 5 (`STT: Parakeet v3 vs Whisper (EDACC)` with 180-clip scorecard + 8 playable real human EDACC audio clips and word-for-word comparisons) and Tab 6 (`v2 Flow: Reconciler + Thematic Brief` with Track A/B switcher, 3 playable mics per meeting, Reconciler Clerk output, Thematic Historian v1 & v2+Budget toggle, and `SKILL.md` viewers). Verified all 6 tabs in Playwright (`0` JS errors) and HTTP `206` audio range streaming.

4. **Updated `handoff/2026-12-12-witness-lab-jugaad-baseline.md`, `narrative/2026-12-12-witness-lab-and-jugaad-baseline.md`, `docs/witness-lab-benchmark-report.md`, and `experiments/witness-lab/README.md`.** Stopped temporary gateway on port `8879`; Tailscale UI remains live on port `8891`.
