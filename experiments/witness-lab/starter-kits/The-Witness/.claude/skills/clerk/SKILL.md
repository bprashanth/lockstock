---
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
