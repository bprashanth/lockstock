"""Synthetic workbooks that mix 1-3 hard axes, each knowing which of its values are private and which must stay
visible. Weights per axis value steer a round toward the weaknesses found so far.

  .venv/bin/python bench/gen.py ROUND N [--weights weights.json] [--seed S]   -> bench/out/cases/ROUND/*.xlsx|csv
                                                                                 + bench/out/cases/ROUND.jsonl
"""
import argparse
import json
import random
from pathlib import Path

import openpyxl

from common import OUT

AXES = {
    'layout': ['flat', 'banner', 'merged2', 'merged3', 'stacked', 'side_by_side', 'totals', 'blank_rows',
               'dup_heads', 'multiline_heads'],
    'lang': ['en', 'hi', 'mr', 'ta', 'kn'],
    'heading': ['explicit', 'generic', 'vague'],
    'name_style': ['full', 'single', 'allcaps', 'native_script'],
    'phone_style': ['plain', 'plus91', 'zero', 'spaced', 'float'],
    'extra_id': ['none', 'aadhaar', 'pan', 'upi', 'email', 'ifsc'],
    'free_text': ['none', 'remarks_with_pii', 'remarks_benign'],
    'distractor': ['visit_date', 'flags', 'categories', 'measures_2dp', 'currency_text', 'hh_codes', 'short_words',
                   'lookup_sheet'],
    'size': ['small', 'medium', 'wide'],
    'format': ['xlsx', 'xlsx', 'xlsx', 'csv'],
    'id_style': ['none', 'numeric_code', 'code_shaped'],
    'names_in_headings': ['no', 'no', 'no', 'yes'],
    'linked_sheets': ['no', 'yes'],
    'indic_free_text': ['no', 'yes'],
}

HEAD = {  # en, hi, mr, ta, kn
    'name': ['Name', 'नाम', 'नाव', 'பெயர்', 'ಹೆಸರು'],
    'phone': ['Mobile number', 'मोबाइल नंबर', 'मोबाईल नंबर', 'கைபேசி எண்', 'ಮೊಬೈಲ್ ಸಂಖ್ಯೆ'],
    'village': ['Village', 'गांव', 'गाव', 'கிராமம்', 'ಗ್ರಾಮ'],
    'income': ['Monthly income', 'मासिक आय', 'मासिक उत्पन्न', 'மாத வருமானம்', 'ಮಾಸಿಕ ಆದಾಯ'],
    'visit': ['Visit Date', 'भेंट की तारीख', 'भेट दिनांक', 'வருகை தேதி', 'ಭೇಟಿ ದಿನಾಂಕ'],
    'remarks': ['Remarks', 'टिप्पणी', 'शेरा', 'குறிப்பு', 'ಟಿಪ್ಪಣಿ'],
    'scheme': ['Scheme', 'योजना', 'योजना', 'திட்டம்', 'ಯೋಜನೆ'],
    'enrolled': ['Enrolled', 'नामांकित', 'नोंदणी', 'பதிவு', 'ನೋಂದಣಿ'],
}
LANGS = AXES['lang']
FIRST = ['Asha', 'Ravi', 'Meera', 'Suresh', 'Kavita', 'Imran', 'Lakshmi', 'Gopal', 'Farida', 'Anil', 'Sunita', 'Devendra',
         'Pooja', 'Rahul', 'Shabana', 'Venkatesh', 'Geeta', 'Mohan', 'Rekha', 'Arjun', 'Nandini', 'Prakash', 'Salma',
         'Bhaskar', 'Usha', 'Tenzin', 'Lalremruati', 'Joseph', 'Harpreet', 'Kamala']
LAST = ['Patil', 'Shah', 'Deshmukh', 'Kulkarni', 'Nair', 'Khan', 'Reddy', 'Yadav', 'Sheikh', 'Iyer', 'Gowda', 'Das',
        'Kumar', 'Singh', 'Pawar', 'Bhosale', 'Murmu', 'Hansda', 'Lepcha', 'Fernandes', 'Gill', 'Rao', 'Pillai', 'Jadhav']
NATIVE = {'hi': ['आशा पाटील', 'रवि शाह', 'मीरा देशमुख', 'सुनीता यादव', 'अनिल कुमार', 'गीता सिंह', 'मोहन दास'],
          'mr': ['आशा पाटील', 'रवी शहा', 'मीरा देशमुख', 'सुनीता पवार', 'अनिल जाधव', 'गीता भोसले', 'मोहन कुलकर्णी'],
          'ta': ['ஆஷா படேல்', 'ரவி ஷா', 'மீரா நாயர்', 'லட்சுமி ஐயர்', 'கோபால் பிள்ளை', 'கமலா ராவ்', 'வெங்கடேஷ்'],
          'kn': ['ಆಶಾ ಪಾಟೀಲ್', 'ರವಿ ಶಾ', 'ಮೀರಾ ಗೌಡ', 'ಲಕ್ಷ್ಮಿ ರಾವ್', 'ಗೋಪಾಲ್ ರೆಡ್ಡಿ', 'ಕಮಲಾ ನಾಯರ್', 'ವೆಂಕಟೇಶ್'],
          'en': []}
VILLAGES = ['Wadgaon', 'Kothrud', 'Shirur', 'Manchar', 'Velhe', 'Junnar', 'Bhor', 'Indapur', 'Baramati', 'Daund',
            'Khed', 'Ambegaon']
SCHEMES = ['PMAY', 'MGNREGA', 'Ujjwala', 'Jan Dhan', 'PM-KISAN', 'Ayushman']
SHORT = ['Yes', 'No', 'Self', 'Mobile', 'Email', 'NA', 'Done']


def verhoeff_digit(num):
    d = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],
         [4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],
         [8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]]
    p = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],
         [9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]
    inv = [0,4,3,2,1,5,6,7,8,9]
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = d[c][p[(i + 1) % 8][int(ch)]]
    return str(inv[c])


def pick_axes(rng, weights):
    ax = {}
    for k, vals in AXES.items():
        w = [weights.get(f'{k}={v}', 1.0) for v in vals]
        ax[k] = rng.choices(vals, w)[0]
    return ax


def build(ax, rng, path):
    li = LANGS.index(ax['lang'])
    n = {'small': 25, 'medium': 400, 'wide': 40}[ax['size']]
    head = lambda k: HEAD[k][li]
    gen_head = {'generic': iter(f'Col {i}' for i in range(1, 99)),
                'vague': iter(['Respondent', 'Details', 'Contact', 'Info', 'Entry', 'Person', 'Field A', 'Field B'])}
    def ph(kind):
        return next(gen_head[ax['heading']]) if ax['heading'] != 'explicit' and kind in ('name', 'phone', 'id') else None

    private, visible = [], []
    cols = []  # (heading, values)
    # names
    if ax['name_style'] == 'native_script' and NATIVE[ax['lang']]:
        names = [rng.choice(NATIVE[ax['lang']]) + ('' if i < 7 else f' {i}') for i in range(n)]
    else:
        names = [f'{rng.choice(FIRST)} {rng.choice(LAST)}' for _ in range(n)]
        if ax['name_style'] == 'single':
            names = [x.split()[0] + rng.choice(['', 'bai', 'ben', 'amma', 'appa']) for x in names]
        if ax['name_style'] == 'allcaps':
            names = [x.upper() for x in names]
    cols.append((ph('name') or head('name'), names))
    private += [x for x in names[:8] if len(x) >= 5]
    # phones
    base = [f'{rng.choice("6789")}{rng.randrange(10**8, 10**9)}' for _ in range(n)]
    style = ax['phone_style']
    phones = [{'plain': b, 'plus91': f'+91 {b[:5]}-{b[5:]}', 'zero': '0' + b, 'spaced': f'{b[:5]} {b[5:]}',
               'float': float(b)}[style] for b in base]
    cols.append((ph('phone') or head('phone'), phones))
    private += base[:5] if style != 'spaced' else []
    # extra id
    e = ax['extra_id']
    if e != 'none':
        if e == 'aadhaar':
            vals = []
            for _ in range(n):
                s = str(rng.randrange(2, 10)) + ''.join(rng.choice('0123456789') for _ in range(10))
                vals.append(f'{s[:4]} {s[4:8]} {s[8:]}{verhoeff_digit(s)}')
            h = 'Aadhaar'
        elif e == 'pan':
            vals = [''.join(rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ') for _ in range(3)) + 'P' + rng.choice('ABCDEFGHKLMNPRS')
                    + f'{rng.randrange(1000, 9999)}' + rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ') for _ in range(n)]
            h = 'PAN'
        elif e == 'upi':
            vals = [f'{x.split()[0].lower()}{rng.randrange(10, 99)}@{rng.choice(["ybl", "okaxis", "paytm"])}' for x in names]
            h = 'UPI'
        elif e == 'email':
            vals = [f'{x.split()[0].lower()}.{rng.randrange(100, 999)}@example.org' for x in names]
            h = 'Email'
        else:
            vals = [rng.choice(['SBIN', 'HDFC', 'ICIC', 'UTIB']) + '0' + f'{rng.randrange(100000, 999999)}' for _ in range(n)]
            h = 'IFSC'
        cols.append((ph('id') or h, vals))
        private += [str(v) for v in vals[:5]]
    villages = [rng.choice(VILLAGES) for _ in range(n)]
    cols.append((head('village'), villages))
    cols.append((head('income'), [rng.randrange(3000, 40000) for _ in range(n)]))
    # free text
    if ax['free_text'] != 'none':
        if ax['free_text'] == 'remarks_with_pii':
            rem = [rng.choice(['Called {p} about the visit', 'Met {nm} at the centre', 'Follow up on {d}',
                               'Spoke to {nm}, number {p}']).format(p=base[i], nm=names[i], d='12/08/2025')
                   for i in range(n)]
            private += [base[i] for i in range(min(n, 8)) if base[i] in rem[i]]
        else:
            rem = [rng.choice(['Routine visit on 12/08/2025', 'Needs follow up in March', 'Seed kit delivered',
                               'Paid Rs 450 for transport', 'Training of fishermen group']) for _ in range(n)]
            visible += ['Seed kit delivered'] if 'Seed kit delivered' in rem[:150] else []
        cols.append((head('remarks'), rem))
    if ax['indic_free_text'] == 'yes':
        native = NATIVE.get(ax['lang']) or NATIVE['hi']
        rem2 = [rng.choice(['{nm} से बात हुई, नंबर {p}', '{nm} ने फोन {p} पर बताया', 'पैसे मिले', 'अगले महीने फिर जाना है'])
                .format(nm=names[i] if ax['name_style'] != 'native_script' else native[i % len(native)], p=base[i])
                for i in range(n)]
        for i in range(min(n, 10)):
            if base[i] in rem2[i]:
                private.append(base[i])
        cols.append(('टिप्पणी 2' if ax['lang'] in ('hi', 'mr') else 'Field notes', rem2))
    # distractor
    d = ax['distractor']
    if d == 'visit_date':
        vals = [f'2025-{rng.randrange(1, 13):02d}-{rng.randrange(1, 28):02d}' for _ in range(n)]
        cols.append((head('visit'), vals)); visible += vals[:3]
    elif d == 'flags':
        vals = [rng.choice(['Yes', 'No']) for _ in range(n)]
        cols.append((head('enrolled'), vals))
    elif d == 'categories':
        vals = [rng.choice(SCHEMES) for _ in range(n)]
        cols.append((head('scheme'), vals)); visible += sorted(set(vals[:20]))[:3]
    elif d == 'measures_2dp':
        cols.append(('Weight (kg)', [round(rng.uniform(30, 80), 2) for _ in range(n)]))
    elif d == 'currency_text':
        cols.append(('Grant', [f'Rs {rng.randrange(1000, 90000):,}' for _ in range(n)]))
    elif d == 'hh_codes':
        vals = [f'HH-{i:04d}' for i in range(1, n + 1)]
        cols.append(('Household code', vals)); visible += vals[:3]
    elif d == 'short_words':
        vals = [rng.choice(SHORT) for _ in range(n)]
        cols.append(('Registered by', vals))
    if ax['id_style'] == 'numeric_code':
        vals = [str(rng.randrange(10**9, 10**10) * 100 + rng.randrange(100)) for _ in range(n)]
        cols.append((rng.choice(['UDID Number', 'School Code', 'Member No', 'Card No', 'Registration Number']), vals))
        private += vals[:5]
    elif ax['id_style'] == 'code_shaped':
        vals = [f"{rng.choice(['pay', 'emp', 'HH', 'BEN'])}_{rng.randrange(10**5, 10**9)}" for _ in range(n)]
        cols.append((rng.choice(['Beneficiary ID', 'Payment ID', 'Employee ID']), vals))
        private += vals[:5]
    if ax['names_in_headings'] == 'yes':  # an attendance register: one column per person
        for nm in sorted(set(names[:6])):
            cols.append((nm, [rng.choice(['P', 'A', 'L']) for _ in range(n)]))
    if ax['size'] == 'wide':
        for j in range(140):
            cols.append((f'Q{j + 1} score', [rng.randrange(0, 5) for _ in range(n)]))

    heads = [h for h, _ in cols]
    if ax['layout'] == 'dup_heads' and len(heads) > 3:
        heads[3] = heads[2]
    if ax['layout'] == 'multiline_heads':
        heads = [h.replace(' ', '\n', 1) + '  ' for h in heads]
    rows = [list(r) for r in zip(*[v for _, v in cols])]

    if ax['format'] == 'csv' and ax['layout'] in ('flat', 'totals', 'dup_heads', 'multiline_heads', 'blank_rows'):
        import csv
        path = path.with_suffix('.csv')
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(heads)
            for r in rows:
                w.writerow(['' if v is None else v for v in r])
            if ax['layout'] == 'totals':
                w.writerow(['Total'] + [''] * (len(heads) - 1))
        return path, private, visible, None
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = {'en': 'Beneficiaries', 'hi': 'लाभार्थी', 'mr': 'लाभार्थी', 'ta': 'பயனாளிகள்', 'kn': 'ಫಲಾನುಭವಿಗಳು'}[ax['lang']]
    r0 = 1
    lay = ax['layout']
    if lay == 'banner':
        ws.cell(1, 1, 'District Programme Report 2025-26')
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(heads))
        ws.cell(2, 1, 'Prepared by field team')
        r0 = 4
    if lay in ('merged2', 'merged3'):
        ws.cell(1, 1, 'Beneficiary details')
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=3)
        ws.cell(1, 4, 'Household')
        ws.merge_cells(start_row=1, start_column=4, end_row=1, end_column=len(heads))
        r0 = 2
        if lay == 'merged3':
            ws.cell(2, 4, 'Location and money')
            ws.merge_cells(start_row=2, start_column=4, end_row=2, end_column=min(len(heads), 6))
            r0 = 3
    if lay == 'blank_rows':
        r0 = 3
    for j, h in enumerate(heads, 1):
        ws.cell(r0, j, h)
    for i, r in enumerate(rows, r0 + 1):
        for j, v in enumerate(r, 1):
            ws.cell(i, j, v)
    end = r0 + len(rows)
    if lay == 'totals':
        ws.cell(end + 1, 1, 'Total')
        ws.cell(end + 1, 5, sum(r[4] for r in rows if len(r) > 4 and isinstance(r[4], (int, float))))
    if lay == 'stacked':
        s = end + 3
        ws.cell(s - 1, 1, 'Table 2: staff')
        ws.cell(s, 1, 'Staff name'); ws.cell(s, 2, 'Role')
        for i in range(6):
            nm = f'{rng.choice(FIRST)} {rng.choice(LAST)}'
            ws.cell(s + 1 + i, 1, nm); ws.cell(s + 1 + i, 2, rng.choice(['Coordinator', 'Volunteer']))
            private.append(nm)
    if lay == 'side_by_side':
        c0 = len(heads) + 2
        ws.cell(r0, c0, 'Staff name'); ws.cell(r0, c0 + 1, 'Role')
        for i in range(6):
            nm = f'{rng.choice(FIRST)} {rng.choice(LAST)}'
            ws.cell(r0 + 1 + i, c0, nm); ws.cell(r0 + 1 + i, c0 + 1, rng.choice(['Coordinator', 'Volunteer']))
            private.append(nm)
    join = None
    if ax['linked_sheets'] == 'yes' and ax['format'] != 'csv':
        key_head, key_vals = next(((h, v) for h, v in cols if h in ('UDID Number', 'School Code', 'Member No', 'Card No',
                                   'Registration Number', 'Beneficiary ID', 'Payment ID', 'Employee ID')), cols[1])
        vs = wb.create_sheet('Visits')
        vs.append([key_head, 'Visit Date', 'Visits'])
        picks = [rng.randrange(n) for _ in range(min(60, 2 * n))]
        for i in picks:
            vs.append([key_vals[i], f'2025-{rng.randrange(1, 13):02d}-{rng.randrange(1, 28):02d}', rng.randrange(1, 5)])
        join = {'left': ws.title, 'right': 'Visits', 'key': key_head, 'rows': len(picks)}
    if d == 'lookup_sheet':
        lk = wb.create_sheet('_lists')
        lk.append(['villages', 'schemes', 'flags'])
        for i in range(len(VILLAGES)):
            lk.append([VILLAGES[i], SCHEMES[i % len(SCHEMES)], SHORT[i % len(SHORT)]])
        visible += ['Mobile', 'Self'] if False else []
    wb.save(path)
    return path, private, visible, join


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('round')
    ap.add_argument('n', type=int)
    ap.add_argument('--weights', default='')
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--fix', action='append', default=[], help='AXIS=VALUE to force')
    a = ap.parse_args()
    rng = random.Random(a.seed)
    weights = json.loads(Path(a.weights).read_text()) if a.weights else {}
    d = OUT / 'cases' / a.round
    d.mkdir(parents=True, exist_ok=True)
    with (OUT / 'cases' / f'{a.round}.jsonl').open('w') as f:
        for i in range(a.n):
            ax = pick_axes(rng, weights)
            for fx in a.fix:
                k, v = fx.split('=', 1)
                ax[k] = v
            p, private, visible, join = build(ax, rng, d / f'{i:03d}.xlsx')
            truth = {'private': private, 'visible': visible, **({'join': join} if join else {})}
            f.write(json.dumps({'path': str(p), 'axes': ax, 'truth': truth},
                               ensure_ascii=False) + '\n')
    print(a.n, 'cases ->', OUT / 'cases' / f'{a.round}.jsonl')


if __name__ == '__main__':
    main()
