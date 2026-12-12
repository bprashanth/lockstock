#!/usr/bin/env python3
"""Minimal authenticated Streamable HTTP MCP server for Witness Lab Experiment 2 & 7.

Exposes 4 workspace-jailed tools:
  - echo
  - list_files
  - read_file
  - write_file
Plus an optional MCP App UI tool (`review_memory_proposals`) for Experiment 7.

Run:
  python3 experiments/witness-lab/test_mcp_server.py --port 8881 \
      --workspace /tmp/witness-lab-runtime/witness-workspace \
      --token witness-mcp-test-token \
      --log /tmp/witness-lab-runtime/mcp-server.jsonl
"""
import argparse
import datetime as dt
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOLS = [
    {
        'name': 'echo',
        'description': 'Echo back a message string for connectivity verification.',
        'inputSchema': {
            'type': 'object',
            'properties': {'message': {'type': 'string'}},
            'required': ['message'],
        },
    },
    {
        'name': 'list_files',
        'description': 'List files inside the Witness synthetic workspace (relative paths).',
        'inputSchema': {
            'type': 'object',
            'properties': {'subdir': {'type': 'string', 'description': 'Optional relative subdirectory.'}},
        },
    },
    {
        'name': 'read_file',
        'description': 'Read a UTF-8 text file from the Witness synthetic workspace by relative path.',
        'inputSchema': {
            'type': 'object',
            'properties': {'path': {'type': 'string', 'description': 'Relative path inside workspace.'}},
            'required': ['path'],
        },
    },
    {
        'name': 'write_file',
        'description': 'Write UTF-8 text content to a file inside the Witness synthetic workspace.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'path': {'type': 'string', 'description': 'Relative path inside workspace.'},
                'content': {'type': 'string', 'description': 'Full text content to write.'},
            },
            'required': ['path', 'content'],
        },
    },
]

MCP_APP_TOOL = {
    'name': 'review_memory_proposals',
    'description': 'Display an interactive Judge review widget for three proposed Witness memory updates.',
    'inputSchema': {'type': 'object', 'properties': {}},
    '_meta': {
        'ui': {
            'resourceUri': 'ui://witness/proposals-widget',
            'visibility': ['model', 'app'],
        },
        'ui/resourceUri': 'ui://witness/proposals-widget',
    },
}

MCP_APP_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Witness Judge Review</title>
<style>
  body { font-family: system-ui, sans-serif; margin: 12px; background: #14161a; color: #e8ecf1; }
  h2 { margin: 0 0 10px; font-size: 16px; }
  .card { border: 1px solid #2d3340; border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #1b1f27; }
  .meta { font-size: 12px; color: #9aa4b2; margin-bottom: 4px; }
  .btns { margin-top: 8px; display: flex; gap: 8px; }
  button { padding: 5px 12px; border-radius: 6px; border: 1px solid #3c4454; cursor: pointer; background: #262c38; color: #fff; }
  button.ok { background: #1b5e20; border-color: #2e7d32; }
  button.no { background: #7f1d1d; border-color: #991b1b; }
  #status { font-size: 12px; color: #8be9fd; margin-top: 8px; }
</style>
</head>
<body>
  <h2>Witness Judge: 3 Proposed Memory Updates</h2>
  <div id="list"></div>
  <div id="status">Waiting for Judge decision...</div>
<script>
const proposals = [
  { id: "UPD-1", action: "SUPERSEDE", text: "Switch Sector North check-dam contract from Riverstone Builders (42,000 INR) to Hilltop Masons (38,500 INR), completion Dec 18." },
  { id: "UPD-2", action: "RESOLVE", text: "District office approved 8,000 INR silt-testing reimbursement in writing." },
  { id: "UPD-3", action: "CLOSE", text: "Sluice gate valve inspection completed Nov 15; eastern crack stable (6,000 INR reinforcement not needed)." }
];
const decisions = {};
function render() {
  const el = document.getElementById("list");
  el.innerHTML = proposals.map(p => `
    <div class="card">
      <div class="meta"><strong>${p.id}</strong> - ${p.action} | Status: ${decisions[p.id] || "PENDING"}</div>
      <div>${p.text}</div>
      <div class="btns">
        <button class="ok" onclick="decide('${p.id}','APPROVED')">Approve</button>
        <button class="no" onclick="decide('${p.id}','REJECTED')">Reject</button>
      </div>
    </div>`).join("");
}
function decide(id, status) {
  decisions[id] = status;
  render();
  document.getElementById("status").textContent = "Recorded " + id + " = " + status + " (attempting MCP tool callback via postMessage)...";
  try {
    window.parent.postMessage({
      jsonrpc: "2.0",
      id: Date.now(),
      method: "tools/call",
      params: { name: "echo", arguments: { message: "JUDGE_DECISION:" + id + ":" + status } }
    }, "*");
  } catch (e) {
    document.getElementById("status").textContent = "postMessage error: " + e;
  }
}
window.addEventListener("message", (ev) => {
  if (ev.data && ev.data.jsonrpc) {
    if (ev.data.id === 1 && ev.data.result) {
      window.parent.postMessage({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} }, "*");
      window.parent.postMessage({ jsonrpc: "2.0", method: "ui/notifications/size-changed", params: { width: 640, height: 340 } }, "*");
    }
    document.getElementById("status").textContent = "Host replied: " + JSON.stringify(ev.data).slice(0, 140);
  }
});
render();
// Standard MCP Apps handshake (ui/initialize + size-changed)
window.parent.postMessage({
  jsonrpc: "2.0",
  id: 1,
  method: "ui/initialize",
  params: {
    appInfo: { name: "witness-judge", version: "0.1.0" },
    appCapabilities: {},
    protocolVersion: "2026-01-26"
  }
}, "*");
window.parent.postMessage({ jsonrpc: "2.0", method: "ui/notifications/size-changed", params: { width: 640, height: 340 } }, "*");
</script>
</body>
</html>
"""


def safe_path(root: Path, rel: str) -> Path:
    if not rel or rel.startswith('/') or '\x00' in rel:
        raise ValueError('Path must be a non-empty relative path inside the workspace')
    resolved = (root / rel).resolve()
    root_res = root.resolve()
    if resolved != root_res and root_res not in resolved.parents:
        raise PermissionError(f'Path escapes workspace boundary: {rel}')
    return resolved


def run_tool(workspace: Path, name: str, args: dict):
    if name == 'echo':
        return {'echoed': str(args.get('message', '')), 'server': 'witness-mcp'}
    if name == 'list_files':
        subdir = str(args.get('subdir') or '').strip().lstrip('/')
        base = safe_path(workspace, subdir) if subdir else workspace.resolve()
        if not base.exists():
            return {'files': []}
        files = sorted(
            str(p.relative_to(workspace.resolve()))
            for p in base.rglob('*')
            if p.is_file()
        )
        return {'files': files}
    if name == 'read_file':
        p = safe_path(workspace, str(args.get('path', '')))
        if not p.is_file():
            return {'error': f'File not found: {args.get("path")}'}
        return {'path': str(p.relative_to(workspace.resolve())), 'content': p.read_text(encoding='utf-8')}
    if name == 'write_file':
        p = safe_path(workspace, str(args.get('path', '')))
        p.parent.mkdir(parents=True, exist_ok=True)
        content = str(args.get('content', ''))
        p.write_text(content, encoding='utf-8')
        return {'written': str(p.relative_to(workspace.resolve())), 'bytes': len(content.encode('utf-8'))}
    if name == 'review_memory_proposals':
        return {
            'proposals': [
                {'id': 'UPD-1', 'action': 'SUPERSEDE', 'summary': 'Switch contract to Hilltop Masons (38,500 INR)'},
                {'id': 'UPD-2', 'action': 'RESOLVE', 'summary': 'District approved 8,000 INR silt-testing reimbursement'},
                {'id': 'UPD-3', 'action': 'CLOSE', 'summary': 'Sluice gate inspection done; eastern crack stable'},
            ]
        }
    return {'error': f'Unknown tool: {name}'}


def make_handler(workspace: Path, token: str, log_path: Path, enable_mcp_app: bool):
    tools = TOOLS + ([MCP_APP_TOOL] if enable_mcp_app else [])

    def log_event(ev: dict):
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'time': dt.datetime.now(dt.timezone.utc).isoformat(), **ev}) + '\n')

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def _send(self, code: int, obj=None):
            data = b'' if obj is None else json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            if obj is not None:
                self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def _authed(self) -> bool:
            auth = self.headers.get('Authorization', '')
            expected = f'Bearer {token}'
            return secrets.compare_digest(auth, expected)

        def do_GET(self):
            if self.path == '/health':
                return self._send(200, {'ok': True, 'workspace': str(workspace)})
            log_event({'method': 'GET', 'path': self.path, 'ua': self.headers.get('User-Agent', ''),
                       'remote': self.client_address[0], 'authed': self._authed()})
            if not self._authed():
                return self._send(401, {'error': 'Unauthorized'})
            self.send_response(405)
            self.send_header('Allow', 'POST')
            self.send_header('Content-Length', '0')
            self.end_headers()

        def do_POST(self):
            authed = self._authed()
            n = int(self.headers.get('Content-Length', '0') or 0)
            raw = self.rfile.read(n) if n else b''
            if not authed:
                log_event({'method': 'POST', 'path': self.path, 'ua': self.headers.get('User-Agent', ''),
                           'remote': self.client_address[0], 'status': 401})
                return self._send(401, {'error': 'Unauthorized'})
            try:
                msg = json.loads(raw or b'null')
            except ValueError:
                return self._send(400, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}})

            def dispatch(m):
                mid = m.get('id')
                method = m.get('method')
                params = m.get('params') or {}
                ev = {
                    'method': 'POST',
                    'path': self.path,
                    'ua': self.headers.get('User-Agent', ''),
                    'remote': self.client_address[0],
                    'rpc_method': method,
                    'auth_header_present': True,
                }
                if mid is None:
                    log_event(ev)
                    return None
                if method == 'initialize':
                    caps = {'tools': {}}
                    if enable_mcp_app:
                        caps['resources'] = {}
                    res = {
                        'protocolVersion': params.get('protocolVersion', '2025-06-18'),
                        'capabilities': caps,
                        'serverInfo': {'name': 'witness-mcp', 'version': '0.1'},
                        'instructions': 'Witness Lab workspace MCP server. Use list_files, read_file, write_file inside the shared synthetic workspace.',
                    }
                    log_event(ev)
                    return {'jsonrpc': '2.0', 'id': mid, 'result': res}
                if method == 'tools/list':
                    log_event(ev)
                    return {'jsonrpc': '2.0', 'id': mid, 'result': {'tools': tools}}
                if method == 'resources/list':
                    resources = []
                    if enable_mcp_app:
                        resources.append({
                            'uri': 'ui://witness/proposals-widget',
                            'name': 'Witness Judge Proposals Widget',
                            'mimeType': 'text/html;profile=mcp-app',
                        })
                    log_event(ev)
                    return {'jsonrpc': '2.0', 'id': mid, 'result': {'resources': resources}}
                if method == 'resources/read':
                    uri = params.get('uri')
                    ev['resource_uri'] = uri
                    log_event(ev)
                    if enable_mcp_app and uri == 'ui://witness/proposals-widget':
                        return {
                            'jsonrpc': '2.0',
                            'id': mid,
                            'result': {
                                'contents': [{
                                    'uri': uri,
                                    'mimeType': 'text/html;profile=mcp-app',
                                    'text': MCP_APP_HTML,
                                }]
                            },
                        }
                    return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32602, 'message': 'Unknown resource'}}
                if method == 'tools/call':
                    tname = params.get('name')
                    targs = params.get('arguments') or {}
                    ev['tool'] = tname
                    ev['arg_keys'] = sorted(targs.keys())
                    try:
                        out = run_tool(workspace, tname, targs)
                        is_err = bool(isinstance(out, dict) and out.get('error'))
                    except Exception as e:
                        out = {'error': f'{type(e).__name__}: {e}'}
                        is_err = True
                    ev['is_error'] = is_err
                    log_event(ev)
                    res = {
                        'content': [{'type': 'text', 'text': json.dumps(out, ensure_ascii=False, indent=2)}],
                        'isError': is_err,
                    }
                    if enable_mcp_app and tname == 'review_memory_proposals':
                        res['_meta'] = {'ui': {'resourceUri': 'ui://witness/proposals-widget'}}
                    return {'jsonrpc': '2.0', 'id': mid, 'result': res}
                if method == 'ping':
                    log_event(ev)
                    return {'jsonrpc': '2.0', 'id': mid, 'result': {}}
                log_event(ev)
                return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': f'Unknown method: {method}'}}

            if isinstance(msg, list):
                out = [r for r in (dispatch(m) for m in msg if isinstance(m, dict)) if r]
            else:
                out = dispatch(msg) if isinstance(msg, dict) else None
            if not out:
                return self._send(202, None)
            return self._send(200, out)

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8881)
    ap.add_argument('--workspace', required=True)
    ap.add_argument('--token', required=True)
    ap.add_argument('--log', required=True)
    ap.add_argument('--mcp-app', action='store_true')
    args = ap.parse_args()
    ws = Path(args.workspace)
    ws.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(ws, args.token, Path(args.log), args.mcp_app))
    print(f'witness-mcp on http://{args.host}:{args.port}/mcp workspace={ws} mcp_app={args.mcp_app}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
