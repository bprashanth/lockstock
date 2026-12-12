#!/usr/bin/env python3
"""Experiment 8: Small HTTPS browser audio recorder + DGX STT service (Whisper Large V3 Turbo).

Features tested:
  1. Self-signed HTTPS server (required for getUserMedia / getDisplayMedia outside localhost).
  2. Microphone capture (`getUserMedia`) via MediaRecorder streaming WebM/Opus chunks every 3s.
  3. Browser-tab audio capture (`getDisplayMedia`) feature detection + UI flow.
  4. Chunk-level idempotency & interruption recovery (`seq` numbers + retry queue on failure).
  5. Finalization via ffmpeg concat + GPU Whisper (`whisper-large-v3-turbo` local snapshot) with
     segment timestamps, saved directly into the shared Witness workspace (`transcripts/`).

Run:
  /home/beeps/.local/share/silo-voice/venv/bin/python experiments/witness-lab/exp8_stt_recorder.py \
      --port 8885 --workspace /tmp/witness-lab-runtime/witness-workspace
"""
import argparse
import datetime as dt
import json
import os
import ssl
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

MODEL_PATH = Path('/mnt/seagate/silo/voice-robust/models/whisper-large-v3-turbo')

HTML_PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Witness Journalist - Browser Recorder + DGX STT</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 780px; margin: 24px auto; background: #12151a; color: #e8ecf1; padding: 0 16px; }
  h1 { font-size: 20px; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; margin: 14px 0; }
  button { padding: 8px 14px; border-radius: 8px; border: 1px solid #394252; background: #222936; color: #fff; cursor: pointer; font-size: 14px; }
  button.primary { background: #1d4ed8; border-color: #2563eb; }
  button.danger { background: #991b1b; border-color: #b91c1c; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  .box { border: 1px solid #2a3140; border-radius: 8px; padding: 12px; background: #181c24; margin-top: 12px; }
  pre { white-space: pre-wrap; font-family: ui-monospace, monospace; font-size: 13px; margin: 0; }
  .meta { color: #9aa4b2; font-size: 13px; }
</style>
</head>
<body>
  <h1>Witness Journalist: Browser Audio Recorder -> DGX Whisper STT</h1>
  <div class="meta" id="caps">Checking browser capture capabilities...</div>
  <div class="row">
    <button id="btnMic" class="primary">Start Mic Recording</button>
    <button id="btnTab">Test Tab Audio (getDisplayMedia)</button>
    <button id="btnDrop">Simulate Drop on Next Chunk</button>
    <button id="btnStop" class="danger" disabled>Stop &amp; Transcribe</button>
  </div>
  <div class="box">
    <div class="meta">Status &amp; Chunk Log</div>
    <pre id="log">Idle.</pre>
  </div>
  <div class="box">
    <div class="meta">Final Timestamped Transcript (saved to Witness workspace)</div>
    <pre id="transcript">(none yet)</pre>
  </div>
<script>
let recorder = null;
let stream = null;
let sessionId = null;
let seq = 0;
let pendingQueue = [];
let uploading = false;
let simulateDropOnce = false;
let droppedSeqs = new Set();
let ackedSeqs = new Set();

function log(msg) {
  const el = document.getElementById('log');
  el.textContent += "\\n" + new Date().toISOString().slice(11,19) + " " + msg;
}

(function checkCaps() {
  const hasGUM = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  const hasGDM = !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);
  const hasMR = typeof MediaRecorder !== 'undefined';
  const secure = window.isSecureContext;
  document.getElementById('caps').textContent =
    `isSecureContext=${secure} | getUserMedia=${hasGUM} | getDisplayMedia=${hasGDM} | MediaRecorder=${hasMR}`;
})();

document.getElementById('btnDrop').onclick = () => {
  simulateDropOnce = true;
  log('Armed simulated transient drop on next chunk upload.');
};

async function flushQueue() {
  if (uploading) return;
  uploading = true;
  try {
    while (pendingQueue.length > 0) {
      const item = pendingQueue[0];
      const url = `/api/sessions/${sessionId}/chunk?seq=${item.seq}` + (item.failOnce ? '&fail_once=1' : '');
      item.failOnce = false;
      try {
        const res = await fetch(url, { method: 'POST', body: item.blob, headers: { 'Content-Type': 'audio/webm' } });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const j = await res.json();
        ackedSeqs.add(item.seq);
        pendingQueue.shift();
        log(`Chunk #${item.seq} acked (${j.bytes} bytes, duplicate=${j.duplicate})`);
      } catch (err) {
        log(`Chunk #${item.seq} failed (${err.message}); retrying in 500ms...`);
        await new Promise(r => setTimeout(r, 500));
      }
    }
  } finally {
    uploading = false;
  }
}

async function startCapture(mode) {
  const r = await fetch('/api/sessions', { method: 'POST' });
  const j = await r.json();
  sessionId = j.session_id;
  seq = 0;
  pendingQueue = [];
  ackedSeqs.clear();
  log(`Session ${sessionId} created (mode=${mode}).`);
  if (mode === 'mic') {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } else {
    stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
  }
  const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm';
  recorder = new MediaRecorder(stream, { mimeType: mime });
  recorder.ondataavailable = (ev) => {
    if (ev.data && ev.data.size > 0) {
      const thisSeq = seq++;
      const shouldDrop = simulateDropOnce;
      if (shouldDrop) simulateDropOnce = false;
      pendingQueue.push({ seq: thisSeq, blob: ev.data, failOnce: shouldDrop });
      flushQueue();
    }
  };
  recorder.start(2000);
  document.getElementById('btnMic').disabled = true;
  document.getElementById('btnTab').disabled = true;
  document.getElementById('btnStop').disabled = false;
  log(`Recording started (${mime}, 2s chunks).`);
}

document.getElementById('btnMic').onclick = () => startCapture('mic').catch(e => log('Mic error: ' + e));
document.getElementById('btnTab').onclick = () => startCapture('tab').catch(e => log('Tab capture error: ' + e));

document.getElementById('btnStop').onclick = async () => {
  document.getElementById('btnStop').disabled = true;
  if (recorder && recorder.state !== 'inactive') {
    await new Promise(resolve => {
      recorder.onstop = resolve;
      recorder.stop();
    });
  }
  if (stream) stream.getTracks().forEach(t => t.stop());
  // Wait for retry queue to drain completely
  while (pendingQueue.length > 0 || uploading) {
    await new Promise(r => setTimeout(r, 200));
  }
  log(`All ${ackedSeqs.size} chunks acked. Finalizing & transcribing on DGX GPU...`);
  const res = await fetch(`/api/sessions/${sessionId}/finalize`, { method: 'POST' });
  const j = await res.json();
  log(`Finalized in ${j.stt_elapsed_s}s -> saved to ${j.workspace_path}`);
  document.getElementById('transcript').textContent = j.transcript_text || JSON.stringify(j);
  document.getElementById('btnMic').disabled = false;
  document.getElementById('btnTab').disabled = false;
};
</script>
</body>
</html>
"""


class WhisperTranscriber:
    def __init__(self, model_path: Path):
        self.lock = threading.Lock()
        self.processor = WhisperProcessor.from_pretrained(str(model_path), local_files_only=True)
        self.model = WhisperForConditionalGeneration.from_pretrained(
            str(model_path),
            dtype=torch.float16,
            local_files_only=True,
        ).cuda().eval()

    def transcribe_wav_segments(self, wav_path: Path) -> list[dict]:
        # Convert to 16kHz mono float32 PCM via ffmpeg
        p = subprocess.run(
            ['ffmpeg', '-y', '-i', str(wav_path), '-ar', '16000', '-ac', '1', '-f', 'f32le', 'pipe:1'],
            capture_output=True, check=True,
        )
        audio = np.frombuffer(p.stdout, dtype=np.float32)
        dur = len(audio) / 16000.0
        # Chunk into 20s windows for clean timestamps on long recordings
        segments = []
        win = 20 * 16000
        with self.lock:
            for start_s in range(0, max(1, len(audio)), win):
                chunk = audio[start_s:start_s + win]
                if len(chunk) < 1600:
                    continue
                t0 = start_s / 16000.0
                t1 = min(dur, (start_s + len(chunk)) / 16000.0)
                feats = self.processor(chunk, sampling_rate=16000, return_tensors='pt').input_features.cuda().half()
                with torch.inference_mode():
                    ids = self.model.generate(feats, language='en', task='transcribe', max_new_tokens=220)
                text = self.processor.batch_decode(ids, skip_special_tokens=True)[0].strip()
                if text:
                    segments.append({'start_s': round(t0, 2), 'end_s': round(t1, 2), 'text': text})
        return segments


def ensure_self_signed_cert(cert_dir: Path) -> tuple[Path, Path]:
    cert_dir.mkdir(parents=True, exist_ok=True)
    cert, key = cert_dir / 'cert.pem', cert_dir / 'key.pem'
    if not (cert.exists() and key.exists()):
        subprocess.run([
            'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
            '-keyout', str(key), '-out', str(cert), '-days', '7',
            '-subj', '/CN=127.0.0.1',
            '-addext', 'subjectAltName=IP:127.0.0.1,DNS:localhost',
        ], check=True, capture_output=True)
    return cert, key


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8885)
    ap.add_argument('--workspace', required=True)
    ap.add_argument('--state-dir', default='/tmp/witness-lab-runtime/exp8-sessions')
    args = ap.parse_args()

    ws = Path(args.workspace)
    (ws / 'transcripts').mkdir(parents=True, exist_ok=True)
    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    cert, key = ensure_self_signed_cert(state_dir / 'tls')

    t_load = time.monotonic()
    asr = WhisperTranscriber(MODEL_PATH)
    print(f'Loaded Whisper Large V3 Turbo on CUDA in {time.monotonic()-t_load:.2f}s', flush=True)

    sessions = {}
    failed_once = set()
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *a):
            pass
        def _send(self, code, body, ctype='application/json'):
            data = body.encode('utf-8') if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            p = urlsplit(self.path).path
            if p == '/health':
                return self._send(200, {'ok': True, 'model': MODEL_PATH.name, 'cuda': torch.cuda.is_available()})
            if p == '/':
                return self._send(200, HTML_PAGE, 'text/html; charset=utf-8')
            return self._send(404, {'error': 'Not found'})

        def do_POST(self):
            u = urlsplit(self.path)
            parts = [x for x in u.path.split('/') if x]
            qs = parse_qs(u.query)
            if parts == ['api', 'sessions']:
                sid = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d_%H%M%S') + '_' + os.urandom(3).hex()
                sdir = state_dir / sid
                sdir.mkdir(parents=True, exist_ok=True)
                with lock:
                    sessions[sid] = {'dir': sdir, 'chunks': {}}
                return self._send(200, {'session_id': sid})
            if len(parts) == 4 and parts[0] == 'api' and parts[1] == 'sessions' and parts[3] == 'chunk':
                sid = parts[2]
                seq = int((qs.get('seq') or ['0'])[0])
                fail_once = (qs.get('fail_once') or ['0'])[0] == '1'
                n = int(self.headers.get('Content-Length', '0') or 0)
                raw = self.rfile.read(n) if n else b''
                if fail_once and (sid, seq) not in failed_once:
                    failed_once.add((sid, seq))
                    return self._send(503, {'error': 'Simulated transient drop for retry test'})
                with lock:
                    st = sessions.get(sid)
                    if not st:
                        return self._send(404, {'error': 'Unknown session'})
                    dup = seq in st['chunks']
                    if not dup:
                        cpath = st['dir'] / f'chunk_{seq:05d}.webm'
                        cpath.write_bytes(raw)
                        st['chunks'][seq] = cpath
                return self._send(200, {'ok': True, 'seq': seq, 'bytes': len(raw), 'duplicate': dup})
            if len(parts) == 4 and parts[0] == 'api' and parts[1] == 'sessions' and parts[3] == 'finalize':
                sid = parts[2]
                with lock:
                    st = sessions.get(sid)
                if not st:
                    return self._send(404, {'error': 'Unknown session'})
                # MediaRecorder produces a single WebM container split across sequential byte chunks -> concatenate raw bytes!
                merged = st['dir'] / 'merged.webm'
                with open(merged, 'wb') as out_f:
                    for seq in sorted(st['chunks'].keys()):
                        out_f.write(st['chunks'][seq].read_bytes())
                t0 = time.monotonic()
                segs = asr.transcribe_wav_segments(merged)
                stt_s = round(time.monotonic() - t0, 2)
                lines = [
                    f'# Recorded Meeting Transcript ({sid})',
                    f'Date: {dt.date.today().isoformat()}',
                    f'Chunks received: {len(st["chunks"])}',
                    '',
                ]
                for s in segs:
                    m0, s0 = divmod(int(s['start_s']), 60)
                    m1, s1 = divmod(int(s['end_s']), 60)
                    lines.append(f'[{m0:02d}:{s0:02d} - {m1:02d}:{s1:02d}] {s["text"]}')
                transcript_text = '\n'.join(lines) + '\n'
                out_rel = f'transcripts/recorded_{sid}.txt'
                (ws / out_rel).write_text(transcript_text, encoding='utf-8')
                return self._send(200, {
                    'ok': True,
                    'session_id': sid,
                    'chunks': len(st['chunks']),
                    'stt_elapsed_s': stt_s,
                    'workspace_path': out_rel,
                    'segments': segs,
                    'transcript_text': transcript_text,
                })
            return self._send(404, {'error': 'Not found'})

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    print(f'exp8 HTTPS recorder+STT on https://{args.host}:{args.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
