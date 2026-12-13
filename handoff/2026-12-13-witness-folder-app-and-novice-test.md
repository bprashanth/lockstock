# Handoff & Brainstorm Update: The Witness Folder-App, Novice Smoke Test, and Next Steps

**Date:** 2026-12-13
**Branch:** `post-demo`
**Supersedes / extends:** `handoff/2026-12-12-witness-lab-jugaad-baseline.md`
**Audience:** The next agent collaborating on the Insight Out Witness Lab curriculum, starter kits, and sync/recording setup.

---

## 1. Core Architectural Shift: "A Folder Is an Application"

We converged on a cleaner, much higher-leverage architecture for the prerequisite course:

- **Starter distribution is just a ZIP file:** `experiments/witness-lab/starter-kits/The-Witness.zip` (12 KB).
- Participants unzip `The-Witness.zip`, open `The-Witness/` in **Claude Desktop -> Code mode** (pointed at Lockstock `mode=passthrough` -> DeepSeek V4.1 Flash on `idli-remote`), and the application is installed.
- Every folder maps 1-to-1 to a durable concept:
  - `CLAUDE.md` -> Standing instructions & identity
  - `context/` (`organisation.md`, `people.md`, `glossary.md`) -> Background knowledge
  - `.claude/skills/` (`journalist`, `clerk`, `historian`) -> Reusable procedures
  - `transcripts/` -> Primary evidence (multiple append-only `YYYY-MM-DD_<meeting>_<person>.txt` files)
  - `summaries/` -> Derived per-meeting records
  - `proposals/` -> Delegated judgement (disputes, teammate notes, Judge rulings)
  - `memory/courtroom.md` -> Living thematic institutional memory (Markdown, zero Excel binary conflicts)
  - `minis/` -> Self-contained offline double-click HTML dashboards built from `memory/courtroom.md`
- **Meta-skill teaching pattern:** Participants never have to browse hidden `.claude/` folders. They ask Claude in plain English to *open, explain, edit, re-run, and compare* its own `SKILL.md` procedures.
- **Course-wide payoff (`Blank-Lab.zip`):** At the end of the prerequisite module, participants receive `experiments/witness-lab/starter-kits/Blank-Lab.zip` (`My-Application/`) and duplicate the exact same folder pattern for their own department (Field Programme, Fundraising, M&E, etc.).

---

## 2. Two-Workspace Principle (Personal Skills vs Shared Evidence)

**Key rule:** Do NOT put everyone's `.claude/skills/` inside one shared Google Drive / Dropbox folder — one classmate editing `clerk/SKILL.md` would rewrite everyone else's agent.

Instead, split cleanly into two workspaces:
1. **Personal App Folder (local on laptop):** `The-Witness/` (personal skills, personal drafts, personal minis).
2. **Shared Evidence Folder (Dropbox or Google Drive mounted locally, 1 per breakout room):** `Room-N-Shared/` containing `transcripts/` (append-only per person), optional `summaries/`, and `official/` (only the designated Judge publishes `courtroom.md` + `courtroom.html`).

### Verified Technical Bridge: `.claude/settings.local.json` `additionalDirectories`
- Tested in Step 7 of `experiments/witness-lab/test_novice_zip_e2e.py` under `--permission-mode default` (NOT bypassPermissions):
  ```json
  {
    "permissions": {
      "allow": ["Read"],
      "additionalDirectories": ["/path/to/Shared-Room-1"]
    }
  }
  ```
- **Result: PASS (`8.59s`, exit code 0).** Claude Code opened inside `The-Witness/` cleanly read a file inside a completely separate `Shared-Room-1/transcripts/` directory while keeping `.claude/skills/` 100% local and private.

### Sync Tool Note: Dropbox vs Google Drive
- **Dropbox** has an official native Linux daemon (`~/Dropbox/`) in addition to Mac and Windows, and creates clear conflict copies (`file (Asha's conflicted copy YYYY-MM-DD).md`). Tradeoff for NGO cohorts: fewer participants already have Dropbox accounts, and free Dropbox caps at 3 devices.
- **Google Drive Desktop** works well on Mac/Windows (most NGOs already have Google accounts) but has no official Linux client (`rclone bisync` needed on Linux).
- **Zero-fail class fallback:** Because personal `The-Witness/` is local, if any participant's desktop sync client stalls during a 1-hour workshop, they can simply drag-and-drop 2 small `.txt` files via Drive/Dropbox in the browser into `The-Witness/transcripts/`. The workshop never blocks on IT setup.

---

## 3. End-to-End Novice Unzip-to-Mini Verification Results (All 7 Steps Proven)

Executed via `experiments/witness-lab/test_novice_zip_e2e.py` against a freshly unzipped `The-Witness.zip` routed through Lockstock `mode=passthrough` -> `deepseek/deepseek-v4.1-flash`:

| Step | What Was Tested | Latency | Result |
| :--- | :--- | :---: | :--- |
| **1. Explain Clerk** | Novice asks Claude to open & explain `.claude/skills/clerk/SKILL.md` | 6.2s | **PASS** (2 turns, plain-English explanation of `[CLERK-V0]`) |
| **2. Run v0 Clerk** | Starter deliberately basic `v0` Clerk run on M1 | 17.0s | **PASS** (`[CLERK-V0]`, zero `NAME_00` masking; intentionally included casual *"paint the notice board"* thought under Decisions) |
| **3. Edit & Re-run Clerk** | Novice asks Claude to separate formal Decisions from casual Suggestions, add Owners/Risks/Open Questions -> save `[CLERK-V1]` -> re-run -> compare | 31.0s | **PASS** (updated `.claude/skills/clerk/SKILL.md` on disk, produced `summaries/m1_v1.md`, cleanly separated casual suggestion from formal commitments) |
| **4A. 2-Pass M1 (Journalist -> Clerk)** | Populated `context/glossary.md` + `people.md`; ran `/journalist` on Asha clean + Kabir noisy M1 -> `/clerk` | 28.2s | **PASS** (applied glossary `"Czech dam" -> "check dam"`, `"coated" -> "quoted"`, built explicit `[Contested]` table for `fifteen thousand` vs `fifty thousand` advance, preserved provenance per line) |
| **4B. 2-Pass M2 (Journalist -> Clerk)** | Ran `/journalist` -> `/clerk` on Asha clean + Kabir noisy M2 | 21.8s | **PASS** (captured Riverstone cancellation + Hilltop `38,500 INR` switch + `8,000 INR` written reimbursement + `heaven`/`heavy rain` garble flag) |
| **5. Historian Epistemology** | Added `proposals/teammate_notes.md` where BOTH User A and User B wrongly assume a `15,000 INR` Riverstone deposit refund -> ran `/historian` -> `memory/courtroom.md` | 54.7s | **PASS** (`[HISTORIAN-COURTROOM]`, provenance badges `[Agreed 2/2]`, `[Superseded]`, `[Contested]`, and caught that BOTH teammates repeated a false refund assumption since the advance was never released) |
| **6. Offline HTML Mini** | Asked Claude to build self-contained `minis/courtroom.html` from `memory/courtroom.md` (zero external CDNs, zero `fetch()`) | ~170s (wrote 61 KB; rule 5 now advises ~250-450 lines for faster ~45s generation) | **PASS** (verified in Playwright via `file://`: **0 JS/console errors**, 4 live filter buttons `All 37 / Active 22 / Contested 19 / Superseded 15`, 74 clickable relative evidence links; screenshot at `experiments/witness-lab/shots/novice-mini-courtroom.png`) |
| **7. Two-Folder Sync Read** | `.claude/settings.local.json` `additionalDirectories` reading a separate simulated `Shared-Room-1/` folder under `--permission-mode default` | 8.6s | **PASS** (read marker `PINECREST-SHARED-SYNC-42` cleanly while keeping `.claude/skills/` local) |

---

## 4. Recommended 1-Hour Class Progression (Vary One Variable at a Time)

- **0-8m:** Unzip `The-Witness.zip`, open in Claude Desktop Code, populate 3 lines in `context/people.md` & `context/glossary.md`.
- **8-18m (M1 - Individual Clerk):** Everyone in the breakout room records a 4-minute discussion (e.g., AI environmental impact in 1/5/10 years), runs STT (browser Silo Parakeet-v3 recorder), drops `m1_<name>.txt` in Shared Drive, and runs starter `v0` `/clerk` on *their own* transcript. Compare outputs across the room.
- **18-28m (Edit the Agent's Rules):** Ask Claude to explain `clerk/SKILL.md`, tighten it to separate commitments from suggestions + capture owners, re-run on M1, and compare `m1_v0.md` vs `m1_v1.md`.
- **28-40m (M2 - 2-Pass Reconciliation):** Hold a 4-minute follow-up where the room deliberately reverses 1 decision and closes 1 question. Upload `m2_<name>.txt`. Run Pass 1 (`/journalist` across all N transcripts -> Agreed vs Disputed) -> Pass 2 (`/clerk` summary).
- **40-50m (Historian + Judge):** Everyone runs `/historian` locally across M1 + M2 reconciled summaries to generate `memory/courtroom.md` (everyone stays active; ~30-50s). Compare drafts; the designated **Judge** publishes the ONE official `courtroom.md` to `Shared/official/`.
- **50-57m (The Mini):** Ask Claude to build `minis/courtroom.html` from `memory/courtroom.md`. Double-click to open in browser!
- **57-60m (The Reveal):** Hand out `Blank-Lab.zip` (`My-Application/`) and assign: *"Duplicate this folder and turn it into an app for your own department."*

---

## 5. Current Runtime State & Next Experiments

- **Runtime state:** All temporary servers (port `8879` gateway and port `8891` review UI) are **STOPPED**. Production Silo remains stopped.
- **Starter ZIPs ready to distribute/test:**
  - `experiments/witness-lab/starter-kits/The-Witness.zip`
  - `experiments/witness-lab/starter-kits/Blank-Lab.zip`
- **Participant manual test guide ready:** `docs/witness-lab-participant-test-guide.md`
- **Immediate next steps after owner's manual Claude Desktop test:**
  1. Test **Dropbox** vs **Google Drive Desktop** mounting with real Mac/Windows + Linux laptops using `.claude/settings.local.json` `additionalDirectories`.
  2. Wire the existing browser STT recorder (`experiments/witness-lab/exp8_stt_recorder.py`) to default to **`parakeet-tdt-0.6b-v3`** (instead of `whisper-large-v3-turbo`) for English classes, with an optional `Download .txt` / auto-save button so students can drop transcripts straight into `transcripts/`.
  3. Time a real 1-hour dry-run with a non-technical tester (especially verifying the updated concise HTML mini rule finishes in <60s in live Claude Desktop Code).
  4. Evaluate **Meetily** if system-audio Zoom capture (beyond browser tab/mic capture) is needed on Mac/Windows.
