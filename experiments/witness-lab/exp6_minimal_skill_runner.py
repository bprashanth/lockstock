#!/usr/bin/env python3
"""Experiment 6: Minimal deterministic skill runner WITHOUT Claude Code or any agent harness.

NOTE: This is a minimal SKILL.md interpreter (frontmatter + markdown instructions + explicit file inputs +
single/deterministic LLM call + schema validation + authorized file write), NOT full Agent Skills compatibility
(no dynamic tool loops, no sub-scripts, no arbitrary shell/code execution, no multi-step autonomous exploration).

Compares directly against Experiment 5 on the identical Clerk (Transcript 1 & 2) and Historian tasks.
"""
import json
import re
import shutil
import time
import urllib.request
from pathlib import Path

ROOT = Path('/tmp/witness-lab-runtime')
WS = ROOT / 'exp6-workspace'
IO_KEY = json.loads((ROOT / 'io-witness_exp.json').read_text())['inferenceGatewayApiKey']
GW_URL = 'http://127.0.0.1:8879/v1/messages'
MODEL = 'anthropic/claude-sonnet-5.5'


def load_skill(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding='utf-8')
    m = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)$', raw, flags=re.S)
    meta = {}
    body = raw
    if m:
        for line in m.group(1).splitlines():
            if ':' in line:
                k, v = line.split(':', 1)
                meta[k.strip()] = v.strip()
        body = m.group(2).strip()
    return meta, body


def call_gateway(system_prompt: str, user_prompt: str, max_tokens: int = 8192) -> dict:
    payload = {
        'model': MODEL,
        'max_tokens': max_tokens,
        'system': system_prompt,
        'messages': [{'role': 'user', 'content': user_prompt}],
    }
    req = urllib.request.Request(
        GW_URL,
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {IO_KEY}',
            'Content-Type': 'application/json',
            'anthropic-version': '2023-06-01',
        },
        method='POST',
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode('utf-8'))
    elapsed_s = round(time.monotonic() - t0, 2)
    text = '\n'.join(b.get('text', '') for b in data.get('content', []) if b.get('type') == 'text').strip()
    return {'text': text, 'usage': data.get('usage', {}), 'model': data.get('model'), 'elapsed_s': elapsed_s}


def validate_clerk(text: str) -> list[str]:
    errs = []
    for req in ('[CLERK-V1]', '## Meeting Metadata', '## 1. Decisions', '## 2. Action Items', '## 3. Risks', '## 4. Open Questions'):
        if req not in text:
            errs.append(f'Missing required section/tag: {req}')
    return errs


def extract_json(text: str) -> dict:
    m = re.search(r'```(?:json)?\s*(\{.*\})\s*```', text, flags=re.S)
    blob = m.group(1) if m else text[text.find('{'):text.rfind('}') + 1]
    return json.loads(blob)


def validate_historian(obj: dict) -> list[str]:
    errs = []
    if not isinstance(obj, dict):
        return ['Root must be JSON object']
    if obj.get('tag') != '[HISTORIAN-V1]':
        errs.append('Missing or wrong tag (expected [HISTORIAN-V1])')
    upds = obj.get('proposed_updates')
    if not isinstance(upds, list) or not upds:
        errs.append('proposed_updates must be a non-empty list')
    else:
        for i, u in enumerate(upds):
            for k in ('id', 'action', 'bucket', 'previous_state', 'proposed_state', 'evidence'):
                if not u.get(k):
                    errs.append(f'update[{i}] missing {k}')
    return errs


def main():
    if WS.exists():
        shutil.rmtree(WS)
    for sub in ('transcripts', 'summaries', 'proposals'):
        (WS / sub).mkdir(parents=True, exist_ok=True)
    repo = Path(__file__).resolve().parent
    shutil.copy(repo / 'fixtures/transcript_01_watershed.txt', WS / 'transcripts/')
    shutil.copy(repo / 'fixtures/transcript_02_watershed.txt', WS / 'transcripts/')
    (WS / 'memory.md').write_text(
        '# Pinecrest Watershed Committee - Persistent Memory (Baseline 2026-11-01)\n\n'
        '## Active Decisions\n'
        '- Q4 repair reserve fund ceiling is 50,000 INR.\n'
        '- Sector North check-dam repair vendor selection is still pending quotes.\n\n'
        '## Open Action Items\n'
        '- Kabir Rao: Collect masonry quotes for Sector North check-dam repair.\n\n'
        '## Active Risks\n'
        '- None recorded yet.\n\n'
        '## Open Questions\n'
        '- Whether district office will reimburse the 8,000 INR silt-testing fee (status: unknown).\n'
    )

    clerk_meta, clerk_body = load_skill(repo / 'skills/clerk/SKILL.md')
    hist_meta, hist_body = load_skill(repo / 'skills/historian/SKILL.md')

    results = {'skills_loaded': {'clerk': clerk_meta, 'historian': hist_meta}, 'runs': {}}

    # Clerk on Transcript 1 and Transcript 2
    for idx, fname in ((1, 'transcript_01_watershed.txt'), (2, 'transcript_02_watershed.txt')):
        transcript = (WS / 'transcripts' / fname).read_text(encoding='utf-8')
        res = call_gateway(
            system_prompt=f"Follow these skill instructions strictly. Output ONLY the classified markdown.\n\n{clerk_body}",
            user_prompt=f"Classify this meeting transcript:\n\n{transcript}",
        )
        errs = validate_clerk(res['text'])
        out_path = WS / 'summaries' / f'meeting_0{idx}_summary.md'
        if not errs:
            out_path.write_text(res['text'] + '\n', encoding='utf-8')
        results['runs'][f'clerk_{idx}'] = {
            'elapsed_s': res['elapsed_s'],
            'usage': res['usage'],
            'valid': not errs,
            'errors': errs,
            'output_bytes': out_path.stat().st_size if out_path.exists() else 0,
        }
        print(f'=== CLERK {idx} ===', json.dumps(results['runs'][f'clerk_{idx}'], indent=2))

    # Historian comparing memory.md + both summaries -> JSON validated -> saved to proposals/pending_updates.json
    mem = (WS / 'memory.md').read_text(encoding='utf-8')
    s1 = (WS / 'summaries/meeting_01_summary.md').read_text(encoding='utf-8')
    s2 = (WS / 'summaries/meeting_02_summary.md').read_text(encoding='utf-8')
    json_contract = (
        'Return ONLY valid JSON matching:\n'
        '{"tag": "[HISTORIAN-V1]", "summary_of_changes": ["..."], '
        '"proposed_updates": [{"id": "UPD-1", "action": "ADD|SUPERSEDE|RESOLVE|CLOSE", '
        '"bucket": "Decision|Action Item|Risk|Open Question", '
        '"previous_state": "...", "proposed_state": "...", "evidence": "..."}]}'
    )
    res_h = call_gateway(
        system_prompt=f"Follow these skill instructions strictly.\n\n{hist_body}\n\n{json_contract}",
        user_prompt=f"=== memory.md ===\n{mem}\n\n=== meeting_01_summary.md ===\n{s1}\n\n=== meeting_02_summary.md ===\n{s2}",
    )
    parsed = extract_json(res_h['text'])
    errs_h = validate_historian(parsed)
    out_h = WS / 'proposals/pending_updates.json'
    if not errs_h:
        out_h.write_text(json.dumps(parsed, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    results['runs']['historian'] = {
        'elapsed_s': res_h['elapsed_s'],
        'usage': res_h['usage'],
        'valid': not errs_h,
        'errors': errs_h,
        'num_updates': len(parsed.get('proposed_updates', [])) if isinstance(parsed, dict) else 0,
    }
    print('=== HISTORIAN ===', json.dumps(results['runs']['historian'], indent=2))
    (ROOT / 'exp6_results.json').write_text(json.dumps(results, indent=2))
    print('Saved', ROOT / 'exp6_results.json')


if __name__ == '__main__':
    main()
