---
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
