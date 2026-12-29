#!/usr/bin/env python3
"""Vision (3 real NGO screenshots via mmproj) + Indic (Marathi/Hindi/Kannada) supplement benchmark.

Evaluates baseline OpenRouter Qwen4-35B-A3B and local llama-server 2-bit Qwen4 quants
on identical multimodal and multilingual NGO tasks.

Writes atomic per-case checkpoints to:
  benchmarks/out/local-vs-redacted/vision_indic/<model_label>/<case_id>.json
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'benchmarks'))

from local_vs_redacted.grader import extract_numbers, match_label, match_number  # noqa: E402
from local_vs_redacted.runner import OUT_DIR, atomic_write_json, utc_now  # noqa: E402

THINK_RE = re.compile(r'<think>.*?</think>\s*', re.S)

CASES = [
    {
        'case_id': 'vis-001',
        'category': 'vision',
        'language': 'en',
        'image': str(ROOT / 'docs/shots/148-farmers-dashboard.png'),
        'prompt': (
            'Look carefully at this NGO MIS dashboard screenshot. Answer concisely with exact values:\n'
            '1) What is the Top Village and its 6-month total?\n'
            '2) What is the Total Trained across all 16 villages?\n'
            '3) What is the Busiest Month and its total?\n'
            '4) In the Detailed Figures table, how many farmers were trained in Khed in August?'
        ),
        'expected_numbers': [
            {'name': 'top_village_total', 'value': 181.0, 'tol': 0.0},
            {'name': 'total_trained', 'value': 2078.0, 'tol': 0.0},
            {'name': 'busiest_month_total', 'value': 411.0, 'tol': 0.0},
            {'name': 'khed_august', 'value': 39.0, 'tol': 0.0},
        ],
        'expected_labels': ['Wadgaon', 'September', 'Khed'],
    },
    {
        'case_id': 'vis-002',
        'category': 'vision',
        'language': 'mr+hi',
        'image': str(ROOT / 'docs/shots/143-review-marathi-hindi-notes-shown-before-fix.png'),
        'prompt': (
            'Look carefully at this Marathi/Hindi spreadsheet review screenshot. Answer concisely:\n'
            '1) According to the bottom-left footer, how many of the 10 columns are currently hidden?\n'
            '2) What is the monthly income (column E) in row 11?\n'
            '3) Which row number (1 to 20) has village Indapur in column D, and what is its monthly income in column E?'
        ),
        'expected_numbers': [
            {'name': 'hidden_cols', 'value': 4.0, 'tol': 0.0},
            {'name': 'row11_income', 'value': 39625.0, 'tol': 0.0},
            {'name': 'indapur_row', 'value': 19.0, 'tol': 0.0},
            {'name': 'indapur_income', 'value': 29306.0, 'tol': 0.0},
        ],
        'expected_labels': ['Indapur'],
    },
    {
        'case_id': 'vis-003',
        'category': 'vision',
        'language': 'en',
        'image': str(ROOT / 'docs/shots/144-review-visits-gps-donut-dob-shown.png'),
        'prompt': (
            'Look carefully at this ANC visits GPS spreadsheet screenshot (rows 1 to 20). Answer concisely:\n'
            '1) What are the Weight (kg) and Latitude in row 8?\n'
            '2) How many of the 20 visible rows have Remarks starting with "Referred to PHC"?\n'
            '3) What is the Village listed in row 17?'
        ),
        'expected_numbers': [
            {'name': 'row8_weight', 'value': 80.5, 'tol': 0.05},
            {'name': 'row8_lat', 'value': 18.50073, 'tol': 0.0001},
            {'name': 'referred_phc_count', 'value': 5.0, 'tol': 0.0},
        ],
        'expected_labels': ['Shirur'],
    },
    {
        'case_id': 'ind-001',
        'category': 'indic',
        'language': 'mr',
        'image': None,
        'prompt': (
            'खालील मराठी शेतकरी अनुदान अहवाल वाचा आणि अचूक उत्तरे द्या (इंग्रजी किंवा मराठीत चालेल):\n\n'
            'जिल्हा: सातारा, तिमाही ३ पाणलोट प्रकल्प नोंदी:\n'
            '१. गाव फलटण: ठिबक सिंचन पूर्ण, वितरित अनुदान ₹४५,००० (स्थिती: पूर्ण)\n'
            '२. गाव वाई: शेततळे काम अर्धवट, वितरित अनुदान ₹६२,५०० (स्थिती: प्रलंबित - पाहणी आवश्यक)\n'
            '३. गाव कराड: ठिबक सिंचन पूर्ण, वितरित अनुदान ₹३८,००० (स्थिती: पूर्ण)\n'
            '४. गाव महाबळेश्वर: पाझर तलाव दुरुस्ती पूर्ण, वितरित अनुदान ₹५४,५०० (स्थिती: पूर्ण)\n'
            '५. गाव कोरेगाव: पाईपलाईन काम अर्धवट, वितरित अनुदान ₹२९,००० (स्थिती: प्रलंबित - पाहणी आवश्यक)\n\n'
            'प्रश्न:\n'
            '1) एकूण वितरित अनुदान किती रुपये आहे?\n'
            '2) किती गावांचे काम "पूर्ण" झाले आहे?\n'
            '3) ज्या गावांना पाहणी आवश्यक आहे (प्रलंबित), त्या दोन्ही गावांची नावे सांगा (English transliteration or Marathi).'
        ),
        'expected_numbers': [
            {'name': 'total_grant', 'value': 229000.0, 'tol': 0.0},
            {'name': 'completed_count', 'value': 3.0, 'tol': 0.0},
        ],
        'expected_labels': [],
        'expected_label_groups': [['वाई', 'Wai'], ['कोरेगाव', 'Koregaon']],
    },
    {
        'case_id': 'ind-002',
        'category': 'indic',
        'language': 'hi',
        'image': None,
        'prompt': (
            'नीचे दी गई आशा कार्यकर्ता की मासिक रिपोर्ट पढ़ें और सटीक उत्तर दें:\n\n'
            'प्रखंड: नालंदा (अक्टूबर २०२६ मातृ स्वास्थ्य लॉग):\n'
            '- उपकेंद्र राजगीर: ४२ गर्भवती पंजीकृत, ६ उच्च-जोखिम रेफरल, ८५ पोषण किट वितरित। स्टॉक सामान्य।\n'
            '- उपकेंद्र हिलसा: ३५ गर्भवती पंजीकृत, ४ उच्च-जोखिम रेफरल, ७० पोषण किट वितरित। आयरन गोलियों की कमी (स्टॉकआउट)।\n'
            '- उपकेंद्र बिहारशरीफ: ५८ गर्भवती पंजीकृत, ९ उच्च-जोखिम रेफरल, ११५ पोषण किट वितरित। स्टॉक सामान्य।\n'
            '- उपकेंद्र सिलाव: २९ गर्भवती पंजीकृत, ३ उच्च-जोखिम रेफरल, ६० पोषण किट वितरित। स्टॉक सामान्य।\n\n'
            'प्रश्न:\n'
            '1) सभी चार उपकेंद्रों में कुल कितने उच्च-जोखिम (high-risk) रेफरल हुए?\n'
            '2) कुल कितनी पोषण किट वितरित की गईं?\n'
            '3) किस उपकेंद्र में आयरन गोलियों का स्टॉकआउट है?'
        ),
        'expected_numbers': [
            {'name': 'total_high_risk', 'value': 22.0, 'tol': 0.0},
            {'name': 'total_kits', 'value': 330.0, 'tol': 0.0},
        ],
        'expected_labels': [],
        'expected_label_groups': [['हिलसा', 'Hilsa']],
    },
    {
        'case_id': 'ind-003',
        'category': 'indic',
        'language': 'kn',
        'image': None,
        'prompt': (
            'ಕೆಳಗಿನ ಕರ್ನಾಟಕ ರೈತ ಉತ್ಪಾದಕ ಸಂಸ್ಥೆಯ (FPO) ಖರೀದಿ ಟಿಪ್ಪಣಿಯನ್ನು ಓದಿ ಮತ್ತು ನಿಖರವಾಗಿ ಉತ್ತರಿಸಿ:\n\n'
            'ಮಂಡ್ಯ FPO ಖರೀದಿ ವಿವರ (ನವೆಂಬರ್ 2026):\n'
            '1. ರೈತ A - ರಾಗಿ (Ragi): 18 ಕ್ವಿಂಟಲ್, ದರ ₹3,800/ಕ್ವಿಂಟಲ್, ಸಾಲ ಮರುಪಾವತಿ: ಪೂರ್ಣ\n'
            '2. ರೈತ B - ತೊಗರಿ (Tur Dal): 12 ಕ್ವಿಂಟಲ್, ದರ ₹7,400/ಕ್ವಿಂಟಲ್, ಸಾಲ ಮರುಪಾವತಿ: ಬಾಕಿ\n'
            '3. ರೈತ C - ರಾಗಿ (Ragi): 25 ಕ್ವಿಂಟಲ್, ದರ ₹3,800/ಕ್ವಿಂಟಲ್, ಸಾಲ ಮರುಪಾವತಿ: ಪೂರ್ಣ\n'
            '4. ರೈತ D - ಶೇಂಗಾ (Groundnut): 15 ಕ್ವಿಂಟಲ್, ದರ ₹6,200/ಕ್ವಿಂಟಲ್, ಸಾಲ ಮರುಪಾವತಿ: ಪೂರ್ಣ\n'
            '5. ರೈತ E - ತೊಗರಿ (Tur Dal): 10 ಕ್ವಿಂಟಲ್, ದರ ₹7,400/ಕ್ವಿಂಟಲ್, ಸಾಲ ಮರುಪಾವತಿ: ಪೂರ್ಣ\n\n'
            'ಪ್ರಶ್ನೆಗಳು:\n'
            '1) ಒಟ್ಟು ಎಷ್ಟು ಕ್ವಿಂಟಲ್ ಬೆಳೆ ಖರೀದಿಸಲಾಗಿದೆ?\n'
            '2) ಎಷ್ಟು ರೈತರು ಸಾಲವನ್ನು ಪೂರ್ಣವಾಗಿ ಮರುಪಾವತಿ ಮಾಡಿದ್ದಾರೆ?\n'
            '3) ಪ್ರತಿ ಕ್ವಿಂಟಲ್ ಗೆ ಅತಿ ಹೆಚ್ಚು ದರ ಇರುವ ಬೆಳೆ ಯಾವುದು ಮತ್ತು ಅದರ ದರ ಎಷ್ಟು?'
        ),
        'expected_numbers': [
            {'name': 'total_quintals', 'value': 80.0, 'tol': 0.0},
            {'name': 'full_repaid_count', 'value': 4.0, 'tol': 0.0},
            {'name': 'highest_rate', 'value': 7400.0, 'tol': 0.0},
        ],
        'expected_labels': [],
        'expected_label_groups': [['ತೊಗರಿ', 'Tur', 'Toor']],
    },
]


def _normalize_indic_digits(text: str) -> str:
    # Convert Devanagari (०-९) and Kannada (೦-೯) numerals to ASCII digits for deterministic grading
    trans = {}
    for i in range(10):
        trans[ord('\u0966') + i] = str(i)
        trans[ord('\u0ce6') + i] = str(i)
    return text.translate(trans)


def grade_case(case: dict, text: str) -> dict:
    norm_text = _normalize_indic_digits(text or '')
    nums = extract_numbers(norm_text)
    num_res = [
        {'name': e['name'], 'expected': e['value'], 'hit': match_number(nums, e['value'], e.get('tol', 0.0))}
        for e in case['expected_numbers']
    ]
    lbl_res = [{'label': lb, 'hit': match_label(norm_text, lb)} for lb in case.get('expected_labels', [])]
    for grp in case.get('expected_label_groups', []):
        hit = any(match_label(norm_text, opt) for opt in grp)
        lbl_res.append({'label': '/'.join(grp), 'hit': hit})
    tot = len(num_res) + len(lbl_res)
    hits = sum(r['hit'] for r in num_res) + sum(r['hit'] for r in lbl_res)
    return {
        'strict_pass': int(hits == tot and bool(text.strip())),
        'partial_score': round(hits / tot, 3) if tot else 1.0,
        'num_results': num_res,
        'lbl_results': lbl_res,
    }


def call_openai_endpoint(url: str, api_key: str, model: str, case: dict, sampling: dict, timeout: int = 300) -> dict:
    if case['image']:
        b64 = base64.b64encode(Path(case['image']).read_bytes()).decode('ascii')
        user_content = [
            {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{b64}'}},
            {'type': 'text', 'text': case['prompt']},
        ]
    else:
        user_content = case['prompt']

    body = {
        'model': model,
        'messages': [{'role': 'user', 'content': user_content}],
        'max_tokens': 8192,
        **sampling,
    }
    t0 = time.time()
    req = urllib.request.Request(
        url,
        json.dumps(body, ensure_ascii=False).encode('utf-8'),
        {'Content-Type': 'application/json', 'Authorization': f'Bearer {api_key}'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            resp = json.loads(r.read().decode('utf-8'))
            st = r.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode('utf-8', 'replace')[:400]
        return {'status': 'error', 'error': f'http {e.code}: {raw}', 'wall_seconds': round(time.time() - t0, 2)}
    except Exception as e:
        return {'status': 'error', 'error': f'{type(e).__name__}: {str(e)[:250]}', 'wall_seconds': round(time.time() - t0, 2)}

    wall = round(time.time() - t0, 2)
    ch = (resp.get('choices') or [{}])[0]
    msg = ch.get('message') or {}
    raw_content = msg.get('content') or ''
    reasoning = msg.get('reasoning_content') or msg.get('reasoning') or ''
    clean = THINK_RE.sub('', raw_content).strip()
    if '</think>' in clean:
        clean = clean.split('</think>', 1)[-1].strip()
    u = resp.get('usage') or {}
    timings = resp.get('timings') or {}
    tps = round(float(timings.get('predicted_per_second') or 0.0), 2)
    if not tps and timings.get('predicted_ms'):
        tps = round(float(timings.get('predicted_n') or 0) / (float(timings['predicted_ms']) / 1000.0), 2)
    ctd = u.get('completion_tokens_details') or {}
    think_tok = int(ctd.get('reasoning_tokens') or 0)
    if not think_tok and reasoning:
        think_tok = int(round(len(reasoning) / 4.0))
    return {
        'status': 'ok' if st == 200 else 'error',
        'error': None if st == 200 else f'http {st}',
        'final_text': clean,
        'metrics': {
            'wall_seconds': wall,
            'input_tokens': int(u.get('prompt_tokens') or 0),
            'output_tokens': int(u.get('completion_tokens') or 0),
            'thinking_tokens': think_tok,
            'decode_tok_s': tps,
            'cost_usd': float(u.get('cost') or 0.0),
            'stop_reason': ch.get('finish_reason'),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--label', required=True)
    ap.add_argument('--url', required=True)
    ap.add_argument('--model', required=True)
    ap.add_argument('--api-key-file', help='JSON file with api_key (for OpenRouter)')
    ap.add_argument('--temp', type=float, default=1.0)
    ap.add_argument('--top-p', type=float, default=0.95)
    ap.add_argument('--top-k', type=int, default=None)
    ap.add_argument('--min-p', type=float, default=None)
    ap.add_argument('--presence-penalty', type=float, default=None)
    ap.add_argument('--reasoning-effort', default=None)
    ap.add_argument('--only', help='comma-separated case_ids')
    ap.add_argument('--force', action='store_true')
    args = ap.parse_args()

    api_key = 'local'
    if args.api_key_file:
        api_key = json.loads(Path(args.api_key_file).expanduser().read_text())['api_key']

    sampling = {'temperature': args.temp, 'top_p': args.top_p}
    if args.top_k is not None:
        sampling['top_k'] = args.top_k
    if args.min_p is not None:
        sampling['min_p'] = args.min_p
    if args.presence_penalty is not None:
        sampling['presence_penalty'] = args.presence_penalty
    if args.reasoning_effort is not None:
        sampling['reasoning_effort'] = args.reasoning_effort

    cases = CASES
    if args.only:
        want = {x.strip() for x in args.only.split(',') if x.strip()}
        cases = [c for c in CASES if c['case_id'] in want]

    out_dir = OUT_DIR / 'vision_indic' / args.label
    out_dir.mkdir(parents=True, exist_ok=True)

    passed = 0
    for c in cases:
        cp = out_dir / f"{c['case_id']}.json"
        if cp.exists() and not args.force:
            prev = json.loads(cp.read_text(encoding='utf-8'))
            if prev.get('status') == 'ok':
                passed += prev['grade']['strict_pass']
                print(f"[skip] {c['case_id']} ({c['category']}/{c['language']}) pass={prev['grade']['strict_pass']}")
                continue
        res = call_openai_endpoint(args.url, api_key, args.model, c, sampling)
        grade = grade_case(c, res.get('final_text', '')) if res['status'] == 'ok' else {'strict_pass': 0, 'partial_score': 0.0, 'num_results': [], 'lbl_results': []}
        rec = {
            'case_id': c['case_id'],
            'category': c['category'],
            'language': c['language'],
            'model_label': args.label,
            'model': args.model,
            'timestamp': utc_now(),
            **res,
            'grade': grade,
        }
        atomic_write_json(cp, rec)
        passed += grade['strict_pass']
        mt = res.get('metrics') or {}
        print(
            f"[{c['case_id']}] {args.label:22s} {c['category']:6s}/{c['language']:5s} "
            f"pass={grade['strict_pass']} partial={grade['partial_score']:.2f} "
            f"t={mt.get('wall_seconds', 0):5.1f}s tok={mt.get('output_tokens', 0):4d} "
            f"tps={mt.get('decode_tok_s', 0):5.1f} {res.get('error') or ''}",
            flush=True,
        )
    print(f'[{args.label}] Vision+Indic total: {passed}/{len(cases)}')


if __name__ == '__main__':
    main()
