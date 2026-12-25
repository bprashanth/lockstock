"""Run one round of cases through tier 0/1 and print where the weaknesses are.

  .venv/bin/python bench/run_round.py NAME corpus [--limit N] [--filter AXIS=VALUE]
  .venv/bin/python bench/run_round.py NAME cases.jsonl      (generated cases: {"path", "truth", "axes"})

Writes bench/out/NAME.jsonl (one line per case) and appends failures to bench/out/ledger.jsonl.
The summary groups failures by kind, and shows for each axis value how often cases with it failed compared with
the round as a whole (lift): that is where the next round should dig.
"""
import argparse
import collections
import json
import multiprocessing as mp
import signal
import sys
import time

import common
from common import OUT


def corpus_axes(rec):
    p = rec['path']
    ax = {'source': 'totalrecall' if '/totalrecall/' in p else 'io',
          'format': 'csv' if p.lower().endswith('.csv') else 'xlsx',
          'sheets': 'many' if rec.get('sheets', 0) > 3 else 'few',
          'width': 'wide' if rec.get('max_cols', 0) >= 60 else 'narrow',
          'length': 'long' if rec.get('rows', 0) >= 3000 else 'short',
          'merged': 'yes' if rec.get('merged', 0) > 0 else 'no',
          'script': 'non_ascii' if rec.get('non_ascii_heads', 0) > 0 else 'ascii'}
    for k in rec.get('kinds', []):
        ax['head_' + k] = 'yes'
    return ax


def _timeout(*_):
    raise TimeoutError()


def work(case):
    import tier0
    signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(case.get('timeout', 240))
    t0 = time.time()
    try:
        r = tier0.run_case(case['path'], truth=case.get('truth'))
    except TimeoutError:
        r = {'failures': [{'kind': 'slow', 'detail': f"whole case over {case.get('timeout', 240)} s"}],
             'timings': {}, 'facts': {}}
    finally:
        signal.alarm(0)
    r['facts'].pop('tiers', None)
    return {**case, 'seconds': round(time.time() - t0, 1), **r}


def summarise(results):
    n = len(results)
    failed = [r for r in results if r['failures']]
    print(f'\n{n} cases, {len(failed)} with failures')
    kinds = collections.Counter(f['kind'] for r in results for f in r['failures'])
    cases_by_kind = collections.Counter(k for r in results for k in {f['kind'] for f in r['failures']})
    print('\nfailures by kind (failures / cases):')
    for k, v in kinds.most_common():
        print(f'  {k:14s} {v:5d} / {cases_by_kind[k]}')
    base = len(failed) / max(1, n)
    by_axis = collections.defaultdict(lambda: [0, 0])
    for r in results:
        for a, v in r.get('axes', {}).items():
            by_axis[(a, v)][0] += 1
            by_axis[(a, v)][1] += bool(r['failures'])
    print(f'\naxis values by failure rate (round rate {base:.0%}), at least 3 cases:')
    rows = [(f / c, c, f, a, v) for (a, v), (c, f) in by_axis.items() if c >= 3]
    for rate, c, f, a, v in sorted(rows, reverse=True)[:15]:
        print(f'  {a}={v:12s} {f:3d}/{c:<3d} {rate:4.0%}  lift {rate / base if base else 0:.1f}')
    slow = sorted((max(r['timings'].values(), default=0), r['path']) for r in results)[-5:]
    print('\nslowest steps:', *[f'  {ms} ms  {p}' for ms, p in reversed(slow)], sep='\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('source')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--filter', action='append', default=[])
    ap.add_argument('--procs', type=int, default=4)
    a = ap.parse_args()
    if a.source == 'corpus':
        recs = [json.loads(l) for l in (OUT / 'corpus.jsonl').open()]
        cases = [{'path': r['path'], 'axes': corpus_axes(r)} for r in recs if 'error' not in r]
    else:
        cases = [json.loads(l) for l in open(a.source)]
    for flt in a.filter:
        k, v = flt.split('=', 1)
        cases = [c for c in cases if str(c.get('axes', {}).get(k)) == v]
    if a.limit:
        cases = cases[:a.limit]
    print(len(cases), 'cases', file=sys.stderr)
    results = []
    out = OUT / f'{a.name}.jsonl'
    with out.open('w') as f, mp.get_context('fork').Pool(a.procs, maxtasksperchild=10) as pool:
        for i, r in enumerate(pool.imap_unordered(work, cases)):
            results.append(r)
            f.write(json.dumps(r, ensure_ascii=False, default=str) + '\n')
            f.flush()
            if r['failures']:
                with (OUT / 'ledger.jsonl').open('a') as led:
                    for fl in r['failures']:
                        led.write(json.dumps({'round': a.name, 'path': r['path'], 'axes': r.get('axes', {}),
                                              'kind': fl['kind'], 'detail': fl['detail']}, ensure_ascii=False) + '\n')
            if (i + 1) % 25 == 0:
                print(f'{i + 1}/{len(cases)}', file=sys.stderr, flush=True)
    summarise(results)


if __name__ == '__main__':
    main()
