#!/usr/bin/env python3
"""Benchmark the simplified 2-skill Witness Lab v2 workflow using the winning STT model
from bench_parakeet_edacc.py and Lockstock gateway `mode=passthrough`:

  1. Everyone records -> append-only `transcripts/<meeting>_<user>.txt` (3 mics: clean, noisy, gsm)
  2. `/clerk` (Reconciler) -> reads all accounts of ONE meeting, produces `meetings/<meeting>_reconciled.md`
     with two clear sections:
       - `## 1. Agreed Across Accounts` (corroborated by >= 2 recordings)
       - `## 2. Needs Judge Check (Single-Source or Disputed)`
  3. `/historian` (Thematic Report) -> reads ONLY `meetings/*.md` in chronological order and writes
     a fresh, concise thematic briefing report `reports/latest_brief.md` (NO Excel, NO JSON diffs, NO lock conflicts).
  4. Edit-and-Rerun proof -> adds `## Budget & Vendor Ledger` to `historian/SKILL.md` and regenerates
     `reports/latest_brief_v2_budget.md`.

Tests BOTH:
  - Track A: Real Indian-English human conversations (`EDACC-C05`, `EDACC-C36`, 3 channels each)
  - Track B: 2-meeting Pinecrest committee arc (`m1_scripted`, `m2_scripted`, 3 mics each)

Run:
  .venv/bin/python -u experiments/witness-lab/bench_v2_reconciler_historian.py
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path('/tmp/witness-lab-runtime/bench')
V2_ROOT = ROOT / 'parakeet_v2'
BENCH_CFG = ROOT / 'witness-bench.json'

RECONCILER_CLERK_SKILL = """---
name: clerk
description: Reconcile multiple participants' recordings of the SAME meeting into one consensus record separating Agreed facts from Disputed / Single-Source items for the Judge.
---
# Clerk Skill (v2 - Multi-Account Reconciler)

When asked to reconcile a meeting:
1. Read ALL transcript files for that meeting in `transcripts/` (e.g., userA, userB, userC).
2. Compare every factual claim, decision, number, owner, date, risk, and open question across the accounts.
3. Write ONE reconciled markdown file to the requested path in `meetings/` starting with `[CLERK-RECONCILER-V2]` and using these EXACT headings:

## Meeting Metadata
- Date: <date>
- Title: <title>
- Accounts Reconciled: <list filenames>

## 1. Agreed Across Accounts
(Items corroborated by at least 2 recordings. Automatically resolve obvious single-mic transcription slips when the other recordings are clear.)
### Decisions
### Action Items
### Risks
### Open Questions

## 2. Needs Judge Check (Single-Source or Disputed)
(List items heard in ONLY one recording, any disagreement between accounts on numbers/names/dates, or garbled audio where no recording was clear. Quote briefly and explain what the human Judge should confirm.)

Rules:
- Stay strictly faithful to what was actually spoken. NEVER invent business decisions, budgets, or action items from casual non-meeting conversation; write `- None` in empty sections and briefly note what the speakers actually discussed under a `### Topic Summary` line if it was casual conversation.
- Convert spoken numbers into clear numerals (e.g. `38,500 INR`) when money or counts are mentioned.
"""

THEMATIC_HISTORIAN_SKILL_V1 = """---
name: historian
description: Read all reconciled meeting notes in meetings/ and generate a fresh, concise thematic briefing report in reports/latest_brief.md.
---
# Historian Skill (v2 - Thematic Briefing Report)

When invoked:
1. Read ALL reconciled meeting notes in `meetings/` in chronological order.
2. Do NOT manage spreadsheets, databases, or JSON diffs. Simply synthesize the current truth across all meetings into one clean, readable briefing report at the requested output path in `reports/`.
3. Start with `[HISTORIAN-BRIEF-V2]` and use these EXACT broad thematic headings:

## Executive Summary
(3-5 bullet plain-English overview of where things stand today.)

## Active Decisions & Current Direction
(Only decisions currently in force; note clearly if a newer meeting reversed or superseded an earlier decision.)

## Open Risks & Watch-outs
(Active risks that still need attention; explicitly distinguish retired/closed risks.)

## Action Items (Open vs Completed)
### Still Open
### Completed / Voided

## Open Questions & Items Waiting on Judge
(Unresolved questions plus any unresolved single-source/disputed items flagged by the Reconciler Clerk.)

## What Changed Since the Last Meeting
(Clear before -> after bullets showing progression from earlier meetings to the latest meeting.)

Rules:
- Cite the meeting date for each item.
- If the meetings contain only casual conversation with no decisions, risks, or action items, state that plainly and summarize the conversation themes faithfully without fabricating action items or decisions.
"""

THEMATIC_HISTORIAN_SKILL_V2_BUDGET = THEMATIC_HISTORIAN_SKILL_V1 + """
## Budget & Vendor Ledger
(Added by student edit: summarize every vendor mentioned, quoted/approved amounts, released vs withheld payments, reimbursements, and net savings in one compact markdown table.)
"""


def write_transcript(dst: Path, title: str, date: str, role: str, model_name: str, stt: dict):
    dst.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f'# Transcript ({role} | STT: {model_name})',
        f'Date: {date}',
        f'Title: {title}',
        f"Duration: {stt['duration_s']}s | Transcribe time: {stt['elapsed_ms']}ms",
        '',
    ]
    for seg in stt.get('segments', []):
        m0, s0 = divmod(int(seg['start_s']), 60)
        m1, s1 = divmod(int(seg['end_s']), 60)
        lines.append(f"[{m0:02d}:{s0:02d} - {m1:02d}:{s1:02d}] {seg['text']}")
    dst.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def run_claude_in_dir(cwd: Path, prompt: str, timeout: int = 150) -> dict:
    cfg = json.loads(BENCH_CFG.read_text())
    env = dict(os.environ)
    env.update({
        'ANTHROPIC_BASE_URL': cfg['inferenceGatewayBaseUrl'],
        'ANTHROPIC_AUTH_TOKEN': cfg['inferenceGatewayApiKey'],
        'ANTHROPIC_MODEL': 'anthropic/claude-sonnet-5.5',
        'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
        'DISABLE_TELEMETRY': '1',
        'DISABLE_AUTOUPDATER': '1',
    })
    t0 = time.monotonic()
    p = subprocess.run(
        ['claude', '-p', prompt, '--output-format', 'json', '--permission-mode', 'bypassPermissions', '--no-chrome'],
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout,
    )
    dt = round(time.monotonic() - t0, 2)
    parsed = None
    try:
        parsed = json.loads(p.stdout)
    except Exception:
        pass
    return {
        'rc': p.returncode,
        'elapsed_s': dt,
        'num_turns': (parsed or {}).get('num_turns'),
        'result': ((parsed or {}).get('result') or p.stdout[:400])[:600],
        'stderr': p.stderr[:250],
    }


def main():
    edacc_data = json.loads((V2_ROOT / 'edacc_stt_comparison.json').read_text(encoding='utf-8'))
    winner_name = edacc_data['winner']
    model_key_map = {
        'parakeet-tdt-0.6b-v3': 'parakeet_v3',
        'whisper-large-v3-turbo': 'whisper_turbo',
        'whisper-large-v3': 'whisper_v3',
    }
    win_key = model_key_map[winner_name]
    print(f'Using EDACC winning STT model: {winner_name} ({win_key})', flush=True)

    results = {'stt_model_used': winner_name, 'stt_key': win_key, 'tracks': {}}

    for track_name, bucket in (('edacc_real', 'edacc_conversations'), ('pinecrest_meetings', 'pinecrest_meetings')):
        ws = V2_ROOT / f'ws_{track_name}'
        if ws.exists():
            shutil.rmtree(ws)
        for sub in ('transcripts', 'meetings', 'reports', '.claude/skills/clerk', '.claude/skills/historian'):
            (ws / sub).mkdir(parents=True, exist_ok=True)
        (ws / '.claude/skills/clerk/SKILL.md').write_text(RECONCILER_CLERK_SKILL, encoding='utf-8')
        (ws / '.claude/skills/historian/SKILL.md').write_text(THEMATIC_HISTORIAN_SKILL_V1, encoding='utf-8')

        print(f'\n================ TRACK: {track_name} (STT={winner_name}) ================', flush=True)
        track_res = {'meetings': [], 'historian_v1': None, 'historian_v2_budget': None}

        for item in edacc_data['stitched'][bucket]:
            mid = item['id']
            rec_files = []
            for role, rdata in item['recordings'].items():
                tr_rel = f'transcripts/{mid}_{role}.txt'
                write_transcript(ws / tr_rel, item['title'], item['date'], role, winner_name, rdata[win_key])
                rec_files.append(tr_rel)

            out_rel = f'meetings/{item["date"]}_{mid}_reconciled.md'
            r_c = run_claude_in_dir(
                ws,
                f"/clerk Reconcile all 3 participant recordings ({', '.join(rec_files)}) of the same meeting "
                f"({item['date']} - {item['title']}) and write the consensus note to {out_rel}.",
            )
            txt = (ws / out_rel).read_text(encoding='utf-8') if (ws / out_rel).exists() else ''
            has_sections = (
                '[CLERK-RECONCILER-V2]' in txt
                and '## 1. Agreed Across Accounts' in txt
                and '## 2. Needs Judge Check' in txt
            )
            track_res['meetings'].append({
                'id': mid, 'date': item['date'], 'title': item['title'],
                'transcript_files': rec_files,
                'reconciled_file': out_rel,
                'rc': r_c['rc'], 'elapsed_s': r_c['elapsed_s'], 'turns': r_c['num_turns'],
                'has_sections': has_sections,
                'has_masked_codes': 'NAME_00' in txt,
                'bytes': len(txt),
            })
            print(f"  [Reconciler Clerk] {mid}: rc={r_c['rc']} {r_c['elapsed_s']}s sections={has_sections} masked={('NAME_00' in txt)} bytes={len(txt)}", flush=True)

        # Historian v1 -> Thematic Report over meetings/*.md
        r_h1 = run_claude_in_dir(
            ws,
            "/historian Read all reconciled meeting files in meetings/ in chronological order and write the thematic briefing report to reports/latest_brief.md.",
        )
        b1_txt = (ws / 'reports/latest_brief.md').read_text(encoding='utf-8') if (ws / 'reports/latest_brief.md').exists() else ''
        track_res['historian_v1'] = {
            'rc': r_h1['rc'], 'elapsed_s': r_h1['elapsed_s'], 'turns': r_h1['num_turns'],
            'has_tag': '[HISTORIAN-BRIEF-V2]' in b1_txt,
            'has_masked_codes': 'NAME_00' in b1_txt,
            'bytes': len(b1_txt),
        }
        print(f"  [Thematic Historian v1] {track_name}: rc={r_h1['rc']} {r_h1['elapsed_s']}s tag={'[HISTORIAN-BRIEF-V2]' in b1_txt} bytes={len(b1_txt)}", flush=True)

        # Edit-and-Rerun proof on pinecrest_meetings: add Budget & Vendor Ledger heading and regenerate!
        if track_name == 'pinecrest_meetings':
            (ws / '.claude/skills/historian/SKILL.md').write_text(THEMATIC_HISTORIAN_SKILL_V2_BUDGET, encoding='utf-8')
            r_h2 = run_claude_in_dir(
                ws,
                "/historian Read all reconciled meeting files in meetings/ in chronological order and write the updated thematic briefing report (including the new Budget & Vendor Ledger heading) to reports/latest_brief_v2_budget.md.",
            )
            b2_txt = (ws / 'reports/latest_brief_v2_budget.md').read_text(encoding='utf-8') if (ws / 'reports/latest_brief_v2_budget.md').exists() else ''
            track_res['historian_v2_budget'] = {
                'rc': r_h2['rc'], 'elapsed_s': r_h2['elapsed_s'], 'turns': r_h2['num_turns'],
                'has_budget_heading': '## Budget & Vendor Ledger' in b2_txt,
                'bytes': len(b2_txt),
            }
            print(f"  [Thematic Historian v2+Budget] {track_name}: rc={r_h2['rc']} {r_h2['elapsed_s']}s budget_heading={'## Budget & Vendor Ledger' in b2_txt} bytes={len(b2_txt)}", flush=True)

        results['tracks'][track_name] = track_res

    (V2_ROOT / 'v2_flow_results.json').write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print('\nSaved', V2_ROOT / 'v2_flow_results.json')


if __name__ == '__main__':
    main()
