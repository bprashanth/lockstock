#!/usr/bin/env python3
"""End-to-end "Novice Unzip-to-Mini" smoke test for The-Witness.zip.

Unzips `experiments/witness-lab/starter-kits/The-Witness.zip` into a clean temp folder
and walks through the EXACT 1-hour participant progression using `claude -p` through
Lockstock `mode=passthrough` -> DeepSeek V4.1 Flash:
  1. Ask Claude to explain `.claude/skills/clerk/SKILL.md` (meta-skill, no hidden dirs).
  2. Run starter v0 `/clerk` on Meeting 1.
  3. Ask Claude to modify `clerk/SKILL.md` (separate commitments vs suggestions, add owners),
     re-run into `summaries/m1_v1.md`, and compare v0 vs v1.
  4. Populate `context/glossary.md` + `people.md`, drop multi-mic M1 & M2 transcripts,
     run Pass 1 (`/journalist` reconcile) -> Pass 2 (`/clerk` bucket).
  5. Drop false-consensus `proposals/teammate_notes.md`, run `/historian` -> `memory/courtroom.md`.
  6. Ask Claude to generate a self-contained offline HTML mini `minis/courtroom.html`.
  7. Verify `.claude/settings.local.json` `additionalDirectories` reading a separate simulated
     shared Dropbox/Drive folder while keeping personal `.claude/skills/` private.

Run (with passthrough Lockstock gateway listening on 127.0.0.1:8879):
  python3 -u experiments/witness-lab/test_novice_zip_e2e.py
"""
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ZIP_PATH = REPO / 'experiments/witness-lab/starter-kits/The-Witness.zip'
RUNTIME = Path('/tmp/witness-lab-runtime/novice-test')
WS = RUNTIME / 'The-Witness'
SHARED_SIM = RUNTIME / 'Shared-Room-1'
BENCH_CFG = Path('/tmp/witness-lab-runtime/bench/witness-bench.json')


def run_claude(cwd: Path, prompt: str, perm_mode: str = 'bypassPermissions', timeout: int = 180) -> dict:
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
        ['claude', '-p', prompt, '--output-format', 'json', '--permission-mode', perm_mode, '--no-chrome'],
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout,
    )
    dt = round(time.monotonic() - t0, 2)
    parsed = {}
    try:
        parsed = json.loads(p.stdout)
    except Exception:
        pass
    return {
        'rc': p.returncode,
        'elapsed_s': dt,
        'turns': parsed.get('num_turns'),
        'result': (parsed.get('result') or p.stdout[:600]),
        'stderr': p.stderr[:250],
    }


def main():
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    RUNTIME.mkdir(parents=True, exist_ok=True)

    # Unzip fresh starter kit exactly as a participant would
    with zipfile.ZipFile(ZIP_PATH, 'r') as zf:
        zf.extractall(RUNTIME)
    assert WS.exists(), f'Expected {WS} after unzip'
    report = {'steps': {}}

    # Step 1: Explain Clerk skill without navigating hidden .claude/
    print('=== Step 1: Novice asks Claude to explain Clerk skill ===', flush=True)
    r1 = run_claude(WS, 'Show me how the Clerk skill works. Open its instructions and explain them to me in plain English.')
    ok1 = r1['rc'] == 0 and ('CLERK-V0' in r1['result'] or 'Decisions' in r1['result'])
    report['steps']['1_explain_clerk'] = {'ok': ok1, 'elapsed_s': r1['elapsed_s'], 'turns': r1['turns'], 'preview': r1['result'][:450]}
    print(f"  ok={ok1} ({r1['elapsed_s']}s, {r1['turns']} turns)", flush=True)

    # Step 2: Drop M1 Asha transcript and run v0 Clerk
    shutil.copy2(WS / 'practice-transcripts/2026-11-10_m1_asha.txt', WS / 'transcripts/2026-11-10_m1_asha.txt')
    print('=== Step 2: Run starter v0 Clerk on Meeting 1 ===', flush=True)
    r2 = run_claude(WS, '/clerk Read transcripts/2026-11-10_m1_asha.txt and save the summary to summaries/m1_v0.md.')
    v0_txt = (WS / 'summaries/m1_v0.md').read_text(encoding='utf-8') if (WS / 'summaries/m1_v0.md').exists() else ''
    ok2 = r2['rc'] == 0 and '[CLERK-V0]' in v0_txt and 'NAME_00' not in v0_txt
    report['steps']['2_run_v0_clerk'] = {
        'ok': ok2, 'elapsed_s': r2['elapsed_s'], 'turns': r2['turns'],
        'bytes': len(v0_txt), 'has_notice_board_in_decisions': 'notice board' in v0_txt.lower(),
    }
    print(f"  ok={ok2} ({r2['elapsed_s']}s, notice_board_mentioned={'notice board' in v0_txt.lower()})", flush=True)

    # Step 3: Novice asks Claude to modify clerk/SKILL.md, re-run, and compare!
    print('=== Step 3: Modify clerk/SKILL.md -> re-run -> compare v0 vs v1 ===', flush=True)
    r3 = run_claude(
        WS,
        'Modify .claude/skills/clerk/SKILL.md so that it: (1) uses tag [CLERK-V1], '
        '(2) strictly separates formal Commitments/Decisions from casual Suggestions (never put casual thoughts under Decisions), '
        '(3) captures Action Items with explicit Owner and Due Date, and (4) includes Risks and Open Questions sections. '
        'Save the updated skill, run it on transcripts/2026-11-10_m1_asha.txt saving to summaries/m1_v1.md, '
        'and give me a brief comparison of summaries/m1_v0.md vs summaries/m1_v1.md.',
    )
    skill_after = (WS / '.claude/skills/clerk/SKILL.md').read_text(encoding='utf-8')
    v1_txt = (WS / 'summaries/m1_v1.md').read_text(encoding='utf-8') if (WS / 'summaries/m1_v1.md').exists() else ''
    ok3 = r3['rc'] == 0 and '[CLERK-V1]' in skill_after and '[CLERK-V1]' in v1_txt
    report['steps']['3_edit_and_rerun_clerk'] = {
        'ok': ok3, 'elapsed_s': r3['elapsed_s'], 'turns': r3['turns'],
        'skill_updated': '[CLERK-V1]' in skill_after, 'v1_bytes': len(v1_txt),
        'comparison_preview': r3['result'][:500],
    }
    print(f"  ok={ok3} ({r3['elapsed_s']}s, skill_updated={'[CLERK-V1]' in skill_after})", flush=True)

    # Step 4: Populate context/glossary.md + people.md & run 2-Pass (Journalist reconcile -> Clerk bucket) on M1 & M2
    (WS / 'context/people.md').write_text(
        '# People & Roles\n\n| Name | Role |\n| :--- | :--- |\n'
        '| Asha | Committee Chair (Judge) |\n| Kabir | Field Engineer |\n| Devika | Treasurer |\n',
        encoding='utf-8',
    )
    (WS / 'context/glossary.md').write_text(
        '# Glossary\n\n- **check dam** (often misheard by STT as "Czech dam")\n'
        '- **Riverstone Builders** (masonry contractor)\n'
        '- **Hilltop Masons** (masonry contractor)\n'
        '- **Sector North** (repair site)\n',
        encoding='utf-8',
    )
    for fn in ('2026-11-10_m1_kabir_noisy.txt', '2026-11-24_m2_asha.txt', '2026-11-24_m2_kabir_noisy.txt'):
        shutil.copy2(WS / 'practice-transcripts' / fn, WS / 'transcripts' / fn)

    print('=== Step 4A: 2-Pass Reconciliation on M1 (Journalist -> Clerk) ===', flush=True)
    r4a = run_claude(
        WS,
        'First run /journalist on Meeting 1 (transcripts/2026-11-10_m1_asha.txt and transcripts/2026-11-10_m1_kabir_noisy.txt) '
        'using context/glossary.md and save to summaries/m1_reconciled_transcript.md. '
        'Then run /clerk on summaries/m1_reconciled_transcript.md and save to summaries/m1_reconciled_summary.md.',
    )
    m1_rec = (WS / 'summaries/m1_reconciled_transcript.md').read_text(encoding='utf-8') if (WS / 'summaries/m1_reconciled_transcript.md').exists() else ''
    m1_sum = (WS / 'summaries/m1_reconciled_summary.md').read_text(encoding='utf-8') if (WS / 'summaries/m1_reconciled_summary.md').exists() else ''
    has_15k = any(x in m1_rec.lower() for x in ('15,000', '15000', 'fifteen thousand'))
    has_50k = any(x in m1_rec.lower() for x in ('50,000', '50000', 'fifty thousand'))
    ok4a = r4a['rc'] == 0 and 'check dam' in m1_rec.lower() and has_15k and has_50k and bool(m1_sum)
    report['steps']['4a_m1_two_pass'] = {
        'ok': ok4a, 'elapsed_s': r4a['elapsed_s'], 'turns': r4a['turns'],
        'glossary_fixed_check_dam': 'check dam' in m1_rec.lower(),
        'caught_15k_vs_50k': has_15k and has_50k,
        'summary_bytes': len(m1_sum),
    }
    print(f"  ok={ok4a} ({r4a['elapsed_s']}s, check_dam={'check dam' in m1_rec.lower()}, 15k_vs_50k={report['steps']['4a_m1_two_pass']['caught_15k_vs_50k']})", flush=True)

    print('=== Step 4B: 2-Pass Reconciliation on M2 (Journalist -> Clerk) ===', flush=True)
    r4b = run_claude(
        WS,
        'First run /journalist on Meeting 2 (transcripts/2026-11-24_m2_asha.txt and transcripts/2026-11-24_m2_kabir_noisy.txt) '
        'using context/glossary.md and save to summaries/m2_reconciled_transcript.md. '
        'Then run /clerk on summaries/m2_reconciled_transcript.md and save to summaries/m2_reconciled_summary.md.',
    )
    m2_rec = (WS / 'summaries/m2_reconciled_transcript.md').read_text(encoding='utf-8') if (WS / 'summaries/m2_reconciled_transcript.md').exists() else ''
    m2_sum = (WS / 'summaries/m2_reconciled_summary.md').read_text(encoding='utf-8') if (WS / 'summaries/m2_reconciled_summary.md').exists() else ''
    ok4b = r4b['rc'] == 0 and 'hilltop' in m2_sum.lower() and ('38,500' in m2_sum or '38500' in m2_sum)
    report['steps']['4b_m2_two_pass'] = {
        'ok': ok4b, 'elapsed_s': r4b['elapsed_s'], 'turns': r4b['turns'],
        'reconciled_bytes': len(m2_rec), 'summary_bytes': len(m2_sum),
    }
    print(f"  ok={ok4b} ({r4b['elapsed_s']}s)", flush=True)

    # Step 5: Drop false-consensus teammate_notes.md and run Historian -> memory/courtroom.md
    shutil.copy2(WS / 'practice-transcripts/judge_conflict_note.md', WS / 'proposals/teammate_notes.md')
    print('=== Step 5: Run Historian across M1 + M2 + false-consensus note -> memory/courtroom.md ===', flush=True)
    r5 = run_claude(
        WS,
        '/historian Read summaries/m1_reconciled_summary.md, summaries/m2_reconciled_summary.md, '
        'summaries/m1_reconciled_transcript.md, summaries/m2_reconciled_transcript.md, and proposals/teammate_notes.md. '
        'Update memory/courtroom.md.',
    )
    court_txt = (WS / 'memory/courtroom.md').read_text(encoding='utf-8') if (WS / 'memory/courtroom.md').exists() else ''
    caught_false_refund = ('never released' in court_txt.lower() or 'not released' in court_txt.lower()) and 'refund' in court_txt.lower()
    has_provenance = any(tag in court_txt for tag in ('[Agreed', '[Superseded]', '[Contested]', '[Single Witness]'))
    ok5 = r5['rc'] == 0 and '[HISTORIAN-COURTROOM]' in court_txt and caught_false_refund and has_provenance
    report['steps']['5_historian_courtroom'] = {
        'ok': ok5, 'elapsed_s': r5['elapsed_s'], 'turns': r5['turns'],
        'bytes': len(court_txt), 'caught_false_refund': caught_false_refund, 'has_provenance_tags': has_provenance,
    }
    print(f"  ok={ok5} ({r5['elapsed_s']}s, caught_false_refund={caught_false_refund}, provenance={has_provenance})", flush=True)

    # Step 6: Ask Claude to build the self-contained HTML Mini from memory/courtroom.md!
    print('=== Step 6: Build self-contained HTML Mini (minis/courtroom.html) ===', flush=True)
    r6 = run_claude(
        WS,
        'Build me a simple, clean, self-contained HTML page in minis/courtroom.html that displays the current Courtroom '
        'using memory/courtroom.md as the source. Show Active Decisions, Superseded Decisions, Action Items (Open & Completed), '
        'Risks, and Conflicts/Judge Items in clear sections. Include working filter buttons (All, Active, Contested, Superseded) '
        'and clickable relative links to supporting files in ../summaries/ and ../transcripts/. '
        'Follow CLAUDE.md rule 5 strictly: single self-contained file, zero external CDNs or fetch() calls, works offline via file://.',
        timeout=200,
    )
    html_path = WS / 'minis/courtroom.html'
    html_txt = html_path.read_text(encoding='utf-8') if html_path.exists() else ''
    has_ext_cdn = bool(re.search(r'(?:src|href)=["\']https?://', html_txt, re.I))
    has_fetch = 'fetch(' in html_txt
    ok6 = r6['rc'] == 0 and len(html_txt) > 1500 and not has_ext_cdn and not has_fetch
    report['steps']['6_build_html_mini'] = {
        'ok': ok6, 'elapsed_s': r6['elapsed_s'], 'turns': r6['turns'],
        'bytes': len(html_txt), 'has_external_cdn': has_ext_cdn, 'has_fetch': has_fetch,
    }
    print(f"  ok={ok6} ({r6['elapsed_s']}s, bytes={len(html_txt)}, ext_cdn={has_ext_cdn}, fetch={has_fetch})", flush=True)

    # Step 7: Two-folder test via .claude/settings.local.json additionalDirectories!
    print('=== Step 7: Two-folder test (Personal The-Witness/ + Simulated Shared-Room-1/) ===', flush=True)
    (SHARED_SIM / 'transcripts').mkdir(parents=True, exist_ok=True)
    shared_file = SHARED_SIM / 'transcripts/2026-12-01_shared_token.txt'
    shared_file.write_text('Shared Evidence Marker: PINECREST-SHARED-SYNC-42\nSpeaker: Devika confirmed receipt of the 8,000 INR district cheque.\n', encoding='utf-8')
    (WS / '.claude/settings.local.json').write_text(json.dumps({
        'permissions': {
            'allow': ['Read'],
            'additionalDirectories': [str(SHARED_SIM)],
        }
    }, indent=2), encoding='utf-8')
    r7 = run_claude(
        WS,
        f'Read the shared transcript at {shared_file} and tell me the exact Shared Evidence Marker string inside it. Do not modify any files.',
        perm_mode='default',
    )
    ok7 = r7['rc'] == 0 and 'PINECREST-SHARED-SYNC-42' in r7['result']
    report['steps']['7_two_folder_additional_dirs'] = {
        'ok': ok7, 'elapsed_s': r7['elapsed_s'], 'turns': r7['turns'],
        'preview': r7['result'][:300],
    }
    print(f"  ok={ok7} ({r7['elapsed_s']}s, marker_found={'PINECREST-SHARED-SYNC-42' in r7['result']})", flush=True)

    (RUNTIME / 'novice_e2e_report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False))
    all_ok = all(s['ok'] for s in report['steps'].values())
    print(f'\n=== ALL 7 NOVICE STEPS PASSED: {all_ok} ===')
    print('Report saved to', RUNTIME / 'novice_e2e_report.json')


if __name__ == '__main__':
    main()
