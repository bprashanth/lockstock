# My Application (Insight Out Blank Lab Template)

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
