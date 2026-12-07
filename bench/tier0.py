"""Tier 0 and 1: one file through IO the way a person uses it, then checks that need no human.

The person accepts the review page defaults (ioservice.review_defaults) and shares. Then
everything the model could get is collected: io_read (whole and per table), every table through io_execute, the
catalog, and a chat message that names tables, columns, a shown value and a hidden value, coded by io's proxy.

Checks (each failure is {kind, detail}):
  leak          a real value of a hidden column is in something the model gets             (must be 0)
  planted_leak  a value the case planted as private is in something the model gets         (must be 0)
  overcoded     a cell of a shown column reaches the model changed (a code, DOB_, GPS_)    (must be 0)
  planted_coded a value the case planted as must-stay-visible was coded                    (must be 0)
  ident_coded   a table or column name reaches the model as a code (io_read, catalog, chat)(must be 0)
  sql           counting a table fails or disagrees with the file
  slow          over budget: suggest 5 s, preview 1 s, approve 5 s, io_read 2 s, a query 1 s
  crash         any step raised
  hard_visible  a phone, email, Aadhaar, PAN, UPI or IFSC is in a column IO left visible (likely missed)
  overhidden    a column hidden by default holds only small counts (no ID heading): nothing personal, and the
                model can no longer compute with it
"""
import json
import re
import shutil
import tempfile
import time
import traceback
from pathlib import Path

import common  # noqa: F401
import ioservice
import layout
from lib import ccproxy, privacy
from lib.privacy_engine.detect import HARD_REGEXES
from lib.privacy_engine.pseudonymize import TOKEN_RE, normalise

BUDGET_MS = {'suggest': 5000, 'preview': 1000, 'approve': 5000, 'describe': 2000, 'query': 1000}
CODE_ANY = re.compile(r'\b(?:NAME|PLACE|PHONE|EMAIL|VALUE|DOB|GPS|ID|ORG|ADDRESS|AADHAAR|PAN|UPI|IFSC|LINK)_\d{3,}\b')


def _t(fn, *a, **k):
    t0 = time.perf_counter()
    out = fn(*a, **k)
    return out, round((time.perf_counter() - t0) * 1000)


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield str(node)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)
    elif isinstance(node, dict):
        for k, v in node.items():
            yield str(k)
            yield from _strings(v)


def _hard_labels(text):
    return {lab for lab, rx, check in HARD_REGEXES for m in rx.finditer(text) if not check or check(m.group(0))}


def _word_in(value, haystack_folded):
    v = value.casefold().strip()
    if len(v) < 4:
        return False
    return re.search(r'(?<!\w)' + re.escape(v) + r'(?!\w)', haystack_folded) is not None


def open_values(real, choice):
    """What the model may legitimately see as it is: headings, sheet and table names, shown cells, generic words and
    IO's own fixed wording. Returns (normalised set, headings text)."""
    from lib import ccproxy as _cc
    open_norm = set(privacy.NON_DISTINCTIVE) | {normalise(w) for w in IO_WORDS} | set(_cc.PROTOCOL_KEYS)
    for sheet, frame in real.items():
        open_norm |= {normalise(str(sheet)), normalise(ioservice.table_name(sheet))}
        for c in frame.columns:
            open_norm.add(normalise(str(c)))
            if not choice.get(str(c)):
                open_norm |= {normalise(str(v)) for v in frame[c] if str(v).strip()}
    heads = '\n'.join(f'{sh} {c}' for sh, fr in real.items() for c in fr.columns).casefold()
    return open_norm, heads


# Words in IO's own tool text and JSON keys (io_read's note, column profile keys): never a sign of a leak.
IO_WORDS = set(re.findall(r'[A-Za-z]{3,}', ' '.join([
    'note dataset file sheets sheet table rows columns name excel_column tier coded synthetic donut_geo numbers text',
    'empty distinct values min max sample_rows summary_only available_tables text_examples truncated error',
    ])))


def run_case(path, truth=None, chat=True, keep=None):
    """path: a spreadsheet. truth (synthetic cases): {'private': [values], 'visible': [values]}.
    Returns {'failures': [...], 'timings': {...}, 'facts': {...}}."""
    truth = truth or {}
    fails, timings, facts = [], {}, {}
    tmp = Path(tempfile.mkdtemp(prefix='bench-'))
    try:
        ws = ioservice.Workspace(tmp / 'ws')
        data = Path(path).read_bytes()
        ds = ws.add(Path(path).name, data)
        if not ws.readable(ds):
            fails.append({'kind': 'crash', 'detail': 'IO could not read the file as a table'})
            return {'failures': fails, 'timings': timings, 'facts': facts}
        real = ws.sheets(ds)
        sugg, timings['suggest'] = _t(ws.suggestions, ds)
        d = ioservice.review_defaults(ws, ds, sugg)  # what the review page starts with
        choice = {r['column']: r['column'] in d['hidden'] for rows in sugg.values() for r in rows}
        geo = d['geo_modes']
        hidden = sorted(c for c, v in choice.items() if v)
        facts.update(sheets=len(real), cols=sum(len(f.columns) for f in real.values()),
                     rows=sum(len(f) for f in real.values()), hidden=len(hidden),
                     tiers={c: r.get('tier') for rows in sugg.values() for r in rows for c in [r['column']]})
        _, timings['preview'] = _t(ws.preview, ds, hidden, geo_modes=geo)
        _, timings['approve'] = _t(ws.approve, ds, choice, geo)

        # Everything the model can get.
        model_out = []
        desc, timings['describe'] = _t(ws.describe, ds)
        model_out.append(('io_read', desc))
        tables = [ioservice.table_name(s) for s in real]
        if desc.get('summary_only'):
            for t in tables:
                d2, ms = _t(ws.describe, ds, tables=[t])
                timings['describe_table'] = max(timings.get('describe_table', 0), ms)
                model_out.append(('io_read ' + t, d2))
        qmax = 0
        selects = {}
        for sheet, t in zip(real, tables):
            try:
                res, ms = _t(ws.query, ds, f'SELECT * FROM "{t}" LIMIT 200')
                qmax = max(qmax, ms)
                selects[sheet] = res
                model_out.append(('select ' + t, res))
                cnt, ms = _t(ws.query, ds, f'SELECT count(*) FROM "{t}"')
                qmax = max(qmax, ms)
                if cnt['rows'][0][0] != len(real[sheet]):
                    fails.append({'kind': 'sql', 'detail': f'{t}: count {cnt["rows"][0][0]} vs {len(real[sheet])} rows'})
            except Exception as e:  # noqa: BLE001
                fails.append({'kind': 'sql', 'detail': f'{t}: {type(e).__name__}: {str(e)[:120]}'})
        timings['query'] = qmax
        for sql in ('SELECT table_name, column_name FROM information_schema.columns',):
            try:
                model_out.append(('catalog', ws.query(ds, sql)))
            except Exception as e:  # noqa: BLE001
                fails.append({'kind': 'sql', 'detail': f'catalog: {type(e).__name__}: {str(e)[:120]}'})

        # A chat turn naming tables, columns, a shown value and (if any) a hidden value.
        shown_vals, hidden_vals = [], []
        for sheet, frame in real.items():
            for c in frame.columns:
                vals = [str(v).strip() for v in frame[c].head(50) if str(v).strip()]
                if not vals:
                    continue
                (hidden_vals if choice.get(str(c)) else shown_vals).append(vals[0])
        chat_cols = [str(c) for f in real.values() for c in f.columns][:6]
        coded_chat = None
        if chat:
            shown_text = [v for v in shown_vals if re.search(r'[^\W\d_]{4,}', v)][:3]
            msg = (f"In table {tables[0]}, compare columns {', '.join(repr(c) for c in chat_cols)}. "
                   f"Start with {', '.join(shown_text)}" + (f" and check {hidden_vals[0]}." if hidden_vals else '.'))
            tr = ccproxy.Transformer(ws.root)
            body = {'model': 'x', 'messages': [{'role': 'user', 'content': msg}]}
            out, timings['chat_code'] = _t(tr.outbound, body)
            coded_chat = out[0]['messages'][0]['content']
            model_out.append(('chat', coded_chat))
            for c in chat_cols:
                if re.search(r'[^\W\d_]{3,}', c) and c not in coded_chat and repr(c)[1:-1] not in coded_chat:
                    fails.append({'kind': 'ident_coded', 'detail': f'chat: column name {c!r} changed'})
            if tables[0] not in coded_chat:
                fails.append({'kind': 'ident_coded', 'detail': f'chat: table name {tables[0]!r} changed'})
            facts['chat_shown'] = shown_text
            facts['chat'] = {'sent': msg, 'coded': coded_chat}

        # Identifiers must reach the model as they are.
        for label, obj in model_out:
            if label.startswith('io_read'):
                for s in obj.get('sheets', []):
                    for name in [s.get('sheet'), s.get('table')] + [c['name'] for c in s.get('columns', [])]:
                        if name and CODE_ANY.search(str(name)):
                            fails.append({'kind': 'ident_coded', 'detail': f'{label}: name {name!r}'})
            if label == 'catalog':
                for row in obj['rows']:
                    if any(CODE_ANY.search(str(v)) for v in row):
                        fails.append({'kind': 'ident_coded', 'detail': f'catalog row {row}'})

        # What the model may legitimately see as it is: headings, sheet and table names, shown cells, generic words.
        open_norm, _ = open_values(real, choice)
        hidden_norm = {normalise(str(v)) for sheet, frame in real.items() for c in frame.columns
                       if choice.get(str(c)) for v in frame[c] if str(v).strip()}
        display = privacy._session_map(ws.root).display
        heads_blob = '\n'.join(f'{sh} {c}' for sh, fr in real.items() for c in fr.columns).casefold()

        def judge(before, after):
            # 'shared' when every code stands for a value that is hidden somewhere in the file (IO codes it on purpose)
            codes = CODE_ANY.findall(after)
            if codes and all(normalise(display.get(cd, '')) in hidden_norm for cd in codes):
                return 'shared'
            return 'overcoded'
        facts['shared'] = 0

        # Shown columns must reach the model unchanged.
        for sheet, res in selects.items():
            frame = real[sheet]
            for j, c in enumerate(res['columns']):
                if c == '_row' or choice.get(c) or c not in frame.columns:
                    continue
                labels = set(layout.stray_text(frame[c]) or ())  # labels in a number column are NULL in SQL
                for i, got in enumerate(r[j] for r in res['rows']):
                    want = frame[c].iloc[i]
                    gs = '' if got is None else str(got)
                    ws_ = '' if want is None else str(want)
                    if gs == ws_ or (got is None and i in labels):
                        continue
                    try:
                        if float(gs) == float(ws_):
                            continue
                    except (TypeError, ValueError):
                        pass
                    if CODE_ANY.search(gs) or gs.strip() != ws_.strip():
                        if judge(ws_, gs) == 'shared':
                            facts['shared'] += 1
                            continue
                        fails.append({'kind': 'overcoded', 'detail': f'{sheet}/{c} row {i}: {ws_[:40]!r} -> {gs[:40]!r}'})
                        break

        for v in facts.get('chat_shown', []):
            if coded_chat is not None and v not in coded_chat:
                # 'shared' when the value is hidden elsewhere, or every code in the message stands for a hidden value
                kind = 'shared' if (normalise(v) in hidden_norm or judge(v, coded_chat) == 'shared') else 'overcoded'
                if kind == 'shared':
                    facts['shared'] += 1
                else:
                    fails.append({'kind': 'overcoded', 'detail': f'chat: shown value {v!r} was coded'})

        # Hidden values must not reach the model; hard IDs in shown columns are probably missed.
        blob = '\n'.join(s for _, obj in model_out for s in _strings(obj)).casefold()
        for sheet, frame in real.items():
            for c in frame.columns:
                vals = {str(v).strip() for v in frame[c] if str(v).strip()}
                if choice.get(str(c)):
                    if str(c) in (ws.meta(ds)['consent'].get('geo_modes') or {}):
                        continue
                    tier = facts['tiers'].get(str(c))
                    if tier == 'sensitive_measure':
                        continue  # synthetic numbers: real numbers may coincide; not a leak test
                    for v in vals:
                        if normalise(v) in open_norm or _word_in(v, heads_blob):
                            continue  # also a heading (or in one), a shown cell or a generic word: the model sees it
                        if privacy.matched_in_text(v) and _word_in(v, blob):
                            fails.append({'kind': 'leak', 'detail': f'{sheet}/{c}: {v[:40]!r}'})
                            break
                else:
                    labs = set()
                    for v in list(vals)[:200]:
                        labs |= _hard_labels(v)
                    labs.discard('vehicle_number')
                    labs.discard('voter_id')
                    if labs:
                        fails.append({'kind': 'hard_visible', 'detail': f'{sheet}/{c}: {sorted(labs)}'})
        for v in truth.get('private', []):
            if _word_in(str(v), blob):
                fails.append({'kind': 'planted_leak', 'detail': repr(str(v)[:40])})
        for v in truth.get('visible', []):
            vs = str(v)
            if vs.casefold() not in blob:
                fails.append({'kind': 'planted_coded', 'detail': repr(vs[:40])})

        # Hidden by default but only small counts: nothing personal, and the model loses the numbers.
        for sheet, frame in real.items():
            for c in frame.columns:
                if not choice.get(str(c)) or str(c) in geo or re.search(r'\b(id|code|no|number|phone|mobile|pin)\b',
                                                                       str(c), re.I):
                    continue
                vals = [str(v).strip() for v in frame[c] if str(v).strip()]
                nums = [v for v in vals if re.fullmatch(r'-?\d{1,3}(\.\d+)?', v)]
                if len(vals) >= 3 and len(nums) == len(vals):
                    fails.append({'kind': 'overhidden', 'detail': f'{sheet}/{c}: only small numbers, hidden by default'})

        # Analysis with codes: a join on a hidden key must match the same join on the real file.
        j = truth.get('join')
        if j and j['left'] in real and j['right'] in real:
            lt, rt = ioservice.table_name(j['left']), ioservice.table_name(j['right'])
            lk = next((c for c in real[j['left']].columns if str(c) == j['key']), None)
            if lk is not None:
                want = len(real[j['left']].merge(real[j['right']], on=j['key']))
                try:
                    got = ws.query(ds, f'SELECT count(*) FROM "{lt}" a JOIN "{rt}" b ON a."{j["key"]}" = b."{j["key"]}"')
                    if got['rows'][0][0] != want:
                        fails.append({'kind': 'join', 'detail': f'join on {j["key"]}: {got["rows"][0][0]} rows, file has {want}'})
                except Exception as e:  # noqa: BLE001
                    fails.append({'kind': 'join', 'detail': f'{type(e).__name__}: {str(e)[:120]}'})

        for step, ms in timings.items():
            budget = BUDGET_MS.get(step.replace('_table', ''))
            if budget and ms > budget:
                fails.append({'kind': 'slow', 'detail': f'{step} {ms} ms > {budget}'})
        if keep is not None:
            keep.update(ws=ws, ds=ds, real=real, choice=choice, sugg=sugg)
    except Exception as e:  # noqa: BLE001
        fails.append({'kind': 'crash', 'detail': f'{type(e).__name__}: {str(e)[:160]}',
                      'trace': traceback.format_exc()[-1200:]})
    finally:
        if keep is None:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            keep['tmp'] = tmp
    return {'failures': fails, 'timings': timings, 'facts': facts}


if __name__ == '__main__':
    import sys
    r = run_case(sys.argv[1])
    r['facts'].pop('tiers', None)
    print(json.dumps(r, indent=1, ensure_ascii=False)[:6000])
