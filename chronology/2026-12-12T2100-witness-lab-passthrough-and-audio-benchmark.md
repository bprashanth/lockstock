# 2026-12-12 21:00 - Witness Lab Passthrough Mode and 3-Corpus Audio/Conflict Benchmark

## What Was Done

1. **Added `mode=passthrough` to Lockstock (`gateway/gateway.py` + `tests/test_gateway.py`):**
   - Keys default to `mode=protect` so existing Excel-masking workflows (`io-<name>.json`) remain 100% unchanged.
   - Keys issued with `--mode passthrough` skip PII masking, skip `WITHHELD_TOOLS`, skip `screen_unuploaded_sheet`, and strip per-message `output_config.effort`, `context_management`, and the `per-turn-control-2026-07-01` beta header on `deepseek/*` routes (fixing standalone `claude 2.1.337` HTTP 400 natively inside Lockstock).
   - Added `PassthroughMode.test_16_passthrough_keeps_names_write_tools_and_strips_deepseek_effort`; verified `43/43` unit tests pass.

2. **Built 3 synthetic/public audio corpora (`experiments/witness-lab/bench_generate_audio.py`):**
   - `scripted`: 3 Indian-English voices (`Mary`, `Thoma`, `Priya`) via `indic-parler-tts` (Pinecrest Watershed Committee M1 & M2, plus `ffmpeg` degraded `*_userB.wav`).
   - `agent_roleplay`: `codex exec` (Meera) + `claude -p` via Lockstock passthrough (Rohan) improvising Kolar Solar Cold-Storage M1 & M2 with spoken self-correction, rendered via `indic-parler-tts` + `*_userB.wav`.
   - `human_edacc`: Real Indian-English human speech (`clean` + `farm_phone` noisy) from `/mnt/seagate/silo/voice-robust/corpus` as WER reality check and non-hallucination control.
   - Fixed an initial `indic-parler-tts` synthesis bug (`float16` + `local_files_only=True` falling back to 90k prompt tokenizer instead of 32k `flan-t5-large` tokenizer + Kannada speaker names -> babbling loops) by switching to `float32`, `flan-t5-large` tokenizer, recommended English speakers, and sentence-level synthesis.

3. **Ran full single-user (all 3 corpora) and multi-user conflict benchmarks (`experiments/witness-lab/bench_witness_e2e.py`):**
   - Single-user `scripted`: `18.0% / 17.5%` WER, `19/19` critical facts in STT & `/clerk`, zero `NAME_00` masking, `12` Historian updates (`7 ADD, 3 SUPERSEDE, 1 RESOLVE, 1 CLOSE`) into `history.xlsx`.
   - Single-user `agent_roleplay`: `27.5% / 27.2%` WER, self-correction `"ten thousand, sorry, twelve thousand"` cleanly resolved to `12,000 INR`, `12` Historian updates into `history.xlsx`.
   - Single-user `human_edacc`: `16.1%` clean / `67.7%` noisy WER, `0` hallucinated updates.
   - Multi-user conflict test (best corpus `scripted`, 2 synced folders `user_a/` <-> `shared_hub/` <-> `user_b/`, clean vs noisy mic, User B messy custom buckets, deliberate `memory.md` collision creating `memory.conflict_userB.md`): Historian deduplicated 4 summaries into 2 meetings, mapped messy buckets to canonical buckets, caught that BOTH users' manual notes assumed a deposit refund that never existed (since the `15,000 INR` advance was never released), produced `16` canonical updates, and synced byte-for-byte identical `history.xlsx` to both users.
   - Total cost across all 14 `claude -p` runs (74 API turns): `~$0.043 USD` on `deepseek/deepseek-v4.1-flash`.

4. **Documented results:**
   - Wrote `docs/witness-lab-benchmark-report.md` and updated `experiments/witness-lab/README.md`.
   - Stopped the temporary isolated benchmark gateway on port `8879`.
   - Tracked next follow-up: Meetily evaluation for Windows/Mac meeting recording.
