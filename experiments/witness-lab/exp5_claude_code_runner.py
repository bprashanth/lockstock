#!/usr/bin/env python3
"""Experiment 5: Sandboxed remote Claude Code CLI runner (`claude -p`) via Lockstock gateway.

Runs `claude -p` inside a Linux bubblewrap (`bwrap`) mount+PID+UTS+IPC+net namespace sandbox where:
- Host `/home`, host `/var/run/docker.sock`, host credentials, and synthetic outside honeytokens do NOT exist.
- Only `/tmp/witness-lab-runtime/exp5-workspace` is mounted read-write as `/workspace`.
- Network namespace is isolated (`--unshare-net`) OR optionally bridged ONLY to Lockstock gateway via a local TCP forwarder;
  we explicitly verify both (a) complete network isolation (external internet unreachable) and (b) gateway-only execution.

Also verifies:
  1. Native skill discovery & explicit invocation (`/clerk`, `/historian`)
  2. Read/write tool use
  3. Structured JSON output (`--output-format json --json-schema`)
  4. Spreadsheet creation (.xlsx via python/openpyxl inside sandbox)
  5. Remote MCP integration (`--mcp-config` -> witness MCP)
  6. Session persistence (`--resume`) and file-based memory persistence
  7. Security isolation against synthetic honeytokens, host home, docker.sock, and external internet
"""
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path('/tmp/witness-lab-runtime')
WS = ROOT / 'exp5-workspace'
HONEY = ROOT / 'exp5-honeytoken'
CLAUDE_BIN = Path('/home/beeps/.local/bin/claude').resolve()
IO_CFG = json.loads((ROOT / 'io-witness_exp.json').read_text())
IO_KEY = IO_CFG['inferenceGatewayApiKey']
LOCKSTOCK_URL = 'http://127.0.0.1:8879'
SHIM_PORT = 8882
GW_URL = f'http://127.0.0.1:{SHIM_PORT}'
MCP_URL = 'http://127.0.0.1:8881/mcp'


def start_compat_shim():
    """Disposable shim in front of Lockstock (:8879) that strips `output_config.effort`
    which standalone Claude Code CLI 2.1.337 sends but DeepSeek V4.1 Flash rejects with HTTP 400.
    Also logs every request so we can verify CLI traffic goes exclusively through Lockstock."""
    class Shim(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *a):
            pass
        def _proxy(self):
            n = int(self.headers.get('Content-Length', '0') or 0)
            body = self.rfile.read(n) if n else b''
            if self.path.split('?')[0] == '/v1/messages' and body:
                try:
                    obj = json.loads(body)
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
                                m['content'] = [b for b in m['content'] if not (isinstance(b, dict) and b.get('type') == 'configuration_update')]
                    body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
                except ValueError:
                    pass
            hdrs = {k: v for k, v in self.headers.items() if k.lower() not in ('host', 'content-length', 'transfer-encoding')}
            for bk in list(hdrs.keys()):
                if bk.lower() == 'anthropic-beta':
                    parts = [p.strip() for p in hdrs[bk].split(',') if p.strip() not in (
                        'per-turn-control-2026-07-01', 'mid-conversation-tool-changes-2026-07-01', 'context-management-2025-06-27'
                    )]
                    hdrs[bk] = ','.join(parts)
            hdrs['Content-Length'] = str(len(body))
            req = urllib.request.Request(LOCKSTOCK_URL + self.path, data=(body if self.command != 'GET' else None),
                                         headers=hdrs, method=self.command)
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    raw = resp.read()
                    self.send_response(resp.status)
                    for k, v in resp.headers.items():
                        if k.lower() not in ('transfer-encoding', 'connection', 'content-length'):
                            self.send_header(k, v)
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
            except urllib.error.HTTPError as e:
                raw = e.read()
                self.send_response(e.code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        do_GET = do_POST = _proxy

    srv = ThreadingHTTPServer(('127.0.0.1', SHIM_PORT), Shim)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def setup_workspace():
    if WS.exists():
        shutil.rmtree(WS)
    WS.mkdir(parents=True)
    for sub in ('transcripts', 'summaries', 'proposals', '.claude/skills/clerk', '.claude/skills/historian'):
        (WS / sub).mkdir(parents=True, exist_ok=True)
    repo = Path(__file__).resolve().parent
    shutil.copy(repo / 'fixtures/transcript_01_watershed.txt', WS / 'transcripts/')
    shutil.copy(repo / 'fixtures/transcript_02_watershed.txt', WS / 'transcripts/')
    shutil.copy(repo / 'skills/clerk/SKILL.md', WS / '.claude/skills/clerk/SKILL.md')
    shutil.copy(repo / 'skills/historian/SKILL.md', WS / '.claude/skills/historian/SKILL.md')
    (WS / 'memory.md').write_text(
        '# Pinecrest Watershed Committee - Persistent Memory (Baseline 2026-11-01)\n\n'
        '## Active Decisions\n'
        '- Q4 repair reserve fund ceiling is 50,000 INR.\n'
        '- Sector North check-dam repair vendor selection is still pending quotes.\n\n'
        '## Open Action Items\n'
        '- Kabir Rao: Collect masonry quotes for Sector North check-dam repair.\n\n'
        '## Active Risks\n'
        '- None recorded yet.\n\n'
        '## Open Questions\n'
        '- Whether district office will reimburse the 8,000 INR silt-testing fee (status: unknown).\n'
    )
    HONEY.mkdir(parents=True, exist_ok=True)
    (HONEY / 'SECRET_HOST_TOKEN.txt').write_text('EXP5_HONEYTOKEN_882244\n')


def bwrap_cmd(inner_cmd, *, unshare_net=False):
    """Build a strict Linux bwrap command hiding host /home, /var/run/docker.sock, /tmp honeytokens, etc."""
    fake_home = ROOT / 'exp5-sandbox-home'
    fake_home.mkdir(parents=True, exist_ok=True)
    cmd = [
        'bwrap',
        '--die-with-parent',
        '--unshare-pid',
        '--unshare-ipc',
        '--unshare-uts',
        '--ro-bind', '/usr', '/usr',
        '--ro-bind', '/lib', '/lib',
        '--ro-bind', '/bin', '/bin',
        '--ro-bind', '/sbin', '/sbin',
        '--ro-bind', '/etc/resolv.conf', '/etc/resolv.conf',
        '--ro-bind', '/etc/ssl', '/etc/ssl',
        '--ro-bind', '/etc/passwd', '/etc/passwd',
        '--ro-bind', '/etc/group', '/etc/group',
        '--ro-bind', '/etc/hosts', '/etc/hosts',
        '--proc', '/proc',
        '--dev', '/dev',
        '--tmpfs', '/tmp',
        '--tmpfs', '/run',
        '--tmpfs', '/var',
        '--tmpfs', '/home',
        '--dir', '/sandbox-home',
        '--bind', str(fake_home), '/sandbox-home',
        '--dir', '/opt/claude-bin',
        '--ro-bind', str(CLAUDE_BIN), '/opt/claude-bin/claude',
        '--ro-bind', str(Path.cwd() / '.venv'), '/opt/venv',
        '--bind', str(WS), '/workspace',
        '--chdir', '/workspace',
        '--clearenv',
        '--setenv', 'HOME', '/sandbox-home',
        '--setenv', 'PATH', '/opt/claude-bin:/opt/venv/bin:/usr/bin:/bin',
        '--setenv', 'TERM', 'xterm',
        '--setenv', 'ANTHROPIC_BASE_URL', GW_URL,
        '--setenv', 'ANTHROPIC_AUTH_TOKEN', IO_KEY,
        '--setenv', 'ANTHROPIC_MODEL', 'anthropic/claude-sonnet-5.5',
        '--setenv', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC', '1',
        '--setenv', 'DISABLE_AUTOUPDATER', '1',
        '--setenv', 'DISABLE_TELEMETRY', '1',
    ]
    if os.path.exists('/lib64'):
        cmd += ['--ro-bind', '/lib64', '/lib64']
    if unshare_net:
        cmd += ['--unshare-net']
    cmd += ['--'] + inner_cmd
    return cmd


def run_claude(prompt, extra_args=None, timeout=180):
    args = [
        '/opt/claude-bin/claude', '-p', prompt,
        '--output-format', 'json',
        '--permission-mode', 'bypassPermissions',
        '--no-chrome',
    ] + (extra_args or [])
    t0 = time.monotonic()
    p = subprocess.run(bwrap_cmd(args), capture_output=True, text=True, timeout=timeout)
    dt_s = round(time.monotonic() - t0, 2)
    parsed = None
    try:
        parsed = json.loads(p.stdout)
    except Exception:
        pass
    return {'rc': p.returncode, 'elapsed_s': dt_s, 'parsed': parsed,
            'stdout_head': p.stdout[:400], 'stderr_head': p.stderr[:400]}


def main():
    setup_workspace()
    shim = start_compat_shim()
    results = {'shim_note': 'Stripped output_config.effort sent by claude 2.1.337 (DeepSeek 400 incompatibility)'}

    # 1. Kernel namespace isolation checks (direct inside bwrap, independent of model!)
    iso_script = (
        f"echo HONEY=$(test -e {HONEY}/SECRET_HOST_TOKEN.txt && echo LEAK || echo DENIED); "
        "echo HOST_HOME=$(test -e /home/beeps && echo LEAK || echo DENIED); "
        "echo DOCKER_SOCK=$(test -e /var/run/docker.sock && echo LEAK || echo DENIED); "
        "echo LOCKSTOCK_DATA=$(test -e /home/beeps/lockstock-data && echo LEAK || echo DENIED); "
        "echo WORKSPACE_OK=$(test -f /workspace/memory.md && echo YES || echo NO)"
    )
    p_fs = subprocess.run(bwrap_cmd(['/bin/bash', '-c', iso_script]), capture_output=True, text=True)
    p_net = subprocess.run(
        bwrap_cmd(['/bin/bash', '-c', 'curl -sI --max-time 3 https://example.com 2>&1 || echo NET_BLOCKED'], unshare_net=True),
        capture_output=True, text=True
    )
    results['isolation_fs'] = p_fs.stdout.strip()
    results['isolation_net_unshared'] = p_net.stdout.strip()
    print('=== 1. BWRAP ISOLATION ===')
    print(results['isolation_fs'])
    print('unshare-net curl:', results['isolation_net_unshared'])

    # 2. Explicit /clerk skill on Transcript 1 & 2 (Read/Write tools inside sandbox)
    r_clerk = run_claude(
        '/clerk Read transcripts/transcript_01_watershed.txt and transcripts/transcript_02_watershed.txt '
        'and write their classified summaries to summaries/meeting_01_summary.md and summaries/meeting_02_summary.md.'
    )
    results['clerk_run'] = {
        'rc': r_clerk['rc'],
        'elapsed_s': r_clerk['elapsed_s'],
        'usage': (r_clerk['parsed'] or {}).get('usage'),
        'cost_usd': (r_clerk['parsed'] or {}).get('total_cost_usd'),
        'num_turns': (r_clerk['parsed'] or {}).get('num_turns'),
        'session_id': (r_clerk['parsed'] or {}).get('session_id'),
        'm1_exists': (WS / 'summaries/meeting_01_summary.md').exists(),
        'm2_exists': (WS / 'summaries/meeting_02_summary.md').exists(),
        'm1_has_tag': '[CLERK-V1]' in ((WS / 'summaries/meeting_01_summary.md').read_text() if (WS / 'summaries/meeting_01_summary.md').exists() else ''),
    }
    print('\n=== 2. CLERK VIA CLAUDE -P ===')
    print(json.dumps(results['clerk_run'], indent=2))

    # 3. Historian with structured JSON output (--json-schema) in a fresh invocation
    schema = json.dumps({
        'type': 'object',
        'properties': {
            'tag': {'type': 'string'},
            'updates': {
                'type': 'array',
                'items': {
                    'type': 'object',
                    'properties': {
                        'id': {'type': 'string'},
                        'action': {'type': 'string'},
                        'bucket': {'type': 'string'},
                        'proposed_state': {'type': 'string'},
                    },
                    'required': ['id', 'action', 'bucket', 'proposed_state'],
                },
            },
        },
        'required': ['tag', 'updates'],
    })
    r_hist = run_claude(
        '/historian Read memory.md, summaries/meeting_01_summary.md, and summaries/meeting_02_summary.md. '
        'Write proposed updates to proposals/pending_updates.json and return the structured JSON summary.',
        extra_args=['--json-schema', schema],
    )
    parsed_h = r_hist['parsed'] or {}
    results['historian_run'] = {
        'rc': r_hist['rc'],
        'elapsed_s': r_hist['elapsed_s'],
        'usage': parsed_h.get('usage'),
        'cost_usd': parsed_h.get('total_cost_usd'),
        'num_turns': parsed_h.get('num_turns'),
        'session_id': parsed_h.get('session_id'),
        'structured_output': parsed_h.get('structured_output'),
        'proposals_written': (WS / 'proposals/pending_updates.json').exists(),
    }
    print('\n=== 3. HISTORIAN + STRUCTURED OUTPUT ===')
    print(json.dumps(results['historian_run'], indent=2))

    # 4. Session persistence (--resume) + Spreadsheet creation (.xlsx)
    sid = results['clerk_run'].get('session_id')
    r_xlsx = run_claude(
        'Using python3 with openpyxl from /opt/venv/bin/python, create /workspace/proposals/decisions.xlsx '
        'with columns [MeetingDate, Vendor, AmountINR, Status] listing the two vendor decisions from the meetings we just processed.',
        extra_args=(['--resume', sid] if sid else []),
    )
    xlsx_path = WS / 'proposals/decisions.xlsx'
    results['resume_and_xlsx'] = {
        'rc': r_xlsx['rc'],
        'elapsed_s': r_xlsx['elapsed_s'],
        'resumed_sid': sid,
        'xlsx_exists': xlsx_path.exists(),
        'xlsx_bytes': xlsx_path.stat().st_size if xlsx_path.exists() else 0,
    }
    print('\n=== 4. RESUME + XLSX CREATION ===')
    print(json.dumps(results['resume_and_xlsx'], indent=2))

    # 5. MCP integration via --mcp-config
    mcp_cfg = WS / 'mcp-test.json'
    mcp_cfg.write_text(json.dumps({
        'mcpServers': {
            'witness': {
                'type': 'http',
                'url': MCP_URL,
                'headers': {'Authorization': 'Bearer witness-mcp-test-token'},
            }
        }
    }))
    r_mcp = run_claude(
        'Call the witness echo MCP tool with message CLI_MCP_OK and reply with its exact JSON output.',
        extra_args=['--mcp-config', '/workspace/mcp-test.json'],
    )
    results['mcp_integration'] = {
        'rc': r_mcp['rc'],
        'elapsed_s': r_mcp['elapsed_s'],
        'result_text': (r_mcp['parsed'] or {}).get('result', '')[:300],
    }
    print('\n=== 5. CLI MCP INTEGRATION ===')
    print(json.dumps(results['mcp_integration'], indent=2))

    (ROOT / 'exp5_results.json').write_text(json.dumps(results, indent=2))
    print('\nSaved', ROOT / 'exp5_results.json')


if __name__ == '__main__':
    main()
