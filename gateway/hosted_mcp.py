"""IO's MCP, hosted on IO (Streamable HTTP), so the person's computer needs nothing but stock Claude Desktop.

The local MCP (mcp/io_mcp.py) reads a file the person attached; this one can't reach their disk, so it gives them a
private link where they drop the file in their browser, review what is shared, and come back. Everything else is the
same IO calls. The URL carries the person's MCP secret (Desktop sends no credential headers to a remote MCP without
a helper script on the computer, which is what this avoids).
"""
import json
import threading

import ioservice

_FAIL_LOCK = threading.Lock()
_CONSECUTIVE_FAILS = {}  # (user, dataset) -> (error_sig, count)
LOOP_THRESHOLD = 3

TOOLS = [
    {'name': 'io_add_file',
     'description': 'Get a private link where the person adds a spreadsheet (xlsx, xls, csv) to IO and chooses which '
                    'columns to hide from you. Call io_files first: if the file they mean is there and shared, use it '
                    'and skip this. Otherwise use it whenever they want to work with a file, including one attached '
                    'in this chat (you cannot open attachments). Give them the link code exactly as written (it shows '
                    'as a real link on their screen) and ask them to say "done" when they have shared it. Then call '
                    'io_files.',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'io_files',
     'description': 'The files this person has added to IO, newest first, with dataset ids and whether they have '
                    'finished choosing what to share. Call it before asking them for a file: they may have added it '
                    'already. Then call io_read with the dataset id.',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'io_read',
     'description': 'Sheets, tables, columns and (for small workbooks or requested tables) column profiles and sample '
                    'rows of a shared dataset. For multi-sheet workbooks, call with just dataset first for a compact '
                    'catalog, then pass tables=["table_name", ...] for profiles and sample rows of the sheets you need. '
                    'Hidden columns hold codes such as NAME_001.',
     'inputSchema': {'type': 'object',
                     'properties': {'dataset': {'type': 'string'},
                                    'tables': {'type': 'array', 'items': {'type': 'string'},
                                               'description': 'Optional list of table names to inspect in detail.'}},
                     'required': ['dataset']}},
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
                    'person opens the link. Prefer embedding computed summary and chart data directly as inline JSON '
                    'inside <script> (never invent ./data/summary.json or ./data/households.json filenames). Only if '
                    'you want raw unmodified sheets loaded live, list the datasets and fetch ONLY "./data/<dataset>.json" '
                    '(using the exact dataset id from io_files, nothing else): it returns one entry per sheet, keyed '
                    'by the table name io_read gave (e.g. {"attendance": {"columns": [...], "rows": [[...]]}}, so '
                    'data.attendance.rows), with real values. The result has a link code (LINK_001): give it to '
                    'the person exactly as written. The page may not load anything from other websites (no CDNs): '
                    'inline all scripts and styles. Pass the page straight to this tool: do not write it to a file '
                    'first (that writes the whole page twice and the person waits for both), and to fix a page, '
                    'publish it again with the same title. Give the person only the link, never a file: the page loads '
                    'its data from the link, so opened from a file it shows nothing.',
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

INSTRUCTIONS = ('IO keeps the person\'s spreadsheets private. When they want to work with a file, call io_add_file '
                'and give them the link; you cannot open attached files yourself.')


def private(obj):
    """Keys starting with _ are real secret links; the model gets their codes."""
    if isinstance(obj, dict):
        return {k: private(v) for k, v in obj.items() if not k.startswith('_')}
    if isinstance(obj, list):
        return [private(v) for v in obj]
    return obj


def _track_loop(user, ds, obj):
    """3-strike circuit breaker for repeated identical io_execute failures."""
    key = (user, ds)
    err = obj.get('error') if isinstance(obj, dict) else None
    with _FAIL_LOCK:
        if not err:
            _CONSECUTIVE_FAILS.pop(key, None)
            return obj
        sig = err.split('Available tables:')[0].split('Available columns:')[0].strip()[:140]
        prev_sig, count = _CONSECUTIVE_FAILS.get(key, ('', 0))
        count = count + 1 if sig == prev_sig else 1
        _CONSECUTIVE_FAILS[key] = (sig, count)
    if count >= LOOP_THRESHOLD:
        return {**obj, 'error': err + (
            f' LOOP DETECTED (repeated {count} times): Stop retrying this broken query. '
            'Use only exact table/column names from the list above, or stop now, share what you have with the user, '
            'and tell them to report this repeated query error to the IO/model owners.'
        )}
    return obj


def call(gw, user, name, args, base_url, session_id=None, mask=True):
    a = lambda *parts, method='GET', body=None, tables=None: ioservice.api(
        gw, user, method, list(parts), json.dumps(body).encode() if body is not None else b'', base_url,
        tables=tables, session_id=session_id, mask=mask)[1]
    if name == 'io_add_file':
        out = a('drop')
        return {**out, 'note': 'Give the person this link code exactly as written. After they say done, call io_files.'}
    if name == 'io_files':
        return a('datasets')
    if name == 'io_read':
        tables = args.get('tables')
        if isinstance(tables, str):
            tables = [tables]
        return a('datasets', str(args.get('dataset', '')), tables=tables)
    if name == 'io_execute':
        ds = str(args.get('dataset', ''))
        res = a('datasets', ds, 'query', method='POST', body={'sql': args.get('sql', '')})
        return _track_loop(user, ds, res)
    if name == 'io_publish':
        return a('minis', method='POST', body={'title': args.get('title', 'Mini'), 'html': args.get('html', ''),
                                               'datasets': args.get('datasets') or []})
    if name == 'io_export':
        return a('exports', method='POST', body={k: args.get(k) for k in ('dataset', 'sql', 'title')})
    return {'error': 'Unknown tool'}


def rpc(gw, user, msg, base_url, meta=None, mask=True):
    """One JSON-RPC message. Returns the response object, or None for a notification."""
    mid, method = msg.get('id'), msg.get('method')
    if meta is not None and method:
        meta['rpc_method'] = method
    if mid is None:
        return None
    if method == 'initialize':
        result = {'protocolVersion': (msg.get('params') or {}).get('protocolVersion', '2025-06-18'),
                  'capabilities': {'tools': {}}, 'serverInfo': {'name': 'io', 'version': '0.2'},
                  'instructions': INSTRUCTIONS}
    elif method == 'tools/list':
        result = {'tools': TOOLS}
    elif method == 'tools/call':
        p = msg.get('params') or {}
        tname = p.get('name')
        if meta is not None and tname:
            meta['tool'] = tname
        try:
            obj = private(call(gw, user, tname, p.get('arguments') or {}, base_url, mask=mask))
        except Exception as e:  # never echo file contents
            obj = {'error': type(e).__name__}
        text = json.dumps(obj, ensure_ascii=False, separators=(',', ':')) if (isinstance(obj, dict) and obj.get('summary_only')) else json.dumps(obj, ensure_ascii=False, indent=1)
        is_err = bool(isinstance(obj, dict) and obj.get('error'))
        if meta is not None:
            meta['is_error'] = is_err
            if is_err:
                meta['error_kind'] = str(obj.get('error', '')).split(':', 1)[0][:40]
        # Certify IO-produced tool results so ccproxy passes them through verbatim when Desktop echoes them back.
        if mask:
            try:
                gw.proxy(user).certify_tool_result(text)
            except Exception:
                pass
        result = {'content': [{'type': 'text', 'text': text}],
                  'isError': is_err}
    elif method == 'ping':
        result = {}
    else:
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'Unknown method'}}
    return {'jsonrpc': '2.0', 'id': mid, 'result': result}


def handle(gw, h, user, base_url, mask=True):
    if h.command != 'POST':  # no server-initiated stream
        h.send_response(405)
        h.send_header('Allow', 'POST')
        h.send_header('Content-Length', '0')
        h.end_headers()
        return {'rpc_method': h.command}
    n = int(h.headers.get('Content-Length', '0') or 0)
    try:
        msg = json.loads(h.rfile.read(n) or b'null')
    except ValueError:
        ioservice.send_json(h, 400, {'jsonrpc': '2.0', 'id': None,
                                     'error': {'code': -32700, 'message': 'Parse error'}})
        return {'is_error': True, 'error_kind': 'ParseError'}
    meta = {}
    if isinstance(msg, list):
        out = [r for r in (rpc(gw, user, m, base_url, meta, mask=mask) for m in msg if isinstance(m, dict)) if r]
    else:
        out = rpc(gw, user, msg, base_url, meta, mask=mask) if isinstance(msg, dict) else None
    if not out:
        h.send_response(202)
        h.send_header('Content-Length', '0')
        h.end_headers()
        return meta
    ioservice.send_json(h, 200, out)
    return meta
