# 2026-12-13 16:12 - Witness Starter ZIPs, 7-Step Novice E2E Smoke Test, and Offline HTML Mini

## What Was Done

1. **Stopped Tailscale Review UI daemon (`port 8891`)** and checked local Dropbox/rclone status (neither installed on DGX; documented Dropbox Linux/Mac/Windows vs Google Drive Desktop tradeoffs).

2. **Built the participant starter kits (`experiments/witness-lab/build_starter_kits.py`):**
   - `experiments/witness-lab/starter-kits/The-Witness/` -> `The-Witness.zip` (19 files, 12 KB): `START-HERE.md`, `CLAUDE.md`, `.claude/skills/{journalist,clerk,historian}/SKILL.md` (with deliberately basic `v0` Clerk for the edit-and-compare exercise), `context/{organisation,people,glossary}.md`, self-documenting folder `README.md`s, `memory/courtroom.md`, `minis/`, and synthetic `practice-transcripts/` for solo dry-runs.
   - `experiments/witness-lab/starter-kits/My-Application/` -> `Blank-Lab.zip` (8 files, 3.4 KB): reusable departmental app template for the end-of-module assignment.

3. **Ran the full 7-step "Novice Unzip-to-Mini" smoke test (`experiments/witness-lab/test_novice_zip_e2e.py`) through Lockstock `mode=passthrough` -> `deepseek/deepseek-v4.1-flash`:**
   - Step 1 (Explain Clerk without touching hidden `.claude/`): PASS (`6.2s`, 2 turns).
   - Step 2 (Run starter `v0` Clerk): PASS (`17.0s`, zero `NAME_00` masking, captured casual suggestion under Decisions as designed).
   - Step 3 (Ask Claude to edit `clerk/SKILL.md` -> re-run -> compare): PASS (`31.0s`, updated `.claude/skills/clerk/SKILL.md` to `[CLERK-V1]`, separated casual suggestion from formal commitments).
   - Step 4A & 4B (Populate `context/glossary.md` + 2-Pass `/journalist` reconcile -> `/clerk` bucket on multi-mic M1 & M2): PASS (`28.2s` + `21.8s`, fixed `"Czech dam" -> "check dam"`, built explicit `[Contested]` table for `fifteen thousand` vs `fifty thousand` advance).
   - Step 5 (Historian epistemology with false-consensus `proposals/teammate_notes.md` -> `memory/courtroom.md`): PASS (`54.7s`, provenance tags + caught that BOTH teammates wrongly assumed a `15,000 INR` Riverstone deposit refund even though the advance was never released).
   - Step 6 (Generate self-contained offline HTML mini `minis/courtroom.html`): PASS (61 KB self-contained HTML, zero external CDNs, zero `fetch()`). Verified in headless Playwright via `file://` -> `0` JS/console errors, 4 working filter buttons (`All 37 / Active 22 / Contested 19 / Superseded 15`), 74 clickable relative evidence links; screenshot saved to `experiments/witness-lab/shots/novice-mini-courtroom.png`. Added concise-length guidance (~250-450 lines) to `CLAUDE.md` rule 5 and rebuilt `The-Witness.zip` so live class generation stays fast.
   - Step 7 (Two-folder personal-skills + separate shared-folder test via `.claude/settings.local.json` `additionalDirectories` in `--permission-mode default`): PASS (`8.6s`, read `PINECREST-SHARED-SYNC-42` from separate `Shared-Room-1/` while keeping `.claude/skills/` private).

4. **Wrote deliverables:**
   - Brainstorm & state handoff for the other agent: `handoff/2026-12-13-witness-folder-app-and-novice-test.md`
   - Participant manual test guide (from Chat-mode Claude Desktop -> passthrough JSON -> Code mode -> `The-Witness.zip` -> HTML mini): `docs/witness-lab-participant-test-guide.md`
   - Stopped temporary passthrough gateway on port `8879`; zero background processes remain running.
