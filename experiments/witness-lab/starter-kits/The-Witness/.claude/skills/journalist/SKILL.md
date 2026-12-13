---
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
