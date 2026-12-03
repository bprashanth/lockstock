"""Index the test spreadsheets in ../io and ../totalrecall: one line per distinct layout, with the features the
search uses to pick cases (shape, merges, languages, heading kinds). Same bytes or same layout count once.

Usage: .venv/bin/python bench/corpus.py [DIR ...]   -> bench/out/corpus.jsonl
"""
import hashlib
import json
import re
import signal
import sys
import time
from pathlib import Path

import common  # noqa: F401  (puts io and the gateway on sys.path)
from lib import filekit as fk

SKIP = re.compile(r'/(\.git|\.venv[^/]*|site-packages|node_modules|\.claude/worktrees|__pycache__|dist|build)/')
HEAD_KINDS = {
    'name': r'\bname\b|naam|नाम|नाव|பெயர்|ಹೆಸರು|respondent|beneficiary|farmer',
    'phone': r'phone|mobile|contact|मोबाईल|फोन|whatsapp',
    'id': r'aadhaa?r|\bpan\b|ifsc|upi|voter|ration|\bid\b|_id\b',
    'place': r'village|gaon|गाव|गांव|block|district|taluk|address|पत्ता',
    'date': r'date|dob|birth|time|year',
    'geo': r'\blat|\blon|gps|coord',
    'money': r'income|amount|salary|expense|\brs\b|₹|cost|price',
    'free_text': r'remark|note|comment|feedback|observation|description',
}


class Timeout(Exception):
    pass


def _alarm(*_):
    raise Timeout()


def features(path):
    sheets, _ = fk.raw_sheets(str(path))
    cols = [str(c) for df in sheets.values() for c in df.columns]
    merged = 0
    if path.suffix.lower() in ('.xlsx', '.xlsm'):
        import openpyxl
        try:
            wb = openpyxl.load_workbook(path, read_only=False)
            merged = sum(len(ws.merged_cells.ranges) for ws in wb.worksheets)
        except Exception:  # noqa: BLE001
            merged = -1
    joined = ' | '.join(cols).lower()
    return {
        'sheets': len(sheets), 'rows': sum(len(df) for df in sheets.values()),
        'cols': len(cols), 'max_cols': max((len(df.columns) for df in sheets.values()), default=0),
        'merged': merged,
        'non_ascii_heads': round(sum(1 for c in cols if re.search(r'[^\x00-\x7f]', c)) / max(1, len(cols)), 2),
        'composed_heads': sum(1 for c in cols if ' / ' in c),
        'generic_heads': sum(1 for c in cols if re.fullmatch(r'(col(umn)?|unnamed|field)[\s_:]*\d+', c.strip(), re.I)),
        'kinds': sorted(k for k, rx in HEAD_KINDS.items() if re.search(rx, joined)),
        'layout': hashlib.sha256('|'.join(f'{k}:{",".join(map(str, df.columns))}'
                                          for k, df in sorted(sheets.items())).encode()).hexdigest()[:12],
    }


def main(dirs):
    out = Path(__file__).parent / 'out' / 'corpus.jsonl'
    seen_bytes, seen_layout, n = set(), set(), 0
    signal.signal(signal.SIGALRM, _alarm)
    with out.open('w') as f:
        for d in dirs:
            for p in sorted(Path(d).resolve().rglob('*')):
                if p.suffix.lower() not in ('.xlsx', '.xlsm', '.csv') or p.name.startswith('~$') or SKIP.search(str(p)):
                    continue
                try:
                    if p.stat().st_size > 20_000_000 or p.stat().st_size == 0:
                        continue
                    h = hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError:
                    continue
                if h in seen_bytes:
                    continue
                seen_bytes.add(h)
                t0 = time.perf_counter()
                signal.alarm(30)
                try:
                    feat = features(p)
                    err = None
                except Timeout:
                    feat, err = {}, 'timeout reading'
                except Exception as e:  # noqa: BLE001
                    feat, err = {}, f'{type(e).__name__}: {str(e)[:100]}'
                finally:
                    signal.alarm(0)
                if feat.get('layout') in seen_layout:
                    continue
                if feat:
                    seen_layout.add(feat['layout'])
                rec = {'path': str(p), 'sha': h[:16], 'bytes': p.stat().st_size,
                       'read_ms': round((time.perf_counter() - t0) * 1000), **feat, **({'error': err} if err else {})}
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
                n += 1
    print(n, 'distinct layouts ->', out)


if __name__ == '__main__':
    main(sys.argv[1:] or [str(Path(__file__).resolve().parents[2] / 'io'),
                          str(Path(__file__).resolve().parents[2] / 'totalrecall')])
