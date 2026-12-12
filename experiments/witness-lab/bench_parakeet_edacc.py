#!/usr/bin/env python3
"""Benchmark Parakeet-TDT-0.6B-v3 vs Whisper-large-v3-turbo vs Whisper-large-v3
on ALL 180 real Indian-English human audio clips from EDACC (60 clean, 60 gsm, 60 farm_phone),
plus transcribe multi-account stitched conversations (real EDACC-C05, EDACC-C36, and Pinecrest M1/M2)
for the new Reconciler Clerk -> Thematic Report Historian benchmark.

Run with silo-voice venv:
  /home/beeps/.local/share/silo-voice/venv/bin/python -u experiments/witness-lab/bench_parakeet_edacc.py
"""
import json
import re
import shutil
import statistics
import subprocess
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

CORPUS_DIR = Path('/mnt/seagate/silo/voice-robust/corpus')
MODELS_DIR = Path('/mnt/seagate/silo/voice-robust/models')
OUT_ROOT = Path('/tmp/witness-lab-runtime/bench/parakeet_v2')
SAMPLE_AUDIO_DIR = OUT_ROOT / 'audio'


def norm_words(s: str) -> list[str]:
    s = s.lower()
    s = re.sub(r"[^a-z0-9'\s]", ' ', s)
    return [w for w in s.split() if w]


def edit_distance(r: list[str], h: list[str]) -> int:
    dp = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, dp[0] = dp[0], i
        for j, hw in enumerate(h, 1):
            cur = dp[j]
            dp[j] = prev if rw == hw else 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return dp[-1]


def clip_wer(ref: str, hyp: str) -> float:
    r, h = norm_words(ref), norm_words(hyp)
    if not r:
        return 0.0
    return round(edit_distance(r, h) / len(r), 4)


def load_audio_16k(wav_path: Path) -> np.ndarray:
    p = subprocess.run(
        ['ffmpeg', '-y', '-i', str(wav_path), '-ar', '16000', '-ac', '1', '-f', 'f32le', 'pipe:1'],
        capture_output=True, check=True,
    )
    return np.frombuffer(p.stdout, dtype=np.float32)


def run_whisper_model(model_name: str, wav_paths: list[Path]) -> dict:
    mpath = str(MODELS_DIR / model_name)
    t_load = time.monotonic()
    proc = WhisperProcessor.from_pretrained(mpath, local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(
        mpath, dtype=torch.float16, local_files_only=True
    ).cuda().eval()
    load_s = round(time.monotonic() - t_load, 2)
    print(f'[{model_name}] loaded in {load_s}s; transcribing {len(wav_paths)} files...', flush=True)

    results = {}
    for wp in wav_paths:
        audio = load_audio_16k(wp)
        dur = len(audio) / 16000.0
        t0 = time.monotonic()
        segs = []
        win = 22 * 16000
        for s in range(0, max(1, len(audio)), win):
            chunk = audio[s:s + win]
            if len(chunk) < 1600:
                continue
            feats = proc(chunk, sampling_rate=16000, return_tensors='pt').input_features.cuda().half()
            with torch.inference_mode():
                ids = model.generate(feats, language='en', task='transcribe', max_new_tokens=240)
            txt = proc.batch_decode(ids, skip_special_tokens=True)[0].strip()
            if txt:
                segs.append({'start_s': round(s / 16000.0, 2), 'end_s': round(min(dur, (s + len(chunk)) / 16000.0), 2), 'text': txt})
        dt = time.monotonic() - t0
        results[str(wp)] = {
            'text': ' '.join(x['text'] for x in segs),
            'segments': segs,
            'elapsed_ms': round(dt * 1000.0, 1),
            'duration_s': round(dur, 2),
        }
    del model
    torch.cuda.empty_cache()
    return {'load_s': load_s, 'results': results}


def run_parakeet_v3(wav_paths: list[Path]) -> dict:
    import nemo.collections.asr as nemo_asr

    nemo_file = str(MODELS_DIR / 'parakeet-tdt-0.6b-v3/parakeet-tdt-0.6b-v3.nemo')
    t_load = time.monotonic()
    asr = nemo_asr.models.ASRModel.restore_from(nemo_file, map_location='cuda')
    asr.eval()
    load_s = round(time.monotonic() - t_load, 2)
    print(f'[parakeet-tdt-0.6b-v3] loaded in {load_s}s; transcribing {len(wav_paths)} files...', flush=True)

    results = {}
    tmp_chunk = OUT_ROOT / '_tmp_chunk.wav'
    for wp in wav_paths:
        audio = load_audio_16k(wp)
        dur = len(audio) / 16000.0
        t0 = time.monotonic()
        segs = []
        # Parakeet TDT handles long audio easily; chunk at 30s for clean timestamps
        if dur <= 35.0:
            out = asr.transcribe([str(wp)], verbose=False)
            txt = (out[0].text if hasattr(out[0], 'text') else str(out[0])).strip()
            segs.append({'start_s': 0.0, 'end_s': round(dur, 2), 'text': txt})
        else:
            win = 30 * 16000
            for s in range(0, len(audio), win):
                chunk = audio[s:s + win]
                if len(chunk) < 1600:
                    continue
                sf.write(tmp_chunk, chunk, 16000)
                out = asr.transcribe([str(tmp_chunk)], verbose=False)
                txt = (out[0].text if hasattr(out[0], 'text') else str(out[0])).strip()
                if txt:
                    segs.append({'start_s': round(s / 16000.0, 2), 'end_s': round(min(dur, (s + len(chunk)) / 16000.0), 2), 'text': txt})
        dt = time.monotonic() - t0
        results[str(wp)] = {
            'text': ' '.join(x['text'] for x in segs),
            'segments': segs,
            'elapsed_ms': round(dt * 1000.0, 1),
            'duration_s': round(dur, 2),
        }
    tmp_chunk.unlink(missing_ok=True)
    del asr
    torch.cuda.empty_cache()
    return {'load_s': load_s, 'results': results}


def stitch_edacc_conversations(edacc_rows: list[dict]) -> list[dict]:
    """Stitch the first 8 utterances of real EDACC-C05 and EDACC-C36 across clean, gsm, and farm_phone."""
    by_conv = {'EDACC-C05': [], 'EDACC-C36': []}
    seen = set()
    for r in edacc_rows:
        if r['condition'] != 'clean':
            continue
        conv = r['speaker'].rsplit('-', 1)[0]
        if conv in by_conv and r['utt'] not in seen and len(by_conv[conv]) < 8:
            by_conv[conv].append(r)
            seen.add(r['utt'])

    stitched = []
    pause = np.zeros(int(16000 * 0.4), dtype=np.float32)
    for conv_id, utts in by_conv.items():
        ref_text = ' '.join(u['text'] for u in utts)
        rec_paths = {}
        for cond, role in (('clean', 'userA_clean'), ('gsm', 'userB_gsm'), ('farm_phone', 'userC_noisy')):
            chunks = []
            for u in utts:
                wp = CORPUS_DIR / 'wav' / f"{u['utt']}.{cond}.wav"
                chunks.append(load_audio_16k(wp))
                chunks.append(pause)
            full = np.concatenate(chunks)
            out_wav = SAMPLE_AUDIO_DIR / f'{conv_id.lower()}_{role}.wav'
            sf.write(out_wav, full, 16000)
            rec_paths[role] = str(out_wav)
        stitched.append({
            'id': conv_id.lower(),
            'title': f'Real Human EDACC Conversation ({conv_id})',
            'date': '2026-11-18' if conv_id == 'EDACC-C05' else '2026-11-25',
            'utterance_count': len(utts),
            'reference_text': ref_text,
            'recordings': rec_paths,
        })
    return stitched


def make_gsm_variant(src_wav: Path, dst_wav: Path):
    """Simulate a third participant recording via compressed phone/Zoom audio."""
    subprocess.run([
        'ffmpeg', '-y', '-i', str(src_wav),
        '-filter_complex',
        'anoisesrc=color=white:amplitude=0.006:sample_rate=16000[n];'
        '[0:a]aresample=16000,highpass=f=300,lowpass=f=3100,compand=attacks=0.05:decays=0.2:points=-80/-80|-30/-12|0/-3[s];'
        '[s][n]amix=inputs=2:duration=first:dropout_transition=0[out]',
        '-map', '[out]', '-ar', '16000', '-ac', '1', str(dst_wav),
    ], check=True, capture_output=True)


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    SAMPLE_AUDIO_DIR.mkdir(parents=True, exist_ok=True)

    manifest_rows = [json.loads(l) for l in (CORPUS_DIR / 'manifest.jsonl').read_text().splitlines() if l.strip()]
    edacc_rows = [r for r in manifest_rows if r['source'] == 'edacc' and r['condition'] in ('clean', 'gsm', 'farm_phone')]

    edacc_wavs = [CORPUS_DIR / 'wav' / f"{r['id']}.wav" for r in edacc_rows]
    stitched_edacc = stitch_edacc_conversations(edacc_rows)

    # Also prepare 3-account Pinecrest meeting audio (clean, userB noisy, userC compressed)
    pinecrest_dir = Path('/tmp/witness-lab-runtime/bench/audio')
    pinecrest_meetings = []
    for mid, dt, title in (
        ('m1_scripted', '2026-11-10', 'Pinecrest Watershed Committee Monthly Review'),
        ('m2_scripted', '2026-11-24', 'Pinecrest Watershed Committee Biweekly Check-in'),
    ):
        w_a = pinecrest_dir / f'{mid}.wav'
        w_b = pinecrest_dir / f'{mid}_userB.wav'
        w_c = SAMPLE_AUDIO_DIR / f'{mid}_userC_gsm.wav'
        make_gsm_variant(w_a, w_c)
        pinecrest_meetings.append({
            'id': mid, 'date': dt, 'title': title,
            'recordings': {
                'userA_clean': str(w_a),
                'userB_noisy': str(w_b),
                'userC_gsm': str(w_c),
            },
        })

    extra_wavs = []
    for item in stitched_edacc + pinecrest_meetings:
        for wp in item['recordings'].values():
            extra_wavs.append(Path(wp))

    all_wavs = list(dict.fromkeys(edacc_wavs + extra_wavs))
    print(f'Total audio files to transcribe per model: {len(all_wavs)} (180 EDACC clips + {len(extra_wavs)} stitched/meeting files)', flush=True)

    models_out = {}
    models_out['parakeet-tdt-0.6b-v3'] = run_parakeet_v3(all_wavs)
    models_out['whisper-large-v3-turbo'] = run_whisper_model('whisper-large-v3-turbo', all_wavs)
    models_out['whisper-large-v3'] = run_whisper_model('whisper-large-v3', all_wavs)

    # Aggregate EDACC metrics by model and condition
    summary = {}
    for mname, mdata in models_out.items():
        by_cond = {}
        for cond in ('clean', 'gsm', 'farm_phone'):
            tot_ed, tot_ref = 0, 0
            latencies = []
            tot_dur = 0.0
            for r in edacc_rows:
                if r['condition'] != cond:
                    continue
                wp = str(CORPUS_DIR / 'wav' / f"{r['id']}.wav")
                res = mdata['results'][wp]
                rw, hw = norm_words(r['text']), norm_words(res['text'])
                tot_ed += edit_distance(rw, hw)
                tot_ref += len(rw)
                latencies.append(res['elapsed_ms'])
                tot_dur += res['duration_s']
            by_cond[cond] = {
                'clips': len(latencies),
                'corpus_wer': round(tot_ed / max(1, tot_ref), 4),
                'p50_ms': round(statistics.median(latencies), 1),
                'p95_ms': round(sorted(latencies)[int(len(latencies) * 0.95)], 1),
                'rtf': round((sum(latencies) / 1000.0) / max(0.01, tot_dur), 4),
            }
        summary[mname] = {'load_s': mdata['load_s'], 'by_condition': by_cond}

    print('\n=== REAL EDACC HUMAN AUDIO BENCHMARK (60 clips x 3 conditions = 180 clips) ===')
    for mname, s in summary.items():
        print(f'\nModel: {mname} (load {s["load_s"]}s)')
        for cond, c in s['by_condition'].items():
            print(f"  {cond:10s}: WER={c['corpus_wer']*100:5.2f}% | p50={c['p50_ms']:6.1f}ms | p95={c['p95_ms']:6.1f}ms | RTF={c['rtf']:.4f}")

    # Pick 8 compelling real EDACC clips (4 clean + 4 farm_phone, favoring longer clips where models differ!)
    per_clip = []
    for r in edacc_rows:
        wp = str(CORPUS_DIR / 'wav' / f"{r['id']}.wav")
        w_p = clip_wer(r['text'], models_out['parakeet-tdt-0.6b-v3']['results'][wp]['text'])
        w_t = clip_wer(r['text'], models_out['whisper-large-v3-turbo']['results'][wp]['text'])
        w_v = clip_wer(r['text'], models_out['whisper-large-v3']['results'][wp]['text'])
        per_clip.append({
            'id': r['id'], 'utt': r['utt'], 'condition': r['condition'],
            'speaker': r['speaker'], 'seconds': r['seconds'], 'reference': r['text'],
            'wav_src': wp,
            'parakeet_v3': {'text': models_out['parakeet-tdt-0.6b-v3']['results'][wp]['text'], 'wer': w_p, 'ms': models_out['parakeet-tdt-0.6b-v3']['results'][wp]['elapsed_ms']},
            'whisper_turbo': {'text': models_out['whisper-large-v3-turbo']['results'][wp]['text'], 'wer': w_t, 'ms': models_out['whisper-large-v3-turbo']['results'][wp]['elapsed_ms']},
            'whisper_v3': {'text': models_out['whisper-large-v3']['results'][wp]['text'], 'wer': w_v, 'ms': models_out['whisper-large-v3']['results'][wp]['elapsed_ms']},
            'spread': round(abs(w_t - w_p) + abs(w_v - w_p), 4),
        })

    # Choose 4 clean + 4 farm_phone clips with >= 6s duration and clear differences
    chosen_clips = []
    for cond in ('clean', 'farm_phone'):
        cands = [x for x in per_clip if x['condition'] == cond and x['seconds'] >= 6.0]
        cands.sort(key=lambda x: (-x['spread'], -x['seconds']))
        for c in cands[:4]:
            dst = SAMPLE_AUDIO_DIR / f"{c['id']}.wav"
            shutil.copy2(c['wav_src'], dst)
            c['audio_file'] = dst.name
            chosen_clips.append(c)

    # Save stitched multi-account transcripts for all 3 models
    stitched_out = {'edacc_conversations': [], 'pinecrest_meetings': []}
    for bucket, items in (('edacc_conversations', stitched_edacc), ('pinecrest_meetings', pinecrest_meetings)):
        for it in items:
            rec_data = {}
            for role, wp in it['recordings'].items():
                rec_data[role] = {
                    'audio_file': Path(wp).name,
                    'wav_path': wp,
                    'parakeet_v3': models_out['parakeet-tdt-0.6b-v3']['results'][wp],
                    'whisper_turbo': models_out['whisper-large-v3-turbo']['results'][wp],
                    'whisper_v3': models_out['whisper-large-v3']['results'][wp],
                }
            stitched_out[bucket].append({
                'id': it['id'], 'date': it['date'], 'title': it['title'],
                'reference_text': it.get('reference_text', ''),
                'recordings': rec_data,
            })

    winner = min(summary.keys(), key=lambda m: sum(summary[m]['by_condition'][c]['corpus_wer'] for c in ('clean', 'gsm', 'farm_phone')) / 3.0)
    print(f'\n>>> OVERALL EDACC WINNER (lowest average WER across clean/gsm/farm_phone): {winner}')

    out_payload = {
        'winner': winner,
        'summary': summary,
        'sample_clips': chosen_clips,
        'stitched': stitched_out,
    }
    (OUT_ROOT / 'edacc_stt_comparison.json').write_text(json.dumps(out_payload, indent=2, ensure_ascii=False))
    print('Saved', OUT_ROOT / 'edacc_stt_comparison.json')


if __name__ == '__main__':
    main()
