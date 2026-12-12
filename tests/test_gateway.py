#!/usr/bin/env python3
"""Regression and privacy tests for the IO gateway, IO service and MCP, against a fake upstream and fake scanner.

Run: .venv/bin/python -m unittest tests/test_gateway.py   (from the lockstock folder)
Nothing here reaches the internet. The fake upstream records every body the gateway would have sent out.
"""
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
FIXTURE = ROOT / 'tests' / 'fixtures' / 'household_survey.xlsx'
PRIVATE = json.loads((ROOT / 'tests' / 'fixtures' / 'household_survey.private.json').read_text())
SENT = []  # bodies the fake upstream received


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Fake(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        if self.path == '/scan':  # fake GLiNER: capitalised word pairs are names
            text = json.loads(body)['text']
            spans = [[m.start(), m.end(), 'person_name', .95] for m in re.finditer(r'\b[A-Z][a-z]+ [A-Z][a-z]+\b', text)]
            return self.reply(200, 'application/json', json.dumps({'spans': spans}).encode())
        obj = json.loads(body)
        SENT.append({'auth': self.headers.get('Authorization'), 'body': obj})
        first_txt = ''
        for m in obj.get('messages', []):
            if m.get('role') == 'user' and isinstance(m.get('content'), str):
                first_txt = m['content']
        if '__WEB_TRUNCATE_TEST__' in first_txt and not obj.get('stream'):
            out = {'id': 'm_trunc', 'type': 'message', 'role': 'assistant', 'model': obj['model'],
                   'content': [{'type': 'text', 'text': 'Now publishing the dashboard:'}],
                   'stop_reason': 'max_tokens', 'usage': {'input_tokens': 10, 'output_tokens': 16384}}
            return self.reply(200, 'application/json', json.dumps(out).encode())
        if '__FAKE_IO_URL_TEST__' in first_txt:
            echo = ('Here is your link: **https://io.stats.com/add/9f3a2c** and '
                    'see https://en.wikipedia.org/wiki/Drip_irrigation for background.')
        elif '__WEB_TOOL_TEST__' in first_txt and not obj.get('stream'):
            tool_turns = sum(1 for m in obj.get('messages', [])
                             if m.get('role') == 'user' and isinstance(m.get('content'), list)
                             and any(b.get('type') == 'tool_result' for b in m['content'] if isinstance(b, dict)))
            if tool_turns == 0:
                out = {'id': 'm1', 'type': 'message', 'role': 'assistant', 'model': obj['model'],
                       'content': [{'type': 'tool_use', 'id': 'toolu_web_1', 'name': 'io_files', 'input': {}}],
                       'stop_reason': 'tool_use', 'usage': {'input_tokens': 10, 'output_tokens': 5}}
                return self.reply(200, 'application/json', json.dumps(out).encode())
            if tool_turns == 1:
                out = {'id': 'm2', 'type': 'message', 'role': 'assistant', 'model': obj['model'],
                       'content': [{'type': 'tool_use', 'id': 'toolu_web_2', 'name': 'io_publish',
                                    'input': {'title': 'Village Pulse',
                                              'html': '<!doctype html><html><body><h1>NAME_001</h1></body></html>',
                                              'datasets': []}}],
                       'stop_reason': 'tool_use', 'usage': {'input_tokens': 10, 'output_tokens': 5}}
                return self.reply(200, 'application/json', json.dumps(out).encode())
            out = {'id': 'm3', 'type': 'message', 'role': 'assistant', 'model': obj['model'],
                   'content': [{'type': 'text', 'text': 'Built Village Pulse for NAME_001.'}],
                   'stop_reason': 'end_turn', 'usage': {'input_tokens': 10, 'output_tokens': 5}}
            return self.reply(200, 'application/json', json.dumps(out).encode())
        if '__FAKE_IO_URL_TEST__' not in first_txt:
            last = obj['messages'][-1]['content']
            last = last if isinstance(last, str) else ' '.join(b.get('text', '') for b in last if isinstance(b, dict))
            echo = 'You said: ' + last
        if obj.get('stream'):
            events = [{'type': 'message_start', 'message': {'id': 'm', 'type': 'message', 'role': 'assistant',
                                                             'content': [], 'model': obj['model'],
                                                             'usage': {'input_tokens': 10, 'output_tokens': 0}}},
                      {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}}]
            for i in range(0, len(echo), 3):  # 3-character chunks split codes across events
                events.append({'type': 'content_block_delta', 'index': 0,
                               'delta': {'type': 'text_delta', 'text': echo[i:i + 3]}})
            events += [{'type': 'content_block_stop', 'index': 0},
                       {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': 5}},
                       {'type': 'message_stop'}]
            data = ''.join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
            return self.reply(200, 'text/event-stream', data)
        out = {'id': 'm', 'type': 'message', 'role': 'assistant', 'model': obj['model'],
               'content': [{'type': 'text', 'text': echo}], 'stop_reason': 'end_turn',
               'usage': {'input_tokens': 10, 'output_tokens': 5}}
        return self.reply(200, 'application/json', json.dumps(out).encode())

    def reply(self, status, ctype, data):
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class GatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='lockstock-test-'))
        cls.fake_port = free_port()
        cls.fake = ThreadingHTTPServer(('127.0.0.1', cls.fake_port), Fake)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        (cls.tmp / 'upstream.json').write_text(json.dumps({'api_key': 'UPSTREAM-SECRET'}))
        cls.port = free_port()
        cls.env = {**os.environ, 'LOCKSTOCK_CONFIG': str(cls.tmp / 'config'), 'LOCKSTOCK_DATA': str(cls.tmp / 'data'),
                   'LOCKSTOCK_UPSTREAM': f'http://127.0.0.1:{cls.fake_port}',
                   'LOCKSTOCK_UPSTREAM_KEY_FILE': str(cls.tmp / 'upstream.json'),
                   'IDLI_SCANNER': f'http://127.0.0.1:{cls.fake_port}/scan', 'HOME': str(cls.tmp),
                   'LOCKSTOCK_PUBLIC_URL': f'http://127.0.0.1:{cls.port}'}
        out = subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'issue-key', 'alice',
                              '--out', str(cls.tmp / 'alice.key')], env=cls.env, capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        cls.key = (cls.tmp / 'alice.key').read_text()
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'issue-key', 'broke', '--budget-usd', '0',
                        '--out', str(cls.tmp / 'broke.key')], env=cls.env, check=True, capture_output=True)
        cls.proc = subprocess.Popen([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'serve', '--port', str(cls.port)],
                                    env=cls.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        for _ in range(50):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{cls.port}/health', timeout=1)
                break
            except OSError:
                time.sleep(.2)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        cls.fake.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ---------- helpers ----------
    def req(self, method, path, body=None, key=None, raw=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=60)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        h = {'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + key} if key else {}), **(headers or {})}
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = r.status, dict(r.getheaders()), r.read()
        c.close()
        return out

    def ask(self, messages, stream=True, extra=None):
        body = {'model': 'anthropic/claude-sonnet-5.5', 'max_tokens': 50, 'stream': stream, 'messages': messages,
                **(extra or {})}
        SENT.clear()
        status, headers, data = self.req('POST', '/v1/messages', body, self.key)
        text = ''
        if stream:
            for line in data.decode().splitlines():
                if line.startswith('data:'):
                    e = json.loads(line[5:])
                    if e.get('type') == 'content_block_delta':
                        text += e['delta'].get('text', '')
        else:
            text = json.loads(data)['content'][0]['text'] if status == 200 else data.decode()
        return status, text, (SENT[-1]['body'] if SENT else None)

    def upload_and_approve(self):
        s, _, d = self.req('POST', '/io/datasets', key=self.key, raw=FIXTURE.read_bytes(),
                           headers={'X-IO-Filename': 'household_survey.xlsx'})
        st = json.loads(d)
        if not st['approved']:
            url = st['_url'].split(str(self.port), 1)[1]
            s, _, page = self.req('GET', url)
            self.assertEqual(s, 200)
            pdata = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', page.decode(), re.S).group(1))
            # Quasi-IDs (Village, Ward) are flagged for click-to-hide, not hidden by default; include them here
            # so test_08..test_11 exercise full coded SQL on Village too.
            self.assertIn('Village', pdata['quasi'])
            self.assertNotIn('Village', pdata['hidden'])
            boxes = pdata['hidden'] + pdata['quasi']
            form = '&'.join(['action=approve'] + ['hide=' + urllib.request.quote(b) for b in boxes])
            s, _, _ = self.req('POST', url, raw=form.encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'})
            self.assertEqual(s, 200)
        return st['dataset']

    def suggested(self, page):
        """The columns the review page starts with hidden (its grid data is JSON in the page)."""
        data = re.search(r'<script id=data type="application/json">(.*?)</script>', page.decode(), re.S).group(1)
        return json.loads(data)['hidden']

    def leaked(self, body, values):
        text = json.dumps(body, ensure_ascii=False).lower()
        return [v for v in values if str(v).lower() in text]

    # ---------- tests ----------
    def test_01_unknown_key_refused(self):
        s, _, _ = self.req('POST', '/v1/messages', {'model': 'x', 'messages': []}, 'io-wrong')
        self.assertEqual(s, 401)

    def test_02_upstream_key_swapped_and_models(self):
        self.ask([{'role': 'user', 'content': 'hello'}])
        self.assertEqual(SENT[-1]['auth'], 'Bearer UPSTREAM-SECRET')
        s, _, d = self.req('GET', '/v1/models', key=self.key)
        self.assertIn('anthropic/claude-sonnet-5.5', [m['id'] for m in json.loads(d)['data']])

    def test_03_typed_name_and_phone_masked_and_restored_in_stream(self):
        s, text, sent = self.ask([{'role': 'user', 'content': 'Call Meera Kulkarni on 9876501234 today'}])
        self.assertEqual(s, 200)
        self.assertEqual(self.leaked(sent, ['Meera Kulkarni', '9876501234']), [])
        self.assertIn('NAME_', json.dumps(sent))
        self.assertIn('Meera Kulkarni', text)  # restored across 3-character chunk boundaries
        self.assertIn('9876501234', text)

    def test_04_history_stays_coded(self):
        # The person's screen showed the real name; when the history is sent again it must be coded again.
        s, text, sent = self.ask([{'role': 'user', 'content': 'Call Meera Kulkarni on 9876501234 today'},
                                  {'role': 'assistant', 'content': 'I will remind you to call Meera Kulkarni.'},
                                  {'role': 'user', 'content': 'And what number?'}], stream=False)
        self.assertEqual(self.leaked(sent, ['Meera Kulkarni', '9876501234']), [])

    def test_05_picture_waits_for_a_yes_and_screenshot_tools_removed(self):
        """IO can't code pictures or PDFs. The first time one appears, IO answers in the chat with a warning instead
        of calling the model; "yes, I'm fine with this" sends it as it is, anything else keeps it out for good."""
        img = {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'iVBORw0KGgo='}}
        # Also the tools that write files and show them: what they hold is codes, and Desktop shows it as the result.
        tools = [{'name': n, 'input_schema': {'type': 'object'}} for n in
                 ['mcp__cowork__screenshot_artifact', 'Read', 'Write', 'Edit', 'mcp__cowork__present_files',
                  'mcp__cowork__create_artifact', 'mcp__io__io_publish']]
        first = [{'role': 'user', 'content': [img, {'type': 'text', 'text': 'what is this'}]}]
        for stream in (True, False):
            s, warning, sent = self.ask(first, stream=stream, extra={'tools': tools})
            self.assertEqual((s, sent), (200, None))  # the model was not called
            self.assertIn("IO can't redact PDFs or pictures", warning)
        yes = first + [{'role': 'assistant', 'content': [{'type': 'text', 'text': warning}]},
                       {'role': 'user', 'content': [{'type': 'text', 'text': "Yes, I'm fine with this"}]}]
        s, text, sent = self.ask(yes, extra={'tools': tools})
        self.assertIn('iVBORw0KGgo', json.dumps(sent))  # sent as it is, once the person said so
        self.assertEqual([t['name'] for t in sent['tools']], ['Read', 'mcp__io__io_publish'])
        s, text, sent = self.ask(yes + [{'role': 'assistant', 'content': 'It is a chart.'},
                                        {'role': 'user', 'content': 'thanks'}])
        self.assertIn('iVBORw0KGgo', json.dumps(sent))  # remembered: not asked again
        other = {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'R0lGODlhAQAB'}}
        # Desktop puts a "system" message after the person's: the picture is still in the newest turn
        s, w2, sent = self.ask([{'role': 'user', 'content': [other, {'type': 'text', 'text': 'and this?'}]},
                                {'role': 'system', 'content': 'You are Claude.'}])
        self.assertEqual((sent, "IO can't redact" in w2), (None, True))
        no = [{'role': 'user', 'content': [other, {'type': 'text', 'text': 'and this?'}]},
              {'role': 'assistant', 'content': [{'type': 'text', 'text': warning}]},
              {'role': 'user', 'content': 'no, leave it out'}]
        for _ in range(2):  # kept out, and not asked about again in this chat
            s, text, sent = self.ask(no)
            self.assertNotIn('R0lGODlhAQAB', json.dumps(sent))
            self.assertIn('chose not to share it', json.dumps(sent))
        s, w3, sent = self.ask(no + [{'role': 'assistant', 'content': 'OK.'},  # attached again: asked again
                                     {'role': 'user', 'content': [other, {'type': 'text', 'text': 'this one'}]}])
        self.assertEqual((sent, "IO can't redact" in w3), (None, True))

    def test_06_direct_read_of_attachment_withheld(self):
        msgs = [{'role': 'user', 'content': 'look at the file'},
                {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 't1', 'name': 'Read',
                                                   'input': {'file_path': '/home/x/.config/Claude-3p/s/uploads/a.csv'}}]},
                {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't1',
                                              'content': 'Beneficiary,Mobile\nZubin Taraporewala,9811122233'}]}]
        s, text, sent = self.ask(msgs, stream=False)
        self.assertEqual(self.leaked(sent, ['Zubin', 'Taraporewala', '9811122233']), [])
        self.assertIn('io_open', json.dumps(sent))
        # A PDF attached in the chat: Desktop's Read returns it as a document block. The same rule as a picture:
        # the warning first, then sent as it is; the yes holds for the same bytes in another chat (another path).
        doc = {'type': 'document', 'source': {'type': 'base64', 'media_type': 'application/pdf', 'data': 'JVBERi0xLjQK'}}
        def pdf_chat(session):
            return [{'role': 'user', 'content': 'summarise the report'},
                    {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 't2', 'name': 'Read', 'input': {
                        'file_path': f'/home/x/.config/Claude-3p/{session}/uploads/report.pdf'}}]},
                    {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't2',
                                                  'content': [{'type': 'text', 'text': 'PDF file read'}, dict(doc)]}]}]
        s, warning, sent = self.ask(pdf_chat('chat1'), stream=False)
        self.assertIsNone(sent)
        self.assertIn('report.pdf', warning)
        s, text, sent = self.ask(pdf_chat('chat1') + [{'role': 'assistant', 'content': warning},
                                                      {'role': 'user', 'content': 'yes'}], stream=False)
        self.assertIn('JVBERi0xLjQK', json.dumps(sent))
        s, text, sent = self.ask(pdf_chat('chat2'), stream=False)  # another chat, same file: not asked again
        self.assertIn('JVBERi0xLjQK', json.dumps(sent))

    def test_07_dataset_needs_consent(self):
        s, _, d = self.req('POST', '/io/datasets', key=self.key, raw=b'Name,Phone\nRavi Desai,9000000001\n',
                           headers={'X-IO-Filename': 'x.csv'})
        st = json.loads(d)
        self.assertFalse(st['approved'])
        self.assertRegex(st['review_link'], r'^LINK_\d{3}$')
        s, _, d = self.req('POST', f"/io/datasets/{st['dataset']}/query", {'sql': 'SELECT * FROM csv'}, self.key)
        self.assertEqual(s, 403)
        self.assertNotIn(b'Ravi', d)
        s, _, _ = self.req('GET', st['_url'].split(str(self.port), 1)[1].replace('t=', 't=wrong'))
        self.assertEqual(s, 403)

    def test_08_approved_dataset_is_coded_for_the_model(self):
        ds = self.upload_and_approve()
        s, _, d = self.req('GET', f'/io/datasets/{ds}', key=self.key)
        everything = PRIVATE['names'] + PRIVATE['phones'] + PRIVATE['ids'] + PRIVATE['villages']
        self.assertEqual(self.leaked(json.loads(d), everything), [])
        # Queries run on the coded copy: computing on a hidden column can't reveal it.
        for sql in ['SELECT "Head of household", "Phone", "Village" FROM households',
                    'SELECT substr("Head of household", 1, 4) AS a, length("Phone") AS b, upper("Village") AS c FROM households',
                    'SELECT string_agg("Field notes", \' \') AS notes FROM households']:
            s, _, d = self.req('POST', f'/io/datasets/{ds}/query', {'sql': sql}, self.key)
            self.assertEqual(s, 200, d)
            self.assertEqual(self.leaked(json.loads(d), everything + ['Kusum Thorat', '9822014477']), [], sql)
        # Aggregates on visible columns are real and correct.
        s, _, d = self.req('POST', f'/io/datasets/{ds}/query',
                           {'sql': 'SELECT count(*) AS n, round(avg("Vulnerability score"), 2) AS s FROM households'}, self.key)
        self.assertEqual(json.loads(d)['rows'][0][0], 40)
        # Writes and file access are refused.
        for sql in ["COPY households TO '/tmp/x.csv'", "SELECT * FROM read_csv('/etc/passwd')", 'DROP TABLE households']:
            s, _, d = self.req('POST', f'/io/datasets/{ds}/query', {'sql': sql}, self.key)
            self.assertEqual(s, 400, sql)

    def test_09_codes_from_the_dataset_restore_for_the_person(self):
        ds = self.upload_and_approve()
        s, _, d = self.req('POST', f'/io/datasets/{ds}/query',
                           {'sql': 'SELECT "Head of household" FROM households LIMIT 1'}, self.key)
        code = json.loads(d)['rows'][0][0]
        self.assertRegex(code, r'^NAME_\d{3}$')
        s, text, sent = self.ask([{'role': 'user', 'content': f'Tell me about {code}'}])
        self.assertIn(PRIVATE['names'][0], text)
        self.assertNotIn(PRIVATE['names'][0], json.dumps(sent))

    def test_10_mini_publish_restore_and_lockdown(self):
        ds = self.upload_and_approve()
        s, _, d = self.req('POST', f'/io/datasets/{ds}/query',
                           {'sql': 'SELECT "Head of household" FROM households LIMIT 1'}, self.key)
        code = json.loads(d)['rows'][0][0]
        page = f'<html><body><h1>{code}</h1><script>fetch("./data/{ds}.json")</script></body></html>'
        s, _, d = self.req('POST', '/io/minis', {'title': 'Test Mini', 'html': page, 'datasets': [ds]}, self.key)
        res = json.loads(d)
        self.assertRegex(res['link'], r'^LINK_\d{3}$')
        path = res['_url'].split(str(self.port), 1)[1]
        s, h, body = self.req('GET', path)
        self.assertIn(PRIVATE['names'][0].encode(), body)
        self.assertIn("default-src 'none'", h.get('Content-Security-Policy', ''))
        cookie = h['Set-Cookie'].split(';')[0]
        base = path.split('?')[0]
        s, _, d = self.req('GET', f'{base}data/{ds}.json', headers={'Cookie': cookie})
        self.assertEqual(s, 200)
        self.assertIn(PRIVATE['phones'][0], d.decode())
        s, _, _ = self.req('GET', f'{base}data/{ds}.json')
        self.assertNotEqual(s, 200)
        # A new version keeps the link.
        s, _, d = self.req('POST', '/io/minis', {'title': 'Test Mini', 'html': page + '<p>v2</p>', 'datasets': [ds]}, self.key)
        self.assertEqual(json.loads(d)['_url'], res['_url'])
        self.assertEqual(json.loads(d)['version'], 2)
        # The secret link itself is coded if it ever heads to the model.
        s, text, sent = self.ask([{'role': 'user', 'content': 'open ' + res['_url']}])
        self.assertNotIn(res['_url'].split('t=')[1], json.dumps(sent))

    def test_11_export_has_real_values_model_gets_only_a_code(self):
        ds = self.upload_and_approve()
        s, _, d = self.req('POST', '/io/exports', {'dataset': ds, 'title': 'Top households',
                                                   'sql': 'SELECT "Head of household", "Phone" FROM households'}, self.key)
        res = json.loads(d)
        self.assertRegex(res['link'], r'^LINK_\d{3}$')
        s, _, data = self.req('GET', res['_url'].split(str(self.port), 1)[1])
        self.assertEqual(s, 200)
        f = self.tmp / 'export.xlsx'
        f.write_bytes(data)
        from openpyxl import load_workbook
        cells = {str(c.value) for row in load_workbook(f).active.iter_rows() for c in row}
        self.assertIn(PRIVATE['names'][0], cells)
        token = res['_url'].split('/x/alice/')[1].split('/')[0]
        s, _, _ = self.req('GET', f'/x/alice/{token}/..%2F..%2Fvault%2Fsession.json')
        self.assertEqual(s, 404)

    def test_14_hidden_numbers_are_synthetic_for_the_model_real_for_the_person(self):
        import openpyxl
        wb = openpyxl.load_workbook(FIXTURE)
        wb['Households']['A1'] = 'Income-private copy'  # a different file, so a new dataset and a new review
        f = self.tmp / 'income_private.xlsx'
        wb.save(f)
        s, _, d = self.req('POST', '/io/datasets', key=self.key, raw=f.read_bytes(), headers={'X-IO-Filename': 'ip.xlsx'})
        st = json.loads(d)
        url = st['_url'].split(str(self.port), 1)[1]
        s, _, page = self.req('GET', url)
        boxes = re.findall(r"name='hide' value='([^']+)' checked", page.decode()) + ['Monthly income (Rs)']
        form = '&'.join(['action=approve'] + ['hide=' + urllib.request.quote(b) for b in boxes])
        self.req('POST', url, raw=form.encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = st['dataset']
        s, _, d = self.req('GET', f'/io/datasets/{ds}', key=self.key)
        cols = {c['name']: c for c in json.loads(d)['sheets'][0]['columns']}
        self.assertTrue(cols['Monthly income (Rs)']['synthetic'])
        sql = 'SELECT "Village", avg(TRY_CAST("Monthly income (Rs)" AS DOUBLE)) AS a FROM households GROUP BY 1 ORDER BY 1'
        s, _, d = self.req('POST', f'/io/datasets/{ds}/query', {'sql': 'SELECT "Monthly income (Rs)" FROM households'}, self.key)
        model_incomes = {str(r[0]) for r in json.loads(d)['rows']}
        real = {str(v) for v in PRIVATE['incomes']}
        self.assertEqual(model_incomes & real, set())  # not one real income reaches the model
        # The same SQL, run for the person (export), gives the real averages.
        s, _, d = self.req('POST', '/io/exports', {'dataset': ds, 'title': 'avg', 'sql': sql}, self.key)
        s, _, data = self.req('GET', json.loads(d)['_url'].split(str(self.port), 1)[1])
        (self.tmp / 'avg.xlsx').write_bytes(data)
        from openpyxl import load_workbook
        rows = list(load_workbook(self.tmp / 'avg.xlsx').active.iter_rows(values_only=True))[1:]
        ws = load_workbook(FIXTURE)['Households']
        truth = {}
        for r, inc in zip(ws.iter_rows(min_row=4, values_only=True), PRIVATE['incomes']):
            if not isinstance(r[6], str):  # TRY_CAST skips "Rs 4,210" text cells, as SQL would
                truth.setdefault(r[3], []).append(inc)
        self.assertEqual({v: round(a) for v, a in rows}, {v: round(sum(x) / len(x)) for v, x in truth.items()})

    def test_12_budget(self):
        key = (self.tmp / 'broke.key').read_text()
        s, _, d = self.req('POST', '/v1/messages', {'model': 'anthropic/claude-sonnet-5.5', 'max_tokens': 5,
                                                    'messages': [{'role': 'user', 'content': 'hi'}]}, key)
        self.assertEqual(s, 402)
        self.assertEqual(json.loads(d)['error']['type'], 'billing_error')

    def test_13_mcp_hides_secret_links_from_the_model(self):
        env = {**self.env, 'IO_URL': f'http://127.0.0.1:{self.port}', 'IO_KEY_FILE': str(self.tmp / 'alice.key'),
               'IO_CONSENT_WAIT_SEC': '0', 'PATH': '/nonexistent'}  # no browser to open
        f = self.tmp / 'new.csv'
        f.write_text('Name,Phone\nFarida Contractor,9333344444\n')
        msgs = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}},
                {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'io_open', 'arguments': {'path': str(f)}}}]
        out = subprocess.run([PY, '-I', str(ROOT / 'mcp' / 'io_mcp.py')], input='\n'.join(map(json.dumps, msgs)) + '\n',
                             env=env, capture_output=True, text=True, timeout=60).stdout
        res = json.loads(out.splitlines()[1])['result']['content'][0]['text']
        self.assertIn('LINK_', res)
        self.assertNotIn('t=', res)
        self.assertNotIn('Farida', res)

    def test_16_event_config_hosted_mcp_and_drop_page(self):
        cfg_file = self.tmp / 'bob.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'bob', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        cfg = json.loads(cfg_file.read_text())
        self.assertEqual(cfg['inferenceProvider'], 'gateway')
        self.assertTrue(all('/claude-' in m for m in cfg['inferenceModels']))
        key, mcp_url = cfg['inferenceGatewayApiKey'], cfg['managedMcpServers'][0]['url']
        mcp_path = mcp_url.split(str(self.port), 1)[1]
        self.assertEqual(self.req('POST', '/mcp/wrong-secret', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})[0], 401)
        rpc = lambda i, m, p=None: json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': i, 'method': m,
                                                                           'params': p or {}})[2])
        self.assertEqual(rpc(1, 'initialize')['result']['serverInfo']['name'], 'io')
        self.assertEqual(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'method': 'notifications/initialized'})[0], 202)
        names = {t['name'] for t in rpc(2, 'tools/list')['result']['tools']}
        self.assertEqual(names, {'io_add_file', 'io_files', 'io_read', 'io_execute', 'io_publish', 'io_export'})
        tool = lambda i, n, a=None: json.loads(rpc(i, 'tools/call', {'name': n, 'arguments': a or {}})['result']['content'][0]['text'])
        add = tool(3, 'io_add_file')
        self.assertTrue(add['link'].startswith('LINK_'))
        self.assertNotIn('t=', json.dumps(add))
        # the person, in their browser: the real drop link (from the vault), a file, then the review page
        drop = next(p for p in (self.tmp / 'data' / 'bob' / 'workspace').glob('drop.json'))
        t = json.loads(drop.read_text())['token']
        self.assertEqual(self.req('GET', '/drop/bob?t=nope')[0], 403)
        st, _, page = self.req('GET', f'/drop/bob?t={t}')
        self.assertEqual(st, 200)
        self.assertIn(b'Drop files or a folder here', page)
        self.assertIn(b'webkitdirectory', page)  # a whole folder; only its spreadsheets are added
        csv = 'Name,Village,Score\nFarida Contractor,Kasewadi,7\nRavi Shinde,Bhor,9\n'.encode()
        st, _, out = self.req('POST', f'/drop/bob?t={t}', raw=csv, headers={'X-IO-Filename': 'scores.csv'})
        nxt = json.loads(out)['next']
        files = tool(4, 'io_files')['datasets']
        self.assertEqual((files[0]['file'], files[0]['approved']), ('scores.csv', False))
        st, _, _ = self.req('POST', nxt, raw=b'action=approve&hide=Name&hide=Village',
                            headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool(5, 'io_files')['datasets'][0]['dataset']
        table = tool(6, 'io_read', {'dataset': ds})['sheets'][0]['table']
        rows = tool(7, 'io_execute', {'dataset': ds, 'sql': f'SELECT * FROM "{table}" ORDER BY "Score"'})
        text = json.dumps(rows)
        self.assertNotIn('Farida', text)
        self.assertNotIn('Kasewadi', text)
        self.assertIn('NAME_', text)
        # the inference side accepts the same person's key
        self.assertEqual(self.req('GET', '/v1/models', key=key)[0], 200)

    def test_18_dashboards_and_exports_get_every_row(self):
        """The model sees at most 200 rows per query; a dashboard's data file and an Excel export are the person's,
        and were cut at 200 too (a 320-row attendance sheet drew wrong averages, 2026-12-01)."""
        cfg_file = self.tmp / 'dana.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'dana', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        ws = self.tmp / 'data' / 'dana' / 'workspace'
        t = json.loads((ws / 'drop.json').read_text())['token']
        csv = 'Name,Score\n' + ''.join(f'Person {i:03d},{i}\n' for i in range(250))
        nxt = json.loads(self.req('POST', f'/drop/dana?t={t}', raw=csv.encode(), headers={'X-IO-Filename': 's.csv'})[2])['next']
        self.req('POST', nxt, raw=b'action=approve&hide=Name', headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        table = tool('io_read', {'dataset': ds})['sheets'][0]['table']
        self.assertTrue(tool('io_execute', {'dataset': ds, 'sql': f'SELECT * FROM "{table}"'})['truncated'])
        tool('io_publish', {'title': 'All', 'html': '<p>x</p>', 'datasets': [ds]})
        slug = next((ws / 'minis').iterdir())
        mt = json.loads((slug / 'mini.json').read_text())['token']
        st, _, body = self.req('GET', f'/m/dana/{slug.name}/data/{ds}.json?t={mt}')
        self.assertEqual((st, len(json.loads(body)[table]['rows'])), (200, 250))
        tool('io_export', {'dataset': ds, 'sql': f'SELECT * FROM "{table}"', 'title': 'All'})
        from openpyxl import load_workbook
        xlsx = next((ws / 'exports').glob('*/*.xlsx'))
        self.assertEqual(load_workbook(xlsx).active.max_row, 251)  # heading + 250
        st, headers, _ = self.req('GET', f'/x/dana/{xlsx.parent.name}/{xlsx.name}')
        self.assertEqual((st, headers.get('Cache-Control')), (200, 'no-store, private'))  # no shared cache keeps it

    def test_19_review_page_preview_shows_what_leaves_and_saves_nothing(self):
        """The review page is the file as a grid; Preview codes it exactly as the model would get it, for columns not
        chosen yet, without saving a choice or a code."""
        cfg_file = self.tmp / 'erin.json'  # a person of their own: alice approved this file in test 08
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'erin', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        ws = self.tmp / 'data' / 'erin' / 'workspace'
        t = json.loads((ws / 'drop.json').read_text())['token']
        url = json.loads(self.req('POST', f'/drop/erin?t={t}', raw=FIXTURE.read_bytes(),
                                  headers={'X-IO-Filename': 'household_survey.xlsx'})[2])['next']
        s, _, page = self.req('GET', url)
        self.assertEqual(s, 200)
        hide = self.suggested(page)
        self.assertIn('Head of household', hide)
        before = {p: p.read_bytes() for p in ws.rglob('*.json')}
        s, _, d = self.req('POST', url, raw=json.dumps({'action': 'preview', 'hide': hide + ['not a column']}).encode(),
                           headers={'Content-Type': 'application/json'})
        self.assertEqual(s, 200, d)
        sheets = json.loads(d)['sheets']
        self.assertEqual(self.leaked(sheets, PRIVATE['names'] + PRIVATE['phones'] + PRIVATE['ids']), [])
        rows = sheets['Households']['rows']
        self.assertTrue(any(re.fullmatch(r'NAME_\d{3}', str(v)) for r in rows for v in r))
        self.assertTrue(all(sheets['Households']['changed'][i] for i in range(len(rows))))  # every row has a coded cell
        # Showing a column again shows it as it is.
        s, _, d = self.req('POST', url, raw=json.dumps({'action': 'preview', 'hide': []}).encode(),
                           headers={'Content-Type': 'application/json'})
        self.assertIn(PRIVATE['names'][0], d.decode())
        self.assertEqual(before, {p: p.read_bytes() for p in ws.rglob('*.json')})  # no choice and no code was saved
        self.assertFalse(tool('io_files')['datasets'][0]['approved'])

    def test_20_a_file_laid_out_like_one_reviewed_before_starts_with_those_choices(self):
        """Next month's sheet (same columns, new rows) comes up with what the person chose last time, not our
        suggestions: io remembered choices by a sheet's column names too. The same bytes again are the same file."""
        cfg_file = self.tmp / 'finn.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'finn', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'io_add_file', 'arguments': {}}})
        t = json.loads((self.tmp / 'data' / 'finn' / 'workspace' / 'drop.json').read_text())['token']
        drop = lambda body: json.loads(self.req('POST', f'/drop/finn?t={t}', raw=body.encode(),
                                                headers={'X-IO-Filename': 'm.csv'})[2])['next']
        april = 'Name,Phone,Score\nAsha Rao,9811122233,4\nRavi Kumar,9822233344,7\nMeena Iyer,9833344455,5\n'
        url = drop(april)
        self.assertIn('Phone', self.suggested(self.req('GET', url)[2]))  # our suggestion: hide the phone numbers
        self.req('POST', url, raw=b'action=approve&hide=Name', headers={'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(drop(april), url)  # the same file again: same id, same link
        may = 'Score,Phone,Name\n6,9844455566,Kiran Das\n3,9855566677,Lata Bose\n9,9866677788,Om Prakash\n'
        url2 = drop(may)
        self.assertNotEqual(url2, url)
        page = self.req('GET', url2)[2]
        self.assertEqual(self.suggested(page), ['Name'])  # their choice, not ours
        self.assertIn('you hid it last time', page.decode())
        other = 'Name,Phone\nZia Khan,9877788899\nUma Devi,9888899900\nRaj Sen,9899900011\n'
        self.assertIn('Phone', self.suggested(self.req('GET', drop(other))[2]))  # a different layout: our suggestions

    def test_21_queries_reuse_the_coded_copy_until_a_choice_changes(self):
        """Each io_execute used to re-read and re-code the workbook (3 s each on 5,000 rows). The coded copy is now
        kept, and must never outlive a change of what is hidden."""
        cfg_file = self.tmp / 'gita.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'gita', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'gita' / 'workspace' / 'drop.json').read_text())['token']
        csv = 'Name,Town,Score\nAsha Rao,Bhorgaon,4\nRavi Kumar,Velhewadi,7\nMeena Iyer,Shirwalpur,5\n'
        url = json.loads(self.req('POST', f'/drop/gita?t={t}', raw=csv.encode(), headers={'X-IO-Filename': 'g.csv'})[2])['next']
        form = {'Content-Type': 'application/x-www-form-urlencoded'}
        self.req('POST', url, raw=b'action=approve&hide=Name', headers=form)
        ds = tool('io_files')['datasets'][0]['dataset']
        table = tool('io_read', {'dataset': ds})['sheets'][0]['table']
        ask = lambda: json.dumps(tool('io_execute', {'dataset': ds, 'sql': f'SELECT Name, Town FROM "{table}" ORDER BY Score'}))
        first, again = ask(), ask()
        self.assertEqual(first, again)
        self.assertNotIn('Asha', first)
        self.assertIn('Bhorgaon', first)
        self.req('POST', url, raw=b'action=approve&hide=Town', headers=form)  # the person changes their mind
        after = ask()
        self.assertIn('Asha', after)
        self.assertNotIn('Bhorgaon', after)

    def test_22_cells_are_cited_by_their_real_spreadsheet_address(self):
        """A title row and blank rows above a table: io's reader drops them, so the table's row 1 is the sheet's row 5.
        Claude cited E8 for a cell that was E15 (benchmark dev-xlsx-headers-001). Tables carry _row, and io_read
        gives each column's letter."""
        from openpyxl import Workbook
        wb = Workbook(); ws_ = wb.active; ws_.title = 'Report'
        ws_['B1'] = 'Table 1. Visits by block'
        for j, h in enumerate(['Block', 'Visits', 'Done'], start=2):
            ws_.cell(row=4, column=j, value=h)
        for i, (b, v, d) in enumerate([('Tekari', 10, 8), ('Atri', 12, 11)], start=5):
            ws_.cell(row=i, column=2, value=b); ws_.cell(row=i, column=3, value=v); ws_.cell(row=i, column=4, value=d)
        f = self.tmp / 'cells.xlsx'; wb.save(f)
        cfg_file = self.tmp / 'hari.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'hari', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'hari' / 'workspace' / 'drop.json').read_text())['token']
        url = json.loads(self.req('POST', f'/drop/hari?t={t}', raw=f.read_bytes(), headers={'X-IO-Filename': 'cells.xlsx'})[2])['next']
        self.req('POST', url, raw=b'action=approve', headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        sheet = tool('io_read', {'dataset': ds})['sheets'][0]
        self.assertEqual({c['name']: c['excel_column'] for c in sheet['columns']}, {'Block': 'B', 'Visits': 'C', 'Done': 'D'})
        cols = {c['name']: c for c in sheet['columns']}  # what a page needs, without a query per column
        self.assertEqual(sorted(cols['Block']['values']), [['Atri', 1], ['Tekari', 1]])
        self.assertEqual((cols['Visits']['min'], cols['Visits']['max'], cols['Visits']['distinct']), (10, 12, 2))
        rows = tool('io_execute', {'dataset': ds, 'sql': f'SELECT _row, Done FROM "{sheet["table"]}" ORDER BY _row'})['rows']
        self.assertEqual(rows, [[5, 8], [6, 11]])  # Atri's Done is D6, as in Excel


    def test_23_csv_from_windows_excel_opens_and_a_bad_file_says_why(self):
        """Excel on Windows saves CSV as Windows-1252, not UTF-8 ("Müller" has the byte 0xFC). Such files failed the
        privacy check with nothing but "Checking the file failed" (owner's field data, 2026-12-01)."""
        cfg_file = self.tmp / 'ivan.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'ivan', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'ivan' / 'workspace' / 'drop.json').read_text())['token']
        drop = lambda raw, name: self.req('POST', f'/drop/ivan?t={t}', raw=raw, headers={'X-IO-Filename': name})
        csv = 'Plot,Species,Collector,DBH\nP1,Ficus benghalensis,Jürgen Müller,30.2\nP2,Syzygium cumini,Jürgen Müller,12.5\n'
        st, _, out = drop(csv.encode('cp1252'), 'regen.csv')
        self.assertEqual(st, 200)
        url = json.loads(out)['next']
        st, _, page = self.req('GET', url)
        self.assertEqual(st, 200)
        self.assertIn('Ficus benghalensis', page.decode())  # read right, not mangled
        self.req('POST', url, raw=b'action=approve&hide=Collector', headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        table = tool('io_read', {'dataset': ds})['sheets'][0]['table']
        rows = tool('io_execute', {'dataset': ds, 'sql': f'SELECT Species, Collector FROM "{table}" ORDER BY Plot'})['rows']
        self.assertEqual(rows[0][0], 'Ficus benghalensis')
        self.assertNotIn('Müller', json.dumps(rows, ensure_ascii=False))  # the hidden column is still coded
        # a file that isn't a table says so at once, and isn't kept for Claude to find
        st, _, out = drop(b'PK\x03\x04 not really a workbook', 'broken.xlsx')
        self.assertEqual((st, json.loads(out)['error']), (422, "IO couldn't read it as a table"))
        self.assertEqual(len(tool('io_files')['datasets']), 1)
        self.assertEqual(drop(b'x', 'old.xls')[0], 415)
        # after a review, the next file added in the same go opens (the queue lives in the browser tab)
        self.assertIn(b'ioQueue', self.req('POST', url, raw=b'action=cancel',
                                           headers={'Content-Type': 'application/x-www-form-urlencoded'})[2])

    def test_24_count_tokens_is_local_and_never_poisons_vault(self):
        """count_tokens must be answered locally in <50ms without calling upstream, running NER, or mutating the vault."""
        SENT.clear()
        payload = {'model': 'anthropic/claude-sonnet-5.5',
                   'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': '{"table": "vles", "name": "Ravi Kumar"}' * 200}]}]}
        t0 = time.monotonic()
        s, _, d = self.req('POST', '/v1/messages/count_tokens', payload, self.key)
        dt_ms = (time.monotonic() - t0) * 1000
        self.assertEqual(s, 200)
        self.assertGreater(json.loads(d)['input_tokens'], 100)
        self.assertEqual(SENT, [])  # never forwarded upstream
        self.assertLess(dt_ms, 500)
        vault_path = self.tmp / 'data' / 'alice' / 'workspace' / 'vault' / 'session.json'
        if vault_path.exists():
            self.assertNotIn('vles', vault_path.read_text().lower())

    def test_25_multisheet_compact_io_read_catalog_sql_and_question_integrity(self):
        """Multi-sheet workbooks return a compact catalog from io_read (and full profiles via tables=[...]),
        information_schema.tables never masks table names, and user questions aren't corrupted by fuzzy org names."""
        from openpyxl import Workbook
        wb = Workbook()
        ws0 = wb.active; ws0.title = '_lists'
        ws0.append(['districts', 'loginMethod', 'flag'])
        ws0.append(['Theni', 'Mobile', 'Yes'])
        ws0.append(['Madurai', 'Email', 'No'])
        ws1 = wb.create_sheet('Affiliated Organisations')
        ws1.append(['Organisation name *', 'Other organisation type', 'State *'])
        ws1.append(['Dvara - Affiliated organisation', 'Innovator', 'Andhra Pradesh'])
        ws1.append(['Samagra Partners', 'NGO', 'Andhra Pradesh'])
        ws1.append(['Navjeevan Trust', 'NGO', 'Odisha'])
        ws2 = wb.create_sheet('VLEs')
        ws2.append(['Full name *', 'State *', 'Registered by'])
        ws2.append(['Asha Patil', 'Odisha', 'Self'])
        ws2.append(['Ravi Shah', 'Andhra Pradesh', 'Self'])
        ws3 = wb.create_sheet('Innovators')
        ws3.append(['Full name *', 'State *'])
        ws3.append(['Meena Rao', 'Maharashtra'])
        f = self.tmp / 'multi.xlsx'; wb.save(f)
        cfg_file = self.tmp / 'jaya.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'jaya', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        cfg = json.loads(cfg_file.read_text())
        key = cfg['inferenceGatewayApiKey']
        mcp_path = cfg['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'jaya' / 'workspace' / 'drop.json').read_text())['token']
        url = json.loads(self.req('POST', f'/drop/jaya?t={t}', raw=f.read_bytes(),
                                  headers={'X-IO-Filename': 'multi.xlsx'})[2])['next']
        hide_cols = ['districts', 'loginMethod', 'flag', 'Organisation name *', 'Other organisation type',
                     'Full name *', 'Registered by']
        form = '&'.join(['action=approve'] + ['hide=' + urllib.request.quote(c) for c in hide_cols])
        self.req('POST', url, raw=form.encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        # Compact catalog for 4+ sheets: no sample_rows, summary_only=True
        cat = tool('io_read', {'dataset': ds})
        self.assertTrue(cat.get('summary_only'))
        self.assertEqual(len(cat['sheets']), 4)
        self.assertNotIn('sample_rows', cat['sheets'][0])
        # Specific table detail returns full profiles + sample_rows
        det = tool('io_read', {'dataset': ds, 'tables': ['affiliated_organisations']})
        self.assertFalse(det.get('summary_only'))
        self.assertEqual(len(det['sheets']), 1)
        self.assertIn('sample_rows', det['sheets'][0])
        # information_schema.tables never turns vles or innovators into codes
        tbls = tool('io_execute', {'dataset': ds, 'sql': 'SELECT table_name FROM information_schema.tables ORDER BY 1'})
        names = [r[0] for r in tbls['rows']]
        self.assertEqual(names, ['affiliated_organisations', 'innovators', 'lists', 'vles'])
        # User question is NOT corrupted by fuzzy matching 'Dvara - Affiliated organisation'
        SENT.clear()
        s, _, _ = self.req('POST', '/v1/messages', {'model': 'anthropic/claude-sonnet-5.5', 'max_tokens': 50,
            'stream': False, 'messages': [{'role': 'user', 'content': 'which area has the most number of affiliated organisations'}]}, key)
        self.assertEqual(s, 200)
        self.assertIn('which area has the most number of affiliated organisations', json.dumps(SENT[-1]['body']))

    def test_26_schema_aware_errors_loop_breaker_and_mcp_logging(self):
        """Querying a privacy code as a table name returns a self-healing error with valid table names;
        3 repeated identical errors trigger LOOP DETECTED; gateway.jsonl logs tool, duration_ms and is_error."""
        cfg_file = self.tmp / 'kiran.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'kiran', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'kiran' / 'workspace' / 'drop.json').read_text())['token']
        url = json.loads(self.req('POST', f'/drop/kiran?t={t}', raw=b'Name,Score\nAsha Rao,7\n',
                                  headers={'X-IO-Filename': 'scores.csv'})[2])['next']
        self.req('POST', url, raw=b'action=approve&hide=Name', headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        e1 = tool('io_execute', {'dataset': ds, 'sql': 'SELECT * FROM NAME_999'})['error']
        self.assertIn('privacy code, not a table name', e1)
        self.assertIn('Available tables: csv', e1)
        self.assertNotIn('LOOP DETECTED', e1)
        e2 = tool('io_execute', {'dataset': ds, 'sql': 'SELECT * FROM NAME_999'})['error']
        self.assertNotIn('LOOP DETECTED', e2)
        e3 = tool('io_execute', {'dataset': ds, 'sql': 'SELECT * FROM NAME_999'})['error']
        self.assertIn('LOOP DETECTED', e3)
        # Valid query resets the loop counter
        ok = tool('io_execute', {'dataset': ds, 'sql': 'SELECT count(*) FROM csv'})
        self.assertEqual(ok['rows'], [[1]])
        e4 = tool('io_execute', {'dataset': ds, 'sql': 'SELECT * FROM NAME_999'})['error']
        self.assertNotIn('LOOP DETECTED', e4)
        # Check gateway.jsonl recorded tool, duration_ms, is_error
        logs = [json.loads(l) for l in (self.tmp / 'data' / 'kiran' / 'gateway.jsonl').read_text().splitlines() if l.strip()]
        mcp_exec = [l for l in logs if l.get('tool') == 'io_execute']
        self.assertGreaterEqual(len(mcp_exec), 4)
        self.assertTrue(all(isinstance(l.get('duration_ms'), int) for l in mcp_exec))
        self.assertTrue(any(l.get('is_error') is True and l.get('error_kind') == 'CatalogException' for l in mcp_exec))

    def test_27_phone_and_numbered_org_columns_stay_codes_not_synthetic(self):
        """Hidden phone numbers and numbered organisation names ('Sahyadri Collective 02') must become pseudonym codes
        (PHONE_*, PLACE_*), never synthetic numbers that leak text prefixes or fabricate phone numbers."""
        cfg_file = self.tmp / 'lata.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'lata', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'lata' / 'workspace' / 'drop.json').read_text())['token']
        csv = ('Organisation name *,Mobile number *,Monthly amount\n'
               'Sahyadri Collective 01,9811110001,"Rs 4,210"\n'
               'Sahyadri Collective 02,9811110002,"Rs 8,500"\n'
               'Sahyadri Collective 03,9811110003,"Rs 6,300"\n')
        url = json.loads(self.req('POST', f'/drop/lata?t={t}', raw=csv.encode(),
                                  headers={'X-IO-Filename': 'orgs.csv'})[2])['next']
        form = '&'.join(['action=approve'] + ['hide=' + urllib.request.quote(c)
                        for c in ('Organisation name *', 'Mobile number *', 'Monthly amount')])
        self.req('POST', url, raw=form.encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        desc = tool('io_read', {'dataset': ds})
        cols = {c['name']: c for c in desc['sheets'][0]['columns']}
        self.assertTrue(cols['Organisation name *']['coded'] and not cols['Organisation name *']['synthetic'])
        self.assertTrue(cols['Mobile number *']['coded'] and not cols['Mobile number *']['synthetic'])
        self.assertTrue(cols['Monthly amount']['synthetic'])
        rows = tool('io_execute', {'dataset': ds, 'sql': 'SELECT "Organisation name *", "Mobile number *" FROM csv'})['rows']
        self.assertNotIn('Sahyadri', json.dumps(rows))
        self.assertTrue(all(str(r[0]).startswith('PLACE_') and str(r[1]).startswith('PHONE_') for r in rows))

    def test_28_doubtful_pii_asks_user_before_sending_and_honors_yes_or_no(self):
        """Non-exact / doubtful matches (typos like 'yearwada' or partial surnames like 'Deshmukh') pause and ask the
        person yes/no rather than silently rewriting chat. 'yes' hides them with codes and answers; 'no' sends as-is."""
        cfg_file = self.tmp / 'maya.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'maya', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        cfg = json.loads(cfg_file.read_text())
        key = cfg['inferenceGatewayApiKey']
        mcp_path = cfg['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'io_add_file', 'arguments': {}}})
        t = json.loads((self.tmp / 'data' / 'maya' / 'workspace' / 'drop.json').read_text())['token']
        csv = 'Name,Village,Score\nMeera Deshmukh,Yerawada,9\nJohn Ill,Aundh,5\n'
        url = json.loads(self.req('POST', f'/drop/maya?t={t}', raw=csv.encode(), headers={'X-IO-Filename': 'p.csv'})[2])['next']
        self.req('POST', url, raw=b'action=approve&hide=Name&hide=Village', headers={'Content-Type': 'application/x-www-form-urlencoded'})

        def ask_maya(msgs):
            SENT.clear()
            s, _, d = self.req('POST', '/v1/messages', {'model': 'anthropic/claude-sonnet-5.5', 'max_tokens': 50,
                                                        'stream': False, 'messages': msgs}, key)
            txt = json.loads(d)['content'][0]['text'] if s == 200 else d.decode()
            return s, txt, (SENT[-1]['body'] if SENT else None)

        # 1. Substring trap ('dill' vs 'John Ill') must NOT trigger any warning and goes straight through
        s, txt, sent = ask_maya([{'role': 'user', 'content': 'check dill harvest scores'}])
        self.assertEqual(s, 200)
        self.assertIsNotNone(sent)
        self.assertIn('dill', json.dumps(sent))

        # 2. Typo 'yearwada' + partial surname 'Deshmukh' pause for human confirmation (upstream NOT called)
        q1 = [{'role': 'user', 'content': 'show scores for Deshmukh in yearwada'}]
        s, warn, sent = ask_maya(q1)
        self.assertEqual((s, sent), (200, None))
        self.assertIn('Quick privacy check before I send this:', warn)
        self.assertIn('Deshmukh', warn)
        self.assertIn('yearwada', warn)

        # 3. User replies 'yes': confirmation exchange is stripped, codes replace 'Deshmukh' and 'yearwada', upstream sees codes only
        s, ans, sent = ask_maya(q1 + [{'role': 'assistant', 'content': warn}, {'role': 'user', 'content': 'yes'}])
        self.assertEqual(s, 200)
        self.assertIsNotNone(sent)
        sent_str = json.dumps(sent)
        self.assertNotIn('Deshmukh', sent_str)
        self.assertNotIn('yearwada', sent_str)
        self.assertNotIn('Quick privacy check', sent_str)
        self.assertIn('NAME_', sent_str)
        self.assertIn('PLACE_', sent_str)
        # Real values restored on screen for the user
        self.assertIn('Meera Deshmukh', ans)
        self.assertIn('Yerawada', ans)

        # 4. Another partial word ('Meera') where user replies 'no': sent as written and remembered
        q2 = [{'role': 'user', 'content': 'what about Meera?'}]
        s, warn2, sent = ask_maya(q2)
        self.assertIsNone(sent)
        self.assertIn('Meera', warn2)
        s, ans2, sent = ask_maya(q2 + [{'role': 'assistant', 'content': warn2}, {'role': 'user', 'content': 'no'}])
        self.assertEqual(s, 200)
        self.assertIn('Meera', json.dumps(sent))
        # Subsequent turn with 'Meera' doesn't re-prompt
        s, ans3, sent = ask_maya([{'role': 'user', 'content': 'compare Meera again'}])
        self.assertIsNotNone(sent)
        self.assertIn('Meera', json.dumps(sent))

    def test_29_lat_long_defaults_to_donut_and_supports_synthetic_mode(self):
        """Lat/long columns default to Donut geomasking (0.5-2 km shift) in the review UI, allow switching to
        Synthetic in Preview/Approve, never leak real coordinates to SQL, and export real coordinates for the user."""
        import math
        cfg_file = self.tmp / 'neha.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'neha', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'neha' / 'workspace' / 'drop.json').read_text())['token']
        pts = [(18.5058, 73.9007), (18.5565, 73.8919), (18.5133, 73.9447), (18.5639, 73.9086)]
        csv = 'Name,Latitude,Longitude,Score\n' + ''.join(
            f'Person {i},{la},{lo},{i+1}\n' for i, (la, lo) in enumerate(pts))
        url = json.loads(self.req('POST', f'/drop/neha?t={t}', raw=csv.encode(),
                                  headers={'X-IO-Filename': 'gps.csv'})[2])['next']
        s, _, page = self.req('GET', url)
        self.assertEqual(s, 200)
        pdata = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', page.decode(), re.S).group(1))
        self.assertEqual(pdata['geo'], ['Latitude', 'Longitude'])
        self.assertEqual(pdata['geoModes'], {'Latitude': 'donut', 'Longitude': 'donut'})
        # Preview in default donut mode: every point shifted 0.5-2 km
        s, _, d = self.req('POST', url, raw=json.dumps({'action': 'preview', 'hide': ['Name', 'Latitude', 'Longitude'],
                           'geo_modes': {'Latitude': 'donut', 'Longitude': 'donut'}}).encode(),
                           headers={'Content-Type': 'application/json'})
        self.assertEqual(s, 200)
        sh = json.loads(d)['sheets']['csv']
        self.assertEqual(sh['donut'], ['Latitude', 'Longitude'])
        self.assertEqual(sh['synthetic'], [])
        for row, (la0, lo0) in zip(sh['rows'], pts):
            la1, lo1 = float(row[1]), float(row[2])
            dlat_m = (la1 - la0) * 111_320.0
            dlon_m = (lo1 - lo0) * 111_320.0 * math.cos(math.radians(la0))
            dist_m = math.hypot(dlat_m, dlon_m)
            self.assertGreaterEqual(dist_m, 480.0)
            self.assertLessEqual(dist_m, 2050.0)
        # Preview in synthetic mode
        s, _, d = self.req('POST', url, raw=json.dumps({'action': 'preview', 'hide': ['Name', 'Latitude', 'Longitude'],
                           'geo_modes': {'Latitude': 'synthetic', 'Longitude': 'synthetic'}}).encode(),
                           headers={'Content-Type': 'application/json'})
        sh_syn = json.loads(d)['sheets']['csv']
        self.assertEqual(sh_syn['synthetic'], ['Latitude', 'Longitude'])
        self.assertEqual(sh_syn['donut'], [])
        # Approve with donut mode, verify SQL sees donut-shifted coords and export sees real coords
        form = 'action=approve&hide=Name&hide=Latitude&hide=Longitude&geo_mode=Latitude%3Ddonut&geo_mode=Longitude%3Ddonut'
        self.req('POST', url, raw=form.encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        rows = tool('io_execute', {'dataset': ds, 'sql': 'SELECT Latitude, Longitude FROM csv ORDER BY Score'})['rows']
        self.assertNotEqual([(round(r[0], 4), round(r[1], 4)) for r in rows], pts)
        exp = tool('io_export', {'dataset': ds, 'sql': 'SELECT Latitude, Longitude FROM csv ORDER BY Score', 'title': 'Real GPS'})
        ws = self.tmp / 'data' / 'neha' / 'workspace'
        xlsx = next((ws / 'exports').glob('*/*.xlsx'))
        from openpyxl import load_workbook
        real_rows = [(round(float(r[0]), 4), round(float(r[1]), 4))
                     for r in list(load_workbook(xlsx).active.iter_rows(values_only=True))[1:]]
        self.assertEqual(real_rows, pts)

    def test_30_scoped_vault_three_class_and_drop_collections_edit(self):
        """Scoped vault isolates collections in chat while preserving restore; 3-class tiers appear in UI/describe/meta;
        drop page renders single and stacked multi-file collection cards whose click opens the edit flow."""
        cfg_file = self.tmp / 'rohan.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'rohan', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        cfg = json.loads(cfg_file.read_text())
        key = cfg['inferenceGatewayApiKey']
        mcp_path = cfg['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        ws = self.tmp / 'data' / 'rohan' / 'workspace'
        t = json.loads((ws / 'drop.json').read_text())['token']

        # Collection 1: single file with direct_id (Name), quasi_id (Village), sensitive_measure (Monthly income)
        csv1 = b'Name,Village,Monthly income\nMeera Deshmukh,Alibag,42000\nSuresh Kulkarni,Ratnagiri,39000\n'
        u1 = json.loads(self.req('POST', f'/drop/rohan?t={t}', raw=csv1, headers={'X-IO-Filename': 'survey_jan.csv'})[2])['next']
        s, _, page1 = self.req('GET', u1)
        self.assertEqual(s, 200)
        d1 = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', page1.decode(), re.S).group(1))
        self.assertEqual(d1['tiers'], {'Name': 'direct_id', 'Village': 'quasi_id', 'Monthly income': 'sensitive_measure'})
        # Direct ID starts hidden; quasi-id (Village) stays visible by default with a clickable quasi indicator
        self.assertEqual(d1['hidden'], ['Name'])
        self.assertEqual(d1['quasi'], ['Village'])
        self.req('POST', u1, raw=b'action=approve&hide=Name&hide=Village&hide=Monthly+income',
                 headers={'Content-Type': 'application/x-www-form-urlencoded'})

        # Capture Collection 1's vault code for Meera Deshmukh before switching scope
        v1 = json.loads((ws / 'vault' / 'session.json').read_text())
        meera_code = v1['forward']['meera deshmukh']

        # Collection 2: 2-file batch sharing X-IO-Collection
        csv2a = b'Name,District\nVikram Joshi,Satara\n'
        csv2b = b'Name,Monthly income\nKavita Nair,18500\n'
        u2a = json.loads(self.req('POST', f'/drop/rohan?t={t}', raw=csv2a,
                                  headers={'X-IO-Filename': 'batch_a.csv', 'X-IO-Collection': 'col-batch2'})[2])['next']
        u2b = json.loads(self.req('POST', f'/drop/rohan?t={t}', raw=csv2b,
                                  headers={'X-IO-Filename': 'batch_b.csv', 'X-IO-Collection': 'col-batch2'})[2])['next']
        self.req('POST', u2a, raw=b'action=approve&hide=Name&hide=District',
                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
        self.req('POST', u2b, raw=b'action=approve&hide=Name&hide=Monthly+income',
                 headers={'Content-Type': 'application/x-www-form-urlencoded'})

        # Verify active_scope.json holds Collection 2's 2 files and excludes Collection 1
        scope = set(json.loads((ws / 'active_scope.json').read_text())['files'])
        self.assertEqual(len(scope), 2)
        self.assertTrue(any(f.endswith('/batch_a.csv') for f in scope))
        self.assertTrue(any(f.endswith('/batch_b.csv') for f in scope))
        self.assertFalse(any(f.endswith('/survey_jan.csv') for f in scope))

        # Verify describe() surfaces 3-class tiers and meta.json saved them
        files = {f['file']: f['dataset'] for f in tool('io_files')['datasets']}
        desc = tool('io_read', {'dataset': files['survey_jan.csv'], 'tables': ['csv']})
        col_tiers = {c['name']: c['tier'] for c in desc['sheets'][0]['columns']}
        self.assertEqual(col_tiers, {'Name': 'direct_id', 'Village': 'quasi_id', 'Monthly income': 'sensitive_measure'})
        meta1 = json.loads((ws / 'datasets' / files['survey_jan.csv'] / 'meta.json').read_text())
        self.assertEqual(meta1['consent']['tiers']['Monthly income'], 'sensitive_measure')

        # Re-scope back to Collection 2 (since io_read merged survey_jan into scope above) and verify proxy isolation
        self.req('POST', u2b + '&edit=1', raw=b'action=approve&hide=Name&hide=Monthly+income',
                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
        SENT.clear()
        s, _, raw = self.req('POST', '/v1/messages',
                             {'model': 'anthropic/claude-sonnet-5.5', 'stream': False,
                              'messages': [{'role': 'user', 'content': f'compare Alibag with Satara and check {meera_code}'}]},
                             key=key)
        self.assertEqual(s, 200)
        sent_text = json.dumps(SENT[-1]['body'])
        self.assertIn('Alibag', sent_text)     # out-of-scope Collection 1 value does NOT collide
        self.assertNotIn('Satara', sent_text)  # active Collection 2 value IS masked
        reply_text = json.loads(raw)['content'][0]['text']
        self.assertIn('Meera Deshmukh', reply_text)  # old Collection 1 code STILL restores cleanly

        # Verify drop page renders both collections (1 single-file card + 1 two-file stacked card)
        s, _, drop_html = self.req('GET', f'/drop/rohan?t={t}')
        self.assertEqual(s, 200)
        cols = json.loads(re.search(r'<script id=cols-data type="application/json">(.*?)</script>',
                                    drop_html.decode(), re.S).group(1))
        sizes = sorted(len(c['files']) for c in cols)
        self.assertEqual(sizes, [1, 2])
        single = next(c for c in cols if len(c['files']) == 1)['files'][0]
        self.assertIn('edit=1', single['url'])

        # Click the card -> opens decision screen with saved choices, Update choices button, and <- Files link
        s, _, edit_html = self.req('GET', single['url'])
        self.assertEqual(s, 200)
        eh = edit_html.decode()
        self.assertIn('Update choices', eh)
        self.assertIn('&lt;- Files', eh)
        self.assertNotIn('&larr;', eh)
        ed = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', eh, re.S).group(1))
        self.assertEqual(set(ed['hidden']), {'Name', 'Village', 'Monthly income'})

        # Update choices: unhide Village, keep Name and Monthly income hidden
        s, _, upd_html = self.req('POST', single['url'], raw=b'action=approve&hide=Name&hide=Monthly+income',
                                  headers={'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(s, 200)
        self.assertIn('Choices updated', upd_html.decode())
        self.assertIn('&lt;- Back to files', upd_html.decode())
        meta1_after = json.loads((ws / 'datasets' / files['survey_jan.csv'] / 'meta.json').read_text())
        self.assertEqual(set(meta1_after['consent']['hidden']), {'Name', 'Monthly income'})

    def test_31_preview_synthetic_float_no_hang_and_model_detected_tier(self):
        """Regression (2026-12-03): Previewing a hidden 2-decimal synthetic measure (e.g. Weight (kg)) must never
        infinite-loop when synthetic sampling collides with an existing 2-decimal value; and GLiNER-detected
        person_name columns with generic headings must classify as direct_id and start hidden."""
        cfg_file = self.tmp / 'dev.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'dev', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': 'io_add_file', 'arguments': {}}})[2])
        t = json.loads((self.tmp / 'data' / 'dev' / 'workspace' / 'drop.json').read_text())['token']
        # Dense 2-decimal weights (every 0.01 from 50.00 to 50.20) guarantee collision with `taken`,
        # and generic heading "Entry" with two-word capitalized names triggers Fake GLiNER -> person_name.
        rows = ['Entry,Weight (kg)'] + [f'Asha{chr(97 + i)} Rao,{50.00 + i * 0.01:.2f}' for i in range(21)]
        nxt = json.loads(self.req('POST', f'/drop/dev?t={t}', raw=('\n'.join(rows) + '\n').encode(),
                                  headers={'X-IO-Filename': 'weights.csv'})[2])['next']
        s, _, page = self.req('GET', nxt)
        self.assertEqual(s, 200)
        pdata = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', page.decode(), re.S).group(1))
        self.assertEqual(pdata['tiers']['Entry'], 'direct_id')
        self.assertEqual(pdata['tiers']['Weight (kg)'], 'sensitive_measure')
        self.assertIn('Entry', pdata['hidden'])
        # Preview with Weight (kg) hidden must finish quickly and return valid JSON with synthetic values
        s, hdrs, d = self.req('POST', nxt,
                              raw=json.dumps({'action': 'preview', 'hide': ['Entry', 'Weight (kg)']}).encode(),
                              headers={'Content-Type': 'application/json'})
        self.assertEqual(s, 200)
        out = json.loads(d)
        self.assertEqual(out['sheets']['csv']['synthetic'], ['Weight (kg)'])

    def test_32_unhidden_columns_stay_verbatim_and_done_has_back_button(self):
        """Invariant (2026-12-03): unhidden columns (Visit Date, explicitly shown GPS, weights) must never be
        silently rewritten into DOB_001/GPS_001 by Preview or SQL, while hard credentials embedded in prose
        are still guarded. Done screen on brand-new upload always shows a <- Back to files button."""
        cfg_file = self.tmp / 'maya.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'maya', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'maya' / 'workspace' / 'drop.json').read_text())['token']
        csv = (
            'Name,Visit Date,Date of Birth,GPS,Weight (kg),Remarks\n'
            'Asha Patil,2025-07-14,1991-03-22,"18.5565, 73.8919",54.25,Routine visit\n'
            'Ravi Shah,2025-07-15,1988-11-04,"18.5074, 73.8077",61.50,Call 9822014477 tomorrow\n'
        ).encode()
        nxt = json.loads(self.req('POST', f'/drop/maya?t={t}', raw=csv,
                                  headers={'X-IO-Filename': 'visits_inv.csv'})[2])['next']
        s, _, page = self.req('GET', nxt)
        self.assertEqual(s, 200)
        pdata = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', page.decode(), re.S).group(1))
        # Visit Date is a plain date (not hidden, not flagged as quasi/dob); Date of Birth IS flagged as quasi
        self.assertNotIn('Visit Date', pdata['hidden'])
        self.assertNotIn('Visit Date', pdata['quasi'])
        self.assertIn('Date of Birth', pdata['quasi'])
        self.assertIn('Name', pdata['hidden'])

        # Preview with ONLY Name hidden: Visit Date, shown GPS, and Weight stay 100% verbatim; embedded phone caught
        s, _, d = self.req('POST', nxt, raw=json.dumps({'action': 'preview', 'hide': ['Name']}).encode(),
                           headers={'Content-Type': 'application/json'})
        self.assertEqual(s, 200)
        rows = json.loads(d)['sheets']['csv']['rows']
        self.assertEqual(rows[0][1], '2025-07-14')         # Visit Date untouched (no DOB_001)
        self.assertEqual(rows[0][3], '18.5565, 73.8919')   # explicitly shown GPS untouched (no GPS_001)
        self.assertEqual(str(rows[0][4]), '54.25')
        self.assertNotIn('9822014477', str(rows[1][5]))    # hard credential in prose still guarded!

        # Approve brand-new file -> Done page MUST have <- Back to files button pointing to /drop/maya
        s, _, done = self.req('POST', nxt, raw=b'action=approve&hide=Name',
                              headers={'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(s, 200)
        dh = done.decode()
        self.assertIn('Shared with codes.', dh)
        self.assertIn('&lt;- Back to files', dh)
        self.assertIn(f'/drop/maya?t={t}', dh)

        # SQL also returns Visit Date and shown GPS verbatim
        ds = tool('io_files')['datasets'][0]['dataset']
        qrows = tool('io_execute', {'dataset': ds, 'sql': 'SELECT "Visit Date", GPS FROM csv ORDER BY "Visit Date"'})['rows']
        self.assertEqual(qrows[0], ['2025-07-14', '18.5565, 73.8919'])

    def test_33_merged_headers_and_non_english_direct_id_never_synthetic(self):
        """Regression (2026-12-03, lipok.xlsx): 3-row merged spanning headers preserve product names (seed/pesticides)
        in Review UI & SQL, and non-English direct_id phone columns (e.g. Marathi मोबाईल नंबर) stay pseudonym codes
        instead of synthetic numbers."""
        import openpyxl
        cfg_file = self.tmp / 'kiran.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'kiran', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'kiran' / 'workspace' / 'drop.json').read_text())['token']
        xp = self.tmp / 'merged_farm.xlsx'
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Survey'
        ws['A1'] = 'Basic Info'; ws.merge_cells('A1:C1')
        ws['D1'] = 'Farm Inputs'; ws.merge_cells('D1:G1')
        ws['D2'] = 'seed'; ws.merge_cells('D2:E2')
        ws['F2'] = 'pesticides'; ws.merge_cells('F2:G2')
        for c, h in enumerate(['नाव', 'मोबाईल नंबर', 'Farming income', 'Within District', 'Expense/yr', 'Within District', 'Expense/yr'], 1):
            ws.cell(3, c, h)
        ws.append(['Asha Patil', '9822014477', 60000, 'Yes', 4500, 'No', 12000])
        ws.append(['Ravi Shah', '9822014488', 180000, 'No', 6200, 'No', 15400])
        wb.save(xp)

        nxt = json.loads(self.req('POST', f'/drop/kiran?t={t}', raw=xp.read_bytes(),
                                  headers={'X-IO-Filename': 'merged_farm.xlsx'})[2])['next']
        s, _, page = self.req('GET', nxt)
        self.assertEqual(s, 200)
        pdata = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', page.decode(), re.S).group(1))
        cols = pdata['sheets'][0]['columns']
        self.assertIn('Farm Inputs / pesticides / Expense/yr', cols)
        self.assertIn('Farm Inputs / seed / Expense/yr', cols)
        mob_col = 'Basic Info / मोबाईल नंबर'
        inc_col = 'Basic Info / Farming income'
        self.assertEqual(pdata['tiers'][mob_col], 'direct_id')
        self.assertEqual(pdata['tiers'][inc_col], 'sensitive_measure')
        # Preview with Marathi phone & Farming income hidden: phone must stay code (NOT synthetic), income synthetic
        s, _, d = self.req('POST', nxt, raw=json.dumps({'action': 'preview', 'hide': [mob_col, inc_col]}).encode(),
                           headers={'Content-Type': 'application/json'})
        self.assertEqual(s, 200)
        sh = json.loads(d)['sheets']['Survey']
        self.assertNotIn(mob_col, sh['synthetic'])
        self.assertIn(inc_col, sh['synthetic'])
        self.assertNotIn('9822014477', json.dumps(sh['rows']))





    def test_34_a_csv_table_answers_to_its_file_name_too(self):
        """A CSV's one table is 'csv', but the model often writes the file's name (FROM sphabt) and lost a step to
        the error (5 of 63 bench chats, 2026-12-04). The file name works as well; the catalog lists both."""
        cfg_file = self.tmp / 'omar.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'omar', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        tool('io_add_file')
        t = json.loads((self.tmp / 'data' / 'omar' / 'workspace' / 'drop.json').read_text())['token']
        url = json.loads(self.req('POST', f'/drop/omar?t={t}', raw=b'Habitat,Count\nRF,3\nRF,4\nGrass,5\n',
                                  headers={'X-IO-Filename': 'Site-habitats.csv'})[2])['next']
        self.req('POST', url, raw=b'action=approve', headers={'Content-Type': 'application/x-www-form-urlencoded'})
        ds = tool('io_files')['datasets'][0]['dataset']
        for sql in ('SELECT count(*) FROM csv', 'SELECT count(*) FROM site_habitats',
                    'SELECT count(*) FROM "Site-habitats"'):
            self.assertEqual(tool('io_execute', {'dataset': ds, 'sql': sql})['rows'], [[3]], sql)
        self.assertIn('error', tool('io_execute', {'dataset': ds, 'sql': 'CREATE VIEW x AS SELECT 1'}))

    def test_35_answer_from_hidden_names_says_it_is_best_effort(self):
        """Each spelling of a hidden name has its own code, so an answer that counts or matches on one gets a note
        (owner, 2026-12-04). Phones are coded by their digits, so they need none; a new question starts over."""
        ds = self.upload_and_approve()
        def turn(sql, question='Who visited most?'):
            return [{'role': 'user', 'content': question},
                    {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 't1', 'name': 'io_execute',
                                                       'input': {'dataset': ds, 'sql': sql}}]},
                    {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't1', 'content': '[]'}]}]
        by_name = turn('SELECT "Head of household", count(*) FROM households GROUP BY 1')
        for stream in (True, False):
            s, text, _ = self.ask(by_name, stream=stream)
            self.assertEqual(s, 200)
            self.assertIn('IO note', text, stream)
            self.assertIn('"Head of household"', text)
        s, text, _ = self.ask(turn('SELECT "Phone", count(*) FROM households GROUP BY 1'))
        self.assertNotIn('IO note', text)
        s, text, _ = self.ask(by_name + [{'role': 'assistant', 'content': 'Done.'},
                                         {'role': 'user', 'content': 'Thanks, and the average score?'}])
        self.assertNotIn('IO note', text)

    def test_36_rows_below_the_table_and_labels_in_number_columns(self):
        """A survey sheet: 8 households, a totals row and a within/outside split with labels in the cost columns, then
        a footnote (lipok.xlsx, 2026-12-07: the labels made cost columns text, sums failed, 67 queries). The labels are
        empty in SQL so sums work; io_read names the file's formulas, the totals rows and the blocks below the table;
        the review page offers the blocks as tabs; a confirmed block becomes a table of its own."""
        import io as _io
        import zipfile
        import openpyxl

        def workbook(title):
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = 'Survey'
            ws.append([title])
            ws.append(['Village', 'Seed cost', 'Fertiliser cost', 'Total'])
            values = {}
            for r in range(3, 11):
                seed, fert = 100 * r, 10 * r
                ws.append([f'Village {r}', seed, fert, f'=B{r}+C{r}'])
                values[f'D{r}'] = seed + fert
            ws.append(['', '=SUM(B3:B10)', '=SUM(C3:C10)', '=SUM(D3:D10)'])
            values.update({'B11': sum(100 * r for r in range(3, 11)), 'C11': sum(10 * r for r in range(3, 11)),
                           'D11': sum(110 * r for r in range(3, 11))})
            ws.append(['', 'within village', 'within village', ''])
            ws.append(['', 'outside village', 'outside village', ''])
            ws.append(['Source: field survey'])
            buf = _io.BytesIO()
            wb.save(buf)
            zin, out = zipfile.ZipFile(buf), _io.BytesIO()
            with zipfile.ZipFile(out, 'w') as zout:  # openpyxl writes no cached values; Excel would have them
                for item in zin.namelist():
                    data = zin.read(item)
                    if item == 'xl/worksheets/sheet1.xml':
                        data = re.sub(rb'<c r="([A-Z]+\d+)"><f>([^<]*)</f><v></v>',
                                      lambda m: b'<c r="%s"><f>%s</f><v>%d</v>' % (m[1], m[2], values[m[1].decode()]),
                                      data)
                    zout.writestr(item, data)
            return out.getvalue()

        cfg_file = self.tmp / 'pia.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'pia', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        mcp_path = json.loads(cfg_file.read_text())['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])

        def share(title, split=()):
            tool('io_add_file')
            t = json.loads((self.tmp / 'data' / 'pia' / 'workspace' / 'drop.json').read_text())['token']
            url = json.loads(self.req('POST', f'/drop/pia?t={t}', raw=workbook(title),
                                      headers={'X-IO-Filename': f'{title}.xlsx'})[2])['next']
            page = self.req('GET', url)[2].decode()
            data = json.loads(re.search(r'<script id=data type="application/json">(.*?)</script>', page, re.S)[1])
            form = 'action=approve' + ''.join('&split=' + urllib.parse.quote(b) for b in split)
            self.req('POST', url, raw=form.encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'})
            ds = next(d['dataset'] for d in tool('io_files')['datasets'] if d['file'] == f'{title}.xlsx')
            return ds, data

        import urllib.parse
        ds, data = share('Costs')
        tabs = {s['name']: s for s in data['sheets']}
        self.assertIn('Survey rows 11-13', tabs)
        self.assertIn('Survey rows 14-14', tabs)
        self.assertIn('totals of the rows above', tabs['Survey rows 11-13']['blockWhy'])
        survey = tabs['Survey']
        self.assertEqual(survey['rowNums'][:2], [3, 4])
        self.assertEqual(survey['oddTotal'], 4)  # the four labels; 'Source: field survey' is not in a number column
        self.assertEqual(sorted(set(survey['blockRows'].values())), ['Survey!11-13', 'Survey!14-14'])

        # not confirmed: sent as today, but the labels no longer break sums, and io_read says what the rows are
        q = lambda ds, sql: tool('io_execute', {'dataset': ds, 'sql': sql})
        self.assertEqual(q(ds, 'SELECT sum("Seed cost") FROM survey WHERE _row <= 10')['rows'], [[5200]])
        self.assertEqual(q(ds, 'SELECT count(*) FROM survey')['rows'], [[12]])
        info = next(s for s in tool('io_read', {'dataset': ds})['sheets'] if s['table'] == 'survey')
        self.assertIn({'column': 'Total', 'excel_column': 'D', 'formula': '=B{row}+C{row}'}, info['computed_columns'])
        self.assertEqual(info['totals_rows']['rows'], [11])
        self.assertEqual([b['rows'] for b in info['other_blocks']], ['11-13', '14-14'])
        self.assertEqual({c['column'] for c in info['labels_in_number_columns']}, {'Seed cost', 'Fertiliser cost'})

        # confirmed: the blocks are tables of their own and the households table is only households
        ds2, _ = share('Costs2', split=['Survey!11-13', 'Survey!14-14'])
        self.assertEqual(q(ds2, 'SELECT count(*), sum("Seed cost") FROM survey')['rows'], [[8, 5200]])
        self.assertEqual(q(ds2, 'SELECT _row, "Seed cost" FROM survey_rows_11_13 ORDER BY _row')['rows'],
                         [[11, '5200'], [12, 'within village'], [13, 'outside village']])
        self.assertEqual(q(ds2, 'SELECT "Village" FROM survey_rows_14_14')['rows'], [['Source: field survey']])
        tables = {s['table']: s for s in tool('io_read', {'dataset': ds2})['sheets']}
        self.assertEqual(tables['survey_rows_11_13'].get('split_from'), 'Survey')
        self.assertNotIn('other_blocks', tables['survey'])
        self.assertNotIn('totals_rows', tables['survey'])

    def test_38_web_app_auth_chat_tools_doubt_and_minis(self):
        """Browser-only Web UI (/app): cookie auth + rate limit + CSRF, upload + embed consent, inline doubt check,
        masked loopback chat with server-side MCP tool loop, live dashboard artifact with frame-ancestors 'self'."""
        def parse_sse(raw):
            events = []
            for block in raw.decode('utf-8').split('\n\n'):
                if not block.strip():
                    continue
                ev, data = 'message', ''
                for line in block.split('\n'):
                    if line.startswith('event:'):
                        ev = line[6:].strip()
                    elif line.startswith('data:'):
                        data += line[5:].strip()
                if data:
                    events.append((ev, json.loads(data)))
            return events

        # 1. Public /app auto-assigns a unique username + cookie per new visitor; /app?login=1 shows login shell;
        # API routes still reject unauthenticated calls.
        st, hdrs_l, raw_l = self.req('GET', '/app?login=1')
        self.assertEqual(st, 200)
        self.assertIn(b'data-auth="0"', raw_l)
        self.assertIn(b'Drop io-&lt;name&gt;.json', raw_l)
        self.assertNotIn(b'alice', raw_l)
        self.assertEqual(hdrs_l.get('Set-Cookie', ''), '')
        st, _, _ = self.req('GET', '/app/state')
        self.assertEqual(st, 401)

        # Two anonymous visitors to /app get two distinct auto-assigned usernames; returning with cookie keeps the same one.
        st1, h1, r1 = self.req('GET', '/app', headers={'X-Forwarded-For': '198.51.100.11'})
        self.assertEqual(st1, 200)
        self.assertIn(b'data-auth="1"', r1)
        sc1 = h1.get('Set-Cookie', '')
        self.assertIn('io_app=', sc1)
        c1 = sc1.split(';', 1)[0]
        s1 = json.loads(self.req('GET', '/app/state', headers={'Cookie': c1})[2])
        u1 = s1['user']
        self.assertRegex(u1, r'^user-[0-9a-f]{6}$')
        self.assertTrue(s1['needs_email'])

        # Guest cannot use platform until they submit a valid email.
        g_hdrs = {'Cookie': c1, 'X-IO-App': '1', 'Content-Type': 'application/json'}
        self.assertEqual(self.req('POST', '/app/chats', {}, headers=g_hdrs)[0], 403)
        self.assertEqual(self.req('POST', '/app/email', {'email': 'bad-email'}, headers=g_hdrs)[0], 400)
        st_em, _, raw_em = self.req('POST', '/app/email', {'email': 'Visitor@NGO.org'}, headers=g_hdrs)
        self.assertEqual(st_em, 200)
        self.assertEqual(json.loads(raw_em)['email'], 'visitor@ngo.org')
        s1_after = json.loads(self.req('GET', '/app/state', headers={'Cookie': c1})[2])
        self.assertFalse(s1_after['needs_email'])
        self.assertEqual(self.req('POST', '/app/chats', {}, headers=g_hdrs)[0], 200)
        pub_emails = json.loads((self.tmp / 'config' / 'public_emails.json').read_text())
        self.assertEqual(pub_emails[u1]['email'], 'visitor@ngo.org')

        st2, h2, r2 = self.req('GET', '/app', headers={'X-Forwarded-For': '198.51.100.12'})
        self.assertEqual(st2, 200)
        c2 = h2.get('Set-Cookie', '').split(';', 1)[0]
        u2 = json.loads(self.req('GET', '/app/state', headers={'Cookie': c2})[2])['user']
        self.assertRegex(u2, r'^user-[0-9a-f]{6}$')
        self.assertNotEqual(u1, u2)

        # Returning with existing cookie reuses u1 without minting a new cookie.
        st1b, h1b, r1b = self.req('GET', '/app', headers={'Cookie': c1})
        self.assertEqual(st1b, 200)
        self.assertIn(b'data-auth="1"', r1b)
        self.assertEqual(h1b.get('Set-Cookie', ''), '')

        # 2. Bad auth fails with 401 and rate-limits after 10 failures from the same IP.
        for _ in range(10):
            st, _, _ = self.req('POST', '/app/auth', {'key': 'bad-key'},
                                headers={'Content-Type': 'application/json', 'X-Forwarded-For': '198.51.100.7'})
            self.assertEqual(st, 401)
        st, _, _ = self.req('POST', '/app/auth', {'key': 'bad-key'},
                            headers={'Content-Type': 'application/json', 'X-Forwarded-For': '198.51.100.7'})
        self.assertEqual(st, 429)

        # 3. Valid auth sets HttpOnly + SameSite=Lax cookie scoped to /app.
        st, hdrs, raw = self.req('POST', '/app/auth', {'inferenceGatewayApiKey': self.key},
                                 headers={'Content-Type': 'application/json', 'X-Forwarded-For': '198.51.100.8'})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)['user'], 'alice')
        sc = hdrs.get('Set-Cookie', '')
        self.assertIn('io_app=', sc)
        self.assertIn('HttpOnly', sc)
        self.assertIn('SameSite=Lax', sc)
        self.assertIn('Path=/app', sc)
        cookie = sc.split(';', 1)[0]

        # 4. CSRF defense: mutating POST without X-IO-App header is rejected with 403.
        st, _, _ = self.req('POST', '/app/chats', {}, headers={'Cookie': cookie, 'Content-Type': 'application/json'})
        self.assertEqual(st, 403)

        # 5. Create a chat first (matching UI ensureActiveChat), fetch state (drop_url carries &s=<cid>).
        app_hdrs = {'Cookie': cookie, 'X-IO-App': '1', 'Content-Type': 'application/json'}
        st, _, raw = self.req('POST', '/app/chats', {}, headers=app_hdrs)
        self.assertEqual(st, 200)
        cid = json.loads(raw)['chat']['id']
        st, _, raw = self.req('GET', f'/app/state?chat={cid}', headers=app_hdrs)
        self.assertEqual(st, 200)
        state = json.loads(raw)
        self.assertEqual(state['user'], 'alice')
        self.assertEqual([m['display_name'] for m in state['models']], ['Small (unmasked)', 'Large (masked)'])
        self.assertTrue(state['drop_url'].startswith('/drop/alice?t='))
        self.assertIn(f'&s={cid}', state['drop_url'])

        # 6. Upload a spreadsheet via drop_url and approve with embed=1 (verify postMessage script & auto-pin).
        csv_data = b'Name,Village,Amount\nAsha Kulkarni,Khed,4200\nMeera Kulkarni,Baramati,3800\n'
        st, _, raw = self.req('POST', state['drop_url'], raw=csv_data,
                              headers={'X-IO-Filename': 'web_test.csv'})
        self.assertEqual(st, 200)
        consent_url = json.loads(raw)['next'] + '&embed=1'
        st, _, raw = self.req('GET', consent_url)
        self.assertEqual(st, 200)
        self.assertIn(b'Back to chat', raw)
        st, _, raw = self.req('POST', consent_url, raw=b'action=approve&hide=Name',
                              headers={'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(st, 200)
        self.assertIn(b'io-review-done', raw)

        # 7. Doubtful surname in /app/chat pauses with event: doubt (upstream NOT called) and offers candidates.
        sent_before = len(SENT)
        st, _, raw = self.req('POST', '/app/chat', {'chat_id': cid, 'model': 'deepseek/deepseek-v4.1-flash',
                                                    'message': 'Show records for Kulkarni'},
                              headers=app_hdrs)
        self.assertEqual(st, 200)
        evs = dict(parse_sse(raw))
        self.assertIn('doubt', evs)
        self.assertEqual(len(SENT), sent_before)
        hit = evs['doubt']['hits'][0]
        self.assertEqual(hit['text'], 'Kulkarni')
        self.assertGreaterEqual(len(hit.get('candidates') or []), 2)
        chosen = hit['candidates'][0]

        # 8. One-click /app/pii-choice saves alias; resending reaches upstream masked and restores real name.
        st, _, _ = self.req('POST', '/app/pii-choice',
                            {'choices': [{'text': 'Kulkarni', 'action': 'alias', 'code': chosen['code']}]},
                            headers=app_hdrs)
        self.assertEqual(st, 200)
        st, _, raw = self.req('POST', '/app/chat', {'chat_id': cid, 'model': 'deepseek/deepseek-v4.1-flash',
                                                    'message': 'Show records for Kulkarni', 'skip_doubt': True},
                              headers=app_hdrs)
        self.assertEqual(st, 200)
        evs = dict(parse_sse(raw))
        self.assertIn('answer', evs)
        self.assertNotIn('Kulkarni', json.dumps(SENT[-1]['body']))
        self.assertIn(chosen['code'], json.dumps(SENT[-1]['body']))
        self.assertIn(chosen['value'], evs['answer']['text'])
        self.assertEqual(evs['answer']['chat_id'], cid)

        # 9. Server-side tool loop (io_files -> io_publish -> answer) emits step + mini artifact and persists chat.
        st, _, raw = self.req('POST', '/app/chat',
                              {'chat_id': cid, 'model': 'deepseek/deepseek-v4.1-flash',
                               'message': '__WEB_TOOL_TEST__ build dashboard', 'skip_doubt': True},
                              headers=app_hdrs)
        self.assertEqual(st, 200)
        ev_list = parse_sse(raw)
        ev_names = [n for n, _ in ev_list]
        self.assertIn('step', ev_names)
        self.assertIn('artifact', ev_names)
        self.assertIn('answer', ev_names)
        ans = dict(ev_list)['answer']
        self.assertEqual(len(ans['artifacts']), 1)
        mini = ans['artifacts'][0]
        self.assertEqual(mini['kind'], 'mini')
        self.assertEqual(mini['title'], 'Village Pulse')

        # 10. Mini page loads with restored values and frame-ancestors 'self' (so split pane can embed it).
        st, hdrs, raw = self.req('GET', mini['url'])
        self.assertEqual(st, 200)
        self.assertIn("frame-ancestors 'self'", hdrs.get('Content-Security-Policy', ''))
        self.assertNotIn(b'NAME_001', raw)

        # 11. /app/state reflects saved chat and saved mini; DELETE chat and POST logout clean up cleanly.
        st, _, raw = self.req('GET', f'/app/state?chat={cid}', headers=app_hdrs)
        self.assertEqual(st, 200)
        st_obj = json.loads(raw)
        self.assertTrue(any(c['id'] == cid for c in st_obj['chats']))
        self.assertTrue(any(m['title'] == 'Village Pulse' for m in st_obj['minis']))
        self.assertEqual(len(st_obj['chat']['messages']), 4)

        st, _, _ = self.req('DELETE', f'/app/chats/{cid}', headers=app_hdrs)
        self.assertEqual(st, 200)
        st, hdrs, _ = self.req('POST', '/app/logout', {}, headers=app_hdrs)
        self.assertEqual(st, 200)
        self.assertIn('Max-Age=0', hdrs.get('Set-Cookie', ''))

    def test_39_strict_per_chat_file_boundary(self):
        """Proposal 05: per-chat dataset pinning keyed by Desktop metadata.user_id.session_id and /app chat_id.
        New chats start empty (0 files, empty active_scope), unpinned datasets are hard-rejected, unuploaded .xlsx/.csv
        mentions short-circuit before calling upstream, and switching back to an old chat restores its exact files."""
        cfg_file = self.tmp / 'nina.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'nina', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        cfg = json.loads(cfg_file.read_text())
        key = cfg['inferenceGatewayApiKey']
        mcp_path = cfg['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]
        tool = lambda n, a=None: json.loads(json.loads(self.req('POST', mcp_path, {'jsonrpc': '2.0', 'id': 1,
            'method': 'tools/call', 'params': {'name': n, 'arguments': a or {}}})[2])['result']['content'][0]['text'])
        chat_msg = lambda sid, text: self.req('POST', '/v1/messages', {
            'model': 'anthropic/claude-sonnet-5.5', 'stream': False,
            'metadata': {'user_id': json.dumps({'device_id': 'dev1', 'session_id': sid})},
            'messages': [{'role': 'user', 'content': text}],
        }, key=key)

        ws = self.tmp / 'data' / 'nina' / 'workspace'

        # 1. Chat A mentions unuploaded file1.csv -> pre-model intercept returns /drop link without hitting upstream.
        SENT.clear()
        st, _, raw = chat_msg('sess-chat-a', 'Please analyze file1.csv')
        self.assertEqual(st, 200)
        self.assertEqual(len(SENT), 0)
        reply_a = json.loads(raw)['content'][0]['text']
        self.assertIn('file1.csv', reply_a)
        self.assertIn('&s=sess-chat-a', reply_a)
        self.assertEqual(tool('io_files')['datasets'], [])

        # 2. User uploads & approves file1.csv via the &s=sess-chat-a drop link.
        t = json.loads((ws / 'drop.json').read_text())['token']
        csv1 = b'Name,Village,Score\nAsha Sawant,Alibag,88\n'
        st, _, out1 = self.req('POST', f'/drop/nina?t={t}&s=sess-chat-a', raw=csv1,
                               headers={'X-IO-Filename': 'file1.csv'})
        self.assertEqual(st, 200)
        u1 = json.loads(out1)['next']
        ds1 = json.loads(out1)['dataset']
        self.assertIn('&s=sess-chat-a', u1)
        self.req('POST', u1, raw=b'action=approve&hide=Name&hide=Village',
                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual([d['dataset'] for d in tool('io_files')['datasets']], [ds1])
        self.assertIn('sheets', tool('io_read', {'dataset': ds1}))

        # Verify active_scope masks Alibag in Chat A
        st, _, _ = chat_msg('sess-chat-a', 'Compare Alibag in file1.csv')
        self.assertEqual(st, 200)
        self.assertEqual(len(SENT), 1)
        self.assertNotIn('Alibag', json.dumps(SENT[-1]['body']))

        # 3. Chat B (brand-new session_id) starts completely isolated: 0 files, hard-rejects ds1, empty active_scope.
        SENT.clear()
        st, _, _ = chat_msg('sess-chat-b', 'weather in Alibag today')
        self.assertEqual(st, 200)
        self.assertEqual(len(SENT), 1)
        self.assertIn('Alibag', json.dumps(SENT[-1]['body']))  # Chat A's hidden value does NOT leak into Chat B masking!
        self.assertEqual(tool('io_files')['datasets'], [])
        self.assertIn('error', tool('io_read', {'dataset': ds1}))
        self.assertIn('error', tool('io_execute', {'dataset': ds1, 'sql': 'SELECT 1'}))

        # Chat B mentions unuploaded file2.csv -> intercepted before upstream.
        sent_before = len(SENT)
        st, _, raw = chat_msg('sess-chat-b', 'Build dashboard from file2.csv')
        self.assertEqual(st, 200)
        self.assertEqual(len(SENT), sent_before)
        self.assertIn('&s=sess-chat-b', json.loads(raw)['content'][0]['text'])

        # 4. User uploads & approves file2.csv for Chat B.
        csv2 = b'Name,Block,Amount\nRamesh Raut,Bhor,52000\n'
        st, _, out2 = self.req('POST', f'/drop/nina?t={t}&s=sess-chat-b', raw=csv2,
                               headers={'X-IO-Filename': 'file2.csv'})
        u2, ds2 = json.loads(out2)['next'], json.loads(out2)['dataset']
        self.req('POST', u2, raw=b'action=approve&hide=Name&hide=Block',
                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual([d['dataset'] for d in tool('io_files')['datasets']], [ds2])
        # Single-file ergonomic fallback: passing filename instead of 12-char hash resolves safely to ds2!
        self.assertIn('sheets', tool('io_read', {'dataset': 'file2'}))
        # Passing Chat A's real 12-char hash is STILL hard-rejected!
        self.assertIn('error', tool('io_read', {'dataset': ds1}))

        # 5. Switching back to Chat A restores Chat A's files and active_scope immediately.
        st, _, _ = chat_msg('sess-chat-a', 'Back to Chat A on Alibag and Bhor')
        self.assertEqual(st, 200)
        self.assertEqual([d['dataset'] for d in tool('io_files')['datasets']], [ds1])
        sent_a = json.dumps(SENT[-1]['body'])
        self.assertNotIn('Alibag', sent_a)  # Chat A's file masked
        self.assertIn('Bhor', sent_a)       # Chat B's file NOT masked in Chat A

        # 6. Explicit "Use in this chat" pin/unpin on /drop works cleanly.
        st, _, raw = self.req('POST', f'/drop/nina?t={t}&s=sess-chat-b', {'action': 'pin', 'dataset': ds1},
                              headers={'Content-Type': 'application/json'})
        self.assertEqual(st, 200)
        self.assertEqual(set(json.loads(raw)['pinned']), {ds1, ds2})
        st, _, raw = self.req('POST', f'/drop/nina?t={t}&s=sess-chat-b', {'action': 'unpin', 'dataset': ds1},
                              headers={'Content-Type': 'application/json'})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)['pinned'], [ds2])

        # 7. /lockstock/app per-chat isolation: two chats have completely separate pinned files.
        st, hdrs, _ = self.req('POST', '/app/auth', {'key': key}, headers={'Content-Type': 'application/json'})
        cookie = hdrs['Set-Cookie'].split(';', 1)[0]
        ah = {'Cookie': cookie, 'X-IO-App': '1', 'Content-Type': 'application/json'}
        c1 = json.loads(self.req('POST', '/app/chats', {}, headers=ah)[2])['chat']['id']
        c2 = json.loads(self.req('POST', '/app/chats', {}, headers=ah)[2])['chat']['id']
        st, _, _ = self.req('POST', '/app/pin', {'chat_id': c1, 'dataset': ds1, 'action': 'pin'}, headers=ah)
        self.assertEqual(st, 200)
        st1 = json.loads(self.req('GET', f'/app/state?chat={c1}', headers=ah)[2])
        st2 = json.loads(self.req('GET', f'/app/state?chat={c2}', headers=ah)[2])
        self.assertEqual([f['dataset'] for f in st1['active_scope']], [ds1])
        self.assertEqual(st2['active_scope'], [])

    def test_40_small_passthrough_withheld_tools_and_guards(self):
        """Small (unmasked) direct pass-through in /app (zero masking, zero tools, isolated from masked files),
        repetition-loop cutoff, Desktop Cowork/WebFetch tool stripping, and io_execute empty-cursor guard."""
        def parse_sse(raw):
            events = []
            for block in raw.decode('utf-8').split('\n\n'):
                if not block.strip():
                    continue
                ev, data = 'message', ''
                for line in block.split('\n'):
                    if line.startswith('event:'):
                        ev = line[6:].strip()
                    elif line.startswith('data:'):
                        data += line[5:].strip()
                if data:
                    events.append((ev, json.loads(data)))
            return events

        # 1. Desktop WITHHELD_TOOLS strips WebFetch, WebSearch, mcp__workspace__web_fetch, and all mcp__cowork__* tools.
        SENT.clear()
        tools = [
            {'name': 'mcp__io__io_files', 'input_schema': {'type': 'object'}},
            {'name': 'WebFetch', 'input_schema': {'type': 'object'}},
            {'name': 'WebSearch', 'input_schema': {'type': 'object'}},
            {'name': 'mcp__workspace__web_fetch', 'input_schema': {'type': 'object'}},
            {'name': 'mcp__cowork__read_widget_context', 'input_schema': {'type': 'object'}},
            {'name': 'mcp__cowork__request_cowork_directory', 'input_schema': {'type': 'object'}},
        ]
        st, _, _ = self.req('POST', '/v1/messages', {
            'model': 'anthropic/claude-sonnet-5.5', 'stream': False, 'tools': tools,
            'messages': [{'role': 'user', 'content': 'hello'}],
        }, key=self.key)
        self.assertEqual(st, 200)
        sent_tools = [t['name'] for t in SENT[-1]['body'].get('tools', [])]
        self.assertEqual(sent_tools, ['mcp__io__io_files'])

        # 2. Small (unmasked) in /app attaches raw file without touching datasets/ or vault, sends unmasked with 0 tools.
        st, hdrs, _ = self.req('POST', '/app/auth', {'key': self.key}, headers={'Content-Type': 'application/json'})
        cookie = hdrs['Set-Cookie'].split(';', 1)[0]
        ah = {'Cookie': cookie, 'X-IO-App': '1', 'Content-Type': 'application/json'}
        cid = json.loads(self.req('POST', '/app/chats', {}, headers=ah)[2])['chat']['id']
        raw_csv = b'Name,Block,Income\nPrakash Kulkarni,Bhor,72000\n'
        st, _, out = self.req('POST', '/app/raw-file', raw=raw_csv, headers={
            'Cookie': cookie, 'X-IO-App': '1', 'X-IO-Filename': 'sample_raw.csv', 'X-IO-Chat': cid,
        })
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(out)['file'], 'sample_raw.csv')
        # Raw file is NOT added to masked datasets/
        st_obj = json.loads(self.req('GET', f'/app/state?chat={cid}', headers=ah)[2])
        self.assertFalse(any(f['file'] == 'sample_raw.csv' for c in st_obj['collections'] for f in c['files']))

        SENT.clear()
        st, _, raw = self.req('POST', '/app/chat', {
            'chat_id': cid, 'model': 'mistralai/ministral-3b-2512',
            'message': 'Summarize Prakash Kulkarni income',
        }, headers=ah)
        self.assertEqual(st, 200)
        evs = dict(parse_sse(raw))
        self.assertIn('answer', evs)
        self.assertEqual(len(SENT), 1)
        self.assertNotIn('tools', SENT[-1]['body'])
        # Unmasked raw spreadsheet value went straight through!
        self.assertIn('Prakash Kulkarni', json.dumps(SENT[-1]['body']))
        self.assertIn('72000', json.dumps(SENT[-1]['body']))

        # 3. Repetition-loop cutoff trims repeated phrases cleanly instead of dumping a wall of text.
        loop_text = 'Let me fetch the details. ' * 15
        st, _, raw = self.req('POST', '/app/chat', {
            'chat_id': cid, 'model': 'mistralai/ministral-3b-2512', 'message': loop_text,
        }, headers=ah)
        self.assertEqual(st, 200)
        ans_txt = dict(parse_sse(raw))['answer']['text']
        self.assertIn('repetition loop', ans_txt)
        self.assertLess(len(ans_txt), len(loop_text))

    def test_41_join_self_signup_and_download_keys(self):
        """Self-signup via /app/join (Cloudflare Access Email OTP headers) + Download keys on both /app/join and /app."""
        import base64

        def fake_jwt(email, exp_offset=3600):
            hdr = base64.urlsafe_b64encode(b'{"alg":"RS256"}').rstrip(b'=').decode()
            pay = base64.urlsafe_b64encode(json.dumps({'email': email, 'exp': int(time.time()) + exp_offset}).encode()).rstrip(b'=').decode()
            return f'{hdr}.{pay}.sig'

        # 1. No CF Access headers, or mismatched/expired JWT -> 403
        self.assertEqual(self.req('GET', '/app/join')[0], 403)
        self.assertEqual(self.req('GET', '/app/join', headers={
            'Cf-Access-Authenticated-User-Email': 'asha@ngo.org',
            'Cf-Access-Jwt-Assertion': fake_jwt('other@ngo.org'),
        })[0], 403)
        self.assertEqual(self.req('GET', '/app/join', headers={
            'Cf-Access-Authenticated-User-Email': 'asha@ngo.org',
            'Cf-Access-Jwt-Assertion': fake_jwt('asha@ngo.org', exp_offset=-600),
        })[0], 403)

        # 2. Optional join_allowlist.txt enforces allowed emails/@domains and custom budgets
        allow = self.tmp / 'config' / 'join_allowlist.txt'
        allow.write_text('# Workshop cohort\n@ngo.org 4\nasha@gmail.com 2.5\n')
        try:
            self.assertEqual(self.req('GET', '/app/join', headers={
                'Cf-Access-Authenticated-User-Email': 'stranger@example.com',
                'Cf-Access-Jwt-Assertion': fake_jwt('stranger@example.com'),
            })[0], 403)

            # 3. Allowed @ngo.org email signs up -> 200, sets io_app cookie, shows Open Web App + Download keys
            cf_hdrs = {
                'Cf-Access-Authenticated-User-Email': 'asha@ngo.org',
                'Cf-Access-Jwt-Assertion': fake_jwt('asha@ngo.org'),
            }
            st, hdrs, raw = self.req('GET', '/app/join', headers=cf_hdrs)
            self.assertEqual(st, 200)
            self.assertIn(b'Open Web App', raw)
            self.assertIn(b'Download keys', raw)
            self.assertIn(b'/app/join/keys', raw)
            sc = hdrs.get('Set-Cookie', '')
            self.assertIn('io_app=', sc)
            self.assertIn('Path=/app', sc)
            cookie = sc.split(';', 1)[0]

            # 4. GET /app/join/keys downloads valid io-asha.json; repeated call reuses the exact same key
            st, khdrs, k1 = self.req('GET', '/app/join/keys', headers=cf_hdrs)
            self.assertEqual(st, 200)
            self.assertIn('attachment; filename="io-asha.json"', khdrs.get('Content-Disposition', ''))
            self.assertIn('no-store', khdrs.get('Cache-Control', ''))
            cfg1 = json.loads(k1)
            self.assertTrue(cfg1['inferenceGatewayApiKey'].startswith('io-'))
            self.assertTrue(cfg1['managedMcpServers'][0]['url'].startswith(f'http://127.0.0.1:{self.port}/mcp/'))

            st, _, k2 = self.req('GET', '/app/join/keys', headers=cf_hdrs)
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(k2)['inferenceGatewayApiKey'], cfg1['inferenceGatewayApiKey'])

            # 5. Cookie from /app/join signs straight into /app/state AND /app/keys downloads the exact same config!
            st, _, st_raw = self.req('GET', '/app/state', headers={'Cookie': cookie})
            self.assertEqual(st, 200)
            st_obj = json.loads(st_raw)
            self.assertEqual(st_obj['user'], 'asha')
            self.assertEqual(st_obj['budget_usd'], 4.0)

            st, akhdrs, ak = self.req('GET', '/app/keys', headers={'Cookie': cookie})
            self.assertEqual(st, 200)
            self.assertIn('attachment; filename="io-asha.json"', akhdrs.get('Content-Disposition', ''))
            self.assertEqual(json.loads(ak)['inferenceGatewayApiKey'], cfg1['inferenceGatewayApiKey'])

            # 6. Same local-part email from another domain (asha@gmail.com) gets distinct username (asha2) & $2.50 budget
            cf_hdrs2 = {
                'Cf-Access-Authenticated-User-Email': 'asha@gmail.com',
                'Cf-Access-Jwt-Assertion': fake_jwt('asha@gmail.com'),
            }
            st, hdrs2, _ = self.req('GET', '/app/join', headers=cf_hdrs2)
            self.assertEqual(st, 200)
            cookie2 = hdrs2['Set-Cookie'].split(';', 1)[0]
            st_obj2 = json.loads(self.req('GET', '/app/state', headers={'Cookie': cookie2})[2])
            self.assertEqual(st_obj2['user'], 'asha2')
            self.assertEqual(st_obj2['budget_usd'], 2.5)
        finally:
            allow.unlink(missing_ok=True)

    def test_42_desktop_xml_attach_url_guard_and_web_resilience(self):
        """Desktop XML <file_path> attachment intercept, io_files direct upload_link, fake IO URL guard (preserving
        legitimate links like Wikipedia), and Web /app max_tokens + truncation notice + mid-stream state safety."""
        cfg_file = self.tmp / 'ravi.json'
        subprocess.run([PY, '-I', str(ROOT / 'gateway' / 'gateway.py'), 'event-config', 'ravi', '--out', str(cfg_file)],
                       env=self.env, check=True, capture_output=True)
        cfg = json.loads(cfg_file.read_text())
        key = cfg['inferenceGatewayApiKey']
        mcp_path = cfg['managedMcpServers'][0]['url'].split(str(self.port), 1)[1]

        # 1. Desktop <uploaded_files><file><file_path>.../foo.xlsx</file_path></file></uploaded_files> is intercepted
        #    BEFORE calling the model (both underscored filenames and filenames with spaces).
        sid = '99999999-aaaa-4bbb-8ccc-dddddddddddd'
        meta = {'user_id': json.dumps({'session_id': sid})}
        for fname in ('irrigation_grant_impact_2026.xlsx', 'Lipok Grant Data (2026).xlsx'):
            before = len(SENT)
            xml_msg = (f'<uploaded_files>\n<file><file_path>/sessions/abc/uploads/{fname}</file_path></file>\n'
                       f'</uploaded_files>\n\ni want a dashboard from this excel')
            s, _, r = self.req('POST', '/v1/messages', {
                'model': 'anthropic/claude-sonnet-5.5', 'max_tokens': 64, 'stream': False, 'metadata': meta,
                'messages': [{'role': 'user', 'content': xml_msg}],
            }, key)
            self.assertEqual(s, 200)
            self.assertEqual(len(SENT), before, f'Desktop XML attachment {fname} must short-circuit pre-model')
            txt = json.loads(r)['content'][0]['text']
            self.assertIn(fname, txt)
            self.assertIn(f'http://127.0.0.1:{self.port}/drop/ravi?t=', txt)
            self.assertIn(f'&s={sid}', txt)

        # 2. io_files returns upload_link (LINK_###) directly when no files are pinned to this session (no _url leak).
        s, _, raw_mcp = self.req('POST', mcp_path, {
            'jsonrpc': '2.0', 'id': 42, 'method': 'tools/call',
            'params': {'name': 'io_files', 'arguments': {}},
        })
        self.assertEqual(s, 200)
        files_res = json.loads(json.loads(raw_mcp)['result']['content'][0]['text'])
        self.assertEqual(files_res['datasets'], [])
        self.assertRegex(files_res.get('upload_link', ''), r'^LINK_\d+$')
        self.assertNotIn('_url', files_res)

        # 3. Fake IO URL guard catches https://io.stats.com/add/9f3a2c in BOTH SSE streaming (3-char chunks) and
        #    non-streaming JSON, replacing it with the real drop link while leaving Wikipedia 100% untouched.
        for stream in (True, False):
            s, _, r = self.req('POST', '/v1/messages', {
                'model': 'anthropic/claude-sonnet-5.5', 'max_tokens': 64, 'stream': stream, 'metadata': meta,
                'messages': [{'role': 'user', 'content': '__FAKE_IO_URL_TEST__'}],
            }, key)
            self.assertEqual(s, 200)
            if stream:
                parts = []
                for line in r.decode('utf-8').splitlines():
                    if line.startswith('data:'):
                        ev = json.loads(line[5:])
                        if ev.get('type') == 'content_block_delta':
                            parts.append(ev.get('delta', {}).get('text', ''))
                shown = ''.join(parts)
            else:
                shown = json.loads(r)['content'][0]['text']
            self.assertNotIn('io.stats.com', shown)
            self.assertIn(f'http://127.0.0.1:{self.port}/drop/ravi?t=', shown)
            self.assertIn('https://en.wikipedia.org/wiki/Drip_irrigation', shown)

        # 4. Unit-level check on make_url_sanitizer for fabricated own-host URLs vs legitimate links.
        sys.path.insert(0, str(ROOT / 'gateway'))
        import gateway as gwmod
        san = gwmod.make_url_sanitizer('https://silo.idli.cc/lockstock', 'LINK_099')
        self.assertEqual(san('Visit https://en.wikipedia.org/wiki/India for info.'),
                         'Visit https://en.wikipedia.org/wiki/India for info.')
        self.assertEqual(san('Open https://silo.idli.cc/lockstock/app anytime.'),
                         'Open https://silo.idli.cc/lockstock/app anytime.')
        self.assertEqual(san('Drop at **https://io.stats.com/add/9f3a2c**.'),
                         'Drop at **LINK_099**.')
        self.assertEqual(san('Drop at https://silo.idli.cc/lockstock/drop/fake?t=abc.'),
                         'Drop at LINK_099.')
        self.assertIn('link unavailable', san('Dashboard: https://silo.idli.cc/lockstock/m/ravi/fake/?t=123'))

        # 5. Web /app uses max_tokens=16384 for Large (masked), surfaces a clear notice on stop_reason=max_tokens,
        #    persists user+assistant cleanly without duplicates, and keeps live thread intact on modal close.
        st, hdrs, _ = self.req('POST', '/app/auth', {'key': key})
        self.assertEqual(st, 200)
        cookie = hdrs['Set-Cookie'].split(';', 1)[0]
        app_hdrs = {'Cookie': cookie, 'X-IO-App': '1', 'Content-Type': 'application/json'}
        _, _, app_html = self.req('GET', '/app', headers={'Cookie': cookie})
        self.assertIn(b'keepThread: BUSY', app_html)
        st, _, chat_raw = self.req('POST', '/app/chats', {'title': 'Truncate test'}, headers=app_hdrs)
        self.assertEqual(st, 200)
        cid = json.loads(chat_raw)['chat']['id']
        # Keep-alive regression: POST /app/chats with '{}' followed by GET /app/state on the SAME socket must return 200.
        kc = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            kc.request('POST', '/app/chats', body=b'{}', headers=app_hdrs)
            r1 = kc.getresponse(); r1.read()
            self.assertEqual(r1.status, 200)
            kc.request('GET', f'/app/state?chat={cid}', headers={'Cookie': cookie})
            r2 = kc.getresponse(); r2.read()
            self.assertEqual(r2.status, 200)
        finally:
            kc.close()
        st, _, sse = self.req('POST', '/app/chat', {
            'chat_id': cid, 'message': '__WEB_TRUNCATE_TEST__', 'model': 'deepseek/deepseek-v4.1-flash',
        }, headers=app_hdrs)
        self.assertEqual(st, 200)
        self.assertEqual(SENT[-1]['body']['max_tokens'], 32768)
        sse_txt = sse.decode('utf-8')
        self.assertIn('Now publishing the dashboard:', sse_txt)
        self.assertIn('cut short by the output limit', sse_txt)
        st, _, st_raw = self.req('GET', f'/app/state?chat={cid}', headers={'Cookie': cookie})
        self.assertEqual(st, 200)
        msgs = json.loads(st_raw)['chat']['messages']
        self.assertEqual([m['role'] for m in msgs], ['user', 'assistant'])
        self.assertEqual(msgs[0]['text'], '__WEB_TRUNCATE_TEST__')
        self.assertIn('cut short by the output limit', msgs[1]['text'])

        # 6. io_publish rejects broken HTML fetching non-existent ./data/summary.json when datasets=[]
        s, _, pub_raw = self.req('POST', mcp_path, {
            'jsonrpc': '2.0', 'id': 43, 'method': 'tools/call',
            'params': {'name': 'io_publish', 'arguments': {
                'title': 'Broken', 'html': '<script>fetch("./data/summary.json")</script>', 'datasets': [],
            }},
        })
        self.assertEqual(s, 200)
        pub_res = json.loads(json.loads(pub_raw)['result']['content'][0]['text'])
        self.assertIn('error', pub_res)
        self.assertIn('./data/', pub_res['error'])


class RepeatedHeadings(unittest.TestCase):
    def test_a_row_that_repeats_the_heading_is_dropped(self):
        sys.path.insert(0, str(ROOT / 'gateway'))
        import layout
        import pandas as pd
        f = pd.DataFrame([['A', '82', 'x'], ['School', 'Boys attendance (%).', ''], ['B', '77', 'y'],
                          ['School', '', ''], ['School', '60', '']],
                         columns=['School', 'Boys attendance (%)', 'Note'])
        f.attrs['sheet_rows'] = [2, 3, 4, 5, 6]
        g = layout.drop_repeated_headings(f)
        # row 3 repeats the heading (full stop and blanks ignored); row 5 has one cell only; row 6 has data
        self.assertEqual(g.attrs['sheet_rows'], [2, 4, 5, 6])
        self.assertEqual(list(g['School']), ['A', 'B', 'School', 'School'])


class SharedHostname(unittest.TestCase):
    def test_17_path_prefix_and_cloudflare_headers(self):
        """Behind https://<host>/lockstock: prefixed paths route, browser links keep the prefix, and each person's
        file carries the Cloudflare Access service token on model and MCP calls."""
        tmp = Path(tempfile.mkdtemp(prefix='lockstock-test-'))
        fake_port, port = free_port(), free_port()
        fake = ThreadingHTTPServer(('127.0.0.1', fake_port), Fake)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        (tmp / 'upstream.json').write_text(json.dumps({'api_key': 'UPSTREAM-SECRET'}))
        (tmp / 'cf.json').write_text(json.dumps({'client_id': 'ID.access', 'client_secret': 'CF-SECRET'}))
        env = {**os.environ, 'LOCKSTOCK_CONFIG': str(tmp / 'config'), 'LOCKSTOCK_DATA': str(tmp / 'data'),
               'LOCKSTOCK_UPSTREAM': f'http://127.0.0.1:{fake_port}', 'HOME': str(tmp),
               'LOCKSTOCK_UPSTREAM_KEY_FILE': str(tmp / 'upstream.json'), 'LOCKSTOCK_CF_ACCESS': str(tmp / 'cf.json'),
               'IDLI_SCANNER': f'http://127.0.0.1:{fake_port}/scan',
               'LOCKSTOCK_PUBLIC_URL': 'https://io.example.test/lockstock'}
        gwpy = str(ROOT / 'gateway' / 'gateway.py')
        subprocess.run([PY, '-I', gwpy, 'event-config', 'cara', '--out', str(tmp / 'cara.json')],
                       env=env, check=True, capture_output=True)
        cfg = json.loads((tmp / 'cara.json').read_text())
        cf = {'CF-Access-Client-Id': 'ID.access', 'CF-Access-Client-Secret': 'CF-SECRET'}
        self.assertEqual(cfg['inferenceGatewayBaseUrl'], 'https://io.example.test/lockstock')
        self.assertEqual(cfg['inferenceCustomHeaders'], cf)
        self.assertEqual(cfg['managedMcpServers'][0]['headers'], cf)
        self.assertTrue(cfg['managedMcpServers'][0]['url'].startswith('https://io.example.test/lockstock/mcp/'))
        proc = subprocess.Popen([PY, '-I', gwpy, 'serve', '--port', str(port)], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            def req(method, path, raw=None, headers=None):
                for _ in range(50):
                    try:
                        c = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
                        c.request(method, path, body=raw, headers=headers or {})
                        r = c.getresponse()
                        return r.status, dict(r.getheaders()), r.read()
                    except ConnectionRefusedError:
                        time.sleep(.2)
            self.assertEqual(req('GET', '/lockstock/health')[0], 200)
            self.assertEqual(req('GET', '/health')[0], 200)  # still answers unprefixed on 127.0.0.1
            self.assertEqual(req('GET', '/lockstockx/health')[0], 401)  # only the exact prefix is stripped
            mcp = cfg['managedMcpServers'][0]['url'].split('io.example.test', 1)[1]
            st, _, out = req('POST', mcp, json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params':
                             {'name': 'io_add_file', 'arguments': {}}}).encode(), {'Content-Type': 'application/json'})
            self.assertEqual(st, 200)
            t = json.loads((tmp / 'data' / 'cara' / 'workspace' / 'drop.json').read_text())['token']
            st, _, out = req('POST', f'/lockstock/drop/cara?t={t}', b'Name,Score\nAsha Rao,3\n', {'X-IO-Filename': 's.csv'})
            self.assertTrue(json.loads(out)['next'].startswith('/lockstock/consent/cara/'))
            # Prefixed /lockstock/app serves public shell and scopes cookie to /lockstock/app
            st, _, out = req('GET', '/lockstock/app')
            self.assertEqual(st, 200)
            self.assertIn(b'<title>IO</title>', out)
            st, hdrs, _ = req('POST', '/lockstock/app/auth', json.dumps({'key': cfg['inferenceGatewayApiKey']}).encode(),
                              {'Content-Type': 'application/json'})
            self.assertEqual(st, 200)
            self.assertIn('Path=/lockstock/app', hdrs.get('Set-Cookie', ''))
        finally:
            proc.terminate()
            proc.wait(5)
            fake.shutdown()
            shutil.rmtree(tmp, ignore_errors=True)



class UnsignedThinking(unittest.TestCase):
    def test_15_unsigned_thinking_is_dropped_signed_kept(self):
        import importlib.util
        sys.path.insert(0, str(ROOT / 'gateway'))
        spec = importlib.util.spec_from_file_location('gw', ROOT / 'gateway' / 'gateway.py')
        gw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gw)
        drop_unsigned_thinking = gw.drop_unsigned_thinking
        msgs = [{'role': 'user', 'content': 'hi'},
                {'role': 'assistant', 'content': [{'type': 'thinking', 'thinking': 'Ramesh Pawar…', 'signature': ''},
                                                  {'type': 'thinking', 'thinking': 'ok', 'signature': 'sig'},
                                                  {'type': 'text', 'text': 'NAME_001'}]},
                {'role': 'assistant', 'content': [{'type': 'thinking', 'thinking': 'x', 'signature': ''}]}]
        self.assertEqual(drop_unsigned_thinking(msgs), 2)
        self.assertEqual([b['type'] for b in msgs[1]['content']], ['thinking', 'text'])
        self.assertEqual(msgs[2]['content'], [{'type': 'text', 'text': '(thinking)'}])


class PassthroughMode(unittest.TestCase):
    def test_16_passthrough_keeps_names_write_tools_and_strips_deepseek_effort(self):
        tmp = Path(tempfile.mkdtemp(prefix='lockstock-pt-'))
        seen = []

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_POST(self):
                n = int(self.headers.get('Content-Length', '0') or 0)
                body = json.loads(self.rfile.read(n))
                seen.append({'path': self.path, 'headers': dict(self.headers), 'body': body})
                out = json.dumps({
                    'id': 'msg_pt_1', 'type': 'message', 'role': 'assistant', 'model': body['model'],
                    'content': [{'type': 'text', 'text': 'OK Asha Menon'}],
                    'stop_reason': 'end_turn', 'usage': {'input_tokens': 12, 'output_tokens': 5},
                }).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        up = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        port = free_port()
        (tmp / 'or.json').write_text(json.dumps({'api_key': 'sk-upstream-test'}))
        env = {**os.environ, 'LOCKSTOCK_CONFIG': str(tmp / 'cfg'), 'LOCKSTOCK_DATA': str(tmp / 'data'),
               'LOCKSTOCK_UPSTREAM_KEY_FILE': str(tmp / 'or.json'),
               'LOCKSTOCK_UPSTREAM': f'http://127.0.0.1:{up.server_address[1]}',
               'LOCKSTOCK_PUBLIC_URL': f'http://127.0.0.1:{port}',
               'LOCKSTOCK_ROUTES': json.dumps({'anthropic/claude-sonnet-5.5': 'deepseek/deepseek-v4.1-flash'})}
        gwpy = str(ROOT / 'gateway' / 'gateway.py')
        subprocess.run([PY, '-I', gwpy, 'event-config', 'witness_u', '--mode', 'passthrough', '--out', str(tmp / 'w.json')],
                       env=env, check=True, capture_output=True)
        cfg = json.loads((tmp / 'w.json').read_text())
        self.assertTrue(cfg['isClaudeCodeForDesktopEnabled'])
        self.assertFalse(cfg['autoModeEnabled'])
        self.assertNotIn('managedMcpServers', cfg)
        proc = subprocess.Popen([PY, '-I', gwpy, 'serve', '--port', str(port)], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            payload = {
                'model': 'anthropic/claude-sonnet-5.5', 'max_tokens': 64,
                'output_config': {'effort': 'medium'},
                'tools': [{'name': 'Write', 'input_schema': {'type': 'object'}},
                          {'name': 'Edit', 'input_schema': {'type': 'object'}}],
                'messages': [
                    {'role': 'user', 'content': 'Update issues.csv for Asha Menon'},
                    {'role': 'system', 'content': 'sys', 'output_config': {'effort': 'medium'}},
                ],
            }
            for _ in range(50):
                try:
                    c = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
                    c.request('POST', '/v1/messages', body=json.dumps(payload).encode(), headers={
                        'Authorization': 'Bearer ' + cfg['inferenceGatewayApiKey'],
                        'Content-Type': 'application/json',
                        'anthropic-beta': 'claude-code-20250219,per-turn-control-2026-07-01',
                    })
                    r = c.getresponse()
                    raw = r.read()
                    break
                except ConnectionRefusedError:
                    time.sleep(.2)
            self.assertEqual(r.status, 200)
            self.assertIn(b'Asha Menon', raw)
            self.assertEqual(len(seen), 1)
            sent = seen[0]['body']
            self.assertEqual(sent['model'], 'deepseek/deepseek-v4.1-flash')
            self.assertEqual([t['name'] for t in sent['tools']], ['Write', 'Edit'])
            self.assertIn('Asha Menon', sent['messages'][0]['content'])
            self.assertNotIn('output_config', sent)
            self.assertNotIn('output_config', sent['messages'][1])
            self.assertNotIn('per-turn-control-2026-07-01', seen[0]['headers'].get('anthropic-beta', ''))
        finally:
            proc.terminate()
            proc.wait(5)
            up.shutdown()
            shutil.rmtree(tmp, ignore_errors=True)

if __name__ == '__main__':
    unittest.main()
