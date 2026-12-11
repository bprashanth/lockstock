"""Browser-only Dark-mode Web UI for IO (/app).

Allows people on any browser (Intel Macs, Chromebooks, tablets) to drop their io-<name>.json config file, upload and
review spreadsheets inline, chat with privacy masking and one-click doubtful-PII checks, download real-value Excel
exports, and open live dashboards side-by-side. Every model call routes through the gateway's own loopback /v1/messages
(so ccproxy masking, leak checks, scoped vault, and budget enforcement are never bypassed).
"""
import base64
import collections
import csv
import datetime as dt
import http.client
import io as _io
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import hosted_mcp
import ioservice
from lib import privacy

COOKIE_NAME = 'io_app'
MAX_STEPS = 20
AUTH_WINDOW_S = 60
AUTH_MAX_FAILS = 10
PUBLIC_MINT_WINDOW_S = 3600
PUBLIC_MINT_MAX = 30
RAW_MODEL_ID = 'mistralai/ministral-3b-2512'
RAW_MAX_CHARS = 120_000
VALID_TOOL_NAMES = {t['name'] for t in hosted_mcp.TOOLS}

WEB_MODELS = [
    {'id': RAW_MODEL_ID, 'display_name': 'Small (unmasked)', 'raw': True},
    {'id': 'deepseek/deepseek-v4.1-flash', 'display_name': 'Large (masked)', 'raw': False},
]

_AUTH_LOCK = threading.Lock()
_AUTH_FAILS = collections.defaultdict(list)  # ip -> [monotonic timestamps]
_GUEST_MINTS = collections.defaultdict(list)  # ip -> [monotonic timestamps]

WEB_SYSTEM_NOTE = (
    'The person is chatting in the IO web app. They can drop or add spreadsheets directly in the sidebar or chat box '
    '(or use the link from io_add_file). Always call io_files first when they ask about a file, use io_execute for '
    'exact calculations, io_publish for interactive dashboards, and io_export for downloadable Excel files. Keep '
    'io_publish HTML clean, compact, and self-contained (under 12 KB) so it publishes quickly. Keep answers clear and '
    'concise.'
)


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def _write_private(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(path.suffix + f'.{secrets.token_hex(4)}.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _req_base(gw, h):
    """Return gw.base_path when the incoming request arrived under that prefix, else ''."""
    bp = gw.base_path or ''
    raw = getattr(h, '_raw_path', '') or ''
    if bp and (raw == bp or raw.startswith((bp + '/', bp + '?'))):
        return bp
    return ''


def _is_https(gw, h, req_base):
    if (h.headers.get('X-Forwarded-Proto') or '').lower() == 'https':
        return True
    host = (h.headers.get('Host') or '').split(':', 1)[0].lower()
    if host in ('127.0.0.1', 'localhost', '::1'):
        return False
    return bool(gw.public_url.startswith('https://') and (req_base or not gw.base_path))


def _cookie_header(gw, h, value, req_base, clear=False):
    path = f'{req_base}/app'
    parts = [f'{COOKIE_NAME}={value}', f'Path={path}', 'HttpOnly', 'SameSite=Lax']
    if _is_https(gw, h, req_base):
        parts.append('Secure')
    if clear:
        parts.append('Max-Age=0')
    else:
        parts.append('Max-Age=2592000')  # 30 days
    return '; '.join(parts)


def _client_ip(h):
    cf = (h.headers.get('CF-Connecting-IP') or '').strip()
    if cf:
        return cf
    xff = (h.headers.get('X-Forwarded-For') or '').split(',')[0].strip()
    if xff:
        return xff
    return h.client_address[0] if getattr(h, 'client_address', None) else 'unknown'


def _auth_rate_limited(ip):
    now = time.monotonic()
    with _AUTH_LOCK:
        stamps = [t for t in _AUTH_FAILS.get(ip, ()) if now - t < AUTH_WINDOW_S]
        if stamps:
            _AUTH_FAILS[ip] = stamps
        else:
            _AUTH_FAILS.pop(ip, None)
        return len(stamps) >= AUTH_MAX_FAILS


def _record_auth_fail(ip):
    now = time.monotonic()
    with _AUTH_LOCK:
        stamps = [t for t in _AUTH_FAILS.get(ip, ()) if now - t < AUTH_WINDOW_S]
        stamps.append(now)
        _AUTH_FAILS[ip] = stamps


def _clear_auth_fails(ip):
    with _AUTH_LOCK:
        _AUTH_FAILS.pop(ip, None)


def _read_cookie_key(h):
    raw = h.headers.get('Cookie') or ''
    m = re.search(rf'(?:^|;\s*){COOKIE_NAME}=([^;\s]+)', raw)
    return m.group(1) if m else ''


def _auth_user(gw, h):
    key = _read_cookie_key(h)
    if not key:
        return None, None
    who = gw.keys.lookup(key)
    if not who:
        return None, None
    return who, key


def _ensure_ws(gw, user):
    root = gw.data_dir / user / 'workspace'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return gw.workspace(user)


def _read_json_body(h, max_bytes=2_000_000):
    n = int(h.headers.get('Content-Length', '0') or 0)
    if n < 0 or n > max_bytes:
        h.close_connection = True
        return None, 413
    raw = h.rfile.read(n) if n else b'{}'
    try:
        return json.loads(raw.decode('utf-8') or '{}'), 200
    except (ValueError, UnicodeDecodeError):
        return None, 400


def _drain_small_body(h, max_bytes=4096):
    n = int(h.headers.get('Content-Length', '0') or 0)
    if 0 < n <= max_bytes:
        h.rfile.read(n)
    elif n > max_bytes:
        h.close_connection = True


def _send_json(h, status, obj, cookie=None):
    data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    h.send_response(status)
    if cookie:
        h.send_header('Set-Cookie', cookie)
    if status >= 400 and h.command in ('POST', 'PUT', 'PATCH', 'DELETE'):
        h.send_header('Connection', 'close')
        h.close_connection = True
    h.send_header('Content-Type', 'application/json; charset=utf-8')
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store')
    h.send_header('Referrer-Policy', 'no-referrer')
    h.end_headers()
    h.wfile.write(data)
    return True


def _send_html(h, status, page, cookie=None):
    data = page.encode('utf-8')
    h.send_response(status)
    if cookie:
        h.send_header('Set-Cookie', cookie)
    h.send_header('Content-Type', 'text/html; charset=utf-8')
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store')
    h.send_header('Referrer-Policy', 'no-referrer')
    h.send_header('X-Frame-Options', 'SAMEORIGIN')
    h.end_headers()
    h.wfile.write(data)
    return True


def _sse_start(h):
    h.send_response(200)
    h.send_header('Content-Type', 'text/event-stream; charset=utf-8')
    h.send_header('Cache-Control', 'no-store')
    h.send_header('X-Accel-Buffering', 'no')
    h.send_header('Connection', 'close')
    h.end_headers()
    h.close_connection = True


def _sse_emit(h, event, data):
    chunk = f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'.encode('utf-8')
    h.wfile.write(chunk)
    h.wfile.flush()


# ---------- chats & workspace state ----------

def _valid_chat_id(cid):
    return bool(isinstance(cid, str) and re.fullmatch(r'c_[a-z0-9]{6,24}', cid))


def _chats_dir(ws):
    d = ws.root / 'web_chats'
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def _list_chats(ws):
    d = ws.root / 'web_chats'
    if not d.is_dir():
        return []
    out = []
    for f in d.glob('c_*.json'):
        try:
            obj = json.loads(f.read_text(encoding='utf-8'))
            out.append({
                'id': obj['id'],
                'title': obj.get('title') or 'New chat',
                'updated': obj.get('updated') or obj.get('created') or '',
                'count': len(obj.get('messages') or []),
            })
        except (OSError, ValueError, KeyError):
            continue
    out.sort(key=lambda x: x['updated'], reverse=True)
    return out[:60]


def _load_chat(ws, cid):
    if not _valid_chat_id(cid):
        return None
    f = _chats_dir(ws) / f'{cid}.json'
    if not f.is_file():
        return None
    try:
        return json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _save_chat(ws, chat):
    chat['updated'] = _now()
    _write_private(_chats_dir(ws) / f"{chat['id']}.json", json.dumps(chat, ensure_ascii=False, indent=1))
    return chat


def _new_chat(title='New chat'):
    t = _now()
    return {'id': 'c_' + secrets.token_hex(6), 'title': title, 'created': t, 'updated': t, 'messages': []}


def _delete_chat(ws, cid):
    if not _valid_chat_id(cid):
        return False
    f = _chats_dir(ws) / f'{cid}.json'
    if f.is_file():
        f.unlink()
        return True
    return False


def _list_minis(ws, user, req_base, public_url):
    d = ws.root / 'minis'
    if not d.is_dir():
        return []
    out = []
    for mp in d.glob('*/mini.json'):
        try:
            meta = json.loads(mp.read_text(encoding='utf-8'))
            slug = mp.parent.name
            vers = meta.get('versions') or []
            last = vers[-1] if vers else {}
            tok = meta.get('token') or ''
            rel = f'{req_base}/m/{user}/{slug}/?t={tok}'
            pub = f'{public_url.rstrip("/")}/m/{user}/{slug}/?t={tok}'
            out.append({
                'slug': slug,
                'title': meta.get('title') or slug,
                'version': last.get('v', len(vers)),
                'updated': last.get('at', ''),
                'url': rel,
                'public_url': pub,
            })
        except (OSError, ValueError, KeyError):
            continue
    out.sort(key=lambda x: x['updated'], reverse=True)
    return out[:40]


def _active_scope_info(ws):
    scope = privacy.get_scope(ws.root)
    if scope is None:
        return []
    out = []
    for ds in ws.datasets():
        try:
            if not ws.approved(ds):
                continue
            if ws.file_key(ds) in scope:
                m = ws.meta(ds)
                out.append({'dataset': ds, 'file': m.get('file', ds)})
        except (KeyError, OSError, ValueError):
            continue
    return out


def _pinned_info(ws, sid):
    if not sid:
        return []
    out = []
    for ds in (ws.pinned_datasets(sid) or []):
        try:
            if not ws.approved(ds):
                continue
            m = ws.meta(ds)
            out.append({'dataset': ds, 'file': m.get('file', ds)})
        except (KeyError, OSError, ValueError):
            continue
    return out


def _state_payload(gw, who, req_base, chat_id=None):
    user = who['user']
    ws = _ensure_ws(gw, user)
    drop_tok = ws.drop_token()
    chats = _list_chats(ws)
    eff_cid = chat_id if _valid_chat_id(chat_id) else (chats[0]['id'] if chats else None)
    if eff_cid:
        ws.select_session(eff_cid)
    cols = ws.collections(user, req_base, sid=eff_cid)
    minis = _list_minis(ws, user, req_base, gw.public_url)
    models = list(WEB_MODELS)
    s_qs = f'&s={eff_cid}' if eff_cid else ''
    payload = {
        'user': user,
        'needs_email': _needs_email(gw, user),
        'budget_usd': float(who.get('budget_usd', 5.0)),
        'spent_usd': round(float(gw.usage.spent_usd(user)), 4),
        'drop_url': f'{req_base}/drop/{user}?t={drop_tok}{s_qs}',
        'collections': cols,
        'active_scope': _pinned_info(ws, eff_cid) if eff_cid else [],
        'minis': minis,
        'chats': chats,
        'models': models,
    }
    if chat_id:
        payload['chat'] = _load_chat(ws, chat_id)
    return payload


# ---------- doubtful-PII pre-check & one-click choices ----------

def _pii_state_path(ws):
    return ws.root / 'pii_choices.json'


def _load_pii_state(ws):
    try:
        return json.loads(_pii_state_path(ws).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _find_candidates_for_word(vault, word, limit=6):
    """Find vault entries (real display value + code) containing `word` as a name token."""
    nw = privacy.normalise(word)
    if not nw:
        return []
    out = []
    seen = set()
    for code, real in vault.display.items():
        if not code.startswith(('NAME_', 'ORG_', 'PLACE_')):
            continue
        tokens = [privacy.normalise(w) for w in re.findall(r'[^\W\d_]+', str(real))]
        if nw in tokens:
            key = privacy.normalise(real)
            if key not in seen:
                seen.add(key)
                out.append({'value': real, 'code': code})
                if len(out) >= limit:
                    break
    return out


def _doubtful_hits(gw, user, text):
    if not text or text.strip().lower() in ('done', 'yes', 'no', 'ok', 'thanks', 'thank you'):
        return []
    ws = _ensure_ws(gw, user)
    state = _load_pii_state(ws)
    aliases = dict(state.get('aliases') or {})
    allowed = list(state.get('allowed') or [])
    proxy = gw.proxy(user)
    with proxy.lock, privacy.session_lock(proxy.data_dir):
        proxy.transformer.refresh()
        vault = proxy.transformer.vault
        schemas = proxy.transformer.schema_terms | getattr(proxy.transformer, 'shown_terms', set())
        shield = getattr(proxy.transformer, 'schema_shield', None)
    scanner = privacy.Scanner()
    skip = set(allowed) | set(aliases.keys())
    hits = privacy.find_doubtful_pii(text, vault, scanner=scanner, schema_terms=schemas, skip=skip, shield=shield)
    enriched = []
    for item in hits[:8]:
        row = dict(item)
        if item.get('kind') == 'partial' and item.get('count', 1) > 1:
            row['candidates'] = _find_candidates_for_word(vault, item.get('text', ''))
        elif item.get('code') and item.get('match'):
            row['candidates'] = [{'value': item['match'], 'code': item['code']}]
        else:
            row['candidates'] = []
        enriched.append(row)
    return enriched


def _apply_pii_choices(gw, user, choices):
    ws = _ensure_ws(gw, user)
    state = _load_pii_state(ws)
    aliases = dict(state.get('aliases') or {})
    allowed = list(state.get('allowed') or [])
    proxy = gw.proxy(user)
    with proxy.lock, privacy.session_lock(proxy.data_dir):
        full = privacy._session_map(proxy.data_dir)
        vault_changed = False
        for c in choices:
            if not isinstance(c, dict):
                continue
            frag = str(c.get('text') or '').strip()
            nf = privacy.normalise(frag)
            if not nf:
                continue
            action = c.get('action')
            if action == 'alias' and c.get('code'):
                aliases[nf] = str(c['code'])
                allowed = [x for x in allowed if x != nf]
            elif action == 'hide_new':
                full.token(frag, str(c.get('label') or 'person_name'))
                vault_changed = True
                allowed = [x for x in allowed if x != nf]
            elif action == 'allow':
                if nf not in allowed:
                    allowed.append(nf)
                aliases.pop(nf, None)
        if vault_changed:
            privacy._save(full)
    _write_private(_pii_state_path(ws), json.dumps({'aliases': aliases, 'allowed': allowed, 'pending': []},
                                                   indent=1, ensure_ascii=False))


# ---------- server-side tool loop via loopback /v1/messages ----------

def _anthropic_tools():
    return [{'name': t['name'], 'description': t['description'], 'input_schema': t['inputSchema']}
            for t in hosted_mcp.TOOLS]


def _tool_label(name, args):
    if name == 'io_files':
        return 'Checking shared spreadsheets'
    if name == 'io_read':
        tables = args.get('tables') if isinstance(args, dict) else None
        if isinstance(tables, list) and tables:
            return f'Reading sheet: {tables[0]}'
        return 'Inspecting dataset structure'
    if name == 'io_execute':
        return 'Running private SQL query'
    if name == 'io_publish':
        title = (args.get('title') if isinstance(args, dict) else '') or 'dashboard'
        return f'Publishing dashboard: {title[:40]}'
    if name == 'io_export':
        title = (args.get('title') if isinstance(args, dict) else '') or 'export'
        return f'Creating Excel export: {title[:40]}'
    if name == 'io_add_file':
        return 'Preparing upload link'
    return f'Running {name}'


def _trim_repetition(text):
    """Detect and cut classic small-model degeneration loops (e.g. a 12-120 char phrase repeated 5+ times in a row)."""
    if not isinstance(text, str) or len(text) < 120:
        return text
    m = re.search(r'(.{12,120}?)(?:\s*\1){4,}', text, re.S)
    if not m:
        return text
    head = text[:m.start() + len(m.group(1))].rstrip()
    return (head + '\n\n_(Stopped: model entered a repetition loop.)_').strip()


def _parse_raw_spreadsheet(filename, data):
    """Parse an uploaded .xlsx/.xlsm/.csv directly to plain CSV text for Small (unmasked) pass-through mode."""
    name = re.sub(r'[^\w.\- ()]+', '_', Path(filename).name)[:120] or 'file.xlsx'
    if name.lower().endswith('.csv'):
        for enc in ('utf-8-sig', 'utf-16', 'cp1252', 'latin-1'):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        rows = len(text.splitlines())
        body = f'=== SHEET: {name} ===\n{text}'
        return {'name': name, 'sheets': [name], 'rows': rows, 'text': body[:RAW_MAX_CHARS],
                'truncated': len(body) > RAW_MAX_CHARS}
    from openpyxl import load_workbook
    wb = load_workbook(_io.BytesIO(data), data_only=True, read_only=True)
    parts, total_rows, sheets = [], 0, list(wb.sheetnames)
    try:
        for sname in sheets:
            ws = wb[sname]
            buf = _io.StringIO()
            w = csv.writer(buf)
            for row in ws.iter_rows(values_only=True):
                w.writerow(['' if v is None else v for v in row])
                total_rows += 1
                if buf.tell() > RAW_MAX_CHARS:
                    break
            parts.append(f'=== SHEET: {sname} ===\n' + buf.getvalue())
            if sum(len(p) for p in parts) > RAW_MAX_CHARS:
                break
    finally:
        wb.close()
    body = '\n'.join(parts)
    return {'name': name, 'sheets': sheets, 'rows': total_rows, 'text': body[:RAW_MAX_CHARS],
            'truncated': len(body) > RAW_MAX_CHARS}


def _call_upstream_raw(gw, payload):
    """Send a direct, unmasked request to upstream (OpenRouter) for Small (unmasked) mode. Zero masking, zero tools."""
    url = gw.upstream.rstrip('/') + '/v1/messages'
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=body, method='POST', headers={
        'Authorization': 'Bearer ' + gw.upstream_key,
        'Content-Type': 'application/json',
        'anthropic-version': '2023-06-01',
        'User-Agent': 'IO-WebApp-Raw/1.0',
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as e:
        raw = e.read().decode('utf-8', 'replace')
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = {'type': 'error', 'error': {'message': raw[:200] or f'HTTP {e.code}'}}
        return e.code, obj


def _call_messages_loopback(port, key, payload):
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=300)
    try:
        conn.request('POST', '/v1/messages', body=body, headers={
            'Authorization': 'Bearer ' + key,
            'Content-Type': 'application/json',
            'Content-Length': str(len(body)),
            'User-Agent': 'IO-WebApp/1.0',
        })
        resp = conn.getresponse()
        raw = resp.read()
        try:
            obj = json.loads(raw.decode('utf-8') or '{}')
        except ValueError:
            obj = {'type': 'error', 'error': {'message': f'Unexpected response (HTTP {resp.status})'}}
        return resp.status, obj
    finally:
        conn.close()


def _extract_relative_url(full_url, public_url, req_base):
    """Turn a full public URL into a same-origin path matching the current browser prefix."""
    pub = (public_url or '').rstrip('/')
    if pub and full_url.startswith(pub + '/'):
        suffix = full_url[len(pub):]
        return f'{req_base}{suffix}'
    parsed = urlsplit(full_url)
    path = parsed.path
    if parsed.query:
        path += '?' + parsed.query
    return path


def _text_blocks(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ''
    return '\n\n'.join(b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text' and b.get('text'))


def _handle_chat(gw, h, who, key, req_base):
    user = who['user']
    body, st = _read_json_body(h)
    if st != 200 or not isinstance(body, dict):
        return _send_json(h, st if st != 200 else 400, {'error': 'Bad request'})
    message = str(body.get('message') or '').strip()
    if not message:
        return _send_json(h, 400, {'error': 'Message is required'})
    if gw.usage.spent_usd(user) >= float(who.get('budget_usd', 5.0)):
        return _send_json(h, 402, {'error': 'Your IO budget is used up.'})

    ws = _ensure_ws(gw, user)
    cid = body.get('chat_id')
    chat = _load_chat(ws, cid) if cid else None
    if chat is None:
        title = re.sub(r'\s+', ' ', message)[:52]
        chat = _new_chat(title=title)

    model = body.get('model')
    allowed_ids = {m['id'] for m in WEB_MODELS}
    if model not in allowed_ids:
        model = WEB_MODELS[0]['id']

    # Direct pass-through mode for Small (unmasked): bypasses ccproxy, DuckDB, and workspace/datasets completely.
    if model == RAW_MODEL_ID:
        _sse_start(h)
        _sse_emit(h, 'start', {'chat_id': chat['id'], 'title': chat['title']})
        _sse_emit(h, 'status', {'text': 'Sending direct (unmasked)...'})
        raw_files = chat.get('raw_files') or []
        raw_ctx = '\n\n'.join(f['text'] for f in raw_files if f.get('text'))
        api_messages = []
        for idx, m in enumerate((chat.get('messages') or [])[-24:]):
            role = m.get('role')
            txt = m.get('text') or ''
            if role in ('user', 'assistant') and txt:
                if idx == 0 and role == 'user' and raw_ctx:
                    txt = f"Here is the spreadsheet data:\n\n{raw_ctx}\n\nQuestion:\n{txt}"
                api_messages.append({'role': role, 'content': txt})
        cur_msg = message
        if not api_messages and raw_ctx:
            cur_msg = f"Here is the spreadsheet data:\n\n{raw_ctx}\n\nQuestion:\n{message}"
        api_messages.append({'role': 'user', 'content': cur_msg})
        chat['messages'].append({'role': 'user', 'text': message, 'at': _now()})
        if len(chat['messages']) == 1:
            chat['title'] = re.sub(r'\s+', ' ', message)[:52]
        _save_chat(ws, chat)
        payload = {
            'model': model,
            'max_tokens': 4096,
            'temperature': 0.2,
            'messages': api_messages,
        }
        t0 = time.monotonic()
        try:
            status, resp = _call_upstream_raw(gw, payload)
        except Exception as e:
            _sse_emit(h, 'error', {'message': f'Upstream error: {type(e).__name__}'})
            _sse_emit(h, 'done', {'error': True})
            return True
        if status != 200 or resp.get('type') == 'error':
            err_msg = ((resp.get('error') or {}).get('message') if isinstance(resp, dict) else None) or f'Request failed (HTTP {status})'
            _sse_emit(h, 'error', {'message': err_msg})
            _sse_emit(h, 'done', {'error': True})
            return True
        usage = resp.get('usage') if isinstance(resp.get('usage'), dict) else {}
        if usage:
            gw.usage.add(user, model, usage)
        gw.log(user, {'time': _now(), 'method': 'POST', 'path': '/app/chat', 'status': 'passthrough',
                      'model': model, 'usage': usage, 'duration_ms': int((time.monotonic() - t0) * 1000)})
        answer_text = _trim_repetition(_text_blocks(resp.get('content')).strip()) or 'Done.'
        if resp.get('stop_reason') == 'max_tokens':
            answer_text += '\n\n_(Reply was cut short by the output limit. Ask me to continue in a follow-up message.)_'
        chat['messages'].append({'role': 'assistant', 'text': answer_text, 'steps': [], 'artifacts': [],
                                 'mode': 'passthrough', 'at': _now()})
        _save_chat(ws, chat)
        _sse_emit(h, 'answer', {
            'chat_id': chat['id'], 'title': chat['title'], 'text': answer_text,
            'steps': [], 'artifacts': [],
            'budget_usd': float(who.get('budget_usd', 5.0)),
            'spent_usd': round(float(gw.usage.spent_usd(user)), 4),
        })
        _sse_emit(h, 'done', {'ok': True})
        return True

    ws.select_session(chat['id'])

    skip_doubt = bool(body.get('skip_doubt'))
    if not skip_doubt and who.get('mode', 'protect') == 'protect':
        hits = _doubtful_hits(gw, user, message)
        if hits:
            _sse_start(h)
            _sse_emit(h, 'doubt', {'chat_id': chat['id'], 'message': message, 'hits': hits})
            _sse_emit(h, 'done', {'paused': True})
            return True

    _sse_start(h)
    _sse_emit(h, 'start', {'chat_id': chat['id'], 'title': chat['title']})

    api_messages = []
    for m in (chat.get('messages') or [])[-24:]:
        role = m.get('role')
        txt = m.get('text') or ''
        if role in ('user', 'assistant') and txt:
            api_messages.append({'role': role, 'content': txt})
    api_messages.append({'role': 'user', 'content': message})
    chat['messages'].append({'role': 'user', 'text': message, 'at': _now()})
    if len(chat['messages']) == 1:
        chat['title'] = re.sub(r'\s+', ' ', message)[:52]
    _save_chat(ws, chat)

    tools = _anthropic_tools()
    steps = []
    artifacts = []
    final_chunks = []
    truncated = False
    seen_tool_calls = collections.Counter()
    proxy = gw.proxy(user)
    port = h.server.server_port

    for step_idx in range(MAX_STEPS):
        _sse_emit(h, 'status', {'text': 'Thinking...' if step_idx == 0 else 'Analyzing tool results...'})
        payload = {
            'model': model,
            'max_tokens': 32768,
            'system': WEB_SYSTEM_NOTE,
            'metadata': {'user_id': json.dumps({'session_id': chat['id']})},
            'tools': tools,
            'messages': api_messages,
            'stream': False,
        }
        try:
            status, resp = _call_messages_loopback(port, key, payload)
        except Exception as e:
            _sse_emit(h, 'error', {'message': f'Gateway connection error: {type(e).__name__}'})
            _sse_emit(h, 'done', {'error': True})
            return True

        if status != 200 or resp.get('type') == 'error':
            err_msg = ((resp.get('error') or {}).get('message') if isinstance(resp, dict) else None) or f'Request failed (HTTP {status})'
            _sse_emit(h, 'error', {'message': err_msg})
            _sse_emit(h, 'done', {'error': True})
            return True

        content = resp.get('content') if isinstance(resp.get('content'), list) else []
        tool_uses = [b for b in content if isinstance(b, dict) and b.get('type') == 'tool_use']
        step_text = _text_blocks(content).strip()
        stop_reason = resp.get('stop_reason')

        if not tool_uses or stop_reason != 'tool_use':
            if step_text:
                final_chunks.append(step_text)
            if stop_reason == 'max_tokens':
                truncated = True
            break

        # Keep assistant turn with coded tool inputs so ccproxy's tool_use_ledger matches cleanly on the next turn.
        echo_content = []
        tool_results = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get('type') != 'tool_use':
                echo_content.append(block)
                continue
            tid = block.get('id') or ('toolu_' + secrets.token_hex(6))
            tname = block.get('name') or ''
            shown_input = block.get('input') if isinstance(block.get('input'), dict) else {}
            coded_input = shown_input
            try:
                with proxy.lock:
                    hit = proxy.transformer.tool_use_ledger.get(tid)
                    if hit and isinstance(hit[1], dict):
                        coded_input = hit[1]
            except Exception:
                pass
            echo_content.append({**block, 'id': tid, 'input': coded_input})
            label = _tool_label(tname, coded_input)
            step_rec = {'tool': tname, 'label': label}
            steps.append(step_rec)
            _sse_emit(h, 'step', step_rec)

            call_sig = (tname, json.dumps(coded_input, sort_keys=True, ensure_ascii=False))
            seen_tool_calls[call_sig] += 1
            if tname not in VALID_TOOL_NAMES:
                raw_res = {'error': f'Unknown tool. Available tools: {", ".join(sorted(VALID_TOOL_NAMES))}'}
            elif seen_tool_calls[call_sig] > 3:
                raw_res = {'error': 'Loop detected: stop repeating the exact same tool call and answer the user now.'}
            else:
                try:
                    raw_res = hosted_mcp.call(gw, user, tname, coded_input, gw.public_url, session_id=chat['id'])
                except Exception as e:
                    raw_res = {'error': type(e).__name__}

            # Capture structured UI cards for live dashboards and Excel exports before stripping _url.
            if isinstance(raw_res, dict) and raw_res.get('_url'):
                pub_u = str(raw_res['_url'])
                rel_u = _extract_relative_url(pub_u, gw.public_url, req_base)
                if tname == 'io_publish':
                    art = {
                        'kind': 'mini',
                        'title': ws.restore(str(coded_input.get('title') or raw_res.get('slug') or 'Dashboard')),
                        'slug': raw_res.get('slug') or '',
                        'version': raw_res.get('version') or 1,
                        'url': rel_u,
                        'public_url': pub_u,
                    }
                    artifacts.append(art)
                    _sse_emit(h, 'artifact', art)
                elif tname == 'io_export':
                    art = {
                        'kind': 'export',
                        'title': ws.restore(str(coded_input.get('title') or 'Export')),
                        'rows': raw_res.get('rows', 0),
                        'url': rel_u,
                        'public_url': pub_u,
                    }
                    artifacts.append(art)
                    _sse_emit(h, 'artifact', art)

            pub_obj = hosted_mcp.private(raw_res)
            text = (json.dumps(pub_obj, ensure_ascii=False, separators=(',', ':'))
                    if (isinstance(pub_obj, dict) and pub_obj.get('summary_only'))
                    else json.dumps(pub_obj, ensure_ascii=False, indent=1))
            is_err = bool(isinstance(pub_obj, dict) and pub_obj.get('error'))
            try:
                proxy.certify_tool_result(text)
            except Exception:
                pass
            tool_results.append({
                'type': 'tool_result',
                'tool_use_id': tid,
                'content': text,
                **({'is_error': True} if is_err else {}),
            })

        api_messages.append({'role': 'assistant', 'content': echo_content})
        api_messages.append({'role': 'user', 'content': tool_results})

    if truncated:
        final_chunks.append('_(Reply was cut short by the output limit. Ask me to continue or publish the dashboard in a follow-up message.)_')
    answer_text = _trim_repetition('\n\n'.join(final_chunks).strip()) or 'Done.'
    chat['messages'].append({'role': 'assistant', 'text': answer_text, 'steps': steps, 'artifacts': artifacts, 'at': _now()})
    _save_chat(ws, chat)

    _sse_emit(h, 'answer', {
        'chat_id': chat['id'],
        'title': chat['title'],
        'text': answer_text,
        'steps': steps,
        'artifacts': artifacts,
        'budget_usd': float(who.get('budget_usd', 5.0)),
        'spent_usd': round(float(gw.usage.spent_usd(user)), 4),
    })
    _sse_emit(h, 'done', {'ok': True})
    return True


def _cf_verified_email(h):
    """Extract verified email from Cloudflare Access headers on /app/join.
    Requires both Cf-Access-Authenticated-User-Email and an unexpired Cf-Access-Jwt-Assertion whose payload email
    matches, so a misconfigured Bypass rule or spoofed header cannot mint keys."""
    email = (h.headers.get('Cf-Access-Authenticated-User-Email') or '').strip().lower()
    jwt_tok = (h.headers.get('Cf-Access-Jwt-Assertion') or '').strip()
    if not email or '@' not in email or not jwt_tok:
        return None
    parts = jwt_tok.split('.')
    if len(parts) != 3:
        return None
    try:
        pad = '=' * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode('utf-8'))
    except Exception:
        return None
    jwt_email = str(payload.get('email') or '').strip().lower()
    exp = payload.get('exp')
    if jwt_email != email:
        return None
    if not isinstance(exp, (int, float)) or exp < time.time() - 60:
        return None
    return email


def _join_allowlist_budget(gw, email):
    """Check optional ~/.config/lockstock/join_allowlist.txt (lines: 'email [budget]' or '@domain [budget]').
    Returns (allowed: bool, budget_usd: float)."""
    default_budget = float(os.environ.get('LOCKSTOCK_JOIN_BUDGET_USD', '3.0'))
    p = gw.config_dir / 'join_allowlist.txt'
    if not p.is_file():
        return True, default_budget
    domain = '@' + email.split('@', 1)[1]
    domain_hit = None
    for raw in p.read_text(encoding='utf-8').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        toks = line.split()
        entry = toks[0].lower()
        try:
            b = float(toks[1]) if len(toks) > 1 else default_budget
        except ValueError:
            b = default_budget
        if entry == email:
            return True, b
        if entry.startswith('@') and entry == domain:
            domain_hit = b
    if domain_hit is not None:
        return True, domain_hit
    return False, default_budget


def _provision_for_email(gw, email, budget_usd):
    """Idempotently map verified email -> username + io-<user>.json config (reusing valid existing config)."""
    emails_path = gw.config_dir / 'emails.json'
    with gw.lock:
        try:
            emap = json.loads(emails_path.read_text(encoding='utf-8')) if emails_path.is_file() else {}
        except (OSError, ValueError):
            emap = {}
        user = emap.get(email)
        if not user:
            local = email.split('@', 1)[0]
            base = re.sub(r'[^a-z0-9]+', '', local.lower())[:20] or 'user'
            taken = set(emap.values()) | {v.get('user') for v in gw.keys.load().values() if isinstance(v, dict)}
            if gw.data_dir.is_dir():
                taken |= {d.name for d in gw.data_dir.iterdir() if d.is_dir()}
            cand, n = base, 2
            while cand in taken:
                cand = f'{base[:17]}{n}'
                n += 1
            user = cand
            emap[email] = user
            _write_private(emails_path, json.dumps(emap, indent=1, sort_keys=True))
    cfg_path = gw.data_dir / 'run' / f'io-{user}.json'
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
            key = cfg.get('inferenceGatewayApiKey', '')
            if key and gw.keys.lookup(key):
                _ensure_ws(gw, user)
                return user, key, cfg
        except (OSError, ValueError):
            pass
    key, mcp = gw.keys.issue(user, budget_usd=budget_usd)
    cfg = gw.make_event_config(key, mcp)
    _write_private(cfg_path, json.dumps(cfg, indent=2))
    _ensure_ws(gw, user)
    return user, key, cfg


_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _needs_email(gw, user):
    p = gw.data_dir / user / 'guest.json'
    if not p.is_file():
        return False
    try:
        info = json.loads(p.read_text(encoding='utf-8'))
        return not bool((info.get('email') or '').strip())
    except (OSError, ValueError):
        return False


def _save_guest_email(gw, user, email):
    p = gw.data_dir / user / 'guest.json'
    try:
        info = json.loads(p.read_text(encoding='utf-8')) if p.is_file() else {'user': user}
    except (OSError, ValueError):
        info = {'user': user}
    info['email'] = email
    info['email_at'] = _now()
    _write_private(p, json.dumps(info, indent=1))
    reg = gw.config_dir / 'public_emails.json'
    with gw.lock:
        try:
            rmap = json.loads(reg.read_text(encoding='utf-8')) if reg.is_file() else {}
        except (OSError, ValueError):
            rmap = {}
        rmap[user] = {'email': email, 'at': info['email_at']}
        _write_private(reg, json.dumps(rmap, indent=1, sort_keys=True))


def _provision_guest(gw, budget_usd=None):
    """Auto-assign a unique username (user-<6 hex>) + IO key/config for a public /app visitor."""
    if budget_usd is None:
        try:
            budget_usd = float(os.environ.get('LOCKSTOCK_PUBLIC_BUDGET_USD',
                                              os.environ.get('LOCKSTOCK_JOIN_BUDGET_USD', '3.0')))
        except ValueError:
            budget_usd = 3.0
    with gw.lock:
        taken = {v.get('user') for v in gw.keys.load().values() if isinstance(v, dict)}
        if gw.data_dir.is_dir():
            taken |= {d.name for d in gw.data_dir.iterdir() if d.is_dir()}
        user = f'user-{secrets.token_hex(3)}'
        while user in taken:
            user = f'user-{secrets.token_hex(3)}'
        key, mcp = gw.keys.issue(user, budget_usd=budget_usd)
    cfg = gw.make_event_config(key, mcp)
    _write_private(gw.data_dir / 'run' / f'io-{user}.json', json.dumps(cfg, indent=2))
    _ensure_ws(gw, user)
    _write_private(gw.data_dir / user / 'guest.json', json.dumps({'user': user, 'email': None, 'created': _now()}, indent=1))
    return user, key, cfg


def _guest_mint_allowed(ip):
    now = time.monotonic()
    with _AUTH_LOCK:
        stamps = [t for t in _GUEST_MINTS.get(ip, ()) if now - t < PUBLIC_MINT_WINDOW_S]
        if len(stamps) >= PUBLIC_MINT_MAX:
            _GUEST_MINTS[ip] = stamps
            return False
        stamps.append(now)
        _GUEST_MINTS[ip] = stamps
        return True


def _get_or_mint_user_config(gw, who, cur_key):
    """Return (filename, cfg_dict, new_key_or_None) for an already signed-in /app user clicking Download keys."""
    user = who['user']
    cfg_path = gw.data_dir / 'run' / f'io-{user}.json'
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
            k = cfg.get('inferenceGatewayApiKey', '')
            if k and gw.keys.lookup(k):
                return f'io-{user}.json', cfg, None
        except (OSError, ValueError):
            pass
    key, mcp = gw.keys.issue(user, mode=who.get('mode', 'protect'), budget_usd=float(who.get('budget_usd', 3.0)))
    cfg = gw.make_event_config(key, mcp)
    _write_private(cfg_path, json.dumps(cfg, indent=2))
    return f'io-{user}.json', cfg, key


def _send_config_download(h, filename, cfg, cookie=None):
    data = (json.dumps(cfg, indent=2) + '\n').encode('utf-8')
    h.send_response(200)
    if cookie:
        h.send_header('Set-Cookie', cookie)
    h.send_header('Content-Type', 'application/json; charset=utf-8')
    h.send_header('Content-Disposition', f'attachment; filename="{filename}"')
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store, private')
    h.send_header('Referrer-Policy', 'no-referrer')
    h.end_headers()
    h.wfile.write(data)
    return True


def _join_page(email, user, app_url, keys_url):
    import html as _html
    e = _html.escape(email)
    u = _html.escape(user)
    au = _html.escape(app_url)
    ku = _html.escape(keys_url)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>IO - Join</title>
<style>
:root{{--bg:#212329;--surface:#2a2d34;--line:#363b45;--ink:#ecebe6;--muted:#989ca6;--accent:#e2a05f;--accent-ink:#1a1c20;--accent-soft:rgba(226,160,95,.14)}}
*{{box-sizing:border-box}} html,body{{height:100%;margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif;display:flex;align-items:center;justify-content:center;padding:24px}}
.card{{width:100%;max-width:360px;background:var(--surface);border:1px solid var(--line);border-radius:18px;padding:26px;display:flex;flex-direction:column;gap:16px;box-shadow:0 10px 30px rgba(0,0,0,.35)}}
.brand{{display:flex;align-items:center;gap:9px;font-weight:600;font-size:15.5px}}
.mark{{width:26px;height:26px;border-radius:7px;background:var(--accent-soft);border:1px solid var(--accent);display:inline-flex;align-items:center;justify-content:center;color:var(--accent)}}
.sub{{color:var(--muted);font-size:13px;margin:0;word-break:break-all}}
.acts{{display:flex;flex-direction:column;gap:10px;margin-top:4px}}
.btn{{display:inline-flex;align-items:center;justify-content:center;padding:10px 14px;border-radius:10px;border:1px solid var(--line);text-decoration:none;color:var(--ink);font-weight:600;font-size:14px}}
.btn:hover{{border-color:var(--accent)}}
.btn.primary{{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}}
</style></head><body>
<div class="card">
  <div class="brand"><span class="mark"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><circle cx="12" cy="12" r="6"/></svg></span><span>IO</span></div>
  <p class="sub">{e} ({u})</p>
  <div class="acts">
    <a class="btn primary" href="{au}">Open Web App</a>
    <a class="btn" href="{ku}" download="io-{u}.json">Download keys</a>
  </div>
</div></body></html>"""


def handle_join(gw, h, path):
    """Handle /app/join and /app/join/keys behind Cloudflare Access Email OTP."""
    req_base = _req_base(gw, h)
    if h.command != 'GET':
        _send_json(h, 405, {'error': 'Method not allowed'})
        return True, None, 405
    email = _cf_verified_email(h)
    if not email:
        _send_html(h, 403, '<!doctype html><body style="background:#212329;color:#ecebe6;font:15px system-ui;padding:40px">Sign in with Cloudflare Access first.</body>')
        return True, None, 403
    allowed, budget = _join_allowlist_budget(gw, email)
    if not allowed:
        _send_html(h, 403, '<!doctype html><body style="background:#212329;color:#ecebe6;font:15px system-ui;padding:40px">Your email is not on the invite list.</body>')
        return True, None, 403
    user, key, cfg = _provision_for_email(gw, email, budget)
    cookie = _cookie_header(gw, h, key, req_base, clear=False)
    if path == '/app/join/keys':
        _send_config_download(h, f'io-{user}.json', cfg, cookie=cookie)
        return True, user, 200
    if path == '/app/join':
        page = _join_page(email, user, f'{req_base}/app', f'{req_base}/app/join/keys')
        data = page.encode('utf-8')
        h.send_response(200)
        h.send_header('Set-Cookie', cookie)
        h.send_header('Content-Type', 'text/html; charset=utf-8')
        h.send_header('Content-Length', str(len(data)))
        h.send_header('Cache-Control', 'no-store')
        h.send_header('Referrer-Policy', 'no-referrer')
        h.end_headers()
        h.wfile.write(data)
        return True, user, 200
    _send_json(h, 404, {'error': 'Not found'})
    return True, user, 404


# ---------- HTTP router ----------

def handle(gw, h, path):
    """Handle /app and /app/* routes. Returns (handled: bool, user: str|None, status: str|int)."""
    req_base = _req_base(gw, h)

    if path == '/app/' and h.command in ('GET', 'HEAD'):
        h.send_response(302)
        h.send_header('Location', f'{req_base}/app')
        h.send_header('Content-Length', '0')
        h.end_headers()
        return True, None, 302

    if path == '/app' and h.command in ('GET', 'HEAD'):
        qs = parse_qs(h.path.split('?', 1)[1]) if '?' in h.path else {}
        who, _ = _auth_user(gw, h)
        cookie = None
        assigned_user = who['user'] if who else None
        if h.command == 'GET' and not who and (qs.get('login') or [''])[0] != '1':
            email = _cf_verified_email(h)
            if email:
                allowed, budget = _join_allowlist_budget(gw, email)
                if allowed:
                    assigned_user, key, _ = _provision_for_email(gw, email, budget)
                    who = gw.keys.lookup(key)
                    cookie = _cookie_header(gw, h, key, req_base, clear=False)
            elif _guest_mint_allowed(_client_ip(h)):
                assigned_user, key, _ = _provision_guest(gw)
                who = gw.keys.lookup(key)
                cookie = _cookie_header(gw, h, key, req_base, clear=False)
        page = WEB_HTML.replace('<html lang="en">', f'<html lang="en" data-auth="{"1" if who else "0"}">', 1)
        if h.command == 'HEAD':
            data = page.encode('utf-8')
            h.send_response(200)
            h.send_header('Content-Type', 'text/html; charset=utf-8')
            h.send_header('Content-Length', str(len(data)))
            h.send_header('Cache-Control', 'no-store')
            h.send_header('Referrer-Policy', 'no-referrer')
            h.send_header('X-Frame-Options', 'SAMEORIGIN')
            h.end_headers()
            return True, assigned_user, 200
        _send_html(h, 200, page, cookie=cookie)
        return True, assigned_user, 200

    if path == '/app/auth' and h.command == 'POST':
        ip = _client_ip(h)
        if _auth_rate_limited(ip):
            _send_json(h, 429, {'error': 'Too many attempts. Wait a minute and try again.'})
            return True, None, 429
        body, st = _read_json_body(h, max_bytes=100_000)
        if st != 200 or not isinstance(body, dict):
            _send_json(h, st if st != 200 else 400, {'error': 'Invalid JSON'})
            return True, None, st
        key = str(body.get('key') or body.get('inferenceGatewayApiKey') or '').strip()
        who = gw.keys.lookup(key)
        if not who:
            _record_auth_fail(ip)
            _send_json(h, 401, {'error': 'Unknown IO key'})
            return True, None, 401
        _clear_auth_fails(ip)
        user = who['user']
        _ensure_ws(gw, user)
        cookie = _cookie_header(gw, h, key, req_base, clear=False)
        _send_json(h, 200, {'ok': True, 'user': user}, cookie=cookie)
        return True, user, 200

    if path == '/app/logout' and h.command == 'POST':
        if h.headers.get('X-IO-App') != '1':
            _send_json(h, 403, {'error': 'Missing app header'})
            return True, None, 403
        _drain_small_body(h)
        who, _ = _auth_user(gw, h)
        cookie = _cookie_header(gw, h, '', req_base, clear=True)
        _send_json(h, 200, {'ok': True}, cookie=cookie)
        return True, (who['user'] if who else None), 200

    # All remaining /app/* endpoints require a valid io_app cookie.
    who, key = _auth_user(gw, h)
    if not who:
        _send_json(h, 401, {'error': 'Not signed in'})
        return True, None, 401
    user = who['user']

    # CSRF defense-in-depth on state-mutating routes.
    if h.command in ('POST', 'DELETE') and h.headers.get('X-IO-App') != '1':
        _send_json(h, 403, {'error': 'Missing app header'})
        return True, user, 403

    if path == '/app/state' and h.command == 'GET':
        qs = parse_qs(h.path.split('?', 1)[1]) if '?' in h.path else {}
        cid = (qs.get('chat') or [''])[0] or None
        _send_json(h, 200, _state_payload(gw, who, req_base, chat_id=cid))
        return True, user, 200

    if path == '/app/email' and h.command == 'POST':
        body, st = _read_json_body(h, max_bytes=4096)
        if st != 200 or not isinstance(body, dict):
            _send_json(h, st if st != 200 else 400, {'error': 'Invalid JSON'})
            return True, user, st
        email = str(body.get('email') or '').strip().lower()
        if not email or len(email) > 254 or not _EMAIL_RE.match(email):
            _send_json(h, 400, {'error': 'Enter a valid email address.'})
            return True, user, 400
        _save_guest_email(gw, user, email)
        _send_json(h, 200, {'ok': True, 'user': user, 'email': email})
        return True, user, 200

    if _needs_email(gw, user):
        _send_json(h, 403, {'error': 'Enter your email first.'})
        return True, user, 403

    if path == '/app/keys' and h.command == 'GET':
        fname, cfg, new_key = _get_or_mint_user_config(gw, who, key)
        cookie = _cookie_header(gw, h, new_key, req_base, clear=False) if new_key else None
        _send_config_download(h, fname, cfg, cookie=cookie)
        return True, user, 200

    if path == '/app/chats' and h.command == 'POST':
        body, st = _read_json_body(h, max_bytes=10_000)
        if st != 200 or not isinstance(body, dict):
            _send_json(h, st if st != 200 else 400, {'error': 'Invalid JSON'})
            return True, user, st
        ws = _ensure_ws(gw, user)
        title = str(body.get('title') or '').strip()[:52] or 'New chat'
        chat = _save_chat(ws, _new_chat(title=title))
        ws.select_session(chat['id'])
        _send_json(h, 200, {'chat': chat})
        return True, user, 200

    if path == '/app/pin' and h.command == 'POST':
        body, st = _read_json_body(h, max_bytes=50_000)
        if st != 200 or not isinstance(body, dict):
            _send_json(h, st if st != 200 else 400, {'error': 'Invalid JSON'})
            return True, user, st
        ws = _ensure_ws(gw, user)
        cid = body.get('chat_id')
        if not _valid_chat_id(cid):
            _send_json(h, 400, {'error': 'Valid chat_id required'})
            return True, user, 400
        ds = str(body.get('dataset') or '')
        act = body.get('action')
        try:
            ws.select_session(cid)
            if act == 'pin':
                if not ws.approved(ds):
                    _send_json(h, 400, {'error': 'Dataset is not approved yet'})
                    return True, user, 400
                pinned = ws.pin_dataset(ds, sid=cid) or []
            elif act == 'unpin':
                pinned = ws.unpin_dataset(ds, sid=cid) or []
            elif act == 'archive':
                ws.archive_dataset(ds, True)
                pinned = ws.pinned_datasets(cid) or []
            else:
                _send_json(h, 400, {'error': 'Unknown action'})
                return True, user, 400
        except KeyError:
            _send_json(h, 404, {'error': 'Unknown dataset'})
            return True, user, 404
        _send_json(h, 200, {'ok': True, 'pinned': pinned})
        return True, user, 200

    if path.startswith('/app/chats/') and path.count('/') == 3:
        cid = path.split('/')[3]
        ws = _ensure_ws(gw, user)
        if h.command == 'GET':
            chat = _load_chat(ws, cid)
            if not chat:
                _send_json(h, 404, {'error': 'Chat not found'})
                return True, user, 404
            _send_json(h, 200, {'chat': chat})
            return True, user, 200
        if h.command == 'DELETE':
            _drain_small_body(h)
            _delete_chat(ws, cid)
            _send_json(h, 200, {'ok': True})
            return True, user, 200

    if path == '/app/pii-choice' and h.command == 'POST':
        body, st = _read_json_body(h, max_bytes=100_000)
        if st != 200 or not isinstance(body, dict):
            _send_json(h, st if st != 200 else 400, {'error': 'Invalid JSON'})
            return True, user, st
        choices = body.get('choices')
        if not isinstance(choices, list):
            _send_json(h, 400, {'error': 'choices must be a list'})
            return True, user, 400
        _apply_pii_choices(gw, user, choices)
        _send_json(h, 200, {'ok': True})
        return True, user, 200

    if path == '/app/raw-file' and h.command == 'POST':
        n = int(h.headers.get('Content-Length', '0') or 0)
        if not 0 < n <= 20 * 1024 * 1024:
            _send_json(h, 413, {'error': 'File must be between 1 byte and 20 MB'})
            return True, user, 413
        fname = unquote(h.headers.get('X-IO-Filename', 'file.xlsx'))
        if not re.search(r'\.(xlsx|xlsm|csv)$', fname, re.I):
            _send_json(h, 415, {'error': 'Only .xlsx, .xlsm, or .csv files are supported'})
            return True, user, 415
        cid = h.headers.get('X-IO-Chat', '')
        ws = _ensure_ws(gw, user)
        chat = _load_chat(ws, cid) if _valid_chat_id(cid) else None
        if chat is None:
            chat = _new_chat(title=Path(fname).stem[:52])
        raw_bytes = h.rfile.read(n)
        try:
            parsed = _parse_raw_spreadsheet(fname, raw_bytes)
        except Exception:
            _send_json(h, 422, {'error': 'Could not read spreadsheet'})
            return True, user, 422
        chat['raw_files'] = [parsed]
        _save_chat(ws, chat)
        _send_json(h, 200, {'ok': True, 'chat_id': chat['id'], 'file': parsed['name'],
                            'sheets': parsed['sheets'], 'rows': parsed['rows'], 'truncated': parsed['truncated']})
        return True, user, 200

    if path == '/app/chat' and h.command == 'POST':
        _handle_chat(gw, h, who, key, req_base)
        return True, user, 'chat'

    _send_json(h, 404, {'error': 'Not found'})
    return True, user, 404


# ---------- Self-contained Dark-first SPA (no external CDNs) ----------

WEB_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>IO</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%23212329'/%3E%3Crect x='6' y='6' width='20' height='20' rx='3.5' fill='none' stroke='%23e2a05f' stroke-width='2.4'/%3E%3Ccircle cx='16' cy='16' r='5' fill='none' stroke='%23e2a05f' stroke-width='2.4'/%3E%3C/svg%3E">
<style>
:root {
  --bg: #212329;
  --rail: #191b20;
  --surface: #2a2d34;
  --surface2: #32363f;
  --line: #363b45;
  --ink: #ecebe6;
  --muted: #989ca6;
  --accent: #e2a05f;
  --accent-ink: #1a1c20;
  --accent-soft: rgba(226, 160, 95, 0.14);
  --ok: #6cc28e;
  --ok-soft: rgba(108, 194, 142, 0.14);
  --bad: #e38686;
  --shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
  --font: -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif;
  --mono: ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace;
}
html[data-theme="light"] {
  --bg: #f7f5f0;
  --rail: #efece5;
  --surface: #fffdfa;
  --surface2: #f3efe7;
  --line: #e2ddd3;
  --ink: #1d1e1c;
  --muted: #6c6960;
  --accent: #1d5c45;
  --accent-ink: #ffffff;
  --accent-soft: rgba(29, 92, 69, 0.10);
  --ok: #1d5c45;
  --ok-soft: rgba(29, 92, 69, 0.10);
  --bad: #b54545;
  --shadow: 0 8px 24px rgba(29, 30, 28, 0.08);
}
* { box-sizing: border-box; }
html, body { height: 100%; margin: 0; background: var(--bg); color: var(--ink); font: 14.5px/1.55 var(--font); -webkit-font-smoothing: antialiased; }
button, input, textarea, select { font: inherit; color: inherit; }
a { color: var(--accent); }
.hidden { display: none !important; }

/* Login & Email Views */
#login-view, #email-view {
  min-height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center;
  padding: 24px; position: relative;
}
#email-input {
  width: 100%; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--line);
  background: var(--bg); color: var(--ink); outline: none;
}
#email-input:focus { border-color: var(--accent); }
#email-err { margin: 0; color: var(--accent); font-size: 12.5px; min-height: 16px; }
.login-theme { position: absolute; top: 18px; right: 18px; }
.login-card {
  width: 100%; max-width: 360px; background: var(--surface); border: 1px solid var(--line);
  border-radius: 18px; padding: 24px; box-shadow: var(--shadow);
  display: flex; flex-direction: column; gap: 18px;
}
.brand { display: flex; align-items: center; gap: 9px; font-weight: 600; font-size: 15.5px; letter-spacing: -0.01em; }
.brand-mark {
  width: 26px; height: 26px; border-radius: 7px; background: var(--accent-soft); border: 1px solid var(--accent);
  display: inline-flex; align-items: center; justify-content: center; color: var(--accent); flex-shrink: 0;
}
#key-drop {
  display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center;
  min-height: 148px; padding: 22px 18px; border: 1.5px dashed var(--accent); border-radius: 14px;
  background: var(--accent-soft); cursor: pointer; transition: filter .15s, background .15s;
}
#key-drop:hover, #key-drop.over { filter: brightness(1.08); }
#key-drop b { font-size: 14.5px; font-weight: 600; margin-bottom: 4px; color: var(--ink); }
#key-drop span { font-size: 12.5px; color: var(--muted); }
.key-alt { margin: 0; }
.key-alt summary { font-size: 12px; color: var(--muted); cursor: pointer; list-style: none; text-align: center; }
.key-alt summary::-webkit-details-marker { display: none; }
.key-alt summary:hover { color: var(--ink); }
.key-row { display: flex; gap: 8px; margin-top: 10px; }
.key-row input {
  flex: 1; min-width: 0; background: var(--bg); border: 1px solid var(--line); border-radius: 10px;
  padding: 8px 11px; font-family: var(--mono); font-size: 12.5px;
}
.key-row input:focus { outline: none; border-color: var(--accent); }
#login-err { color: var(--bad); font-size: 12.5px; margin: 0; text-align: center; }
#login-err:empty { display: none; }

/* Buttons */
.btn {
  background: transparent; border: 1px solid var(--line); border-radius: 10px; padding: 7px 12px;
  cursor: pointer; font-size: 13px; font-weight: 500; transition: border-color .15s, background .15s;
  display: inline-flex; align-items: center; gap: 6px; text-decoration: none; color: var(--ink);
}
.btn:hover { border-color: var(--accent); }
.btn.primary { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); font-weight: 600; }
.btn.primary:hover { filter: brightness(1.06); }
.btn.ghost { border-color: transparent; padding: 6px 9px; color: var(--muted); }
.btn.ghost:hover { background: var(--surface2); color: var(--ink); border-color: transparent; }
.btn.sm { padding: 5px 10px; font-size: 12.5px; border-radius: 8px; }

/* Workspace Layout */
#app-view { height: 100%; display: flex; overflow: hidden; }
#rail {
  width: 274px; flex-shrink: 0; background: var(--rail); border-right: 1px solid var(--line);
  display: flex; flex-direction: column; overflow: hidden;
}
.rail-top { padding: 14px 14px 10px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.rail-scroll { flex: 1; overflow-y: auto; padding: 6px 12px 12px; display: flex; flex-direction: column; gap: 18px; }
.sec-head {
  display: flex; align-items: center; justify-content: space-between; padding: 0 4px 6px;
  font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted);
}
.sec-head button {
  background: none; border: none; color: var(--accent); cursor: pointer; font-size: 12px; font-weight: 600; padding: 0;
}
.sec-head button:hover { text-decoration: underline; }

/* Collection Cards */
.col-list { display: flex; flex-direction: column; gap: 10px; max-height: 280px; overflow-y: auto; padding: 5px 4px 2px 0; }
.cwrap { position: relative; }
.cstack { position: relative; }
.cwrap.multi .cstack::before {
  content: ""; position: absolute; inset: 0; border-radius: 11px; border: 1px solid var(--line);
  background: var(--bg); transform: translate(4px, -4px); z-index: 0; pointer-events: none;
}
.ccard {
  position: relative; z-index: 1; width: 100%; text-align: left; background: var(--surface);
  border: 1px solid var(--line); border-radius: 11px; padding: 9px 11px; cursor: pointer;
  display: flex; flex-direction: column; gap: 4px; transition: border-color .15s;
}
.ccard:hover, .cwrap.open .ccard { border-color: var(--accent); }
.ccard-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.cbadge {
  font-size: 10.5px; font-weight: 600; color: var(--accent); background: var(--accent-soft);
  padding: 1px 6px; border-radius: 5px;
}
.cbadge.in { color: var(--ok); background: var(--ok-soft); }
.cact-row { display: flex; justify-content: flex-end; gap: 6px; margin-top: 4px; }
.cact-btn {
  background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 2px 7px;
  font-size: 11px; cursor: pointer; color: var(--muted);
}
.cact-btn:hover { border-color: var(--accent); color: var(--ink); }
.cact-btn.on { border-color: var(--ok); color: var(--ok); }
.cmeta { font-size: 11.5px; color: var(--muted); }
.cname { font-size: 13px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cdrawer {
  margin-top: 6px; background: var(--bg); border: 1px solid var(--line); border-radius: 10px; padding: 6px 8px;
}
.cdrawer-item {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 5px 4px;
  border-top: 1px solid var(--line); font-size: 12.5px; cursor: pointer; background: none; border-left: none;
  border-right: none; border-bottom: none; width: 100%; text-align: left; color: var(--ink);
}
.cdrawer-item:first-child { border-top: none; }
.cdrawer-item:hover { color: var(--accent); }
.empty-hint { font-size: 12.5px; color: var(--muted); padding: 4px; }

/* Upload Progress in Rail */
#upload-bar {
  background: var(--surface); border: 1px solid var(--accent); border-radius: 10px; padding: 8px 10px; font-size: 12.5px;
}
.utrack { height: 4px; background: var(--bg); border-radius: 2px; overflow: hidden; margin-top: 6px; }
#ufill { height: 100%; width: 0; background: var(--accent); transition: width .2s; }

/* Sidebar Lists (Chats & Minis) */
.nav-list { display: flex; flex-direction: column; gap: 2px; }
.nav-item {
  display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 7px 9px;
  border-radius: 9px; cursor: pointer; font-size: 13px; color: var(--ink); border: 1px solid transparent;
  background: transparent; width: 100%; text-align: left;
}
.nav-item:hover { background: var(--surface); }
.nav-item.active { background: var(--surface); border-color: var(--line); font-weight: 500; }
.nav-title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; }
.nav-del {
  opacity: 0; border: none; background: none; color: var(--muted); cursor: pointer; padding: 0 4px; font-size: 14px;
}
.nav-item:hover .nav-del { opacity: 1; }
.nav-del:hover { color: var(--bad); }

/* Sidebar Footer */
.rail-foot {
  border-top: 1px solid var(--line); padding: 12px 14px; display: flex; flex-direction: column; gap: 9px;
}
.user-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.user-pill { display: flex; align-items: center; gap: 8px; min-width: 0; }
.avatar {
  width: 26px; height: 26px; border-radius: 50%; background: var(--accent-soft); color: var(--accent);
  border: 1px solid var(--accent); display: flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 600; flex-shrink: 0;
}
.uname { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.budget-meta { display: flex; justify-content: space-between; font-size: 11.5px; color: var(--muted); }
.btrack { height: 5px; background: var(--bg); border-radius: 3px; overflow: hidden; }
#bfill { height: 100%; width: 0; background: var(--accent); transition: width .3s; }
.foot-actions { display: flex; align-items: center; justify-content: space-between; gap: 6px; }

/* Main Area + Split Pane */
#workspace { flex: 1; display: flex; min-width: 0; overflow: hidden; }
#chat-pane { flex: 1; display: flex; flex-direction: column; min-width: 0; position: relative; }
.topbar {
  height: 54px; flex-shrink: 0; border-bottom: 1px solid var(--line); padding: 0 14px;
  display: flex; align-items: center; justify-content: space-between; gap: 8px; background: var(--bg);
}
.top-left, .top-right { display: flex; align-items: center; gap: 8px; min-width: 0; }
.top-left { flex: 1; }
.pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px;
  font-size: 12px; border: 1px solid var(--line); background: var(--surface); color: var(--muted);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; max-width: 280px;
}
.pill.ok { color: var(--ok); border-color: rgba(108, 194, 142, 0.35); background: var(--ok-soft); flex-shrink: 0; }
.pill.warn { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); flex-shrink: 0; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; flex-shrink: 0; }
#model-sel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 4px 8px;
  font-size: 12.5px; color: var(--ink); cursor: pointer; max-width: 175px;
}

/* Thread */
#thread {
  flex: 1; overflow-y: auto; padding: 24px 20px 18px; display: flex; flex-direction: column; gap: 18px;
}
.thread-inner { width: 100%; max-width: 780px; margin: 0 auto; display: flex; flex-direction: column; gap: 18px; }
.empty-chat { margin: auto; text-align: center; max-width: 520px; padding: 36px 16px; }
.empty-chat h2 { font-size: 21px; font-weight: 600; margin: 0 0 8px; letter-spacing: -0.01em; }
.empty-chat p { color: var(--muted); margin: 0 0 20px; font-size: 14px; }
.chips { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
.chip {
  background: var(--surface); border: 1px solid var(--line); border-radius: 999px; padding: 7px 14px;
  font-size: 13px; cursor: pointer; color: var(--ink); transition: border-color .15s;
}
.chip:hover { border-color: var(--accent); }

.msg { display: flex; flex-direction: column; gap: 8px; }
.msg.user { align-items: flex-end; }
.msg.user .bubble {
  background: var(--surface2); border: 1px solid var(--line); border-radius: 16px 16px 4px 16px;
  padding: 10px 14px; max-width: 82%; white-space: pre-wrap; word-break: break-word;
}
.msg.assistant { align-items: flex-start; }
.msg.assistant .bubble { width: 100%; color: var(--ink); word-break: break-word; }
.msg.assistant .bubble p { margin: 0 0 10px; }
.msg.assistant .bubble p:last-child { margin-bottom: 0; }
.msg.assistant .bubble h1, .msg.assistant .bubble h2, .msg.assistant .bubble h3 {
  margin: 14px 0 6px; font-size: 15.5px; font-weight: 600;
}
.msg.assistant .bubble ul, .msg.assistant .bubble ol { margin: 6px 0 10px; padding-left: 20px; }
.msg.assistant .bubble li { margin: 3px 0; }
.msg.assistant .bubble code {
  font-family: var(--mono); font-size: 12.5px; background: var(--surface); padding: 1px 5px;
  border-radius: 5px; border: 1px solid var(--line);
}
.msg.assistant .bubble pre {
  background: var(--rail); border: 1px solid var(--line); border-radius: 10px; padding: 12px;
  overflow-x: auto; margin: 10px 0;
}
.msg.assistant .bubble pre code { background: none; border: none; padding: 0; }
.msg.assistant .bubble table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 13px; }
.msg.assistant .bubble th, .msg.assistant .bubble td {
  border: 1px solid var(--line); padding: 6px 9px; text-align: left;
}
.msg.assistant .bubble th { background: var(--surface); font-weight: 600; }

/* Steps trace */
.steps-box {
  background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 7px 11px;
  font-size: 12.5px; color: var(--muted); max-width: 100%;
}
.steps-box summary { cursor: pointer; font-weight: 500; color: var(--muted); }
.steps-box ul { margin: 6px 0 2px; padding-left: 18px; }
.steps-box li { margin: 2px 0; }
.live-step {
  display: inline-flex; align-items: center; gap: 8px; padding: 7px 12px; border-radius: 10px;
  background: var(--surface); border: 1px solid var(--line); font-size: 13px; color: var(--muted);
}
.spin {
  width: 12px; height: 12px; border-radius: 50%; border: 2px solid var(--line); border-top-color: var(--accent);
  animation: rot .8s linear infinite;
}
@keyframes rot { to { transform: rotate(360deg); } }

/* Artifact Cards (Dashboard / Export) */
.art-list { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 4px; width: 100%; }
.art-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px;
  display: flex; align-items: center; justify-content: space-between; gap: 14px; width: 100%; max-width: 520px;
}
.art-card:hover { border-color: var(--accent); }
.art-info { min-width: 0; }
.art-kind { font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; color: var(--accent); }
.art-title { font-size: 14px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.art-sub { font-size: 12px; color: var(--muted); }
.art-acts { display: flex; gap: 6px; flex-shrink: 0; }

/* Inline Doubtful-PII Card */
.doubt-card {
  background: var(--surface); border: 1px solid var(--accent); border-radius: 14px; padding: 16px 18px;
  width: 100%; display: flex; flex-direction: column; gap: 12px;
}
.doubt-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.doubt-head b { color: var(--accent); font-size: 14px; }
.doubt-item {
  border-top: 1px solid var(--line); padding-top: 10px; display: flex; flex-direction: column; gap: 8px;
}
.doubt-item:first-of-type { border-top: none; padding-top: 0; }
.doubt-desc { font-size: 13.5px; }
.doubt-btns { display: flex; flex-wrap: wrap; gap: 6px; }
.dbtn {
  background: var(--bg); border: 1px solid var(--line); border-radius: 8px; padding: 5px 10px;
  font-size: 12.5px; cursor: pointer; color: var(--ink);
}
.dbtn:hover { border-color: var(--accent); }
.dbtn.selected { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600; }
.doubt-foot { display: flex; justify-content: flex-end; gap: 8px; padding-top: 6px; border-top: 1px solid var(--line); }

/* Composer */
.composer-wrap { padding: 10px 20px 18px; flex-shrink: 0; }
.composer {
  max-width: 780px; margin: 0 auto; background: var(--surface); border: 1px solid var(--line);
  border-radius: 16px; padding: 8px 10px; display: flex; align-items: flex-end; gap: 8px;
  box-shadow: var(--shadow); transition: border-color .15s;
}
.composer:focus-within, .composer.over { border-color: var(--accent); }
#msg-input {
  flex: 1; background: transparent; border: none; resize: none; outline: none; padding: 6px 4px;
  max-height: 180px; min-height: 36px; line-height: 1.45;
}
.icon-btn {
  width: 34px; height: 34px; border-radius: 10px; border: 1px solid var(--line); background: var(--bg);
  color: var(--ink); cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
  flex-shrink: 0; font-size: 17px;
}
.icon-btn:hover { border-color: var(--accent); color: var(--accent); }
#send-btn {
  height: 34px; padding: 0 14px; border-radius: 10px; border: none; background: var(--accent);
  color: var(--accent-ink); font-weight: 600; cursor: pointer; flex-shrink: 0; font-size: 13px;
}
#send-btn:disabled { opacity: 0.45; cursor: default; }

/* Docked Split Pane for Live Dashboards */
#mini-pane {
  width: 46%; min-width: 340px; max-width: 680px; border-left: 1px solid var(--line);
  background: var(--rail); display: flex; flex-direction: column;
}
.mini-bar {
  height: 54px; flex-shrink: 0; padding: 0 14px; border-bottom: 1px solid var(--line);
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
}
.mini-bar-title { font-size: 13.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mini-bar-acts { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
#mini-frame { flex: 1; border: none; width: 100%; background: #ffffff; }

/* Inline Review Modal */
#review-modal {
  position: fixed; inset: 0; z-index: 100; background: rgba(12, 13, 16, 0.72);
  display: flex; align-items: center; justify-content: center; padding: 20px;
}
.modal-shell {
  width: 100%; max-width: 1120px; height: 88vh; background: var(--bg); border: 1px solid var(--line);
  border-radius: 16px; overflow: hidden; display: flex; flex-direction: column; box-shadow: var(--shadow);
}
.modal-head {
  height: 48px; padding: 0 16px; border-bottom: 1px solid var(--line); background: var(--rail);
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
}
#review-title { font-size: 13.5px; font-weight: 600; }
#review-frame { flex: 1; border: none; width: 100%; background: #1a1d21; }

/* Drop overlay */
#drop-overlay {
  position: fixed; inset: 0; z-index: 90; background: rgba(25, 27, 32, 0.82);
  display: flex; align-items: center; justify-content: center; pointer-events: none;
}
.drop-box {
  border: 2px dashed var(--accent); border-radius: 18px; padding: 40px 56px; text-align: center;
  background: var(--surface);
}
.drop-box b { font-size: 18px; display: block; margin-bottom: 6px; }
.drop-box span { color: var(--muted); }

/* Toast */
#toast {
  position: fixed; bottom: 20px; right: 20px; z-index: 120; background: var(--surface);
  border: 1px solid var(--accent); border-radius: 10px; padding: 9px 14px; font-size: 13px;
  box-shadow: var(--shadow);
}

#menu-btn { display: none; }
#rail-scrim { display: none; position: fixed; inset: 0; z-index: 60; background: rgba(0, 0, 0, 0.55); }
@media (max-width: 900px) {
  #rail { width: 232px; }
  #mini-pane { position: fixed; inset: 0; width: 100%; max-width: none; z-index: 80; }
}
@media (max-width: 760px) {
  #menu-btn { display: inline-flex; }
  #rail {
    position: fixed; top: 0; left: 0; bottom: 0; z-index: 70; width: 274px;
    transform: translateX(-100%); transition: transform .18s ease;
  }
  #rail.open { transform: translateX(0); box-shadow: var(--shadow); }
  #rail-scrim.open { display: block; }
  .composer-wrap { padding: 8px 12px 14px; }
  #thread { padding: 18px 14px 12px; }
}
</style>
</head>
<body>

<div id="login-view">
  <button type="button" class="btn ghost sm login-theme" id="theme-login">Light</button>
  <div class="login-card">
    <div class="brand">
      <span class="brand-mark" aria-hidden="true">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><circle cx="12" cy="12" r="6"/></svg>
      </span>
      <span>IO</span>
    </div>
    <label id="key-drop">
      <b>Drop io-&lt;name&gt;.json</b>
      <span>or click to choose</span>
      <input id="key-file" type="file" accept=".json,application/json" style="display:none">
    </label>
    <details class="key-alt">
      <summary>Paste key</summary>
      <div class="key-row">
        <input id="key-input" type="password" placeholder="io_..." autocomplete="off">
        <button type="button" class="btn primary sm" id="key-submit">Go</button>
      </div>
    </details>
    <p id="login-err"></p>
  </div>
</div>

<div id="email-view" class="hidden">
  <div class="login-card">
    <div class="brand">
      <span class="brand-mark" aria-hidden="true">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><circle cx="12" cy="12" r="6"/></svg>
      </span>
      <span>IO</span>
    </div>
    <p style="margin:0;color:var(--muted);font-size:13px">Your ID: <b id="email-user" style="color:var(--ink)"></b></p>
    <input id="email-input" type="email" placeholder="Enter your email to continue" autocomplete="email">
    <button type="button" class="btn primary" id="email-submit" style="width:100%;justify-content:center">Continue</button>
    <p id="email-err"></p>
    <button type="button" class="btn ghost sm" id="email-use-key" style="align-self:center">Have a key file? Sign in</button>
  </div>
</div>

<div id="app-view" class="hidden">
  <div id="rail-scrim"></div>
  <aside id="rail">
    <div class="rail-top">
      <div class="brand">
        <span class="brand-mark" aria-hidden="true">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><circle cx="12" cy="12" r="6"/></svg>
        </span>
        <span>IO</span>
      </div>
      <button type="button" class="btn sm" id="new-chat">+ New</button>
    </div>

    <div class="rail-scroll">
      <div>
        <div class="sec-head">
          <span>Files</span>
          <button type="button" id="add-file-btn">+ Add</button>
        </div>
        <div id="upload-bar" class="hidden">
          <div id="ustep">Uploading...</div>
          <div class="utrack"><div id="ufill"></div></div>
        </div>
        <div id="col-list" class="col-list"></div>
      </div>

      <div>
        <div class="sec-head"><span>Chats</span></div>
        <div id="chat-list" class="nav-list"></div>
      </div>

      <div>
        <div class="sec-head"><span>Dashboards</span></div>
        <div id="mini-list" class="nav-list"></div>
      </div>
    </div>

    <div class="rail-foot">
      <div class="user-row">
        <div class="user-pill">
          <span class="avatar" id="u-avatar">?</span>
          <span class="uname" id="u-name">...</span>
        </div>
      </div>
      <div>
        <div class="budget-meta">
          <span>Usage</span>
          <span id="budget-text">0%</span>
        </div>
        <div class="btrack"><div id="bfill"></div></div>
      </div>
      <a class="btn sm" id="dl-keys" href="#" style="justify-content:center" download>Download keys</a>
      <div class="foot-actions">
        <button type="button" class="btn sm" id="theme-btn">Light</button>
        <button type="button" class="btn ghost sm" id="logout-btn">Sign out</button>
      </div>
    </div>
  </aside>

  <main id="workspace">
    <section id="chat-pane">
      <header class="topbar">
        <div class="top-left">
          <button type="button" class="btn ghost sm" id="menu-btn" aria-label="Menu">=</button>
          <span class="pill" id="scope-pill">No file</span>
          <span class="pill warn" id="mode-pill"><span class="dot"></span>Unmasked</span>
        </div>
        <div class="top-right">
          <select id="model-sel" aria-label="Model"></select>
        </div>
      </header>

      <div id="thread"><div class="thread-inner" id="thread-inner"></div></div>

      <div class="composer-wrap">
        <div class="composer" id="composer">
          <button type="button" class="icon-btn" id="attach-btn" title="Add spreadsheet">+</button>
          <textarea id="msg-input" rows="1" placeholder="Ask or drop a spreadsheet..."></textarea>
          <button type="button" id="send-btn">Send</button>
        </div>
      </div>
    </section>

    <aside id="mini-pane" class="hidden">
      <div class="mini-bar">
        <span class="mini-bar-title" id="mini-title">Dashboard</span>
        <div class="mini-bar-acts">
          <button type="button" class="btn sm" id="mini-copy">Copy link</button>
          <a class="btn sm" id="mini-open" href="#" target="_blank" rel="noopener">New tab</a>
          <button type="button" class="btn ghost sm" id="mini-close">Close</button>
        </div>
      </div>
      <iframe id="mini-frame" title="Live dashboard"></iframe>
    </aside>
  </main>
</div>

<input id="sheet-input" type="file" multiple accept=".xlsx,.xlsm,.csv" style="display:none">

<div id="review-modal" class="hidden">
  <div class="modal-shell">
    <div class="modal-head">
      <span id="review-title">Review privacy choices</span>
      <button type="button" class="btn sm" id="review-close">Close</button>
    </div>
    <iframe id="review-frame" title="Privacy review"></iframe>
  </div>
</div>

<div id="drop-overlay" class="hidden">
  <div class="drop-box">
    <b>Drop spreadsheets to review</b>
    <span>Excel (.xlsx) or CSV, up to 50 MB each</span>
  </div>
</div>

<div id="toast" class="hidden"></div>

<script>
const BASE = location.pathname.replace(/\/app(?:\/.*)?$/, '');
const APP = BASE + '/app';
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

let STATE = null;
let ACTIVE_CHAT = null;
let OPEN_COL = null;
let BUSY = false;
let REVIEW_QUEUE = [];
let CURRENT_MINI = null;
let DRAG_DEPTH = 0;

function toast(text) {
  const el = $('toast');
  el.textContent = text;
  el.classList.remove('hidden');
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add('hidden'), 2600);
}

/* Theme (dark default, light toggle) */
function applyTheme(t) {
  const light = t === 'light';
  if (light) document.documentElement.setAttribute('data-theme', 'light');
  else document.documentElement.removeAttribute('data-theme');
  localStorage.setItem('io_theme', light ? 'light' : 'dark');
  const label = light ? 'Dark' : 'Light';
  $('theme-btn').textContent = label;
  $('theme-login').textContent = label;
}
applyTheme(localStorage.getItem('io_theme') || 'dark');
const toggleTheme = () => applyTheme(document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light');
$('theme-btn').onclick = toggleTheme;
$('theme-login').onclick = toggleTheme;
const closeRail = () => { $('rail').classList.remove('open'); $('rail-scrim').classList.remove('open'); };
$('menu-btn').onclick = () => { $('rail').classList.toggle('open'); $('rail-scrim').classList.toggle('open'); };
$('rail-scrim').onclick = closeRail;

/* Auth */
async function api(path, opts = {}) {
  const headers = Object.assign({'X-IO-App': '1'}, opts.headers || {});
  return fetch(APP + path, Object.assign({}, opts, {headers}));
}

async function signInWithKey(key) {
  $('login-err').textContent = '';
  const r = await fetch(APP + '/auth', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-IO-App': '1'},
    body: JSON.stringify({key: String(key || '').trim()})
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    $('login-err').textContent = j.error || 'Could not sign in';
    return;
  }
  await loadState();
}

async function handleKeyFile(file) {
  if (!file) return;
  $('login-err').textContent = '';
  try {
    const obj = JSON.parse(await file.text());
    const key = obj.inferenceGatewayApiKey || obj.key || '';
    if (!key) {
      $('login-err').textContent = 'No IO key found in that JSON file.';
      return;
    }
    await signInWithKey(key);
  } catch (e) {
    $('login-err').textContent = 'Could not read that JSON file.';
  }
}

$('key-file').onchange = e => handleKeyFile(e.target.files[0]);
$('key-submit').onclick = () => signInWithKey($('key-input').value);
$('key-input').onkeydown = e => { if (e.key === 'Enter') signInWithKey($('key-input').value); };
const kdrop = $('key-drop');
kdrop.ondragover = e => { e.preventDefault(); kdrop.classList.add('over'); };
kdrop.ondragleave = () => kdrop.classList.remove('over');
kdrop.ondrop = e => { e.preventDefault(); kdrop.classList.remove('over'); handleKeyFile(e.dataTransfer.files[0]); };

$('logout-btn').onclick = async () => {
  await api('/logout', {method: 'POST'});
  STATE = null; ACTIVE_CHAT = null;
  closeMini();
  $('app-view').classList.add('hidden');
  $('email-view').classList.add('hidden');
  $('login-view').classList.remove('hidden');
  $('key-input').value = '';
};

async function submitEmail() {
  $('email-err').textContent = '';
  const email = $('email-input').value.trim();
  const r = await api('/email', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({email})
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    $('email-err').textContent = j.error || 'Enter a valid email address.';
    return;
  }
  await loadState();
}
$('email-submit').onclick = submitEmail;
$('email-input').onkeydown = e => { if (e.key === 'Enter') submitEmail(); };
$('email-use-key').onclick = async () => {
  await api('/logout', {method: 'POST'});
  STATE = null; ACTIVE_CHAT = null;
  $('email-view').classList.add('hidden');
  $('login-view').classList.remove('hidden');
};

/* State loading */
async function loadState(chatId, opts = {}) {
  const keepThread = !!opts.keepThread;
  const qs = chatId ? '?chat=' + encodeURIComponent(chatId) : '';
  const r = await api('/state' + qs);
  if (r.status === 401) {
    $('app-view').classList.add('hidden');
    $('email-view').classList.add('hidden');
    $('login-view').classList.remove('hidden');
    return;
  }
  if (!r.ok) return;
  STATE = await r.json();
  if (STATE.needs_email) {
    $('login-view').classList.add('hidden');
    $('app-view').classList.add('hidden');
    $('email-user').textContent = STATE.user;
    $('email-view').classList.remove('hidden');
    $('email-input').focus();
    return;
  }
  if (!keepThread) {
    if (chatId && STATE.chat) ACTIVE_CHAT = STATE.chat;
    else if (!ACTIVE_CHAT && STATE.chats.length) {
      const r2 = await api('/chats/' + encodeURIComponent(STATE.chats[0].id));
      if (r2.ok) ACTIVE_CHAT = (await r2.json()).chat;
    }
  }
  $('login-view').classList.add('hidden');
  $('email-view').classList.add('hidden');
  $('app-view').classList.remove('hidden');
  renderAll({keepThread});
}

function renderAll(opts = {}) {
  if (!STATE) return;
  $('u-name').textContent = STATE.user;
  $('u-avatar').textContent = (STATE.user[0] || '?').toUpperCase();
  const dl = $('dl-keys');
  if (dl) { dl.href = APP + '/keys'; dl.download = 'io-' + STATE.user + '.json'; }
  renderBudget(STATE.spent_usd, STATE.budget_usd);
  renderModels();
  renderScope();
  renderCollections();
  renderChats();
  renderMinis();
  if (!opts.keepThread) renderThread();
}

function renderBudget(spent, limit) {
  const pct = limit > 0 ? Math.min(100, Math.round((spent / limit) * 100)) : 0;
  $('budget-text').textContent = pct + '%';
  $('bfill').style.width = pct + '%';
}

function isRawMode() {
  const sel = $('model-sel');
  const m = (STATE && STATE.models || []).find(x => x.id === sel.value);
  return !!(m && m.raw);
}

function renderModeBadge() {
  const pill = $('mode-pill');
  const raw = isRawMode();
  pill.className = raw ? 'pill warn' : 'pill ok';
  pill.innerHTML = raw ? '<span class="dot"></span>Unmasked' : '<span class="dot"></span>Masked';
}

function renderModels() {
  const sel = $('model-sel');
  const cur = sel.value || localStorage.getItem('io_model') || (STATE.models[0] && STATE.models[0].id) || '';
  sel.innerHTML = (STATE.models || []).map(m => `<option value="${esc(m.id)}">${esc(m.display_name)}</option>`).join('');
  if ([...sel.options].some(o => o.value === cur)) sel.value = cur;
  sel.onchange = () => {
    localStorage.setItem('io_model', sel.value);
    renderModeBadge();
    renderScope();
    renderCollections();
    renderThread();
  };
  renderModeBadge();
}

function renderScope() {
  const el = $('scope-pill');
  if (isRawMode()) {
    const rf = (ACTIVE_CHAT && ACTIVE_CHAT.raw_files) || [];
    el.textContent = rf.length ? rf[0].name : 'No file';
    return;
  }
  const sc = STATE.active_scope || [];
  if (!sc.length) {
    el.textContent = 'No file';
  } else if (sc.length === 1) {
    el.textContent = sc[0].file;
  } else {
    el.textContent = `${sc[0].file} + ${sc.length - 1}`;
  }
}

async function ensureActiveChat() {
  if (ACTIVE_CHAT && ACTIVE_CHAT.id) return ACTIVE_CHAT.id;
  const r = await api('/chats', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
  if (!r.ok) return null;
  const j = await r.json();
  ACTIVE_CHAT = j.chat;
  return ACTIVE_CHAT.id;
}

async function togglePin(ds, action) {
  const cid = await ensureActiveChat();
  if (!cid) return;
  const r = await api('/pin', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({chat_id: cid, dataset: ds, action})
  });
  if (!r.ok) { toast('Could not update chat files'); return; }
  toast(action === 'pin' ? 'Added to this chat' : 'Removed from this chat');
  await loadState(cid, {keepThread: BUSY});
}

function renderCollections() {
  const list = $('col-list');
  if (isRawMode()) {
    const rf = (ACTIVE_CHAT && ACTIVE_CHAT.raw_files) || [];
    list.innerHTML = rf.length
      ? `<div class="cwrap"><div class="cstack"><div class="ccard"><div class="ccard-top"><span class="cbadge">Unmasked</span><span class="cmeta">${rf[0].rows} rows</span></div><div class="cname" title="${esc(rf[0].name)}">${esc(rf[0].name)}</div></div></div></div>`
      : '<div class="empty-hint">Unmasked mode: drop a sample file (your masked files stay private).</div>';
    return;
  }
  const cols = STATE.collections || [];
  if (!cols.length) {
    list.innerHTML = '<div class="empty-hint">Drop an Excel or CSV file to review and mask columns.</div>';
    return;
  }
  list.innerHTML = cols.map((c, i) => {
    const n = c.files.length, first = c.files[0];
    const ext = (first.file.split('.').pop() || 'XLSX').toUpperCase().slice(0, 4);
    const badge = c.pinned ? 'In this chat' : (n > 1 ? `${n} files` : ext);
    const bcls = c.pinned ? 'cbadge in' : 'cbadge';
    const meta = n > 1 ? `+ ${n - 1} more` : `${first.hidden} hidden`;
    const open = OPEN_COL === i;
    let drawer = '';
    if (open && n > 1) {
      drawer = `<div class="cdrawer">` + c.files.map(f =>
        `<button type="button" class="cdrawer-item" data-url="${esc(f.url)}" data-name="${esc(f.file)}"><span class="cname">${esc(f.file)}</span><span class="cmeta">${f.hidden} hidden</span></button>`
      ).join('') + `</div>`;
    }
    const pinCls = c.pinned ? 'cact-btn on' : 'cact-btn';
    const pinLbl = c.pinned ? 'Remove' : 'Use in chat';
    const pinAct = c.pinned ? 'unpin' : 'pin';
    return `<div class="cwrap${n > 1 ? ' multi' : ''}${open ? ' open' : ''}">
      <div class="cstack"><div class="ccard" data-ci="${i}">
        <div class="ccard-top"><span class="${bcls}">${esc(badge)}</span><span class="cmeta">${esc(meta)}</span></div>
        <div class="cname" title="${esc(first.file)}">${esc(first.file)}</div>
        <div class="cact-row">
          <button type="button" class="${pinCls}" data-pin="${esc(first.dataset)}" data-act="${pinAct}">${pinLbl}</button>
        </div>
      </div></div>${drawer}</div>`;
  }).join('');

  list.querySelectorAll('button[data-pin]').forEach(b => b.onclick = e => {
    e.stopPropagation();
    togglePin(b.dataset.pin, b.dataset.act);
  });
  list.querySelectorAll('.ccard').forEach(b => b.onclick = () => {
    const ci = +b.dataset.ci, col = cols[ci];
    if (col.files.length === 1) {
      openReviewModal([{url: col.files[0].url, name: col.files[0].file}]);
    } else {
      OPEN_COL = OPEN_COL === ci ? null : ci;
      renderCollections();
    }
  });
  list.querySelectorAll('button.cdrawer-item').forEach(b => b.onclick = () => {
    openReviewModal([{url: b.dataset.url, name: b.dataset.name}]);
  });
}

function renderChats() {
  const list = $('chat-list');
  const chats = STATE.chats || [];
  if (!chats.length) {
    list.innerHTML = '<div class="empty-hint">No chats yet.</div>';
    return;
  }
  list.innerHTML = chats.map(c => {
    const active = ACTIVE_CHAT && ACTIVE_CHAT.id === c.id;
    return `<div class="nav-item${active ? ' active' : ''}" data-cid="${esc(c.id)}">
      <span class="nav-title" title="${esc(c.title)}">${esc(c.title)}</span>
      <button type="button" class="nav-del" data-del="${esc(c.id)}" title="Delete chat">x</button>
    </div>`;
  }).join('');
  list.querySelectorAll('.nav-item').forEach(el => el.onclick = async e => {
    if (e.target.dataset.del) {
      e.stopPropagation();
      const id = e.target.dataset.del;
      await api('/chats/' + encodeURIComponent(id), {method: 'DELETE'});
      if (ACTIVE_CHAT && ACTIVE_CHAT.id === id) ACTIVE_CHAT = null;
      await loadState();
      return;
    }
    await loadState(el.dataset.cid);
  });
}

function renderMinis() {
  const list = $('mini-list');
  const minis = STATE.minis || [];
  if (!minis.length) {
    list.innerHTML = '<div class="empty-hint">Ask IO to build a dashboard to see it here.</div>';
    return;
  }
  list.innerHTML = minis.map((m, i) => `<button type="button" class="nav-item" data-mi="${i}">
    <span class="nav-title" title="${esc(m.title)}">${esc(m.title)}</span>
    <span class="cmeta">v${m.version}</span>
  </button>`).join('');
  list.querySelectorAll('[data-mi]').forEach(b => b.onclick = () => openMini(minis[+b.dataset.mi]));
}

$('new-chat').onclick = async () => {
  const r = await api('/chats', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
  if (r.ok) {
    const j = await r.json();
    ACTIVE_CHAT = j.chat;
    await loadState(ACTIVE_CHAT.id);
  }
  $('msg-input').focus();
};

/* Inline Review Modal */
function withEmbed(url) {
  return url + (url.includes('?') ? '&' : '?') + 'embed=1';
}

function openReviewModal(items) {
  REVIEW_QUEUE = items.slice();
  showNextReview();
}

function showNextReview() {
  if (!REVIEW_QUEUE.length) {
    $('review-modal').classList.add('hidden');
    $('review-frame').src = 'about:blank';
    loadState(ACTIVE_CHAT && ACTIVE_CHAT.id, {keepThread: BUSY});
    return;
  }
  const item = REVIEW_QUEUE.shift();
  const rem = REVIEW_QUEUE.length ? ` (${REVIEW_QUEUE.length} more after this)` : '';
  $('review-title').textContent = 'Review: ' + item.name + rem;
  $('review-frame').src = withEmbed(item.url);
  $('review-modal').classList.remove('hidden');
}

$('review-close').onclick = () => { REVIEW_QUEUE = []; showNextReview(); };
window.addEventListener('message', e => {
  if (e.origin !== location.origin) return;
  if (e.data && e.data.type === 'io-review-done') {
    showNextReview();
  }
});

/* Docked Split Pane for Minis */
function openMini(art) {
  CURRENT_MINI = art;
  $('mini-title').textContent = art.title || 'Dashboard';
  $('mini-open').href = art.url;
  $('mini-frame').src = art.url;
  $('mini-pane').classList.remove('hidden');
}
function closeMini() {
  CURRENT_MINI = null;
  $('mini-pane').classList.add('hidden');
  $('mini-frame').src = 'about:blank';
}
$('mini-close').onclick = closeMini;
$('mini-copy').onclick = async () => {
  if (!CURRENT_MINI) return;
  try {
    await navigator.clipboard.writeText(CURRENT_MINI.public_url || CURRENT_MINI.url);
    toast('Dashboard link copied');
  } catch (e) {
    toast('Copy failed');
  }
};

/* File upload straight to /drop/<user>?t=... */
const SHEET_RE = /\.(xlsx|xlsm|csv)$/i;
$('add-file-btn').onclick = () => $('sheet-input').click();
$('attach-btn').onclick = () => $('sheet-input').click();
$('sheet-input').onchange = e => {
  if (e.target.files.length) uploadSheets([...e.target.files]);
  e.target.value = '';
};

async function uploadSheets(all) {
  if (!STATE || !STATE.drop_url) return;
  const files = all.filter(f => SHEET_RE.test(f.name) && !f.name.startsWith('~$'));
  if (!files.length) {
    toast('Only .xlsx, .xlsm, or .csv spreadsheets are supported');
    return;
  }
  const cid = await ensureActiveChat();
  if (isRawMode()) {
    const f = files[0];
    if (f.size > 20 * 1024 * 1024) { toast('File larger than 20 MB'); return; }
    const bar = $('upload-bar'), step = $('ustep'), fill = $('ufill');
    bar.classList.remove('hidden'); step.textContent = `Attaching ${f.name} (unmasked)...`; fill.style.width = '50%';
    try {
      const r = await api('/raw-file', {
        method: 'POST',
        headers: {'X-IO-Filename': encodeURIComponent(f.name), 'X-IO-Chat': cid || ''},
        body: f
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { toast(j.error || 'Could not attach file'); }
      else { toast(`Attached ${j.file} (unmasked)`); await loadState(j.chat_id, {keepThread: BUSY}); }
    } finally {
      bar.classList.add('hidden'); fill.style.width = '0%';
    }
    return;
  }
  const baseDrop = STATE.drop_url.replace(/&s=[^&]*/g, '');
  const dropUrl = cid ? baseDrop + '&s=' + encodeURIComponent(cid) : baseDrop;
  const bar = $('upload-bar'), step = $('ustep'), fill = $('ufill');
  bar.classList.remove('hidden');
  const batch = 'col-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
  const toReview = [];
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    if (f.size > 50 * 1024 * 1024) {
      toast(f.name + ': larger than 50 MB');
      continue;
    }
    step.textContent = `Uploading ${f.name}...`;
    fill.style.width = '10%';
    try {
      const res = await new Promise((ok, no) => {
        const x = new XMLHttpRequest();
        x.open('POST', dropUrl);
        x.setRequestHeader('X-IO-Filename', encodeURIComponent(f.name));
        x.setRequestHeader('X-IO-Collection', batch);
        x.upload.onprogress = ev => {
          if (ev.lengthComputable) fill.style.width = Math.round(100 * ev.loaded / ev.total) + '%';
        };
        x.onerror = () => no(new Error('Upload failed'));
        x.onload = () => {
          let j = {}; try { j = JSON.parse(x.responseText); } catch (e) {}
          if (x.status === 200 && j.next) ok(j);
          else no(new Error(j.error || 'Upload failed'));
        };
        x.send(f);
      });
      toReview.push({url: res.next, name: f.name});
    } catch (err) {
      toast(f.name + ': ' + err.message);
    }
  }
  bar.classList.add('hidden');
  fill.style.width = '0%';
  if (toReview.length) openReviewModal(toReview);
  else await loadState(ACTIVE_CHAT && ACTIVE_CHAT.id, {keepThread: BUSY});
}

/* Global drag-and-drop for spreadsheets when signed in */
window.addEventListener('dragenter', e => {
  if (!STATE) return;
  if ([...(e.dataTransfer.types || [])].includes('Files')) {
    DRAG_DEPTH++;
    $('drop-overlay').classList.remove('hidden');
  }
});
window.addEventListener('dragover', e => { if (STATE) e.preventDefault(); });
window.addEventListener('dragleave', () => {
  if (!STATE) return;
  DRAG_DEPTH = Math.max(0, DRAG_DEPTH - 1);
  if (DRAG_DEPTH === 0) $('drop-overlay').classList.add('hidden');
});
window.addEventListener('drop', e => {
  if (!STATE) return;
  e.preventDefault();
  DRAG_DEPTH = 0;
  $('drop-overlay').classList.add('hidden');
  if (e.dataTransfer.files && e.dataTransfer.files.length) uploadSheets([...e.dataTransfer.files]);
});

/* Safe Markdown renderer */
function inlineMd(s) {
  let out = esc(s);
  out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/(^|[^*])\*([^*]+)\*/g, '$1<em>$2</em>');
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+|\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  out = out.replace(/(^|[\s(])(https?:\/\/[^\s)<]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
  return out;
}

function renderMd(md) {
  const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
  let html = '', i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim().startsWith('```')) {
      let code = []; i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) { code.push(lines[i]); i++; }
      i++;
      html += '<pre><code>' + esc(code.join('\n')) + '</code></pre>';
      continue;
    }
    if (!line.trim()) { i++; continue; }
    const hm = line.match(/^(#{1,3})\s+(.*)$/);
    if (hm) {
      html += `<h${hm[1].length}>${inlineMd(hm[2])}</h${hm[1].length}>`;
      i++; continue;
    }
    if (line.includes('|') && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
      const parseRow = r => r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
      const head = parseRow(line);
      i += 2;
      let rows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) { rows.push(parseRow(lines[i])); i++; }
      html += '<table><thead><tr>' + head.map(c => '<th>' + inlineMd(c) + '</th>').join('') + '</tr></thead><tbody>'
        + rows.map(r => '<tr>' + r.map(c => '<td>' + inlineMd(c) + '</td>').join('') + '</tr>').join('') + '</tbody></table>';
      continue;
    }
    if (/^\s*[-*]\s+/.test(line)) {
      let items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*]\s+/, '')); i++; }
      html += '<ul>' + items.map(x => '<li>' + inlineMd(x) + '</li>').join('') + '</ul>';
      continue;
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      let items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*\d+\.\s+/, '')); i++; }
      html += '<ol>' + items.map(x => '<li>' + inlineMd(x) + '</li>').join('') + '</ol>';
      continue;
    }
    let para = [];
    while (i < lines.length && lines[i].trim() && !lines[i].trim().startsWith('```')
           && !/^(#{1,3})\s+/.test(lines[i]) && !/^\s*[-*]\s+/.test(lines[i]) && !/^\s*\d+\.\s+/.test(lines[i])) {
      para.push(lines[i]); i++;
    }
    html += '<p>' + para.map(inlineMd).join('<br>') + '</p>';
  }
  return html;
}

function artifactHtml(art, idx) {
  if (art.kind === 'mini') {
    return `<div class="art-card">
      <div class="art-info">
        <div class="art-kind">Live dashboard</div>
        <div class="art-title">${esc(art.title)}</div>
        <div class="art-sub">Real values restored only in your browser</div>
      </div>
      <div class="art-acts">
        <button type="button" class="btn primary sm" data-open-mini="${idx}">Open beside chat</button>
        <button type="button" class="btn sm" data-copy-art="${idx}">Copy link</button>
      </div>
    </div>`;
  }
  return `<div class="art-card">
    <div class="art-info">
      <div class="art-kind">Excel export</div>
      <div class="art-title">${esc(art.title)}.xlsx</div>
      <div class="art-sub">${art.rows} rows with real values restored</div>
    </div>
    <div class="art-acts">
      <a class="btn primary sm" href="${esc(art.url)}" download>Download .xlsx</a>
    </div>
  </div>`;
}

function bindArtifacts(container, arts) {
  container.querySelectorAll('[data-open-mini]').forEach(b => b.onclick = () => openMini(arts[+b.dataset.openMini]));
  container.querySelectorAll('[data-copy-art]').forEach(b => b.onclick = async () => {
    const a = arts[+b.dataset.copyArt];
    try { await navigator.clipboard.writeText(a.public_url || a.url); toast('Link copied'); }
    catch (e) { toast('Copy failed'); }
  });
}

function renderThread() {
  const inner = $('thread-inner');
  const msgs = (ACTIVE_CHAT && ACTIVE_CHAT.messages) || [];
  if (!msgs.length) {
    const hasRaw = isRawMode() && ACTIVE_CHAT && ACTIVE_CHAT.raw_files && ACTIVE_CHAT.raw_files.length > 0;
    const pinned = !isRawMode() && STATE && STATE.active_scope && STATE.active_scope.length > 0;
    if (pinned || hasRaw) {
      const chips = ['Summarize this data', 'Check anomalies', 'Build a dashboard'];
      inner.innerHTML = `<div class="empty-chat">
        <h2>Ask about your data</h2>
        <div class="chips">${chips.map(c => `<button type="button" class="chip">${esc(c)}</button>`).join('')}</div>
      </div>`;
      inner.querySelectorAll('.chip').forEach(b => b.onclick = () => {
        $('msg-input').value = b.textContent;
        sendMessage();
      });
    } else {
      inner.innerHTML = `<div class="empty-chat">
        <h2>Ask about your data</h2>
        <div class="chips"><button type="button" class="btn primary" id="empty-add">+ Add spreadsheet</button></div>
      </div>`;
      $('empty-add').onclick = () => $('sheet-input').click();
    }
    return;
  }
  inner.innerHTML = '';
  for (const m of msgs) {
    const div = document.createElement('div');
    div.className = 'msg ' + m.role;
    if (m.role === 'user') {
      div.innerHTML = `<div class="bubble">${esc(m.text)}</div>`;
    } else {
      let html = '';
      if (m.steps && m.steps.length) {
        html += `<details class="steps-box"><summary>${m.steps.length} private step${m.steps.length > 1 ? 's' : ''}</summary><ul>`
          + m.steps.map(s => `<li>${esc(s.label)}</li>`).join('') + `</ul></details>`;
      }
      html += `<div class="bubble">${renderMd(m.text)}</div>`;
      if (m.artifacts && m.artifacts.length) {
        html += `<div class="art-list">${m.artifacts.map((a, i) => artifactHtml(a, i)).join('')}</div>`;
      }
      div.innerHTML = html;
      if (m.artifacts && m.artifacts.length) bindArtifacts(div, m.artifacts);
    }
    inner.appendChild(div);
  }
  $('thread').scrollTop = $('thread').scrollHeight;
}

/* Doubtful-PII inline card */
function showDoubtCard(data) {
  const inner = $('thread-inner');
  const card = document.createElement('div');
  card.className = 'doubt-card';
  const selections = data.hits.map(h => {
    if (h.candidates && h.candidates.length === 1) {
      return {text: h.text, action: 'alias', code: h.candidates[0].code};
    }
    return {text: h.text, action: 'hide_new', label: h.label || 'person_name'};
  });

  function draw() {
    card.innerHTML = `<div class="doubt-head"><b>Privacy check before sending</b><span class="cmeta">Choose how to handle these terms</span></div>`
      + data.hits.map((h, i) => {
        let desc = '';
        if (h.kind === 'fuzzy') desc = `<code>${esc(h.text)}</code> looks like hidden value <strong>${esc(h.match)}</strong>`;
        else if (h.kind === 'partial' && h.count > 1) desc = `<code>${esc(h.text)}</code> matches ${h.count} hidden names`;
        else if (h.kind === 'partial') desc = `<code>${esc(h.text)}</code> matches part of hidden name <strong>${esc(h.match)}</strong>`;
        else desc = `<code>${esc(h.text)}</code> might be a private ${esc((h.match || 'name').replace(/_/g, ' '))}`;

        const sel = selections[i];
        let btns = '';
        for (const c of (h.candidates || [])) {
          const on = sel.action === 'alias' && sel.code === c.code;
          btns += `<button type="button" class="dbtn${on ? ' selected' : ''}" data-hi="${i}" data-act="alias" data-code="${esc(c.code)}">Pick ${esc(c.value)}</button>`;
        }
        if (!(h.candidates && h.candidates.length === 1)) {
          const onH = sel.action === 'hide_new';
          btns += `<button type="button" class="dbtn${onH ? ' selected' : ''}" data-hi="${i}" data-act="hide_new">Hide with code</button>`;
        }
        const onA = sel.action === 'allow';
        btns += `<button type="button" class="dbtn${onA ? ' selected' : ''}" data-hi="${i}" data-act="allow">Send as written</button>`;
        return `<div class="doubt-item"><div class="doubt-desc">${desc}</div><div class="doubt-btns">${btns}</div></div>`;
      }).join('')
      + `<div class="doubt-foot">
          <button type="button" class="btn sm" id="doubt-cancel">Cancel</button>
          <button type="button" class="btn primary sm" id="doubt-go">Apply and send</button>
        </div>`;

    card.querySelectorAll('.dbtn').forEach(b => b.onclick = () => {
      const i = +b.dataset.hi, act = b.dataset.act;
      selections[i] = {text: data.hits[i].text, action: act, code: b.dataset.code || undefined, label: data.hits[i].label || 'person_name'};
      draw();
    });
    card.querySelector('#doubt-cancel').onclick = () => { card.remove(); };
    card.querySelector('#doubt-go').onclick = async () => {
      const btn = card.querySelector('#doubt-go');
      btn.disabled = true; btn.textContent = 'Saving...';
      const r = await api('/pii-choice', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({choices: selections})
      });
      if (!r.ok) { toast('Could not save choice'); btn.disabled = false; btn.textContent = 'Apply and send'; return; }
      card.remove();
      sendMessage(data.message, true);
    };
  }
  draw();
  inner.appendChild(card);
  $('thread').scrollTop = $('thread').scrollHeight;
}

/* Chat streaming via SSE */
async function sendMessage(overrideText, skipDoubt = false) {
  if (BUSY) return;
  const inp = $('msg-input');
  const text = (overrideText !== undefined ? overrideText : inp.value).trim();
  if (!text) return;
  if (overrideText === undefined) { inp.value = ''; inp.style.height = 'auto'; }

  BUSY = true;
  $('send-btn').disabled = true;

  if (!ACTIVE_CHAT) ACTIVE_CHAT = {id: null, title: text.slice(0, 52), messages: []};
  const empty = $('thread-inner').querySelector('.empty-chat');
  if (empty) empty.remove();

  // Show optimistic user message if not already shown from a paused doubt turn.
  const inner = $('thread-inner');
  if (!skipDoubt) {
    const udiv = document.createElement('div');
    udiv.className = 'msg user';
    udiv.innerHTML = `<div class="bubble">${esc(text)}</div>`;
    inner.appendChild(udiv);
  }

  const liveDiv = document.createElement('div');
  liveDiv.className = 'msg assistant';
  liveDiv.innerHTML = `<div class="live-step"><span class="spin"></span><span class="ltxt">Checking privacy...</span></div>`;
  inner.appendChild(liveDiv);
  $('thread').scrollTop = $('thread').scrollHeight;

  const liveSteps = [];
  const liveArts = [];

  try {
    const r = await api('/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        chat_id: ACTIVE_CHAT.id,
        message: text,
        model: $('model-sel').value,
        skip_doubt: skipDoubt
      })
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      liveDiv.innerHTML = `<div class="bubble" style="color:var(--bad)">${esc(j.error || 'Request failed')}</div>`;
      return;
    }

    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      buf += dec.decode(value, {stream: true});
      let sep;
      while ((sep = buf.indexOf('\n\n')) !== -1) {
        const block = buf.slice(0, sep);
        buf = buf.slice(sep + 2);
        let ev = 'message', dataStr = '';
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) ev = line.slice(6).trim();
          else if (line.startsWith('data:')) dataStr += line.slice(5).trim();
        }
        if (!dataStr) continue;
        const data = JSON.parse(dataStr);

        if (ev === 'start') {
          ACTIVE_CHAT.id = data.chat_id;
          ACTIVE_CHAT.title = data.title;
        } else if (ev === 'doubt') {
          liveDiv.remove();
          showDoubtCard(data);
          return;
        } else if (ev === 'status') {
          const t = liveDiv.querySelector('.ltxt');
          if (t) t.textContent = data.text;
        } else if (ev === 'step') {
          liveSteps.push(data);
          const t = liveDiv.querySelector('.ltxt');
          if (t) t.textContent = data.label + '...';
        } else if (ev === 'artifact') {
          liveArts.push(data);
        } else if (ev === 'error') {
          liveDiv.innerHTML = `<div class="bubble" style="color:var(--bad)">${esc(data.message || 'Error')}</div>`;
        } else if (ev === 'answer') {
          ACTIVE_CHAT.id = data.chat_id;
          ACTIVE_CHAT.title = data.title;
          ACTIVE_CHAT.messages.push({role: 'user', text});
          ACTIVE_CHAT.messages.push({role: 'assistant', text: data.text, steps: data.steps, artifacts: data.artifacts});
          renderBudget(data.spent_usd, data.budget_usd);
          await loadState(ACTIVE_CHAT.id);
        }
        $('thread').scrollTop = $('thread').scrollHeight;
      }
    }
  } catch (err) {
    liveDiv.innerHTML = `<div class="bubble" style="color:var(--bad)">Connection error: ${esc(err.message)}</div>`;
  } finally {
    BUSY = false;
    $('send-btn').disabled = false;
  }
}

$('send-btn').onclick = () => sendMessage();
$('msg-input').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); }
};
$('msg-input').oninput = e => {
  e.target.style.height = 'auto';
  e.target.style.height = Math.min(180, e.target.scrollHeight) + 'px';
};

/* Boot */
if (document.documentElement.getAttribute('data-auth') === '1') loadState();
</script>
</body>
</html>
"""
