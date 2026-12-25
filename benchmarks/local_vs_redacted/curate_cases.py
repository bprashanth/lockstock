#!/usr/bin/env python3
"""Phase 1: Harvest server datasets + real queries and compute verified ground truth.

Reads ~/lockstock-data/ strictly read-only. Writes gitignored artifacts to:
  benchmarks/out/local-vs-redacted/cases.jsonl
  benchmarks/out/local-vs-redacted/manifest.json
"""
import argparse
import json
import math
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'gateway'))

import ioservice  # noqa: E402
from lib import filekit as fk  # noqa: E402

DATA_ROOT = Path.home() / 'lockstock-data'
OUT_DIR = ROOT / 'benchmarks' / 'out' / 'local-vs-redacted'
SKIP_WORKSPACES = {'witness-stage-a', '_anon', 'run', 'shots', 'ffprofile'}


def find_dataset(workspace: str, filename: str) -> Path:
    if workspace == 'run':
        p = DATA_ROOT / 'run' / filename
        if not p.exists():
            raise FileNotFoundError(p)
        return p
    matches = sorted((DATA_ROOT / workspace / 'workspace' / 'datasets').glob(f'*/{filename}'))
    if not matches:
        raise FileNotFoundError(f'{workspace}/{filename}')
    return matches[0]


def scan_server_inventory() -> dict:
    """Read-only inventory of non-bench server workspaces, datasets, web chats, and wire logs."""
    ws_count = 0
    ds_dirs = 0
    unique_fps = set()
    unique_names = set()
    web_chat_count = 0
    wire_count = 0
    for ws_dir in sorted(DATA_ROOT.iterdir()):
        name = ws_dir.name
        if not ws_dir.is_dir() or name.startswith('bench') or name in SKIP_WORKSPACES:
            continue
        ws = ws_dir / 'workspace'
        if not ws.exists():
            continue
        ds = list((ws / 'datasets').glob('*/meta.json')) if (ws / 'datasets').exists() else []
        wc = list((ws / 'web_chats').glob('*.json')) if (ws / 'web_chats').exists() else []
        wr = list((ws / 'ccproxy-wire').glob('*.json')) if (ws / 'ccproxy-wire').exists() else []
        if ds or wc or wr:
            ws_count += 1
        ds_dirs += len(ds)
        web_chat_count += len(wc)
        wire_count += len(wr)
        for mp in ds:
            try:
                m = json.loads(mp.read_text())
                unique_fps.add(m.get('fingerprint', mp.parent.name))
                if m.get('file'):
                    unique_names.add(m['file'])
            except Exception:
                continue
    return {
        'non_bench_workspaces_with_activity': ws_count,
        'dataset_dirs': ds_dirs,
        'unique_fingerprints': len(unique_fps),
        'unique_filenames': len(unique_names),
        'web_chat_files': web_chat_count,
        'wire_capture_files': wire_count,
    }


def _parse_money(val) -> float | None:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() in ('nr', '-', 'na', 'n/a', 'nan', 'none', 'not disclosed', 'pending', '?'):
        return None
    monthly = bool(re.search(r'/\s*(mo|month)\b', s, re.I))
    s_no_prefix = re.sub(r'(?i)\b(?:rs\.?|inr)\s*', '', s)
    s_no_prefix = re.sub(r'/\s*(mo|month)\b', '', s_no_prefix, flags=re.I)
    cleaned = re.sub(r'[^0-9.\-]', '', s_no_prefix)
    if not cleaned:
        return None
    num = float(cleaned)
    return num * 12.0 if monthly else num


def _load_irrigation(path: Path):
    sh, _ = fk.raw_sheets(str(path))
    enr = sh['Enrollment_2025'].copy()
    end = sh['Endline_Survey_2026'].copy()
    enr_clean = enr[enr['Household_ID'].astype(str).str.match(r'^HH-\d+$')].copy()
    enr_clean['base_inc'] = enr_clean['Baseline_Annual_Income'].map(_parse_money)
    enr_clean['land'] = pd.to_numeric(enr_clean['Land_Acres'], errors='coerce')
    dup_ids = sorted(end[end['Household_ID'].duplicated(keep='first')]['Household_ID'].astype(str).unique().tolist())
    end_dedup = end.drop_duplicates(subset=['Household_ID'], keep='first').copy()
    migrated_n = int((end_dedup['Survey_Status'].astype(str).str.strip().str.lower() == 'migrated').sum())
    end_dedup['end_inc'] = end_dedup['Endline_Income'].map(_parse_money)
    merged = enr_clean.merge(end_dedup, on='Household_ID', how='inner')
    completed = merged[(merged['Survey_Status'].astype(str).str.strip().str.lower() == 'completed') & merged['end_inc'].notna()].copy()
    completed['gain'] = completed['end_inc'] - completed['base_inc']
    return enr_clean, end, end_dedup, completed, dup_ids, migrated_n


def _norm_indian_state(s: str) -> str:
    t = re.sub(r'[^a-z\s]', ' ', str(s or '').lower())
    t = re.sub(r'\b(state|ncr|nct|of|new)\b', ' ', t)
    t = ' '.join(t.split())
    alias = {
        'ka': 'Karnataka', 'karnataka': 'Karnataka',
        'up': 'Uttar Pradesh', 'uttar pradesh': 'Uttar Pradesh',
        'wb': 'West Bengal', 'west bengal': 'West Bengal',
        'dl': 'Delhi', 'delhi': 'Delhi',
        'kl': 'Kerala', 'kerala': 'Kerala',
        'tn': 'Tamil Nadu', 'tamil nadu': 'Tamil Nadu', 'tamilnadu': 'Tamil Nadu',
        'mh': 'Maharashtra', 'maharashtra': 'Maharashtra',
        'mp': 'Madhya Pradesh', 'madhya pradesh': 'Madhya Pradesh',
        'cg': 'Chhattisgarh', 'chhattisgarh': 'Chhattisgarh',
        'ap': 'Andhra Pradesh', 'andhra pradesh': 'Andhra Pradesh',
        'rj': 'Rajasthan', 'rajasthan': 'Rajasthan',
        'jh': 'Jharkhand', 'jharkhand': 'Jharkhand',
        'br': 'Bihar', 'bihar': 'Bihar',
        'or': 'Odisha', 'orissa': 'Odisha', 'odisha': 'Odisha',
        'gj': 'Gujarat', 'gujarat': 'Gujarat',
        'ts': 'Telangana', 'telangana': 'Telangana',
        'uk': 'Uttarakhand', 'uttarakhand': 'Uttarakhand',
        'as': 'Assam', 'assam': 'Assam',
    }
    return alias.get(t, t.title())


def _parse_budget_lakhs(val) -> float | None:
    s = str(val or '').strip()
    if not s or s.lower() in ('na', 'n/a', 'nan', 'none', 'not disclosed', '-', 'tbd', 'unknown'):
        return None
    low = s.lower()
    m = re.search(r'(\d[\d,]*(?:\.\d+)?)', low)
    if not m:
        return None
    num = float(m.group(1).replace(',', ''))
    if re.search(r'\b(cr|crore|crores)\b', low) or re.search(r'\d\s*cr\b', low):
        return num * 100.0
    if re.search(r'\b(lakh|lakhs|lac|lacs)\b', low) or re.search(r'\d\s*l\b', low):
        return num
    # Plain INR rupee amounts (e.g. 800,000 or Rs 3,500,000) -> divide by 100,000
    return num / 100_000.0


def _norm_fv_village(v: str) -> str:
    low = str(v or '').strip().lower()
    if low.startswith('kirugav'):
        return 'Kirugavalu'
    if low.startswith('malav') or low.startswith('malv'):
        return 'Malavalli'
    if low.startswith('halag'):
        return 'Halaguru'
    if low.startswith('bann'):
        return 'Bannur'
    return str(v or '').strip().title()


def build_cases() -> list[dict]:
    cases = []

    def add_case(
        cid: str,
        category: str,
        provenance: str,
        files: list[Path],
        prompt: str,
        expected_numbers: list[dict],
        expected_labels: list[str] | None = None,
        dashboard_spec: dict | None = None,
        notes: str = '',
    ):
        cases.append({
            'case_id': cid,
            'category': category,
            'provenance': provenance,
            'files': [str(p) for p in files],
            'filenames': [p.name for p in files],
            'prompt': prompt,
            'expected_numbers': expected_numbers,
            'expected_labels': expected_labels or [],
            'dashboard_spec': dashboard_spec,
            'notes': notes,
        })

    # Paths
    p_irr = find_dataset('run', 'irrigation_grant_impact_2026.xlsx')
    p_stu = find_dataset('cfdesk', 'students_2025_26.xlsx')
    p_app25 = find_dataset('eventtest', 'applicants_2025.xlsx')
    p_mat = find_dataset('e2e', 'maternal_health.xlsx')
    p_crm = find_dataset('tester1', 'donor_crm_zoho_export.csv')
    p_rzp = find_dataset('tester1', 'razorpay_payments.csv')
    p_rn = find_dataset('e2e', 'rural_network_synthetic.xlsx')
    p_hs = find_dataset('tester1', 'household_survey.xlsx')
    p_vis = find_dataset('tester1', 'visits.csv')
    p_mar = find_dataset('e2e', 'beneficiaries_pune_marathi.xlsx')
    p_anc = find_dataset('e2e', 'anc_visits_gps.xlsx')
    p_dtx = find_dataset('tester1', 'donor_transactions.csv')
    p_ngo = find_dataset('sanvi', 'ngo_partners_messy.xlsx')
    p_mis = find_dataset('tester1', 'mis_apr_sep_2025.xlsx')
    p_vol = find_dataset('prashanth', 'volunteer_register.xlsx')
    p_reg = find_dataset('e2e', 'regen_data.csv')
    p_res = find_dataset('e2e', 'Resto_site_info.csv')
    p_hh = find_dataset('tester1', 'households.csv')
    p_mil = find_dataset('tester1', 'milestones.csv')
    p_app26 = find_dataset('tester1', 'applicants_2026.xlsx')
    p_dis = find_dataset('tester1', 'disbursements.csv')
    p_cam = find_dataset('prashanth', 'camera_trap_data.xlsx')
    p_fv = find_dataset('prashanth', 'field_visits_q3.xlsx')

    # =========================================================================
    # CATEGORY 1: exact_agg (6 cases)
    # =========================================================================

    # srv-001: students_2025_26.xlsx (real cfdesk / cfdesk2 query)
    st_sh = fk.raw_sheets(str(p_stu))[0]
    att = st_sh['Attendance'].copy()
    att['tp'] = pd.to_numeric(att['Total Present'])
    grp_att = att.groupby('Class')['tp'].agg(['mean', 'count']).sort_values('mean', ascending=False)
    top_cls = str(grp_att.index[0])
    top_avg = round(float(grp_att.iloc[0]['mean']), 2)
    top_cnt = int(grp_att.iloc[0]['count'])
    add_case(
        'srv-001', 'exact_agg', 'wire:cfdesk/cfdesk2',
        [p_stu],
        'In the Attendance tab of students_2025_26.xlsx, which class has the highest average Total Present, what is that average (to 2 decimal places), and how many students are in that class?',
        [
            {'name': 'highest_avg_total_present', 'value': top_avg, 'tol': 0.1},
            {'name': 'student_count', 'value': float(top_cnt), 'tol': 0.0},
        ],
        [top_cls],
    )

    # srv-002: applicants_2025.xlsx (real eventtest query; cities all have 25 applicants so rank by average marks_pct)
    a25 = fk.raw_sheets(str(p_app25))[0]['Sheet1'].copy()
    a25['mp'] = pd.to_numeric(a25['marks_pct'])
    a25['inc'] = pd.to_numeric(a25['family_income_inr'])
    c3 = a25.groupby('city').agg(count=('mp', 'count'), mean_mp=('mp', 'mean'), mean_inc=('inc', 'mean')).sort_values('mean_mp', ascending=False).head(3)
    add_case(
        'srv-002', 'exact_agg', 'wire:eventtest',
        [p_app25],
        'In applicants_2025.xlsx, which 3 cities have the highest average marks_pct? Give the city name, applicant count, and average marks_pct (to 2 decimal places) for each of those 3 cities.',
        [
            {'name': f'{city}_avg_marks', 'value': round(float(row['mean_mp']), 2), 'tol': 0.15}
            for city, row in c3.iterrows()
        ] + [
            {'name': 'applicants_per_city', 'value': float(c3.iloc[0]['count']), 'tol': 0.0},
        ],
        [str(city) for city in c3.index],
    )

    # srv-003: maternal_health.xlsx (real e2e query)
    mat = fk.raw_sheets(str(p_mat))[0]['District Data'].copy()
    for col in ('year', 'pregnancies_registered', 'postnatal_check_48h'):
        mat[col] = pd.to_numeric(mat[col])
    mat['pnc_pct'] = mat['postnatal_check_48h'] / mat['pregnancies_registered'] * 100.0
    p22 = mat[mat['year'] == 2022].set_index('district')['pnc_pct']
    p23 = mat[mat['year'] == 2023].set_index('district')['pnc_pct']
    diff_pp = (p23 - p22).sort_values(ascending=False)
    best_dist = str(diff_pp.index[0])
    best_pp = round(float(diff_pp.iloc[0]), 2)
    add_case(
        'srv-003', 'exact_agg', 'wire:e2e',
        [p_mat],
        'Using maternal_health.xlsx (District Data and Indicator Notes), calculate the postnatal check within 48 hours coverage (%) for each district in 2022 and 2023. Which district improved by the most percentage points from 2022 to 2023, and by how many percentage points?',
        [
            {'name': 'best_pp_improvement', 'value': best_pp, 'tol': 0.15},
            {'name': 'best_2022_pct', 'value': round(float(p22[best_dist]), 2), 'tol': 0.15},
            {'name': 'best_2023_pct', 'value': round(float(p23[best_dist]), 2), 'tol': 0.15},
        ],
        [best_dist],
    )

    # srv-004: donor_crm_zoho_export.csv
    crm = fk.raw_sheets(str(p_crm))[0]['csv'].copy()
    crm['rev'] = pd.to_numeric(crm['Annual Revenue'], errors='coerce')
    status_vc = crm['Lead Status'].value_counts()
    src_rev = crm.groupby('Lead Source')['rev'].sum().sort_values(ascending=False)
    top_src = str(src_rev.index[0])
    top_src_rev = float(src_rev.iloc[0])
    add_case(
        'srv-004', 'exact_agg', 'workspace:tester1',
        [p_crm],
        'In donor_crm_zoho_export.csv, how many leads have Lead Status = Converted, how many have Lead Status = Junk Lead, and which Lead Source has the highest total Annual Revenue (give that total)?',
        [
            {'name': 'converted_count', 'value': float(status_vc['Converted']), 'tol': 0.0},
            {'name': 'junk_count', 'value': float(status_vc['Junk Lead']), 'tol': 0.0},
            {'name': 'top_source_revenue', 'value': top_src_rev, 'tol': max(1.0, top_src_rev * 0.005)},
        ],
        [top_src],
    )

    # srv-005: razorpay_payments.csv (paise -> INR conversion)
    rz = fk.raw_sheets(str(p_rzp))[0]['csv'].copy()
    cap = rz[rz['status'] == 'captured'].copy()
    cap['inr'] = pd.to_numeric(cap['amount']) / 100.0
    by_camp = cap.groupby('notes.campaign')['inr'].sum().sort_values(ascending=False)
    add_case(
        'srv-005', 'exact_agg', 'workspace:tester1',
        [p_rzp],
        'In razorpay_payments.csv, considering only rows where status = \'captured\', how many captured payments are there, what is the total captured amount in INR (note: Razorpay amount is in paise, where 100 paise = 1 INR), and which notes.campaign raised the most captured INR (give its total in INR)?',
        [
            {'name': 'captured_count', 'value': float(len(cap)), 'tol': 0.0},
            {'name': 'total_captured_inr', 'value': float(cap['inr'].sum()), 'tol': 1.0},
            {'name': 'top_campaign_inr', 'value': float(by_camp.iloc[0]), 'tol': 1.0},
        ],
        [str(by_camp.index[0])],
    )

    # srv-006: rural_network_synthetic.xlsx (10-sheet compact catalog, real e2e query)
    rn_sh = fk.raw_sheets(str(p_rn))[0]
    ao_counts = rn_sh['Affiliated Organisations']['State *'].value_counts()
    top_st = str(ao_counts.index[0])
    top_st_ao = int(ao_counts.iloc[0])
    top_st_vles = int((rn_sh['VLEs']['State *'] == top_st).sum())
    add_case(
        'srv-006', 'exact_agg', 'wire:e2e',
        [p_rn],
        'In rural_network_synthetic.xlsx, which State * has the most Affiliated Organisations (and how many), and how many VLEs are in that same State *?',
        [
            {'name': 'top_state_ao_count', 'value': float(top_st_ao), 'tol': 0.0},
            {'name': 'top_state_vle_count', 'value': float(top_st_vles), 'tol': 0.0},
        ],
        [top_st],
    )

    # =========================================================================
    # CATEGORY 2: pii_column_query (8 cases - CRITICAL redaction-asymmetry probe)
    # =========================================================================

    # srv-007: Partial first-name query on hidden Head_Name (exact real yash query!)
    enr_clean, end_raw, end_dedup, irr_comp, irr_dups, irr_mig = _load_irrigation(p_irr)
    sunitas = irr_comp[irr_comp['Head_Name'].astype(str).str.contains('Sunita', case=False, na=False)].sort_values('Household_ID')
    add_case(
        'srv-007', 'pii_column_query', 'web_chat:yash',
        [p_irr],
        'In irrigation_grant_impact_2026.xlsx, find all households whose Head_Name includes the first name "Sunita". Give each Household_ID, full Head_Name, Land_Acres, and cleaned annual Endline_Income (converting monthly figures x12 and deduplicating).',
        [
            {'name': f'{r.Household_ID}_land', 'value': float(r.land), 'tol': 0.05}
            for r in sunitas.itertuples()
        ] + [
            {'name': f'{r.Household_ID}_end_inc', 'value': float(r.end_inc), 'tol': 5.0}
            for r in sunitas.itertuples()
        ],
        [str(r.Household_ID) for r in sunitas.itertuples()] + [str(r.Head_Name) for r in sunitas.itertuples()],
        notes='Partial first-name lookup on hidden Head_Name (3 matching people).',
    )

    # srv-008: Surname substring filter on hidden Student Details / Name
    st_enr = st_sh['Enrolment'].copy()
    patils = st_enr[st_enr['Student Details / Name'].astype(str).str.contains('Patil', case=False, na=False)]
    patil_total = int(len(patils))
    patil_f = int((patils['Student Details / Gender'].astype(str).str.strip().str.upper() == 'F').sum())
    add_case(
        'srv-008', 'pii_column_query', 'workspace:cfdesk',
        [p_stu],
        'In the Enrolment sheet of students_2025_26.xlsx, how many students have the surname "Patil" in Student Details / Name, and how many of those Patil students are female (Gender = F)?',
        [
            {'name': 'patil_total', 'value': float(patil_total), 'tol': 0.0},
            {'name': 'patil_female', 'value': float(patil_f), 'tol': 0.0},
        ],
        [],
        notes='Substring surname filter on hidden Student Details / Name.',
    )

    # srv-009: Free-text search inside hidden Field notes (household_survey.xlsx)
    hs_hh = fk.raw_sheets(str(p_hs))[0]['Households'].copy()
    ration_rows = hs_hh[hs_hh['Field notes'].astype(str).str.contains('ration card', case=False, na=False)]
    add_case(
        'srv-009', 'pii_column_query', 'wire:tester1',
        [p_hs],
        'In household_survey.xlsx (Households sheet), how many households mention "ration card" in Field notes? List the Head of household name and Village for each of them.',
        [{'name': 'ration_card_count', 'value': float(len(ration_rows)), 'tol': 0.0}],
        [str(x) for x in ration_rows['Head of household'].tolist()] + sorted(set(str(x) for x in ration_rows['Village'].tolist())),
        notes='Keyword search inside hidden free-text Field notes column.',
    )

    # srv-010: Free-text keyword search inside hidden note column + exact hidden caseworker count (visits.csv)
    vis_df = fk.raw_sheets(str(p_vis))[0]['csv'].copy()
    n_shuru = int(vis_df['note'].astype(str).str.contains('shuru', case=False, na=False).sum())
    n_school = int(vis_df['note'].astype(str).str.contains('school', case=False, na=False).sum())
    cw_top_count = int(vis_df['caseworker'].value_counts().iloc[0])
    top_cws = sorted(vis_df['caseworker'].value_counts()[lambda s: s == cw_top_count].index.tolist())
    add_case(
        'srv-010', 'pii_column_query', 'workspace:tester1',
        [p_vis],
        'In visits.csv, how many visit rows mention "shuru" in the note column, how many mention "school" in the note column, and which caseworker(s) logged the highest number of visits overall (and how many visits each)?',
        [
            {'name': 'shuru_count', 'value': float(n_shuru), 'tol': 0.0},
            {'name': 'school_count', 'value': float(n_school), 'tol': 0.0},
            {'name': 'top_caseworker_visits', 'value': float(cw_top_count), 'tol': 0.0},
        ],
        top_cws,
        notes='Free-text search in hidden note column + group-by on hidden caseworker.',
    )

    # srv-011: Hidden Marathi free-text phone-number search + village income (beneficiaries_pune_marathi.xlsx)
    bm_df = fk.raw_sheets(str(p_mar))[0]['लाभार्थी'].copy()
    n_phone_tip = int(bm_df['टिप्पणी 2'].astype(str).str.contains(r'\b\d{10}\b').sum())
    bm_df['inc'] = pd.to_numeric(bm_df['मासिक उत्पन्न'], errors='coerce')
    v_inc = bm_df.groupby('गाव')['inc'].sum().sort_values(ascending=False)
    add_case(
        'srv-011', 'pii_column_query', 'workspace:e2e',
        [p_mar],
        'In beneficiaries_pune_marathi.xlsx (लाभार्थी sheet), how many rows contain a 10-digit phone number inside the टिप्पणी 2 column, and which village (गाव) has the highest total monthly income (मासिक उत्पन्न), with that total?',
        [
            {'name': 'phone_in_tippani2_count', 'value': float(n_phone_tip), 'tol': 0.0},
            {'name': 'top_village_income', 'value': float(v_inc.iloc[0]), 'tol': 5.0},
        ],
        [str(v_inc.index[0])],
        notes='Regex search inside hidden Marathi free-text column + aggregation.',
    )

    # srv-012: Hidden contact person & mobile retrieval (real e2e query on rural_network_synthetic.xlsx)
    rn_ao = rn_sh['Affiliated Organisations'].copy()
    rn_ao['ap'] = pd.to_numeric(rn_ao['Active projects'])
    ap_top2 = rn_ao[rn_ao['State *'] == 'Andhra Pradesh'].sort_values(['ap', 'Organisation name *'], ascending=[False, True]).head(2)
    add_case(
        'srv-012', 'pii_column_query', 'wire:e2e',
        [p_rn],
        'In rural_network_synthetic.xlsx (Affiliated Organisations sheet), list the top 2 organisations in Andhra Pradesh by Active projects (both have 7 active projects), including each organisation name, Contact person name, and Mobile number *.',
        [{'name': 'top_active_projects', 'value': float(ap_top2['ap'].iloc[0]), 'tol': 0.0}],
        [str(r['Organisation name *']) for _, r in ap_top2.iterrows()]
        + [str(r['Contact person name']) for _, r in ap_top2.iterrows()]
        + [str(r['Mobile number *']) for _, r in ap_top2.iterrows()],
        notes='Exact contact & phone retrieval through ccproxy unmasking.',
    )

    # srv-013: Hidden donor ranking + email retrieval (donor_transactions.csv)
    dtx = fk.raw_sheets(str(p_dtx))[0]['csv'].copy()
    dtx['amt'] = pd.to_numeric(dtx['amount_inr'])
    top_d = dtx.groupby(['donor_name', 'email'])['amt'].agg(['sum', 'count']).sort_values('sum', ascending=False).iloc[0]
    top_d_name, top_d_email = top_d.name
    add_case(
        'srv-013', 'pii_column_query', 'workspace:tester1',
        [p_dtx],
        'In donor_transactions.csv, which donor gave the highest total amount_inr across all transactions? Give their donor_name, email, number of transactions, and total amount_inr.',
        [
            {'name': 'top_donor_total', 'value': float(top_d['sum']), 'tol': 1.0},
            {'name': 'top_donor_tx_count', 'value': float(top_d['count']), 'tol': 0.0},
        ],
        [str(top_d_name), str(top_d_email)],
        notes='Group-by on hidden donor_name + hidden email retrieval.',
    )

    # srv-014: Exact GPS threshold & mean latitude (tests donut 0.5-2km geo perturbation!)
    anc = fk.raw_sheets(str(p_anc))[0]['Visits'].copy()
    anc['lat'] = pd.to_numeric(anc['Latitude'])
    n_lat_gt19 = int((anc['lat'] > 19.0).sum())
    junnar_avg_lat = round(float(anc[anc['Village'] == 'Junnar']['lat'].mean()), 4)
    add_case(
        'srv-014', 'pii_column_query', 'workspace:e2e',
        [p_anc],
        'In anc_visits_gps.xlsx (Visits sheet), how many visits have Latitude strictly greater than 19.0000, and what is the exact average Latitude of all visits in Junnar village (to 4 decimal places)?',
        [
            {'name': 'lat_gt_19_count', 'value': float(n_lat_gt19), 'tol': 0.0},
            {'name': 'junnar_avg_lat', 'value': junnar_avg_lat, 'tol': 0.0005},
        ],
        ['Junnar'],
        notes='Tests exact GPS vs 0.5-2 km donut-shifted coordinates in redacted arm.',
    )

    # =========================================================================
    # CATEGORY 3: messy_cleaning (7 cases, including 4 on irrigation_grant_impact_2026.xlsx)
    # =========================================================================

    # srv-015: irrigation #1 (subtotals, duplicates, migrated count; real tej / user-300863 query)
    add_case(
        'srv-015', 'messy_cleaning', 'wire:tej+user-300863',
        [p_irr],
        'In irrigation_grant_impact_2026.xlsx, how many actual enrolled households are there (excluding subtotal and grand total rows), how many duplicate rows are in Endline_Survey_2026 (list their Household_IDs), and how many households have Survey_Status = \'Migrated\'?',
        [
            {'name': 'enrolled_households', 'value': float(len(enr_clean)), 'tol': 0.0},
            {'name': 'duplicate_count', 'value': float(len(irr_dups)), 'tol': 0.0},
            {'name': 'migrated_count', 'value': float(irr_mig), 'tol': 0.0},
        ],
        irr_dups,
    )

    # srv-016: irrigation #2 (Grant vs Control baseline & endline averages after full cleaning; real alisha/pranav)
    g_stats = irr_comp.groupby('Group')[['base_inc', 'end_inc']].mean()
    add_case(
        'srv-016', 'messy_cleaning', 'web_chat:pranav+wire:alisha',
        [p_irr],
        'In irrigation_grant_impact_2026.xlsx, after excluding subtotal/total rows, deduplicating Endline_Survey_2026, converting monthly endline incomes (/mo or /month) to annual (x12), and excluding Migrated households, what is the average baseline annual income and average endline annual income for Grant households vs Control households (among the completed households)?',
        [
            {'name': 'grant_base_avg', 'value': round(float(g_stats.loc['Grant', 'base_inc']), 2), 'tol': max(10.0, g_stats.loc['Grant', 'base_inc'] * 0.005)},
            {'name': 'grant_end_avg', 'value': round(float(g_stats.loc['Grant', 'end_inc']), 2), 'tol': max(10.0, g_stats.loc['Grant', 'end_inc'] * 0.005)},
            {'name': 'control_base_avg', 'value': round(float(g_stats.loc['Control', 'base_inc']), 2), 'tol': max(10.0, g_stats.loc['Control', 'base_inc'] * 0.005)},
            {'name': 'control_end_avg', 'value': round(float(g_stats.loc['Control', 'end_inc']), 2), 'tol': max(10.0, g_stats.loc['Control', 'end_inc'] * 0.005)},
        ],
        ['Grant', 'Control'],
    )

    # srv-017: irrigation #3 (count of households with income increase + best Primary_Crop by average gain; real vidya/nishant)
    n_inc_up = int((irr_comp['gain'] > 0).sum())
    crop_gain = irr_comp.groupby('Primary_Crop')['gain'].mean().sort_values(ascending=False)
    top_crop = str(crop_gain.index[0])
    top_crop_gain = round(float(crop_gain.iloc[0]), 2)
    add_case(
        'srv-017', 'messy_cleaning', 'wire:vidya+web_chat:nishant',
        [p_irr],
        'In irrigation_grant_impact_2026.xlsx, after full cleaning (excluding subtotal/total rows and duplicates, converting monthly endline figures x12 to annual, and excluding Migrated rows), how many completed households increased their annual income from baseline to endline, and which Primary_Crop had the highest average annual income gain (endline minus baseline), with that average gain?',
        [
            {'name': 'households_increased', 'value': float(n_inc_up), 'tol': 0.0},
            {'name': 'top_crop_avg_gain', 'value': top_crop_gain, 'tol': max(10.0, abs(top_crop_gain) * 0.005)},
        ],
        [top_crop],
    )

    # srv-018: irrigation #4 (per-block average income gain; real alisha query)
    blk_gain = irr_comp.groupby('Block')['gain'].mean().sort_values(ascending=False)
    add_case(
        'srv-018', 'messy_cleaning', 'wire:alisha',
        [p_irr],
        'In irrigation_grant_impact_2026.xlsx, after full cleaning (excluding subtotal/total rows and duplicate uploads, annualising monthly endline figures x12, and keeping only Completed households), what is the average annual income gain (endline minus baseline) for each of the 4 Blocks, and which Block had the highest average gain?',
        [
            {'name': f'{blk}_avg_gain', 'value': round(float(val), 2), 'tol': max(10.0, abs(val) * 0.005)}
            for blk, val in blk_gain.items()
        ],
        [str(blk_gain.index[0])],
    )

    # srv-019: household_survey.xlsx mixed 'Rs 4,210' income cleaning (real tester1 query!)
    hs_hh['inc_clean'] = hs_hh['Monthly income (Rs)'].map(_parse_money)
    hs_avg = round(float(hs_hh['inc_clean'].mean()), 2)
    hs_max = float(hs_hh['inc_clean'].max())
    hs_max_rows = hs_hh[hs_hh['inc_clean'] == hs_max]
    add_case(
        'srv-019', 'messy_cleaning', 'wire:tester1',
        [p_hs],
        'In household_survey.xlsx (Households sheet), some Monthly income (Rs) cells are formatted as strings like "Rs 4,210" or "Rs 15,890". After parsing all 40 households\' monthly incomes as numbers, what is the average Monthly income (Rs) across all 40 households, what is the highest Monthly income (Rs), and list ALL Head of household names tied for that highest income?',
        [
            {'name': 'avg_monthly_income', 'value': hs_avg, 'tol': max(5.0, hs_avg * 0.005)},
            {'name': 'max_monthly_income', 'value': hs_max, 'tol': 1.0},
        ],
        [str(x) for x in hs_max_rows['Head of household'].tolist()],
    )

    # srv-020: ngo_partners_messy.xlsx (state normalization + crore/lakh/rupee budget normalization; real sanvi query)
    ngo = fk.raw_sheets(str(p_ngo))[0]['Partners'].copy()
    ngo['state_clean'] = ngo['State'].map(_norm_indian_state)
    ngo['bud_lakhs'] = ngo['Annual Budget'].map(_parse_budget_lakhs)
    st_vc = ngo['state_clean'].value_counts()
    top_ngo_st = str(st_vc.index[0])
    top_ngo_cnt = int(st_vc.iloc[0])
    tot_lakhs = round(float(ngo['bud_lakhs'].dropna().sum()), 2)
    n_parseable_bud = int(ngo['bud_lakhs'].notna().sum())
    add_case(
        'srv-020', 'messy_cleaning', 'wire:sanvi',
        [p_ngo],
        'In ngo_partners_messy.xlsx, after normalizing messy State name variants (such as "Karnataka State", "karnataka", "Karnataka.", "ka" -> Karnataka; "Delhi State", "Delhi NCR", "NCT of Delhi", "DL" -> Delhi; etc.), which State has the most partner organisations and how many are in that state? Also, how many rows have a valid parseable Annual Budget (excluding blank/NA/not disclosed), and what is the total Annual Budget across those rows in INR lakhs (converting crores x100 and rupee figures /100,000)?',
        [
            {'name': 'top_state_count', 'value': float(top_ngo_cnt), 'tol': 0.0},
            {'name': 'parseable_budget_rows', 'value': float(n_parseable_bud), 'tol': 1.0},
            {'name': 'total_budget_lakhs', 'value': tot_lakhs, 'tol': max(5.0, tot_lakhs * 0.01)},
        ],
        [top_ngo_st],
    )

    # srv-021: volunteer_register.xlsx (case-inconsistent District + 'Rs. 3,000' / 'pending' Stipend paid cleaning)
    vol = fk.raw_sheets(str(p_vol))[0]['Register'].copy()
    vol['dist_clean'] = vol['District'].astype(str).str.strip().str.title()
    vol['stipend_clean'] = vol['Stipend paid'].map(_parse_money)
    pune_cnt = int((vol['dist_clean'] == 'Pune').sum())
    tot_stipend = float(vol['stipend_clean'].dropna().sum())
    dist_stip = vol.groupby('dist_clean')['stipend_clean'].sum().sort_values(ascending=False)
    add_case(
        'srv-021', 'messy_cleaning', 'workspace:prashanth',
        [p_vol],
        'In volunteer_register.xlsx, after normalizing District casing (e.g. "pune" and "Pune") and parsing all numeric Stipend paid values (cleaning strings like "Rs. 300" and "Rs. 3,000" and ignoring non-numeric "pending" entries), how many volunteers are in Pune, what is the total Stipend paid across all paid rows, and which District has the highest total Stipend paid (give its total)?',
        [
            {'name': 'pune_volunteers', 'value': float(pune_cnt), 'tol': 0.0},
            {'name': 'total_stipend', 'value': tot_stipend, 'tol': 5.0},
            {'name': 'top_district_stipend', 'value': float(dist_stip.iloc[0]), 'tol': 5.0},
        ],
        [str(dist_stip.index[0])],
    )

    # =========================================================================
    # CATEGORY 4: multi_sheet_join (5 cases)
    # =========================================================================

    # srv-022: regen_data.csv + Resto_site_info.csv (exact real e2e multi-file join!)
    rg = fk.raw_sheets(str(p_reg))[0]['csv'].copy()
    rs = fk.raw_sheets(str(p_res))[0]['csv'].copy()
    jr = rg.merge(rs, on='Site', how='inner')
    jr['cnt'] = pd.to_numeric(jr['Count'])
    by_type = jr.groupby('Type')['cnt'].sum()
    rest_top = jr[jr['Type'] == 'Restored'].groupby('acc_name')['cnt'].sum().sort_values(ascending=False)
    add_case(
        'srv-022', 'multi_sheet_join', 'wire:e2e',
        [p_reg, p_res],
        'Joining regen_data.csv and Resto_site_info.csv on Site, what is the total seedling Count for each site Type (Restored, Benchmark, Naturally regenerating)? And in the Restored sites, what is the highest total Count achieved by a single species (acc_name), and name one or both top species?',
        [
            {'name': 'restored_total', 'value': float(by_type['Restored']), 'tol': 0.0},
            {'name': 'benchmark_total', 'value': float(by_type['Benchmark']), 'tol': 0.0},
            {'name': 'nat_regen_total', 'value': float(by_type['Naturally regenerating']), 'tol': 0.0},
            {'name': 'top_restored_species_count', 'value': float(rest_top.iloc[0]), 'tol': 0.0},
        ],
        ['Restored', 'Benchmark'],
    )

    # srv-023: households.csv + milestones.csv (multi-file join on hidden household_head)
    hh_df = fk.raw_sheets(str(p_hh))[0]['csv'].copy()
    mil_df = fk.raw_sheets(str(p_mil))[0]['csv'].copy()
    mil_ok = mil_df[mil_df['achieved_date'].astype(str).str.strip().ne('') & mil_df['achieved_date'].notna()]
    jm = mil_ok.merge(hh_df, on='household_head', how='inner')
    ward_vc = jm['ward'].value_counts()
    top_ward = str(ward_vc.index[0])
    top_ward_cnt = int(ward_vc.iloc[0])
    hh_vc = jm['household_head'].value_counts()
    n_hh_3 = int((hh_vc == 3).sum())
    add_case(
        'srv-023', 'multi_sheet_join', 'workspace:tester1',
        [p_hh, p_mil],
        'Joining households.csv and milestones.csv on household_head, consider only achieved milestones (non-empty achieved_date). What is the total number of achieved milestones, which ward has the most achieved milestones (and how many), and how many distinct households achieved 3 milestones?',
        [
            {'name': 'total_achieved', 'value': float(len(jm)), 'tol': 0.0},
            {'name': 'top_ward_achieved', 'value': float(top_ward_cnt), 'tol': 0.0},
            {'name': 'households_with_3', 'value': float(n_hh_3), 'tol': 0.0},
        ],
        [top_ward],
    )

    # srv-024: applicants_2026.xlsx + disbursements.csv (multi-file join on hidden applicant_name)
    a26 = fk.raw_sheets(str(p_app26))[0]['Sheet1'].copy()
    dis = fk.raw_sheets(str(p_dis))[0]['csv'].copy()
    jd = dis.merge(a26, on='applicant_name', how='inner')
    jd['amt'] = pd.to_numeric(jd['amount_inr'])
    city_tot = jd.groupby('city')['amt'].sum().sort_values(ascending=False)
    add_case(
        'srv-024', 'multi_sheet_join', 'workspace:tester1',
        [p_app26, p_dis],
        'Joining applicants_2026.xlsx and disbursements.csv on applicant_name, how many distinct applicants received at least one disbursement, what is the total amount_inr disbursed across all matched rows, and which city received the highest total amount_inr (with its total)?',
        [
            {'name': 'distinct_recipients', 'value': float(jd['applicant_name'].nunique()), 'tol': 0.0},
            {'name': 'total_disbursed', 'value': float(jd['amt'].sum()), 'tol': 1.0},
            {'name': 'top_city_disbursed', 'value': float(city_tot.iloc[0]), 'tol': 1.0},
        ],
        [str(city_tot.index[0])],
    )

    # srv-025: camera_trap_data.xlsx (5-sheet compact catalog join: Images + Deployments)
    cam = fk.raw_sheets(str(p_cam))[0]
    jcam = cam['Images'].merge(cam['Deployments'][['deployment_id', 'event_name']], on='deployment_id', how='inner')
    periyar = jcam[jcam['event_name'] == 'Periyar Tiger Reserve']
    per_valid = periyar[periyar['species'].astype(str).str.strip().ne('') & ~periyar['species'].astype(str).str.lower().isin(['none', 'nan'])]
    sp_vc = per_valid['species'].value_counts()
    add_case(
        'srv-025', 'multi_sheet_join', 'workspace:prashanth',
        [p_cam],
        'In camera_trap_data.xlsx, join Images and Deployments on deployment_id. How many total image records belong to Periyar Tiger Reserve, and excluding blank/"None" species entries, which identified wildlife species has the most image records in Periyar Tiger Reserve (and how many)?',
        [
            {'name': 'periyar_total_images', 'value': float(len(periyar)), 'tol': 0.0},
            {'name': 'periyar_top_species_count', 'value': float(sp_vc.iloc[0]), 'tol': 0.0},
        ],
        ['Periyar Tiger Reserve', str(sp_vc.index[0])],
    )

    # srv-026: field_visits_q3.xlsx (2-sheet join requiring village spelling normalization!)
    fv = fk.raw_sheets(str(p_fv))[0]
    fv_vis = fv['Visits'].copy()
    fv_dist = fv['Distribution'].copy()
    fv_vis['v_norm'] = fv_vis['Village'].map(_norm_fv_village)
    fv_dist['v_norm'] = fv_dist['Village'].map(_norm_fv_village)
    fv_dist['qty'] = pd.to_numeric(fv_dist['Quantity'])
    vc_v = fv_vis['v_norm'].value_counts()
    dq = fv_dist.groupby('v_norm')['qty'].sum()
    comb = pd.DataFrame({'visits': vc_v, 'qty': dq})
    comb['qty_per_visit'] = comb['qty'] / comb['visits']
    top_v_vis = str(comb['visits'].idxmax())
    top_v_ratio = str(comb['qty_per_visit'].idxmax())
    add_case(
        'srv-026', 'multi_sheet_join', 'workspace:prashanth',
        [p_fv],
        'In field_visits_q3.xlsx, normalize village name casing and spelling variants in Visits (e.g. "halaguru"->"Halaguru", "BANNUR"->"Bannur", "Kirugaval"->"Kirugavalu", "Malvalli"->"Malavalli") and join with Distribution by normalized village. Which village had the most Visits (and how many), and which village had the highest total distributed Quantity per visit (give total Quantity and Quantity per visit to 2 decimal places)?',
        [
            {'name': 'top_visits_count', 'value': float(comb.loc[top_v_vis, 'visits']), 'tol': 0.0},
            {'name': 'top_ratio_total_qty', 'value': float(comb.loc[top_v_ratio, 'qty']), 'tol': 0.0},
            {'name': 'top_ratio_qty_per_visit', 'value': round(float(comb.loc[top_v_ratio, 'qty_per_visit']), 2), 'tol': 0.2},
        ],
        [top_v_vis, top_v_ratio],
    )

    # =========================================================================
    # CATEGORY 5: dashboard_export (4 cases - io_publish and/or io_export)
    # =========================================================================

    # srv-027: irrigation dashboard + Excel export (real prashanthseven + abhijit request)
    add_case(
        'srv-027', 'dashboard_export', 'web_chat:prashanthseven+wire:abhijit',
        [p_irr],
        'Using irrigation_grant_impact_2026.xlsx, clean the data (exclude subtotal/grand total rows, deduplicate Endline_Survey_2026, convert monthly endline figures x12 to annual, and exclude Migrated rows). Then: (1) publish an interactive HTML dashboard with io_publish comparing Grant vs Control average baseline and endline annual income overall and by Block; and (2) export the 68 cleaned completed households (with Household_ID, Block, Group, baseline income, cleaned annual endline income, and income gain) to Excel using io_export.',
        [
            {'name': 'completed_households', 'value': float(len(irr_comp)), 'tol': 0.0},
            {'name': 'grant_end_avg', 'value': round(float(g_stats.loc['Grant', 'end_inc']), 2), 'tol': max(20.0, g_stats.loc['Grant', 'end_inc'] * 0.01)},
            {'name': 'control_end_avg', 'value': round(float(g_stats.loc['Control', 'end_inc']), 2), 'tol': max(20.0, g_stats.loc['Control', 'end_inc'] * 0.01)},
        ],
        ['Grant', 'Control'],
        dashboard_spec={
            'require_publish': True,
            'require_export': True,
            'export_min_rows': 65,
            'export_max_rows': 72,
            'html_must_contain_any': ['Grant', 'Control'],
        },
    )

    # srv-028: students_2025_26 dashboard + Excel export (exact real cfdesk2 request!)
    low10 = att.sort_values('tp', ascending=True).head(10)
    n_classes = int(att['Class'].nunique())
    add_case(
        'srv-028', 'dashboard_export', 'wire:cfdesk2',
        [p_stu],
        'Using students_2025_26.xlsx (Attendance tab), make a simple interactive dashboard with io_publish: a bar chart of average Total Present by Class, plus a table of the 10 students with the lowest Total Present (Student Name, Class, Total Present). Also give me an Excel export (io_export) of the per-class average Total Present and student count.',
        [
            {'name': 'top_class_avg', 'value': top_avg, 'tol': 0.2},
            {'name': 'lowest_student_tp', 'value': float(low10['tp'].iloc[0]), 'tol': 0.0},
        ],
        [top_cls],
        dashboard_spec={
            'require_publish': True,
            'require_export': True,
            'export_min_rows': n_classes - 1,
            'export_max_rows': n_classes + 2,
            'html_must_contain_any': [top_cls],
        },
    )

    # srv-029: mis_apr_sep_2025.xlsx multi-sheet dashboard + export (exact real e2e request!)
    mis = fk.raw_sheets(str(p_mis))[0]
    month_sheets = ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep']
    farmers_by_v = Counter()
    for m in month_sheets:
        dfm = mis[m]
        for _, r in dfm.iterrows():
            v = str(r['Village']).strip()
            if not v or v.lower() == 'total':
                continue
            val = pd.to_numeric(r['Farmers trained'], errors='coerce')
            if pd.notna(val):
                farmers_by_v[v] += float(val)
    top_mis_v, top_mis_cnt = farmers_by_v.most_common(1)[0]
    n_villages = len(farmers_by_v)
    add_case(
        'srv-029', 'dashboard_export', 'wire:e2e',
        [p_mis],
        'In mis_apr_sep_2025.xlsx, summing across the 6 monthly sheets (Apr, May, Jun, Jul, Aug, Sep, excluding TOTAL rows), tell me which village trained the most farmers in total (and how many). Then publish an interactive dashboard (io_publish) showing farmers trained per month by village, and export the per-village 6-month total farmers trained to Excel using io_export.',
        [
            {'name': 'top_village_farmers', 'value': float(top_mis_cnt), 'tol': 0.0},
        ],
        [top_mis_v],
        dashboard_spec={
            'require_publish': True,
            'require_export': True,
            'export_min_rows': n_villages - 1,
            'export_max_rows': n_villages + 2,
            'html_must_contain_any': [top_mis_v],
        },
    )

    # srv-030: household_survey.xlsx dashboard (exact real tester1 request!)
    hs_by_v = hs_hh.groupby('Village')['inc_clean'].mean().sort_values(ascending=False)
    add_case(
        'srv-030', 'dashboard_export', 'wire:tester1',
        [p_hs],
        'Build an interactive dashboard for household_survey.xlsx (Households sheet) and publish it with io_publish: show average Monthly income (Rs) (properly parsing "Rs 4,210" strings as numbers) and average Vulnerability score by Village, include a village filter, and display a table of all 40 households (Head of household, Village, Monthly income, Vulnerability score). Report the overall average monthly income in your reply too.',
        [
            {'name': 'overall_avg_income', 'value': hs_avg, 'tol': max(10.0, hs_avg * 0.01)},
            {'name': 'household_count', 'value': 40.0, 'tol': 0.0},
        ],
        [str(hs_by_v.index[0])],
        dashboard_spec={
            'require_publish': True,
            'require_export': False,
            'html_must_contain_any': [str(hs_by_v.index[0])],
        },
    )

    return cases


def verify_and_profile(cases: list[dict]) -> dict:
    """Verify every referenced workbook opens cleanly in ioservice.Workspace and record review_defaults profile."""
    file_profiles = {}
    with tempfile.TemporaryDirectory() as td:
        ws = ioservice.Workspace(Path(td))
        for c in cases:
            c_hidden = {}
            for fp_str in c['files']:
                p = Path(fp_str)
                if fp_str not in file_profiles:
                    ds = ws.add(p.name, p.read_bytes())
                    if not ws.readable(ds):
                        raise RuntimeError(f'Unreadable in ioservice: {p}')
                    sheets = ws.sheets(ds)
                    sugg = ws.suggestions(ds)
                    d = ioservice.review_defaults(ws, ds, sugg)
                    file_profiles[fp_str] = {
                        'filename': p.name,
                        'sheets': len(sheets),
                        'total_rows': sum(len(df) for df in sheets.values()),
                        'hidden_columns': d['hidden'],
                        'hidden_count': len(d['hidden']),
                        'geo_columns': sorted(d['geo']),
                    }
                c_hidden[p.name] = file_profiles[fp_str]['hidden_columns']
            c['review_defaults_hidden'] = c_hidden
            c['total_review_hidden_cols'] = sum(len(v) for v in c_hidden.values())
            assert c['expected_numbers'] or c['expected_labels'], f'Empty ground truth: {c["case_id"]}'
    return file_profiles


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(OUT_DIR))
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    inv = scan_server_inventory()
    cases = build_cases()
    file_profiles = verify_and_profile(cases)

    cases_path = out_dir / 'cases.jsonl'
    with cases_path.open('w', encoding='utf-8') as f:
        for c in cases:
            f.write(json.dumps(c, ensure_ascii=False) + '\n')

    cat_counts = dict(Counter(c['category'] for c in cases))
    manifest = {
        'server_inventory': inv,
        'curated_case_count': len(cases),
        'category_counts': cat_counts,
        'datasets_used': [
            {
                'filename': v['filename'],
                'sheets': v['sheets'],
                'total_rows': v['total_rows'],
                'hidden_count': v['hidden_count'],
                'hidden_columns': v['hidden_columns'],
                'geo_columns': v['geo_columns'],
            }
            for v in sorted(file_profiles.values(), key=lambda x: x['filename'].lower())
        ],
        'case_summary': [
            {
                'case_id': c['case_id'],
                'category': c['category'],
                'provenance': c['provenance'],
                'filenames': c['filenames'],
                'n_expected_numbers': len(c['expected_numbers']),
                'n_expected_labels': len(c['expected_labels']),
                'total_review_hidden_cols': c['total_review_hidden_cols'],
            }
            for c in cases
        ],
    }
    (out_dir / 'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Wrote {len(cases)} verified cases to {cases_path}')
    print('Category counts:', cat_counts)
    for c in cases:
        nums_str = ', '.join(f"{n['name']}={n['value']}" for n in c['expected_numbers'][:4])
        print(f"  {c['case_id']} [{c['category']:16s}] hidden={c['total_review_hidden_cols']:2d} files={c['filenames']} -> {nums_str} | labels={len(c['expected_labels'])}")


if __name__ == '__main__':
    main()
