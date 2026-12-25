#!/usr/bin/env python3
"""Phase 3: Deterministic numeric/label/SQL/dashboard grader + failure taxonomy.

Reads:
  benchmarks/out/local-vs-redacted/cases.jsonl
  benchmarks/out/local-vs-redacted/checkpoints/<model>/<case_id>.json

Writes:
  benchmarks/out/local-vs-redacted/grades.jsonl
  benchmarks/out/local-vs-redacted/summary.json
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / 'benchmarks' / 'out' / 'local-vs-redacted'

WORDS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve'.split())}

PLAYWRIGHT_CHECK_SCRIPT = r"""
import json, sys, tempfile, threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

html_path = Path(sys.argv[1])
data_map = json.loads(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else {}
html_text = html_path.read_text(encoding='utf-8', errors='replace')
page_errors = []
console_errors = []
body_text = ''
svg_or_canvas = 0
table_rows = 0

with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    (tdp / 'index.html').write_text(html_text, encoding='utf-8')
    if data_map:
        (tdp / 'data').mkdir(exist_ok=True)
        for ds_id, payload in data_map.items():
            (tdp / 'data' / f'{ds_id}.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    class Quiet(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=td, **kw)
        def log_message(self, *a): pass
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Quiet)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.on('pageerror', lambda e: page_errors.append(str(e)[:200]))
            page.on('console', lambda m: console_errors.append(m.text[:200]) if m.type == 'error' else None)
            page.goto(f'http://127.0.0.1:{port}/index.html', wait_until='networkidle', timeout=15000)
            page.wait_for_timeout(600)
            body_text = page.inner_text('body')
            svg_or_canvas = page.locator('svg, canvas').count()
            table_rows = page.locator('table tr').count()
            browser.close()
    finally:
        srv.shutdown()

print(json.dumps({
    'page_errors': page_errors,
    'console_errors': console_errors,
    'body_len': len(body_text),
    'body_text': body_text[:15000],
    'svg_or_canvas': svg_or_canvas,
    'table_rows': table_rows,
}, ensure_ascii=False))
"""


def extract_numbers(text: str) -> list[float]:
    if not text:
        return []
    t = re.sub(r'(?<=\d)[\u00a0\u202f\u2009](?=\d{3}\b)', '', text)
    t = t.replace(',', '').replace('₹', ' ')
    nums = []
    for m in re.finditer(r'(-?\d+(?:\.\d+)?)\s*(crores?|cr\b|lakhs?|lacs?|millions?|m\b|k\b)?', t, re.I):
        try:
            v = float(m.group(1))
        except ValueError:
            continue
        nums.append(v)
        unit = (m.group(2) or '').lower()
        if unit.startswith('cr'):
            nums.append(v * 1e7)
            nums.append(v * 100.0)  # also in lakhs
        elif unit.startswith(('lakh', 'lac')):
            nums.append(v * 1e5)
        elif unit.startswith('million') or unit == 'm':
            nums.append(v * 1e6)
        elif unit == 'k':
            nums.append(v * 1e3)
    for w in re.findall(r'\b[a-z]+\b', t.casefold()):
        if w in WORDS:
            nums.append(float(WORDS[w]))
    return nums


def match_number(nums: list[float], target: float, tol: float) -> bool:
    eff_tol = max(tol, 0.5 if float(target).is_integer() and tol > 0 else 0.0)
    if tol == 0.0:
        eff_tol = 1e-6
    return any(abs(x - target) <= eff_tol for x in nums)


def match_label(text: str, label: str) -> bool:
    if not text or not label:
        return False
    if label.casefold() in text.casefold():
        return True
    # Digits-only fallback for phone numbers (e.g. "+91 98111 10007" vs "9811110007")
    digits = re.sub(r'\D', '', label)
    if len(digits) >= 8 and digits in re.sub(r'\D', '', text):
        return True
    return False


def _resolve_artifact_path(p_str: str | None) -> str | None:
    if not p_str:
        return None
    if Path(p_str).exists():
        return p_str
    if '/bench/out/' in p_str:
        alt = p_str.replace('/bench/out/', '/benchmarks/out/', 1)
        if Path(alt).exists():
            return alt
    return p_str


def check_dashboard_and_export(case: dict, ckpt: dict, use_playwright: bool = True) -> dict:
    spec = case.get('dashboard_spec') or {}
    res = {
        'publish_ok': False,
        'html_valid': False,
        'no_broken_fetch': False,
        'no_external_cdn': False,
        'playwright_ok': None,
        'playwright_errors': [],
        'dom_has_expected': False,
        'export_ok': None,
        'export_rows': None,
        'dashboard_score': 0.0,
    }
    html_p_str = _resolve_artifact_path(ckpt.get('mini_restored_html_path') or ckpt.get('mini_html_path'))
    html_text = ''
    dom_text = ''
    if html_p_str and Path(html_p_str).exists():
        html_text = Path(html_p_str).read_text(encoding='utf-8', errors='replace')
        res['publish_ok'] = True
        res['html_valid'] = bool(len(html_text) > 200 and re.search(r'<(html|body|div|script|table|svg|canvas)\b', html_text, re.I))
        # Check ./data/ fetches
        ds_ids = set(ckpt.get('mini_datasets') or [])
        refs = re.findall(r'\./data/([A-Za-z0-9_.-]+)\.json', html_text)
        res['no_broken_fetch'] = all(r in ds_ids for r in refs)
        # Check external CDN links (CSP blocks external scripts/stylesheets)
        ext_cdn = re.findall(r'<(?:script|link)[^>]+(?:src|href)=["\']https?://', html_text, re.I)
        res['no_external_cdn'] = len(ext_cdn) == 0

        if use_playwright and res['html_valid']:
            # If the mini fetches ./data/<ds>.json, materialize real data JSON matching ioservice.handle_public
            data_map = {}
            if ds_ids and refs:
                try:
                    sys.path.insert(0, str(ROOT))
                    sys.path.insert(0, str(ROOT / 'gateway'))
                    import ioservice
                    ws_root = Path(html_p_str).parents[2]
                    ws = ioservice.Workspace(ws_root)
                    for dsid in ds_ids:
                        if dsid in refs:
                            payload = {}
                            for sheet in ws._split(dsid, ws.sheets(dsid)):
                                tname = ioservice.table_name(sheet)
                                payload[tname] = ws.query(dsid, f'SELECT * FROM "{tname}"', mask=False, limit=ioservice.FULL_ROWS)
                            data_map[dsid] = payload
                except Exception:
                    data_map = {}
            try:
                proc = subprocess.run(
                    ['/usr/bin/python3', '-c', PLAYWRIGHT_CHECK_SCRIPT, html_p_str, json.dumps(data_map, ensure_ascii=False)],
                    capture_output=True, text=True, timeout=30,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    pw = json.loads(proc.stdout.strip().splitlines()[-1])
                    errs = (pw.get('page_errors') or []) + (pw.get('console_errors') or [])
                    res['playwright_errors'] = errs[:5]
                    res['playwright_ok'] = (len(errs) == 0 and pw.get('body_len', 0) > 40)
                    dom_text = pw.get('body_text') or ''
                else:
                    res['playwright_ok'] = False
                    res['playwright_errors'] = [(proc.stderr or 'playwright failed')[:200]]
            except Exception as e:
                res['playwright_ok'] = False
                res['playwright_errors'] = [str(e)[:200]]

    combined_ui = (dom_text + '\n' + html_text)
    ui_nums = extract_numbers(combined_ui)
    num_hits = sum(match_number(ui_nums, e['value'], e.get('tol', 0.0)) for e in case['expected_numbers'])
    lbl_hits = sum(match_label(combined_ui, lb) for lb in (spec.get('html_must_contain_any') or case['expected_labels']))
    res['dom_has_expected'] = bool(
        (not case['expected_numbers'] or num_hits >= max(1, len(case['expected_numbers']) // 2))
        and (not (spec.get('html_must_contain_any') or case['expected_labels']) or lbl_hits >= 1)
    )

    if spec.get('require_export'):
        exp_p_str = _resolve_artifact_path(ckpt.get('export_path'))
        if exp_p_str and Path(exp_p_str).exists():
            try:
                import openpyxl
                wb = openpyxl.load_workbook(exp_p_str, read_only=True, data_only=True)
                ws = wb.active
                nrows = max(0, sum(1 for _ in ws.iter_rows(values_only=True)) - 1)
                wb.close()
                res['export_rows'] = nrows
                lo = spec.get('export_min_rows', 1)
                hi = spec.get('export_max_rows', 100000)
                res['export_ok'] = (lo <= nrows <= hi)
            except Exception:
                res['export_ok'] = False
        else:
            res['export_ok'] = False

    # Compute dashboard_score across applicable checks
    checks = [
        res['publish_ok'],
        res['html_valid'],
        res['no_broken_fetch'],
        res['no_external_cdn'],
        res['dom_has_expected'],
    ]
    if res['playwright_ok'] is not None:
        checks.append(bool(res['playwright_ok']))
    if spec.get('require_export'):
        checks.append(bool(res['export_ok']))
    res['dashboard_score'] = round(sum(1 for x in checks if x) / len(checks), 3) if checks else 0.0
    return res


def classify_failures(case: dict, ckpt: dict, num_results: list[dict], lbl_results: list[dict], dash_res: dict | None) -> list[str]:
    tags = []
    mt = ckpt.get('metrics') or {}
    trace = ckpt.get('tool_trace') or []
    err = str(ckpt.get('error') or '')
    stop = str(mt.get('stop_reason') or '')
    final_text = ckpt.get('final_text') or ''

    if stop in ('max_tokens', 'timeout', 'max_steps') or 'timeout' in err.lower() or 'max_tokens' in err.lower():
        tags.append('truncation_or_timeout')
    if (
        ('http ' in err.lower() and 'timeout' not in err.lower())
        or 'incomplete' in err.lower()
        or 'tool_call' in err.lower()
        or mt.get('tool_format_errors', 0) > 0
        or (mt.get('tool_calls', 0) == 0 and ckpt.get('status') == 'ok')
    ):
        tags.append('tool_format_error')
    if mt.get('loop_breaker_triggers', 0) > 0 or (mt.get('tool_calls', 0) > 0 and mt.get('tool_errors', 0) / max(1, mt.get('tool_calls', 1)) >= 0.4):
        tags.append('sql_error_or_loop')
    if dash_res is not None and dash_res['dashboard_score'] < 0.85:
        tags.append('dashboard_broken')

    all_hit = all(r['hit'] for r in num_results) and all(r['hit'] for r in lbl_results)
    if not all_hit:
        # Check if SQL was never run
        exec_calls = [t for t in trace if t.get('tool') == 'io_execute' and not t.get('is_error')]
        if not exec_calls and ckpt.get('status') == 'ok':
            tags.append('hallucinated_number')
        # Check redaction loss on redacted arm
        if ckpt.get('arm') == 'redacted' and case['category'] == 'pii_column_query':
            tags.append('redaction_loss')
        elif ckpt.get('arm') == 'redacted' and re.search(r'\b(NAME|PLACE|PHONE|EMAIL|VALUE|ID)_\d{3,}\b', final_text):
            tags.append('redaction_loss')
        elif case['category'] == 'messy_cleaning':
            tags.append('cleaning_miss')
        elif not tags:
            tags.append('sql_error_or_loop' if mt.get('tool_errors', 0) > 0 else 'cleaning_miss')
    return sorted(set(tags))


def grade_one(case: dict, ckpt: dict, use_playwright: bool = True) -> dict:
    final_text = ckpt.get('final_text') or ''
    nums = extract_numbers(final_text)

    # For dashboard cases, also check DOM/HTML text for numbers & labels if not repeated in short reply
    dash_res = None
    search_text = final_text
    if case['category'] == 'dashboard_export':
        dash_res = check_dashboard_and_export(case, ckpt, use_playwright=use_playwright)
        html_p = _resolve_artifact_path(ckpt.get('mini_restored_html_path') or ckpt.get('mini_html_path'))
        if html_p and Path(html_p).exists():
            search_text = final_text + '\n' + Path(html_p).read_text(encoding='utf-8', errors='replace')
            nums = extract_numbers(search_text)

    num_results = []
    for e in case['expected_numbers']:
        hit = match_number(nums, e['value'], e.get('tol', 0.0))
        num_results.append({'name': e['name'], 'expected': e['value'], 'tol': e.get('tol', 0.0), 'hit': hit})

    lbl_results = []
    for lb in case['expected_labels']:
        hit = match_label(search_text, lb)
        lbl_results.append({'label': lb, 'hit': hit})

    total_items = len(num_results) + len(lbl_results)
    hit_items = sum(r['hit'] for r in num_results) + sum(r['hit'] for r in lbl_results)
    analytical_score = (hit_items / total_items) if total_items else 1.0

    if case['category'] == 'dashboard_export' and dash_res is not None:
        partial_score = round(0.5 * analytical_score + 0.5 * dash_res['dashboard_score'], 3)
        strict_pass = int(
            ckpt.get('status') == 'ok'
            and analytical_score == 1.0
            and dash_res['publish_ok']
            and dash_res['html_valid']
            and dash_res['no_broken_fetch']
            and dash_res['no_external_cdn']
            and (dash_res['playwright_ok'] is not False)
            and (dash_res['export_ok'] is not False)
        )
    else:
        partial_score = round(analytical_score, 3)
        strict_pass = int(ckpt.get('status') == 'ok' and analytical_score == 1.0)

    failure_tags = [] if strict_pass else classify_failures(case, ckpt, num_results, lbl_results, dash_res)
    mt = ckpt.get('metrics') or {}
    priv = ckpt.get('privacy')
    return {
        'case_id': case['case_id'],
        'category': case['category'],
        'model_label': ckpt['model_label'],
        'model_slug': ckpt['model_slug'],
        'arm': ckpt['arm'],
        'status': ckpt.get('status'),
        'error': ckpt.get('error'),
        'strict_pass': strict_pass,
        'partial_score': partial_score,
        'analytical_score': round(analytical_score, 3),
        'dashboard_score': dash_res['dashboard_score'] if dash_res else None,
        'dashboard_details': dash_res,
        'num_results': num_results,
        'lbl_results': lbl_results,
        'failure_tags': failure_tags,
        'hidden_column_count': ckpt.get('hidden_column_count', 0),
        'wire_leaks': len((priv or {}).get('wire_leaks') or []) if priv is not None else None,
        'wire_captures': (priv or {}).get('wire_captures') if priv is not None else None,
        'metrics': mt,
    }


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (k - f) * (s[c] - s[f])


def aggregate(grades: list[dict]) -> dict:
    by_model = defaultdict(list)
    by_model_cat = defaultdict(lambda: defaultdict(list))
    for g in grades:
        by_model[g['model_label']].append(g)
        by_model_cat[g['model_label']][g['category']].append(g)

    models_summary = {}
    for m, rows in sorted(by_model.items()):
        n = len(rows)
        ok_rows = [r for r in rows if r['status'] == 'ok']
        dash_rows = [r for r in rows if r['category'] == 'dashboard_export']
        walls = [float((r['metrics'] or {}).get('wall_seconds') or 0.0) for r in rows]
        t_calls = sum(int((r['metrics'] or {}).get('tool_calls') or 0) for r in rows)
        t_errs = sum(int((r['metrics'] or {}).get('tool_errors') or 0) for r in rows)
        loops = sum(int((r['metrics'] or {}).get('loop_breaker_triggers') or 0) for r in rows)
        in_tok = sum(int((r['metrics'] or {}).get('input_tokens') or 0) for r in rows)
        cache_tok = sum(int((r['metrics'] or {}).get('cache_read_tokens') or 0) for r in rows)
        out_tok = sum(int((r['metrics'] or {}).get('output_tokens') or 0) for r in rows)
        think_tok = sum(int((r['metrics'] or {}).get('thinking_tokens') or 0) for r in rows)
        cost = sum(float((r['metrics'] or {}).get('cost_usd') or 0.0) for r in rows)
        leaks = [r['wire_leaks'] for r in rows if r['wire_leaks'] is not None]
        tag_counts = Counter(t for r in rows for t in (r.get('failure_tags') or []))

        cats = {}
        for cat, crows in sorted(by_model_cat[m].items()):
            cats[cat] = {
                'n': len(crows),
                'strict_pass_n': sum(r['strict_pass'] for r in crows),
                'strict_pass_pct': round(100.0 * sum(r['strict_pass'] for r in crows) / len(crows), 1),
                'mean_partial': round(statistics.mean(r['partial_score'] for r in crows), 3),
                'median_wall_s': round(statistics.median(float((r['metrics'] or {}).get('wall_seconds') or 0.0) for r in crows), 1),
            }

        models_summary[m] = {
            'arm': rows[0]['arm'],
            'model_slug': rows[0]['model_slug'],
            'n_cases': n,
            'n_ok': len(ok_rows),
            'strict_pass_n': sum(r['strict_pass'] for r in rows),
            'strict_pass_pct': round(100.0 * sum(r['strict_pass'] for r in rows) / n, 1),
            'mean_partial_score': round(statistics.mean(r['partial_score'] for r in rows), 3),
            'dashboard_pass_n': sum(r['strict_pass'] for r in dash_rows),
            'dashboard_n': len(dash_rows),
            'dashboard_mean_score': round(statistics.mean(r['dashboard_score'] for r in dash_rows), 3) if dash_rows else None,
            'median_wall_s': round(statistics.median(walls), 1) if walls else 0.0,
            'p90_wall_s': round(percentile(walls, 0.90), 1) if walls else 0.0,
            'total_tool_calls': t_calls,
            'avg_tool_calls': round(t_calls / n, 2),
            'total_tool_errors': t_errs,
            'tool_error_rate_pct': round(100.0 * t_errs / t_calls, 1) if t_calls else 0.0,
            'loop_breaker_triggers': loops,
            'total_input_tokens': in_tok,
            'total_cache_read_tokens': cache_tok,
            'total_output_tokens': out_tok,
            'total_thinking_tokens': think_tok,
            'avg_thinking_tokens': round(think_tok / n, 0),
            'total_cost_usd': round(cost, 4),
            'cost_per_query_usd': round(cost / n, 5),
            'total_wire_leaks': sum(leaks) if leaks else None,
            'failure_tags': dict(tag_counts),
            'by_category': cats,
        }
    return {'models': models_summary, 'total_graded': len(grades)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(OUT_DIR))
    ap.add_argument('--no-playwright', action='store_true')
    args = ap.parse_args()
    out_dir = Path(args.out)

    cases = {
        c['case_id']: c
        for c in (json.loads(line) for line in (out_dir / 'cases.jsonl').read_text(encoding='utf-8').splitlines() if line.strip())
    }
    grades = []
    for p in sorted((out_dir / 'checkpoints').glob('*/*.json')):
        ckpt = json.loads(p.read_text(encoding='utf-8'))
        cid = ckpt['case_id']
        if cid not in cases:
            continue
        grades.append(grade_one(cases[cid], ckpt, use_playwright=not args.no_playwright))

    with (out_dir / 'grades.jsonl').open('w', encoding='utf-8') as f:
        for g in grades:
            f.write(json.dumps(g, ensure_ascii=False) + '\n')

    summary = aggregate(grades)
    (out_dir / 'summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')

    print(f'Graded {len(grades)} runs -> {out_dir / "summary.json"}')
    for m, s in summary['models'].items():
        print(
            f"  {m:18s} ({s['arm']:10s}) strict={s['strict_pass_n']:2d}/{s['n_cases']} ({s['strict_pass_pct']:5.1f}%) "
            f"partial={s['mean_partial_score']:.3f} med={s['median_wall_s']:5.1f}s "
            f"sql_err={s['tool_error_rate_pct']:4.1f}% cost=${s['total_cost_usd']:.4f} leaks={s['total_wire_leaks']}"
        )


if __name__ == '__main__':
    main()
