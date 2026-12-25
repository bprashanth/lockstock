"""What hiding costs: idli-bench's questions through IO with the review page's suggested hiding ("coded") and with
nothing hidden ("plain"). Same model (DeepSeek), same tools, same files; the gap is the cost of coding.

  .venv/bin/python bench/idli.py NAME [--packs household-dev,...] [--parallel 3] [--repeat 1] [--list]

idli-bench (../idli-bench, synthetic NGO folders) gives each task a question, its input files and expected numbers.
Spreadsheets are shared through IO; handover notes (.txt) are pasted under the question, as a person would. Only
single-turn tasks with expected numbers are asked. An answer scores the share of expected numbers (and table labels)
found in it, so wording is not judged: the same check runs in both arms. Writes bench/out/idli-NAME.jsonl.
"""
import argparse
import collections
import json
import re
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import common
from common import OUT
import ioservice
import tier2

IDLI = Path(__file__).resolve().parents[2] / 'idli-bench' / 'datasets'
PACKS = ['household-dev', 'livelihoods-dev', 'fundraising-dev', 'office-dev']


def expected(task):
    """[(number, tolerance)] and [labels] the answer must contain."""
    nums, labels = [], []
    for m in (task.get('metrics') or {}).values():
        v = m.get('value') if isinstance(m, dict) else m
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            nums.append((float(v), float((m.get('tolerance') if isinstance(m, dict) else 0) or 0)))
    art = task.get('artifact') or {}
    for row in art.get('rows') or []:
        for v in row:
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                nums.append((float(v), 0.0))
            elif isinstance(v, str) and v.strip():
                labels.append(v.strip())
    return nums, labels


def tasks(packs):
    out = []
    for pack in packs:
        t = json.loads((IDLI / pack / 'evaluator' / 'tasks.json').read_text())
        for task in (t if isinstance(t, list) else t['tasks']):
            nums, _ = expected(task)
            if task.get('turns') or not nums or task.get('answerability') in ('clarification', 'unanswerable'):
                continue
            out.append({**task, 'pack': pack})
    return out


def score(text, task):
    nums, labels = expected(task)
    t = text.replace(',', '').replace('₹', ' ')
    found = [float(x) for x in re.findall(r'-?\d+(?:\.\d+)?', t)]
    hit = sum(any(abs(f - v) <= max(tol, 0.5 if v.is_integer() else 0.005 * abs(v)) for f in found) for v, tol in nums)
    hit += sum(l.casefold() in text.casefold() for l in labels)
    return hit / (len(nums) + len(labels))


def share_all(task, user, hide):
    """Share the task's spreadsheets; hide=True takes the review page's suggestions, False hides nothing."""
    ws = ioservice.Workspace(tier2.DATA_ROOT / user / 'workspace')
    shared, notes, hidden = [], [], 0
    for name in task['inputs']:
        p = IDLI / task['pack'] / 'participant' / name
        if p.suffix.lower() == '.txt':
            notes.append(f'--- {name} ---\n{p.read_text(encoding="utf-8")}')
            continue
        ds = ws.add(p.name, p.read_bytes())
        if not ws.readable(ds):
            raise ValueError(f'unreadable: {name}')
        sugg = ws.suggestions(ds)
        d = ioservice.review_defaults(ws, ds, sugg)
        choice = {r['column']: hide and r['column'] in d['hidden'] for rows in sugg.values() for r in rows}
        hidden += sum(choice.values())
        ws.approve(ds, choice, d['geo_modes'])
        shared.append(name)
    return shared, notes, hidden


def run(task, arm, user):
    tier2.fresh(user)
    shared, notes, hidden = share_all(task, user, hide=arm == 'coded')
    q = task['prompt'] + '\n\nThe files are shared with IO: ' + ', '.join(shared) + '.'
    if notes:
        q += '\n\nNotes from the folder:\n' + '\n\n'.join(notes)
    final, stats, _ = tier2.chat(q, user=user, timeout_s=600)
    return {'id': task['id'], 'pack': task['pack'], 'arm': arm, 'hidden_columns': hidden,
            'dimensions': task.get('dimensions') or [], 'score': round(score(final, task), 3),
            'note': 'IO note' in final, 'final': final[:2000], **stats}


_LOCAL = threading.local()
_USERS = iter(f'bench{i}' for i in (1, 2, 3, 10, 11, 20, 21, 22, 30, 31))
_LOCK = threading.Lock()


def one(task, arm):
    if not hasattr(_LOCAL, 'user'):
        with _LOCK:
            _LOCAL.user = next(_USERS)
            tier2.creds(_LOCAL.user, budget=3.0)
    try:
        return run(task, arm, _LOCAL.user)
    except Exception as e:  # noqa: BLE001
        return {'id': task['id'], 'pack': task['pack'], 'arm': arm, 'error': f'{type(e).__name__}: {str(e)[:200]}'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--packs', default=','.join(PACKS))
    ap.add_argument('--parallel', type=int, default=3)
    ap.add_argument('--repeat', type=int, default=1)
    ap.add_argument('--only', help='comma-separated task ids')
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    ts = tasks(a.packs.split(','))
    if a.only:
        ts = [t for t in ts if t['id'] in a.only.split(',')]
    if a.list:
        for t in ts:
            print(t['pack'], t['id'], t['answerability'], len(expected(t)[0]), 'numbers', t['inputs'])
        print(len(ts), 'tasks')
        return
    jobs = [(t, arm) for _ in range(a.repeat) for t in ts for arm in ('coded', 'plain')]
    out = OUT / f'idli-{a.name}.jsonl'
    results = []
    with out.open('w') as f, ThreadPoolExecutor(a.parallel) as pool:
        futs = [pool.submit(one, t, arm) for t, arm in jobs]
        for fut in as_completed(futs):
            r = fut.result()
            results.append(r)
            f.write(json.dumps(r, ensure_ascii=False, default=str) + '\n')
            f.flush()
            print(f"{len(results)}/{len(jobs)} {r['arm']:5s} {r['id']:5s} score={r.get('score', 'ERR')} "
                  f"hidden={r.get('hidden_columns', '-')} {r.get('seconds', '-')}s note={r.get('note', '-')} "
                  f"{r.get('stopped') or r.get('error') or ''}", file=sys.stderr, flush=True)
    summary(results)


def summary(results):
    ok = [r for r in results if 'score' in r]
    by = collections.defaultdict(dict)
    for r in ok:
        by[(r['id'], r['pack'])].setdefault(r['arm'], []).append(r['score'])
    pairs = [(k, statistics.mean(v['coded']), statistics.mean(v['plain'])) for k, v in by.items()
             if 'coded' in v and 'plain' in v]
    for arm in ('coded', 'plain'):
        rs = [r for r in ok if r['arm'] == arm]
        if rs:
            print(f"{arm}: {len(rs)} answers, mean score {statistics.mean(r['score'] for r in rs):.2f}, "
                  f"all numbers right {sum(r['score'] == 1 for r in rs)}, median {statistics.median(r['seconds'] for r in rs)} s, "
                  f"tool errors {sum(r['tool_errors'] for r in rs)}, notes {sum(r['note'] for r in rs)}")
    worse = sorted((c - p, k) for k, c, p in pairs if c < p)
    better = sorted((c - p, k) for k, c, p in pairs if c > p)
    print(f'paired tasks {len(pairs)}: coded worse {len(worse)}, better {len(better)}, same {len(pairs) - len(worse) - len(better)}')
    for d, k in worse:
        print(f'  worse by {-d:.2f}: {k[1]} {k[0]}')
    print('errors:', [(r['id'], r['arm'], r['error']) for r in results if 'error' in r][:10])


if __name__ == '__main__':
    main()
