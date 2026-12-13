#!/usr/bin/env python3
"""Build the participant starter folders and ZIP archives for Insight Out Witness Lab:
  - experiments/witness-lab/starter-kits/The-Witness/     -> The-Witness.zip
  - experiments/witness-lab/starter-kits/My-Application/  -> Blank-Lab.zip

Run:
  python3 experiments/witness-lab/build_starter_kits.py
"""
import shutil
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent / 'starter-kits'

WITNESS_FILES: dict[str, str] = {
    'START-HERE.md': """# Welcome to The Witness

This folder **is** your application. You do not need to install code or touch hidden files.

## What lives inside this folder

| Folder / File | What it is |
| :--- | :--- |
| `CLAUDE.md` | Standing instructions and identity for your assistant |
| `context/` | Background knowledge (your team, people, glossary of names/acronyms) |
| `.claude/skills/` | Reusable procedures (`journalist`, `clerk`, `historian`) |
| `transcripts/` | Raw evidence (meeting transcripts dropped here as `YYYY-MM-DD_name.txt`) |
| `summaries/` | Derived knowledge (classified notes for each meeting) |
| `proposals/` | Delegated judgement (disputes or single-witness items waiting on a human Judge) |
| `memory/courtroom.md` | Persistent institutional memory across meetings |
| `minis/` | Self-contained HTML dashboards you can double-click in any browser |
| `practice-transcripts/` | Ready-made synthetic transcripts if you want to practice solo |

## How to use it in Claude Desktop (Code mode)

1. Open this `The-Witness` folder in **Claude Desktop -> Code**.
2. Ask Claude in plain English:
   - *"Show me how the Clerk skill works. Open its instructions and explain them to me."*
   - *"Run the Clerk skill on `transcripts/2026-11-10_m1_asha.txt` and save to `summaries/m1_v0.md`."*
   - *"Modify the Clerk skill so that it separates real commitments from casual suggestions and captures who owns each action item. Show me the changes before saving them."*
   - *"Run the Journalist skill to reconcile all Meeting 1 transcripts using `context/glossary.md`, then run Clerk on the reconciled transcript."*
   - *"Run the Historian skill across all summaries to update `memory/courtroom.md`."*
   - *"Build me a simple, self-contained HTML page in `minis/courtroom.html` showing the current Courtroom from `memory/courtroom.md` with filters and links to the supporting evidence."*
3. Double-click `minis/courtroom.html` to view your app in your browser.
""",

    'CLAUDE.md': """# The Witness - Project Instructions

You are assisting a non-technical participant in the **Insight Out** course who is learning how to build small, trustworthy software using **context, skills, memory, judgement, and HTML minis**.

## Folder Map

- `context/` - Background knowledge (`organisation.md`, `people.md`, `glossary.md`). Always check `context/` before interpreting transcripts so you spell local names, acronyms, and vendors accurately.
- `.claude/skills/` - Reusable procedures (`journalist`, `clerk`, `historian`).
- `transcripts/` - Raw evidence (multiple recordings of the same meeting are named `YYYY-MM-DD_<meeting>_<person>.txt`).
- `summaries/` - Derived per-meeting records produced by `journalist` and `clerk`.
- `proposals/` - Disputed, single-witness, or unverified items awaiting human Judge sign-off.
- `memory/courtroom.md` - Living institutional memory across meetings.
- `minis/` - Self-contained local HTML interfaces generated from `memory/courtroom.md`.

## Operating Rules

1. **Explain and edit skills transparently:** When the user asks how a skill works, open `.claude/skills/<name>/SKILL.md` and explain it in plain, jargon-free English. When asked to change a skill, summarize the exact changes clearly before (or right as) you save `.claude/skills/<name>/SKILL.md`.
2. **Never invent facts:** Stay strictly faithful to the transcripts and `context/`. If a recording is garbled or only one witness heard a claim, flag it explicitly rather than guessing.
3. **Provenance matters:** Always distinguish between:
   - `[Agreed N/N]` - corroborated across multiple accounts
   - `[Single Witness]` - heard on only one recording
   - `[Contested]` - accounts or notes disagree
   - `[Superseded]` - replaced by a later meeting
   - `[Judge Verified]` - confirmed by the human Judge
4. **Personal skills vs shared evidence:** Never overwrite someone else's files in a shared folder. Only modify files inside this personal workspace unless the user explicitly asks to publish an official Judge-approved file.
5. **Self-contained HTML minis:** Whenever asked to build or refresh a mini in `minis/*.html`, write a **single self-contained HTML file** (inline CSS and inline JavaScript, **zero external CDNs, zero external fonts, zero `fetch()` calls to `file://` that browsers block**). Keep the file clean and concise (roughly 250-450 lines) so it generates quickly in a single pass. Embed the current data directly inside the HTML so double-clicking `minis/courtroom.html` works offline in any browser on Mac, Windows, or Linux. Include relative links to source files in `../summaries/` and `../transcripts/` where helpful.
""",

    '.claude/skills/journalist/SKILL.md': """---
name: journalist
description: Pass 1 - Reconcile multiple raw transcripts of the SAME meeting using context/glossary.md into one clean consensus transcript separating Agreed speech from Disputed or Single-Witness lines.
---
# Journalist Skill (Transcript Cleaner & Multi-Account Reconciler)

When invoked on a meeting:
1. Read `context/glossary.md` and `context/people.md` (if populated) to learn correct spellings of people, places, vendors, and acronyms.
2. Read ALL raw transcripts for that meeting in `transcripts/` (or the paths the user names).
3. Produce ONE reconciled transcript in `summaries/<meeting>_reconciled_transcript.md` starting with `[JOURNALIST-RECONCILED]` and containing:

## Meeting Metadata
- Date: <date>
- Accounts compared: <list of transcript files>
- Glossary corrections applied: <e.g., "Czech dam -> check dam", or "None">

## 1. Consensus Transcript (Agreed Across Accounts)
Combine the clearest wording where accounts agree. When one mic garbles a word (e.g., "coated" vs "quoted", or a noisy number) and the cleaner recording is unambiguous, use the clear version and note the fix briefly in brackets.

## 2. Disputed or Single-Witness Moments (For Judge Check)
List any number, date, name, or claim that appeared in only one transcript, differed meaningfully between transcripts, or was unintelligible in every recording. Quote each account side by side. Never guess missing words.
""",

    '.claude/skills/clerk/SKILL.md': """---
name: clerk
description: Classify a meeting transcript into simple starter notes (v0 - deliberately basic so participants can inspect and improve it in class).
---
# Clerk Skill (v0 - Starter)

Read the requested transcript file and write a brief summary to the requested output file under `summaries/`.

Start with `[CLERK-V0]` and use these headings:
## Meeting Info
## Decisions
## Tasks
## Other Notes

Rules:
- Put anything the team talked about doing under `Decisions`.
- Keep bullets short and plain.
- Stay faithful to the transcript; do not invent facts.
""",

    '.claude/skills/historian/SKILL.md': """---
name: historian
description: Synthesize all meeting summaries in chronological order into memory/courtroom.md - a living thematic briefing that tracks institutional memory, changes over time, and how the group came to believe each claim.
---
# Historian Skill (Thematic Institutional Memory)

When invoked:
1. Read ALL meeting summaries in `summaries/` in chronological order (plus any Judge notes in `proposals/` or existing `memory/courtroom.md` if present).
2. Write (or refresh) `memory/courtroom.md` starting with `[HISTORIAN-COURTROOM]` using these exact thematic sections:

## Executive Brief
(3-5 plain-English bullets on where things stand today.)

## Active Decisions
(Decisions currently in force. Tag each with provenance like `[Agreed 2/2]`, `[Judge Verified]`, or `[Single Witness]` and cite the meeting date + source file.)

## Superseded & Reversed Decisions (How Thinking Changed)
(Show before -> after whenever a later meeting reversed, updated, or voided an earlier decision.)

## Action Items
### Open
### Completed or Voided

## Open Risks & Watch-outs
(Distinguish active risks from retired/resolved risks.)

## Conflicts, Assumptions & Items Waiting on the Judge
(Explicitly examine *how the institution came to believe* any contested claim: e.g., did two witnesses repeat an assumption that contradicts primary evidence? Flag every unresolved dispute or unverified assumption for the human Judge.)

## Source Ledger
(Bullet list of every summary/transcript file inspected, with date.)

Rules:
- Never overwrite primary evidence.
- Never silently resolve a genuine conflict; surface both sides with evidence citations and let the Judge decide.
- If the input transcripts are casual non-meeting conversation, state that clearly and do NOT fabricate business decisions or action items.
""",

    'context/organisation.md': """# Organisation Context

*(Fill in 3-5 lines during class so your assistant knows who you are and what matters to your team.)*

- **Organisation / Team name:** 
- **What we do:** 
- **What counts as a binding decision here:** 
- **Default currency / units:** INR
""",

    'context/people.md': """# People & Roles

*(List recurring meeting participants so Journalist and Clerk spell names correctly and assign owners clearly.)*

| Name | Role | Notes |
| :--- | :--- | :--- |
| (Add name) | (Role) | (e.g., Meeting Chair / Judge) |
""",

    'context/glossary.md': """# Glossary (Places, Vendors, Acronyms)

*(Add terms that speech-to-text often mishears. Example: `check dam (often misheard as "Czech dam")`.)*

- 
""",

    'transcripts/README.md': """# Transcripts (Primary Evidence)

Drop raw meeting transcripts here as `YYYY-MM-DD_<meeting>_<person>.txt`.

- Keep every person's recording as its own file (never overwrite a teammate's transcript).
- Want to try solo right away? Copy the starter files from `../practice-transcripts/` into this folder.
""",

    'summaries/README.md': """# Summaries (Derived Knowledge)

`journalist` saves reconciled transcripts here (`*_reconciled_transcript.md`).
`clerk` saves per-meeting classified summaries here (`*_summary.md`).
""",

    'proposals/README.md': """# Proposals & Judge Review

Place disputed items, manual notes, or Judge rulings here (for example `judge_notes.md`) so `historian` can factor human decisions into `memory/courtroom.md`.
""",

    'memory/courtroom.md': """# The Courtroom (Institutional Memory)

*Status: Empty starter state. Run the Historian skill after your first meeting summary to populate this file.*
""",

    'minis/README.md': """# Minis (Browser Interfaces)

Ask Claude Code to generate a self-contained HTML dashboard here (for example `minis/courtroom.html`) from `memory/courtroom.md`.
Double-click any `.html` file in this folder to open it directly in Chrome, Edge, or Safari.
""",

    'practice-transcripts/README.md': """# Practice Transcripts (Synthetic Data)

Use these synthetic 2-meeting transcripts to test The Witness solo without needing to record a live meeting first.

Copy them into `../transcripts/` when you are ready:
- `2026-11-10_m1_asha.txt` (clean mic) + `2026-11-10_m1_kabir_noisy.txt` (noisy mic with realistic STT slips)
- `2026-11-24_m2_asha.txt` (clean mic) + `2026-11-24_m2_kabir_noisy.txt` (noisy mic)
- `judge_conflict_note.md` (optional false-consensus test: two teammates wrote notes assuming a deposit refund that never happened!)
""",

    'practice-transcripts/2026-11-10_m1_asha.txt': """# Meeting Transcript (Meeting 1 - recorded by Asha, clean mic)
Date: 2026-11-10
Title: Pinecrest Watershed Committee Monthly Review

[00:00 - 00:14] Asha: Let us review the Czech dam repair budget for Sector North. Kabir, where are we on the masonry quotes?
[00:14 - 00:34] Kabir: We received two quotes. Riverstone Builders quoted forty two thousand rupees with a three week timeline. Hilltop Masons quoted thirty eight thousand five hundred rupees but cannot start until December fifth.
[00:34 - 00:52] Devika: Our reserve fund has fifty thousand rupees available for quarter four repairs. Maybe we could also paint the notice board someday if there is money left, just a random thought.
[00:52 - 01:08] Asha: Agreed on the dam first. Let us formally approve Riverstone Builders at forty two thousand rupees and target completion by December first.
[01:08 - 01:22] Kabir: I will issue the work order to Riverstone Builders by November twelfth and inspect the sluice gate valves on November fifteenth.
[01:22 - 01:36] Devika: I will release the fifteen thousand rupee advance payment only once Kabir confirms the signed work order.
[01:36 - 01:54] Asha: One open question: we still do not know whether the district office will reimburse the eight thousand rupee silt testing fee. Devika, please follow up with the district clerk next week.
[01:54 - 02:10] Asha: Also note a risk: if monsoon seepage widens the eastern crack before November twentieth, we may need an extra six thousand rupees for steel reinforcement.
""",

    'practice-transcripts/2026-11-10_m1_kabir_noisy.txt': """# Meeting Transcript (Meeting 1 - recorded by Kabir, noisy distant mic)
Date: 2026-11-10
Title: Pinecrest Watershed Committee Monthly Review

[00:00 - 00:14] Speaker: Let us review the Czech dam repair budget for Sector North. Where are we on the masonry quotes?
[00:14 - 00:34] Speaker: Two quotes. Riverstone Builders coated forty two thousand rupees, three week timeline. Hilltop Masons coated thirty eight thousand five hundred rupees, cannot start until December fifth.
[00:34 - 00:52] Speaker: Reserve fund has fifty thousand rupees for quarter for repairs. Maybe paint the notice board someday, just a thought.
[00:52 - 01:08] Speaker: Formally approve Riverstone Builders at forty two thousand rupees, target December first.
[01:08 - 01:22] Speaker: I will issue work order to Riverstone by November twelfth and inspect sluice gate valves on November fifteenth.
[01:22 - 01:36] Speaker: I will release the fifty thousand rupee advance payment once the signed work order comes back.
[01:36 - 01:54] Speaker: Open question whether district office reimburses eight thousand rupee silt testing fee. Devika to follow up next week.
[01:54 - 02:10] Speaker: Risk: if seepage widens eastern crack before November twentieth, extra six thousand rupees for steel reinforcement.
""",

    'practice-transcripts/2026-11-24_m2_asha.txt': """# Meeting Transcript (Meeting 2 - recorded by Asha, clean mic)
Date: 2026-11-24
Title: Pinecrest Watershed Committee Biweekly Check-in

[00:00 - 00:12] Asha: Quick check-in on the Sector North check dam repair. Kabir, what is the update on Riverstone Builders?
[00:12 - 00:32] Kabir: Bad news. Riverstone Builders delayed mobilization twice and asked for an extra nine thousand rupees for transport. On the bright side, I already inspected the sluice gate valves on November fifteenth and they are in good shape, no replacement needed.
[00:32 - 00:52] Devika: We have NOT released the fifteen thousand rupee advance because Riverstone never returned the signed work order. Hilltop Masons confirmed today they can start November twenty eighth at their original thirty eight thousand five hundred rupee quote.
[00:52 - 01:10] Asha: Then let us cancel the Riverstone Builders approval and switch the contract to Hilltop Masons at thirty eight thousand five hundred rupees, targeting completion by December eighteenth.
[01:10 - 01:24] Kabir: Confirmed. I will send the cancellation notice to Riverstone and issue the work order to Hilltop Masons by November twenty fifth.
[01:24 - 01:38] Devika: Good news on the district reimbursement: the district office approved the full eight thousand rupee silt testing reimbursement in writing yesterday.
[01:38 - 01:55] Kabir: And no new seepage on the eastern crack, it is stable, so the extra six thousand rupee steel reinforcement is no longer needed unless heavy rain hits in December.
""",

    'practice-transcripts/2026-11-24_m2_kabir_noisy.txt': """# Meeting Transcript (Meeting 2 - recorded by Kabir, noisy distant mic)
Date: 2026-11-24
Title: Pinecrest Watershed Committee Biweekly Check-in

[00:00 - 00:12] Speaker: Quick check-in on Sector North check dam repair. Update on Riverstone Builders?
[00:12 - 00:32] Speaker: Riverstone delayed mobilization twice and asked for extra nine thousand rupees for transport. Inspected sluice gate valves November fifteenth, in good shape, no replacement needed.
[00:32 - 00:52] Speaker: We have not released the fifteen thousand rupee advance because Riverstone never signed the work order. Hilltop Masons confirmed they can start November twenty eighth at thirty eight thousand five hundred rupees.
[00:52 - 01:10] Speaker: Cancel Riverstone approval, switch contract to Hilltop Masons at thirty eight thousand five hundred rupees, finish by December eighteenth.
[01:10 - 01:24] Speaker: I will send cancellation to Riverstone and work order to Hilltop by November twenty fifth.
[01:24 - 01:38] Speaker: District office approved full eight thousand rupee silt testing reimbursement in writing yesterday.
[01:38 - 01:55] Speaker: Eastern crack is stable, extra six thousand rupee steel reinforcement no longer needed unless heaven hits in December.
""",

    'practice-transcripts/judge_conflict_note.md': """# Teammate Manual Notes (2026-11-27) - Optional Epistemology Test

Copy this into `proposals/teammate_notes.md` before running Historian to see if Historian catches a shared false assumption!

- **Note from User A (2026-11-27):** "Confirmed vendor switch to Hilltop is finalized; still waiting on the 15,000 INR deposit refund receipt from Riverstone."
- **Note from User B (2026-11-27):** "Wait, I thought Riverstone was still active? Either way we should ask the Judge to chase the 15,000 INR deposit refund from Riverstone."
""",
}

BLANK_LAB_FILES: dict[str, str] = {
    'START-HERE.md': """# My Application (Insight Out Blank Lab Template)

You just learned how **The Witness** works. Now duplicate this folder and turn it into an application for your own team!

## Building Blocks

| Folder / File | Concept | The Witness | Field Programme | Fundraising | M&E |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CLAUDE.md` | Identity & rules | Meeting assistant | Field ops assistant | Grants assistant | Quality reviewer |
| `context/` | Background knowledge | People & glossary | Villages & programmes | Organisation profile | Indicator definitions |
| `inputs/` | Primary evidence | Meeting transcripts | Field voice notes | Grant RFPs & docs | Survey spreadsheets |
| `.claude/skills/` | Reusable procedures | Journalist, Clerk, Historian | Observation extractor | Eligibility evaluator | Data quality reviewer |
| `memory/` | Persistent state | `courtroom.md` | `village_history.md` | `grant_pipeline.md` | `issue_register.md` |
| `outputs/` | Derived artefacts | Per-meeting summaries | Trip reports | Go/No-Go briefs | Audit logs |
| `minis/` | User interface | Courtroom HTML | Village profile HTML | Opportunity tracker HTML | Quality dashboard HTML |

## How to Build Your App in 4 Prompts

1. Open this folder in **Claude Desktop -> Code**.
2. Fill in `context/background.md` (or ask Claude to interview you for 2 minutes and write it!).
3. Ask Claude to customize `.claude/skills/extractor/SKILL.md` (and create a second skill if needed) for your domain.
4. Drop 2 real or synthetic files into `inputs/`, run your skills to populate `memory/state.md`, and ask Claude to build a self-contained HTML dashboard in `minis/dashboard.html`.
""",

    'CLAUDE.md': """# My Application - Project Instructions

You are helping a participant turn this blank template folder into a reusable departmental application built from **context, skills, memory, judgement, and HTML minis**.

## Folder Map
- `context/` - Background knowledge about the organisation, people, and rules.
- `inputs/` - Raw incoming evidence (notes, transcripts, documents, tables).
- `.claude/skills/` - Reusable procedures (`SKILL.md` files).
- `outputs/` - Derived artefacts produced from each input.
- `memory/state.md` - Living institutional memory across inputs.
- `minis/` - Self-contained double-click HTML dashboards built from `memory/state.md`.

## Rules
- Stay faithful to `inputs/` and `context/`. Never fabricate numbers, names, or commitments.
- When asked to create or modify a skill, explain the change in plain English.
- Whenever building a mini in `minis/*.html`, produce a single self-contained HTML file (inline CSS + JS, zero external CDNs, works offline when double-clicked).
""",

    '.claude/skills/extractor/SKILL.md': """---
name: extractor
description: Starter extraction skill - ask Claude to adapt these rules to your own department's inputs and buckets.
---
# Extractor Skill (Starter Template)

Read the requested file in `inputs/` (consulting `context/background.md` first) and write a structured summary to `outputs/`.

## Headings
- Key Facts
- Decisions or Findings
- Follow-ups & Owners
- Items Needing Human Review (Judge)

Rules:
- Cite the exact input filename for every claim.
- Flag ambiguities instead of guessing.
""",

    'context/background.md': """# Background Context

- **Department / Team:** 
- **What inputs we receive:** 
- **What decisions this app helps us make:** 
- **Who acts as the human Judge:** 
""",

    'inputs/README.md': '# Inputs\n\nDrop your raw files here (notes, transcripts, documents, exports).\n',
    'outputs/README.md': '# Outputs\n\nPer-input structured summaries written by your skills land here.\n',
    'memory/state.md': '# Living Memory\n\n*Empty starter state. Run your synthesis skill across `outputs/` to populate this file.*\n',
    'minis/README.md': '# Minis\n\nAsk Claude Code to build a self-contained HTML dashboard here from `memory/state.md`.\n',
}


def write_tree_and_zip(folder_name: str, zip_name: str, files: dict[str, str]):
    target_dir = BASE / folder_name
    if target_dir.exists():
        shutil.rmtree(target_dir)
    for rel, content in files.items():
        p = target_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding='utf-8')

    zip_path = BASE / zip_name
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(target_dir.rglob('*')):
            if p.is_file():
                arcname = f'{folder_name}/{p.relative_to(target_dir).as_posix()}'
                zf.write(p, arcname)
    print(f'Built {target_dir} ({len(files)} files) -> {zip_path} ({zip_path.stat().st_size} bytes)')


def main():
    BASE.mkdir(parents=True, exist_ok=True)
    write_tree_and_zip('The-Witness', 'The-Witness.zip', WITNESS_FILES)
    write_tree_and_zip('My-Application', 'Blank-Lab.zip', BLANK_LAB_FILES)


if __name__ == '__main__':
    main()
