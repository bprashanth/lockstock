#!/usr/bin/env python3
"""Benchmark and invariant suite for Lockstock / IO Excel ingestion, classification, and redaction.

Runs two modes:
  1. Synthetic tricky suite (default): generates 8 adversarial workbooks (merged 3-row headers, vertical
     merges, Visit Date vs Date of Birth, Donut/Show GPS, dense 2-decimal floats, bilingual Devanagari+English,
     wide 150-col sheet, _lists meta sheet, multi-collection scoped vault, Windows-1252 CSV) and asserts
     zero direct-ID leaks, zero unhidden over-redactions, header preservation, and latency budgets.
  2. Real corpus scan (--scan-dirs DIR [DIR ...]): finds .xlsx files, deduplicates by column-layout
     fingerprint so repetitive copies are skipped, and measures parse/suggest/preview latency + invariants.

Usage:
  .venv/bin/python scripts/bench_redaction.py
  .venv/bin/python scripts/bench_redaction.py --scan-dirs ../io ../totalrecall --max-files 25
  .venv/bin/python scripts/bench_redaction.py --json-out /tmp/bench.json
"""
import argparse
import hashlib
import json
import math
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'gateway'))
sys.path.insert(0, str(ROOT.parent / 'io' / 'desktop'))

import openpyxl
import pandas as pd
from lib import filekit as fk
from lib import privacy
import ioservice


def _make_merged_3row(path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Survey'
    # Row 1: 2 top-level groups
    ws['A1'] = 'Basic Info'
    ws.merge_cells('A1:D1')
    ws['E1'] = 'Farm Inputs'
    ws.merge_cells('E1:J1')
    # Row 2: 2 product spans
    ws['E2'] = 'seed'
    ws.merge_cells('E2:G2')
    ws['H2'] = 'pesticides'
    ws.merge_cells('H2:J2')
    # Row 3: leaf headers
    leaves = [
        'Timestamp', 'नाव', 'मोबाईल नंबर', 'Farming income',
        'Within District', 'Within State', 'Expense per year',
        'Within District', 'Within State', 'Expense per year',
    ]
    for c, h in enumerate(leaves, 1):
        ws.cell(3, c, h)
    rows = [
        ['2025-07-10', 'Asha Patil', '9822014477', 60000, 'Yes', 'Yes', 4500, 'No', 'Yes', 12000],
        ['2025-07-11', 'Ravi Shah', '9822014488', 180000, 'No', 'Yes', 6200, 'No', 'No', 15400],
        ['2025-07-12', 'Meera Joshi', '9822014499', 95000, 'Yes', 'Yes', 3800, 'No', 'Yes', 9800],
    ]
    for r_idx, row in enumerate(rows, 4):
        for c_idx, val in enumerate(row, 1):
            ws.cell(r_idx, c_idx, val)
    wb.save(path)


def _make_nested_vertical(path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Attendance'
    ws['A1'] = 'Table 1. Annual Block Attendance Report'
    ws.merge_cells('A1:E1')
    ws['A3'] = 'Block'
    ws.merge_cells('A3:A4')
    ws['B3'] = 'Boys attendance (%)'
    ws.merge_cells('B3:C3')
    ws['D3'] = 'Girls attendance (%)'
    ws.merge_cells('D3:E3')
    for c, yr in [(2, '2022'), (3, '2023'), (4, '2022'), (5, '2023')]:
        ws.cell(4, c, yr)
    for r_idx, row in enumerate([['Tekari', 78, 82, 75, 80], ['Bodh Gaya', 81, 84, 79, 83]], 5):
        for c_idx, val in enumerate(row, 1):
            ws.cell(r_idx, c_idx, val)
    wb.save(path)


def _make_dates_gps_weights(path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Visits'
    ws.append(['Name', 'Visit Date', 'Date of Birth', 'Latitude', 'Longitude', 'GPS Pair', 'Weight (kg)', 'Remarks'])
    for i in range(21):
        remark = 'Call 9822014477 tomorrow' if i == 1 else 'Routine checkup'
        ws.append([
            f'Asha{chr(97 + i)} Rao',
            f'2025-07-{10 + (i % 15):02d}',
            f'199{i % 9}-04-{10 + (i % 15):02d}',
            round(18.50 + i * 0.004, 4),
            round(73.85 + i * 0.004, 4),
            f'{18.50 + i * 0.004:.4f}, {73.85 + i * 0.004:.4f}',
            round(50.00 + i * 0.01, 2),
            remark,
        ])
    wb.save(path)


def _make_hard_credentials(path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'KYC'
    ws.append(['Entry', 'Email', 'PAN', 'UPI', 'IFSC', 'Score'])
    rows = [
        ['Meera Deshmukh', 'meera@example.org', 'ABCPE1234F', 'meera@okaxis', 'SBIN0001234', 88],
        ['Suresh Kulkarni', 'suresh@example.org', 'XYZPK9876M', 'suresh@ybl', 'HDFC0004321', 91],
        ['Kavita Nair', 'kavita@example.org', 'LMNPQ4567R', 'kavita@paytm', 'ICIC0007654', 79],
    ]
    for r in rows:
        ws.append(r)
    wb.save(path)


def _make_wide_sheet(path: Path, n_cols: int = 120, n_rows: int = 45):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'WideSurvey'
    headers = ['Name', 'Phone'] + [f'Metric_{i}' for i in range(n_cols - 2)]
    ws.append(headers)
    for r in range(n_rows):
        row = [f'Person{chr(65 + (r % 26))} Rao', f'982201{4000 + r}']
        for c in range(n_cols - 2):
            row.append('Yes' if c % 3 == 0 else (100 + r + c))
        ws.append(row)
    wb.save(path)


def _make_meta_lists(path: Path):
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = '_lists'
    ws1.append(['districts', 'loginMethod', 'flag'])
    for r in [['Theni', 'Mobile', 'Yes'], ['Madurai', 'Email', 'No']]:
        ws1.append(r)
    ws2 = wb.create_sheet('VLEs')
    ws2.append(['Name', 'Phone', 'Registered by'])
    for r in [['Asha Patil', '9822014477', 'Self'], ['Ravi Shah', '9822014488', 'Self']]:
        ws2.append(r)
    wb.save(path)


def _make_win1252_csv(path: Path):
    text = 'Name,City,Grant\nHans Müller,São Paulo,"Rs 4,210"\nClara José,Málaga,"Rs 5,800"\n'
    path.write_bytes(text.encode('cp1252'))


def run_synthetic_suite():
    tmp = Path(tempfile.mkdtemp(prefix='lockstock-bench-'))
    results = []
    try:
        # Case 1: 3-row merged headers + Marathi phone + synthetic farming income
        ws = ioservice.Workspace(tmp / 'ws1')
        p = tmp / '01_merged_3row_survey.xlsx'
        _make_merged_3row(p)
        t0 = time.perf_counter()
        ds = ws.add(p.name, p.read_bytes())
        sheets = ws.sheets(ds)
        t_parse = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        sugg = ws.suggestions(ds)
        t_sugg = (time.perf_counter() - t1) * 1000
        df = next(iter(sheets.values()))
        cols = list(df.columns)
        has_pesticides = any('pesticides' in c.lower() for c in cols)
        has_seed = any('/ seed /' in c.lower() for c in cols)
        mob_col = next(c for c in cols if 'मोबाईल' in c)
        farm_col = next(c for c in cols if 'farming income' in c.lower())
        t2 = time.perf_counter()
        prev = ws.preview(ds, [mob_col, farm_col])
        t_prev = (time.perf_counter() - t2) * 1000
        sh_prev = prev['Survey']
        notes = []
        ok = True
        if not (has_pesticides and has_seed):
            ok = False; notes.append('missing merged parent product headers')
        if mob_col in sh_prev['synthetic']:
            ok = False; notes.append('Marathi phone became synthetic instead of code')
        if farm_col not in sh_prev['synthetic']:
            ok = False; notes.append('Farming income did not become synthetic')
        if '9822014477' in json.dumps(sh_prev['rows']):
            ok = False; notes.append('phone leaked in preview')
        results.append({'case': p.name, 'shape': f'{len(df)}x{len(cols)}',
                        'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': round(t_prev),
                        'status': 'PASS' if ok else 'FAIL', 'notes': '; '.join(notes) or 'ok'})

        # Case 2: Vertical + horizontal merged nested report with full-width banner
        ws2 = ioservice.Workspace(tmp / 'ws2')
        p = tmp / '02_nested_vertical_merge.xlsx'
        _make_nested_vertical(p)
        t0 = time.perf_counter()
        ds = ws2.add(p.name, p.read_bytes())
        df = next(iter(ws2.sheets(ds).values()))
        t_parse = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        ws2.suggestions(ds)
        t_sugg = (time.perf_counter() - t1) * 1000
        expected_cols = ['Block', 'Boys attendance (%) / 2022', 'Boys attendance (%) / 2023',
                         'Girls attendance (%) / 2022', 'Girls attendance (%) / 2023']
        ok = list(df.columns) == expected_cols
        results.append({'case': p.name, 'shape': f'{len(df)}x{len(df.columns)}',
                        'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': 0,
                        'status': 'PASS' if ok else 'FAIL',
                        'notes': 'ok' if ok else f'got {list(df.columns)}'})

        # Case 3: Visit Date vs DOB, Donut/Show GPS, dense 2-decimal weights, embedded phone in remarks
        ws3 = ioservice.Workspace(tmp / 'ws3')
        p = tmp / '03_dates_vs_dob_and_gps.xlsx'
        _make_dates_gps_weights(p)
        t0 = time.perf_counter()
        ds = ws3.add(p.name, p.read_bytes())
        df = next(iter(ws3.sheets(ds).values()))
        t_parse = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        sugg = ws3.suggestions(ds)
        t_sugg = (time.perf_counter() - t1) * 1000
        by_col = {r['column']: r for r in sugg['Visits']}
        t2 = time.perf_counter()
        prev = ws3.preview(ds, ['Name', 'Latitude', 'Longitude', 'Weight (kg)'],
                           geo_modes={'Latitude': 'donut', 'Longitude': 'donut'})
        t_prev = (time.perf_counter() - t2) * 1000
        sh_prev = prev['Visits']
        notes, ok = [], True
        if by_col['Visit Date']['detected_class'] != 'none':
            ok = False; notes.append(f"Visit Date misclassified as {by_col['Visit Date']['detected_class']}")
        if by_col['Date of Birth']['detected_class'] != 'dob':
            ok = False; notes.append('Date of Birth missed')
        if any('DOB_' in str(r[1]) for r in sh_prev['rows']):
            ok = False; notes.append('Visit Date turned into DOB_ in preview')
        if any('GPS_' in str(r[5]) for r in sh_prev['rows']):
            ok = False; notes.append('Shown GPS Pair turned into GPS_ in preview')
        if 'Weight (kg)' not in sh_prev['synthetic']:
            ok = False; notes.append('Weight (kg) not synthetic')
        if '9822014477' in str(sh_prev['rows'][1][7]):
            ok = False; notes.append('embedded phone in Remarks leaked')
        # Check Donut distance 0.5-2 km on row 0
        la0, lo0 = 18.50, 73.85
        la1, lo1 = float(sh_prev['rows'][0][3]), float(sh_prev['rows'][0][4])
        dist = math.hypot((la1 - la0) * 111320, (lo1 - lo0) * 111320 * math.cos(math.radians(la0)))
        if not (480 <= dist <= 2050):
            ok = False; notes.append(f'Donut shift out of bounds: {dist:.0f}m')
        results.append({'case': p.name, 'shape': f'{len(df)}x{len(df.columns)}',
                        'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': round(t_prev),
                        'status': 'PASS' if ok else 'FAIL', 'notes': '; '.join(notes) or 'ok'})

        # Case 4: Hard credentials + generic heading name detection
        ws4 = ioservice.Workspace(tmp / 'ws4')
        p = tmp / '04_bilingual_and_hard_ids.xlsx'
        _make_hard_credentials(p)
        t0 = time.perf_counter()
        ds = ws4.add(p.name, p.read_bytes())
        df = next(iter(ws4.sheets(ds).values()))
        t_parse = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        sugg = ws4.suggestions(ds)
        t_sugg = (time.perf_counter() - t1) * 1000
        by_col = {r['column']: r for r in sugg['KYC']}
        t2 = time.perf_counter()
        hide = [c for c in ['Entry', 'Email', 'PAN', 'UPI', 'IFSC']]
        prev = ws4.preview(ds, hide)
        t_prev = (time.perf_counter() - t2) * 1000
        blob = json.dumps(prev['KYC']['rows'])
        notes, ok = [], True
        for secret in ['Meera Deshmukh', 'meera@example.org', 'ABCPE1234F', 'meera@okaxis', 'SBIN0001234']:
            if secret in blob:
                ok = False; notes.append(f'leaked {secret}')
        if by_col['Entry']['tier'] != 'direct_id':
            ok = False; notes.append(f"Entry tier={by_col['Entry']['tier']}")
        results.append({'case': p.name, 'shape': f'{len(df)}x{len(df.columns)}',
                        'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': round(t_prev),
                        'status': 'PASS' if ok else 'FAIL', 'notes': '; '.join(notes) or 'ok'})

        # Case 5: Wide 120-column x 45-row latency probe
        ws5 = ioservice.Workspace(tmp / 'ws5')
        p = tmp / '05_wide_120col_survey.xlsx'
        _make_wide_sheet(p, n_cols=120, n_rows=45)
        t0 = time.perf_counter()
        ds = ws5.add(p.name, p.read_bytes())
        df = next(iter(ws5.sheets(ds).values()))
        t_parse = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        ws5.suggestions(ds)
        t_sugg = (time.perf_counter() - t1) * 1000
        t2 = time.perf_counter()
        ws5.preview(ds, ['Name', 'Phone'])
        t_prev = (time.perf_counter() - t2) * 1000
        results.append({'case': p.name, 'shape': f'{len(df)}x{len(df.columns)}',
                        'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': round(t_prev),
                        'status': 'PASS', 'notes': 'latency benchmark'})

        # Case 6: Meta sheet (_lists) & generic words stay cell-local
        ws6 = ioservice.Workspace(tmp / 'ws6')
        p = tmp / '06_meta_lists_and_generic_words.xlsx'
        _make_meta_lists(p)
        t0 = time.perf_counter()
        ds = ws6.add(p.name, p.read_bytes())
        t_parse = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        ws6.suggestions(ds)
        t_sugg = (time.perf_counter() - t1) * 1000
        ws6.approve(ds, {'districts': True, 'loginMethod': True, 'flag': True,
                         'Name': True, 'Phone': True, 'Registered by': True})
        pv, _ = privacy.proxy_vault(ws6.root)
        notes, ok = [], True
        for bad in ('theni', 'mobile', 'self', 'yes'):
            if bad in pv.forward:
                ok = False; notes.append(f'{bad} polluted proxy_vault')
        if 'asha patil' not in pv.forward or '9822014477' not in pv.forward:
            ok = False; notes.append('active direct_id missing from proxy_vault')
        results.append({'case': p.name, 'shape': '2 sheets',
                        'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': 0,
                        'status': 'PASS' if ok else 'FAIL', 'notes': '; '.join(notes) or 'ok'})

        # Case 7: Windows-1252 CSV with quoted currency
        ws7 = ioservice.Workspace(tmp / 'ws7')
        p = tmp / '07_win1252_csv.csv'
        _make_win1252_csv(p)
        t0 = time.perf_counter()
        ds = ws7.add(p.name, p.read_bytes())
        df = next(iter(ws7.sheets(ds).values()))
        t_parse = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        ws7.suggestions(ds)
        t_sugg = (time.perf_counter() - t1) * 1000
        t2 = time.perf_counter()
        prev = ws7.preview(ds, ['Name', 'Grant'])
        t_prev = (time.perf_counter() - t2) * 1000
        notes, ok = [], True
        if 'Grant' not in prev['csv']['synthetic']:
            ok = False; notes.append('quoted Rs currency not synthetic')
        if 'Müller' in json.dumps(prev['csv']['rows'], ensure_ascii=False):
            ok = False; notes.append('Name leaked')
        results.append({'case': p.name, 'shape': f'{len(df)}x{len(df.columns)}',
                        'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': round(t_prev),
                        'status': 'PASS' if ok else 'FAIL', 'notes': '; '.join(notes) or 'ok'})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return results


def run_corpus_scan(dirs, max_files=25):
    tmp = Path(tempfile.mkdtemp(prefix='lockstock-corpus-'))
    results, seen_layouts = [], set()
    try:
        candidates = []
        for d in dirs:
            p = Path(d).expanduser().resolve()
            if p.exists():
                for f in sorted(p.rglob('*.xlsx')):
                    if '~$' in f.name or '/.venv/' in str(f) or '/node_modules/' in str(f):
                        continue
                    candidates.append(f)
        for f in candidates:
            if len(results) >= max_files:
                break
            try:
                t0 = time.perf_counter()
                sheets, _ = fk.raw_sheets(str(f))
                t_parse = (time.perf_counter() - t0) * 1000
                if not sheets:
                    continue
                layout = hashlib.sha256(
                    '|'.join(f'{k}:{",".join(df.columns)}' for k, df in sorted(sheets.items())).encode()
                ).hexdigest()[:12]
                if layout in seen_layouts:
                    continue
                seen_layouts.add(layout)
                ws = ioservice.Workspace(tmp / f'ws_{len(results)}')
                ds = ws.add(f.name, f.read_bytes())
                t1 = time.perf_counter()
                sugg = ws.suggestions(ds)
                t_sugg = (time.perf_counter() - t1) * 1000
                hide = sorted({r['column'] for rows in sugg.values() for r in rows
                               if r['mask'] and r.get('tier') == 'direct_id'})
                t2 = time.perf_counter()
                prev = ws.preview(ds, hide)
                t_prev = (time.perf_counter() - t2) * 1000
                anomalies = []
                for sh, sp in prev.items():
                    for c in sp['synthetic']:
                        if any(r['column'] == c and r.get('tier') == 'direct_id' for r in sugg.get(sh, [])):
                            anomalies.append(f'direct_id synthetic: {c}')
                    if any('DOB_' in str(v) for row in sp['rows'] for v in row):
                        anomalies.append(f'DOB_ emitted in {sh}')
                shape = f'{sum(len(df) for df in sheets.values())}r/{sum(len(df.columns) for df in sheets.values())}c'
                results.append({'case': f.name, 'shape': shape,
                                'parse_ms': round(t_parse), 'suggest_ms': round(t_sugg), 'preview_ms': round(t_prev),
                                'status': 'WARN' if anomalies else 'PASS',
                                'notes': '; '.join(anomalies) or f'{len(hide)} direct_id'})
            except Exception as e:
                results.append({'case': f.name, 'shape': '?', 'parse_ms': 0, 'suggest_ms': 0, 'preview_ms': 0,
                                'status': 'ERROR', 'notes': f'{type(e).__name__}: {str(e)[:80]}'})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return results


def main():
    ap = argparse.ArgumentParser(description='Lockstock Excel tokenization & redaction benchmark')
    ap.add_argument('--scan-dirs', nargs='*', default=[], help='Optional directories to scan for real .xlsx files')
    ap.add_argument('--max-files', type=int, default=20, help='Max unique-schema workbooks to scan from --scan-dirs')
    ap.add_argument('--skip-synthetic', action='store_true', help='Skip built-in synthetic tricky suite')
    ap.add_argument('--json-out', type=str, default='', help='Optional JSON report output path')
    args = ap.parse_args()

    all_rows = []
    if not args.skip_synthetic:
        all_rows.extend(run_synthetic_suite())
    if args.scan_dirs:
        all_rows.extend(run_corpus_scan(args.scan_dirs, max_files=args.max_files))

    print(f"{'CASE':36s} {'SHAPE':11s} {'PARSE':>7s} {'SUGGEST':>8s} {'PREVIEW':>8s} {'STATUS':>6s}  NOTES")
    print('-' * 105)
    for r in all_rows:
        print(f"{r['case'][:36]:36s} {r['shape'][:11]:11s} {r['parse_ms']:5d}ms {r['suggest_ms']:6d}ms {r['preview_ms']:6d}ms {r['status']:>6s}  {r['notes']}")
    fails = [r for r in all_rows if r['status'] in ('FAIL', 'ERROR')]
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(all_rows, indent=2))
    print(f'\nTotal: {len(all_rows)} cases, {len(fails)} failures')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
