"""Differential check: io's new KnownIndex against the old one-big-alternation matcher, on real corpus values.

For each of N corpus files: every distinct cell becomes a vault value (as if all columns were hidden); texts are the
file's other cells plus sentences built around values (mixed case, punctuation, signs, trailing zeros, links). The
old matcher's spans and the new one's must be identical; the leak check must find the same values. Links may match
more (separators are interchangeable there), never less.

  .venv/bin/python bench/diff_matcher.py [N_FILES]
"""
import json
import random
import re
import sys

import common  # noqa: F401
from lib import privacy
from lib.privacy_engine.known_index import KnownIndex, UrlIndex
from common import OUT
from lib import filekit as fk


def old_pattern(values):
    vs = sorted(values, key=len, reverse=True)
    return (re.compile('|'.join(privacy._value_pattern(v) for v in vs), re.I),
            re.compile('|'.join(privacy._url_pattern(v) for v in vs), re.I))


def texts_for(values, cells, rng):
    out = list(cells)
    for _ in range(300):
        v = rng.choice(values)
        w = rng.choice([v, v.upper(), v.lower(), v.title()])
        ctx = rng.choice(['Call {} today.', '({})', '{}, {} and others', 'id-{}', 'x{}y', '{}.', '"{}"', '{}0',
                          '{}.50', '-{}', '+{}', 'see https://example.org/wiki/{}?q=1', 'https://x.in/{}/{}',
                          '{}_{}', '{} {}', 'NAME_001 {}', '{}\nnext'])
        out.append(ctx.format(*([w] * ctx.count('{}'))))
        if ' ' in v and 'http' in ctx:
            out.append('https://x.in/' + rng.choice(['_', '-', '+', '%20']).join(v.split()))
    return out


def main(n_files):
    recs = [json.loads(l) for l in (OUT / 'corpus.jsonl').open() if 'error' not in l]
    rng = random.Random(7)
    rng.shuffle(recs)
    checked = files = 0
    problems = []
    for rec in recs:
        if files >= n_files:
            break
        try:
            sheets, _ = fk.raw_sheets(rec['path'])
        except Exception:  # noqa: BLE001
            continue
        cells = [str(v).strip() for df in sheets.values() for c in df.columns for v in df[c].head(400)]
        values = sorted({c for c in cells if c and privacy.matched_in_text(c)})
        if len(values) < 5:
            continue
        values = values[:2500]
        files += 1
        old_main, old_url = old_pattern(values)
        new_main = KnownIndex(values)
        new_url = UrlIndex()
        new_url.add(values)
        for t in texts_for(values, cells[:600], rng):
            a = [m.span() for m in old_main.finditer(t)]
            b = [m.span() for m in new_main.finditer(t)]
            checked += 1
            if a != b:
                problems.append(('main', rec['path'][-50:], t[:120], a[:4], b[:4]))
            for u in privacy.URL.findall(t):
                ua = {m.group().lower() for m in old_url.finditer(u)}
                ub = {(m.group()).lower() for m in [type('M', (), {'group': lambda s, x=x: x})() for x in
                                                    [u[a_:b_] for a_, b_ in new_url._view_matches(u)]]}
                main_in_url = {m.group().lower() for m in new_main.finditer(u)}
                ua = {x for x in ua if x not in main_in_url}  # numbers (and literal matches) come from the main pass
                strip = lambda x: x.strip('+-_ ').replace('%20', ' ')
                ua, ub = {strip(x) for x in ua}, {strip(x) for x in ub}  # a leading sign is a separator in links
                if not ua <= ub:
                    problems.append(('url_less', rec['path'][-50:], u[:120], sorted(ua - ub)[:3]))
            old_found = {v for v in values if re.search(privacy._value_pattern(v), t, re.I)} if a else set()
            new_found = new_main.found_values(t) if b else set()
            if {x.lower() for x in old_found} != {x.lower() for x in new_found}:
                problems.append(('leak_check', rec['path'][-50:], t[:120], sorted(old_found ^ new_found)[:4]))
    import collections
    print(f'{files} files, {checked} texts, {len(problems)} differences', dict(collections.Counter(p[0] for p in problems)))
    for p in problems[:25]:
        print(' ', p)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 40))
