"""IO's MCP, hosted on IO (Streamable HTTP), so the person's computer needs nothing but stock Claude Desktop.

The local MCP (mcp/io_mcp.py) reads a file the person attached; this one can't reach their disk, so it gives them a
private link where they drop the file in their browser, review what is shared, and come back. Everything else is the
same IO calls. The URL carries the person's MCP secret (Desktop sends no credential headers to a remote MCP without
a helper script on the computer, which is what this avoids).
"""
import json

import ioservice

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
     'description': 'Sheets, tables, columns (with counts of numbers, text and blanks) and sample rows of a shared '
                    'dataset. Hidden columns hold codes such as NAME_001.',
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


def call(gw, user, name, args, base_url):
    a = lambda *parts, method='GET', body=None: ioservice.api(
        gw, user, method, list(parts), json.dumps(body).encode() if body is not None else b'', base_url)[1]
    if name == 'io_add_file':
        out = a('drop')
        return {**out, 'note': 'Give the person this link code exactly as written. After they say done, call io_files.'}
    if name == 'io_files':
        return a('datasets')
    if name == 'io_read':
        return a('datasets', str(args.get('dataset', '')))
    if name == 'io_execute':
        return a('datasets', str(args.get('dataset', '')), 'query', method='POST', body={'sql': args.get('sql', '')})
    if name == 'io_publish':
        return a('minis', method='POST', body={'title': args.get('title', 'Mini'), 'html': args.get('html', ''),
                                               'datasets': args.get('datasets') or []})
    if name == 'io_export':
        return a('exports', method='POST', body={k: args.get(k) for k in ('dataset', 'sql', 'title')})
    return {'error': 'Unknown tool'}


def rpc(gw, user, msg, base_url):
    """One JSON-RPC message. Returns the response object, or None for a notification."""
    mid, method = msg.get('id'), msg.get('method')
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
        try:
            obj = private(call(gw, user, p.get('name'), p.get('arguments') or {}, base_url))
        except Exception as e:  # never echo file contents
            obj = {'error': type(e).__name__}
        result = {'content': [{'type': 'text', 'text': json.dumps(obj, ensure_ascii=False, indent=1)}],
                  'isError': bool(isinstance(obj, dict) and obj.get('error'))}
    elif method == 'ping':
        result = {}
    else:
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'Unknown method'}}
    return {'jsonrpc': '2.0', 'id': mid, 'result': result}


def handle(gw, h, user, base_url):
    if h.command != 'POST':  # no server-initiated stream
        h.send_response(405)
        h.send_header('Allow', 'POST')
        h.send_header('Content-Length', '0')
        h.end_headers()
        return
    n = int(h.headers.get('Content-Length', '0') or 0)
    try:
        msg = json.loads(h.rfile.read(n) or b'null')
    except ValueError:
        return ioservice.send_json(h, 400, {'jsonrpc': '2.0', 'id': None,
                                            'error': {'code': -32700, 'message': 'Parse error'}})
    if isinstance(msg, list):
        out = [r for r in (rpc(gw, user, m, base_url) for m in msg if isinstance(m, dict)) if r]
    else:
        out = rpc(gw, user, msg, base_url) if isinstance(msg, dict) else None
    if not out:
        h.send_response(202)
        h.send_header('Content-Length', '0')
        h.end_headers()
        return
    return ioservice.send_json(h, 200, out)
