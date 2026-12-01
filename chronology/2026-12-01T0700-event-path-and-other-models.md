# 2026-12-01 07:00 to 08:40 IST: an event install path, other models, two fixes

Follows [2026-12-01T0030](2026-12-01T0030-stock-desktop-poc.md). The owner asked:
- whether DeepSeek (and, for production, Sarvam) can be used;
- to keep the report up to date;
- to give the repo io's and silo's layout;
- to write a quickstart for events that works on Mac and Windows with nothing but the app and a click.

## Done
- **Routing:** `LOCKSTOCK_ROUTES` maps Desktop's Claude names to any upstream model. DeepSeek V4.1 Flash, through
  idli-remote, did file, review, query and a correct answer in Desktop (shots 62–66).
- **Unsigned thinking:** DeepSeek's reasoning blocks have no signature. io's masker skips thinking blocks, and
  io's leak check refused the next turn. The gateway now drops unsigned thinking from earlier turns (test 15).
- **Event path:**
  - `gateway/hosted_mcp.py` (Streamable HTTP, secret in the URL) and a drop page (`/drop/<user>`).
  - `gateway.py event-config NAME --out FILE` writes one importable Desktop config per person.
  - Ran on a fresh Desktop (my previous Desktop state set aside, not deleted) with the managed file moved aside,
    and the config accepted ("No Claude.ai account needed").
  - The hosted MCP connected and Claude gave the drop link. The file was dropped, reviewed and shared, and the
    answer was right (applicants_2025.xlsx: 8 cities × 25, all averages match).
  - Wire audit: 0 of 600 names, phones and emails (shots 70–93; test 16).
- **io fix** (`../io` `f5ac3d84` on `acumen_v0`, not pushed): `privacy._redact` is ~10× faster with the same
  output (41 texts compared). io's 106 privacy and proxy tests pass. Before it, one 200-row file made each
  Desktop request take minutes.
- **Repo:** `chronology/README.md`, `narrative/` opening, `docs/events.md` (the authority for events), README
  quickstart. Desktop test harness moved to `tests/desktop/`. The report is updated, not rewritten.

## Found
- Desktop's Import configuration file dialog goes through the desktop portal, which can't mount on this
  headless box. The imported file was proven by writing it where an import puts it (`~/.config/Claude-3p/
  configLibrary/`). The click-through still needs a real Mac or PC.
- My first DeepSeek run stalled on a 6,341-value vault that my own 18-file smoke test had built under one user.
  It was moved to fresh users (`tester2`, `eventtest`).
- Sarvam serves an OpenAI-style API only, so a format bridge is needed (report, "Other models").

## Left running / changed on this machine
- Gateway via `gateway/ctl.sh` (no routes now), Desktop on Xvfb :50 using the imported `eventtest` config,
  Firefox on :50.
- `/etc/claude-desktop/managed-settings.json` moved to `managed-settings.json.poc-off`. My earlier Desktop state
  is in `~/.config/Claude.poc-backup` and `~/.config/Claude-3p.poc-backup`. Move them back to return to the
  IT-managed setup.
- `~/.config/lockstock/io.key` now holds `tester2`'s key (`tester1.key` unchanged).

## Secrets in screenshots
Screenshots show localhost-only secret links: review, drop and dashboard links, and one export, all for test users
on synthetic data. They were rotated before commit, so the pictured links no longer work (an old dashboard link
was checked: 404).

## Not touched
- silo, the production worktree, Docker Hub. Nothing pushed, in either repo. No public hostname created.
