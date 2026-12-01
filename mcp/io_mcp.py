#!/usr/bin/env python3
"""IO's MCP server for stock Claude Desktop (stdio, Python standard library only).

It runs on the person's computer because only it can read the files they attach. It sends a file to IO, opens the
review page in their browser, and waits for their choice. After that, every tool answers from IO with codes in place
of the hidden values. The IO key is the same one Claude Desktop uses for the gateway.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

IO_URL = os.environ.get('IO_URL', 'http://127.0.0.1:8871').rstrip('/')
KEY_FILE = Path(os.environ.get('IO_KEY_FILE', Path.home() / '.config' / 'lockstock' / 'io.key'))
CONSENT_WAIT = int(os.environ.get('IO_CONSENT_WAIT_SEC', '240'))
MAX_FILE = 50 * 1024 * 1024
OPENED = set()


def call(method, path, body=None, headers=None, raw=None):
    key = KEY_FILE.read_text().strip()
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(IO_URL + path, data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
                                          'User-Agent': 'io-mcp/0.1', **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except ValueError:
            return {'error': f'IO answered {e.code}'}


def open_browser(url):
    for cmd in (['xdg-open', url], ['open', url], ['cmd', '/c', 'start', '', url]):
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError:
            continue
    return False


def io_open(path):
    p = Path(path).expanduser()
    if not p.is_file():
        return {'error': f'No file at {path}. Use the file_path from <uploaded_files>.'}
    if p.stat().st_size > MAX_FILE:
        return {'error': 'The file is larger than 50 MB.'}
    st = call('POST', '/io/datasets', raw=p.read_bytes(), headers={'X-IO-Filename': p.name,
                                                                  'Content-Type': 'application/octet-stream'})
    if st.get('approved') or '_url' not in st:
        return st
    url, code = st['_url'], st.get('review_link')
    if st['dataset'] not in OPENED:
        OPENED.add(st['dataset'])
        open_browser(url)
    deadline = time.time() + CONSENT_WAIT
    while time.time() < deadline:
        time.sleep(2)
        st = call('GET', f"/io/datasets/{st['dataset']}")
        if st.get('approved'):
            return st
    return {'dataset': st.get('dataset'), 'approved': False,
            'message': 'Waiting for the person to review the file. A review page opened in their browser. Tell them '
                       'to open this link if it did not open, choose what to share, and then say "done". Then call '
                       'io_open again with the same path.',
            'review_link': code}


def private(obj):
    """Keys starting with _ (real secret links) are for this computer only; the model gets their codes."""
    if isinstance(obj, dict):
        return {k: private(v) for k, v in obj.items() if not k.startswith('_')}
    if isinstance(obj, list):
        return [private(v) for v in obj]
    return obj


def text(obj):
    obj = private(obj)
    return {'content': [{'type': 'text', 'text': json.dumps(obj, ensure_ascii=False, indent=1)}],
            'isError': bool(isinstance(obj, dict) and obj.get('error'))}


TOOLS = [
    {'name': 'io_open',
     'description': 'Open a spreadsheet (xlsx, xls, csv) the person attached or named, through IO privacy. ALWAYS use '
                    'this for spreadsheets instead of reading the file yourself. Pass the file_path from '
                    '<uploaded_files>. IO asks the person, in their browser, which columns to hide, then returns the '
                    'sheets, columns and sample rows, with codes (NAME_001...) in hidden columns. Returns a dataset id.',
     'inputSchema': {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': ['path']}},
    {'name': 'io_read',
     'description': 'Sheets, tables, columns and sample rows of an approved dataset (codes in hidden columns).',
     'inputSchema': {'type': 'object', 'properties': {'dataset': {'type': 'string'}}, 'required': ['dataset']}},
    {'name': 'io_execute',
     'description': 'Run one read-only DuckDB SELECT on a dataset inside IO. Each sheet is a table (names from '
                    'io_read); quote column names with double quotes. Hidden columns hold codes; use codes as written '
                    '(WHERE "Village" = \'PLACE_002\'). Returns up to 200 rows. Use it for every count, total, '
                    'average and ranking rather than estimating.',
     'inputSchema': {'type': 'object', 'properties': {'dataset': {'type': 'string'}, 'sql': {'type': 'string'}},
                     'required': ['dataset', 'sql']}},
    {'name': 'io_publish',
     'description': 'Publish an HTML page (a dashboard or small app) as an IO mini: a private link the person can '
                    'open on any device and install. Publishing again with the same title makes a new version at '
                    'the same link. Write codes where real values go; IO puts the real values back only when the '
                    'person opens the link. To load data live instead of embedding it, list the datasets and fetch '
                    '"./data/<dataset>.json" (exactly this relative path, nothing added) from the page: it returns '
                    'one entry per sheet, keyed by the table name io_read gave (e.g. {"attendance": {"columns": [...], "rows": [[...]]}}, so data.attendance.rows), with real values. The result has a link code (LINK_001): give it to '
                    'the person exactly as written. '
                    'The page may not load anything from other websites (no CDNs): inline all scripts and styles. '
                    'Pass the page straight to this tool: do not write it to a file first (that writes the whole page '
                    'twice and the person waits for both), and to fix a page, publish it again with the same title. '
                    'Give the person only the link, never a file: the page loads its data from the link, so opened from a file it shows nothing.',
     'inputSchema': {'type': 'object', 'properties': {
         'title': {'type': 'string'}, 'html': {'type': 'string'},
         'datasets': {'type': 'array', 'items': {'type': 'string'}}}, 'required': ['title', 'html']}},
    {'name': 'io_export',
     'description': 'Make a downloadable Excel file from a SELECT on a dataset, with the REAL values put back for '
                    'the person. You get a link code (give it to the person exactly as written) and a row count, never '
                    'the contents.',
     'inputSchema': {'type': 'object', 'properties': {'dataset': {'type': 'string'}, 'sql': {'type': 'string'},
                                                      'title': {'type': 'string'}},
                     'required': ['dataset', 'sql', 'title']}},
]


def run(name, args):
    if name == 'io_open':
        return io_open(str(args.get('path', '')))
    if name == 'io_read':
        return call('GET', f"/io/datasets/{args.get('dataset', '')}")
    if name == 'io_execute':
        return call('POST', f"/io/datasets/{args.get('dataset', '')}/query", {'sql': args.get('sql', '')})
    if name == 'io_publish':
        return call('POST', '/io/minis', {'title': args.get('title', 'Mini'), 'html': args.get('html', ''),
                                          'datasets': args.get('datasets') or []})
    if name == 'io_export':
        return call('POST', '/io/exports', {k: args.get(k) for k in ('dataset', 'sql', 'title')})
    return {'error': 'Unknown tool'}


def main():
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid, method = msg.get('id'), msg.get('method')
        if mid is None:  # notifications
            continue
        if method == 'initialize':
            result = {'protocolVersion': msg.get('params', {}).get('protocolVersion', '2025-06-18'),
                      'capabilities': {'tools': {}}, 'serverInfo': {'name': 'io', 'version': '0.1'},
                      'instructions': 'IO keeps the person\'s spreadsheets private. For any attached spreadsheet, '
                                      'call io_open with its path before anything else.'}
        elif method == 'tools/list':
            result = {'tools': TOOLS}
        elif method == 'tools/call':
            p = msg.get('params', {})
            try:
                result = text(run(p.get('name'), p.get('arguments') or {}))
            except Exception as e:  # never echo file contents
                result = text({'error': type(e).__name__})
        elif method == 'ping':
            result = {}
        else:
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'Unknown method'}}),
                  flush=True)
            continue
        print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': result}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
