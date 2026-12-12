#!/usr/bin/env python3
"""Read-only web UI to review all Witness Lab benchmark results over Tailscale.

Serves 4 tabs:
  1. Arm 1: Scripted (Pinecrest)
  2. Arm 2: Agent Roleplay (Kolar)
  3. Arm 3: Human Speech (EDACC)
  4. Part 2: Multi-User Conflict

For each arm:
  - Raw audio playback (HTTP Range supported for scrubbing)
  - Journalist (STT transcript + reference comparison + WER/fact metrics)
  - Clerk (categorized summaries)
  - Historian (proposals JSON + rendered history.xlsx sheets + download link)
  - Exact SKILL.md files that produced the outputs
  - In Part 2: User A vs User B side-by-side audio/transcript/summaries,
    memory.md vs memory.conflict_userB.md collision, sync events, and merged Excel.

Usage:
  .venv/bin/python experiments/witness-lab/bench_review_ui.py --host 0.0.0.0 --port 8891
"""
import argparse
import hashlib
import html
import json
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import openpyxl

ROOT = Path('/tmp/witness-lab-runtime/bench')
AUDIO_DIR = ROOT / 'audio'


def read_text_safe(p: Path) -> str:
    return p.read_text(encoding='utf-8') if p.exists() else '(file not found)'


def load_excel_sheets(xlsx_path: Path) -> list[dict]:
    if not xlsx_path.exists():
        return []
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    out = []
    for name in wb.sheetnames:
        ws = wb[name]
        rows = [
            ['' if v is None else str(v) for v in r]
            for r in ws.iter_rows(values_only=True)
        ]
        header = rows[0] if rows else []
        body = rows[1:] if len(rows) > 1 else []
        out.append({'name': name, 'header': header, 'rows': body})
    return out


def build_payload() -> dict:
    bench = json.loads((ROOT / 'benchmark_results.json').read_text(encoding='utf-8'))
    manifest = json.loads((AUDIO_DIR / 'corpora_manifest.json').read_text(encoding='utf-8'))

    usage_p = ROOT / 'data/witness_bench/usage.jsonl'
    usage_summary = {'turns': 0, 'in_tokens': 0, 'out_tokens': 0, 'cache_read': 0, 'est_usd': 0.0}
    if usage_p.exists():
        rows = [json.loads(l) for l in usage_p.read_text().splitlines() if l.strip()]
        clean = [r for r in rows if r.get('time', '') >= '2026-12-12T15:20:00'] or rows
        ti = sum(r.get('input_tokens', 0) for r in clean)
        to = sum(r.get('output_tokens', 0) for r in clean)
        tc = sum(r.get('cache_read_input_tokens', 0) for r in clean)
        usage_summary = {
            'turns': len(clean),
            'in_tokens': ti,
            'out_tokens': to,
            'cache_read': tc,
            'est_usd': round((ti / 1e6) * 0.14 + (to / 1e6) * 0.28, 4),
        }

    arms = {}
    arm_meta = {
        'scripted': {
            'label': 'Arm 1: Scripted (Pinecrest)',
            'subtitle': '3 Indian-English voices via indic-parler-tts (known ground truth, vendor switch + 7 rupee figures)',
        },
        'agent_roleplay': {
            'label': 'Arm 2: Agent Roleplay (Kolar)',
            'subtitle': 'Improvised live by codex exec (Meera) + claude -p via Lockstock passthrough (Rohan), with spoken self-correction',
        },
        'human_edacc': {
            'label': 'Arm 3: Human Speech (EDACC)',
            'subtitle': 'Real Indian-English human clips (clean + farm_phone noisy) - real WER check and zero-hallucination control',
        },
    }

    for cname in ('scripted', 'agent_roleplay', 'human_edacc'):
        ws = ROOT / f'single_{cname}'
        c_bench = bench['single_user'][cname]
        c_manifest = {it['id']: it for it in manifest['corpora'][cname]}
        meetings = []
        for idx, stt_m in enumerate(c_bench['stt']):
            mid = stt_m['id']
            clerk_m = c_bench['clerk'][idx] if idx < len(c_bench['clerk']) else {}
            man = c_manifest.get(mid, {})
            wav_name = Path(man.get('wav_clean', '')).name
            meetings.append({
                'id': mid,
                'date': man.get('date', ''),
                'title': man.get('title', mid),
                'audio_url': f'/audio/{wav_name}' if wav_name else '',
                'stt_metrics': stt_m,
                'clerk_metrics': clerk_m,
                'reference_text': man.get('reference_text', ''),
                'turns': man.get('turns', []),
                'expected_facts': man.get('expected_facts', []),
                'transcript': read_text_safe(ws / 'transcripts' / f'{mid}.txt'),
                'summary': read_text_safe(ws / 'summaries' / f'{mid}_summary.md'),
            })
        prop_path = ws / 'proposals/pending_updates.json'
        prop_json = {}
        if prop_path.exists():
            try:
                prop_json = json.loads(prop_path.read_text(encoding='utf-8'))
            except Exception:
                prop_json = {'raw': read_text_safe(prop_path)}
        arms[cname] = {
            'id': cname,
            'label': arm_meta[cname]['label'],
            'subtitle': arm_meta[cname]['subtitle'],
            'meetings': meetings,
            'baseline_memory': read_text_safe(ws / 'memory.md'),
            'historian_metrics': c_bench['historian'],
            'proposals_json': prop_json,
            'excel_sheets': load_excel_sheets(ws / 'history.xlsx'),
            'excel_url': f'/download/single_{cname}/history.xlsx',
            'skills': {
                'clerk': read_text_safe(ws / '.claude/skills/clerk/SKILL.md'),
                'historian': read_text_safe(ws / '.claude/skills/historian/SKILL.md'),
            },
        }

    # Part 2: Multi-User Conflict
    mu = bench['multi_user']
    best = mu['chosen_corpus']
    mu_root = ROOT / 'multi_user'
    dir_a, dir_b = mu_root / 'user_a', mu_root / 'user_b'
    mu_meetings = []
    for idx, it in enumerate(manifest['corpora'][best]):
        mid = it['id']
        run_info = mu['clerk_runs'][idx] if idx < len(mu['clerk_runs']) else {}
        mu_meetings.append({
            'id': mid,
            'date': it.get('date', ''),
            'title': it.get('title', mid),
            'reference_text': it.get('reference_text', ''),
            'user_a': {
                'audio_url': f'/audio/{Path(it["wav_clean"]).name}',
                'wer': run_info.get('wer_userA'),
                'clerk_s': run_info.get('clerk_a_s'),
                'transcript': read_text_safe(dir_a / 'transcripts' / f'{mid}_userA.txt'),
                'summary': read_text_safe(dir_a / 'summaries' / f'{mid}_userA_summary.md'),
            },
            'user_b': {
                'audio_url': f'/audio/{Path(it["wav_userB"]).name}',
                'wer': run_info.get('wer_userB'),
                'clerk_s': run_info.get('clerk_b_s'),
                'used_messy_buckets': run_info.get('userB_used_messy_buckets'),
                'transcript': read_text_safe(dir_b / 'transcripts' / f'{mid}_userB.txt'),
                'summary': read_text_safe(dir_b / 'summaries' / f'{mid}_userB_summary.md'),
            },
        })

    mu_prop_path = dir_a / 'proposals/pending_updates.json'
    mu_prop_json = json.loads(mu_prop_path.read_text(encoding='utf-8')) if mu_prop_path.exists() else {}
    sha_a = hashlib.sha256((dir_a / 'history.xlsx').read_bytes()).hexdigest()[:16] if (dir_a / 'history.xlsx').exists() else ''
    sha_b = hashlib.sha256((dir_b / 'history.xlsx').read_bytes()).hexdigest()[:16] if (dir_b / 'history.xlsx').exists() else ''

    part2 = {
        'chosen_corpus': best,
        'meetings': mu_meetings,
        'memory_user_a': read_text_safe(dir_a / 'memory.md'),
        'memory_conflict_user_b': read_text_safe(dir_a / 'memory.conflict_userB.md'),
        'sync_events': mu['sync_events'],
        'conflicts_triggered': mu['conflicts_triggered'],
        'historian_metrics': mu['historian'],
        'proposals_json': mu_prop_json,
        'excel_sheets': load_excel_sheets(dir_a / 'history.xlsx'),
        'excel_url': '/download/multi_user/user_a/history.xlsx',
        'sha256_user_a': sha_a,
        'sha256_user_b': sha_b,
        'xlsx_identical': mu.get('xlsx_sha256_identical', sha_a == sha_b and bool(sha_a)),
        'skills': {
            'clerk_user_a': read_text_safe(dir_a / '.claude/skills/clerk/SKILL.md'),
            'clerk_user_b': read_text_safe(dir_b / '.claude/skills/clerk/SKILL.md'),
            'historian': read_text_safe(dir_a / '.claude/skills/historian/SKILL.md'),
        },
    }

    return {
        'whisper_load_s': bench.get('whisper_load_s'),
        'usage': usage_summary,
        'arms': arms,
        'part2': part2,
    }


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Witness Lab - Benchmark Reviewer</title>
<style>
  :root {
    --bg: #0f1117;
    --panel: #171a23;
    --panel2: #1f2430;
    --border: #2c3345;
    --text: #e6ebf5;
    --muted: #98a2b8;
    --accent: #6ea8fe;
    --green: #4ade80;
    --amber: #fbbf24;
    --red: #f87171;
    --purple: #c084fc;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    line-height: 1.5; font-size: 14px;
  }
  header {
    position: sticky; top: 0; z-index: 20;
    background: rgba(15, 17, 23, 0.94); backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border); padding: 14px 20px 0;
  }
  .top-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
  h1 { margin: 0; font-size: 18px; font-weight: 600; letter-spacing: 0.2px; }
  .pills { display: flex; flex-wrap: wrap; gap: 8px; }
  .pill {
    font-size: 12px; padding: 3px 10px; border-radius: 999px;
    background: var(--panel2); border: 1px solid var(--border); color: var(--muted);
  }
  .pill b { color: var(--text); }
  .pill.ok { border-color: rgba(74, 222, 128, 0.35); color: var(--green); }
  .pill.warn { border-color: rgba(251, 191, 36, 0.4); color: var(--amber); }
  .tabs { display: flex; flex-wrap: wrap; gap: 4px; }
  .tab-btn {
    background: transparent; border: none; color: var(--muted);
    padding: 10px 16px; font-size: 13px; font-weight: 600; cursor: pointer;
    border-bottom: 2px solid transparent; transition: all 0.15s;
  }
  .tab-btn:hover { color: var(--text); }
  .tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); background: rgba(110,168,254,0.06); }
  main { max-width: 1320px; margin: 0 auto; padding: 20px; }
  .subtitle { color: var(--muted); margin: 0 0 16px; font-size: 13px; }
  .kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin-bottom: 20px; }
  .kpi {
    background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px;
  }
  .kpi .k { font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: var(--muted); }
  .kpi .v { font-size: 18px; font-weight: 700; margin-top: 2px; }
  .card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 16px 18px; margin-bottom: 18px;
  }
  .card h2 { margin: 0 0 10px; font-size: 15px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .card h3 { margin: 14px 0 8px; font-size: 13px; color: var(--accent); text-transform: uppercase; letter-spacing: 0.4px; }
  .badge {
    font-size: 11px; padding: 2px 8px; border-radius: 6px; font-weight: 600;
    background: var(--panel2); border: 1px solid var(--border); color: var(--muted);
  }
  .badge.green { color: var(--green); border-color: rgba(74,222,128,0.4); }
  .badge.amber { color: var(--amber); border-color: rgba(251,191,36,0.4); }
  .badge.purple { color: var(--purple); border-color: rgba(192,132,252,0.4); }
  .badge.red { color: var(--red); border-color: rgba(248,113,113,0.4); }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 14px; }
  .subpanel {
    background: var(--panel2); border: 1px solid var(--border); border-radius: 8px; padding: 12px 14px;
  }
  .subpanel h4 { margin: 0 0 8px; font-size: 13px; color: var(--text); display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  audio { width: 100%; height: 38px; margin: 6px 0 10px; border-radius: 6px; }
  pre {
    margin: 0; padding: 10px 12px; background: #0c0e14; border: 1px solid #242a3a;
    border-radius: 6px; font-family: var(--mono); font-size: 12px; line-height: 1.5;
    white-space: pre-wrap; word-break: break-word; max-height: 360px; overflow: auto;
    color: #dbe4f5;
  }
  details { margin-top: 8px; }
  summary {
    cursor: pointer; color: var(--accent); font-size: 12px; font-weight: 600;
    padding: 4px 0; user-select: none;
  }
  .sheet-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 10px; }
  .sheet-btn {
    background: var(--panel2); border: 1px solid var(--border); color: var(--muted);
    padding: 5px 11px; border-radius: 6px; font-size: 12px; cursor: pointer; font-weight: 600;
  }
  .sheet-btn.active { color: #0f1117; background: var(--accent); border-color: var(--accent); }
  .tbl-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: 6px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
  th { background: #131620; color: var(--muted); font-weight: 600; position: sticky; top: 0; }
  tr:last-child td { border-bottom: none; }
  .status-ACTIVE { color: var(--green); font-weight: 700; }
  .status-SUPERSEDED { color: var(--amber); font-weight: 700; }
  .status-CLOSED, .status-RESOLVED { color: var(--accent); font-weight: 700; }
  .status-OPEN { color: var(--purple); font-weight: 700; }
  .btn-dl {
    display: inline-block; padding: 5px 12px; border-radius: 6px; font-size: 12px; font-weight: 600;
    background: rgba(110,168,254,0.14); color: var(--accent); border: 1px solid rgba(110,168,254,0.4);
    text-decoration: none;
  }
  .btn-dl:hover { background: rgba(110,168,254,0.24); }
  .callout {
    background: rgba(251, 191, 36, 0.08); border: 1px solid rgba(251, 191, 36, 0.35);
    border-radius: 8px; padding: 10px 14px; margin-bottom: 10px; font-size: 13px;
  }
  .callout.green {
    background: rgba(74, 222, 128, 0.08); border-color: rgba(74, 222, 128, 0.35);
  }
  .callout b { color: var(--text); }
  ul.clean { margin: 6px 0 0; padding-left: 18px; }
  ul.clean li { margin-bottom: 6px; }
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>Witness Lab - Benchmark Reviewer</h1>
    <div class="pills" id="top-pills"></div>
  </div>
  <div class="tabs" id="main-tabs">
    <button class="tab-btn active" data-tab="scripted">Arm 1: Scripted (Pinecrest)</button>
    <button class="tab-btn" data-tab="agent_roleplay">Arm 2: Agent Roleplay (Kolar)</button>
    <button class="tab-btn" data-tab="human_edacc">Arm 3: Human Speech (EDACC)</button>
    <button class="tab-btn" data-tab="part2">Part 2: Multi-User Conflict</button>
  </div>
</header>
<main id="app"><p style="color:var(--muted)">Loading benchmark outputs...</p></main>

<script>
let DATA = null;
let ACTIVE_TAB = 'scripted';
const ACTIVE_SHEET = { scripted: 0, agent_roleplay: 0, human_edacc: 0, part2: 0 };

function esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function renderExcelSection(tabKey, sheets, dlUrl) {
  if (!sheets || !sheets.length) return '<p style="color:var(--muted)">No Excel workbook generated.</p>';
  const idx = ACTIVE_SHEET[tabKey] || 0;
  const cur = sheets[idx] || sheets[0];
  const btns = sheets.map((s, i) =>
    `<button class="sheet-btn ${i===idx?'active':''}" onclick="selectSheet('${tabKey}', ${i})">${esc(s.name)} (${s.rows.length})</button>`
  ).join('');
  let tbl = '';
  if (!cur.rows.length) {
    tbl = `<div class="subpanel" style="color:var(--muted)">0 rows in "${esc(cur.name)}" (expected for non-meeting speech / empty bucket).</div>`;
  } else {
    const ths = cur.header.map(h => `<th>${esc(h)}</th>`).join('');
    const trs = cur.rows.map(r => {
      const tds = r.map((cell, ci) => {
        const hdr = (cur.header[ci] || '').toLowerCase();
        const cls = hdr === 'status' ? `status-${esc(cell)}` : '';
        return `<td class="${cls}">${esc(cell)}</td>`;
      }).join('');
      return `<tr>${tds}</tr>`;
    }).join('');
    tbl = `<div class="tbl-wrap"><table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div>`;
  }
  return `
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:6px">
      <div class="sheet-tabs">${btns}</div>
      <a class="btn-dl" href="${esc(dlUrl)}" download>Download history.xlsx</a>
    </div>
    ${tbl}
  `;
}

function selectSheet(tabKey, i) {
  ACTIVE_SHEET[tabKey] = i;
  render();
}

function renderSingleArm(arm) {
  const avgWer = arm.meetings.reduce((a, m) => a + (m.stt_metrics.wer || 0), 0) / Math.max(1, arm.meetings.length);
  const anyMasked = arm.meetings.some(m => m.clerk_metrics.has_masked_codes);
  const actions = arm.historian_metrics.actions_breakdown || {};
  const actStr = Object.entries(actions).map(([k,v]) => `${k}:${v}`).join(' ') || 'None (0)';

  const meetingHtml = arm.meetings.map((m, idx) => `
    <div class="card">
      <h2>
        Meeting ${idx+1}: ${esc(m.title)}
        <span class="badge">${esc(m.date || m.id)}</span>
        <span class="badge ${m.stt_metrics.wer <= 0.25 ? 'green' : 'amber'}">WER ${(m.stt_metrics.wer*100).toFixed(1)}%</span>
        <span class="badge">Audio ${m.stt_metrics.duration_s}s / STT ${m.stt_metrics.stt_s}s</span>
        ${m.expected_facts.length ? `<span class="badge green">STT Facts ${esc(m.stt_metrics.fact_recall)} | Clerk Facts ${esc(m.clerk_metrics.fact_recall)}</span>` : `<span class="badge purple">Negative Control (non-meeting speech)</span>`}
      </h2>

      <h3>1. Raw Audio</h3>
      <audio controls preload="metadata" src="${esc(m.audio_url)}"></audio>

      <div class="grid-2">
        <div class="subpanel">
          <h4>
            <span>2. Journalist (GPU Whisper STT)</span>
            <span class="badge">whisper-large-v3-turbo</span>
          </h4>
          <pre>${esc(m.transcript)}</pre>
          <details>
            <summary>Show ground-truth reference script (${m.turns.length ? m.turns.length + ' turns' : 'reference text'})</summary>
            <pre style="margin-top:6px">${esc(m.turns.length ? m.turns.map(t => `${t[0]}: ${t[1]}`).join('\n\n') : m.reference_text)}</pre>
          </details>
        </div>

        <div class="subpanel">
          <h4>
            <span>3. Clerk (/clerk skill output)</span>
            <span class="badge ${m.clerk_metrics.has_all_buckets ? 'green' : 'red'}">4 Buckets: ${m.clerk_metrics.has_all_buckets ? 'PASS' : 'FAIL'}</span>
            <span class="badge">${m.clerk_metrics.elapsed_s}s</span>
          </h4>
          <pre>${esc(m.summary)}</pre>
        </div>
      </div>
    </div>
  `).join('');

  return `
    <p class="subtitle">${esc(arm.subtitle)}</p>
    <div class="kpi-grid">
      <div class="kpi"><div class="k">Average STT WER</div><div class="v">${(avgWer*100).toFixed(1)}%</div></div>
      <div class="kpi"><div class="k">PII Masking (NAME_00)</div><div class="v" style="color:${anyMasked?'var(--red)':'var(--green)'}">${anyMasked?'LEAKED':'0 (Passthrough OK)'}</div></div>
      <div class="kpi"><div class="k">Historian Updates</div><div class="v">${arm.historian_metrics.num_updates}</div></div>
      <div class="kpi"><div class="k">Update Breakdown</div><div class="v" style="font-size:14px;padding-top:4px">${esc(actStr)}</div></div>
      <div class="kpi"><div class="k">Historian Latency</div><div class="v">${arm.historian_metrics.elapsed_s}s</div></div>
    </div>

    ${meetingHtml}

    <div class="card">
      <h2>4. Historian -> Excel Memory (history.xlsx) <span class="badge green">Valid JSON: ${arm.historian_metrics.proposals_valid_json}</span></h2>
      ${renderExcelSection(arm.id, arm.excel_sheets, arm.excel_url)}
      <div class="grid-2" style="margin-top:12px">
        <details>
          <summary>Baseline memory.md (input to Historian)</summary>
          <pre style="margin-top:6px">${esc(arm.baseline_memory)}</pre>
        </details>
        <details>
          <summary>Raw proposals/pending_updates.json (${arm.historian_metrics.num_updates} updates)</summary>
          <pre style="margin-top:6px">${esc(JSON.stringify(arm.proposals_json, null, 2))}</pre>
        </details>
      </div>
    </div>

    <div class="card">
      <h2>5. Skills That Produced These Outputs (.claude/skills/)</h2>
      <div class="grid-2">
        <div class="subpanel">
          <h4><span>clerk/SKILL.md</span><span class="badge">Standard 4-bucket</span></h4>
          <pre>${esc(arm.skills.clerk)}</pre>
        </div>
        <div class="subpanel">
          <h4><span>historian/SKILL.md</span><span class="badge">v2 Excel + Reconciliation</span></h4>
          <pre>${esc(arm.skills.historian)}</pre>
        </div>
      </div>
    </div>
  `;
}

function renderPart2(p2) {
  const meetingsHtml = p2.meetings.map((m, idx) => `
    <div class="card">
      <h2>Meeting ${idx+1}: ${esc(m.title)} <span class="badge">${esc(m.date)}</span></h2>
      <div class="grid-2">
        <div class="subpanel">
          <h4>
            <span>User A - Clean Mic + Standard Clerk</span>
            <span class="badge green">WER ${(m.user_a.wer*100).toFixed(1)}% | ${m.user_a.clerk_s}s</span>
          </h4>
          <audio controls preload="metadata" src="${esc(m.user_a.audio_url)}"></audio>
          <details open>
            <summary>User A Clerk Summary (Standard 4 Buckets)</summary>
            <pre style="margin-top:6px">${esc(m.user_a.summary)}</pre>
          </details>
          <details>
            <summary>User A Journalist Transcript (clean mic)</summary>
            <pre style="margin-top:6px">${esc(m.user_a.transcript)}</pre>
          </details>
        </div>

        <div class="subpanel">
          <h4>
            <span>User B - Noisy Distant Mic + Messy Custom Clerk</span>
            <span class="badge amber">WER ${(m.user_b.wer*100).toFixed(1)}% | ${m.user_b.clerk_s}s | Messy: ${m.user_b.used_messy_buckets}</span>
          </h4>
          <audio controls preload="metadata" src="${esc(m.user_b.audio_url)}"></audio>
          <details open>
            <summary>User B Clerk Summary (Messy Custom Buckets)</summary>
            <pre style="margin-top:6px">${esc(m.user_b.summary)}</pre>
          </details>
          <details>
            <summary>User B Journalist Transcript (degraded mic)</summary>
            <pre style="margin-top:6px">${esc(m.user_b.transcript)}</pre>
          </details>
        </div>
      </div>
    </div>
  `).join('');

  const dedupHtml = (p2.historian_metrics.deduplicated_meetings || []).map(d =>
    `<div class="callout green">${esc(d)}</div>`
  ).join('');

  const confHtml = (p2.historian_metrics.conflicts_detected || []).map((c, i) =>
    `<div class="callout"><b>Conflict ${i+1}:</b> ${esc(c)}</div>`
  ).join('');

  const syncLines = p2.sync_events.map(st =>
    `[${st.step}]\n` + st.events.map(e => `  - ${e.type}: ${e.file}${e.conflict_file ? ' -> ' + e.conflict_file : ''}`).join('\n')
  ).join('\n\n');

  return `
    <p class="subtitle">Best corpus (<b>${esc(p2.chosen_corpus)}</b>) run across two synced folders (<code>user_a/</code> &lt;-&gt; <code>shared_hub/</code> &lt;-&gt; <code>user_b/</code>) with clean vs noisy mic, standard vs messy Clerk buckets, and a simultaneous <code>memory.md</code> edit collision.</p>
    <div class="kpi-grid">
      <div class="kpi"><div class="k">Meetings Deduplicated</div><div class="v">${(p2.historian_metrics.deduplicated_meetings||[]).length} (from 4 files)</div></div>
      <div class="kpi"><div class="k">Sync Conflict Copies</div><div class="v" style="color:var(--amber)">${p2.conflicts_triggered}</div></div>
      <div class="kpi"><div class="k">Conflicts Caught by Historian</div><div class="v" style="color:var(--green)">${(p2.historian_metrics.conflicts_detected||[]).length}</div></div>
      <div class="kpi"><div class="k">Canonical Proposals</div><div class="v">${p2.historian_metrics.num_updates}</div></div>
      <div class="kpi"><div class="k">Synced Excel Match</div><div class="v" style="color:${p2.xlsx_identical?'var(--green)':'var(--red)'}">${p2.xlsx_identical ? 'SHA-256 Match' : 'MISMATCH'}</div></div>
    </div>

    ${meetingsHtml}

    <div class="card">
      <h2>Deliberate Sync Conflict: memory.md vs memory.conflict_userB.md <span class="badge amber">CONFLICT_COPY triggered</span></h2>
      <div class="grid-2">
        <div class="subpanel">
          <h4><span>memory.md (User A edit)</span><span class="badge">2026-11-27</span></h4>
          <pre>${esc(p2.memory_user_a)}</pre>
        </div>
        <div class="subpanel">
          <h4><span>memory.conflict_userB.md (User B simultaneous edit)</span><span class="badge amber">Preserved by sync</span></h4>
          <pre>${esc(p2.memory_conflict_user_b)}</pre>
        </div>
      </div>
      <details>
        <summary>Show full two-way sync event log (${p2.sync_events.reduce((a,s)=>a+s.events.length,0)} events)</summary>
        <pre style="margin-top:6px">${esc(syncLines)}</pre>
      </details>
    </div>

    <div class="card">
      <h2>Historian Reconciliation: Deduplication, Conflict Resolution, and Merged Excel <span class="badge green">${p2.historian_metrics.elapsed_s}s (${p2.historian_metrics.turns} turns)</span></h2>
      <h3>Deduplicated Meetings (4 summaries -> 2 logical meetings)</h3>
      ${dedupHtml}
      <h3>Conflicts Caught &amp; Resolved by Historian</h3>
      ${confHtml}
      <h3>Merged history.xlsx (User A SHA-256: <code>${esc(p2.sha256_user_a)}</code> == User B SHA-256: <code>${esc(p2.sha256_user_b)}</code>)</h3>
      ${renderExcelSection('part2', p2.excel_sheets, p2.excel_url)}
      <details style="margin-top:10px">
        <summary>Raw multi-user proposals/pending_updates.json (${p2.historian_metrics.num_updates} updates)</summary>
        <pre style="margin-top:6px">${esc(JSON.stringify(p2.proposals_json, null, 2))}</pre>
      </details>
    </div>

    <div class="card">
      <h2>Skills That Produced Part 2 (Divergent Clerks + Shared Historian)</h2>
      <div class="grid-2">
        <div class="subpanel">
          <h4><span>User A: clerk/SKILL.md</span><span class="badge green">Standard 4-bucket</span></h4>
          <pre>${esc(p2.skills.clerk_user_a)}</pre>
        </div>
        <div class="subpanel">
          <h4><span>User B: clerk/SKILL.md</span><span class="badge amber">Messy Custom Buckets</span></h4>
          <pre>${esc(p2.skills.clerk_user_b)}</pre>
        </div>
      </div>
      <div class="subpanel" style="margin-top:14px">
        <h4><span>Shared: historian/SKILL.md</span><span class="badge">v2 Multi-User Reconciliation</span></h4>
        <pre>${esc(p2.skills.historian)}</pre>
      </div>
    </div>
  `;
}

function render() {
  if (!DATA) return;
  document.querySelectorAll('.tab-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === ACTIVE_TAB);
  });
  const app = document.getElementById('app');
  if (ACTIVE_TAB === 'part2') {
    app.innerHTML = renderPart2(DATA.part2);
  } else {
    app.innerHTML = renderSingleArm(DATA.arms[ACTIVE_TAB]);
  }
}

document.getElementById('main-tabs').addEventListener('click', (e) => {
  const btn = e.target.closest('.tab-btn');
  if (!btn) return;
  ACTIVE_TAB = btn.dataset.tab;
  render();
});

fetch('/api/data').then(r => r.json()).then(d => {
  DATA = d;
  document.getElementById('top-pills').innerHTML = `
    <span class="pill">STT: <b>whisper-large-v3-turbo (GPU)</b></span>
    <span class="pill">LLM: <b>DeepSeek V4.1 Flash (Lockstock passthrough)</b></span>
    <span class="pill ok">Total Cost: <b>~$${d.usage.est_usd.toFixed(4)}</b> (${d.usage.turns} turns)</span>
  `;
  render();
}).catch(err => {
  document.getElementById('app').innerHTML = `<pre style="color:var(--red)">Failed to load benchmark data: ${esc(err)}</pre>`;
});
</script>
</body>
</html>
"""


class ReviewHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_bytes(self, data: bytes, ctype: str, status: int = 200, extra_headers: dict | None = None):
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _serve_file_with_range(self, file_path: Path, ctype: str, download_name: str | None = None):
        if not file_path.exists() or not file_path.is_file():
            self._send_bytes(b'Not found', 'text/plain', 404)
            return
        size = file_path.stat().st_size
        rng = self.headers.get('Range')
        extra = {'Accept-Ranges': 'bytes'}
        if download_name:
            extra['Content-Disposition'] = f'attachment; filename="{download_name}"'
        if rng and rng.startswith('bytes='):
            m = re.match(r'bytes=(\d*)-(\d*)', rng)
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = int(m.group(2)) if m.group(2) else size - 1
                end = min(end, size - 1)
                if start <= end < size:
                    with file_path.open('rb') as f:
                        f.seek(start)
                        chunk = f.read(end - start + 1)
                    extra['Content-Range'] = f'bytes {start}-{end}/{size}'
                    self._send_bytes(chunk, ctype, 206, extra)
                    return
        self._send_bytes(file_path.read_bytes(), ctype, 200, extra)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path in ('/', '/index.html'):
            self._send_bytes(INDEX_HTML.encode('utf-8'), 'text/html; charset=utf-8')
            return

        if path == '/api/data':
            payload = json.dumps(build_payload(), ensure_ascii=False).encode('utf-8')
            self._send_bytes(payload, 'application/json; charset=utf-8')
            return

        if path.startswith('/audio/'):
            fname = os.path.basename(path[len('/audio/'):])
            if not fname.endswith('.wav'):
                self._send_bytes(b'Forbidden', 'text/plain', 403)
                return
            self._serve_file_with_range(AUDIO_DIR / fname, 'audio/wav')
            return

        if path.startswith('/download/'):
            rel = path[len('/download/'):].lstrip('/')
            allowed = {
                'single_scripted/history.xlsx': ROOT / 'single_scripted/history.xlsx',
                'single_agent_roleplay/history.xlsx': ROOT / 'single_agent_roleplay/history.xlsx',
                'single_human_edacc/history.xlsx': ROOT / 'single_human_edacc/history.xlsx',
                'multi_user/user_a/history.xlsx': ROOT / 'multi_user/user_a/history.xlsx',
            }
            target = allowed.get(rel)
            if not target:
                self._send_bytes(b'Forbidden', 'text/plain', 403)
                return
            dl_name = rel.replace('/', '_')
            self._serve_file_with_range(
                target,
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                download_name=dl_name,
            )
            return

        self._send_bytes(b'Not found', 'text/plain', 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='0.0.0.0')
    ap.add_argument('--port', type=int, default=8891)
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), ReviewHandler)
    print(f'Witness Benchmark Reviewer listening on http://{args.host}:{args.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
