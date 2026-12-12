#!/usr/bin/env python3
"""Generate all 3 audio corpora for the Witness Lab end-to-end benchmark:

  1. scripted       - 3 distinct Indian-English voices via indic-parler-tts speaking
                      Meeting 1 & Meeting 2 (Pinecrest Watershed Committee, known ground truth).
  2. agent_roleplay - 2 independent CLI agents (codex exec as Meera + claude -p via Lockstock
                      passthrough as Rohan) improvising a messy 2-meeting Kolar Solar Cold-Storage
                      arc with tangents & self-corrections, rendered via indic-parler-tts.
  3. human_edacc    - Real Indian-English human speech clips from the public EDACC corpus
                      (clean + farm_phone noisy variants) with exact reference transcripts.

Also produces degraded "distant mic" variants (*_userB.wav) via ffmpeg for the 2-user sync benchmark.

Run:
  python3 experiments/witness-lab/bench_generate_audio.py --stage roleplay
  /home/beeps/.local/share/silo-voice/venv-parler/bin/python experiments/witness-lab/bench_generate_audio.py --stage synth
"""
import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path

OUT = Path('/tmp/witness-lab-runtime/bench/audio')
EDACC_DIR = Path('/mnt/seagate/silo/voice-robust/corpus')
PARLER_MODEL = Path('/mnt/seagate/silo/voice-robust/models/indic-parler-tts')
BENCH_CFG = Path('/tmp/witness-lab-runtime/bench/witness-bench.json')

VOICES = {
    'Asha': 'Mary speaks at a moderate pace with a clear, warm Indian English voice. The recording is very clear audio with no background noise.',
    'Kabir': 'Thoma speaks at a moderate pace with a clear, natural Indian English voice. The recording is very clear audio with no background noise.',
    'Devika': 'Priya speaks at a moderate pace with a calm, articulate Indian English voice. The recording is very clear audio with no background noise.',
    'Meera': 'Mary speaks at a moderate pace with a clear, expressive Indian English voice. The recording is very clear audio with no background noise.',
    'Rohan': 'Thoma speaks at a moderate pace with a clear, natural Indian English voice. The recording is very clear audio with no background noise.',
}

SCRIPTED_MEETINGS = {
    'm1_scripted': {
        'date': '2026-11-10',
        'title': 'Pinecrest Watershed Committee Monthly Review',
        'turns': [
            ('Asha', 'Let us review the check dam repair budget for Sector North. Kabir, where are we on the masonry quotes?'),
            ('Kabir', 'We received two quotes. Riverstone Builders quoted forty two thousand rupees with a three week timeline. Hilltop Masons quoted thirty eight thousand five hundred rupees but cannot start until December fifth.'),
            ('Devika', 'Our reserve fund has fifty thousand rupees available for quarter four repairs. If we want repairs done before winter rain, Riverstone Builders is safer despite costing three thousand five hundred rupees more.'),
            ('Asha', 'Agreed. Let us formally approve Riverstone Builders at forty two thousand rupees and target completion by December first.'),
            ('Kabir', 'I will issue the work order to Riverstone Builders by November twelfth and inspect the sluice gate valves on November fifteenth.'),
            ('Devika', 'I will release the fifteen thousand rupee advance payment once Kabir confirms the signed work order.'),
            ('Asha', 'One open question: we still do not know whether the district office will reimburse the eight thousand rupee silt testing fee. Devika, please flag that as pending.'),
            ('Devika', 'Yes, I will follow up with the district clerk next week, but right now reimbursement is unresolved.'),
            ('Asha', 'Also note a risk: if monsoon seepage widens the eastern crack before November twentieth, we may need an extra six thousand rupees for steel reinforcement.'),
        ],
        'expected_facts': [
            'Riverstone', '42,000', '38,500', '50,000', '15,000', '8,000', '6,000',
            'sluice gate', 'silt', 'eastern crack',
        ],
    },
    'm2_scripted': {
        'date': '2026-11-24',
        'title': 'Pinecrest Watershed Committee Biweekly Check-in',
        'turns': [
            ('Asha', 'Quick check in on the Sector North check dam repair. Kabir, what is the update on Riverstone Builders?'),
            ('Kabir', 'Bad news. Riverstone Builders delayed mobilization twice and asked for an extra nine thousand rupees for transport. I already inspected the sluice gate valves on November fifteenth and they are in good shape, no replacement needed.'),
            ('Devika', 'We have not released the fifteen thousand rupee advance yet because Riverstone never returned the signed work order. Hilltop Masons confirmed today they can start November twenty eighth at their original thirty eight thousand five hundred rupee quote.'),
            ('Asha', 'Then let us cancel the Riverstone Builders approval and switch the contract to Hilltop Masons at thirty eight thousand five hundred rupees, targeting completion by December eighteenth.'),
            ('Kabir', 'Confirmed. I will send the cancellation notice to Riverstone and issue the work order to Hilltop Masons by November twenty fifth.'),
            ('Devika', 'Good news on the district reimbursement: the district office approved the full eight thousand rupee silt testing reimbursement in writing yesterday.'),
            ('Asha', 'Great. And what about the eastern crack risk?'),
            ('Kabir', 'No new seepage, the crack is stable, so the extra six thousand rupee steel reinforcement is no longer needed unless heavy rain hits in December.'),
        ],
        'expected_facts': [
            'Riverstone', 'Hilltop', '38,500', '9,000', '8,000', '6,000',
            'sluice gate', 'cancel', 'approved',
        ],
    },
}


def ask_codex(prompt: str) -> str:
    p = subprocess.run(
        ['codex', 'exec', '--skip-git-repo-check', '--sandbox', 'read-only', prompt],
        capture_output=True, text=True, timeout=60,
    )
    if p.returncode != 0:
        raise RuntimeError(f'codex exec failed: {p.stderr[:300]}')
    return p.stdout.strip()


def ask_claude_passthrough(prompt: str) -> str:
    cfg = json.loads(BENCH_CFG.read_text())
    env = dict(os.environ)
    env.update({
        'ANTHROPIC_BASE_URL': cfg['inferenceGatewayBaseUrl'],
        'ANTHROPIC_AUTH_TOKEN': cfg['inferenceGatewayApiKey'],
        'ANTHROPIC_MODEL': 'anthropic/claude-sonnet-5.5',
        'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
    })
    p = subprocess.run(
        ['claude', '-p', prompt, '--output-format', 'text', '--max-turns', '1', '--tools', ''],
        capture_output=True, text=True, timeout=60, env=env,
    )
    if p.returncode != 0:
        raise RuntimeError(f'claude -p failed: {p.stderr[:300]} {p.stdout[:300]}')
    return p.stdout.strip()


def clean_spoken_line(text: str) -> str:
    text = re.sub(r'^\s*(Meera|Rohan)\s*:\s*', '', text.strip(), flags=re.I)
    text = re.sub(r'\*[^*]+\*', '', text)
    text = re.sub(r'\s+', ' ', text).strip(' "\'')
    return text


def generate_roleplay_dialogues():
    """Have Codex (Meera) and Claude-via-Silo (Rohan) improvise 2 messy meetings with planted facts."""
    OUT.mkdir(parents=True, exist_ok=True)
    scenarios = {
        'm1_roleplay': {
            'date': '2026-11-12',
            'title': 'Kolar Solar Cold-Storage Pilot Kickoff',
            'meera_brief': (
                'You are Meera, a friendly NGO field coordinator in Kolar. Speak naturally in 1-2 short spoken sentences '
                '(no markdown, no stage directions, write numbers as spoken words like thirty one thousand five hundred rupees). '
                'You tend to include brief realistic meeting chatter/self-corrections. '
                'Facts you must establish across your 3 turns: (1) we are picking a solar battery vendor for Kolar cold room, '
                '(2) we approve SunGrid Energy at thirty one thousand five hundred rupees over EcoVolt at twenty eight thousand rupees because SunGrid includes a five year warranty, '
                '(3) open question: whether the panchayat will waive the four thousand rupee shed rent, '
                '(4) risk: voltage spikes during borewell pumping could damage the inverter.'
            ),
            'rohan_brief': (
                'You are Rohan, a practical solar technician in Kolar. Speak naturally in 1-2 short spoken sentences '
                '(no markdown, no stage directions, write numbers as spoken words). '
                'Facts you must establish across your 3 turns: (1) you will order the SunGrid battery bank by November fifteenth and wire the temperature sensor by November twentieth, '
                '(2) you initially say ten thousand rupee deposit then correct yourself to twelve thousand rupee deposit, '
                '(3) you agree the voltage spike risk might need a five thousand rupee stabilizer.'
            ),
            'expected_facts': ['SunGrid', '31,500', '28,000', '12,000', '4,000', '5,000', 'stabilizer', 'panchayat'],
        },
        'm2_roleplay': {
            'date': '2026-11-26',
            'title': 'Kolar Solar Cold-Storage Follow-up',
            'meera_brief': (
                'You are Meera (NGO field coordinator) in follow-up meeting 2 on November 26. Speak naturally in 1-2 short spoken sentences '
                '(no markdown, no stage directions, write numbers as spoken words). '
                'Facts to cover across your 3 turns: (1) cancel SunGrid Energy because they could not deliver stock and switch the decision to EcoVolt at twenty eight thousand rupees with completion by December tenth, '
                '(2) good news: the panchayat officially waived the four thousand rupee shed rent in writing, '
                '(3) ask Rohan about the stabilizer and sensor.'
            ),
            'rohan_brief': (
                'You are Rohan (solar technician) in follow-up meeting 2 on November 26. Speak naturally in 1-2 short spoken sentences '
                '(no markdown, no stage directions, write numbers as spoken words). '
                'Facts to cover across your 3 turns: (1) temperature sensor wiring is already completed on November twentieth, '
                '(2) you will issue the EcoVolt order by November twenty eighth and collect the twelve thousand rupee deposit refund from SunGrid, '
                '(3) you tested the borewell line and voltage is stable, so the five thousand rupee stabilizer is not needed right now.'
            ),
            'expected_facts': ['cancel', 'SunGrid', 'EcoVolt', '28,000', '4,000', 'waived', 'temperature sensor', '5,000'],
        },
    }

    roleplay_out = {}
    for mid, sc in scenarios.items():
        history = []
        turns = []
        print(f'=== Improvising {mid} via Codex (Meera) + Claude-via-Silo (Rohan) ===', flush=True)
        for rnd in range(3):
            hist_txt = '\n'.join(f'{sp}: {tx}' for sp, tx in history) or '(Meeting just started)'
            p_meera = (
                f"{sc['meera_brief']}\n\nConversation so far:\n{hist_txt}\n\n"
                f"This is your turn {rnd+1} of 3. Reply with ONLY your spoken 1-2 sentences as Meera."
            )
            m_line = clean_spoken_line(ask_codex(p_meera))
            history.append(('Meera', m_line))
            turns.append(('Meera', m_line))
            print(f'  [Codex->Meera {rnd+1}]: {m_line}', flush=True)

            hist_txt = '\n'.join(f'{sp}: {tx}' for sp, tx in history)
            p_rohan = (
                f"{sc['rohan_brief']}\n\nConversation so far:\n{hist_txt}\n\n"
                f"This is your turn {rnd+1} of 3. Reply with ONLY your spoken 1-2 sentences as Rohan."
            )
            r_line = clean_spoken_line(ask_claude_passthrough(p_rohan))
            history.append(('Rohan', r_line))
            turns.append(('Rohan', r_line))
            print(f'  [Claude->Rohan {rnd+1}]: {r_line}', flush=True)

        roleplay_out[mid] = {
            'date': sc['date'],
            'title': sc['title'],
            'turns': turns,
            'expected_facts': sc['expected_facts'],
            'agents': {'Meera': 'codex exec', 'Rohan': 'claude -p (DeepSeek via Lockstock passthrough)'},
        }

    (OUT / 'roleplay_scripts.json').write_text(json.dumps(roleplay_out, indent=2, ensure_ascii=False))
    print('Saved', OUT / 'roleplay_scripts.json')


def degrade_for_user_b(src_wav: Path, dst_wav: Path):
    """Create a realistic distant/noisy laptop mic variant of src_wav using ffmpeg."""
    # Mild room bandpass + pink-ish low-level noise + slight volume drop
    subprocess.run([
        'ffmpeg', '-y', '-i', str(src_wav),
        '-filter_complex',
        'anoisesrc=color=pink:amplitude=0.012:sample_rate=16000[n];'
        '[0:a]aresample=16000,highpass=f=240,lowpass=f=3400,volume=0.72[s];'
        '[s][n]amix=inputs=2:duration=first:dropout_transition=0[out]',
        '-map', '[out]', '-ar', '16000', '-ac', '1', str(dst_wav),
    ], check=True, capture_output=True)


def synth_all_corpora():
    import numpy as np
    import soundfile as sf
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer

    OUT.mkdir(parents=True, exist_ok=True)
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    t0 = time.monotonic()
    model = ParlerTTSForConditionalGeneration.from_pretrained(
        str(PARLER_MODEL),
        local_files_only=True,
    ).to(device).eval()
    tokenizer = AutoTokenizer.from_pretrained(str(PARLER_MODEL), local_files_only=True)
    desc_tok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
    sr = int(model.config.sampling_rate)
    print(f'Loaded indic-parler-tts (float32) on {device} (sr={sr}, dtok_vocab={desc_tok.vocab_size}) in {time.monotonic()-t0:.1f}s', flush=True)

    roleplay_meetings = json.loads((OUT / 'roleplay_scripts.json').read_text())
    all_tts = {}
    all_tts.update({k: {**v, 'corpus': 'scripted'} for k, v in SCRIPTED_MEETINGS.items()})
    all_tts.update({k: {**v, 'corpus': 'agent_roleplay'} for k, v in roleplay_meetings.items()})

    manifest = {'corpora': {'scripted': [], 'agent_roleplay': [], 'human_edacc': []}}

    for mid, meta in all_tts.items():
        chunks = []
        sent_pause = np.zeros(int(sr * 0.20), dtype=np.float32)
        turn_pause = np.zeros(int(sr * 0.45), dtype=np.float32)
        t_start = time.monotonic()
        for sp, text in meta['turns']:
            desc = VOICES[sp]
            d_ids = desc_tok(desc, return_tensors='pt').to(device)
            sents = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text.strip()) if s.strip()]
            for s in sents:
                p_ids = tokenizer(s, return_tensors='pt').to(device)
                with torch.inference_mode():
                    wav = model.generate(
                        input_ids=d_ids.input_ids,
                        attention_mask=d_ids.attention_mask,
                        prompt_input_ids=p_ids.input_ids,
                        prompt_attention_mask=p_ids.attention_mask,
                    )
                arr = np.asarray(wav.detach().float().cpu().numpy().squeeze(), dtype=np.float32)
                peak = float(np.max(np.abs(arr))) if arr.size else 1.0
                if peak > 1e-6:
                    arr = arr * (0.85 / peak)
                chunks.append(arr)
                chunks.append(sent_pause)
            chunks.append(turn_pause)
        full = np.concatenate(chunks)
        raw_wav = OUT / f'{mid}_44k.wav'
        wav_16k = OUT / f'{mid}.wav'
        wav_noisy = OUT / f'{mid}_userB.wav'
        sf.write(raw_wav, full, sr)
        subprocess.run(['ffmpeg', '-y', '-i', str(raw_wav), '-ar', '16000', '-ac', '1', str(wav_16k)],
                       check=True, capture_output=True)
        raw_wav.unlink(missing_ok=True)
        degrade_for_user_b(wav_16k, wav_noisy)
        dur = round(len(full) / sr, 2)
        print(f'  Synthesized {mid}: {dur}s audio in {time.monotonic()-t_start:.1f}s -> {wav_16k.name} + {wav_noisy.name}', flush=True)
        ref_text = ' '.join(tx for _, tx in meta['turns'])
        manifest['corpora'][meta['corpus']].append({
            'id': mid,
            'date': meta['date'],
            'title': meta['title'],
            'wav_clean': str(wav_16k),
            'wav_userB': str(wav_noisy),
            'duration_s': dur,
            'reference_text': ref_text,
            'turns': meta['turns'],
            'expected_facts': meta['expected_facts'],
        })

    # Corpus 3: Real Indian-English human speech from EDACC (clean + farm_phone noisy)
    edacc_rows = [json.loads(l) for l in (EDACC_DIR / 'manifest.jsonl').read_text().splitlines() if l.strip()]
    clean_clips = [r for r in edacc_rows if r.get('condition') == 'clean'][:4]
    noisy_clips = [r for r in edacc_rows if r.get('condition') == 'farm_phone'][:4]
    for cid, clips, title in (
        ('m1_human_edacc_clean', clean_clips, 'EDACC Real Human Speech (Clean Indian English)'),
        ('m2_human_edacc_noisy', noisy_clips, 'EDACC Real Human Speech (Farm Phone Noisy)'),
    ):
        parts = []
        p_16k = np.zeros(int(16000 * 0.5), dtype=np.float32)
        texts = []
        for r in clips:
            wpath = EDACC_DIR / 'wav' / f"{r['id']}.wav"
            data, fs = sf.read(wpath, dtype='float32')
            if data.ndim > 1:
                data = data.mean(axis=1)
            if fs != 16000:
                tmp_in = OUT / f'_tmp_{cid}.wav'
                sf.write(tmp_in, data, fs)
                p = subprocess.run(['ffmpeg', '-y', '-i', str(tmp_in), '-ar', '16000', '-ac', '1', '-f', 'f32le', 'pipe:1'],
                                   capture_output=True, check=True)
                data = np.frombuffer(p.stdout, dtype=np.float32)
                tmp_in.unlink(missing_ok=True)
            parts.append(data)
            parts.append(p_16k)
            texts.append(r['text'])
        full = np.concatenate(parts)
        out_w = OUT / f'{cid}.wav'
        sf.write(out_w, full, 16000)
        manifest['corpora']['human_edacc'].append({
            'id': cid,
            'date': '2026-12-01',
            'title': title,
            'wav_clean': str(out_w),
            'wav_userB': str(out_w),
            'duration_s': round(len(full) / 16000.0, 2),
            'reference_text': ' '.join(texts),
            'expected_facts': [],
        })
        print(f'  Prepared {cid}: {round(len(full)/16000.0, 2)}s real human speech -> {out_w.name}', flush=True)

    (OUT / 'corpora_manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print('Saved', OUT / 'corpora_manifest.json')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', choices=['roleplay', 'synth', 'all'], default='all')
    args = ap.parse_args()
    if args.stage in ('roleplay', 'all'):
        generate_roleplay_dialogues()
    if args.stage in ('synth', 'all'):
        synth_all_corpora()


if __name__ == '__main__':
    main()
