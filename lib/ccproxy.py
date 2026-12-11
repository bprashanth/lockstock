#!/usr/bin/env python3
"""Loopback Claude Code masking proxy. Run with python -I lib/ccproxy.py --data-dir DIR."""
import argparse
from collections import OrderedDict

import copy
import datetime as dt
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

# Direct execution under -I deliberately adds only this checkout's package root.
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from lib import privacy, wirelog  # noqa: E402
from lib.privacy_engine.pseudonymize import PseudonymMap, TOKEN_RE, normalise  # noqa: E402

CONTENT_PATHS = {'/v1/messages', '/v1/messages/count_tokens'}
SIGNED = {'thinking', 'redacted_thinking'}
REMINDER = re.compile(r'<system-reminder\b[^>]*>.*?(?:</system-reminder\s*>|$)', re.I | re.S)
HOP = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
       'te', 'trailer', 'transfer-encoding', 'upgrade'}


def walk(node, fn, keys=False):
    """Transform JSON string values, preserving signed blocks in their entirety."""
    if isinstance(node, str):
        return fn(node)
    if isinstance(node, list):
        return [walk(x, fn, keys) for x in node]
    if isinstance(node, dict):
        if node.get('type') in SIGNED:
            return copy.deepcopy(node)
        if keys and node.get('type') in ('tool_use', 'server_tool_use') and node.get('name') not in DISPLAY_TOOLS:
            # Claude's commands and scripts run on the masked copies in its folder, so they keep their codes.
            return copy.deepcopy(node)
        return {fn(k) if keys else k: walk(v, fn, keys) for k, v in node.items()}
    return node


CONTENT_FIELDS = ("system", "messages")
# Tools whose input is only shown to the person (questions with options, a task list): these get real values back.
# Every other tool input keeps its codes, because Claude's commands run on masked copies of the files.
DISPLAY_TOOLS = {'AskUserQuestion', 'TodoWrite', 'ExitPlanMode'}
# Field names of the Messages API (and the fixed values of 'role' and 'type'): structure, never the person's data.
PROTOCOL_KEYS = {'role', 'content', 'type', 'text', 'id', 'name', 'input', 'tool_use_id', 'is_error', 'source',
                 'media_type', 'data', 'url', 'cache_control', 'citations', 'signature', 'thinking', 'title',
                 'context', 'file_id'}


class Transformer:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).resolve()
        self.cache = OrderedDict()
        self.assistant_text_ledger = OrderedDict()  # sha256(shown_text) -> raw_masked_text
        self.tool_use_ledger = OrderedDict()        # tool_use_id -> (sha256(input_json), input_dict)
        self.certified_results = OrderedDict()      # sha256(io_tool_result_text) -> True
        self.schema_terms = set()
        self.schema_shield = None
        self.shown_terms = set()
        self.shown_index = None
        self.skip_ner = set()
        self.signature = None
        self.full = None
        self.vault = PseudonymMap()
        self.revision = 0
        self.refresh()

    @staticmethod
    def _digest(text):
        return hashlib.sha256(text.encode('utf-8')).digest()

    @staticmethod
    def _lru_put(store, key, value, limit=2000):
        store[key] = value
        store.move_to_end(key)
        while len(store) > limit:
            store.popitem(last=False)

    def record_assistant_text(self, raw_masked, restored_shown):
        if isinstance(raw_masked, str) and isinstance(restored_shown, str) and restored_shown:
            self._lru_put(self.assistant_text_ledger, self._digest(restored_shown), raw_masked)

    def record_tool_use(self, tool_id, tool_input):
        if tool_id and isinstance(tool_input, dict):
            d = self._digest(json.dumps(tool_input, sort_keys=True, ensure_ascii=False))
            self._lru_put(self.tool_use_ledger, tool_id, (d, copy.deepcopy(tool_input)))

    def certify_tool_result(self, text):
        if isinstance(text, str) and text:
            self._lru_put(self.certified_results, self._digest(text), True)

    def refresh(self):
        settings = self.data_dir / 'privacy.json'
        raw = settings.read_bytes() if settings.exists() else b'{}'
        options = json.loads(raw)
        files = []
        for name, config in sorted(options.items()):
            if config.get('mode') == 'mask':
                key = privacy._key(self.data_dir, name)
                stat = (self.data_dir / key).stat()
                files.append((key, stat.st_mtime_ns, stat.st_size))
        vp = self.data_dir / 'vault' / 'session.json'
        rp = self.data_dir / '.idli/reveals.json'
        cp = self.data_dir / 'pii_choices.json'
        sp = self.data_dir / 'active_scope.json'
        revealed = rp.read_bytes() if rp.exists() else b'[]'
        choices_raw = cp.read_bytes() if cp.exists() else b'{}'
        scope_raw = sp.read_bytes() if sp.exists() else b''
        signature = (raw, tuple(files), vp.stat().st_mtime_ns if vp.exists() else None, revealed, choices_raw, scope_raw)
        if signature == self.signature:
            return
        old, old_allowed = dict(self.vault.display), dict(getattr(self, 'allowed', {}) or {})
        self.full = privacy.session_vault(self.data_dir)
        self.vault, self.allowed = privacy.proxy_vault(self.data_dir, self.full)
        self.schema_terms = privacy.schema_terms(self.data_dir)
        self.schema_shield = self._schema_shield(self.schema_terms)
        self.shown_terms = privacy.shown_values(self.data_dir)
        from lib.privacy_engine.known_index import KnownIndex
        self.shown_index = KnownIndex(self.shown_terms)
        try:
            self.skip_ner = {normalise(x) for x in json.loads(choices_raw).get('allowed', []) if isinstance(x, str)}
        except (ValueError, AttributeError):
            self.skip_ner = set()
        self.vault.forward = {normalise(v): c for c, v in self.vault.display.items()}
        self.vault.refresh()
        added = {c for c in self.vault.display if c not in old}
        same = all(self.vault.display.get(c) == v for c, v in old.items())
        # Nothing changed, or only new secret links (LINK_###, minted by IO, so absent from anything sent before):
        # masked strings stay valid. Anything else new may sit in old history: mask everything again.
        if not (self.signature and same and self.allowed == old_allowed and all(c.startswith('LINK_') for c in added)):
            self.cache.clear()
            self.revision += 1
        self.signature = (raw, tuple(files), vp.stat().st_mtime_ns, revealed, choices_raw, scope_raw)

    @staticmethod
    def _schema_shield(terms):
        """One pattern for the sheet names, table names and column headings in scope, longest first. The model gets
        them as they are in io_read, so coding them in a message only breaks the link: 'SHGs formed' went out as
        VALUE_034 and 'State Code' as 'PLACE_003 Code' because hidden cells held the same words (bench, 2026-12-03).
        A heading that is itself a hard identifier (a phone number) is not shielded."""
        parts = [r'\s+'.join(re.escape(w) for w in t.split())
                 for t in sorted(terms, key=len, reverse=True)
                 if len(t) >= 3 and re.search(r'[^\W\d_]', t) and not privacy._is_hard_identifier(t)]
        return re.compile(r'(?<!\w)(?:' + '|'.join(parts) + r')(?!\w)', re.I) if parts else None

    def shield_schema(self, text, protected):
        """Replace identifiers with markers recorded in `protected` (marker -> original text). A longer hidden value
        that contains or crosses a heading still wins: 'Yerawada Ward' is coded whole even with a column 'ward'."""
        if not self.schema_shield or not isinstance(text, str):
            return text
        known, _ = privacy._known_patterns(self.vault)
        spans = [(k.start(), k.end()) for k in known.finditer(text)] if known else []
        # A longer shown value wins too: 'Yerawada Ward' (a shown ward) lost its 'Ward' to a heading 'ward', and the
        # name detector then coded 'Yerawada' on its own (bench, 2026-12-04).
        if self.shown_index:
            spans += [m.span() for m in self.shown_index.finditer(text)]
        def mark(m):
            a, b = m.span()
            if any(x < b and y > a and (y - x) > (b - a) for x, y in spans):
                return m.group()
            marker = '\ue000' + chr(0xe100 + len(protected) % 0x1700) + chr(0xe100 + len(protected) // 0x1700) + '\ue001'
            protected[marker] = m.group()
            return marker
        return self.schema_shield.sub(mark, text)

    def string(self, text, scan, scanner, stats, fuzzy=False, readonly=False):
        digest = self._digest(text)
        key = (self.revision, scan, fuzzy, digest)
        if not readonly and key in self.cache:
            out, n, status = self.cache[key]
            self.cache.move_to_end(key)
            stats['masked'] += n
            if scan and stats['scanner'] == 'not used':
                stats['scanner'] = 'cached (' + status + ')'
            return out

        def detect(remaining):
            if not scan or readonly:
                return []
            remaining = REMINDER.sub(lambda m: ' ' * len(m.group()), remaining)
            if not remaining.strip():
                return []
            spans = scanner(remaining)
            stats['scanner'] = scanner.status
            out_spans = []
            # A hit inside a shown cell typed whole ('Quarterly Review' in 'Quarterly Review!A1:C7') is shown data too.
            shown_spans = [m.span() for m in self.shown_index.finditer(remaining)] if spans and self.shown_index else []
            for a, b, label, score in spans:
                frag = remaining[a:b]
                # Inside one shown value, or made only of shown values and the punctuation between them ('Disha,
                # Ward 02' tagged as one address; bench, 2026-12-04).
                covered = all(not ch.isalnum() or any(x <= a + j < y for x, y in shown_spans)
                              for j, ch in enumerate(frag))
                if covered and shown_spans and not privacy._is_hard_identifier(frag):
                    continue
                if re.fullmatch(r'[+-]?\d+(?:\.\d+)?', frag):
                    continue
                nf = normalise(frag)
                if not privacy._is_hard_identifier(frag) and (
                        nf in self.schema_terms or nf in self.shown_terms or nf in privacy.NON_DISTINCTIVE
                        or nf in self.skip_ner):
                    continue
                out_spans.append((a, b, label, score))
            return out_spans

        vault = copy.deepcopy(self.vault) if readonly else self.vault
        before = len(vault.display)
        # Shield approved contextual values from both regex and scanner re-detection.
        protected = {}
        for n, value in enumerate(sorted(self.allowed.values(), key=len, reverse=True)):
            marker = '\ue000' + chr(0xe100 + n) + '\ue001'
            text = re.sub(privacy._value_pattern(value), lambda m: protected.setdefault(marker, m.group()) and marker, text, flags=re.I)
        text = self.shield_schema(text, protected)
        out, found = privacy._redact(text, vault, detect, fuzzy=fuzzy)
        for marker, value in reversed(list(protected.items())):
            out = out.replace(marker, value)
        if not readonly:
            if len(self.vault.display) != before:
                self.revision += 1
                self.cache.clear()  # old history may now contain a newly discovered private value
            stats['masked'] += len(found)
            self.cache[(self.revision, scan, fuzzy, digest)] = (out, len(found), scanner.status)
            if len(self.cache) > 4000:
                self.cache.popitem(last=False)
        else:
            stats['masked'] += len(found)
        return out

    def _leak_free_text(self, text, patterns):
        return not privacy.known_leaks(text, self.vault, patterns)

    def _mask_assistant_content(self, content, clean, patterns):
        if isinstance(content, str):
            raw = self.assistant_text_ledger.get(self._digest(content))
            if raw is not None and self._leak_free_text(raw, patterns):
                self.assistant_text_ledger.move_to_end(self._digest(content))
                return raw
            return clean(content)
        if not isinstance(content, list):
            return walk(content, clean)
        out = []
        for block in content:
            if not isinstance(block, dict):
                out.append(walk(block, clean))
                continue
            btype = block.get('type')
            if btype in SIGNED:
                out.append(copy.deepcopy(block))
            elif btype == 'text' and isinstance(block.get('text'), str):
                d = self._digest(block['text'])
                raw = self.assistant_text_ledger.get(d)
                if raw is not None and self._leak_free_text(raw, patterns):
                    self.assistant_text_ledger.move_to_end(d)
                    out.append({**block, 'text': raw})
                else:
                    out.append({k: clean(v) if k == 'text' else walk(v, clean) for k, v in block.items()})
            elif btype in ('tool_use', 'server_tool_use') and block.get('name') not in DISPLAY_TOOLS:
                tid = block.get('id')
                hit = self.tool_use_ledger.get(tid) if tid else None
                inp = block.get('input')
                if hit and isinstance(inp, dict):
                    d = self._digest(json.dumps(inp, sort_keys=True, ensure_ascii=False))
                    if d == hit[0] and not self.leaks(inp):
                        self.tool_use_ledger.move_to_end(tid)
                        out.append(copy.deepcopy(block))
                        continue
                out.append(walk(block, clean))
            else:
                out.append(walk(block, clean))
        return out

    def _mask_tool_result(self, block, clean, patterns):
        rc = block.get('content')
        if isinstance(rc, str):
            d = self._digest(rc)
            if d in self.certified_results and self._leak_free_text(rc, patterns):
                self.certified_results.move_to_end(d)
                return copy.deepcopy(block)
        elif isinstance(rc, list):
            new_rc = []
            all_cert = True
            for sub in rc:
                if isinstance(sub, dict) and sub.get('type') == 'text' and isinstance(sub.get('text'), str):
                    d = self._digest(sub['text'])
                    if d in self.certified_results and self._leak_free_text(sub['text'], patterns):
                        self.certified_results.move_to_end(d)
                        new_rc.append(copy.deepcopy(sub))
                        continue
                all_cert = False
                new_rc.append(walk(sub, clean))
            if all_cert:
                return {**block, 'content': new_rc}
            return {k: new_rc if k == 'content' else walk(v, clean) for k, v in block.items()}
        return walk(block, clean)

    def outbound(self, body, readonly=False):
        self.refresh()
        stats = {'masked': 0, 'scanner': 'not used'}
        scanner = privacy.Scanner()
        out = copy.deepcopy(body)
        clean = lambda text: self.string(text, False, scanner, stats, fuzzy=False, readonly=readonly)
        # Decision 2026-12-02: never blindly fuzzy-match chat traffic; exact matches + validators + NER only.
        typed = lambda text: self.string(text, not readonly, scanner, stats, fuzzy=False, readonly=readonly)
        patterns = privacy.leak_patterns(self.vault)
        rev_before = self.revision
        if 'system' in out:
            out['system'] = walk(out['system'], clean)
        messages = out.get('messages', [])
        last_user = max((i for i, m in enumerate(messages) if m.get('role') == 'user'), default=-1)
        for i, message in enumerate(messages):
            if 'content' not in message:
                continue
            content = message['content']
            role = message.get('role')
            if role == 'assistant':
                message['content'] = self._mask_assistant_content(content, clean, patterns)
            elif i == last_user and isinstance(content, str):
                message['content'] = typed(content)
            elif i == last_user and isinstance(content, list):
                new_blocks = []
                for block in content:
                    if isinstance(block, dict) and block.get('type') == 'text' and isinstance(block.get('text'), str):
                        new_blocks.append({k: typed(v) if k == 'text' else walk(v, clean) for k, v in block.items()})
                    elif isinstance(block, dict) and block.get('type') == 'tool_result':
                        new_blocks.append(self._mask_tool_result(block, clean, patterns))
                    else:
                        new_blocks.append(walk(block, clean))
                message['content'] = new_blocks
            elif isinstance(content, list):
                message['content'] = [
                    self._mask_tool_result(block, clean, patterns)
                    if isinstance(block, dict) and block.get('type') == 'tool_result'
                    else walk(block, clean) for block in content]
            else:
                message['content'] = walk(content, clean)
        # Only re-walk earlier messages if this turn actually discovered a brand-new vault value.
        if not readonly and self.revision != rev_before:
            patterns = privacy.leak_patterns(self.vault)
            if 'system' in out:
                out['system'] = walk(out['system'], clean)
            for message in messages:
                if 'content' not in message:
                    continue
                if message.get('role') == 'assistant':
                    message['content'] = self._mask_assistant_content(message['content'], clean, patterns)
                else:
                    message['content'] = walk(message['content'], clean)
        if not readonly:
            self.full.forward.update(self.vault.forward)
            self.full.display.update(self.vault.display)
            self.full.counters.update(self.vault.counters)
            if self.full.display != PseudonymMap(self.full.path).display:
                privacy._save(self.full)
                self.signature = (*self.signature[:2], self.full.path.stat().st_mtime_ns, *self.signature[3:])
        return out, stats

    def leaks(self, body):
        # Inspect decoded JSON values AND keys: quotes/backslashes must not hide leaks.
        def strings(node, in_input=False):
            if isinstance(node, str):
                yield node
            elif isinstance(node, (int, float)) and not isinstance(node, bool):
                yield str(int(node)) if isinstance(node, float) and node.is_integer() else str(node)
            elif isinstance(node, list):
                for v in node:
                    yield from strings(v, in_input)
            elif isinstance(node, dict):
                # Claude's own signed reasoning came from Anthropic word for word and cannot be edited (the signature
                # would break), so it can only hold what Anthropic already had. Refusing it stalled a whole session
                # when a scanner false positive ("six" tagged as an age) appeared in Claude's reasoning (2026-11-15).
                if node.get('type') in SIGNED and node.get('signature' if node['type'] == 'thinking' else 'data'):
                    return
                for k, v in node.items():
                    # The Messages API's own structure is not the person's content: a hidden cell 'Role' (a stacked
                    # table's heading row) matched the key "role" and every request was refused (bench, 2026-12-03).
                    # Keys inside a tool's input and every string value are still checked.
                    if k in PROTOCOL_KEYS and not in_input:
                        if k in ('role', 'type') and isinstance(v, str):
                            continue
                    else:
                        yield k
                    yield from strings(v, in_input or k == 'input')
        # Only what can carry the person's data: the system prompt and the conversation. Claude Code's own tool
        # definitions and settings fields (tools, safeguards, metadata...) are its fixed text, and ordinary words in
        # them ("pip", "mine") matched short values of masked columns and blocked every request (2026-11-14).
        if isinstance(body, dict) and any(k in body for k in CONTENT_FIELDS):  # a whole request
            body = {k: body[k] for k in CONTENT_FIELDS if k in body}
        # Values the person revealed are shown whole, even when a hidden value is a word inside one ("fern" inside
        # "Fern sp."; laptop, 2026-11-15). Masking shields them, so the check must too.
        shield = [re.compile(privacy._value_pattern(v), re.I) for v in sorted(self.allowed.values(), key=len, reverse=True)]
        def unshielded(text):
            for pattern in shield:
                text = pattern.sub(' ', text)
            return self.shield_schema(text, {})
        patterns = privacy.leak_patterns(self.vault)
        return any(privacy.known_leaks(unshielded(text), self.vault, patterns) for text in strings(body))

    def where(self, body):
        """For the log when a request is refused: which codes leaked and under which top-level field (never the
        values themselves), e.g. [["tools", "PLACE_004"]]."""
        out = []
        for field, node in ((k, body[k]) for k in CONTENT_FIELDS if isinstance(body, dict) and k in body):
            text = json.dumps(node, ensure_ascii=False)
            for v in privacy.known_leaks(text, self.vault):
                code = self.vault.forward.get(privacy.normalise(v)) if hasattr(self.vault, 'forward') else None
                out.append([field, code or '?'])
        return out[:20]

    def restore(self, body):
        restored = walk(body, self.full.rehydrate, keys=True)
        if isinstance(body, dict) and isinstance(body.get('content'), list) and isinstance(restored, dict):
            for raw_b, shown_b in zip(body['content'], restored.get('content', [])):
                if not isinstance(raw_b, dict) or not isinstance(shown_b, dict):
                    continue
                if raw_b.get('type') == 'text' and isinstance(raw_b.get('text'), str) and isinstance(shown_b.get('text'), str):
                    self.record_assistant_text(raw_b['text'], shown_b['text'])
                elif raw_b.get('type') in ('tool_use', 'server_tool_use') and raw_b.get('name') not in DISPLAY_TOOLS:
                    self.record_tool_use(raw_b.get('id'), raw_b.get('input'))
        return restored


class StreamRestorer:
    """Hold a possible code tail, including a complete code that could gain digits."""
    tail = re.compile(r'[A-Z][A-Z_]{0,24}(?:\\_)?\d*$')
    url_tail = re.compile(r'(?:https?://[^\s<>"\')\]*]*|https?:/?|https?|htt|ht|h)$', re.I)

    def __init__(self, vault, escaped=False, pre_restore=None):
        self.vault, self.escaped, self.pre_restore = vault, escaped, pre_restore
        self.held = ''
        self.previous = ''

    def restore(self, text):
        if self.pre_restore and text:
            text = self.pre_restore(text)
        def sub(m):
            real = self.vault.display.get(m.group().replace('\\_', '_'))
            if real is None:
                return m.group()
            return json.dumps(real, ensure_ascii=False)[1:-1] if self.escaped else real
        return TOKEN_RE.sub(sub, text)

    def feed(self, chunk):
        text = self.held + chunk
        match = self.tail.search(text)
        cut = len(text)
        if match:
            pos = match.start()
            preceding = text[:pos] if pos else self.previous
            boundary = not preceding or not re.match(r'\w', preceding[-1]) or preceding.endswith(('\\n', '\\t', '\\r'))
            tail = match.group().replace('\\_', '_')
            if boundary and any(code.startswith(tail) for code in self.vault.display):
                cut = pos
        if self.pre_restore:
            um = self.url_tail.search(text)
            if um and (len(text) - um.start()) < 240:
                pos = um.start()
                preceding = text[:pos] if pos else self.previous
                if not preceding or not re.match(r'\w', preceding[-1]) or preceding.endswith(('\\n', '\\t', '\\r')):
                    cut = min(cut, pos)
        out, self.held = text[:cut], text[cut:]
        # Keep the original boundary when a new chunk starts inside an ordinary word.
        prefix = self.previous[-2:] if self.previous else ''
        result = self.restore(prefix + out)[len(prefix):] if prefix else self.restore(out)
        if out:
            self.previous = (self.previous + out)[-2:]
        return result

    def flush(self):
        out, self.held = self.held, ''
        return self.restore(out)


class SSE:
    def __init__(self, vault, on_text=None, on_tool_use=None, pre_restore=None):
        self.vault = vault
        self.blocks = {}
        self.code_tools = set()
        self.on_text = on_text
        self.on_tool_use = on_tool_use
        self.pre_restore = pre_restore
        self._raw_text = {}
        self._shown_text = {}
        self._tool_meta = {}
        self._tool_json = {}

    @staticmethod
    def event(obj):
        return ('event: ' + obj['type'] + '\ndata: ' + json.dumps(obj, ensure_ascii=False) + '\n\n').encode()

    def process(self, raw):
        lines = raw.decode('utf-8').splitlines()
        data = '\n'.join(line[5:].lstrip(' ') for line in lines if line.startswith('data:'))
        try:
            obj = json.loads(data)
        except (ValueError, TypeError):
            return raw
        if not isinstance(obj, dict):
            return raw
        kind = obj.get('type')
        index = obj.get('index')
        if kind == 'content_block_start':
            block = obj.get('content_block', {})
            if block.get('type') in ('tool_use', 'server_tool_use') and block.get('name') not in DISPLAY_TOOLS:
                self.code_tools.add(index)
                if self.on_tool_use and block.get('id'):
                    self._tool_meta[index] = block['id']
                    self._tool_json[index] = []
            elif block.get('type') == 'text' and self.on_text:
                init = block.get('text', '')
                self._raw_text[index] = [init] if init else []
                self._shown_text[index] = [init] if init else []
        if kind == 'content_block_delta':
            delta = obj.get('delta', {})
            if not isinstance(delta, dict):
                return raw
            field = {'text_delta': 'text', 'input_json_delta': 'partial_json'}.get(delta.get('type'))
            if field == 'partial_json' and index in self.code_tools:
                if index in self._tool_json and isinstance(delta.get(field), str):
                    self._tool_json[index].append(delta[field])
                return raw
            if field and isinstance(delta.get(field), str):
                key = (index, delta['type'])
                if delta['type'] == 'text_delta' and index in self._raw_text:
                    self._raw_text[index].append(delta[field])
                restorer = self.blocks.setdefault(
                    key, StreamRestorer(self.vault, field == 'partial_json',
                                        pre_restore=self.pre_restore if field == 'text' else None))
                delta[field] = restorer.feed(delta[field])
                if delta['type'] == 'text_delta' and index in self._shown_text and delta[field]:
                    self._shown_text[index].append(delta[field])
                return self.event(obj)
        if kind == 'content_block_stop':
            flushed = b''
            self.code_tools.discard(index)
            for key in list(self.blocks):
                if key[0] == index:
                    text = self.blocks.pop(key).flush()
                    if text:
                        if key[1] == 'text_delta' and index in self._shown_text:
                            self._shown_text[index].append(text)
                        field = 'partial_json' if key[1] == 'input_json_delta' else 'text'
                        flushed += self.event({'type': 'content_block_delta', 'index': index,
                                               'delta': {'type': key[1], field: text}})
            if index in self._raw_text:
                raw_s = ''.join(self._raw_text.pop(index))
                if self.pre_restore and raw_s:
                    raw_s = self.pre_restore(raw_s)
                shown_s = ''.join(self._shown_text.pop(index, []))
                if self.on_text and raw_s:
                    self.on_text(raw_s, shown_s)
            if index in self._tool_meta:
                tid = self._tool_meta.pop(index)
                parts = self._tool_json.pop(index, [])
                if self.on_tool_use and parts:
                    try:
                        parsed = json.loads(''.join(parts))
                        if isinstance(parsed, dict):
                            self.on_tool_use(tid, parsed)
                    except ValueError:
                        pass
            return flushed + raw
        return raw

    def stream(self, response):
        lines = []
        for line in response:
            lines.append(line)
            if line in (b'\n', b'\r\n'):
                yield self.process(b''.join(lines))
                lines = []
        if lines:
            yield self.process(b''.join(lines))


def state_file(data_dir):
    return Path(data_dir) / '.idli' / 'ccproxy.json'


class Proxy:
    def __init__(self, data_dir, upstream='https://api.anthropic.com', wire_log=False):
        self.data_dir = Path(data_dir).resolve()
        self.upstream = urlsplit(upstream)
        if self.upstream.scheme not in ('http', 'https') or not self.upstream.hostname or self.upstream.username or self.upstream.query or self.upstream.fragment:
            raise ValueError('Upstream must be an HTTP(S) base URL without credentials')
        self.transformer = Transformer(self.data_dir)
        self.wire_log = wire_log
        self.lock = threading.RLock()
        self.log_lock = threading.Lock()
        self.instance = secrets.token_hex(16)

    def certify_tool_result(self, text):
        with self.lock:
            self.transformer.certify_tool_result(text)

    def handler(self):
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def handle_one_request(self):
                # BaseHTTPRequestHandler otherwise prints exceptions containing request data.
                try:
                    super().handle_one_request()
                except (OSError, ValueError, http.client.HTTPException):
                    self.close_connection = True

            def go(self):
                proxy.handle(self)

            do_POST = do_GET = do_HEAD = do_OPTIONS = do_PUT = do_PATCH = do_DELETE = go

        return Handler

    def log(self, entry):
        with self.log_lock:
            path = self.data_dir / 'ccproxy.log'
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, 'a') as f:
                f.write(json.dumps(entry) + '\n')

    @staticmethod
    def error(h, status, message):
        data = json.dumps({'type': 'error', 'error': {
            'type': 'permission_error' if status == 403 else 'invalid_request_error' if status < 500 else 'api_error',
            'message': message}}).encode()
        h.send_response(status)
        h.send_header('Content-Type', 'application/json')
        h.send_header('Content-Length', str(len(data)))
        h.send_header('Connection', 'close')
        h.end_headers()
        h.close_connection = True
        if h.command != 'HEAD':
            h.wfile.write(data)

    def handle(self, h, sanitize_text=None):
        path = urlsplit(h.path).path
        entry = {'time': dt.datetime.now(dt.timezone.utc).isoformat(), 'path': path,
                 'status': 502, 'masked': 0, 'scanner': 'not used', 'refused': False}
        connection = None
        started = False
        try:
            if path == '/_ccproxy/health' and h.command == 'GET':
                data = json.dumps({'instance': self.instance}).encode()
                h.send_response(200)
                h.send_header('Content-Length', str(len(data)))
                h.end_headers()
                h.wfile.write(data)
                entry['status'] = 200
                return
            protected = h.command == 'POST' and path.rstrip('/') in CONTENT_PATHS
            if h.headers.get('Transfer-Encoding'):
                entry.update(status=400, refused=True)
                return self.error(h, 400, 'Transfer-Encoding is unsupported')
            if protected and h.headers.get('Content-Encoding', 'identity') != 'identity':
                entry.update(status=415, refused=True)
                return self.error(h, 415, 'Encoded request bodies are unsupported')
            try:
                length = int(h.headers.get('Content-Length', '0'))
                if length < 0:
                    raise ValueError('Invalid length')
            except ValueError:
                entry.update(status=400, refused=True)
                return self.error(h, 400, 'Invalid Content-Length')
            body = h.rfile.read(length) if length else None
            if protected:
                try:
                    obj = json.loads(body or b'')
                    if not isinstance(obj, dict):
                        raise ValueError('Expected an object')
                    readonly = path.rstrip('/') == '/v1/messages/count_tokens'
                    with self.lock, privacy.session_lock(self.data_dir):
                        obj, stats = self.transformer.outbound(obj, readonly=readonly)
                        entry.update(stats)
                        app = h.headers.get('X-Idli-App', 'Claude')
                        if self.transformer.leaks(obj):
                            entry.update(status=403, refused=True, leaks=self.transformer.where(obj))
                            wirelog.record(app, None, 'refused', entry.get('masked', 0), True,
                                           [c for _, c in entry['leaks']], self.data_dir)
                            return self.error(h, 403, 'Refused: private values remain in the outgoing body')
                        wirelog.record(app, obj, 'sent', entry.get('masked', 0), data_dir=self.data_dir)
                        body = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()
                        # Each response retains the vault for its own request, including during concurrent requests.
                        vault = copy.deepcopy(self.transformer.full)
                    if self.wire_log:
                        folder = self.data_dir / 'ccproxy-wire'
                        folder.mkdir(mode=0o700, exist_ok=True)
                        with open(folder / (secrets.token_hex(12) + '.json'), 'xb') as f:
                            os.chmod(f.name, 0o600)
                            f.write(body)
                except (ValueError, KeyError, TypeError, AttributeError, OSError):
                    entry.update(status=400, refused=True)
                    return self.error(h, 400, 'Could not prepare the masked request')
            blocked = HOP | {'host', 'content-length', 'accept-encoding', 'x-idli-app'}
            blocked |= {v.strip().lower() for v in h.headers.get('Connection', '').split(',')}
            headers = {k: v for k, v in h.headers.items() if k.lower() not in blocked}
            headers['Accept-Encoding'] = 'identity'
            cls = http.client.HTTPSConnection if self.upstream.scheme == 'https' else http.client.HTTPConnection
            connection = cls(self.upstream.hostname, self.upstream.port, timeout=300)
            route = self.upstream.path.rstrip('/') + h.path
            connection.request(h.command, route, body=body, headers=headers)
            response = connection.getresponse()
            entry['status'] = response.status
            content_type = response.getheader('Content-Type', '')
            if protected and response.getheader('Content-Encoding', 'identity') != 'identity':
                entry['status'] = 502
                return self.error(h, 502, 'Encoded upstream responses are unsupported')
            # Read/restore JSON before sending response headers so malformed JSON is a clean 502.
            payload = None
            if protected and 'application/json' in content_type:
                raw_resp = json.loads(response.read())
                if sanitize_text and isinstance(raw_resp, dict) and isinstance(raw_resp.get('content'), list):
                    for raw_b in raw_resp['content']:
                        if isinstance(raw_b, dict) and raw_b.get('type') == 'text' and isinstance(raw_b.get('text'), str):
                            raw_b['text'] = sanitize_text(raw_b['text'])
                restored_resp = walk(raw_resp, vault.rehydrate, keys=True)
                if isinstance(raw_resp, dict) and isinstance(raw_resp.get('content'), list) and isinstance(restored_resp, dict):
                    with self.lock:
                        for raw_b, shown_b in zip(raw_resp['content'], restored_resp.get('content', [])):
                            if not isinstance(raw_b, dict) or not isinstance(shown_b, dict):
                                continue
                            if raw_b.get('type') == 'text' and isinstance(raw_b.get('text'), str) and isinstance(shown_b.get('text'), str):
                                self.transformer.record_assistant_text(raw_b['text'], shown_b['text'])
                            elif raw_b.get('type') in ('tool_use', 'server_tool_use') and raw_b.get('name') not in DISPLAY_TOOLS:
                                self.transformer.record_tool_use(raw_b.get('id'), raw_b.get('input'))
                payload = json.dumps(restored_resp, ensure_ascii=False).encode()
            h.send_response(response.status)
            blocked = HOP | {'content-length'}
            blocked |= {v.strip().lower() for v in response.getheader('Connection', '').split(',')}
            for k, v in response.getheaders():
                if k.lower() not in blocked:
                    h.send_header(k, v)
            h.send_header('Connection', 'close')
            h.end_headers()
            h.close_connection = True
            started = True
            if h.command == 'HEAD' or response.status in (204, 304):
                return
            if payload is not None:
                chunks = [payload]
            elif protected and 'text/event-stream' in content_type:
                def rec_text(raw_s, shown_s):
                    with self.lock:
                        self.transformer.record_assistant_text(raw_s, shown_s)
                def rec_tool(tid, inp):
                    with self.lock:
                        self.transformer.record_tool_use(tid, inp)
                chunks = SSE(vault, on_text=rec_text, on_tool_use=rec_tool, pre_restore=sanitize_text).stream(response)
            else:
                chunks = iter(lambda: response.read1(65536), b'')
            for chunk in chunks:
                h.wfile.write(chunk)
                h.wfile.flush()
        except (OSError, ValueError, TypeError, http.client.HTTPException):
            entry['status'] = 502
            if not started:
                self.error(h, 502, 'Proxy could not complete the upstream request')
        finally:
            if connection:
                connection.close()
            self.log(entry)


def _alive(state):
    try:
        with urlopen(f"http://127.0.0.1:{int(state['port'])}/_ccproxy/health", timeout=2) as r:
            return json.load(r).get('instance') == state['instance']
    except (OSError, ValueError, KeyError, TypeError):
        return False


def ensure(data_dir):
    """Return the port of this directory's detached proxy, starting one if needed."""
    import fcntl
    data_dir = Path(data_dir).resolve()
    sf = state_file(data_dir)
    sf.parent.mkdir(parents=True, exist_ok=True)
    with open(sf.parent / 'ccproxy-start.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(sf.read_text())
            if state.get('data_dir') == str(data_dir) and _alive(state):
                return state['port']
        except (OSError, ValueError, KeyError, TypeError):
            pass
        process = subprocess.Popen([sys.executable, '-I', str(Path(__file__).resolve()),
                                    '--data-dir', str(data_dir), '--port', '0'],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(80):
            if process.poll() is not None:
                break
            time.sleep(.1)
            try:
                state = json.loads(sf.read_text())
                if state.get('pid') == process.pid and _alive(state):
                    return state['port']
            except (OSError, ValueError, KeyError, TypeError):
                pass
        process.terminate()
        process.wait(timeout=5)
        raise RuntimeError('The Claude Code proxy did not start')


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'ensure':  # ccproxy.py ensure --data-dir DIR: start if needed, print port
        ep = argparse.ArgumentParser()
        ep.add_argument('--data-dir', required=True)
        print(ensure(ep.parse_args(sys.argv[2:]).data_dir))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--port', type=int, default=8870)
    parser.add_argument('--upstream', default='https://api.anthropic.com')
    parser.add_argument('--wire-log', action='store_true')
    args = parser.parse_args()
    # Reuse Scanner's configurable endpoint; proxy default is the hosted scanner.
    os.environ.setdefault('IDLI_SCANNER', 'https://privacy.idli.cc/scan')
    proxy = Proxy(args.data_dir, args.upstream, args.wire_log)
    with ThreadingHTTPServer(('127.0.0.1', args.port), proxy.handler()) as server:
        sf = state_file(proxy.data_dir)
        privacy._write(sf, {'port': server.server_port, 'pid': os.getpid(),
                            'data_dir': str(proxy.data_dir), 'instance': proxy.instance})
        try:
            server.serve_forever()
        finally:
            try:
                if json.loads(sf.read_text()).get('instance') == proxy.instance:
                    sf.unlink()
            except (OSError, ValueError):
                pass


if __name__ == '__main__':
    main()
