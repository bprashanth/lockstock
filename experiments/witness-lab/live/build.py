"""Build the small live-room kit without editing the original starter."""

import json, sys
from pathlib import Path

here = Path(__file__).resolve().parent
dest = Path(sys.argv[1])
if dest.exists() and any(dest.iterdir()):
    raise SystemExit("Build into a new directory")
dest.mkdir(parents=True, exist_ok=True)


def put(name, text):
    path = dest / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(text.strip() + "\n")


put("CLAUDE.md", (here / "CLAUDE.md").read_text())
put(
    ".claude/settings.json",
    json.dumps(
        {
            "permissions": {
                "blockReadsOutsideWorkingDirectories": True,
                "blockWritesOutsideWorkingDirectories": True,
                "deny": ["Bash", "PowerShell", "Monitor"],
            }
        },
        indent=2,
    ),
)
put("START-HERE.md", "Open Live in Claude Desktop Code. Ask “What does this app do?”")
for folder in ["transcripts", "summaries", "memory", "proposals", "minis"]:
    put(folder + "/README.md", "Claude saves your work here automatically.")
for name, description, instructions in [
    (
        "journalist",
        "Check two written copies of a conversation when someone asks what was said.",
        """
Read desk.txt and call.txt for the selected meeting. They cover one conversation, transcribed twice. Pair turns by speaker and order. Times may differ. Never count matching words as independent confirmation.
Save a short account in summaries/<meeting>-words.md. Include both wordings with times when amounts, names, tasks or dates differ. Link the two WAVs for listening. Do not guess. Apply only confirmed corrections in proposals/<meeting>.md. Keep unresolved details open.
In chat show one concrete check. Offer to make minutes next if nothing needs a decision.""",
    ),
    (
        "clerk",
        "Prepare short minutes or find tasks from a conversation.",
        """
Read summaries/<meeting>-words.md and any corrections. Save summaries/<meeting>-minutes.md. Use four small groups: Decisions, Tasks (who and when if agreed), Suggestions, Open questions. Proposals by Kavita are suggestions until accepted. Never turn an idea into a commitment. Label uncertain words. Show one task to verify or say none was agreed.""",
    ),
    (
        "historian",
        "Compare meetings to see what changed or remains unresolved.",
        """
Read *-minutes.md in time order. Check corrections. Update memory/current.md with current decisions, changes, open tasks and unresolved differences. Link each item to the relevant minutes. Keep a previous decision unless the group actually changed it. With one meeting, say so and show one open item.""",
    ),
]:
    put(
        ".claude/skills/" + name + "/SKILL.md",
        f"---\nname: {name}\ndescription: {description}\n---\n" + instructions,
    )
