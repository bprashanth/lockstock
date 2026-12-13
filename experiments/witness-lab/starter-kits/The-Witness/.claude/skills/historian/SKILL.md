---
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
