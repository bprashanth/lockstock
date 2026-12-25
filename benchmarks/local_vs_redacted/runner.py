#!/usr/bin/env python3
"""Phase 2: Isolated local gateway (:8879) + resumable per-case runner across all 4 models.

Arms:
  - qwen4-35b          (qwen/qwen4-35b-a3b)                  : unredacted (mode=passthrough, hidden=0)
  - inkling-2-mini     (thinkingmachines/inkling-2-mini)     : unredacted (mode=passthrough, hidden=0)
  - muse-glimmer-1.5   (meta/muse-glimmer-1.5)               : unredacted (mode=passthrough, hidden=0)
  - deepseek-v4.1-1214 (deepseek/deepseek-v4.1-flash-1214)   : redacted   (mode=protect, review_defaults + ccproxy)

All 4 models run through the identical DuckDB + SQL hosted MCP backend on 127.0.0.1:8879.
Atomic per-case checkpoints are written to benchmarks/out/local-vs-redacted/checkpoints/<model_label>/<case_id>.json.
"""
import argparse
import copy
import datetime as dt
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'gateway'))
sys.path.insert(0, str(ROOT / 'benchmarks'))

import gateway as gw_mod  # noqa: E402
import ioservice  # noqa: E402
import tier0  # noqa: E402

OUT_DIR = ROOT / 'benchmarks' / 'out' / 'local-vs-redacted'
RUNTIME_DIR = OUT_DIR / 'runtime'
PORT = 8879
GW_URL = f'http://127.0.0.1:{PORT}'

MODELS = {
    'qwen4-35b': {
        'slug': 'qwen/qwen4-35b-a3b',
        'short': 'qwen',
        'arm': 'unredacted',
        'mode': 'passthrough',
    },
    'inkling-2-mini': {
        'slug': 'thinkingmachines/inkling-2-mini',
        'short': 'ink',
        'arm': 'unredacted',
        'mode': 'passthrough',
    },
    'muse-glimmer-1.5': {
        'slug': 'meta/muse-glimmer-1.5',
        'short': 'muse',
        'arm': 'unredacted',
        'mode': 'passthrough',
    },
    'deepseek-v4.1-1214': {
        'slug': 'deepseek/deepseek-v4.1-flash-1214',
        'short': 'ds',
        'arm': 'redacted',
        'mode': 'protect',
    },
}

SYSTEM_PROMPT = (
    'You are a helpful data analyst assisting someone at a non-profit with their spreadsheets. '
    'Use the io tools (io_files, io_read, io_execute, io_publish, io_export) to inspect the attached files '
    'and compute every number accurately with SQL rather than estimating. '
    'Answer clearly and concisely with all requested numbers, names, and labels.'
)

RETRYABLE_HTTP = {429, 502, 503, 504}
RETRY_BACKOFFS = (2, 6, 15)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def atomic_write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    os.replace(tmp, path)


def post_json(url: str, body: dict, headers: dict | None = None, timeout: int = 300):
    data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    hdrs = {'Content-Type': 'application/json', **(headers or {})}
    req = urllib.request.Request(url, data, hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, json.loads(raw or b'null')
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            parsed = json.loads(raw or b'null')
        except Exception:
            parsed = {'raw_error': raw.decode('utf-8', 'replace')[:400]}
        return e.code, parsed


def post_with_retries(url: str, body: dict, headers: dict | None = None, timeout: int = 300):
    retries = 0
    last_err = None
    for attempt in range(len(RETRY_BACKOFFS) + 1):
        try:
            st, resp = post_json(url, body, headers=headers, timeout=timeout)
            if st in RETRYABLE_HTTP:
                last_err = f'http {st}: {str(resp)[:250]}'
                if attempt < len(RETRY_BACKOFFS):
                    retries += 1
                    time.sleep(RETRY_BACKOFFS[attempt])
                    continue
            return st, resp, retries
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, socket.timeout, OSError) as e:
            last_err = f'{type(e).__name__}: {str(e)[:200]}'
            if attempt < len(RETRY_BACKOFFS):
                retries += 1
                time.sleep(RETRY_BACKOFFS[attempt])
                continue
            return 0, {'error': last_err}, retries
    return 0, {'error': last_err or 'unknown retry failure'}, retries


def strip_unsigned_thinking(messages: list[dict]) -> list[dict]:
    """Return a copy of messages with unsigned thinking blocks stripped from prior assistant turns."""
    out = copy.deepcopy(messages)
    for m in out:
        if m.get('role') == 'assistant' and isinstance(m.get('content'), list):
            keep = [
                b for b in m['content']
                if not (isinstance(b, dict) and b.get('type') == 'thinking' and not b.get('signature'))
            ]
            m['content'] = keep or [{'type': 'text', 'text': '(thinking)'}]
    return out


def check_wire_leaks(ws_root: Path, shared_records: list[dict], since: float) -> dict:
    """Check ccproxy-wire/*.json created since `since` for any hidden direct_id values."""
    wire_dir = ws_root / 'ccproxy-wire'
    blobs = []
    if wire_dir.exists():
        for p in sorted(wire_dir.glob('*.json')):
            if p.stat().st_mtime >= since - 1.0:
                blobs.append(p.read_text(encoding='utf-8', errors='replace').casefold())
    blob = '\n'.join(blobs)
    found = []
    for rec in shared_records:
        real = rec['real']
        choice = rec['choice']
        tiers = rec['tiers']
        geo_cols = rec['geo_cols']
        open_norm, heads = tier0.open_values(real, choice)
        for sheet, f in real.items():
            for c in f.columns:
                c = str(c)
                if not choice.get(c) or c in geo_cols or tiers.get(c) == 'sensitive_measure':
                    continue
                for v in {str(x).strip() for x in f[c] if str(x).strip()}:
                    if tier0.normalise(v) in open_norm or tier0._word_in(v, heads):
                        continue
                    if ioservice.privacy.matched_in_text(v) and tier0._word_in(v, blob):
                        found.append(f"{rec['filename']}/{sheet}/{c}: {v[:30]!r}")
                        break
    return {'wire_captures': len(blobs), 'wire_leaks': found}


def start_isolated_gateway(runtime_dir: Path, port: int = PORT) -> subprocess.Popen:
    data_dir = runtime_dir / 'data'
    cfg_dir = runtime_dir / 'config'
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg_dir.mkdir(parents=True, exist_ok=True)
    models_json = json.dumps([
        {'id': cfg['slug'], 'display_name': label}
        for label, cfg in MODELS.items()
    ])
    env = os.environ.copy()
    env.update({
        'LOCKSTOCK_PUBLIC_URL': f'http://127.0.0.1:{port}',
        'LOCKSTOCK_DATA': str(data_dir),
        'LOCKSTOCK_CONFIG': str(cfg_dir),
        'LOCKSTOCK_UPSTREAM': 'https://openrouter.ai/api',
        'LOCKSTOCK_UPSTREAM_KEY_FILE': str(Path.home() / '.config' / 'idlisseus' / 'openrouter.json'),
        'IDLI_SCANNER': 'http://127.0.0.1:8899/scan',
        'LOCKSTOCK_MODELS': models_json,
    })
    log_path = runtime_dir / 'gateway.log'
    log_f = log_path.open('a', encoding='utf-8')
    proc = subprocess.Popen(
        [sys.executable, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'serve', '--host', '127.0.0.1', '--port', str(port)],
        env=env,
        stdout=log_f,
        stderr=subprocess.STDOUT,
    )
    deadline = time.time() + 20.0
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f'Isolated gateway exited early with code {proc.returncode}; see {log_path}')
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=2) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.25)
    proc.terminate()
    raise RuntimeError(f'Isolated gateway failed health check on port {port}')


def prepare_workspace(data_dir: Path, user: str, case: dict, arm: str, sid: str):
    """Reset user workspace, share all case files according to arm, and pin to session_id."""
    ws_root = data_dir / user / 'workspace'
    if ws_root.exists():
        shutil.rmtree(ws_root, ignore_errors=True)
    ws_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    ws = ioservice.Workspace(ws_root)
    ws.select_session(sid)

    ds_records = []
    hidden_all = []
    shared_for_leak = []
    for fp_str in case['files']:
        p = Path(fp_str)
        ds = ws.add(p.name, p.read_bytes())
        if not ws.readable(ds):
            raise RuntimeError(f'Workspace could not read {p}')
        real = ws.sheets(ds)
        if arm == 'redacted':
            sugg = ws.suggestions(ds)
            d = ioservice.review_defaults(ws, ds, sugg)
            choice = {r['column']: (r['column'] in d['hidden']) for rows in sugg.values() for r in rows}
            geo = d['geo_modes']
            ws.approve(ds, choice, geo)
            tiers = ws.meta(ds)['consent'].get('tiers') or {}
            hidden_cols = sorted(c for c, v in choice.items() if v)
            hidden_all.extend(f'{p.name}:{c}' for c in hidden_cols)
            shared_for_leak.append({
                'filename': p.name,
                'real': real,
                'choice': choice,
                'tiers': tiers,
                'geo_cols': set(geo.keys()),
            })
        else:
            all_cols = {str(c): False for frame in real.values() for c in frame.columns}
            ws.approve(ds, all_cols, geo_modes={})
            hidden_cols = []
        ws.pin_dataset(ds, sid=sid)
        ds_records.append({'dataset_id': ds, 'filename': p.name, 'hidden_columns': hidden_cols})

    return ws, ds_records, hidden_all, shared_for_leak


def collect_artifacts(ws: ioservice.Workspace, ws_root: Path, port: int, user: str) -> dict:
    """Locate latest published mini HTML (plus restored HTML for grading) and latest Excel export."""
    out = {'mini_html_path': None, 'mini_restored_html_path': None, 'mini_url': None, 'mini_datasets': [], 'export_path': None}
    minis_dir = ws_root / 'minis'
    if minis_dir.exists():
        htmls = sorted(minis_dir.glob('*/v*.html'), key=lambda p: p.stat().st_mtime, reverse=True)
        if htmls:
            newest = htmls[0]
            slug = newest.parent.name
            meta_p = newest.parent / 'mini.json'
            meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
            tok = meta.get('token', '')
            out['mini_html_path'] = str(newest)
            out['mini_url'] = f'http://127.0.0.1:{port}/m/{user}/{slug}/?t={tok}'
            vers = meta.get('versions') or []
            if vers:
                out['mini_datasets'] = vers[-1].get('datasets') or []
            # Save a restored copy beside vN.html so offline grading & Playwright checks see real values in both arms
            raw_html = newest.read_text(encoding='utf-8', errors='replace')
            restored = ws.restore(raw_html)
            restored_p = newest.parent / (newest.stem + '.restored.html')
            restored_p.write_text(restored, encoding='utf-8')
            out['mini_restored_html_path'] = str(restored_p)
    exports_dir = ws_root / 'exports'
    if exports_dir.exists():
        xlsxs = sorted(exports_dir.glob('*/*.xlsx'), key=lambda p: p.stat().st_mtime, reverse=True)
        if xlsxs:
            out['export_path'] = str(xlsxs[0])
    return out


def verify_no_model_fallback(data_dir: Path, user: str, expected_slug: str) -> list[dict]:
    """Read runtime/data/<user>/gateway.jsonl and confirm every /v1/messages call used expected_slug."""
    mismatches = []
    glog = data_dir / user / 'gateway.jsonl'
    if not glog.exists():
        return mismatches
    for line in glog.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get('path') == '/v1/messages' and rec.get('model'):
            if rec.get('model') != expected_slug or rec.get('model_asked') != expected_slug:
                mismatches.append({'asked': rec.get('model_asked'), 'used': rec.get('model')})
    return mismatches


def run_one_case(
    case: dict,
    model_label: str,
    cred: dict,
    data_dir: Path,
    port: int,
    max_steps: int = 25,
    timeout_s: int = 420,
) -> dict:
    mcfg = MODELS[model_label]
    user = cred['user']
    arm = mcfg['arm']
    slug = mcfg['slug']
    sid = f"sess_{case['case_id'].replace('-', '')}_{mcfg['short']}"
    is_dash = case['category'] == 'dashboard_export'
    max_tokens = 32768 if is_dash else 16384

    t_start = time.time()
    ws, ds_records, hidden_all, shared_for_leak = prepare_workspace(data_dir, user, case, arm, sid)
    since = time.time()

    gw_url = f'http://127.0.0.1:{port}'
    hdr = {
        'Authorization': 'Bearer ' + cred['key'],
        'anthropic-version': '2023-06-01',
    }
    mcp_url = f"{gw_url}/mcp/{cred['mcp']}"

    st_tl, tl = post_json(mcp_url, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, timeout=30)
    if st_tl != 200 or not isinstance(tl, dict) or 'result' not in tl:
        raise RuntimeError(f'MCP tools/list failed: {st_tl} {tl}')
    tools = [
        {'name': 'mcp__io__' + t['name'], 'description': t['description'], 'input_schema': t['inputSchema']}
        for t in tl['result']['tools']
    ]

    attached_list = ', '.join(case['filenames'])
    user_prompt = (
        f"{case['prompt']}\n\n"
        f"(The dataset(s) already shared and pinned in this chat are: {attached_list}. "
        f"Start by calling io_files to get their dataset IDs.)"
    )
    messages = [{'role': 'user', 'content': user_prompt}]

    metrics = {
        'wall_seconds': 0.0,
        'model_calls': 0,
        'tool_calls': 0,
        'tool_errors': 0,
        'loop_breaker_triggers': 0,
        'pii_confirm_replies': 0,
        'input_tokens': 0,
        'cache_read_tokens': 0,
        'output_tokens': 0,
        'thinking_tokens': 0,
        'cost_usd': 0.0,
        'stop_reason': None,
        'retries': 0,
    }
    tool_trace = []
    final_text = ''
    status = 'ok'
    error_msg = None

    for step in range(max_steps):
        if time.time() - t_start > timeout_s:
            status = 'error'
            error_msg = f'timeout after {timeout_s}s'
            metrics['stop_reason'] = 'timeout'
            break

        send_msgs = strip_unsigned_thinking(messages)
        req_body = {
            'model': slug,
            'max_tokens': max_tokens,
            'system': SYSTEM_PROMPT,
            'tools': tools,
            'messages': send_msgs,
            'metadata': {'user_id': json.dumps({'session_id': sid})},
        }
        st, resp, n_ret = post_with_retries(f'{gw_url}/v1/messages', req_body, headers=hdr, timeout=300)
        metrics['retries'] += n_ret
        if st != 200 or not isinstance(resp, dict) or resp.get('type') == 'error':
            status = 'error'
            error_msg = f'http {st}: {str(resp)[:300]}'
            metrics['stop_reason'] = f'http_{st}'
            break

        content = resp.get('content') or []
        text_out = '\n'.join(b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text')

        # If protect-mode gateway paused for local doubtful-PII confirmation, answer "yes" (0 upstream tokens)
        if arm == 'redacted' and gw_mod.PII_WARN_HEAD in text_out and metrics['pii_confirm_replies'] < 2:
            metrics['pii_confirm_replies'] += 1
            messages.append({'role': 'assistant', 'content': content})
            messages.append({'role': 'user', 'content': 'yes'})
            continue

        metrics['model_calls'] += 1
        u = resp.get('usage') or {}
        metrics['input_tokens'] += int(u.get('input_tokens') or 0)
        metrics['cache_read_tokens'] += int(u.get('cache_read_input_tokens') or 0)
        metrics['output_tokens'] += int(u.get('output_tokens') or 0)
        otd = u.get('output_tokens_details') or {}
        if isinstance(otd, dict) and otd.get('thinking_tokens') is not None:
            metrics['thinking_tokens'] += int(otd.get('thinking_tokens') or 0)
        if u.get('cost') is not None:
            try:
                metrics['cost_usd'] += float(u['cost'])
            except (TypeError, ValueError):
                pass
        metrics['stop_reason'] = resp.get('stop_reason')

        messages.append({'role': 'assistant', 'content': content})
        uses = [b for b in content if isinstance(b, dict) and b.get('type') == 'tool_use']
        if text_out.strip():
            final_text = text_out

        if not uses:
            if resp.get('stop_reason') == 'max_tokens' and not final_text.strip():
                status = 'error'
                error_msg = 'max_tokens with empty final text'
            break

        results = []
        for b in uses:
            raw_name = str(b.get('name') or '')
            tname = raw_name.removeprefix('mcp__io__')
            tinp = b.get('input') if isinstance(b.get('input'), dict) else {}
            metrics['tool_calls'] += 1
            _, r = post_json(mcp_url, {
                'jsonrpc': '2.0',
                'id': 2 + metrics['tool_calls'],
                'method': 'tools/call',
                'params': {'name': tname, 'arguments': tinp},
            }, timeout=120)
            res = (r or {}).get('result') or {}
            res_text = ''.join(x.get('text', '') for x in (res.get('content') or []) if isinstance(x, dict))
            is_err = bool(res.get('isError'))
            if is_err:
                metrics['tool_errors'] += 1
                if 'LOOP DETECTED' in res_text:
                    metrics['loop_breaker_triggers'] += 1
            # Truncate huge HTML arguments in trace so checkpoints stay compact
            trace_inp = dict(tinp)
            if 'html' in trace_inp and isinstance(trace_inp['html'], str) and len(trace_inp['html']) > 300:
                trace_inp['html'] = f"<html len={len(trace_inp['html'])}>"
            tool_trace.append({
                'step': step + 1,
                'tool': tname,
                'input': trace_inp,
                'is_error': is_err,
                'output_len': len(res_text),
                'error_snippet': res_text[:280] if is_err else None,
            })
            results.append({
                'type': 'tool_result',
                'tool_use_id': b['id'],
                'content': res_text,
                **({'is_error': True} if is_err else {}),
            })
        messages.append({'role': 'user', 'content': results})
    else:
        status = 'error'
        error_msg = f'max_steps ({max_steps}) reached without final answer'
        metrics['stop_reason'] = 'max_steps'

    metrics['wall_seconds'] = round(time.time() - t_start, 2)
    metrics['cost_usd'] = round(metrics['cost_usd'], 6)

    artifacts = collect_artifacts(ws, data_dir / user / 'workspace', port, user)
    privacy_info = check_wire_leaks(data_dir / user / 'workspace', shared_for_leak, since) if arm == 'redacted' else None
    fallbacks = verify_no_model_fallback(data_dir, user, slug)
    if fallbacks:
        status = 'error'
        error_msg = f'model fallback detected: {fallbacks[:2]}'

    return {
        'case_id': case['case_id'],
        'category': case['category'],
        'model_label': model_label,
        'model_slug': slug,
        'arm': arm,
        'status': status,
        'error': error_msg,
        'timestamp': utc_now(),
        'user': user,
        'session_id': sid,
        'prompt': case['prompt'],
        'datasets': ds_records,
        'hidden_columns': hidden_all,
        'hidden_column_count': len(hidden_all),
        'final_text': final_text,
        'mini_html_path': artifacts['mini_html_path'],
        'mini_restored_html_path': artifacts['mini_restored_html_path'],
        'mini_url': artifacts['mini_url'],
        'mini_datasets': artifacts['mini_datasets'],
        'export_path': artifacts['export_path'],
        'tool_trace': tool_trace,
        'metrics': metrics,
        'privacy': privacy_info,
    }


def load_cases(cases_path: Path) -> list[dict]:
    return [json.loads(line) for line in cases_path.read_text(encoding='utf-8').splitlines() if line.strip()]


def rebuild_results_jsonl(out_dir: Path):
    ckpt_root = out_dir / 'checkpoints'
    rows = []
    for p in sorted(ckpt_root.glob('*/*.json')):
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            continue
        rows.append({
            'case_id': d.get('case_id'),
            'category': d.get('category'),
            'model_label': d.get('model_label'),
            'model_slug': d.get('model_slug'),
            'arm': d.get('arm'),
            'status': d.get('status'),
            'error': d.get('error'),
            'hidden_column_count': d.get('hidden_column_count'),
            'metrics': d.get('metrics'),
            'privacy': d.get('privacy'),
            'has_mini': bool(d.get('mini_html_path')),
            'has_export': bool(d.get('export_path')),
        })
    res_p = out_dir / 'results.jsonl'
    tmp = res_p.with_suffix('.jsonl.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    os.replace(tmp, res_p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(OUT_DIR))
    ap.add_argument('--models', default=','.join(MODELS.keys()))
    ap.add_argument('--only', help='comma-separated case_ids')
    ap.add_argument('--parallel', type=int, default=3)
    ap.add_argument('--max-usd', type=float, default=15.0)
    ap.add_argument('--port', type=int, default=PORT)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--retry-errors', action='store_true')
    args = ap.parse_args()

    out_dir = Path(args.out)
    runtime_dir = out_dir / 'runtime'
    data_dir = runtime_dir / 'data'
    cfg_dir = runtime_dir / 'config'
    ckpt_dir = out_dir / 'checkpoints'

    cases = load_cases(out_dir / 'cases.jsonl')
    if args.only:
        want = {x.strip() for x in args.only.split(',') if x.strip()}
        cases = [c for c in cases if c['case_id'] in want]
    model_labels = [m.strip() for m in args.models.split(',') if m.strip()]
    for m in model_labels:
        if m not in MODELS:
            raise SystemExit(f'Unknown model label: {m}. Valid: {list(MODELS.keys())}')

    # Calculate already-spent USD across existing checkpoints
    cum_usd = 0.0
    for p in ckpt_dir.glob('*/*.json'):
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
            cum_usd += float((d.get('metrics') or {}).get('cost_usd') or 0.0)
        except Exception:
            pass

    jobs = []
    skipped = 0
    for c in cases:
        for m in model_labels:
            cp = ckpt_dir / m / f"{c['case_id']}.json"
            if cp.exists() and not args.force:
                try:
                    prev = json.loads(cp.read_text(encoding='utf-8'))
                    if prev.get('status') == 'ok':
                        skipped += 1
                        continue
                    if prev.get('status') == 'error' and not args.retry_errors:
                        skipped += 1
                        continue
                except Exception:
                    pass
            jobs.append((c, m))

    print(f'Queued {len(jobs)} jobs (skipped {skipped} existing); prior spend=${cum_usd:.4f}, cap=${args.max_usd:.2f}', flush=True)
    if not jobs:
        rebuild_results_jsonl(out_dir)
        return

    # Pre-issue isolated per-(model, case) keys before starting gateway so keys.json has zero concurrent writes
    cfg_dir.mkdir(parents=True, exist_ok=True)
    keys_store = gw_mod.Keys(cfg_dir / 'keys.json')
    creds_map = {}
    for c, m in jobs:
        mcfg = MODELS[m]
        user = f"b_{mcfg['short']}_{c['case_id'].replace('-', '')}"
        key, mcp = keys_store.issue(user, mode=mcfg['mode'], budget_usd=500.0)
        creds_map[(c['case_id'], m)] = {'user': user, 'key': key, 'mcp': mcp}

    proc = start_isolated_gateway(runtime_dir, port=args.port)
    spend_lock = threading.Lock()
    stop_event = threading.Event()
    done = 0

    def worker(case, model_label):
        nonlocal cum_usd
        with spend_lock:
            if stop_event.is_set() or cum_usd >= args.max_usd:
                stop_event.set()
                return None
        cred = creds_map[(case['case_id'], model_label)]
        try:
            res = run_one_case(case, model_label, cred, data_dir, args.port)
        except Exception as e:
            res = {
                'case_id': case['case_id'],
                'category': case['category'],
                'model_label': model_label,
                'model_slug': MODELS[model_label]['slug'],
                'arm': MODELS[model_label]['arm'],
                'status': 'error',
                'error': f'{type(e).__name__}: {str(e)[:300]}',
                'timestamp': utc_now(),
                'user': cred['user'],
                'prompt': case['prompt'],
                'datasets': [],
                'hidden_columns': [],
                'hidden_column_count': 0,
                'final_text': '',
                'mini_html_path': None,
                'export_path': None,
                'tool_trace': [],
                'metrics': {'wall_seconds': 0.0, 'cost_usd': 0.0},
                'privacy': None,
            }
        cp = ckpt_dir / model_label / f"{case['case_id']}.json"
        atomic_write_json(cp, res)
        with spend_lock:
            cum_usd += float((res.get('metrics') or {}).get('cost_usd') or 0.0)
            if cum_usd >= args.max_usd:
                stop_event.set()
        return res

    try:
        with ThreadPoolExecutor(max_workers=args.parallel) as pool:
            futs = [pool.submit(worker, c, m) for c, m in jobs]
            for fut in as_completed(futs):
                r = fut.result()
                if r is None:
                    continue
                done += 1
                mt = r.get('metrics') or {}
                leaks = len((r.get('privacy') or {}).get('wire_leaks') or []) if r.get('privacy') else '-'
                print(
                    f"[{done:3d}/{len(jobs)}] {r['case_id']} {r['model_label']:18s} {r['status']:5s} "
                    f"hid={r.get('hidden_column_count', 0):2d} t={mt.get('wall_seconds', 0):5.1f}s "
                    f"calls={mt.get('model_calls', 0):2d} tools={mt.get('tool_calls', 0):2d} "
                    f"err={mt.get('tool_errors', 0)} ${mt.get('cost_usd', 0):.4f} "
                    f"leaks={leaks} {r.get('error') or ''}",
                    flush=True,
                )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        rebuild_results_jsonl(out_dir)
        print(f'Finished {done}/{len(jobs)} jobs. Cumulative spend=${cum_usd:.4f}', flush=True)


if __name__ == '__main__':
    main()
