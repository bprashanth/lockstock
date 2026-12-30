#!/usr/bin/env python3
"""Phase 4: Generate markdown scorecard, category breakdown, and head-to-head tables from grades & summary."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / 'benchmarks' / 'out' / 'local-vs-redacted'
MODEL_ORDER = [
    'basalt-muse-nvfp4-low',
    'basalt-qwen4-nvfp4',
    'qwen4-35b',
    'qwen4-35b-iq2-s',
    'muse-glimmer-ora-2.5bpw-low',
    'qwen4-35b-tablefree-q3kxl',
    'qwen4-35b-iq2-xxs',
    'muse-glimmer-1.5',
    'inkling-2-mini',
    'deepseek-v4.1-1214',
    'dory2-4b-q4km-k2',
    'dory2-4b-bf16-k2',
    'dory2-4b-bf16-k4',
]
CAT_ORDER = ['exact_agg', 'pii_column_query', 'messy_cleaning', 'multi_sheet_join', 'dashboard_export']


def render_tables(out_dir: Path) -> str:
    summary = json.loads((out_dir / 'summary.json').read_text(encoding='utf-8'))
    grades = [json.loads(line) for line in (out_dir / 'grades.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    models = [m for m in MODEL_ORDER if m in summary['models']]

    lines = []
    lines.append('## Overall Scorecard\n')
    lines.append('| Model | Arm | Strict Pass | Mean Partial | Dashboard Pass | Median / p90 Latency (s) | Avg Tools | SQL/Tool Error Rate | Avg Thinking Tok | Total Cost (USD) | Cost / Query | Wire Leaks |')
    lines.append('|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
    for m in models:
        s = summary['models'][m]
        dash = f"{s['dashboard_pass_n']}/{s['dashboard_n']}" if s['dashboard_n'] else '-'
        leaks = str(s['total_wire_leaks']) if s['total_wire_leaks'] is not None else 'N/A (local)'
        lines.append(
            f"| `{m}` | {s['arm']} | {s['strict_pass_n']}/{s['n_cases']} ({s['strict_pass_pct']:.1f}%) "
            f"| {s['mean_partial_score']:.3f} | {dash} "
            f"| {s['median_wall_s']:.1f} / {s['p90_wall_s']:.1f} | {s['avg_tool_calls']:.1f} "
            f"| {s['tool_error_rate_pct']:.1f}% | {int(s['avg_thinking_tokens']):,} "
            f"| ${s['total_cost_usd']:.4f} | ${s['cost_per_query_usd']:.5f} | {leaks} |"
        )

    lines.append('\n## Category Breakdown (Strict Pass % / Mean Partial)\n')
    header = '| Category | n | ' + ' | '.join(f'`{m}`' for m in models) + ' |'
    sep = '|---|---:|' + '|'.join('---:' for _ in models) + '|'
    lines.extend([header, sep])
    for cat in CAT_ORDER:
        n_cat = max((summary['models'][m]['by_category'].get(cat, {}).get('n', 0) for m in models), default=0)
        if not n_cat:
            continue
        cells = []
        for m in models:
            c = summary['models'][m]['by_category'].get(cat)
            if not c:
                cells.append('-')
            else:
                cells.append(f"{c['strict_pass_n']}/{c['n']} ({c['strict_pass_pct']:.0f}% / {c['mean_partial']:.2f})")
        lines.append(f'| `{cat}` | {n_cat} | ' + ' | '.join(cells) + ' |')

    # Head-to-head vs deepseek-v4.1-1214
    by_case = defaultdict(dict)
    for g in grades:
        by_case[g['case_id']][g['model_label']] = g

    if 'deepseek-v4.1-1214' in models:
        lines.append('\n## Head-to-Head vs Redacted DeepSeek (`deepseek-v4.1-1214`)\n')
        lines.append('| Local Unredacted Model | Local Wins (Strict) | DeepSeek Wins (Strict) | Both Pass | Both Fail | Mean Partial Delta (Local - DeepSeek) |')
        lines.append('|---|---:|---:|---:|---:|---:|')
        for m in models:
            if m == 'deepseek-v4.1-1214':
                continue
            lw = dw = bp = bf = 0
            deltas = []
            for cid, row in sorted(by_case.items()):
                if m not in row or 'deepseek-v4.1-1214' not in row:
                    continue
                gl, gd = row[m], row['deepseek-v4.1-1214']
                if gl['strict_pass'] and not gd['strict_pass']:
                    lw += 1
                elif gd['strict_pass'] and not gl['strict_pass']:
                    dw += 1
                elif gl['strict_pass'] and gd['strict_pass']:
                    bp += 1
                else:
                    bf += 1
                deltas.append(gl['partial_score'] - gd['partial_score'])
            mean_d = sum(deltas) / len(deltas) if deltas else 0.0
            lines.append(f'| `{m}` | {lw} | {dw} | {bp} | {bf} | {mean_d:+.3f} |')

        lines.append('\n## Per-Case Matrix\n')
        lines.append('| Case | Category | ' + ' | '.join(f'`{m}`' for m in models) + ' |')
        lines.append('|---|---|' + '|'.join('---:' for _ in models) + '|')
        for cid in sorted(by_case):
            row = by_case[cid]
            cat = next(iter(row.values()))['category']
            cells = []
            for m in models:
                g = row.get(m)
                if not g:
                    cells.append('-')
                elif g['strict_pass']:
                    cells.append(f"PASS ({g['metrics'].get('wall_seconds', 0):.0f}s)")
                else:
                    tags = ','.join(g.get('failure_tags') or ['fail'])
                    cells.append(f"{g['partial_score']:.2f} ({tags})")
            lines.append(f'| `{cid}` | `{cat}` | ' + ' | '.join(cells) + ' |')

    lines.append('\n## Failure Taxonomy Counts\n')
    all_tags = sorted({t for m in models for t in (summary['models'][m].get('failure_tags') or {})})
    if all_tags:
        lines.append('| Failure Tag | ' + ' | '.join(f'`{m}`' for m in models) + ' |')
        lines.append('|---|' + '|'.join('---:' for _ in models) + '|')
        for t in all_tags:
            lines.append(f'| `{t}` | ' + ' | '.join(str((summary['models'][m].get('failure_tags') or {}).get(t, 0)) for m in models) + ' |')

    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(OUT_DIR))
    ap.add_argument('--write', help='optional path to write generated markdown tables')
    args = ap.parse_args()
    md = render_tables(Path(args.out))
    if args.write:
        Path(args.write).write_text(md, encoding='utf-8')
        print(f'Wrote tables to {args.write}')
    else:
        print(md)


if __name__ == '__main__':
    main()
