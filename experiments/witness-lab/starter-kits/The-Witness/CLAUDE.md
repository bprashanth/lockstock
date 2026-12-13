# The Witness - Project Instructions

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
