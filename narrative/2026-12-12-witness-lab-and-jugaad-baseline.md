# From Chat-only Lockstock to the Witness Lab Baseline

On 2026-12-12 we investigated how to run the Insight Out **Witness Lab** (Journalist -> Clerk -> Historian -> Judge)
using stock Claude Desktop and the existing Lockstock gateway without building a brand-new server platform.
[Previous chapter](2026-12-07-bench-standalone-and-web-app.md), [chronology](../chronology/),
[architecture investigation](../docs/witness-lab-architecture-report.md),
[audio & conflict benchmark](../docs/witness-lab-benchmark-report.md),
[current handoff](../handoff/2026-12-12-witness-lab-jugaad-baseline.md).

## What the eight architecture experiments proved

Running live experiments on stock Claude Desktop `1.3961.0` (with third-party inference JSON pointing at Lockstock ->
DeepSeek V4.1 Flash on `idli-remote`) surfaced three decisive facts:

1. **Stock Desktop Chat mode is not enough on its own for Witness.** Native `SKILL.md` discovery works in Chat mode
   without any Claude subscription (Experiment 1), and `managedMcpServers` works cleanly end-to-end with DeepSeek
   (Experiment 2), but Desktop's developer JSON cannot hard-enforce Chat-only sandboxing (Experiment 3) and Desktop
   scheduled routines require Code mode and still hit a permission prompt on unattended runs (Experiment 4).
2. **Interactive MCP Apps do not render in 3P Chat mode** (Experiment 7A), though a tiny browser mini works easily
   (Experiment 7B), and a self-signed HTTPS browser recorder + DGX GPU `whisper-large-v3-turbo` transcribes speech at
   `~0.015x` realtime (Experiment 8).
3. **Lockstock's default `protect` mode collides with local-file agent work.** Lockstock masks person/organization names
   into `NAME_00` codes and withholds `Write`/`Edit`/`Bash` tools for Excel privacy classes. Witness needs real meeting
   names and file writes without disturbing the existing Excel-masking flow.

## The decision: a pragmatic "jugaad" baseline first

Instead of building a hosted server harness or custom courtroom backend before running the class, we decided to validate
the **simplest reusable baseline using existing tools**:

- **Allow Claude Desktop Code mode** (transparently explaining local-folder access to participants so they make an
  informed choice, rather than pretending a soft UI restriction is a security boundary).
- **Route Code mode through Lockstock `mode=passthrough` -> DeepSeek V4.1 Flash**, keeping existing `mode=protect`
  keys 100% unchanged for the Excel-masking sessions. `passthrough` keeps IO key auth, per-key budgets, and DeepSeek
  routing, while skipping PII masking and write-tool withholding and stripping the per-turn `output_config.effort`
  header that previously broke standalone `claude 2.1.337`.
- **Use existing sync and recording apps wherever possible:** mount a shared Google Drive folder locally (via the
  Google Drive desktop app on Mac/Windows) so both the recorder/STT tool and Claude Desktop Code read and write the
  same folder.

## Proving the baseline end-to-end on real audio and multi-user conflicts

Before testing desktop recording and Drive apps on Mac/Windows laptops, we benchmarked the full Witness pipeline on
3 audio corpora (`scripted` 3-voice Indian-English meetings via `indic-parler-tts`, `agent_roleplay` improvised live
by `codex exec` + `claude -p`, and `human_edacc` real Indian-English human speech as a non-hallucination control) plus
a 2-user sync/conflict/messy-buckets test:

- **Single-user pipeline (`GPU Whisper -> /clerk -> /historian -> history.xlsx`):**
  - `scripted`: `18.0% / 17.5%` WER, **19/19** critical facts captured, zero `NAME_00` masking, `12` Historian updates
    (`ADD`, `SUPERSEDE`, `RESOLVE`, `CLOSE`) applied cleanly into `history.xlsx`.
  - `agent_roleplay`: `27.5% / 27.2%` WER, resolved spoken mid-sentence self-correction (`"ten thousand, sorry, twelve
    thousand"` -> `12,000 INR`), `12` updates into `history.xlsx`.
  - `human_edacc`: `16.1%` clean / `67.7%` noisy WER, **0 hallucinated updates**.
- **Multi-user conflict & messy-bucket test:** User A (clean mic + standard 4-bucket `/clerk`) and User B (noisy mic +
  messy custom `/clerk` headings) both recorded both meetings and edited `memory.md` simultaneously before sync,
  producing `memory.conflict_userB.md`. Historian deduplicated 4 summaries into 2 meetings, mapped User B's custom
  headings to canonical buckets, rescued a start date User A missed, caught that **both** users' manual notes assumed
  a deposit refund that never existed (since the `15,000 INR` advance was never released), and synced byte-for-byte
  identical `history.xlsx` back to both folders.
- **Total inference cost across all 14 agent runs (74 API turns):** `~$0.043 USD` on DeepSeek V4.1 Flash.

## Refining STT and simplifying the 2-skill loop

Reviewing the first benchmark audio over a local Tailscale reviewer UI surfaced two immediate improvements:

1. **Parakeet v3 beats Whisper decisively on real Indian-English speech.** Across all 180 real human EDACC clips (`60
   clean`, `60 gsm`, `60 farm_phone`), `parakeet-tdt-0.6b-v3` scored **7.75% / 13.62% / 25.45% WER** at **60 ms** median
   latency — cutting clean WER nearly in half compared to `whisper-large-v3-turbo` (`13.12% / 20.58% / 45.63%`) and
   beating `whisper-large-v3` (`14.31% / 20.38% / 35.88%`) while running 2.3x-5.3x faster.
2. **Reconciler Clerk + Thematic Report Historian removes Excel/state-machine fragility completely.** Everyone saves
   append-only transcripts (`transcripts/YYYY-MM-DD_<name>.txt`); `/clerk` reconciles all accounts of a meeting into one
   `meetings/YYYY-MM-DD_reconciled.md` split into *Agreed Across Accounts* and *Needs Judge Check*; and `/historian`
   simply reads `meetings/*.md` chronologically to write a fresh thematic Markdown briefing report (`reports/latest_brief.md`).
   Tested on both real 3-channel EDACC conversations (0 hallucinated decisions) and 3-mic Pinecrest meetings (including
   a live student edit adding a `Budget & Vendor Ledger` section and regenerating cleanly in 31s).

Next up: evaluate **Meetily** (and compare against Yogurt / a lightweight Silo Parakeet-v3 endpoint for Windows) alongside
the real Google Drive desktop sync app so students have a simple, repeatable setup on Mac and Windows.
