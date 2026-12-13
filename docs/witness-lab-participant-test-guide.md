# Participant Manual Test Guide: Running The Witness in Stock Claude Desktop (Code Mode)

This guide walks you step by step — starting from a stock **Claude Desktop currently in Chat mode** — to test `The-Witness.zip` end to end exactly like a workshop participant.

---

## Prerequisites (Host / Instructor One-Time Setup on Your DGX)

Because the production Silo gateway is currently stopped, start a local **passthrough** Lockstock gateway first (or if testing from another laptop over Tailscale, bind to `0.0.0.0` and use your Tailscale IP `100.82.28.38` instead of `127.0.0.1`):

### Option A - Testing on the same machine (`127.0.0.1`)
```bash
cd /home/beeps/src/github.com/bprashanth/lockstock
mkdir -p /tmp/witness-manual/{config,data}

# 1. Start the Lockstock gateway in a terminal (leave it running)
LOCKSTOCK_CONFIG=/tmp/witness-manual/config \
LOCKSTOCK_DATA=/tmp/witness-manual/data \
LOCKSTOCK_PUBLIC_URL=http://127.0.0.1:8879 \
LOCKSTOCK_ROUTES='{"anthropic/claude-sonnet-5.5": "deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5": "deepseek/deepseek-v4.1-flash"}' \
.venv/bin/python -I gateway/gateway.py serve --host 127.0.0.1 --port 8879

# 2. In a second terminal, issue a PASSTHROUGH config JSON (does NOT affect protect/Excel keys)
LOCKSTOCK_CONFIG=/tmp/witness-manual/config \
LOCKSTOCK_DATA=/tmp/witness-manual/data \
LOCKSTOCK_PUBLIC_URL=http://127.0.0.1:8879 \
.venv/bin/python -I gateway/gateway.py event-config witness_manual \
  --mode passthrough --budget-usd 5 --out /tmp/witness-manual/io-witness-manual.json
```

### Option B - Testing from a Mac/Windows laptop over Tailscale (`100.82.28.38`)
Replace `127.0.0.1` with `0.0.0.0` on `--host` and `http://100.82.28.38:8879` on `LOCKSTOCK_PUBLIC_URL`:
```bash
LOCKSTOCK_CONFIG=/tmp/witness-manual/config \
LOCKSTOCK_DATA=/tmp/witness-manual/data \
LOCKSTOCK_PUBLIC_URL=http://100.82.28.38:8879 \
LOCKSTOCK_ROUTES='{"anthropic/claude-sonnet-5.5": "deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5": "deepseek/deepseek-v4.1-flash"}' \
.venv/bin/python -I gateway/gateway.py serve --host 0.0.0.0 --port 8879
```
And issue the JSON with `LOCKSTOCK_PUBLIC_URL=http://100.82.28.38:8879`, then copy `io-witness-manual.json` and `experiments/witness-lab/starter-kits/The-Witness.zip` to your laptop.

---

## Step 1 - Switch Claude Desktop to the Passthrough JSON & Code Mode

1. Open **Claude Desktop**.
2. Go to **Settings -> Developer -> Third-Party Inference** (or your 3P config selector where your existing Chat-mode JSON is loaded).
3. Load **`io-witness-manual.json`** (the new `--mode passthrough` JSON).
   - *Note:* If your previous JSON had `"disableCodeMode": true` or `"hideCodeTab": true` from earlier Chat-only experiments, loading `io-witness-manual.json` removes those restrictions so the **Code** tab appears.
4. Restart Claude Desktop if prompted so the new JSON takes effect.
5. Verify in the top bar that you can switch from **Chat** to **Code** (and confirm your model routes to DeepSeek via your local Lockstock gateway terminal logs).

---

## Step 2 - "Install" The Witness (Unzip and Open Folder)

1. Grab **`experiments/witness-lab/starter-kits/The-Witness.zip`** and extract it anywhere convenient (for example `~/Desktop/The-Witness`).
2. In **Claude Desktop -> Code** tab, click **Open Folder** (or select workspace) and pick the extracted **`The-Witness`** folder.
3. That's the entire installation. Do **not** manually open `.claude/` — you'll drive everything in plain English.

---

## Step 3 - Walk Through the Participant Exercises (Copy-Paste Prompts)

### Exercise 1 - Inspect a Skill Without Touching Hidden Files (2 min)
Prompt:
> Show me how the Clerk skill works. Open its instructions and explain them to me in plain English.

**What to check:** Claude reads `.claude/skills/clerk/SKILL.md` and explains the simple `[CLERK-V0]` rules without you ever finding the hidden `.claude/` folder.

### Exercise 2 - Run the Starter `v0` Clerk on a Transcript (3 min)
First copy one practice transcript into `transcripts/` (or just ask Claude to copy it for you!):
> Copy `practice-transcripts/2026-11-10_m1_asha.txt` into `transcripts/2026-11-10_m1_asha.txt`, then run the Clerk skill on it and save the output to `summaries/m1_v0.md`.

**What to check:** Open `summaries/m1_v0.md` (or ask Claude to show it). Notice two things:
1. Real names (`Asha`, `Kabir`, `Devika`, `Riverstone`) appear cleanly — zero `NAME_00` masking!
2. Notice the deliberately flawed `v0` Clerk probably lumped Devika's casual remark (*"paint the notice board someday, just a random thought"*) under **Decisions** and missed explicit owners!

### Exercise 3 - Use the Agent to Improve Its Own Procedure (5 min)
Prompt:
> Modify the Clerk skill so that it uses tag `[CLERK-V1]`, strictly separates formal Commitments/Decisions from casual Suggestions, captures explicit Owner and Due Date for Action Items, and adds Risks and Open Questions sections. Show me the changes, save the updated skill, re-run Clerk on `transcripts/2026-11-10_m1_asha.txt` into `summaries/m1_v1.md`, and compare `m1_v0.md` vs `m1_v1.md`.

**What to check:**
- `.claude/skills/clerk/SKILL.md` is updated on disk.
- `summaries/m1_v1.md` moves *"paint the notice board"* out of Decisions and captures owners cleanly.

### Exercise 4 - Add `context/` + Reconcile Multi-Mic Recordings (2-Pass Journalist -> Clerk) (8 min)
Prompt:
> Populate `context/people.md` with Asha (Committee Chair / Judge), Kabir (Field Engineer), and Devika (Treasurer), and add to `context/glossary.md`: `check dam` (often misheard as "Czech dam"), `Riverstone Builders`, `Hilltop Masons`, and `Sector North`. Then copy the remaining 3 files from `practice-transcripts/` (`2026-11-10_m1_kabir_noisy.txt`, `2026-11-24_m2_asha.txt`, `2026-11-24_m2_kabir_noisy.txt`) into `transcripts/`.

Now run **2-pass reconciliation** on Meeting 1 & Meeting 2:
> Run the Journalist skill on Meeting 1 (`transcripts/2026-11-10_m1_asha.txt` and `transcripts/2026-11-10_m1_kabir_noisy.txt`) using `context/glossary.md` and save to `summaries/m1_reconciled_transcript.md`. Then run Clerk on `summaries/m1_reconciled_transcript.md` and save to `summaries/m1_reconciled_summary.md`.

Then repeat for Meeting 2:
> Now run Journalist on Meeting 2 (`transcripts/2026-11-24_m2_asha.txt` and `transcripts/2026-11-24_m2_kabir_noisy.txt`) into `summaries/m2_reconciled_transcript.md`, then Clerk into `summaries/m2_reconciled_summary.md`.

**What to check:**
- `"Czech dam"` was fixed to **`check dam`** automatically using `context/glossary.md`.
- Journalist flagged the **`15,000` vs `50,000` INR advance** conflict between Asha's clean mic and Kabir's noisy mic for the Judge instead of silently guessing.

### Exercise 5 - Historian & "Does Witness Agreement Make Something True?" (5 min)
Drop the false-consensus teammate notes into `proposals/` and run Historian:
> Copy `practice-transcripts/judge_conflict_note.md` into `proposals/teammate_notes.md`. Then run the Historian skill across `summaries/m1_reconciled_summary.md`, `summaries/m2_reconciled_summary.md`, both reconciled transcripts, and `proposals/teammate_notes.md` to update `memory/courtroom.md`.

**What to check:** Read `memory/courtroom.md`:
- Shows Active Decisions (Hilltop at `38,500 INR`) vs Superseded Decisions (Riverstone at `42,000 INR`).
- **The big catch:** Even though *both* User A and User B wrote manual notes mentioning a `15,000 INR` deposit refund from Riverstone, Historian proves from Meeting 2 that the advance was **never released**, so no refund exists!

### Exercise 6 - Build & Open Your Local HTML Mini (5 min)
Prompt:
> Build me a simple, self-contained HTML page in `minis/courtroom.html` that displays the current Courtroom using `memory/courtroom.md` as the source. Show Active Decisions, Superseded Decisions, Action Items, Risks, and Conflicts/Judge Items in separate sections with working filter buttons (All, Active, Contested, Superseded) and clickable relative links to the supporting files in `../summaries/` and `../transcripts/`.

**What to check:**
1. Open your file manager (Finder / Explorer / Files), go into `The-Witness/minis/`, and **double-click `courtroom.html`**.
2. Click the filter buttons (`All`, `Active`, `Contested`, `Superseded`) and click a link to `../summaries/` or `../transcripts/` — works 100% offline with no server!

---

## Optional Step 4 - Test Separate Shared Folder (`Dropbox` / `Google Drive`)

To keep your `.claude/skills/` private while reading transcripts from a shared team folder (e.g. `~/Dropbox/Room-1-Shared` or `~/Google Drive/Room-1-Shared`), create `The-Witness/.claude/settings.local.json`:
```json
{
  "permissions": {
    "allow": ["Read"],
    "additionalDirectories": ["/full/path/to/Room-1-Shared"]
  }
}
```
Then ask Claude Code in `The-Witness`: *"List and read the latest transcript in `/full/path/to/Room-1-Shared/transcripts/`."* It will read the shared evidence without ever sharing your `.claude/skills/`!

---

## Optional Step 5 - Try `Blank-Lab.zip`

Unzip `experiments/witness-lab/starter-kits/Blank-Lab.zip` (`My-Application/`), open it in Claude Desktop Code, and try turning it into a small app for one of your own workflows (Field Programme, Fundraising, or M&E).
