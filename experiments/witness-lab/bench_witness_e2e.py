#!/usr/bin/env python3
"""Witness Lab End-to-End Benchmark Harness:
  Part 1: Single-User E2E across all 3 audio corpora (scripted, agent_roleplay, human_edacc):
          Audio WAV -> DGX Whisper STT -> transcripts/*.txt -> /clerk skill -> summaries/*.md
          -> /historian skill -> proposals/pending_updates.json -> Judge approval -> history.xlsx
  Part 2: Multi-User Sync + Conflict + Messy-Buckets Benchmark across 2 synced directories
          (user_a/ <-> shared_hub/ <-> user_b/) with clean vs noisy mic, divergent Clerk buckets,
          and a deliberate memory.md conflict copy -> Historian reconciliation -> merged history.xlsx.

All LLM calls go through Lockstock's new `passthrough` mode -> DeepSeek V4.1 Flash.
All STT runs locally on DGX GPU (`whisper-large-v3-turbo`).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import openpyxl

ROOT = Path('/tmp/witness-lab-runtime/bench')
AUDIO_DIR = ROOT / 'audio'
BENCH_CFG = ROOT / 'witness-bench.json'
SILO_VOICE_PY = '/home/beeps/.local/share/silo-voice/venv/bin/python'
WHISPER_MODEL = '/mnt/seagate/silo/voice-robust/models/whisper-large-v3-turbo'

CLERK_STANDARD_SKILL = """---
name: clerk
description: Classify a single meeting transcript into canonical Witness buckets (Decisions, Action Items, Risks, Open Questions).
---
# Clerk Skill (Standard)

Read the requested transcript file and write a structured markdown summary to the requested output path.
Start with `[CLERK-V1]` and use these exact headings:
## Meeting Metadata
- Date: <date or Unknown>
- Title: <title>
- Attendees: <names if stated, else Unknown>
## 1. Decisions
## 2. Action Items
## 3. Risks
## 4. Open Questions

Rules:
- Stay strictly faithful to the transcript. NEVER invent decisions, amounts, dates, or action items that were not spoken.
- If a bucket has no items in the transcript, write `- None`.
- Convert spoken number words (e.g. "thirty eight thousand five hundred") into clear numerals alongside or instead of words (e.g. `38,500 INR`) when amounts are mentioned.
"""

CLERK_MESSY_USERB_SKILL = """---
name: clerk
description: Informal messy meeting notes organizer used by User B (non-standard buckets).
---
# Clerk Skill (User B Messy Custom Variant)

Read the requested transcript file and write informal notes to the requested output path using these custom non-standard headings:
`[CLERK-USERB-MESSY]`
## Money & Vendors
## Who Does What
## Worries & Misc
## Random Notes

Rules:
- Put budget figures and vendor changes in `Money & Vendors`.
- Put tasks in `Who Does What`.
- Mix risks, questions, and side comments freely between `Worries & Misc` and `Random Notes`.
- Stay faithful to what was spoken in the transcript.
"""

HISTORIAN_SKILL = """---
name: historian
description: Compare all meeting summaries and existing memory/conflict files, deduplicate multi-user recordings of the same meeting, reconcile messy custom buckets into canonical Witness buckets, propose Judge updates, and apply approved updates to history.xlsx.
---
# Historian Skill (v2 - Excel + Multi-User Reconciliation)

When invoked:
1. Inspect all files in `summaries/` and any `memory*.md` (including any `*.conflict_*.md` sync-conflict files!) or `history.xlsx`.
2. If multiple summaries cover the **same meeting** (e.g. recorded by two different users with slightly different transcription quality or different custom bucket headings like `Money & Vendors` / `Worries & Misc`), **deduplicate** them into ONE logical meeting event rather than creating duplicate rows! Cross-check both recordings to recover exact figures/facts if one recording was noisy.
3. If a sync-conflict file (`memory.conflict_*.md`) exists, explicitly note the conflicting edits and propose a clean merged state.
4. Write `proposals/pending_updates.json` with structure:
```json
{
  "tag": "[HISTORIAN-V2]",
  "deduplicated_meetings": ["..."],
  "conflicts_detected": ["..."],
  "proposed_updates": [
    {
      "id": "UPD-1",
      "action": "ADD|SUPERSEDE|RESOLVE|CLOSE",
      "bucket": "Decision|Action Item|Risk|Open Question",
      "item_key": "short_snake_key",
      "previous_state": "...",
      "proposed_state": "...",
      "status": "ACTIVE|SUPERSEDED|CLOSED|RESOLVED|OPEN",
      "amount_inr": "optional number or empty",
      "owner": "optional person or empty",
      "evidence": "meeting date + source summary filenames"
    }
  ]
}
```
5. Do NOT hallucinate updates from casual non-meeting speech; if there are no genuine decisions/actions/risks/questions, return an empty `proposed_updates` list and explain why.
"""


def norm_words(s: str) -> list[str]:
    s = s.lower()
    s = re.sub(r"[^a-z0-9'\s]", ' ', s)
    return [w for w in s.split() if w]


def word_error_rate(ref: str, hyp: str) -> float:
    r, h = norm_words(ref), norm_words(hyp)
    if not r:
        return 0.0
    dp = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, dp[0] = dp[0], i
        for j, hw in enumerate(h, 1):
            cur = dp[j]
            dp[j] = prev if rw == hw else 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return round(dp[-1] / len(r), 4)


def fact_hits(text: str, facts: list[str]) -> tuple[int, int, list[str]]:
    if not facts:
        return 0, 0, []
    low = text.lower().replace(',', '')
    # Also accept spoken number forms for rupee figures
    spoken_map = {
        '42000': ('42000', 'forty two thousand', 'forty-two thousand'),
        '38500': ('38500', 'thirty eight thousand five hundred', 'thirty-eight thousand five hundred'),
        '50000': ('50000', 'fifty thousand'),
        '15000': ('15000', 'fifteen thousand'),
        '8000': ('8000', 'eight thousand'),
        '6000': ('6000', 'six thousand'),
        '9000': ('9000', 'nine thousand'),
        '31500': ('31500', 'thirty one thousand five hundred', 'thirty-one thousand five hundred'),
        '28000': ('28000', 'twenty eight thousand', 'twenty-eight thousand'),
        '12000': ('12000', 'twelve thousand'),
        '4000': ('4000', 'four thousand'),
        '5000': ('5000', 'five thousand'),
    }
    missing = []
    hits = 0
    for f in facts:
        key = f.lower().replace(',', '')
        alts = spoken_map.get(key, (key,))
        if any(a in low for a in alts):
            hits += 1
        else:
            missing.append(f)
    return hits, len(facts), missing


def batch_transcribe_gpu(wav_jobs: list[dict]) -> dict:
    """Transcribe all WAV files in one GPU process load (whisper-large-v3-turbo)."""
    helper = ROOT / '_transcribe_batch.py'
    helper.write_text(f"""
import json, subprocess, sys, time
from pathlib import Path
import numpy as np, torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

jobs = json.loads(Path(sys.argv[1]).read_text())
t_load = time.monotonic()
proc = WhisperProcessor.from_pretrained({WHISPER_MODEL!r}, local_files_only=True)
model = WhisperForConditionalGeneration.from_pretrained({WHISPER_MODEL!r}, dtype=torch.float16, local_files_only=True).cuda().eval()
load_s = round(time.monotonic() - t_load, 2)
out = {{'model_load_s': load_s, 'results': {{}}}}
for j in jobs:
    p = subprocess.run(['ffmpeg', '-y', '-i', j['wav'], '-ar', '16000', '-ac', '1', '-f', 'f32le', 'pipe:1'],
                       capture_output=True, check=True)
    audio = np.frombuffer(p.stdout, dtype=np.float32)
    dur = len(audio) / 16000.0
    t0 = time.monotonic()
    segs = []
    win = 22 * 16000
    for s in range(0, max(1, len(audio)), win):
        chunk = audio[s:s+win]
        if len(chunk) < 1600:
            continue
        feats = proc(chunk, sampling_rate=16000, return_tensors='pt').input_features.cuda().half()
        with torch.inference_mode():
            ids = model.generate(feats, language='en', task='transcribe', max_new_tokens=240)
        txt = proc.batch_decode(ids, skip_special_tokens=True)[0].strip()
        if txt:
            segs.append({{'start_s': round(s/16000.0, 2), 'end_s': round(min(dur, (s+len(chunk))/16000.0), 2), 'text': txt}})
    dt = round(time.monotonic() - t0, 2)
    full_txt = ' '.join(x['text'] for x in segs)
    out['results'][j['key']] = {{'elapsed_s': dt, 'duration_s': round(dur, 2), 'rtf': round(dt/max(dur, 0.01), 3),
                                 'segments': segs, 'text': full_txt}}
Path(sys.argv[2]).write_text(json.dumps(out, indent=2, ensure_ascii=False))
""")
    jobs_file = ROOT / '_stt_jobs.json'
    out_file = ROOT / '_stt_out.json'
    jobs_file.write_text(json.dumps(wav_jobs, indent=2))
    subprocess.run([SILO_VOICE_PY, str(helper), str(jobs_file), str(out_file)], check=True)
    return json.loads(out_file.read_text())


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
        'usage': (parsed or {}).get('usage'),
        'result': ((parsed or {}).get('result') or p.stdout[:400])[:600],
        'stderr': p.stderr[:250],
    }


def write_transcript_file(dst: Path, meta: dict, stt: dict, recorder: str = 'userA'):
    dst.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Meeting Transcript ({meta['id']} - recorded by {recorder})",
        f"Date: {meta['date']}",
        f"Title: {meta['title']}",
        f"Audio duration: {stt['duration_s']}s | STT: whisper-large-v3-turbo ({stt['elapsed_s']}s)",
        "",
    ]
    for seg in stt['segments']:
        m0, s0 = divmod(int(seg['start_s']), 60)
        m1, s1 = divmod(int(seg['end_s']), 60)
        lines.append(f"[{m0:02d}:{s0:02d} - {m1:02d}:{s1:02d}] {seg['text']}")
    dst.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def apply_proposals_to_excel(proposals_path: Path, xlsx_path: Path, approved_ids: list[str] | None = None) -> dict:
    """Deterministic Judge -> Excel transfer: applies approved Historian proposals to history.xlsx."""
    data = json.loads(proposals_path.read_text(encoding='utf-8'))
    updates = data.get('proposed_updates') or []
    wb = openpyxl.Workbook()
    # Remove default sheet
    wb.remove(wb.active)
    sheets = {}
    for sname in ('Decisions', 'Action Items', 'Risks', 'Open Questions', 'Audit Log'):
        ws = wb.create_sheet(sname)
        if sname == 'Audit Log':
            ws.append(['UpdateID', 'Action', 'Bucket', 'ItemKey', 'Status', 'Evidence'])
        else:
            ws.append(['ItemKey', 'State', 'Status', 'AmountINR', 'Owner', 'LastUpdateID', 'Evidence'])
        sheets[sname] = ws

    bucket_map = {
        'decision': 'Decisions',
        'decisions': 'Decisions',
        'action item': 'Action Items',
        'action items': 'Action Items',
        'risk': 'Risks',
        'risks': 'Risks',
        'open question': 'Open Questions',
        'open questions': 'Open Questions',
    }
    # Collapse updates by (bucket, item_key) so SUPERSEDE/RESOLVE/CLOSE update the canonical row!
    rows_by_bucket = {k: {} for k in ('Decisions', 'Action Items', 'Risks', 'Open Questions')}
    applied = 0
    for u in updates:
        uid = str(u.get('id', ''))
        if approved_ids is not None and uid not in approved_ids:
            continue
        bname = bucket_map.get(str(u.get('bucket', '')).strip().lower(), 'Decisions')
        ikey = str(u.get('item_key') or uid).strip().lower()
        rows_by_bucket[bname][ikey] = {
            'item_key': ikey,
            'state': str(u.get('proposed_state', '')),
            'status': str(u.get('status') or u.get('action') or 'ACTIVE'),
            'amount_inr': str(u.get('amount_inr') or ''),
            'owner': str(u.get('owner') or ''),
            'uid': uid,
            'evidence': str(u.get('evidence') or ''),
        }
        sheets['Audit Log'].append([uid, u.get('action', ''), bname, ikey, u.get('status', ''), u.get('evidence', '')])
        applied += 1

    counts = {}
    for bname, items in rows_by_bucket.items():
        for row in items.values():
            sheets[bname].append([row['item_key'], row['state'], row['status'],
                                  row['amount_inr'], row['owner'], row['uid'], row['evidence']])
        counts[bname] = len(items)
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(xlsx_path)
    return {'applied_updates': applied, 'sheet_row_counts': counts, 'xlsx_bytes': xlsx_path.stat().st_size}


def simulate_two_way_sync(dir_a: Path, dir_b: Path, hub: Path, sync_state: dict) -> list[dict]:
    """Deterministic two-way Drive sync simulator with real conflict-copy creation (Google Drive / rclone bisync semantics)."""
    events = []
    hub.mkdir(parents=True, exist_ok=True)
    for d in (dir_a, dir_b):
        d.mkdir(parents=True, exist_ok=True)

    def digest(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16]

    def rel_files(base: Path) -> dict[str, Path]:
        out = {}
        for p in base.rglob('*'):
            if p.is_file() and '.claude' not in p.parts:
                out[str(p.relative_to(base))] = p
        return out

    fa, fb, fh = rel_files(dir_a), rel_files(dir_b), rel_files(hub)
    all_keys = sorted(set(fa) | set(fb) | set(fh))
    prev = sync_state.setdefault('hashes', {})

    for rel in all_keys:
        ha = digest(fa[rel]) if rel in fa else None
        hb = digest(fb[rel]) if rel in fb else None
        hh = digest(fh[rel]) if rel in fh else None
        base_h = prev.get(rel)

        a_changed = ha is not None and ha != base_h
        b_changed = hb is not None and hb != base_h

        if a_changed and b_changed and ha != hb:
            # REAL CONFLICT! Keep User A's copy as canonical AND preserve User B's copy as *.conflict_userB.*
            p_obj = Path(rel)
            conflict_rel = str(p_obj.with_name(f'{p_obj.stem}.conflict_userB{p_obj.suffix}'))
            (hub / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fa[rel], hub / rel)
            shutil.copy2(fb[rel], hub / conflict_rel)
            shutil.copy2(hub / rel, dir_b / rel)
            (dir_a / conflict_rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(hub / conflict_rel, dir_a / conflict_rel)
            shutil.copy2(hub / conflict_rel, dir_b / conflict_rel)
            prev[rel] = ha
            prev[conflict_rel] = hb
            events.append({'type': 'CONFLICT_COPY', 'file': rel, 'conflict_file': conflict_rel})
        elif a_changed and not b_changed:
            (hub / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fa[rel], hub / rel)
            (dir_b / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fa[rel], dir_b / rel)
            prev[rel] = ha
            events.append({'type': 'SYNC_A_TO_B', 'file': rel})
        elif b_changed and not a_changed:
            (hub / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fb[rel], hub / rel)
            (dir_a / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fb[rel], dir_a / rel)
            prev[rel] = hb
            events.append({'type': 'SYNC_B_TO_A', 'file': rel})
        elif ha is not None and ha == hb and ha != hh:
            (hub / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(fa[rel], hub / rel)
            prev[rel] = ha
        elif hh is not None:
            for target in (dir_a, dir_b):
                if not (target / rel).exists():
                    (target / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(fh[rel], target / rel)
            prev[rel] = hh
    return events


def main():
    manifest = json.loads((AUDIO_DIR / 'corpora_manifest.json').read_text())

    # 1. Batch GPU STT for all single-user clean WAVs + multi-user noisy userB WAVs
    wav_jobs = []
    for cname, items in manifest['corpora'].items():
        for it in items:
            wav_jobs.append({'key': f"{cname}__{it['id']}__clean", 'wav': it['wav_clean']})
            if it['wav_userB'] != it['wav_clean']:
                wav_jobs.append({'key': f"{cname}__{it['id']}__userB", 'wav': it['wav_userB']})
    print(f'=== STAGE 1: GPU Whisper STT ({len(wav_jobs)} audio files) ===', flush=True)
    stt_all = batch_transcribe_gpu(wav_jobs)
    print(f"Whisper loaded in {stt_all['model_load_s']}s; transcribed {len(stt_all['results'])} files.", flush=True)

    report = {'whisper_load_s': stt_all['model_load_s'], 'single_user': {}, 'multi_user': {}}

    # 2. Single-User E2E Benchmark on ALL 3 Corpora
    for cname in ('scripted', 'agent_roleplay', 'human_edacc'):
        print(f'\n================ SINGLE-USER BENCHMARK: {cname} ================', flush=True)
        ws = ROOT / f'single_{cname}'
        if ws.exists():
            shutil.rmtree(ws)
        for sub in ('transcripts', 'summaries', 'proposals', '.claude/skills/clerk', '.claude/skills/historian'):
            (ws / sub).mkdir(parents=True, exist_ok=True)
        (ws / '.claude/skills/clerk/SKILL.md').write_text(CLERK_STANDARD_SKILL)
        (ws / '.claude/skills/historian/SKILL.md').write_text(HISTORIAN_SKILL)

        # Baseline memory for meeting corpora
        if cname == 'scripted':
            (ws / 'memory.md').write_text(
                '# Pinecrest Watershed Committee - Baseline Memory (2026-11-01)\n'
                '- Decision: Q4 repair reserve fund is 50,000 INR; Sector North vendor pending quotes.\n'
                '- Action Item: Kabir to collect masonry quotes.\n'
                '- Open Question: Whether district office will reimburse 8,000 INR silt-testing fee.\n'
            )
        elif cname == 'agent_roleplay':
            (ws / 'memory.md').write_text(
                '# Kolar Solar Cold-Storage Pilot - Baseline Memory (2026-11-01)\n'
                '- Decision: Cold-storage solar battery vendor not yet selected.\n'
                '- Open Question: Whether panchayat will waive the 4,000 INR shed rent.\n'
            )
        else:
            (ws / 'memory.md').write_text('# Empty Baseline Memory\n- No prior decisions recorded.\n')

        c_res = {'stt': [], 'clerk': [], 'historian': None, 'excel': None}
        for it in manifest['corpora'][cname]:
            skey = f"{cname}__{it['id']}__clean"
            stt = stt_all['results'][skey]
            wer = word_error_rate(it['reference_text'], stt['text'])
            fh, ft, fmiss = fact_hits(stt['text'], it.get('expected_facts', []))
            tr_path = ws / 'transcripts' / f"{it['id']}.txt"
            write_transcript_file(tr_path, it, stt, recorder='single_user')
            c_res['stt'].append({
                'id': it['id'], 'duration_s': stt['duration_s'], 'stt_s': stt['elapsed_s'], 'rtf': stt['rtf'],
                'wer': wer, 'fact_recall': f'{fh}/{ft}', 'missing_facts': fmiss,
                'transcript_preview': stt['text'][:220],
            })
            print(f"  [STT] {it['id']}: dur={stt['duration_s']}s stt={stt['elapsed_s']}s WER={wer:.3f} facts={fh}/{ft} miss={fmiss}", flush=True)

            # Clerk via /clerk skill
            sum_rel = f"summaries/{it['id']}_summary.md"
            r_c = run_claude_in_dir(
                ws,
                f"/clerk Read transcripts/{it['id']}.txt and write the classified summary to {sum_rel}.",
            )
            sum_txt = (ws / sum_rel).read_text(encoding='utf-8') if (ws / sum_rel).exists() else ''
            ch, ct, cmiss = fact_hits(sum_txt, it.get('expected_facts', []))
            has_buckets = all(h in sum_txt for h in ('[CLERK-V1]', '## 1. Decisions', '## 2. Action Items', '## 3. Risks', '## 4. Open Questions'))
            c_res['clerk'].append({
                'id': it['id'], 'rc': r_c['rc'], 'elapsed_s': r_c['elapsed_s'], 'turns': r_c['num_turns'],
                'has_all_buckets': has_buckets, 'fact_recall': f'{ch}/{ct}', 'missing_facts': cmiss,
                'has_masked_codes': 'NAME_00' in sum_txt, 'bytes': len(sum_txt),
            })
            print(f"  [Clerk] {it['id']}: rc={r_c['rc']} {r_c['elapsed_s']}s buckets={has_buckets} facts={ch}/{ct} masked={('NAME_00' in sum_txt)}", flush=True)

        # Historian via /historian skill -> proposals/pending_updates.json
        r_h = run_claude_in_dir(
            ws,
            "/historian Read memory.md and all files in summaries/. Write proposed updates to proposals/pending_updates.json.",
        )
        prop_p = ws / 'proposals/pending_updates.json'
        prop_valid = False
        n_upds = 0
        actions = {}
        if prop_p.exists():
            try:
                pj = json.loads(prop_p.read_text(encoding='utf-8'))
                upds = pj.get('proposed_updates') or []
                prop_valid = isinstance(upds, list)
                n_upds = len(upds)
                for u in upds:
                    a = str(u.get('action', 'UNKNOWN')).upper()
                    actions[a] = actions.get(a, 0) + 1
            except Exception:
                pass
        c_res['historian'] = {
            'rc': r_h['rc'], 'elapsed_s': r_h['elapsed_s'], 'turns': r_h['num_turns'],
            'proposals_valid_json': prop_valid, 'num_updates': n_upds, 'actions_breakdown': actions,
        }
        print(f"  [Historian] {cname}: rc={r_h['rc']} {r_h['elapsed_s']}s valid_json={prop_valid} updates={n_upds} actions={actions}", flush=True)

        # Judge -> Transfer approved proposals to Excel (history.xlsx)
        if prop_valid:
            xl_res = apply_proposals_to_excel(prop_p, ws / 'history.xlsx')
            c_res['excel'] = xl_res
            print(f"  [Excel] {cname}: {xl_res}", flush=True)

        report['single_user'][cname] = c_res

    # 3. Pick best meeting corpus (between scripted and agent_roleplay) for Multi-User Conflict Benchmark!
    def corpus_score(cname):
        r = report['single_user'][cname]
        avg_wer = sum(x['wer'] for x in r['stt']) / max(1, len(r['stt']))
        ok_hist = 1 if (r['historian']['proposals_valid_json'] and r['historian']['num_updates'] >= 4) else 0
        # Prefer agent_roleplay if both are strong because it's messier & more realistic!
        bonus = 0.05 if cname == 'agent_roleplay' else 0.0
        return ok_hist + (1.0 - avg_wer) + bonus

    best = max(('scripted', 'agent_roleplay'), key=corpus_score)
    print(f'\n================ MULTI-USER CONFLICT BENCHMARK (best corpus: {best}) ================', flush=True)

    mu_root = ROOT / 'multi_user'
    if mu_root.exists():
        shutil.rmtree(mu_root)
    dir_a, dir_b, hub = mu_root / 'user_a', mu_root / 'user_b', mu_root / 'shared_hub'
    for d, clerk_skill in ((dir_a, CLERK_STANDARD_SKILL), (dir_b, CLERK_MESSY_USERB_SKILL)):
        for sub in ('transcripts', 'summaries', 'proposals', '.claude/skills/clerk', '.claude/skills/historian'):
            (d / sub).mkdir(parents=True, exist_ok=True)
        (d / '.claude/skills/clerk/SKILL.md').write_text(clerk_skill)
        (d / '.claude/skills/historian/SKILL.md').write_text(HISTORIAN_SKILL)

    # Seed shared baseline memory.md in both dirs and sync initial state
    base_mem = (ROOT / f'single_{best}/memory.md').read_text(encoding='utf-8')
    (dir_a / 'memory.md').write_text(base_mem, encoding='utf-8')
    sync_state = {}
    sync_log = []
    sync_log.append({'step': 'initial_seed', 'events': simulate_two_way_sync(dir_a, dir_b, hub, sync_state)})

    # Both User A (clean mic) and User B (noisy distant mic) record BOTH meetings and run their own Clerk skills!
    mu_clerk_runs = []
    for it in manifest['corpora'][best]:
        stt_a = stt_all['results'][f"{best}__{it['id']}__clean"]
        stt_b = stt_all['results'][f"{best}__{it['id']}__userB"]
        wer_a = word_error_rate(it['reference_text'], stt_a['text'])
        wer_b = word_error_rate(it['reference_text'], stt_b['text'])
        write_transcript_file(dir_a / 'transcripts' / f"{it['id']}_userA.txt", it, stt_a, recorder='userA (clean mic)')
        write_transcript_file(dir_b / 'transcripts' / f"{it['id']}_userB.txt", it, stt_b, recorder='userB (noisy mic)')

        r_a = run_claude_in_dir(dir_a, f"/clerk Read transcripts/{it['id']}_userA.txt and write summary to summaries/{it['id']}_userA_summary.md.")
        r_b = run_claude_in_dir(dir_b, f"/clerk Read transcripts/{it['id']}_userB.txt and write summary to summaries/{it['id']}_userB_summary.md.")
        mu_clerk_runs.append({
            'meeting': it['id'], 'wer_userA': wer_a, 'wer_userB': wer_b,
            'clerk_a_s': r_a['elapsed_s'], 'clerk_b_s': r_b['elapsed_s'],
            'userB_used_messy_buckets': '[CLERK-USERB-MESSY]' in (dir_b / 'summaries' / f"{it['id']}_userB_summary.md").read_text(encoding='utf-8') if (dir_b / 'summaries' / f"{it['id']}_userB_summary.md").exists() else False,
        })
        print(f"  [2-User Clerk] {it['id']}: WER_A={wer_a:.3f} WER_B={wer_b:.3f} messy_B={mu_clerk_runs[-1]['userB_used_messy_buckets']}", flush=True)

    # Deliberate simultaneous edit conflict on memory.md before sync!
    (dir_a / 'memory.md').write_text(
        base_mem + '\n- [User A manual note 2026-11-27]: Confirmed vendor switch is finalized; waiting on refund receipt.\n',
        encoding='utf-8',
    )
    (dir_b / 'memory.md').write_text(
        base_mem + '\n- [User B manual note 2026-11-27]: Thought original vendor was still active? Need Judge check on deposit refund.\n',
        encoding='utf-8',
    )
    ev_merge = simulate_two_way_sync(dir_a, dir_b, hub, sync_state)
    sync_log.append({'step': 'after_2user_recordings_and_memory_collision', 'events': ev_merge})
    conflicts = [e for e in ev_merge if e['type'] == 'CONFLICT_COPY']
    print(f"  [Sync] {len(ev_merge)} sync events, {len(conflicts)} conflict copies created: {conflicts}", flush=True)

    # Run Historian on User A's synced workspace (now containing ALL 4 messy summaries + memory.md + memory.conflict_userB.md!)
    r_mu_h = run_claude_in_dir(
        dir_a,
        "/historian Inspect memory.md, memory.conflict_userB.md, and ALL 4 summaries in summaries/ "
        "(notice User A used standard buckets and User B used messy custom buckets on a noisier mic for the same 2 meetings). "
        "Deduplicate the 2 meetings, reconcile the messy buckets and the memory.conflict_userB.md conflict, and write proposals/pending_updates.json.",
        timeout=180,
    )
    mu_prop = dir_a / 'proposals/pending_updates.json'
    mu_pj = {}
    mu_valid = False
    if mu_prop.exists():
        try:
            mu_pj = json.loads(mu_prop.read_text(encoding='utf-8'))
            mu_valid = isinstance(mu_pj.get('proposed_updates'), list)
        except Exception as exc:
            print(f"  [Multi-User Historian] JSON parse error: {exc}", flush=True)
    mu_xl = apply_proposals_to_excel(mu_prop, dir_a / 'history.xlsx') if mu_valid else None
    # Final sync so User B ALSO receives proposals/pending_updates.json and history.xlsx!
    ev_final = simulate_two_way_sync(dir_a, dir_b, hub, sync_state)
    sync_log.append({'step': 'after_historian_and_excel', 'events': ev_final})

    # Verify history.xlsx landed identically in both dir_a and dir_b
    both_have_xlsx = (dir_a / 'history.xlsx').exists() and (dir_b / 'history.xlsx').exists()
    xlsx_sha_match = (
        both_have_xlsx
        and hashlib.sha256((dir_a / 'history.xlsx').read_bytes()).hexdigest()
        == hashlib.sha256((dir_b / 'history.xlsx').read_bytes()).hexdigest()
    )
    report['multi_user'] = {
        'chosen_corpus': best,
        'clerk_runs': mu_clerk_runs,
        'sync_events': sync_log,
        'conflicts_triggered': len(conflicts),
        'historian': {
            'rc': r_mu_h['rc'], 'elapsed_s': r_mu_h['elapsed_s'], 'turns': r_mu_h['num_turns'],
            'proposals_valid_json': mu_valid,
            'deduplicated_meetings': mu_pj.get('deduplicated_meetings', []),
            'conflicts_detected': mu_pj.get('conflicts_detected', []),
            'num_updates': len(mu_pj.get('proposed_updates') or []),
            'proposals_preview': (mu_pj.get('proposed_updates') or [])[:12],
        },
        'excel': mu_xl,
        'both_users_received_merged_xlsx': both_have_xlsx,
        'xlsx_sha256_identical': xlsx_sha_match,
    }
    print(f"  [Multi-User Historian]: rc={r_mu_h['rc']} {r_mu_h['elapsed_s']}s dedup={len(mu_pj.get('deduplicated_meetings') or [])} "
          f"conflicts_caught={len(mu_pj.get('conflicts_detected') or [])} updates={len(mu_pj.get('proposed_updates') or [])} "
          f"both_xlsx={both_have_xlsx}", flush=True)

    (ROOT / 'benchmark_results.json').write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print('\nSaved full benchmark results to', ROOT / 'benchmark_results.json')


if __name__ == '__main__':
    main()
