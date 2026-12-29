#!/usr/bin/env python3
"""Run the Lockstock NGO DuckDB/SQL benchmark against a local OpenAI-compatible llama-server (e.g. Dory 2.0 4B).

Uses the exact same:
  - curated cases (benchmarks/out/local-vs-redacted/cases.jsonl)
  - isolated Lockstock gateway + hosted MCP DuckDB backend (mode=passthrough, mask=False, hidden=0)
  - SYSTEM_PROMPT, tool schemas, session pinning, and workspace artifact capture
  - atomic per-case checkpoint format (benchmarks/out/local-vs-redacted/checkpoints/<model_label>/<case_id>.json)

Adds local llama-server throughput metrics (decode_tok_s, prefill_tok_s, predicted_ms, prompt_ms)
and tool-call / reasoning-trace parse diagnostics.
"""
import argparse
import datetime as dt
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'gateway'))
sys.path.insert(0, str(ROOT / 'benchmarks'))

import gateway as gw_mod  # noqa: E402
from local_vs_redacted.runner import (  # noqa: E402
    OUT_DIR,
    SYSTEM_PROMPT,
    atomic_write_json,
    collect_artifacts,
    load_cases,
    post_json,
    prepare_workspace,
    rebuild_results_jsonl,
    start_isolated_gateway,
    utc_now,
)

DEFAULT_GW_PORT = 8878
DEFAULT_LLM_URL = 'http://127.0.0.1:8082/v1/chat/completions'
THINK_RE = re.compile(r'<think>.*?</think>\s*', re.S)


def post_openai(url: str, body: dict, timeout: int = 300):
    data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(
        url,
        data,
        {'Content-Type': 'application/json', 'Authorization': 'Bearer local'},
    )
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
    except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, socket.timeout, OSError) as e:
        return 0, {'error': f'{type(e).__name__}: {str(e)[:250]}'}


def run_one_case_local(
    case: dict,
    model_label: str,
    model_slug: str,
    llm_url: str,
    model_alias: str,
    cred: dict,
    data_dir: Path,
    gw_port: int,
    temperature: float = 1.0,
    top_p: float = 0.95,
    top_k: int | None = None,
    min_p: float | None = None,
    presence_penalty: float | None = None,
    reasoning_effort: str | None = None,
    max_steps: int = 20,
    timeout_s: int = 420,
    loop_count: int | None = None,
) -> dict:
    user = cred['user']
    short = re.sub(r'[^a-z0-9]+', '', model_label.lower())[:14]
    sid = f"sess_{case['case_id'].replace('-', '')}_{short}"
    is_dash = case['category'] == 'dashboard_export'
    max_tokens = 24576 if is_dash else 16384

    t_start = time.time()
    ws, ds_records, hidden_all, _ = prepare_workspace(data_dir, user, case, 'unredacted', sid)

    gw_url = f'http://127.0.0.1:{gw_port}'
    mcp_url = f"{gw_url}/mcp/{cred['mcp']}"

    st_tl, tl = post_json(mcp_url, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, timeout=30)
    if st_tl != 200 or not isinstance(tl, dict) or 'result' not in tl:
        raise RuntimeError(f'MCP tools/list failed: {st_tl} {tl}')

    oa_tools = [
        {
            'type': 'function',
            'function': {
                'name': 'mcp__io__' + t['name'],
                'description': t['description'],
                'parameters': t['inputSchema'],
            },
        }
        for t in tl['result']['tools']
    ]

    attached_list = ', '.join(case['filenames'])
    user_prompt = (
        f"{case['prompt']}\n\n"
        f"(The dataset(s) already shared and pinned in this chat are: {attached_list}. "
        f"Start by calling io_files to get their dataset IDs.)"
    )
    messages = [
        {'role': 'system', 'content': SYSTEM_PROMPT},
        {'role': 'user', 'content': user_prompt},
    ]

    metrics = {
        'wall_seconds': 0.0,
        'model_calls': 0,
        'tool_calls': 0,
        'tool_errors': 0,
        'tool_format_errors': 0,
        'loop_breaker_triggers': 0,
        'input_tokens': 0,
        'cache_read_tokens': 0,
        'output_tokens': 0,
        'thinking_tokens': 0,
        'reasoning_chars': 0,
        'predicted_tokens': 0,
        'predicted_ms': 0.0,
        'decode_tok_s': 0.0,
        'prompt_tokens_eval': 0,
        'prompt_ms': 0.0,
        'prefill_tok_s': 0.0,
        'cost_usd': 0.0,
        'stop_reason': None,
        'retries': 0,
        'loop_count': loop_count,
    }
    tool_trace = []
    final_text = ''
    status = 'ok'
    error_msg = None
    unparsed_tool_call_detected = False

    for step in range(max_steps):
        if time.time() - t_start > timeout_s:
            status = 'error'
            error_msg = f'timeout after {timeout_s}s'
            metrics['stop_reason'] = 'timeout'
            break

        req_body = {
            'model': model_alias,
            'messages': messages,
            'tools': oa_tools,
            'tool_choice': 'auto',
            'temperature': temperature,
            'top_p': top_p,
            'max_tokens': max_tokens,
        }
        if top_k is not None:
            req_body['top_k'] = top_k
        if min_p is not None:
            req_body['min_p'] = min_p
        if presence_penalty is not None:
            req_body['presence_penalty'] = presence_penalty
        if reasoning_effort is not None:
            req_body['reasoning_effort'] = reasoning_effort
        st, resp = post_openai(llm_url, req_body, timeout=min(360, max(60, int(timeout_s - (time.time() - t_start) + 15))))
        if st != 200 or not isinstance(resp, dict) or not resp.get('choices'):
            status = 'error'
            error_msg = f'http {st}: {str(resp)[:300]}'
            metrics['stop_reason'] = f'http_{st}'
            break

        metrics['model_calls'] += 1
        u = resp.get('usage') or {}
        metrics['input_tokens'] += int(u.get('prompt_tokens') or 0)
        ptd = u.get('prompt_tokens_details') or {}
        if isinstance(ptd, dict) and ptd.get('cached_tokens') is not None:
            metrics['cache_read_tokens'] += int(ptd.get('cached_tokens') or 0)
        metrics['output_tokens'] += int(u.get('completion_tokens') or 0)
        ctd = u.get('completion_tokens_details') or {}
        if isinstance(ctd, dict) and ctd.get('reasoning_tokens') is not None:
            metrics['thinking_tokens'] += int(ctd.get('reasoning_tokens') or 0)

        timings = resp.get('timings') or {}
        if isinstance(timings, dict):
            metrics['predicted_tokens'] += int(timings.get('predicted_n') or 0)
            metrics['predicted_ms'] += float(timings.get('predicted_ms') or 0.0)
            metrics['prompt_tokens_eval'] += int(timings.get('prompt_n') or 0)
            metrics['prompt_ms'] += float(timings.get('prompt_ms') or 0.0)
            if not metrics['cache_read_tokens'] and timings.get('cache_n'):
                metrics['cache_read_tokens'] += int(timings.get('cache_n') or 0)

        choice = resp['choices'][0]
        finish_reason = choice.get('finish_reason')
        metrics['stop_reason'] = finish_reason
        msg = choice.get('message') or {}
        raw_content = msg.get('content') or ''
        reasoning = msg.get('reasoning_content') or ''
        tool_calls = msg.get('tool_calls') or []

        # Track reasoning chars & estimate thinking tokens if llama-server didn't populate reasoning_tokens
        if reasoning:
            metrics['reasoning_chars'] += len(reasoning)
        elif '<think>' in raw_content:
            m_th = re.findall(r'<think>(.*?)</think>', raw_content, re.S)
            if m_th:
                metrics['reasoning_chars'] += sum(len(x) for x in m_th)

        clean_content = THINK_RE.sub('', raw_content).strip()
        if '</think>' in clean_content:
            clean_content = clean_content.split('</think>', 1)[-1].strip()

        if not tool_calls and ('<tool_call>' in raw_content or '<function=' in raw_content):
            unparsed_tool_call_detected = True
            metrics['tool_format_errors'] += 1

        # Append assistant message WITHOUT reasoning_content for clean multi-turn tool history
        asst_msg = {'role': 'assistant', 'content': clean_content or None}
        if tool_calls:
            asst_msg['tool_calls'] = tool_calls
        messages.append(asst_msg)

        if clean_content:
            final_text = clean_content

        if not tool_calls:
            if finish_reason == 'length' and not final_text.strip():
                status = 'error'
                error_msg = 'length limit hit inside thinking with empty final text'
                metrics['stop_reason'] = 'max_tokens'
            elif finish_reason == 'length':
                metrics['stop_reason'] = 'max_tokens'
            break

        for tc in tool_calls:
            tc_id = tc.get('id') or f'call_{step}_{metrics["tool_calls"]}'
            fn = tc.get('function') or {}
            raw_name = str(fn.get('name') or '')
            tname = raw_name.removeprefix('mcp__io__')
            raw_args = fn.get('arguments')
            parse_err = None
            if isinstance(raw_args, dict):
                tinp = raw_args
            elif isinstance(raw_args, str):
                try:
                    tinp = json.loads(raw_args) if raw_args.strip() else {}
                    if not isinstance(tinp, dict):
                        parse_err = f'Tool arguments must be a JSON object, got {type(tinp).__name__}'
                        tinp = {}
                except ValueError as e:
                    parse_err = f'Invalid JSON in tool arguments: {str(e)[:160]}'
                    tinp = {}
            else:
                tinp = {}

            metrics['tool_calls'] += 1
            if parse_err:
                metrics['tool_errors'] += 1
                metrics['tool_format_errors'] += 1
                res_text = json.dumps({'error': parse_err})
                is_err = True
            else:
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
            messages.append({
                'role': 'tool',
                'tool_call_id': tc_id,
                'name': raw_name,
                'content': res_text,
            })
    else:
        status = 'error'
        error_msg = f'max_steps ({max_steps}) reached without final answer'
        metrics['stop_reason'] = 'max_steps'

    metrics['wall_seconds'] = round(time.time() - t_start, 2)
    if metrics['predicted_ms'] > 0:
        metrics['decode_tok_s'] = round(metrics['predicted_tokens'] / (metrics['predicted_ms'] / 1000.0), 2)
    if metrics['prompt_ms'] > 0:
        metrics['prefill_tok_s'] = round(metrics['prompt_tokens_eval'] / (metrics['prompt_ms'] / 1000.0), 2)
    if metrics['thinking_tokens'] == 0 and metrics['reasoning_chars'] > 0:
        # Approximate thinking tokens (~4 chars/token) when server doesn't split completion_tokens_details
        metrics['thinking_tokens'] = int(round(metrics['reasoning_chars'] / 4.0))

    artifacts = collect_artifacts(ws, data_dir / user / 'workspace', gw_port, user)

    return {
        'case_id': case['case_id'],
        'category': case['category'],
        'model_label': model_label,
        'model_slug': model_slug,
        'arm': 'unredacted',
        'status': status,
        'error': error_msg,
        'unparsed_tool_call_detected': unparsed_tool_call_detected,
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
        'privacy': None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--label', required=True, help='Checkpoint label, e.g. dory2-4b-bf16-k2')
    ap.add_argument('--slug', required=True, help='Descriptive model slug, e.g. nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16@k=2')
    ap.add_argument('--loop-count', type=int, default=2)
    ap.add_argument('--llm-url', default=DEFAULT_LLM_URL)
    ap.add_argument('--model-alias', default='dory')
    ap.add_argument('--gw-port', type=int, default=DEFAULT_GW_PORT)
    ap.add_argument('--out', default=str(OUT_DIR))
    ap.add_argument('--only', help='comma-separated case_ids')
    ap.add_argument('--exclude', default='srv-011', help='comma-separated case_ids to exclude (default: srv-011 Marathi)')
    ap.add_argument('--temp', type=float, default=1.0)
    ap.add_argument('--top-p', type=float, default=0.95)
    ap.add_argument('--top-k', type=int, default=None)
    ap.add_argument('--min-p', type=float, default=None)
    ap.add_argument('--presence-penalty', type=float, default=None)
    ap.add_argument('--reasoning-effort', default=None, help='Optional OpenAI/llama-server reasoning_effort (e.g. low, medium, high)')
    ap.add_argument('--max-steps', type=int, default=20)
    ap.add_argument('--timeout', type=int, default=420)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--retry-errors', action='store_true')
    args = ap.parse_args()

    out_dir = Path(args.out)
    runtime_dir = out_dir / f'runtime-{args.label}'
    data_dir = runtime_dir / 'data'
    cfg_dir = runtime_dir / 'config'
    ckpt_dir = out_dir / 'checkpoints' / args.label

    cases = load_cases(out_dir / 'cases.jsonl')
    if args.only:
        want = {x.strip() for x in args.only.split(',') if x.strip()}
        cases = [c for c in cases if c['case_id'] in want]
    elif args.exclude:
        excl = {x.strip() for x in args.exclude.split(',') if x.strip()}
        cases = [c for c in cases if c['case_id'] not in excl]

    jobs = []
    skipped = 0
    for c in cases:
        cp = ckpt_dir / f"{c['case_id']}.json"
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
        jobs.append(c)

    print(f'[{args.label}] Queued {len(jobs)} jobs (skipped {skipped} existing) -> {args.llm_url}', flush=True)
    if not jobs:
        rebuild_results_jsonl(out_dir)
        return

    cfg_dir.mkdir(parents=True, exist_ok=True)
    keys_store = gw_mod.Keys(cfg_dir / 'keys.json')
    short = re.sub(r'[^a-z0-9]+', '', args.label.lower())[:14]
    creds_map = {}
    for c in jobs:
        user = f"b_{short}_{c['case_id'].replace('-', '')}"[:38]
        key, mcp = keys_store.issue(user, mode='passthrough', budget_usd=500.0)
        creds_map[c['case_id']] = {'user': user, 'key': key, 'mcp': mcp}

    proc = start_isolated_gateway(runtime_dir, port=args.gw_port)
    done = 0
    try:
        for c in jobs:
            cred = creds_map[c['case_id']]
            try:
                res = run_one_case_local(
                    c,
                    model_label=args.label,
                    model_slug=args.slug,
                    llm_url=args.llm_url,
                    model_alias=args.model_alias,
                    cred=cred,
                    data_dir=data_dir,
                    gw_port=args.gw_port,
                    temperature=args.temp,
                    top_p=args.top_p,
                    top_k=args.top_k,
                    min_p=args.min_p,
                    presence_penalty=args.presence_penalty,
                    reasoning_effort=args.reasoning_effort,
                    max_steps=args.max_steps,
                    timeout_s=args.timeout,
                    loop_count=args.loop_count,
                )
            except Exception as e:
                res = {
                    'case_id': c['case_id'],
                    'category': c['category'],
                    'model_label': args.label,
                    'model_slug': args.slug,
                    'arm': 'unredacted',
                    'status': 'error',
                    'error': f'{type(e).__name__}: {str(e)[:300]}',
                    'timestamp': utc_now(),
                    'user': cred['user'],
                    'prompt': c['prompt'],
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
            cp = ckpt_dir / f"{c['case_id']}.json"
            atomic_write_json(cp, res)
            done += 1
            mt = res.get('metrics') or {}
            print(
                f"[{done:2d}/{len(jobs)}] {res['case_id']} {args.label:18s} {res['status']:5s} "
                f"t={mt.get('wall_seconds', 0):5.1f}s calls={mt.get('model_calls', 0):2d} "
                f"tools={mt.get('tool_calls', 0):2d} err={mt.get('tool_errors', 0)} "
                f"tok={mt.get('output_tokens', 0):5d} {mt.get('decode_tok_s', 0):5.1f}tok/s "
                f"fmt_err={mt.get('tool_format_errors', 0)} {res.get('error') or ''}",
                flush=True,
            )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        rebuild_results_jsonl(out_dir)
        print(f'[{args.label}] Finished {done}/{len(jobs)} jobs.', flush=True)


if __name__ == '__main__':
    main()
