# Welcome to The Witness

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
