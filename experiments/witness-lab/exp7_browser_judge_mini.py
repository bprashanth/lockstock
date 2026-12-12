#!/usr/bin/env python3
"""Experiment 7B: Simple browser-hosted Judge review mini (alternative to MCP Apps).

Reads pending updates from the Witness workspace, displays an interactive Approve/Reject UI,
and appends Judge-approved changes to memory.md (zero Anthropic external domains required).
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Witness Judge Mini (Browser-Hosted)</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 720px; margin: 24px auto; background: #12151a; color: #e8ecf1; padding: 0 16px; }
  h1 { font-size: 20px; }
  .card { border: 1px solid #2b3240; border-radius: 8px; padding: 12px 14px; margin: 12px 0; background: #191e26; }
  .meta { font-size: 12px; color: #9aa4b2; margin-bottom: 6px; }
  .btns { margin-top: 10px; display: flex; gap: 8px; }
  button { padding: 6px 14px; border-radius: 6px; border: 1px solid #3c4454; cursor: pointer; background: #262c38; color: #fff; }
  button.ok { background: #1b5e20; border-color: #2e7d32; }
  button.no { background: #7f1d1d; border-color: #991b1b; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; margin-left: 6px; }
  .APPROVED { background: #14532d; color: #86efac; }
  .REJECTED { background: #450a0a; color: #fca5a5; }
  .PENDING { background: #1e293b; color: #cbd5e1; }
  pre { background: #0d1015; border: 1px solid #262c38; padding: 10px; border-radius: 6px; white-space: pre-wrap; font-size: 12px; }
</style>
</head>
<body>
  <h1>Witness Judge Review Mini (Local / Silo Hosted)</h1>
  <div id="cards">Loading...</div>
  <h3>Committed Persistent Memory (memory.md)</h3>
  <pre id="mem"></pre>
<script>
async function load() {
  const r = await fetch('/api/state');
  const d = await r.json();
  document.getElementById('cards').innerHTML = d.proposals.map(p => `
    <div class="card" id="card-${p.id}">
      <div class="meta"><strong>${p.id}</strong> - ${p.action} (${p.bucket}) <span class="badge ${p.status}">${p.status}</span></div>
      <div>${p.proposed_state}</div>
      <div class="btns">
        <button class="ok" id="ok-${p.id}" onclick="decide('${p.id}','APPROVED')">Approve &amp; Commit</button>
        <button class="no" id="no-${p.id}" onclick="decide('${p.id}','REJECTED')">Reject</button>
      </div>
    </div>`).join('');
  document.getElementById('mem').textContent = d.memory;
}
async function decide(id, status) {
  await fetch('/api/decide', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id, status})
  });
  await load();
}
load();
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8884)
    ap.add_argument('--workspace', required=True)
    args = ap.parse_args()
    ws = Path(args.workspace)
    proposals = [
        {'id': 'UPD-1', 'action': 'SUPERSEDE', 'bucket': 'Decision', 'status': 'PENDING',
         'proposed_state': 'Switch Sector North check-dam contract to Hilltop Masons at 38,500 INR (completion Dec 18).'},
        {'id': 'UPD-2', 'action': 'RESOLVE', 'bucket': 'Open Question', 'status': 'PENDING',
         'proposed_state': 'District office approved 8,000 INR silt-testing reimbursement in writing.'},
        {'id': 'UPD-3', 'action': 'CLOSE', 'bucket': 'Risk', 'status': 'PENDING',
         'proposed_state': 'Eastern crack stable; 6,000 INR steel reinforcement not needed unless heavy December rain.'},
    ]

    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *a):
            pass
        def _send(self, code, body, ctype='application/json'):
            raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            if self.path == '/':
                return self._send(200, HTML, 'text/html; charset=utf-8')
            if self.path == '/api/state':
                mem = (ws / 'memory.md').read_text(encoding='utf-8') if (ws / 'memory.md').exists() else ''
                return self._send(200, {'proposals': proposals, 'memory': mem})
            return self._send(404, {'error': 'Not found'})
        def do_POST(self):
            if self.path == '/api/decide':
                n = int(self.headers.get('Content-Length', '0') or 0)
                body = json.loads(self.rfile.read(n))
                for p in proposals:
                    if p['id'] == body.get('id'):
                        p['status'] = body['status']
                        if body['status'] == 'APPROVED':
                            with open(ws / 'memory.md', 'a', encoding='utf-8') as f:
                                f.write(f"\n- [Judge Approved {p['id']} ({p['action']})] {p['proposed_state']}\n")
                return self._send(200, {'ok': True})
            return self._send(404, {'error': 'Not found'})

    srv = ThreadingHTTPServer(('127.0.0.1', args.port), H)
    print(f'exp7b browser Judge mini on http://127.0.0.1:{args.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
