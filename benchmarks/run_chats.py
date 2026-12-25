"""Tier 2 batch: real DeepSeek chats through the live gateway on many files, with a hard money stop.

  .venv/bin/python bench/run_chats.py NAME FILES.txt|cases.jsonl [--n 30] [--parallel 3] [--stop-usd 9]

Each file gets one question with a pandas answer (bench/tier2.py). Writes bench/out/chats-NAME.jsonl and prints
correct rate, steps, tool errors, time, leaks and spend.
"""
import argparse
import collections
import json
import random
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import common
from common import OUT
import tier2

KINDS = ['top_sum', 'count_eq', 'distinct_hidden', 'top_hidden', None]
FOLLOWUP = False


def _spent_from_log():
    import gateway
    total = 0.0
    for p in tier2.DATA_ROOT.glob('bench*/usage.jsonl'):
        for line in p.open():
            r = json.loads(line)
            pin, pout = gateway.PRICES.get(r.get('model'), (15.0, 75.0))
            total += (r.get('input_tokens', 0) + r.get('cache_read_input_tokens', 0)) * pin / 1e6 \
                + r.get('output_tokens', 0) * pout / 1e6
    return total


import threading
_LOCAL = threading.local()
_USERS = None
_USERS_LOCK = threading.Lock()


def one(path, kind, seed):
    if not hasattr(_LOCAL, 'user'):  # one test person per worker thread
        with _USERS_LOCK:
            _LOCAL.user = next(_USERS)
            tier2.creds(_LOCAL.user, budget=3.0)
    try:
        if FOLLOWUP:
            return tier2.run_followup(path, seed, user=_LOCAL.user)
        return tier2.run(path, kind, seed, user=_LOCAL.user)
    except Exception as e:  # noqa: BLE001
        return {'path': str(path), 'error': f'{type(e).__name__}: {str(e)[:200]}'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('source')
    ap.add_argument('--n', type=int, default=30)
    ap.add_argument('--parallel', type=int, default=3)
    ap.add_argument('--stop-usd', type=float, default=9.0)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--followup', action='store_true', help='two-turn chats (bench/tier2.run_followup)')
    ap.add_argument('--users-from', type=int, default=1, help='test people bench<N>.. (one per worker)')
    a = ap.parse_args()
    global FOLLOWUP, _USERS
    FOLLOWUP = a.followup
    _USERS = iter(f'bench{i}' for i in range(a.users_from, a.users_from + 50))
    if a.source.endswith('.jsonl'):
        paths = [json.loads(l)['path'] for l in open(a.source)]
    else:
        paths = [l.strip() for l in open(a.source) if l.strip()]
    rng = random.Random(a.seed)
    rng.shuffle(paths)
    paths = paths[:a.n]
    start = _spent_from_log()
    print(f'{len(paths)} chats; spent so far ${start:.3f}', file=sys.stderr)
    out = OUT / f'chats-{a.name}.jsonl'
    results = []
    with out.open('w') as f, ThreadPoolExecutor(a.parallel) as pool:
        futs = {}
        for i, p in enumerate(paths):
            futs[pool.submit(one, p, KINDS[i % len(KINDS)], a.seed + i)] = p
        for fut in as_completed(futs):
            r = fut.result()
            results.append(r)
            f.write(json.dumps(r, ensure_ascii=False, default=str) + '\n')
            f.flush()
            now = _spent_from_log()
            print(f"{len(results)}/{len(paths)} {'OK ' if r.get('correct') else 'BAD' if 'correct' in r else 'ERR'} "
                  f"{r.get('seconds', '-')}s calls={r.get('model_calls', '-')} errs={r.get('tool_errors', '-')} "
                  f"leaks={len(r.get('leaks', []))} ${now:.3f}  {Path(r['path']).name}", file=sys.stderr, flush=True)
            if now > a.stop_usd:
                print('money stop reached', file=sys.stderr)
                for x in futs:
                    x.cancel()
                break
    ran = [r for r in results if 'correct' in r]
    if ran:
        print(f"\n{len(ran)} chats: correct {sum(r['correct'] for r in ran)}/{len(ran)}, "
              f"median {statistics.median(r['seconds'] for r in ran)} s, "
              f"median calls {statistics.median(r['model_calls'] for r in ran)}, "
              f"tool errors {sum(r['tool_errors'] for r in ran)}, "
              f"leaks {sum(len(r['leaks']) for r in ran)}, stopped early {sum(1 for r in ran if r.get('stopped'))}, "
              f"spend ${_spent_from_log() - start:.3f}")
        print('by question kind:', dict(collections.Counter((r['answer']['kind'], r['correct']) for r in ran)))
    print('skipped/errors:', [(Path(r['path']).name, r.get('skipped') or r.get('error')) for r in results
                              if 'correct' not in r][:10])


if __name__ == '__main__':
    main()
