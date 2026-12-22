#!/usr/bin/env python3
"""IO gateway: an Anthropic-compatible front for stock Claude Desktop.

It checks the person's IO key, picks their workspace, and hands the request to io's masking proxy
(io/desktop/lib/ccproxy.py), which codes private values going out and restores them coming back. The upstream
credential (idli-remote) is added here and never reaches the person's computer.

Run: .venv/bin/python -I gateway/gateway.py serve --port 8870   (make .venv from requirements.txt; standalone)
"""
import argparse
import datetime as dt
import hashlib
import http.client
import io as _io
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import ssl
import sys
import threading
import time
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
IO_DESKTOP = Path(os.environ['IO_DESKTOP']).resolve() if os.environ.get('IO_DESKTOP') else ROOT
sys.path.insert(0, str(IO_DESKTOP))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import ccproxy, privacy  # noqa: E402
import ioservice  # noqa: E402
import hosted_mcp  # noqa: E402
import webapp  # noqa: E402

CONFIG = Path(os.environ.get('LOCKSTOCK_CONFIG', Path.home() / '.config' / 'lockstock'))
DATA = Path(os.environ.get('LOCKSTOCK_DATA', Path.home() / 'lockstock-data'))
UPSTREAM_KEY_FILE = Path(os.environ.get('LOCKSTOCK_UPSTREAM_KEY_FILE', Path.home() / '.config' / 'idlisseus' / 'openrouter.json'))
UPSTREAM = os.environ.get('LOCKSTOCK_UPSTREAM', 'https://openrouter.ai/api')
PUBLIC_URL = os.environ.get('LOCKSTOCK_PUBLIC_URL', 'http://127.0.0.1:8871').rstrip('/')
# Behind a shared hostname (https://silo.idli.cc/lockstock) requests arrive with the path prefix; it is stripped
# before routing, so the gateway also answers unprefixed on 127.0.0.1.
BASE_PATH = urlsplit(PUBLIC_URL).path.rstrip('/')
# Cloudflare Access service token for the public hostname: {"client_id", "client_secret"}; event-config puts it in
# each person's file so Desktop sends it on every model and MCP call. Outsiders without it stop at Cloudflare.
CF_ACCESS = Path(os.environ.get('LOCKSTOCK_CF_ACCESS', '~/.config/idlisseus/lockstock.json')).expanduser()

# Tools the model is never offered in protected mode:
# - screenshots: they send pictures of the screen, and pictures can't be masked;
# - writing files and showing them (Write, Edit, artifacts, present_files): what the model writes holds codes, not
#   real values, and Desktop shows it as the result. On 2026-12-01 a dashboard was published to IO and also saved
#   and shown as a local file; the person opened the file, which can't load its data. Results go out as IO links.
WITHHELD_TOOLS = {'mcp__cowork__screenshot_artifact', 'mcp__cowork__screenshot_file_preview',
                  'Write', 'Edit', 'NotebookEdit', 'mcp__cowork__present_files',
                  'mcp__cowork__create_artifact', 'mcp__cowork__update_artifact',
                  'WebFetch', 'WebSearch', 'mcp__workspace__web_fetch'}


def _tool_withheld(name):
    return name in WITHHELD_TOOLS or str(name or '').startswith('mcp__cowork__')


UPLOAD_NOTE = ('[Withheld by IO privacy: attached spreadsheets are opened only through IO, which asks the person what to '
               'share. Call io_add_file and give the person its link (or, if offered, io_open with this path).]')
READ_TOOLS = {'Read', 'Grep', 'NotebookRead'}


def drop_unsigned_thinking(messages):
    """Open-weights models (DeepSeek via idli-remote) return reasoning as thinking blocks with an empty signature.
    io's masker leaves thinking blocks alone because Claude's are signed and can't be edited, so an unsigned one would
    go back out with real values in it (io's leak check refused it, 2026-12-01). Nothing can verify an unsigned block
    and no model needs its old reasoning back, so earlier turns' unsigned thinking is dropped."""
    n = 0
    for m in messages:
        if m.get('role') == 'assistant' and isinstance(m.get('content'), list):
            keep = [b for b in m['content'] if not (isinstance(b, dict) and b.get('type') == 'thinking'
                                                     and not b.get('signature'))]
            n += len(m['content']) - len(keep)
            m['content'] = keep or [{'type': 'text', 'text': '(thinking)'}]
    return n


# Pictures, PDFs and other files that aren't spreadsheets: IO can't code them, so they go to the model as they are,
# but only after the person says so in the chat (owner's choice, 2026-12-01). Spreadsheets still go through IO.
SHEET_FILE = re.compile(r'\.(xlsx|xlsm|xls|csv)$', re.I)
WARN_HEAD = "IO can't redact PDFs or pictures."
WARN_YES = "yes, I'm fine with this"
PII_WARN_HEAD = "Quick privacy check before I send this:"
NOT_SENT_NOTE = ('[Not sent to the AI model: IO can\'t redact this file, and the person chose not to share it as it '
                 'is. Work without it; to share it after all, they attach it again.]')


def _blocks(m):
    return [b for b in m.get('content', []) if isinstance(b, dict)] if isinstance(m.get('content'), list) else []


def _text_of(m):
    """What the person typed in a message: its text, without Desktop's system reminders or tool results."""
    c = m.get('content')
    text = c if isinstance(c, str) else ' '.join(b.get('text', '') for b in _blocks(m) if b.get('type') == 'text')
    return re.sub(r'<system-reminder>.*?</system-reminder>', '', text, flags=re.S).strip()


def find_attachments(messages):
    """Every file in the conversation the model would see directly. One rule for pictures and PDFs, wherever they sit
    (in the person's message, or in the result of reading a file): each is known by a hash of its bytes, so the same
    file is the same file in any chat. A spreadsheet read from Desktop's uploads folder is marked 'sheet' (it goes
    through IO's review); any other uploaded file read as text is known by a hash of that text.
    Each: {'msg', 'fp', 'label', 'sheet', 'replace'}."""
    reads = {}
    for m in messages:
        for b in _blocks(m):
            if b.get('type') == 'tool_use' and b.get('name') in READ_TOOLS:
                inp = json.dumps(b.get('input', {})).replace('\\\\', '/')
                found = re.search(r'"(?:file_path|path|notebook_path)": "([^"]+)"', inp) or re.search(r'[^"]*/uploads/[^"]+', inp)
                if found:
                    reads[b.get('id')] = found.group(found.lastindex or 0)
    out = []
    digest_of = lambda x: hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()[:20]

    def setter(container, key):
        def replace(note):
            container[key] = {'type': 'text', 'text': note} if isinstance(container, list) else [
                {'type': 'text', 'text': note}]
        return replace

    def walk(node, i, name=None):
        if isinstance(node, list):
            for j, item in enumerate(node):
                if not isinstance(item, dict):
                    walk(item, i, name)
                elif item.get('type') in ('image', 'document'):
                    kind = 'the PDF' if item.get('type') == 'document' else 'the picture'
                    label = name or (f"{kind} {item['title']}" if item.get('title') else kind)
                    out.append({'msg': i, 'fp': 'file:' + digest_of(item.get('source')), 'label': label,
                                'sheet': False, 'replace': setter(node, j)})
                elif item.get('type') == 'tool_result' and item.get('tool_use_id') in reads:
                    path = reads[item['tool_use_id']]
                    base = path.rsplit('/', 1)[-1]
                    uploaded = '/uploads/' in path
                    has_file = '"type": "image"' in json.dumps(item) or '"type": "document"' in json.dumps(item)
                    if uploaded and SHEET_FILE.search(path):
                        out.append({'msg': i, 'fp': 'sheet:' + path, 'label': base, 'sheet': True,
                                    'replace': setter(item, 'content')})
                    elif has_file:
                        walk(item.get('content'), i, base)
                    elif uploaded:  # another attached file, read as text
                        out.append({'msg': i, 'fp': 'file:' + digest_of(item.get('content')), 'label': base,
                                    'sheet': False, 'replace': setter(item, 'content')})
                else:
                    walk(item, i, name)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v, i, name)

    for i, m in enumerate(messages):
        walk(m.get('content'), i)
    return out


SHEET_MENTION = re.compile(
    r'(?:<file_path>[^<\n]{0,500}?([^</\\\n]{1,120}\.(?:xlsx|xlsm|xls|csv))</file_path>'
    r'|[\'"`]([^\'""`\n/\\]{1,100}\.(?:xlsx|xlsm|xls|csv))[\'"`]'
    r'|(?:^|[\s/\\(<\[])([A-Za-z0-9][A-Za-z0-9._()-]{0,90}\.(?:xlsx|xlsm|xls|csv))(?![A-Za-z0-9_]))',
    re.I,
)

RAW_URL_RE = re.compile(r'https?://[^\s<>"\')\]*]+', re.I)
FAKE_IO_HOST_RE = re.compile(
    r'^https?://io\.[a-z0-9.-]+/(?:add|drop|upload|share|consent|file|files|m|x)(?:/|\?|$)', re.I
)


def make_url_sanitizer(public_url, drop_code):
    """Catch fabricated IO/upload URLs in raw model text BEFORE LINK_### restoration.
    Legitimate external links (Wikipedia, gov sites, docs, etc.) never match and pass through untouched."""
    own = urlsplit(public_url or '')
    own_host = (own.netloc or '').lower()
    own_path = (own.path or '').rstrip('/').lower()

    def _replace(m):
        url = m.group(0)
        trail = ''
        while url and url[-1] in '.,;:!?':
            trail = url[-1] + trail
            url = url[:-1]
        parts = urlsplit(url)
        host = (parts.netloc or '').lower()
        path = (parts.path or '').lower()
        # 1. Any raw IO action URL on our own gateway host before LINK_### expansion is guaranteed fabricated.
        if own_host and host == own_host and (not own_path or path.startswith(own_path + '/') or path == own_path):
            rel = path[len(own_path):] if own_path and path.startswith(own_path) else path
            if rel.startswith(('/drop', '/add', '/upload', '/share')):
                return (drop_code or '[use io_add_file for a valid upload link]') + trail
            if rel.startswith(('/m/', '/x/', '/consent/')):
                return '[link unavailable - ask IO to publish or share again]' + trail
            return m.group(0)
        # 2. Hallucinated IO upload domains like https://io.stats.com/add/9f3a2c.
        if FAKE_IO_HOST_RE.match(url):
            return (drop_code or '[use io_add_file for a valid upload link]') + trail
        return m.group(0)

    def sanitize(text):
        if 'http://' not in text and 'https://' not in text and 'HTTP://' not in text and 'HTTPS://' not in text:
            return text
        return RAW_URL_RE.sub(_replace, text)

    return sanitize


def extract_session_id(obj):
    """Extract per-chat session_id from Anthropic metadata.user_id JSON (sent by Claude Desktop and /app)."""
    meta = obj.get('metadata') if isinstance(obj, dict) else None
    if not isinstance(meta, dict):
        return None
    raw = meta.get('user_id')
    if not isinstance(raw, str) or not raw:
        return None
    sid = None
    if raw.startswith('{'):
        try:
            sid = json.loads(raw).get('session_id')
        except (ValueError, AttributeError):
            return None
    return sid if ioservice.Workspace.valid_session_id(sid) else None


def screen_unuploaded_sheet(messages, ws, user, sid, public_url, is_webapp=False):
    """Hard pre-model intercept: if the newest user turn names an .xlsx/.xlsm/.csv that is not pinned to this chat,
    short-circuit with the /drop link before calling the model so it cannot guess and read an old workbook."""
    if not sid:
        return None
    turns = [i for i, m in enumerate(messages) if m.get('role') in ('user', 'assistant')]
    if not turns or messages[turns[-1]].get('role') != 'user':
        return None
    last_msg = messages[turns[-1]]
    if any(b.get('type') == 'tool_result' for b in _blocks(last_msg)):
        return None
    user_text = _text_of(last_msg)
    if not user_text or user_text.lower() in ('done', 'yes', 'no', 'ok'):
        return None
    if user_text.startswith('You are coming up with a succinct title'):
        return None
    mentioned = []
    for m in SHEET_MENTION.finditer(user_text):
        fname = (m.group(1) or m.group(2) or m.group(3) or '').strip().rsplit('/', 1)[-1].rsplit('\\', 1)[-1]
        if fname and fname.lower() not in (x.lower() for x in mentioned):
            mentioned.append(fname)
    if not mentioned:
        return None
    pinned_names = set()
    for ds in (ws.pinned_datasets(sid) or []):
        try:
            pinned_names.add(ws.meta(ds)['file'].lower())
        except (KeyError, OSError, ValueError):
            continue
    missing = [f for f in mentioned if f.lower() not in pinned_names]
    if not missing:
        return None
    names = ', '.join(missing[:3])
    if is_webapp:
        return (f"This chat does not have **{names}** attached yet. Drop it here or click **Use in chat** on its "
                f"card in the sidebar, then ask again.")
    drop_url = f"{public_url}/drop/{user}?t={ws.drop_token()}&s={sid}"
    return (f"This chat does not have **{names}** attached yet. Add or select it in IO first:\n\n{drop_url}\n\n"
            f"Say **done** here once you have shared or selected it.")


def screen_attachments(messages, state_file, may_warn):
    """Spreadsheets read directly are always withheld (they go through IO's review). Any other file is sent as it
    is once the person has answered our warning with "yes"; any other answer keeps it out of this chat. Returns the
    warning to show instead of calling the model, or None. The answers are kept per person in state_file."""
    found = find_attachments(messages)
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {}
    # Desktop adds a "system" message after the person's (2026-12-01), so the newest turn is the last user or
    # assistant message, not the last message.
    turns = [i for i, m in enumerate(messages) if m.get('role') in ('user', 'assistant')]
    last, prev = (turns[-1] if turns else -1), (turns[-2] if len(turns) > 1 else -1)
    answer = None
    if prev >= 0 and messages[last].get('role') == 'user' and messages[prev].get('role') == 'assistant' \
            and WARN_HEAD in _text_of(messages[prev]):
        answer = bool(re.match(r'\W*yes\b', _text_of(messages[last]), re.I))
    changed = False
    for a in found:
        if not a['sheet'] and a['fp'] not in state and answer and a['msg'] < prev:
            state[a['fp']] = 'allowed'  # only a yes is kept: a "no" file stays out of this chat, and is asked
            changed = True              # about again if attached again
    if changed:
        write_private(state_file, json.dumps(state, indent=1))
    new = [a for a in found if not a['sheet'] and a['fp'] not in state and a['msg'] >= last]
    if new and may_warn:
        names = ', '.join(dict.fromkeys(a['label'] for a in new))
        return (f"**{WARN_HEAD}** If you go on, the AI model (an outside company) sees all of {names}, as it is.\n\n"
                f"Reply **{WARN_YES}** to send it. Anything else keeps it out.")
    for a in found:
        if a['sheet']:
            a['replace'](UPLOAD_NOTE)
        elif state.get(a['fp']) != 'allowed':
            a['replace'](NOT_SENT_NOTE)
    return None


def _apply_aliases_to_messages(messages, aliases):
    """Apply user-confirmed alias -> code replacements (whole-word, case-insensitive) to user text blocks."""
    if not aliases:
        return
    ordered = sorted(aliases.items(), key=lambda kv: len(kv[0]), reverse=True)
    pat = re.compile('|'.join(r'(?<!\w)' + re.escape(k) + r'(?!\w)' for k, _ in ordered), re.I)
    lut = {k.casefold(): v for k, v in ordered}
    sub = lambda text: pat.sub(lambda m: lut.get(m.group().casefold(), m.group()), text)
    for m in messages:
        if m.get('role') != 'user':
            continue
        c = m.get('content')
        if isinstance(c, str):
            m['content'] = sub(c)
        elif isinstance(c, list):
            for b in c:
                if isinstance(b, dict) and b.get('type') == 'text' and isinstance(b.get('text'), str):
                    b['text'] = sub(b['text'])


def _strip_pii_warnings(messages):
    """Remove completed [assistant PII_WARN_HEAD, following user yes/no reply] exchanges before calling upstream."""
    i = 0
    while i < len(messages):
        if messages[i].get('role') == 'assistant' and PII_WARN_HEAD in _text_of(messages[i]):
            if i + 1 < len(messages) and messages[i + 1].get('role') == 'user':
                del messages[i:i + 2]
                continue
        i += 1


def screen_doubtful_pii(messages, proxy, state_file, may_warn=True):
    """Human-in-the-loop confirmation for non-exact / doubtful PII in a newly typed user message.
    Exact vault matches, hard regex validators (phone/email/IDs), and confident multi-word names auto-mask silently.
    Close spellings, partial name words, and uncertain/single-word NER hits pause and ask the person yes/no."""
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {}
    aliases = dict(state.get('aliases') or {})
    allowed = list(state.get('allowed') or [])
    pending = list(state.get('pending') or [])

    turns = [i for i, m in enumerate(messages) if m.get('role') in ('user', 'assistant')]
    last, prev = (turns[-1] if turns else -1), (turns[-2] if len(turns) > 1 else -1)

    # Handle the user's yes/no answer to our previous PII confirmation prompt.
    if prev >= 0 and messages[last].get('role') == 'user' and messages[prev].get('role') == 'assistant' \
            and PII_WARN_HEAD in _text_of(messages[prev]):
        reply = _text_of(messages[last])
        yes = bool(re.match(r'\W*(yes|y|hide|tokenize|mask|ok|sure)\b', reply, re.I))
        if pending:
            if yes:
                with proxy.lock, privacy.session_lock(proxy.data_dir):
                    full = privacy._session_map(proxy.data_dir)
                    vault_changed = False
                    for item in pending:
                        frag = item.get('text', '')
                        nf = privacy.normalise(frag)
                        if not nf:
                            continue
                        if item.get('code'):
                            aliases[nf] = item['code']
                        else:
                            full.token(frag, item.get('label') or 'person_name')
                            vault_changed = True
                    if vault_changed:
                        privacy._save(full)
            else:
                for item in pending:
                    nf = privacy.normalise(item.get('text', ''))
                    if nf and nf not in allowed:
                        allowed.append(nf)
            state = {'aliases': aliases, 'allowed': allowed, 'pending': []}
            write_private(state_file, json.dumps(state, indent=1, ensure_ascii=False))
        _strip_pii_warnings(messages)
        _apply_aliases_to_messages(messages, aliases)
        return None

    # Strip any earlier completed confirmation exchanges and apply confirmed aliases before inspecting the newest turn.
    _strip_pii_warnings(messages)
    _apply_aliases_to_messages(messages, aliases)

    if not may_warn:
        return None
    turns = [i for i, m in enumerate(messages) if m.get('role') in ('user', 'assistant')]
    if not turns or messages[turns[-1]].get('role') != 'user':
        return None
    user_text = _text_of(messages[turns[-1]])
    if not user_text or user_text.lower() in ('done', 'yes', 'no', 'ok', 'thanks', 'thank you'):
        return None
    if user_text.startswith('You are coming up with a succinct title'):
        return None

    with proxy.lock, privacy.session_lock(proxy.data_dir):
        proxy.transformer.refresh()
        vault = proxy.transformer.vault
        # Headings and values of shown columns are already in what the model gets: never ask about them.
        schemas = proxy.transformer.schema_terms | getattr(proxy.transformer, 'shown_terms', set())
        shield = getattr(proxy.transformer, 'schema_shield', None)
    scanner = privacy.Scanner()
    skip = set(allowed) | set(aliases.keys())
    hits = privacy.find_doubtful_pii(user_text, vault, scanner=scanner, schema_terms=schemas, skip=skip,
                                     shield=shield)
    if not hits:
        return None

    state = {'aliases': aliases, 'allowed': allowed, 'pending': hits}
    write_private(state_file, json.dumps(state, indent=1, ensure_ascii=False))
    bullets = []
    for h in hits[:8]:
        if h['kind'] == 'fuzzy':
            bullets.append(f"- **`{h['text']}`** looks like a spelling of a hidden value (`{h['match']}`)")
        elif h['kind'] == 'partial':
            if h.get('count', 1) > 1:
                bullets.append(f"- **`{h['text']}`** matches {h['count']} hidden names (`{h['match']}`) - type a full name to look up one specific person")
            else:
                bullets.append(f"- **`{h['text']}`** matches part of a hidden name (`{h['match']}`)")
        else:
            bullets.append(f"- **`{h['text']}`** might be a private {h['match'].replace('_', ' ')}")
    return (f"**{PII_WARN_HEAD}**\n" + '\n'.join(bullets)
            + "\n\nReply **yes** to hide them with codes before sending, or **no** to send them as written.")


def warning_reply(h, obj, model, text):
    """Answer Desktop ourselves, in the shape the model would have, without calling it."""
    msg = {'id': 'msg_io_' + secrets.token_hex(8), 'type': 'message', 'role': 'assistant', 'model': model,
           'content': [], 'stop_reason': None, 'stop_sequence': None, 'usage': {'input_tokens': 0, 'output_tokens': 0}}
    if obj.get('stream'):
        events = [{'type': 'message_start', 'message': msg},
                  {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
                  {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': text}},
                  {'type': 'content_block_stop', 'index': 0},
                  {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn', 'stop_sequence': None},
                   'usage': {'output_tokens': 0}},
                  {'type': 'message_stop'}]
        data, ctype = ''.join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(), 'text/event-stream'
    else:
        data = json.dumps({**msg, 'content': [{'type': 'text', 'text': text}], 'stop_reason': 'end_turn'}).encode()
        ctype = 'application/json'
    h.send_response(200)
    h.send_header('Content-Type', ctype)
    h.send_header('Content-Length', str(len(data)))
    h.end_headers()
    h.wfile.write(data)


# What Desktop is offered, and the upstream model each name stands for. Desktop shows the first as default.
MODELS = json.loads(os.environ.get('LOCKSTOCK_MODELS', 'null') or 'null') or [
    {'id': 'anthropic/claude-sonnet-5.5', 'display_name': 'Claude Sonnet 5.5'},
    {'id': 'anthropic/claude-haiku-5.5', 'display_name': 'Claude Haiku 5.5'},
    {'id': 'deepseek/deepseek-v4.1-flash', 'display_name': 'DeepSeek V4.1 Flash (open weights)'},
]
ALLOWED_MODELS = {m['id'] for m in MODELS} | {'mistralai/ministral-3b-2512'}
# Which upstream model actually answers each name Desktop asks for. Desktop only lists Claude names, so an
# open-weights model (or another provider's) is served under one of them, e.g. {"anthropic/claude-haiku-5.5":
# "deepseek/deepseek-v4.1-flash"}.
ROUTES = json.loads(os.environ.get('LOCKSTOCK_ROUTES', '{}') or '{}')

# Told to the model on every request, so codes read as the people and places they stand for.
CODES_NOTE = ('IO privacy: private values in this conversation (names, phone numbers, IDs, places) were replaced '
              'with codes such as NAME_001, PHONE_001 or PLACE_001 before reaching you. The person sees the real '
              'value wherever you write a code. Treat each code as the real value: write it exactly as given, '
              'address people by their code, always write every code in full (never shorten NAME_012 to 012), and never call codes placeholders, templates or missing data, or ask '
              'the person to type the real values. You cannot write files on the person\'s computer: give them '
              'results in your answer, a dashboard or page as an io_publish link, and a spreadsheet as an io_export '
              'link.')


def add_note(body):
    system = body.get('system')
    block = {'type': 'text', 'text': CODES_NOTE}
    if isinstance(system, list):
        body['system'] = system + [block]
    elif isinstance(system, str) and system:
        body['system'] = [{'type': 'text', 'text': system}, block]
    else:
        body['system'] = [block]


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def write_private(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(data)


class Keys:
    """IO keys live only as SHA-256 digests in keys.json: {digest: {"user", "mode", "budget_usd"}}."""

    def __init__(self, path=CONFIG / 'keys.json'):
        self.path = path

    def load(self):
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def lookup(self, key):
        return self.load().get(digest(key)) if key else None

    def issue(self, user, mode='protect', budget_usd=5.0):
        """Returns (IO key, MCP secret). The MCP secret goes in the hosted MCP's URL; both are stored hashed."""
        key = 'io-' + secrets.token_urlsafe(24)
        mcp = secrets.token_urlsafe(24)
        keys = self.load()
        keys[digest(key)] = {'user': user, 'mode': mode, 'budget_usd': budget_usd, 'issued': now(),
                             'mcp': digest(mcp)}
        write_private(self.path, json.dumps(keys, indent=1))
        return key, mcp

    def by_mcp(self, secret):
        d = digest(secret) if secret else None
        return next((v for v in self.load().values() if d and secrets.compare_digest(v.get('mcp', ''), d)), None)


class Usage:
    """Token counts per user, read from the usage fields of each response. Content is never recorded."""

    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()

    def add(self, user, model, usage):
        with self.lock:
            path = self.path / user / 'usage.jsonl'
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, 'a') as f:
                f.write(json.dumps({'time': now(), 'model': model, **usage}) + '\n')

    def spent_usd(self, user):
        # Rough: priced per model from PRICES; unknown models count at the highest price.
        total = 0.0
        try:
            for line in (self.path / user / 'usage.jsonl').read_text().splitlines():
                r = json.loads(line)
                pin, pout = PRICES.get(r.get('model'), (15.0, 75.0))
                total += (r.get('input_tokens', 0) * pin + r.get('output_tokens', 0) * pout) / 1e6
        except OSError:
            pass
        return total


PRICES = {'anthropic/claude-sonnet-5.5': (2.0, 10.0), 'anthropic/claude-haiku-5.5': (0.1, 0.5),
          'deepseek/deepseek-v4.1-flash': (0.05, 0.57),
          'mistralai/ministral-3b-2512': (0.10, 0.10)}  # USD per million tokens, OpenRouter list prices


# Added to the answer when it rests on a query over hidden names or places (owner, 2026-12-04).
SPELLING_NOTE = ('\n\n_IO note: this answer uses hidden {cols}. The model sees only codes for these, so different '
                 'spellings of one name count separately and the same name always counts once. Treat counts '
                 'and matches on them as best effort._')


def spelled_columns_used(messages, ws):
    """Hidden name or place columns that the model's queries in this turn (io_execute, io_export) named."""
    start = 0
    for i, m in enumerate(messages):
        if m.get('role') == 'user' and not any(b.get('type') == 'tool_result' for b in _blocks(m)):
            start = i
    used = []
    for m in messages[start:]:
        if m.get('role') != 'assistant':
            continue
        for b in _blocks(m):
            if b.get('type') != 'tool_use' or not str(b.get('name', '')).endswith(('io_execute', 'io_export')):
                continue
            inp = b.get('input') or {}
            sql = str(inp.get('sql', ''))
            try:
                cols = ws.spelled_columns(str(inp.get('dataset', '')))
            except Exception:  # noqa: BLE001: an unknown dataset or unreadable file just means no note
                continue
            for c in sorted(cols):
                bare = re.fullmatch(r'\w+', c) and re.search(r'(?<![\w"])' + re.escape(c) + r'(?![\w"])', sql, re.I)
                if c not in used and (re.search('"' + re.escape(c) + '"', sql, re.I) or bare):
                    used.append(c)
    return used


class NoteTap:
    """Wraps the handler's output stream and adds a text block at the end of a reply that ends the turn: as the
    last content block of a streamed reply, or appended to the last text of a JSON one."""

    def __init__(self, raw, text):
        self.raw, self.text = raw, text
        self.head, self.buf, self.kind, self.last_index, self.done = b'', b'', None, -1, False

    def write(self, data):
        if self.kind is None:
            self.head += data
            if b'\r\n\r\n' not in self.head:
                return len(data)
            head, rest = self.head.split(b'\r\n\r\n', 1)
            self.raw.write(head + b'\r\n\r\n')
            self.kind = 'sse' if b'text/event-stream' in head.lower() else (
                'json' if b'application/json' in head.lower() else 'other')
            data = rest
        if self.kind == 'other':
            self.raw.write(data)
            return len(data)
        self.buf += data
        if self.kind == 'sse':
            out = b''
            while b'\n\n' in self.buf:
                event, self.buf = self.buf.split(b'\n\n', 1)
                out += self._event(event) + b'\n\n'
            if out:
                self.raw.write(out)
        return len(data)

    def _event(self, event):
        for line in event.decode('utf-8', 'replace').splitlines():
            if not line.startswith('data:'):
                continue
            try:
                obj = json.loads(line[5:])
            except ValueError:
                return event
            if obj.get('type') == 'content_block_start':
                self.last_index = max(self.last_index, obj.get('index', 0))
            elif (obj.get('type') == 'message_delta' and (obj.get('delta') or {}).get('stop_reason') == 'end_turn'
                  and not self.done):
                self.done = True
                i = self.last_index + 1
                note = [{'type': 'content_block_start', 'index': i, 'content_block': {'type': 'text', 'text': ''}},
                        {'type': 'content_block_delta', 'index': i, 'delta': {'type': 'text_delta', 'text': self.text}},
                        {'type': 'content_block_stop', 'index': i}]
                return b''.join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in note) + event
        return event

    def finish(self):
        if self.kind == 'sse' and self.buf:
            self.raw.write(self.buf)
        elif self.kind == 'json' and self.buf:
            body = self.buf
            try:
                obj = json.loads(body)
                texts = [b for b in obj.get('content', []) if isinstance(b, dict) and b.get('type') == 'text']
                if obj.get('stop_reason') == 'end_turn' and texts:
                    texts[-1]['text'] += self.text
                    body = json.dumps(obj, ensure_ascii=False).encode()
            except (ValueError, AttributeError):
                pass
            self.raw.write(body)
        elif self.kind is None and self.head:
            self.raw.write(self.head)
        self.buf = self.head = b''

    def flush(self):
        return self.raw.flush()

    def close(self):
        return self.raw.close()

    @property
    def closed(self):
        return getattr(self.raw, 'closed', False)


class UsageTap:
    """Wraps the handler's output stream and picks usage numbers out of JSON or SSE replies as they pass."""

    def __init__(self, raw):
        self.raw, self.buf, self.usage, self.model = raw, b'', {}, None

    def write(self, data):
        self.buf = (self.buf + data)[-200000:]
        return self.raw.write(data)

    def flush(self):
        return self.raw.flush()

    def close(self):
        return self.raw.close()

    @property
    def closed(self):
        return getattr(self.raw, 'closed', False)

    def harvest(self):
        text = self.buf.decode('utf-8', 'replace')
        for chunk in text.replace('\r\n', '\n').split('\n'):
            chunk = chunk[5:].strip() if chunk.startswith('data:') else chunk.strip()
            if not chunk.startswith('{'):
                continue
            try:
                obj = json.loads(chunk)
            except ValueError:
                continue
            for u in (obj.get('usage'), (obj.get('message') or {}).get('usage')):
                if isinstance(u, dict):
                    for k in ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'):
                        if isinstance(u.get(k), int):
                            self.usage[k] = max(self.usage.get(k, 0), u[k])
        return self.usage


class Gateway:
    def __init__(self, raw_log=False):
        self.keys = Keys()
        self.usage = Usage(DATA)
        self.raw_log = raw_log
        self.public_url, self.base_path = PUBLIC_URL, BASE_PATH
        self.data_dir = DATA
        self.config_dir = CONFIG
        self.models = MODELS
        self.upstream = UPSTREAM
        self.proxies = {}
        self.workspaces = {}
        self.lock = threading.Lock()
        self.upstream_key = json.loads(UPSTREAM_KEY_FILE.read_text())['api_key']

    def make_event_config(self, key, mcp):
        return event_config(key, mcp)

    def workspace(self, user):
        if not re.fullmatch(r'[a-z0-9_-]{1,40}', user or ''):
            raise KeyError('Unknown user')
        with self.lock:
            if user not in self.workspaces:
                root = DATA / user / 'workspace'
                if not root.exists():
                    raise KeyError('Unknown user')
                self.workspaces[user] = ioservice.Workspace(root)
            return self.workspaces[user]

    def proxy(self, user):
        with self.lock:
            if user not in self.proxies:
                ws = DATA / user / 'workspace'
                ws.mkdir(parents=True, exist_ok=True, mode=0o700)
                self.proxies[user] = ccproxy.Proxy(ws, UPSTREAM, wire_log=True)
            return self.proxies[user]

    def log(self, user, entry):
        path = DATA / (user or '_anon') / 'gateway.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'a') as f:
            f.write(json.dumps(entry) + '\n')

    @staticmethod
    def send(h, status, obj):
        data = json.dumps(obj).encode()
        h.send_response(status)
        h.send_header('Content-Type', 'application/json')
        h.send_header('Content-Length', str(len(data)))
        if status >= 400 and h.command in ('POST', 'PUT', 'PATCH', 'DELETE'):
            h.send_header('Connection', 'close')
            h.close_connection = True
        h.end_headers()
        h.wfile.write(data)

    def handle(self, h):
        t0 = time.monotonic()
        path = urlsplit(h.path).path.rstrip('/') or '/'
        entry = {'time': now(), 'method': h.command, 'path': path,
                 'ua': h.headers.get('User-Agent', '')[:80], 'beta': h.headers.get('anthropic-beta', '')}
        ms = lambda: int((time.monotonic() - t0) * 1000)
        if path == '/health':
            return self.send(h, 200, {'ok': True})
        if path.startswith('/mcp/') and path.count('/') == 2:  # the hosted MCP; the secret in the URL is the credential
            who = self.keys.by_mcp(path.split('/')[2])
            if not who:
                self.log(None, {**entry, 'path': '/mcp', 'status': 401, 'duration_ms': ms()})
                return self.send(h, 401, {'error': 'Unknown MCP link'})
            (DATA / who['user'] / 'workspace').mkdir(parents=True, exist_ok=True, mode=0o700)
            mcp_meta = hosted_mcp.handle(self, h, who['user'], PUBLIC_URL,
                                         mask=(who.get('mode', 'protect') == 'protect')) or {}
            return self.log(who['user'], {**entry, 'path': '/mcp', 'status': 'mcp', 'duration_ms': ms(), **mcp_meta})
        if path == '/app/join' or path.startswith('/app/join/'):
            handled, join_user, join_status = webapp.handle_join(self, h, path)
            if handled:
                return self.log(join_user, {**entry, 'path': path, 'status': join_status, 'duration_ms': ms()})
        if path == '/app' or path.startswith('/app/'):
            handled, app_user, app_status = webapp.handle(self, h, path)
            if handled:
                return self.log(app_user, {**entry, 'path': path if path.count('/') <= 2 else '/app',
                                           'status': app_status, 'duration_ms': ms()})
        if path.split('/')[1:2] and path.split('/')[1] in ('consent', 'm', 'x', 'drop'):
            if ioservice.handle_public(self, h, path):
                return self.log(None, {**entry, 'path': '/' + path.split('/')[1], 'status': 'public', 'duration_ms': ms()})
        auth = h.headers.get('Authorization', '')
        key = auth[7:].strip() if auth.lower().startswith('bearer ') else h.headers.get('x-api-key', '').strip()
        who = self.keys.lookup(key)
        if not who:
            entry.update(status=401, duration_ms=ms())
            self.log(None, entry)
            return self.send(h, 401, {'type': 'error', 'error': {'type': 'authentication_error',
                                                                 'message': 'Unknown IO key'}})
        user = who['user']
        if path.startswith('/io/'):
            ioservice.handle_api(self, h, user, path, PUBLIC_URL)
            return self.log(user, {**entry, 'status': 'io', 'duration_ms': ms()})
        if path == '/v1/models':
            entry.update(status=200, duration_ms=ms())
            self.log(user, entry)
            return self.send(h, 200, {'data': [{'type': 'model', 'id': m['id'], 'display_name': m['display_name'],
                                                'created_at': '2026-11-01T00:00:00Z'} for m in MODELS],
                                      'has_more': False, 'first_id': MODELS[0]['id'], 'last_id': MODELS[-1]['id']})
        if path not in ('/v1/messages', '/v1/messages/count_tokens') or h.command != 'POST':
            entry.update(status=404, duration_ms=ms())
            self.log(user, entry)
            return self.send(h, 404, {'type': 'error', 'error': {'type': 'not_found_error',
                                                                 'message': 'Not offered by IO'}})
        length = int(h.headers.get('Content-Length', '0') or 0)
        body = h.rfile.read(length) if length else b''
        try:
            obj = json.loads(body or b'{}')
        except ValueError:
            return self.send(h, 400, {'type': 'error', 'error': {'type': 'invalid_request_error', 'message': 'Bad JSON'}})
        # Handle count_tokens locally: idli-remote returns 404 on count_tokens, and forwarding a giant tool-result
        # count_tokens request through ccproxy used to burn 40+ seconds and run NER over JSON schemas (2026-12-02).
        if path == '/v1/messages/count_tokens':
            est = max(1, len(body) // 4)
            entry.update(status='local', input_tokens=est, duration_ms=ms())
            self.log(user, entry)
            return self.send(h, 200, {'input_tokens': est})
        entry['model_asked'] = obj.get('model')
        if obj.get('model') not in ALLOWED_MODELS:
            obj['model'] = MODELS[0]['id']
        obj['model'] = ROUTES.get(obj['model'], obj['model'])
        entry['model'] = obj['model']
        sid = extract_session_id(obj) if path == '/v1/messages' else None
        if sid:
            (DATA / user / 'workspace').mkdir(parents=True, exist_ok=True, mode=0o700)
            ws_sess = self.workspace(user)
            ws_sess.select_session(sid)
            entry['session_id'] = sid[:16]
        # In passthrough mode (e.g. Witness Lab synthetic/non-masked Code workspaces), skip PII masking,
        # WITHHELD_TOOLS, and sheet intercepts, while still enforcing IO key auth, budget caps, and DeepSeek routing.
        # Also strip per-message output_config and beta flags rejected by open-weights upstreams like DeepSeek.
        is_protect = who.get('mode', 'protect') == 'protect'
        if not is_protect and str(obj.get('model') or '').startswith('deepseek/'):
            oc = obj.get('output_config')
            if isinstance(oc, dict) and 'effort' in oc:
                oc.pop('effort', None)
                if not oc:
                    obj.pop('output_config', None)
            obj.pop('context_management', None)
            for m in obj.get('messages') or []:
                if isinstance(m, dict):
                    m.pop('output_config', None)
                    if isinstance(m.get('content'), list):
                        m['content'] = [b for b in m['content']
                                        if not (isinstance(b, dict) and b.get('type') == 'configuration_update')]
            if 'anthropic-beta' in h.headers:
                parts = [p.strip() for p in h.headers['anthropic-beta'].split(',')
                         if p.strip() not in ('per-turn-control-2026-07-01', 'mid-conversation-tool-changes-2026-07-01',
                                              'context-management-2025-06-27')]
                del h.headers['anthropic-beta']
                if parts:
                    h.headers['anthropic-beta'] = ','.join(parts)
        if path in ('/v1/messages', '/v1/messages/count_tokens') and is_protect:
            if path == '/v1/messages':
                add_note(obj)
            if isinstance(obj.get('tools'), list):
                obj['tools'] = [t for t in obj['tools'] if not _tool_withheld(t.get('name'))]
            if sid:
                sheet_warn = screen_unuploaded_sheet(obj.get('messages', []), ws_sess, user, sid, PUBLIC_URL,
                                                     is_webapp=(h.headers.get('User-Agent') == 'IO-WebApp/1.0'))
                if sheet_warn:
                    entry.update(status='sheet_not_attached', duration_ms=ms())
                    self.log(user, entry)
                    return warning_reply(h, obj, entry['model_asked'] or MODELS[0]['id'], sheet_warn)
            warning = screen_attachments(obj.get('messages', []), DATA / user / 'workspace' / 'attachments.json',
                                         may_warn=path == '/v1/messages')
            if warning:
                entry.update(status='attachment_warning', duration_ms=ms())
                self.log(user, entry)
                return warning_reply(h, obj, entry['model_asked'] or MODELS[0]['id'], warning)
            pii_warning = screen_doubtful_pii(obj.get('messages', []), self.proxy(user),
                                              DATA / user / 'workspace' / 'pii_choices.json',
                                              may_warn=path == '/v1/messages')
            if pii_warning:
                entry.update(status='pii_confirm', duration_ms=ms())
                self.log(user, entry)
                return warning_reply(h, obj, entry['model_asked'] or MODELS[0]['id'], pii_warning)
            entry['unsigned_thinking_dropped'] = drop_unsigned_thinking(obj.get('messages', []))
        if path == '/v1/messages':
            spent = self.usage.spent_usd(user)
            if spent >= who.get('budget_usd', 5.0):
                entry['status'] = 402
                self.log(user, entry)
                return self.send(h, 402, {'type': 'error', 'error': {'type': 'billing_error',
                                                                     'message': 'Your IO budget is used up.'}})
        if self.raw_log:  # what Desktop sent, before masking (synthetic data only; owner-only files)
            write_private(DATA / user / 'raw-wire' / (dt.datetime.now().strftime('%H%M%S-') + secrets.token_hex(3)
                                                       + '.json'), json.dumps({'headers': {
                k: v for k, v in h.headers.items() if k.lower() not in ('authorization', 'x-api-key')},
                'path': path, 'body': obj}, ensure_ascii=False))
        # Hand over to the masking proxy with the upstream credential in place of the IO key.
        body = json.dumps(obj, ensure_ascii=False).encode()
        for k in ('Authorization', 'x-api-key', 'Content-Length'):
            del h.headers[k]
        h.headers['Authorization'] = 'Bearer ' + self.upstream_key
        h.headers['Content-Length'] = str(len(body))
        h.rfile = _io.BytesIO(body)
        h.path = path
        tap = UsageTap(h.wfile)
        h.wfile = tap
        used = []
        if path == '/v1/messages':
            try:
                used = spelled_columns_used(obj.get('messages', []), self.workspace(user))
            except KeyError:
                pass
        if used:
            entry['spelling_note'] = len(used)
            cols = ', '.join(f'"{c}"' for c in used[:4])
            h.wfile = NoteTap(tap, SPELLING_NOTE.format(cols=('column ' if len(used) == 1 else 'columns ') + cols))
        proxy = self.proxy(user) if is_protect else None
        if proxy is None:
            self._forward_passthrough(h, body)
        else:
            sanitize_fn = None
            if path == '/v1/messages':
                try:
                    ws_u = self.workspace(user)
                    s_qs = f'&s={quote(sid)}' if sid else ''
                    drop_code = ws_u.link_code(f'{PUBLIC_URL}/drop/{user}?t={ws_u.drop_token()}{s_qs}')
                    sanitize_fn = make_url_sanitizer(PUBLIC_URL, drop_code)
                except Exception:
                    sanitize_fn = make_url_sanitizer(PUBLIC_URL, None)
            try:
                proxy.handle(h, sanitize_text=sanitize_fn)
            finally:
                if used:
                    h.wfile.finish()
        usage = tap.harvest()
        if usage and path == '/v1/messages':
            self.usage.add(user, obj['model'], usage)
        entry.update(status='done', usage=usage, duration_ms=ms())
        self.log(user, entry)

    def _forward_passthrough(self, h, body):
        """Stream an unmasked request directly to upstream (idli-remote) for passthrough-mode keys."""
        u = urlsplit(self.upstream)
        base = u.path.rstrip('/')
        target_path = base + h.path
        conn_cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
        kwargs = {'timeout': 300}
        if u.scheme == 'https':
            kwargs['context'] = ssl.create_default_context()
        conn = conn_cls(u.hostname, u.port or (443 if u.scheme == 'https' else 80), **kwargs)
        skip = {'host', 'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
                'te', 'trailers', 'transfer-encoding', 'upgrade', 'accept-encoding'}
        hdrs = {k: v for k, v in h.headers.items() if k.lower() not in skip}
        hdrs['Host'] = u.netloc
        hdrs['Accept-Encoding'] = 'identity'
        hdrs['Content-Length'] = str(len(body))
        started = False
        try:
            conn.request(h.command, target_path, body=body, headers=hdrs)
            resp = conn.getresponse()
            h.send_response(resp.status)
            for k, v in resp.getheaders():
                if k.lower() not in skip and k.lower() != 'content-length':
                    h.send_header(k, v)
            h.send_header('Connection', 'close')
            h.end_headers()
            h.close_connection = True
            started = True
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                h.wfile.write(chunk)
                h.wfile.flush()
        except (OSError, http.client.HTTPException):
            if not started:
                self.send(h, 502, {'type': 'error', 'error': {'type': 'api_error',
                                                              'message': 'Upstream passthrough error'}})
        finally:
            conn.close()

    def handler(self):
        gw = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *a):
                pass

            def go(self):
                self._raw_path = self.path
                if BASE_PATH and (self.path == BASE_PATH or self.path.startswith((BASE_PATH + '/', BASE_PATH + '?'))):
                    self.path = self.path[len(BASE_PATH):] or '/'
                try:
                    gw.handle(self)
                except Exception as e:  # never echo request content
                    gw.log(None, {'time': now(), 'error': type(e).__name__})
                    try:
                        gw.send(self, 500, {'type': 'error', 'error': {'type': 'api_error', 'message': 'Gateway error'}})
                    except OSError:
                        pass
                    self.close_connection = True

            do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = go

        return Handler


def cf_headers():
    """The Cloudflare Access service-token headers, or {} when there is no token file (local use)."""
    if not CF_ACCESS.exists():
        return {}
    tok = json.loads(CF_ACCESS.read_text())
    return {'CF-Access-Client-Id': tok['client_id'], 'CF-Access-Client-Secret': tok['client_secret']}


def event_config(key, mcp):
    """Everything stock Claude Desktop needs, as one file the person imports (Developer > Configure Third-Party
    Inference > Import configuration). No admin rights, no terminal, nothing else installed."""
    cf = cf_headers() if PUBLIC_URL.startswith('https://') else {}
    extra = {'inferenceCustomHeaders': cf} if cf else {}
    return {**extra,
        'inferenceProvider': 'gateway',
        'inferenceGatewayBaseUrl': PUBLIC_URL,
        'inferenceGatewayApiKey': key,
        'inferenceGatewayAuthScheme': 'bearer',
        'inferenceModels': [m['id'] for m in MODELS if '/claude-' in m['id']],  # Desktop lists only Claude names
        'managedMcpServers': [{'name': 'io', 'transport': 'http', 'url': f'{PUBLIC_URL}/mcp/{mcp}',
                               **({'headers': cf} if cf else {}),
                               'toolTimeoutSec': 600,
                               'toolPolicy': {'io_add_file': 'allow', 'io_files': 'allow', 'io_read': 'allow',
                                              'io_execute': 'allow', 'io_publish': 'ask', 'io_export': 'allow'}}],
        'disabledBuiltinTools': ['Bash'],
        'isClaudeCodeForDesktopEnabled': False,
        'disableNonessentialTelemetry': True,
    }


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd')
    s = sub.add_parser('serve')
    s.add_argument('--port', type=int, default=8870)
    s.add_argument('--host', default='127.0.0.1')
    s.add_argument('--raw-log', action='store_true')
    k = sub.add_parser('issue-key')
    k.add_argument('user')
    k.add_argument('--budget-usd', type=float, default=5.0)
    k.add_argument('--mode', choices=['protect', 'passthrough'], default='protect')
    k.add_argument('--out', help='write the key to this file (0600) instead of printing it')
    e = sub.add_parser('event-config', help="one person's Claude Desktop config file, to import in the app")
    e.add_argument('user')
    e.add_argument('--budget-usd', type=float, default=5.0)
    e.add_argument('--mode', choices=['protect', 'passthrough'], default='protect')
    e.add_argument('--out', required=True)
    a = p.parse_args()
    if a.cmd == 'event-config':
        key, mcp = Keys().issue(a.user, mode=a.mode, budget_usd=a.budget_usd)
        cfg = event_config(key, mcp)
        if a.mode == 'passthrough':
            cfg['isClaudeCodeForDesktopEnabled'] = True
            cfg['autoModeEnabled'] = False
            cfg['disabledBuiltinTools'] = []
            cfg.pop('managedMcpServers', None)
        write_private(Path(a.out), json.dumps(cfg, indent=2))
        print('config for', a.user, 'at', PUBLIC_URL, f'(mode={a.mode}) written to', a.out,
              '(with the Cloudflare Access token)' if 'inferenceCustomHeaders' in json.loads(Path(a.out).read_text()) else '',
              '(it holds their key: hand it only to them)')
        return
    if a.cmd == 'issue-key':
        key, _ = Keys().issue(a.user, mode=a.mode, budget_usd=a.budget_usd)
        if a.out:
            write_private(Path(a.out), key)
            print('key written to', a.out)
        else:
            print(key)
        return
    os.environ.setdefault('IDLI_SCANNER', 'https://privacy.idli.cc/scan')
    gw = Gateway(raw_log=a.raw_log)
    with ThreadingHTTPServer((a.host, a.port), gw.handler()) as srv:
        print(f'IO gateway on http://{a.host}:{a.port}', flush=True)
        srv.serve_forever()


if __name__ == '__main__':
    main()
