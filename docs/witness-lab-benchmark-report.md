# Witness Lab End-to-End Audio, Skill, and Multi-User Conflict Benchmark

**Date:** 2026-12-12
**Branch:** `post-demo`
**Goal:** Validate the minimum "jugaad" Witness Lab stack end-to-end before adding any heavier server infrastructure:
1. Lockstock gateway `mode=passthrough` (skipping PII masking and write-tool withholding for Witness keys while keeping existing `mode=protect` Excel-masking keys 100% untouched).
2. Local DGX GPU STT (`whisper-large-v3-turbo`) saving timestamped `.txt` transcripts into a workspace folder.
3. Claude Code / Claude Desktop Code (`claude -p` via Lockstock passthrough -> `deepseek/deepseek-v4.1-flash` on `idli-remote`) running user-editable `/clerk` and `/historian` skills and transferring Judge-approved proposals into `history.xlsx`.
4. Two-user folder sync with realistic Google Drive / `rclone bisync` conflict-copy semantics (`memory.conflict_userB.md`), mismatched microphones (clean vs noisy), and divergent custom Clerk buckets.

---

## 1. Gateway Changes (`mode=passthrough`)

Implemented in [gateway/gateway.py](../../gateway/gateway.py) and covered by unit test `PassthroughMode.test_16_passthrough_keeps_names_write_tools_and_strips_deepseek_effort` in [tests/test_gateway.py](../../tests/test_gateway.py) (43/43 passing):

- Every issued key carries a `mode` field defaulting to `protect` (existing Excel-masking behavior, zero change for next week's class).
- Keys issued with `--mode passthrough` (via `issue-key` or `event-config`):
  - Keep IO key auth, per-key budget caps, `usage.jsonl` logging, and DeepSeek routing.
  - Skip PII masking (`NAME_00` / `ORG_00`), skip `WITHHELD_TOOLS` (so `Write` / `Edit` / `Bash` / `NotebookEdit` work natively in Claude Desktop Code and `claude -p`), and skip `screen_unuploaded_sheet`.
  - Strip per-message `output_config.effort`, `context_management`, and the `per-turn-control-2026-07-01` beta header when routing to `deepseek/*`, removing the need for any external compatibility proxy for standalone `claude 2.1.337`.

---

## 2. Audio Test Corpora

Built via [experiments/witness-lab/bench_generate_audio.py](../../experiments/witness-lab/bench_generate_audio.py) using synthetic data only:

| Corpus | Source | Meetings / Clips | Purpose |
| :--- | :--- | :--- | :--- |
| `scripted` | 3 distinct Indian-English voices (`Mary`, `Thoma`, `Priya`) via `indic-parler-tts` (float32, `flan-t5-large` description tokenizer, sentence-split) | `m1_scripted` (107.2s), `m2_scripted` (97.3s) - Pinecrest Watershed Committee | Exact ground-truth recall of vendor switch (`Riverstone` -> `Hilltop`), 7 rupee amounts, action closures, and risk resolution |
| `agent_roleplay` | 2 independent CLI agents (`codex exec` as Meera + `claude -p` via Lockstock passthrough as Rohan) improvising a 2-meeting Kolar Solar Cold-Storage arc with spoken self-correction (`"ten thousand, sorry, twelve thousand"`), rendered via `indic-parler-tts` | `m1_roleplay` (81.0s), `m2_roleplay` (54.3s) | Unscripted phrasing, out-of-vocabulary brand names (`SunGrid`, `EcoVolt`), and mid-sentence self-correction |
| `human_edacc` | Real Indian-English human speech from `/mnt/seagate/silo/voice-robust/corpus` (`edacc*.clean.wav` + `edacc*.farm_phone.wav`) | `m1_human_edacc_clean` (31.3s), `m2_human_edacc_noisy` (31.3s) | Real human accent + phone noise WER check, plus negative control to verify Clerk and Historian do NOT hallucinate decisions from casual non-meeting speech |

For `scripted` and `agent_roleplay`, degraded distant-mic variants (`*_userB.wav`) were generated with `ffmpeg` (`highpass=240`, `lowpass=3400`, pink noise `amplitude=0.012`, `volume=0.72`).

> Note on `indic-parler-tts`: an initial pass that loaded the model in `float16` with `local_files_only=True` (silently falling back to the 90,714-vocab prompt tokenizer instead of the 32,100-vocab `flan-t5-large` description tokenizer) and used Kannada speaker names produced babbling loops (`WER > 2.4`). Fixing all four (float32, `flan-t5-large` tokenizer, recommended English voices, sentence splitting) dropped WER cleanly to `17.5% - 18.0%` on `scripted`.

---

## 3. Part 1 - Single-User End-to-End Benchmark (All 3 Corpora)

Pipeline per corpus: `WAV -> GPU whisper-large-v3-turbo -> transcripts/*.txt -> /clerk -> summaries/*.md -> /historian -> proposals/pending_updates.json -> openpyxl -> history.xlsx`.

### STT + Clerk + Historian + Excel Summary

| Corpus | Meeting / Clip | Audio (s) | STT (s) | STT WER | STT Fact Recall | Clerk (s) | Clerk Fact Recall | Masked (`NAME_00`) | Historian (s) | Proposals (`ADD/SUP/RES/CLS`) | Excel Rows (`Dec/Act/Risk/OQ`) |
| :--- | :--- | ---: | ---: | ---: | :---: | ---: | :---: | :---: | ---: | :---: | :---: |
| `scripted` | `m1_scripted` | 107.17 | 1.73 | **18.0%** | **10/10** | 16.69 | **10/10** | No | 65.54 | **12** (`7/3/1/1`) | `2 / 6 / 2 / 1` (12 audit) |
| `scripted` | `m2_scripted` | 97.26 | 1.18 | **17.5%** | **9/9** | 12.54 | **9/9** | No | - | - | - |
| `agent_roleplay` | `m1_roleplay` | 81.02 | 1.14 | **27.5%** | 7/8 | 8.80 | 7/8 | No | 63.03 | **12** (`4/2/2/4`) | `3 / 6 / 1 / 2` (12 audit) |
| `agent_roleplay` | `m2_roleplay` | 54.31 | 0.74 | **27.2%** | 4/8 | 17.78 | 6/8 | No | - | - | - |
| `human_edacc` | `clean` | 31.32 | 0.49 | **16.1%** | n/a | 8.23 | n/a | No | 16.87 | **0** (clean) | `0 / 0 / 0 / 0` (0 hallucinated) |
| `human_edacc` | `noisy (farm_phone)` | 31.34 | 0.31 | **67.7%** | n/a | 6.97 | n/a | No | - | - | - |

### Qualitative Findings (Single-User)

- **Zero PII masking leaks:** `NAME_00` appeared 0 times across all 6 summaries and all proposals.
- **`scripted` (Best corpus, selected for Part 2):** 100% critical fact recall (`19/19` facts across both meetings). In `history.xlsx`, Historian cleanly superseded `sector_north_vendor_award` from Riverstone (`42,000 INR`) to Hilltop Masons (`38,500 INR`), voided the unreleased `15,000 INR` advance, closed Kabir's masonry-quotes and sluice-gate inspection actions, resolved the `8,000 INR` district silt-testing reimbursement open question, and closed the `6,000 INR` eastern crack risk.
- **`agent_roleplay`:** Even without a Whisper domain prompt / hotword list (so Whisper phonetically rendered `SunGrid` as `Sundariv` and `EcoVolt` as `EcoVet/EcoIT`), Clerk + Historian still tracked the full arc cleanly into `history.xlsx`:
  - Resolved Rohan's spoken self-correction (`"ten thousand rupees, sorry, twelve thousand"`) directly to `12000 INR` with zero trace of `10,000`.
  - Marked the first vendor and `5,000 INR` stabilizer `SUPERSEDED`, switched the active decision to `28,000 INR`, closed temperature sensor wiring and the `4,000 INR` panchayat rent waiver, and created an `ACTIVE` action item to collect the `12,000 INR` deposit refund.
  - Takeaway: Passing a short `initial_prompt` (committee/vendor vocabulary) to Whisper will make proper-noun accuracy much tighter in real classes.
- **`human_edacc` (Negative control):** Whisper transcribed real Indian-English speech at `16.1% WER` clean (`67.7%` on heavy `farm_phone` noise) in under `0.5s` (`~0.015x` realtime). Both `/clerk` and `/historian` produced **0 hallucinated updates** (`applied_updates: 0`).

---

## 4. Part 2 - Multi-User Sync, Conflict, and Messy-Buckets Benchmark

Run on the top-scoring corpus (`scripted`) across two synced local workspaces (`user_a/` <-> `shared_hub/` <-> `user_b/`) with realistic two-way sync semantics:

1. **Divergent recordings and Clerk skills:**
   - **User A:** Clean mic (`18.0% / 17.5% WER`) + standard 4-bucket `/clerk` (`Decisions`, `Action Items`, `Risks`, `Open Questions`).
   - **User B:** Degraded distant mic (`18.9% / 18.6% WER`) + custom messy `/clerk` (`[CLERK-USERB-MESSY]` using `Money & Vendors`, `Who Does What`, `Worries & Misc`, `Random Notes`).
2. **Simultaneous edit conflict on `memory.md`:**
   - User A edited `memory.md`: `Confirmed vendor switch is finalized; waiting on refund receipt.`
   - User B edited `memory.md` before syncing: `Thought original vendor was still active? Need Judge check on deposit refund.`
   - Two-way sync propagated all 4 transcripts + 4 summaries across both folders and created a real conflict file `memory.conflict_userB.md` in both workspaces (`9` sync events, `1` conflict copy).
3. **Historian reconciliation (`86.29s`, 15 turns, exit code 0):**
   - **Deduplication (`2/2`):** Collapsed the 4 summaries (`m1_userA`, `m1_userB`, `m2_userA`, `m2_userB`) into **2 logical meetings** with zero duplicate rows.
   - **Cross-recording rescue:** User B's messy `Money & Vendors` bucket actually captured Hilltop's confirmed `2026-11-28` start date at `38,500 INR` (which User A's summary omitted); Historian merged it into the canonical row.
   - **Messy-bucket reconciliation:** Mapped User B's custom headings cleanly onto the 4 canonical Witness buckets (`Decisions`, `Action Items`, `Risks`, `Open Questions`).
   - **Conflict-copy resolution (`5` conflicts flagged, `16` structured proposals):**
     - **Caught false premise in BOTH users' manual notes:** Reconciled `memory.md` vs `memory.conflict_userB.md` against the Meeting 2 transcript: confirmed User A was right that the vendor switch is finalized, **and caught that BOTH User A's `"waiting on refund receipt"` and User B's `"deposit refund"` were unfounded** because the `15,000 INR` advance to Riverstone was never released (`UPD-15`). Re-pointed the outstanding cash check to the `8,000 INR` silt-testing reimbursement (`UPD-16`).
     - Reconciled the M1 STT homophone `"Czech dam"` -> `"check dam"` using M2.
     - Refused to guess a garbled clause (`"unless having/heaven hits in December"`) and logged it as an explicit `OPEN` question (`UPD-12`) rather than hallucinating `"heavy rain"`.
     - Flagged an STT date slip (`"by November 20th"` spoken on Nov 24) instead of silently altering it.
4. **Final Excel sync verification:**
   - `history.xlsx` generated (`10,601 B`: `3` Decisions, `6` Action Items, `2` Risks, `4` Open Questions, `16` Audit Log rows) and synced back to `user_b/`.
   - SHA-256 of `user_a/history.xlsx` == SHA-256 of `user_b/history.xlsx` (`True`).

---

## 5. Latency, Token Usage, and Cost

Measured across the entire clean benchmark run (all 3 single-user corpora + the 2-user conflict run = **14 `claude -p` agent runs**, **74 gateway API turns**, **10 GPU Whisper transcriptions**):

- **GPU STT (`whisper-large-v3-turbo` on DGX):** Model load `9.16s`; transcription speed `0.010x - 0.016x` realtime (`~1.2s - 1.7s` per 100s of meeting audio).
- **LLM (`deepseek/deepseek-v4.1-flash` via Lockstock passthrough):**
  - `179,769` uncached input tokens + `1,031,438` cache-read tokens + `64,975` output tokens.
  - Estimated total cost for the **entire 14-run benchmark**: **~$0.043 USD** (well under $0.005 per meeting).
- **Per-step wall-clock latency:**
  - `/clerk` on a ~2-minute meeting: `9s - 18s`.
  - `/historian` single-user (2 meetings + memory): `63s - 66s`.
  - `/historian` multi-user (4 divergent summaries + conflict copy): `86s`.

---

## 6. Key Takeaways and Tracked Follow-Ups

1. **The "jugaad" baseline works end-to-end today:** Lockstock `mode=passthrough` + Claude Desktop Code (`claude -p` / Code tab) + DGX GPU Whisper + synced shared folder + Excel output handles real audio, messy student buckets, and Drive sync conflicts cleanly for pennies.
2. **Simple reliability upgrade for real classes:** Pass a short per-team glossary / `initial_prompt` (project name, vendor names, attendee names) into Whisper STT to avoid phonetic proper-noun drift (`SunGrid -> Sundariv`, `check dam -> Czech dam`).
3. **Avoid writing `history.xlsx` simultaneously from two laptops:** Have all students write append-only per-user files (`transcripts/<date>_<user>.txt`, `summaries/<date>_<user>.md`), and let only the designated Judge/Historian apply updates to `history.xlsx` (binary `.xlsx` conflicts cannot be text-merged the way `.md` conflicts can).
4. **Tracked next evaluation:** Test **Meetily** (and compare against a lightweight Silo Parakeet/Whisper recorder or modified Yogurt) for Windows + Mac meeting audio capture (Zoom + in-person mic) writing directly into the synced folder without downloading a local summarizer LLM.

---

## 7. Follow-Up Verification: Parakeet v3 vs Whisper on 180 Real EDACC Clips + Simplified v2 Flow

After reviewing the initial TTS audio via the Tailscale UI, we ran a second verification using **all 180 real Indian-English EDACC human clips** (`60 clean + 60 gsm + 60 farm_phone`) via [bench_parakeet_edacc.py](../../experiments/witness-lab/bench_parakeet_edacc.py) and tested the simplified 2-skill Witness v2 loop via [bench_v2_reconciler_historian.py](../../experiments/witness-lab/bench_v2_reconciler_historian.py):

### 180-Clip Real Human EDACC STT Benchmark (DGX GPU)

| Model | Clean WER (60) | GSM Call WER (60) | Noisy `farm_phone` WER (60) | Median Latency (`p50`) | Speed (`RTF`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`parakeet-tdt-0.6b-v3` (WINNER)** | **7.75%** | **13.62%** | **25.45%** | **60 ms** | **0.012x** |
| `whisper-large-v3-turbo` | 13.12% | 20.58% | 45.63% | 140 ms | 0.028x |
| `whisper-large-v3` | 14.31% | 20.38% | 35.88% | 320 ms | 0.066x |

### Simplified v2 Flow Results (`parakeet-tdt-0.6b-v3` + Reconciler `/clerk` -> Thematic `/historian`)

- **Track A (Real EDACC Conversations `EDACC-C05` & `EDACC-C36`, 3 acoustic channels each: clean, gsm, farm_phone):**
  - Reconciler `/clerk` (`27.8s`, `32.2s`): cleanly separated agreed conversational topics from noisy-mic garbles (`sections=True`, `0` masked tokens).
  - Thematic `/historian` (`16.9s`): produced `reports/latest_brief.md` with **0 hallucinated decisions, risks, or action items** and explicitly surfaced a real multi-mic observation (2 noisy mics can outvote 1 clean mic on a pronoun).
- **Track B (Pinecrest 3-Mic Meetings M1 & M2: clean, noisy, gsm):**
  - Reconciler `/clerk` (`15.9s`, `34.3s`): reconciled 3 accounts per meeting into `Agreed Across Accounts` + `Needs Judge Check`.
  - Thematic `/historian` v1 (`27.2s`): synthesized `reports/latest_brief.md` directly from `meetings/*.md` with zero Excel/JSON state files.
  - Student Edit-and-Rerun proof (`31.4s`): adding `## Budget & Vendor Ledger` to `historian/SKILL.md` regenerated `reports/latest_brief_v2_budget.md` with a complete vendor table and net-savings calculations (`3,500 INR` vs initial approval; `12,500 INR` vs Riverstone's revised ask; `0 INR` released).
