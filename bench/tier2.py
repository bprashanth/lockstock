"""Tier 2: a real chat with DeepSeek through the live gateway, with this script playing Claude Desktop.

The test person `bench` gets a key with a hard budget (the gateway refuses requests once it is spent). For a file,
the script shares it the way a person accepting IO's suggestions would, asks a question whose answer pandas computes
from the real file, runs the model's tool calls against IO's hosted tools, and checks the answer, the number of
steps and tool errors, the time, and that no hidden value is in what left the gateway.

  .venv/bin/python bench/tier2.py FILE [--question-kind top_sum|count_eq|distinct_hidden|top_hidden]
"""
import argparse
import json
import random
import re
import time
import urllib.request
from pathlib import Path

import common  # noqa: F401
import ioservice
import pandas as pd

GW = 'http://127.0.0.1:8871'
USER = 'bench'
MODEL = 'anthropic/claude-sonnet-5.5'
CONFIG = Path.home() / '.config' / 'lockstock'
DATA_ROOT = Path.home() / 'lockstock-data'
CRED = CONFIG / 'bench.json'
DATA = DATA_ROOT / USER
SYSTEM = ('You are Claude in the Claude desktop app, helping someone at a non-profit with their spreadsheets. '
          'Use the io tools to work with their files. Answer briefly, with the numbers.')


def creds(user=USER, budget=10.0):
    """A test person's key (the gateway refuses requests once its budget is spent)."""
    cred = CONFIG / f'{user}.json'
    if cred.exists():
        return json.loads(cred.read_text())
    import gateway
    key, mcp = gateway.Keys().issue(user, budget_usd=budget)
    gateway.write_private(cred, json.dumps({'key': key, 'mcp': mcp}))
    return {'key': key, 'mcp': mcp}


def fresh(user):
    """Empty a bench person's workspace so one chat's files never show up in the next."""
    import shutil
    assert user.startswith('bench'), user
    ws = DATA_ROOT / user / 'workspace'
    for name in ('datasets', 'vault', 'privacy.json', 'active_scope.json', 'pii_choices.json', 'ccproxy-wire'):
        p = ws / name
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def post(url, body, headers=None, timeout=300):
    req = urllib.request.Request(url, json.dumps(body).encode(), {'Content-Type': 'application/json', **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'null')


def share(path, user=USER):
    """Add the file and accept the review page's defaults, as the person would."""
    ws = ioservice.Workspace(DATA_ROOT / user / 'workspace')
    ds = ws.add(Path(path).name, Path(path).read_bytes())
    if not ws.readable(ds):
        raise ValueError('unreadable')
    real = ws.sheets(ds)
    sugg = ws.suggestions(ds)
    d = ioservice.review_defaults(ws, ds, sugg)  # what the review page starts with
    choice = {r['column']: r['column'] in d['hidden'] for rows in sugg.values() for r in rows}
    geo = d['geo_modes']
    if not ws.approved(ds):
        ws.approve(ds, choice, geo)
    tiers = ws.meta(ds)['consent'].get('tiers') or {}
    return ws, ds, real, choice, tiers


def _num(s):
    return pd.to_numeric(s.astype(str).str.replace(',', '').str.strip().replace('', None), errors='coerce')


def _text(s):
    """Cells as text, blanks (and pandas' 'None'/'nan') as ''."""
    t = s.astype(str).str.strip()
    return t.where(~t.str.casefold().isin(['none', 'nan', 'nat']), '')


def make_question(real, choice, tiers, kind=None, rng=None, file='my file'):
    """A question a person might ask, and its answer from the real file. Returns (text, answer) or None."""
    rng = rng or random.Random(0)
    FILE = file
    options = []
    for sheet, f in real.items():
        if len(f) < 5:
            continue
        cols = [str(c) for c in f.columns]
        cats = [c for c in cols if 2 <= _text(f[c]).replace('', None).nunique() <= 25
                and _num(f[c]).notna().mean() < 0.5]
        nums = [c for c in cols if _num(f[c]).notna().mean() > 0.9 and _num(f[c]).nunique() > 5 and not choice.get(c)]
        shown_cats = [c for c in cats if not choice.get(c)]
        hidden_cats = [c for c in cats if choice.get(c) and tiers.get(c) != 'sensitive_measure']
        hidden_text = [c for c in cols if choice.get(c) and tiers.get(c) == 'direct_id']
        for c in shown_cats:
            for n in nums:
                options.append(('top_sum', sheet, c, n))
            options.append(('count_eq', sheet, c, None))
        for c in hidden_text:
            options.append(('distinct_hidden', sheet, c, None))
        for c in hidden_cats:
            options.append(('top_hidden', sheet, c, None))
    if kind:
        options = [o for o in options if o[0] == kind]
    if not options:
        return None
    k, sheet, c, n = rng.choice(options)
    f = real[sheet]
    where = f'in the "{sheet}" sheet of {FILE}' if len(real) > 1 else f'in {FILE}'
    if k == 'top_sum':
        g = f.assign(_n=_num(f[n]))[[c, '_n']]
        g = g[_text(g[c]) != ''].groupby(c)['_n'].sum().sort_values(ascending=False)
        if len(g) > 1 and g.iloc[0] == g.iloc[1]:
            return None
        return (f'Which {c} has the highest total {n} {where}? Tell me the total.',
                {'kind': k, 'label': str(g.index[0]), 'number': float(g.iloc[0])})
    if k == 'count_eq':
        vals = _text(f[c])
        v = rng.choice(sorted(set(vals[vals != ''])))
        return (f'How many rows {where} have {c} = {v}?', {'kind': k, 'number': float((vals == v).sum())})
    if k == 'distinct_hidden':
        vals = _text(f[c])
        vals = vals[vals != '']
        # Codes are per normalised value, so 'Upper Manamboli' and 'Upper\nManamboli' share one: accept either count.
        folded = vals.map(lambda x: ' '.join(x.split()).casefold()).nunique()
        return (f'How many different {c} values are there {where}?',
                {'kind': k, 'number': float(vals.nunique()), 'number_alt': float(folded)})
    if k == 'top_hidden':
        vals = _text(f[c])
        vc = vals[vals != ''].value_counts()
        if len(vc) > 1 and vc.iloc[0] == vc.iloc[1]:
            return None
        return (f'Which {c} appears most often {where}, and how many times?',
                {'kind': k, 'label': str(vc.index[0]), 'number': float(vc.iloc[0])})


WORDS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve'.split())}


def check_answer(text, answer):
    t = text.replace(',', '')
    nums = [float(x) for x in re.findall(r'-?\d+(?:\.\d+)?', t)]
    nums += [float(WORDS[w]) for w in re.findall(r'[a-z]+', t.casefold()) if w in WORDS]
    wants = [answer['number']] + ([answer['number_alt']] if 'number_alt' in answer else [])
    ok_num = any(abs(x - want) <= max(0.5, abs(want) * 0.005) for x in nums for want in wants)
    ok_label = 'label' not in answer or answer['label'].casefold() in text.casefold()
    return ok_num and ok_label


def chat(question, max_steps=30, timeout_s=900, user=USER, history=None):
    """One person turn: the question (after `history`, the messages so far) and the model's tool loop until it
    answers. Returns (final text, stats, messages)."""
    c = creds(user)
    hdr = {'Authorization': 'Bearer ' + c['key'], 'anthropic-version': '2023-06-01'}
    mcp = f"{GW}/mcp/{c['mcp']}"
    _, tl = post(mcp, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
    tools = [{'name': 'mcp__io__' + t['name'], 'description': t['description'], 'input_schema': t['inputSchema']}
             for t in tl['result']['tools']]
    messages = list(history or []) + [{'role': 'user', 'content': question}]
    stats = {'model_calls': 0, 'tool_calls': 0, 'tool_errors': 0, 'in_tokens': 0, 'out_tokens': 0, 'tools': []}
    t0 = time.time()
    final = ''
    for step in range(max_steps):
        if time.time() - t0 > timeout_s:
            stats['stopped'] = 'timeout'
            break
        st, resp = post(f'{GW}/v1/messages', {'model': MODEL, 'max_tokens': 16000, 'system': SYSTEM,
                                               'tools': tools, 'messages': messages}, hdr)
        stats['model_calls'] += 1
        if st != 200:
            stats['stopped'] = f'http {st}: {str(resp)[:200]}'
            break
        u = resp.get('usage') or {}
        stats['in_tokens'] += u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0)
        stats['out_tokens'] += u.get('output_tokens', 0)
        content = resp.get('content', [])
        stats['stop_reason'] = resp.get('stop_reason')
        messages.append({'role': 'assistant', 'content': content})
        uses = [b for b in content if b.get('type') == 'tool_use']
        final = '\n'.join(b.get('text', '') for b in content if b.get('type') == 'text')
        if not uses:
            break
        results = []
        for b in uses:
            name = b['name'].removeprefix('mcp__io__')
            stats['tool_calls'] += 1
            _, r = post(mcp, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                              'params': {'name': name, 'arguments': b.get('input') or {}}})
            res = (r or {}).get('result') or {}
            text = ''.join(x.get('text', '') for x in res.get('content', []))
            err = bool(res.get('isError'))
            stats['tool_errors'] += err
            stats['tools'].append([name, json.dumps(b.get('input'), ensure_ascii=False)[:300], err, text[:200] if err else len(text)])
            results.append({'type': 'tool_result', 'tool_use_id': b['id'], 'content': text, **({'is_error': True} if err else {})})
        messages.append({'role': 'user', 'content': results})
    else:
        stats['stopped'] = 'max steps'
    stats['seconds'] = round(time.time() - t0, 1)
    return final, stats, messages


def wire_leaks(real, choice, tiers, geo_cols, since, user=USER):
    """Hidden values found in request bodies the gateway sent to the model since `since` (epoch seconds)."""
    import tier0
    wire = DATA_ROOT / user / 'workspace' / 'ccproxy-wire'
    blobs = []
    for p in wire.glob('*.json') if wire.exists() else []:
        if p.stat().st_mtime >= since:
            blobs.append(p.read_text().casefold())
    blob = '\n'.join(blobs)
    found = []
    open_norm, heads = tier0.open_values(real, choice)
    for sheet, f in real.items():
        for c in f.columns:
            c = str(c)
            if not choice.get(c) or c in geo_cols or tiers.get(c) == 'sensitive_measure':
                continue
            for v in {str(x).strip() for x in f[c] if str(x).strip()}:
                if tier0.normalise(v) in open_norm or tier0._word_in(v, heads):
                    continue  # a heading, a shown cell or a generic word: the model may see it anyway
                if ioservice.privacy.matched_in_text(v) and tier0._word_in(v, blob):
                    found.append(f'{sheet}/{c}: {v[:30]!r}')
                    break
    return found, len(blobs)


def run(path, kind=None, seed=0, user=USER):
    fresh(user)
    ws, ds, real, choice, tiers = share(path, user)
    q = make_question(real, choice, tiers, kind, random.Random(seed), Path(path).name)
    if not q and kind:
        q = make_question(real, choice, tiers, None, random.Random(seed), Path(path).name)
    if not q:
        return {'path': str(path), 'skipped': 'no question fits'}
    question, answer = q
    since = time.time()
    final, stats, _ = chat(question, user=user)
    geo_cols = set((ws.meta(ds)['consent'].get('geo_modes') or {}))
    leaks, n_wire = wire_leaks(real, choice, tiers, geo_cols, since, user)
    return {'path': str(path), 'question': question, 'answer': answer, 'final': final[:1500],
            'correct': check_answer(final, answer), 'leaks': leaks, 'wire_files': n_wire, **stats}


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('file')
    ap.add_argument('--question-kind')
    ap.add_argument('--seed', type=int, default=0)
    a = ap.parse_args()
    print(json.dumps(run(a.file, a.question_kind, a.seed), indent=1, ensure_ascii=False, default=str))


def run_followup(path, seed=0, user=USER):
    """Two turns: which value of a column (hidden or shown) appears most, then how many rows have the value the
    person read in the answer, typed back as they saw it. The second answer needs the typed value to get the same
    code as the data (the history is sent again, coded, each time)."""
    fresh(user)
    ws, ds, real, choice, tiers = share(path, user)
    rng = random.Random(seed)
    q = make_question(real, choice, tiers, 'top_hidden', rng, Path(path).name) or \
        make_question(real, choice, tiers, 'top_sum', rng, Path(path).name)
    if not q or 'label' not in q[1]:
        return {'path': str(path), 'skipped': 'no question fits'}
    q1, a1 = q
    since = time.time()
    f1, s1, msgs = chat(q1, user=user)
    label = a1['label']
    col = re.search(r'Which (.+?) (?:appears|has)', q1).group(1)
    sheet = next(sh for sh, f in real.items() if col in [str(c) for c in f.columns])
    vals = _text(real[sheet][col])
    q2 = f'How many rows have {col} = {label}?'
    a2 = {'kind': 'followup_count', 'number': float((vals == label).sum())}
    msgs.append({'role': 'user', 'content': q2})
    f2, s2, _ = chat(q2, user=user, history=msgs[:-1])
    geo_cols = set((ws.meta(ds)['consent'].get('geo_modes') or {}))
    leaks, n_wire = wire_leaks(real, choice, tiers, geo_cols, since, user)
    return {'path': str(path), 'question': q1 + ' || ' + q2, 'answer': a2, 'final': (f1 + ' || ' + f2)[:2000],
            'first_correct': check_answer(f1, a1), 'label_in_first': label.casefold() in f1.casefold(),
            'correct': check_answer(f2, a2), 'hidden_column': bool(choice.get(col)), 'leaks': leaks,
            'wire_files': n_wire, 'model_calls': s1['model_calls'] + s2['model_calls'],
            'tool_calls': s1['tool_calls'] + s2['tool_calls'], 'tool_errors': s1['tool_errors'] + s2['tool_errors'],
            'seconds': round(s1['seconds'] + s2['seconds'], 1), 'tools': s1['tools'] + s2['tools'],
            **({'stopped': s1.get('stopped') or s2.get('stopped')} if (s1.get('stopped') or s2.get('stopped')) else {})}
