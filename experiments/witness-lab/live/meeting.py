"""One-person pilot. Serve only on loopback, reached over SSH."""

import os, sys, io, wave, json, time, secrets, subprocess, traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread

lock = Lock()
from urllib.request import Request, urlopen
import numpy as np

BASE = Path(os.environ["WITNESS_HOME"])
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "buffalOS/call_center_assist"))
os.environ.update(
    HF_HOME="/mnt/seagate/silo/voice-robust/hf",
    HF_HUB_OFFLINE="1",
    ASR_ENGINE="parakeet-v3",
    ASR_PLACE_ENGINE="",
    VR_NEMO_CUDA_GRAPHS="0",
    TTS_VOICE="af_heart",
    TOKENIZERS_PARALLELISM="false",
)
from speech import Speech
import asr_engines

voice = Speech()
second = asr_engines.make("hf-whisper-turbo-gpu")
print("Speech ready")

from scipy.signal import resample_poly
from datetime import datetime
from zoneinfo import ZoneInfo
import tempfile, base64

cfg = json.loads((BASE / "io-stage-a.json").read_text())
sessions = {}
HOST = "127.0.0.1:8885"
OUT = os.getenv("WITNESS_OUT", "witness:Witness-Room-1/Live/transcripts")


def reply(history):
    data = dict(
        model=cfg["inferenceModels"][0],
        max_tokens=300,
        thinking={"type": "disabled"},
        messages=history,
        system="""You are Kavita, a colleague in a short spoken planning call in India.
Follow the speaker's actual topic. Speak in plain English. One or two sentences, under 30 words.
Be specific, help agree on a next step, who will do it and when. Ask at most one question.
If they change a detail, acknowledge it. Never invent who is present, prior agreements, or facts. If addressed by another name just continue planning. Never act outside this call.
No formatting, stage directions, abbreviations or digits. Say numbers as words.""",
    )
    req = Request(
        cfg["inferenceGatewayBaseUrl"] + "/v1/messages",
        json.dumps(data).encode(),
        {
            "Authorization": "Bearer " + cfg["inferenceGatewayApiKey"],
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        },
    )
    with urlopen(req, timeout=35) as r:
        return " ".join(
            i["text"] for i in json.load(r)["content"] if i["type"] == "text"
        ).strip()


def decode(blob):
    return subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-i",
            "pipe:0",
            "-t",
            "26",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "s16le",
            "pipe:1",
        ],
        input=blob,
        capture_output=True,
        timeout=10,
        check=True,
    ).stdout


def wav(pcm, rate=16000):
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(pcm)
    return f.getvalue()


def make_notes(name, texts):
    try:
        with tempfile.TemporaryDirectory(dir=BASE) as path:
            for filename, data in texts.items():
                (Path(path) / filename).write_bytes(data)
            subprocess.run(
                [sys.executable, Path(__file__).with_name("peer.py"), path],
                check=True,
                timeout=240,
            )
            subprocess.run(
                [
                    BASE / "rclone",
                    "--config",
                    BASE / "dropbox.conf",
                    "copyto",
                    Path(path) / "Kavita.md",
                    OUT.rsplit("/", 1)[0] + "/peer/" + name + ".md",
                ],
                check=True,
                timeout=90,
            )
    except Exception:
        traceback.print_exc()


def publish(s):
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        dest = OUT + "/" + s["id"]
        for name, clips, recognizer in [
            ("desk", s["desk"], second),
            ("call", s["call"], voice.asr),
        ]:
            text = [
                "Meeting "
                + s["id"]
                + " / "
                + name
                + " copy. Same call, different transcriber."
            ]
            recording = bytearray()
            for i, clip in enumerate(clips):
                sec = len(recording) // 32000
                line = recognizer.transcribe(
                    [np.frombuffer(clip, np.int16).astype(np.float32) / 32768]
                )[0]
                who = "Kavita" if i % 2 else "You"
                text.append(
                    f"[{sec // 60:02}:{sec % 60:02}] {who}: {line.strip() or '[unclear]'}"
                )
                recording.extend(clip + b"\0" * 9600)
            (Path(tmp) / (name + ".txt")).write_text("\n".join(text) + "\n")
            (Path(tmp) / (name + ".wav")).write_bytes(wav(recording))

        def run(*args):
            subprocess.run(
                [
                    BASE / "rclone",
                    "--config",
                    BASE / "dropbox.conf",
                    "--retries",
                    "2",
                    *args,
                ],
                check=True,
                timeout=120,
            )

        run("copy", tmp, dest)
        run("check", tmp, dest, "--one-way")
        flag = Path(tmp) / "READY.txt"
        flag.write_text(
            "Both copies are ready. These are two readings of one call, not separate witnesses."
        )
        run("copyto", flag, dest + "/READY.txt")
        texts = {p.name: p.read_bytes() for p in Path(tmp).glob("*.txt") if p != flag}
        Thread(target=make_notes, args=(s["id"], texts), daemon=True).start()


def handle(op, key, body):
    now = time.time()
    for k in list(sessions):
        if now - sessions[k]["seen"] > 1800:
            del sessions[k]
    if op == "start" and len(sessions) < 8:
        key = secrets.token_hex(16)
        stamp = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d_%H%M%S")
        sessions[key] = dict(
            id=stamp + "_" + key[:5], call=[], desk=[], history=[], seen=now
        )
        return dict(key=key)
    s = sessions.get(key)
    if not s:
        return dict(error="Please reload and start again.")
    s["seen"] = now
    if op == "turn" and len(s["call"]) < 24:
        mic = decode(body)
        words = voice.transcribe(mic)
        if not words:
            return dict(error="I missed that. Please speak again.")
        history = s["history"] + [dict(role="user", content=words)]
        line = reply(history)
        if not line:
            return dict(error="No reply came back. Try once more.")
        audio = voice.say(line)
        pcm = (
            resample_poly(np.frombuffer(audio, np.int16).astype(float), 2, 3)
            .clip(-32768, 32767)
            .astype(np.int16)
            .tobytes()
        )
        s["pending"] = (mic, pcm, history + [dict(role="assistant", content=line)])
        return dict(
            audio=base64.b64encode(wav(audio, 24000)).decode(), words=words, line=line
        )
    if op == "played" and "pending" in s:
        played = decode(body)
        mic, pcm, s["history"] = s.pop("pending")
        s["call"].extend([mic, pcm])
        s["desk"].extend([mic, played])
        return dict(turns=len(s["call"]) // 2)
    if op == "finish" and s["call"]:
        publish(s)
        del sessions[key]
        return dict(done=True)
    return dict(error="Finish the current conversation first.")


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") != HOST or self.path != "/":
            return self.send_error(404)
        self.send(
            (Path(__file__).with_name("index.html")).read_bytes(),
            "text/html; charset=utf-8",
        )

    def send(self, data, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if (
            self.headers.get("Origin") != "http://" + HOST
            or self.headers.get("Host") != HOST
        ):
            return self.send_error(403)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 <= size <= 4000000:
            return self.send_error(413)
        try:
            with lock:
                result = handle(
                    self.path[1:], self.headers.get("X-Call"), self.rfile.read(size)
                )
        except Exception:
            traceback.print_exc()
            result = dict(error="That did not go through. Please try again.")
        self.send(json.dumps(result).encode(), "application/json")


ThreadingHTTPServer(("127.0.0.1", 8885), Page).serve_forever()
