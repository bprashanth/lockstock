"""IO service: datasets, consent, private queries, minis and exports, hosted beside the gateway.

Everything here runs on IO's side. Original files stay in the person's workspace; the model only ever gets the
masked view (codes for the columns the person chose to hide). The same workspace folder is the masking proxy's
data_dir, so the gateway, the MCP tools and the consent page share one vault, one set of choices and one id per file.
"""
import datetime as dt
import hashlib
import html
import json
import math
import os
import re
import secrets
import threading
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote

from lib import privacy  # io/desktop/lib, put on sys.path by gateway.py
import layout
from lib.privacy_engine.pseudonymize import PseudonymMap, TOKEN_RE, normalise

POLICY_VERSION = 1
# ACCOUNT_WORD: a bank account, not an accounting line ('Account head', 'Head of account').
ID_HEADING = re.compile(r'\b(id|phone|mobile|aadha?r|' + privacy.ACCOUNT_WORD + r'|ration card)\b', re.I)
STRONG_ID_HEADING = re.compile(r'\b(phone|mobile|contact|e-?mail|aadha?r|pan|' + privacy.ACCOUNT_WORD + r'|acct|ifsc|upi|ration|voter|passport|'
                               r'vehicle|udid)\b', re.I)
GEO_LAT_RE = re.compile(r'(^|[_\s\-])(lat|latitude)($|[_\s\-])', re.I)
GEO_LON_RE = re.compile(r'(^|[_\s\-])(lon|lng|long|longitude)($|[_\s\-])', re.I)
GEO_ANY_RE = re.compile(r'(^|[_\s\-])(lat|latitude|lon|lng|long|longitude|gps|coord|coordinates?)($|[_\s\-])', re.I)
GPS_PAIR_RE = re.compile(r'^\s*(-?\d{1,2}\.\d{2,})\s*,\s*(-?\d{1,3}\.\d{2,})\s*$')
DONUT_MIN_M, DONUT_MAX_M = 500.0, 2000.0
MAX_ROWS = 200  # rows the model sees per query
FULL_ROWS = 200_000  # rows a person's export or dashboard gets (the model never sees these)
PREVIEW_ROWS = 100  # rows per sheet on the review page
LAYOUT_NOTE = (' From the file itself, where present: computed_columns are formulas the sheet uses in every row '
               '({row} is the same row; read them before reconstructing a total); totals_rows add up the rows above, '
               'so leave them out of sums; other_blocks are rows below the main table that look like a separate '
               'table or notes (filter them out with _row); labels_in_number_columns lists text cells in number '
               'columns, which are empty (NULL) in SQL so the column sums as numbers.')


REASONS = [('identifier', 'Its heading says it identifies someone'), ('validator', 'Looks like phone numbers or IDs'),
           ('free-text', 'Free text that can mention people'), ('names', 'Looks like people\'s names'),
           ('numeric measure', 'Amounts, not about one person'), ('small numbers', 'Counts or measures'),
           ('scanner unavailable', 'Checked by patterns only')]


def plain_reason(reason, hidden=False):
    """io's reason for a suggestion, in plain words. io's scanner hides a column when most of its cells look private
    ("span-coverage"), which has no wording of its own; it read "nothing that identifies a person found" on a hidden
    column of surveyors' names (2026-12-01)."""
    hits = [text for key, text in REASONS if key in reason]
    if hits:
        return '; '.join(hits)
    return 'Most cells look like names, phone numbers or IDs' if hidden else 'Nothing that identifies a person found'


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def profile(series, vault, ws, mask=True):
    """How a column is made up, so code written against the samples handles the odd cells too."""
    import pandas as pd
    mv = (lambda v: ws.mask_value(v, vault)) if mask else (lambda v: v)
    vals = series.astype(str).str.strip()
    vals = vals[(vals != '') & (vals.str.lower() != 'nan') & (vals.str.lower() != 'none')]
    num = pd.to_numeric(vals, errors='coerce')
    out = {'numbers': int(num.notna().sum()), 'text': int(num.isna().sum()), 'empty': int(len(series) - len(vals))}
    if out['numbers'] and out['text']:
        out['text_examples'] = [mv(v) for v in list(dict.fromkeys(vals[num.isna()]))[:3]]
    # What a dashboard needs to know about a column, so the model doesn't spend a query per column finding out:
    # DeepSeek ran 46 queries, most of them "SELECT x, count(*) GROUP BY x", before drawing one page (2026-12-01).
    counts = vals.value_counts()
    out['distinct'] = int(len(counts))
    if 0 < len(counts) <= 12:
        out['values'] = [[mv(jsonable(v)), int(n)] for v, n in counts.items()]
    if out['numbers'] and not out['text']:
        plain = lambda x: int(x) if float(x).is_integer() else float(x)
        out['min'], out['max'] = mv(plain(num.min())), mv(plain(num.max()))
    return out


def table_name(sheet):
    name = re.sub(r'[^a-z0-9]+', '_', sheet.lower()).strip('_') or 'sheet'
    return name if not name[0].isdigit() else 't_' + name


def jsonable(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, (int, float, str, bool)):
        return v
    return str(v)


def geo_kind(col, series):
    """Detect whether a column holds geographic coordinates: 'lat', 'lon', 'pair' ('lat, lon'), 'coord', or None."""
    import pandas as pd
    vals = series.replace('', None).dropna().astype(str).str.strip()
    vals = vals[(vals != '') & (~vals.str.lower().isin(('nan', 'none')))]
    if vals.empty:
        return None
    pairs = sum(bool(GPS_PAIR_RE.match(v)) and abs(float(GPS_PAIR_RE.match(v).group(1))) <= 90
                and abs(float(GPS_PAIR_RE.match(v).group(2))) <= 180 for v in vals.head(200))
    if pairs >= 0.5 * min(len(vals), 200):
        return 'pair'
    num = pd.to_numeric(vals, errors='coerce')
    if num.notna().mean() < 0.8:
        return None
    valid = num.dropna()
    if not valid.between(-180, 180).mean() >= 0.95:
        return None
    c = str(col)
    if GEO_LAT_RE.search(c) and valid.between(-90, 90).mean() >= 0.95:
        return 'lat'
    if GEO_LON_RE.search(c):
        return 'lon'
    if GEO_ANY_RE.search(c):
        return 'coord'
    sample = vals.head(200)
    decimals = sum(bool(re.search(r'\.\d{4,}$', v)) for v in sample) / len(sample)
    if decimals >= 0.8 and (vals.nunique() / len(vals)) >= 0.5:
        return 'coord'
    return None


def _donut_delta(rng, lat_deg):
    """Area-uniform random shift in the donut ring [DONUT_MIN_M, DONUT_MAX_M] metres."""
    angle = rng.uniform(0.0, 2.0 * math.pi)
    dist = math.sqrt(rng.uniform(DONUT_MIN_M ** 2, DONUT_MAX_M ** 2))
    dlat = (dist * math.cos(angle)) / 111_320.0
    cos_lat = max(math.cos(math.radians(lat_deg)), 0.1)
    dlon = (dist * math.sin(angle)) / (111_320.0 * cos_lat)
    return dlat, dlon


class Workspace:
    """One person's folder on IO: datasets/<id>/<file>, privacy.json, vault/, minis/, exports/."""

    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()
        self._cache = {}  # what the model sees, rebuilt only when a choice or the vault changes

    def _state(self, ds=None):
        """Changes whenever a choice, the vault or this dataset's approval changes."""
        def mt(p):
            try:
                return p.stat().st_mtime_ns
            except OSError:
                return 0
        return (mt(self.root / 'privacy.json'), mt(self.root / 'vault' / 'session.json'),
                mt(self.root / 'active_scope.json'),
                ds and mt(self.root / 'datasets' / ds / 'meta.json'))

    def _cached(self, name, ds, build):
        """Each io_execute re-read the workbook and re-coded it: 2.4 s of a 3.1 s query on a 5,000-row file
        (2026-12-01), and DeepSeek ran 34 of them in a row. Keep the last result per dataset until something changes.
        Building can mint codes (and so touch the vault), so it is stored under the state after building."""
        with self.lock:
            hit = self._cache.get((name, ds))
            if hit and hit[0] == self._state(ds):
                return hit[1]
            value = build()
            self._cache[(name, ds)] = (self._state(ds), value)
            return value

    # ---------- datasets ----------
    def dataset_dir(self, ds):
        if not re.fullmatch(r'[0-9a-f]{12}', ds or ''):
            raise KeyError('Unknown dataset')
        d = self.root / 'datasets' / ds
        if not d.exists():
            raise KeyError('Unknown dataset')
        return d

    def meta(self, ds):
        return json.loads((self.dataset_dir(ds) / 'meta.json').read_text())

    def save_meta(self, ds, meta):
        privacy._write(self.dataset_dir(ds) / 'meta.json', meta)

    def file_key(self, ds):
        return f"datasets/{ds}/{self.meta(ds)['file']}"

    def add(self, filename, data, collection=None):
        """Store an uploaded file. The id is its fingerprint, so the same file twice is the same dataset and keeps
        its consent; a changed file is a new dataset and is asked about again."""
        name = re.sub(r'[^\w.\- ]+', '_', Path(filename).name)[:120] or 'file.xlsx'
        fp = hashlib.sha256(data).hexdigest()
        ds = fp[:12]
        col_id = re.sub(r'[^a-zA-Z0-9_-]+', '', str(collection or ''))[:24] or ds
        d = self.root / 'datasets' / ds
        with self.lock:
            if not (d / 'meta.json').exists():
                d.mkdir(parents=True, exist_ok=True, mode=0o700)
                (d / name).write_bytes(data)
                os.chmod(d / name, 0o600)
                privacy._write(d / 'meta.json', {'file': name, 'fingerprint': fp, 'added': now(),
                                                 'collection': col_id,
                                                 'token': secrets.token_urlsafe(18), 'consent': None})
        return ds

    def collection_files(self, ds):
        """All approved file keys belonging to the same upload collection as ds (always including ds)."""
        m0 = self.meta(ds)
        cid = m0.get('collection') or ds
        files = {self.file_key(ds)}
        for other in self.datasets():
            if other == ds:
                continue
            try:
                m = self.meta(other)
            except (KeyError, OSError, ValueError):
                continue
            if self.approved(other) and (m.get('collection') or other) == cid:
                files.add(self.file_key(other))
        return sorted(files)

    # ---------- per-chat dataset pinning ----------
    @staticmethod
    def valid_session_id(sid):
        return bool(isinstance(sid, str) and re.fullmatch(r'[A-Za-z0-9_-]{2,80}', sid))

    def _pins_path(self):
        return self.root / 'chat_pins.json'

    def _load_pins(self):
        try:
            obj = json.loads(self._pins_path().read_text())
            if isinstance(obj, dict) and isinstance(obj.get('sessions'), dict):
                return {'active_session': obj.get('active_session'), 'sessions': dict(obj['sessions'])}
        except (OSError, ValueError):
            pass
        return {'active_session': None, 'sessions': {}}

    def _save_pins(self, data):
        privacy._write(self._pins_path(), data)

    def _sync_scope_for_datasets(self, ds_list):
        keys = []
        for ds in ds_list:
            try:
                if self.approved(ds):
                    self._sync_tiers(ds)
                    keys.append(self.file_key(ds))
            except (KeyError, OSError, ValueError):
                continue
        privacy.set_scope(self.root, sorted(set(keys)))

    def active_session(self):
        return self._load_pins().get('active_session')

    def select_session(self, sid):
        """Switch active chat session (Claude Desktop session_id or /app chat_id) and sync active_scope strictly."""
        if not self.valid_session_id(sid):
            return []
        with self.lock:
            data = self._load_pins()
            data['active_session'] = sid
            if sid not in data['sessions'] or not isinstance(data['sessions'][sid], list):
                data['sessions'][sid] = []
            # Keep only still-existing datasets; prune very old session history (>200 sessions)
            existing = set(self.datasets())
            cur = [d for d in data['sessions'][sid] if d in existing]
            data['sessions'][sid] = cur
            if len(data['sessions']) > 200:
                for k in list(data['sessions'].keys())[:-200]:
                    if k != sid:
                        data['sessions'].pop(k, None)
            self._save_pins(data)
            self._sync_scope_for_datasets(cur)
            return list(cur)

    def pinned_datasets(self, sid=None):
        """Return list of dataset IDs pinned to `sid` (or active_session), or None when in legacy unscoped mode."""
        data = self._load_pins()
        s = sid if self.valid_session_id(sid) else data.get('active_session')
        if not s:
            return None
        existing = set(self.datasets())
        return [d for d in (data['sessions'].get(s) or []) if d in existing]

    def pin_dataset(self, ds, sid=None, include_collection=True):
        """Pin `ds` (and approved siblings in its upload collection) to `sid` (or active_session)."""
        with self.lock:
            data = self._load_pins()
            s = sid if self.valid_session_id(sid) else data.get('active_session')
            if not s:
                return None
            to_add = [ds]
            if include_collection:
                try:
                    cid = self.meta(ds).get('collection') or ds
                    for other in self.datasets():
                        if other == ds:
                            continue
                        try:
                            m = self.meta(other)
                            if self.approved(other) and (m.get('collection') or other) == cid:
                                to_add.append(other)
                        except (KeyError, OSError, ValueError):
                            continue
                except (KeyError, OSError, ValueError):
                    pass
            existing = set(self.datasets())
            cur = [d for d in (data['sessions'].get(s) or []) if d in existing]
            for d in to_add:
                if d in existing and d not in cur:
                    cur.insert(0, d)
            data['sessions'][s] = cur
            self._save_pins(data)
            if data.get('active_session') == s:
                self._sync_scope_for_datasets(cur)
            return list(cur)

    def unpin_dataset(self, ds, sid=None):
        """Remove `ds` from `sid` (or active_session) without deleting the stored dataset."""
        with self.lock:
            data = self._load_pins()
            s = sid if self.valid_session_id(sid) else data.get('active_session')
            if not s:
                return None
            cur = [d for d in (data['sessions'].get(s) or []) if d != ds]
            data['sessions'][s] = cur
            self._save_pins(data)
            if data.get('active_session') == s:
                self._sync_scope_for_datasets(cur)
            return list(cur)

    def archive_dataset(self, ds, archived=True):
        """Hide a stale dataset from the /drop and /app shelf without breaking existing published minis."""
        meta = self.meta(ds)
        meta['archived'] = bool(archived)
        self.save_meta(ds, meta)
        if archived:
            with self.lock:
                data = self._load_pins()
                changed = False
                for s, lst in data['sessions'].items():
                    if ds in lst:
                        data['sessions'][s] = [d for d in lst if d != ds]
                        changed = True
                if changed:
                    self._save_pins(data)
                    act = data.get('active_session')
                    if act:
                        self._sync_scope_for_datasets(data['sessions'].get(act) or [])

    def resolve_pinned_dataset(self, ds, sid=None):
        """Enforce hard per-chat dataset boundary when a session is active.
        If exactly 1 dataset is pinned and a weak model passes a filename/wrong non-ID string, resolve safely to it;
        if the model passes a different real dataset ID or 0 datasets are pinned, hard-reject with PermissionError."""
        pinned = self.pinned_datasets(sid)
        if pinned is None:
            return ds
        if ds in pinned:
            return ds
        if not pinned:
            raise PermissionError('No file is attached to this chat yet. Call io_add_file first.')
        all_ds = set(self.datasets())
        if ds in all_ds:
            raise PermissionError('That dataset belongs to another chat and is not attached to this chat.')
        if len(pinned) == 1:
            return pinned[0]
        raise PermissionError('Dataset is not attached to this chat. Call io_files to see attached datasets.')

    def activate_scope(self, ds, merge=False):
        """Set or extend the workspace's active_scope.json so only active collection files are hunted globally."""
        if self.active_session() is not None:
            return
        self._sync_tiers(ds)
        target = set(self.collection_files(ds))
        if merge:
            cur = privacy.get_scope(self.root)
            if cur is not None:
                if target.issubset(cur):
                    return
                target |= cur
        privacy.set_scope(self.root, sorted(target))

    def _sync_tiers(self, ds):
        """Files shared before tiers were saved with the choice: copy them from the review record once."""
        try:
            tiers = (self.meta(ds).get('consent') or {}).get('tiers')
            if tiers and not privacy.get(self.root, self.file_key(ds)).get('tiers'):
                privacy.set(self.root, self.file_key(ds), tiers=tiers)
        except (KeyError, OSError, ValueError):
            pass

    def collections(self, user, base_path='', sid=None):
        """Already-tokenized (approved, non-archived) collections, newest first, for the drop page & /app cards."""
        pinned = set(self.pinned_datasets(sid) or [])
        s_qs = f'&s={quote(sid)}' if self.valid_session_id(sid) else ''
        groups = {}
        order = []
        for ds in self.datasets():
            try:
                m = self.meta(ds)
            except (KeyError, OSError, ValueError):
                continue
            if not self.approved(ds) or m.get('archived'):
                continue
            cid = m.get('collection') or ds
            if cid not in groups:
                groups[cid] = []
                order.append(cid)
            c = m.get('consent') or {}
            groups[cid].append({
                'dataset': ds,
                'file': m['file'],
                'hidden': len(c.get('hidden') or []),
                'at': c.get('at', ''),
                'pinned': ds in pinned,
                'url': f"{base_path}/consent/{user}/{ds}?t={m['token']}&edit=1{s_qs}",
            })
        return [{'id': cid, 'files': groups[cid], 'pinned': any(f['pinned'] for f in groups[cid])} for cid in order]

    def readable(self, ds):
        """Whether the file opens as at least one table. One that doesn't is removed again (unless approved before),
        so the person hears why at once instead of a failed check, and Claude never lists it."""
        try:
            return bool(self.sheets(ds))
        except Exception:  # noqa: BLE001: any reader failure means the same thing to the person
            if not self.approved(ds):
                import shutil
                shutil.rmtree(self.dataset_dir(ds), ignore_errors=True)
            return False

    def datasets(self):
        """Newest first."""
        found = []
        for m in (self.root / 'datasets').glob('*/meta.json'):
            try:
                found.append((json.loads(m.read_text()).get('added', ''), m.parent.name))
            except (OSError, ValueError):
                continue
        return [ds for _, ds in sorted(found, reverse=True)]

    def drop_token(self):
        """The secret in this person's file-drop link (one per person, kept)."""
        f = self.root / 'drop.json'
        with self.lock:
            try:
                return json.loads(f.read_text())['token']
            except (OSError, ValueError, KeyError):
                t = secrets.token_urlsafe(18)
                privacy._write(f, {'token': t})
                return t

    def approved(self, ds):
        c = self.meta(ds).get('consent')
        return bool(c and c.get('policy') == POLICY_VERSION and c.get('fingerprint') == self.meta(ds)['fingerprint'])

    def sheets(self, ds):
        frames, _ = privacy.fk.raw_sheets(str(self.root / self.file_key(ds)))
        return {s: layout.drop_repeated_headings(f) for s, f in frames.items()}

    def positions(self, ds):
        """Per sheet: the spreadsheet row of each data row, and the column letter of each column, as people see them
        in Excel. io's reader drops blank rows and title rows, so a table's row 8 was the sheet's row 15, and Claude
        cited E8 for a cell that is E15 (benchmark dev-xlsx-headers-001, 2026-12-01)."""
        from openpyxl.utils import get_column_letter

        def build():
            out = {}
            for sheet, frame in self._split(ds, self.sheets(ds)).items():
                rows = frame.attrs.get('sheet_rows') or list(range(2, len(frame) + 2))
                cols = frame.attrs.get('sheet_cols') or list(range(len(frame.columns)))
                out[sheet] = (rows, {str(c): get_column_letter(j + 1) for c, j in zip(frame.columns, cols)})
            return out
        return self._cached('positions', ds, build)

    def layout(self, ds):
        """Per sheet of the file as uploaded: guessed blocks of rows that look like a separate table (each with an id,
        a name and why), the file's computed columns and totals rows (from its formulas). See layout.py."""
        def build():
            raw = self.sheets(ds)
            vault = self._cached('vault', None, self.vault)
            try:
                forms = layout.formulas(self.root / self.file_key(ds), raw, mask=lambda v: self.mask_value(v, vault))
            except Exception:  # noqa: BLE001  formulas are hints; a file we can't read them from loses only those
                forms = {}
            out = {}
            for sheet, frame in raw.items():
                rows = frame.attrs.get('sheet_rows') or list(range(2, len(frame) + 2))
                f = forms.get(sheet) or {}
                found = layout.blocks(frame, f.get('totals_rows') or {})
                for b in found:
                    b['id'], b['name'] = layout.block_id(sheet, rows, b), layout.block_name(sheet, rows, b)
                    b['rows'] = [rows[i] for i in b['index']]
                out[sheet] = {'blocks': found, 'computed': f.get('computed') or [],
                              'totals_rows': [rows[i] for i in (f.get('totals_rows') or {})],
                              'totals_example': next(iter((f.get('totals_rows') or {}).values()), None)}
            return out
        return self._cached('layout', ds, build)

    def split_confirmed(self, ds):
        """Blocks the person confirmed as separate tables on the review page."""
        return set(((self.meta(ds).get('consent') or {}).get('split')) or ())

    def _split(self, ds, frames):
        """Confirmed blocks become tables of their own (same columns, same coding); the rest is as uploaded."""
        confirmed = self.split_confirmed(ds)
        if not confirmed:
            return frames
        found = {s: v['blocks'] for s, v in self.layout(ds).items()}
        rows = {s: f.attrs.get('sheet_rows') or list(range(2, len(f) + 2)) for s, f in self.sheets(ds).items()}
        return layout.split(frames, found, confirmed, lambda s: rows[s])

    @staticmethod
    def layout_key(columns):
        """A sheet's layout: its column names, in any order (io's header_key). Next month's file has the same one."""
        return hashlib.sha256('|'.join(sorted(str(c).strip().lower() for c in columns)).encode()).hexdigest()[:16]

    def earlier_choices(self, ds):
        """layout -> the columns hidden, from the newest approved file with a sheet of that layout."""
        found = {}
        for other in self.datasets():  # newest first
            if other == ds:
                continue
            try:
                m = self.meta(other)
            except (KeyError, OSError, ValueError):
                continue
            if self.approved(other):
                for key in (m.get('layouts') or {}).values():
                    found.setdefault(key, set(m['consent']['hidden']))
        return found

    def suggestions(self, ds):
        """Per sheet: each column, whether we suggest hiding it from the model, why, and samples before and after.
        A sheet laid out like one the person already reviewed starts with their choices, not ours."""
        path = str(self.root / self.file_key(ds))
        earlier = self.earlier_choices(ds)
        out = {}
        for sheet, frame in self.sheets(ds).items():
            rows = privacy.suggest(path, sheet)
            before = earlier.get(self.layout_key(frame.columns))
            for r in rows:
                r['tier'] = privacy.column_tier(r['column'], frame[r['column']],
                                                is_meta_sheet=privacy._is_meta_sheet(sheet),
                                                detected_class=r.get('detected_class'))
                r['raw_reason'] = r['reason']
                r['suggested_mask'] = bool(r['mask'] or ID_HEADING.search(r['column']))
                if before is not None:
                    r['mask'] = r['column'] in before
                    r['reason'] = 'you hid it last time' if r['mask'] else 'you showed it last time'
                    continue
                # A direct identifier by its tier is suggested for hiding too when the tier is solid: a credential or
                # contact heading (a 'PAN' column was tier direct_id but shown by default), or a person heading over
                # values shaped like names. A bare id/_id or *_name heading over record codes ('V001') or words
                # ('revenue', 'base') is left to the classifier: hiding those put ordinary words in the chat hunt
                # (bench, 2026-12-04).
                solid = r['tier'] == 'direct_id' and (
                    STRONG_ID_HEADING.search(r['column'])
                    or (privacy._class(r['column']) == 'person_name' and privacy._looks_like_names(frame[r['column']])))
                if not r['mask'] and (ID_HEADING.search(r['column']) or solid):
                    r['mask'], r['reason'] = True, 'identifier column heading'
                    frame1 = privacy._frame(path, sheet)[[r['column']]]
                    coded = privacy._code_frame(frame1, {r['column']: True}, PseudonymMap())
                    r['as_sent'] = coded[r['column']].head(3).astype(str).tolist()
                r['reason'] = plain_reason(r['reason'], r['mask'])
            out[sheet] = rows
        return out

    def approve(self, ds, columns, geo_modes=None, split=None):
        """Record the person's choice, 3-class column tiers, and activate this collection's vault scope."""
        with self.lock:
            meta = self.meta(ds)
            sheets = self.sheets(ds)
            path = str(self.root / self.file_key(ds))
            tiers = {}
            for sname, frame in sheets.items():
                is_meta = privacy._is_meta_sheet(sname)
                det = {r['column']: r.get('detected_class') for r in privacy.suggest(path, sname)}
                for c in frame.columns:
                    c_str = str(c)
                    t = privacy.column_tier(c_str, frame[c], is_meta_sheet=is_meta,
                                            detected_class=det.get(c_str))
                    # Direct ID wins if a column name appears on multiple sheets
                    if c_str not in tiers or t == 'direct_id':
                        tiers[c_str] = t
            # The tiers go with the choice, so the gateway's chat vault uses the same ones the person saw.
            privacy.set(self.root, self.file_key(ds), mode='mask', columns={c: bool(v) for c, v in columns.items()},
                        tiers=tiers)
            privacy.session_vault(self.root)  # seed every hidden cell now, so the gateway knows them all
            modes = {str(c): m for c, m in (geo_modes or {}).items()
                     if m in ('donut', 'synthetic') and columns.get(str(c))}
            meta['consent'] = {'policy': POLICY_VERSION, 'fingerprint': meta['fingerprint'], 'at': now(),
                               'hidden': sorted(c for c, v in columns.items() if v),
                               'tiers': tiers,
                               **({'geo_modes': modes} if modes else {})}
            known = {b['id'] for v in self.layout(ds).values() for b in v['blocks']}
            chosen = sorted(set(split or ()) & known)
            if chosen:
                meta['consent']['split'] = chosen
            meta['layouts'] = {sheet: self.layout_key(frame.columns) for sheet, frame in sheets.items()}
            self.save_meta(ds, meta)
            self.activate_scope(ds, merge=False)

    def vault(self):
        return privacy.active_vault(self.root, privacy._session_map(self.root))

    def mask_value(self, v, vault):
        """A value going to the model: known private values become their codes (exact + hard validators only,
        never fuzzy matching on structured database cells or schema)."""
        if v is None or isinstance(v, bool):
            return v
        text = str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
        if not privacy.matched_in_text(text):  # io's rule: short numbers and years are too common to be private
            return v
        code = vault.forward.get(normalise(text))
        if code:
            return code
        if isinstance(v, str):
            masked, _ = privacy._redact(v, vault, lambda s: [], fuzzy=False)
            return masked
        return v

    def spelled_columns(self, ds):
        """Hidden columns whose codes stand for words (names, places, addresses). Each spelling has its own code, so
        a count or match on them is best effort. Numbers (phones, Aadhaar...) are coded by their digits: exact."""
        frames, _, _ = self._cached('frames', ds, lambda: self.model_frames(ds))
        return {str(c) for frame in frames.values() for c in frame.columns
                if frame[c].astype(str).str.fullmatch(r'(NAME|PLACE|ADDRESS)_\d{3,}').any()}

    def model_frames(self, ds, preview=None):
        """What the model works on: hidden text columns as codes; hidden lat/long columns as donut-shifted (0.5-2 km,
        default) or synthetic numbers; hidden numeric measures as synthetic numbers (same shape, made up, never equal
        to a real value).
        preview=(hidden columns, scratch vault[, geo_modes]): the same view for choices not made yet; nothing is saved."""
        import hashlib as _h
        import random
        import pandas as pd
        path = self.root / self.file_key(ds)
        hidden = set(preview[0]) if preview else set(self.meta(ds)['consent']['hidden'])
        geo_modes = (preview[2] if preview and len(preview) > 2 and preview[2] is not None
                     else (self.meta(ds).get('consent') or {}).get('geo_modes') or {})
        out, synthetic, donut = {}, set(), set()
        for sheet, real in self.sheets(ds).items():
            if preview:
                frame = privacy._code_frame(real, {str(c): str(c) in hidden for c in real.columns}, preview[1]).copy()
            else:
                frame = privacy.masked_frame(self.root, self.file_key(ds), path, sheet).copy()
            # 1. Handle hidden geographic coordinate columns first (default: donut 0.5-2 km; option: synthetic)
            geo_cols = {str(c): geo_kind(c, real[c]) for c in real.columns if str(c) in hidden}
            geo_cols = {c: k for c, k in geo_cols.items() if k}
            handled_geo = set()
            lat_cols = [c for c, k in geo_cols.items() if k == 'lat' and geo_modes.get(c, 'donut') == 'donut']
            lon_cols = [c for c, k in geo_cols.items() if k == 'lon' and geo_modes.get(c, 'donut') == 'donut']
            for lat_c, lon_c in zip(lat_cols, lon_cols):
                lat_num = pd.to_numeric(real[lat_c].replace('', None), errors='coerce')
                lon_num = pd.to_numeric(real[lon_c].replace('', None), errors='coerce')
                new_lats, new_lons = [], []
                for idx, (la, lo, rla, rlo) in enumerate(zip(lat_num, lon_num, real[lat_c], real[lon_c])):
                    if pd.isna(la) or pd.isna(lo):
                        new_lats.append(None if pd.isna(rla) or str(rla).strip() == '' else rla)
                        new_lons.append(None if pd.isna(rlo) or str(rlo).strip() == '' else rlo)
                        continue
                    rng = random.Random(_h.sha256(f'{ds}|{sheet}|donut|{lat_c}|{lon_c}|{idx}'.encode()).hexdigest())
                    dlat, dlon = _donut_delta(rng, float(la))
                    new_lats.append(round(max(-90.0, min(90.0, float(la) + dlat)), 4))
                    new_lons.append(round(max(-180.0, min(180.0, float(lo) + dlon)), 4))
                frame[lat_c], frame[lon_c] = new_lats, new_lons
                donut.update((lat_c, lon_c))
                handled_geo.update((lat_c, lon_c))
            for c, kind in geo_cols.items():
                if c in handled_geo:
                    continue
                mode = geo_modes.get(c, 'donut')
                if mode == 'donut':
                    if kind == 'pair':
                        shifted = []
                        for idx, raw in enumerate(real[c]):
                            m = GPS_PAIR_RE.match(str(raw or ''))
                            if not m:
                                shifted.append(None if pd.isna(raw) or str(raw).strip() == '' else raw)
                                continue
                            la, lo = float(m.group(1)), float(m.group(2))
                            rng = random.Random(_h.sha256(f'{ds}|{sheet}|donut|{c}|{idx}'.encode()).hexdigest())
                            dlat, dlon = _donut_delta(rng, la)
                            shifted.append(f'{max(-90.0, min(90.0, la + dlat)):.4f}, {max(-180.0, min(180.0, lo + dlon)):.4f}')
                        frame[c] = shifted
                    else:
                        num = pd.to_numeric(real[c].replace('', None), errors='coerce')
                        shifted = []
                        for idx, (v, raw) in enumerate(zip(num, real[c])):
                            if pd.isna(v):
                                shifted.append(None if pd.isna(raw) or str(raw).strip() == '' else raw)
                                continue
                            rng = random.Random(_h.sha256(f'{ds}|{sheet}|donut|{c}|{idx}'.encode()).hexdigest())
                            dist = rng.uniform(DONUT_MIN_M, DONUT_MAX_M) * rng.choice((-1.0, 1.0))
                            delta = dist / 111_320.0
                            bound = 90.0 if kind == 'lat' else 180.0
                            shifted.append(round(max(-bound, min(bound, float(v) + delta)), 4))
                        frame[c] = shifted
                    donut.add(c)
                    handled_geo.add(c)
                elif mode == 'synthetic' and kind == 'pair':
                    pairs = [(float(m.group(1)), float(m.group(2))) for raw in real[c]
                             for m in [GPS_PAIR_RE.match(str(raw or ''))] if m]
                    if pairs:
                        rng = random.Random(_h.sha256(f'{ds}|{sheet}|{c}'.encode()).hexdigest())
                        la0, la1 = min(p[0] for p in pairs), max(p[0] for p in pairs)
                        lo0, lo1 = min(p[1] for p in pairs), max(p[1] for p in pairs)
                        sla, slo = (la1 - la0) or 0.5, (lo1 - lo0) or 0.5
                        fake = []
                        for raw in real[c]:
                            if not GPS_PAIR_RE.match(str(raw or '')):
                                fake.append(None if pd.isna(raw) or str(raw).strip() == '' else raw)
                                continue
                            fla = round(max(-90.0, min(90.0, rng.uniform(la0 - .2 * sla, la1 + .2 * sla))), 4)
                            flo = round(max(-180.0, min(180.0, rng.uniform(lo0 - .2 * slo, lo1 + .2 * slo))), 4)
                            fake.append(f'{fla:.4f}, {flo:.4f}')
                        frame[c] = fake
                        synthetic.add(c)
                        handled_geo.add(c)
            # 2. Hidden numeric measures (and geo columns explicitly set to 'synthetic')
            saved_tiers = (self.meta(ds).get('consent') or {}).get('tiers') or {}
            is_meta = privacy._is_meta_sheet(sheet)
            for c in real.columns:
                if str(c) not in hidden or str(c) in handled_geo:
                    continue
                # Any direct_id (in any language, e.g. Marathi mobile number, Aadhaar, account) or non-value
                # identifier heading must stay pseudonym codes (PHONE_001, PLACE_001), never synthetic numbers.
                col_tier = saved_tiers.get(str(c)) or privacy.column_tier(str(c), real[c], is_meta_sheet=is_meta)
                if col_tier == 'direct_id' or ID_HEADING.search(str(c)) or privacy._class(str(c)) != 'value':
                    continue
                vals = real[c].replace('', None)
                plain = pd.to_numeric(vals, errors='coerce')
                # Only treat genuine numeric/currency cells ("Rs 4,210", "₹12,000", "92.5%") as numeric,
                # never arbitrary text that happens to contain trailing digits ("Org 02").
                svals = vals.astype(str).str.strip()
                is_num_text = svals.str.match(r'^(?:(?:Rs\.?|INR|USD|EUR|GBP|[$₹€£])\s*)?[+-]?\d[\d,]*(?:\.\d+)?\s*%?$', case=False, na=False)
                cleaned = svals.where(is_num_text).str.replace(r'[^0-9.\-]', '', regex=True).replace('', None)
                num = pd.to_numeric(cleaned, errors='coerce').where(vals.notna())
                if not vals.notna().sum() or num.notna().sum() < .9 * vals.notna().sum():
                    continue
                rng = random.Random(_h.sha256(f'{ds}|{sheet}|{c}'.encode()).hexdigest())
                lo, hi = float(num.min()), float(num.max())
                span = (hi - lo) or abs(hi) or 1.0
                lo, hi = lo - .2 * span, hi + .2 * span
                ints = bool((num.dropna() % 1 == 0).all())
                dec_places = 4 if str(c) in geo_cols else 2
                step = 1 if ints else 10 ** (-dec_places)
                taken = {str(int(v)) if ints else str(v) for v in num.dropna()}
                fake = []
                for v, p0, raw in zip(num, plain, vals):
                    if pd.isna(v):
                        fake.append(None if pd.isna(raw) else raw)
                        continue
                    x = int(rng.uniform(lo, hi)) if ints else round(rng.uniform(lo, hi), dec_places)
                    for _ in range(len(taken) + 10):
                        if (str(int(x)) if ints else str(x)) not in taken:
                            break
                        x = (x + step) if ints else round(x + step, dec_places)
                    if pd.isna(p0):  # was text: keep its prefix and thousands separators
                        prefix = re.match(r'^\D*', str(raw)).group()
                        x = prefix + (f'{x:,}' if ',' in str(raw) else str(x))
                    fake.append(x)
                frame[c] = fake
                synthetic.add(str(c))
            out[sheet] = frame
        if not preview:
            out = self._split(ds, out)
        return out, synthetic, donut

    def preview(self, ds, hidden, n=PREVIEW_ROWS, geo_modes=None):
        """The first rows of each sheet as the model would get them if these columns were hidden: the same coding,
        donut/synthetic coordinates, synthetic numbers and text checks as the real thing, on a scratch copy of the vault
        that is never saved. changed[i] lists the columns whose cell in row i differs from the file."""
        vault = self.vault()
        vault.path = None
        frames, synthetic, donut = self.model_frames(ds, preview=(hidden, vault, geo_modes))
        real = self.sheets(ds)
        out = {}
        for sheet, frame in frames.items():
            rows, changed = [], []
            for got, orig in zip(frame.head(n).itertuples(index=False), real[sheet].head(n).itertuples(index=False)):
                vals = [self.mask_value(jsonable(v), vault) for v in got]
                rows.append(vals)
                changed.append([j for j, (a, b) in enumerate(zip(vals, orig))
                                if str('' if a is None else a) != str('' if jsonable(b) is None else jsonable(b))])
            out[sheet] = {'rows': rows, 'changed': changed,
                          'synthetic': [str(c) for c in frame.columns if str(c) in synthetic],
                          'donut': [str(c) for c in frame.columns if str(c) in donut]}
        return out

    def describe(self, ds, sample=5, tables=None, mask=True):
        """What the model may see: sheets, tables, columns, row counts and (for small workbooks or requested tables)
        column profiles and sample rows. Cached per (dataset, tables, sample, mask) until vault/consent changes."""
        req_tables = tuple(sorted({str(t).strip().lower() for t in (tables or []) if str(t).strip()})) or None

        def build():
            self.activate_scope(ds, merge=True)
            meta = self.meta(ds)
            vault = self._cached('vault', None, self.vault) if mask else None
            hidden = set(meta['consent']['hidden']) if mask else set()
            tiers = (meta['consent'].get('tiers') or {}) if mask else {}
            if mask:
                frames, synthetic, donut = self._cached('frames', ds, lambda: self.model_frames(ds))
            else:
                frames, synthetic, donut = self._split(ds, self.sheets(ds)), set(), set()
            positions = self.positions(ds)
            total_cols = sum(len(f.columns) for f in frames.values())
            compact = req_tables is None and (len(frames) > 3 or total_cols > 40)
            sheets = []
            available = [table_name(s) for s in frames]
            for sheet, frame in frames.items():
                tname = table_name(sheet)
                if req_tables is not None and tname.lower() not in req_tables and sheet.strip().lower() not in req_tables:
                    continue
                cols = [str(c) for c in frame.columns]
                letters = positions[sheet][1]
                if compact:
                    compact_cols = []
                    for c in cols:
                        col_info = {'name': c, 'excel_column': letters.get(c)}
                        if c in tiers:
                            col_info['tier'] = tiers[c]
                        if c in hidden and c not in synthetic and c not in donut:
                            col_info['coded'] = True
                        elif c in donut:
                            col_info['donut_geo'] = True
                        elif c in synthetic:
                            col_info['synthetic'] = True
                        compact_cols.append(col_info)
                    sheets.append({'sheet': sheet, 'table': tname, 'rows': len(frame), 'columns': compact_cols})
                else:
                    rows = [[self.mask_value(jsonable(v), vault) if mask else jsonable(v) for v in row]
                            for row in frame.head(sample).itertuples(index=False)]
                    sheets.append({
                        'sheet': sheet, 'table': tname, 'rows': len(frame),
                        'columns': [{'name': c, 'excel_column': letters.get(c),
                                     **({'tier': tiers[c]} if c in tiers else {}),
                                     'coded': c in hidden and c not in synthetic and c not in donut,
                                     'synthetic': c in synthetic,
                                     **({'donut_geo': True} if c in donut else {}),
                                     **profile(frame[c], vault, self, mask=mask)} for c in cols],
                        'sample_rows': rows,
                    })
            self._describe_layout(ds, sheets, frames, positions, vault, mask=mask)
            out = {'dataset': ds, 'file': meta['file'], 'sheets': sheets}
            if compact:
                out['summary_only'] = True
                out['note'] = (
                    f'This workbook has {len(frames)} sheets, so column profiles and sample rows are omitted to keep '
                    'this catalog compact. Call io_read with tables=["table_name", ...] to inspect column profiles '
                    'and sample rows for the specific sheet(s) you need, or query any table directly with io_execute. '
                    + ('Coded columns hold codes (NAME_001...): use them as-is in SQL and in pages. Synthetic columns '
                       'hold made-up numbers of the right shape; for real numbers use io_export or io_publish. ' if mask else '')
                    + 'Every table also has a _row column for spreadsheet row citations.' + LAYOUT_NOTE
                )
            else:
                if req_tables is not None and not sheets:
                    out['available_tables'] = available
                out['note'] = (
                    ('Coded columns hold codes (NAME_001...): use them as-is in SQL and in pages. Synthetic columns '
                     'hold made-up numbers of the right shape: build and test with them, but never report them as '
                     'facts; to show real results, use io_export or an io_publish page, which run on the real '
                     'numbers. ' if mask else '')
                    + 'Each column lists '
                    'how many cells are numbers, text and empty; where numbers and text mix (text_examples), '
                    'clean the text before calculating or those cells will drop out. Columns with few distinct values list '
                    'them with counts (values), and number columns give min and max: use these instead of a query '
                    'per column. Every table also has a _row column: the '
                    'row number in the spreadsheet. To cite a cell, put the column\'s excel_column before it (E and '
                    '_row 15 is E15). Blank and title rows are not in the tables, so never count rows yourself.' + LAYOUT_NOTE
                )
            return out

        return self._cached(('describe', req_tables, sample, mask), ds, build)

    def _describe_layout(self, ds, sheets, frames, positions, vault, mask=True):
        """What the file's layout tells the model, per table: computed columns and totals rows from its formulas,
        blocks of rows that look like a separate table (unless the person already split them out), and number
        columns whose stray labels are empty in SQL. A survey sheet took 67 queries to understand without these
        (2026-12-07)."""
        try:
            lay = self.layout(ds)
        except Exception:  # noqa: BLE001  hints only
            return
        confirmed = self.split_confirmed(ds)
        for entry in sheets:
            sheet, frame = entry['sheet'], frames.get(entry['sheet'])
            if frame is None:
                continue
            info = lay.get(sheet)
            if info is None:
                parent = next((p for p, v in lay.items() if any(b['name'] == sheet for b in v['blocks'])), None)
                if parent:
                    entry['split_from'] = parent
            else:
                if info['computed']:
                    entry['computed_columns'] = [{k: c[k] for k in ('column', 'excel_column', 'formula')}
                                                 for c in info['computed'][:30]]
                left = [b for b in info['blocks'] if b['id'] not in confirmed]
                gone = {r for b in info['blocks'] if b['id'] in confirmed for r in b['rows']}
                totals = [r for r in info['totals_rows'] if r not in gone]
                if totals:
                    entry['totals_rows'] = {'rows': totals, 'example': info['totals_example']}
                if left:
                    entry['other_blocks'] = [{'rows': f"{b['rows'][0]}-{b['rows'][-1]}", 'why': b['why'],
                                              'columns_filled': len(b['columns'])} for b in left]
            rows = positions.get(sheet, ([],))[0]
            mv = (lambda v: self.mask_value(v, vault)) if mask else (lambda v: v)
            stray, more = layout.stray_summary(frame, rows, mask=mv)
            if stray:
                entry['labels_in_number_columns'] = stray + ([{'more_columns': more}] if more else [])

    @staticmethod
    def _is_catalog_query(sql, user_tables):
        """True when a query only inspects DuckDB catalog metadata (information_schema / duckdb_tables / SHOW / DESCRIBE)
        and does not reference any user data table."""
        stripped = re.sub(r"'[^']*'", "''", sql)
        catalog = bool(re.search(r'\b(information_schema|duckdb_tables|duckdb_columns|duckdb_views)\b', stripped, re.I)
                       or re.match(r'^\s*(SHOW|DESCRIBE|DESC)\b', stripped, re.I))
        if not catalog:
            return False
        if re.match(r'^\s*(SHOW|DESCRIBE|DESC)\b', stripped, re.I):
            return True
        low = stripped.lower()
        return not any(re.search(rf'\b(from|join)\s+"?{re.escape(t)}"?\b', low) for t in user_tables)

    # ---------- private queries ----------
    def query(self, ds, sql, mask=True, limit=MAX_ROWS):
        """Read-only SQL with DuckDB, inside IO.

        mask=True (for the model): runs on the CODED copy, where every hidden cell is already its code. Nothing the
        query computes can reveal a hidden value (not substr(), length() or ascii() either), because the real values
        aren't there. Codes are consistent, so filters, joins and group-bys on them still work.
        mask=False (for the person: exports and minis): runs on the original data; codes in the SQL are matched to
        their real values first. These results never go back to the model."""
        import duckdb
        import pandas as pd
        full = privacy._session_map(self.root)
        if mask:
            self.activate_scope(ds, merge=True)
            frames, _, _ = self._cached('frames', ds, lambda: self.model_frames(ds))
        else:
            frames = self._split(ds, self.sheets(ds))
            sql = TOKEN_RE.sub(lambda m: full.display.get(m.group(), m.group()).replace("'", "''"), sql)
        if re.search(r'\b(attach|copy|install|load|export|import|pragma|set|create|insert|update|delete|drop|alter|call)\b',
                     re.sub(r"'[^']*'", "''", sql), re.I):
            raise ValueError('Only read-only SELECT queries are allowed')
        con = duckdb.connect(':memory:')
        try:
            positions = self.positions(ds)
            for sheet, frame in frames.items():
                frame = frame.copy()
                rows = positions[sheet][0]
                if '_row' not in frame.columns and len(rows) == len(frame):
                    frame['_row'] = rows
                # number columns become numbers, a few stray labels ('NA', 'seed') empty; "Rs 8,500" stays text
                frame = layout.sql_frame(frame)
                con.register(table_name(sheet), frame)
            # A CSV's one table is 'csv'; the model often writes the file's name instead (FROM sphabt, FROM
            # "10_data-predictor-effect"), fails once and retries (5 of 63 bench chats, 2026-12-04). Accept both.
            aliases = []
            if list(frames) == ['csv']:
                stem = Path(self.meta(ds)['file']).stem.replace('"', '')
                for alias in dict.fromkeys([table_name(stem), stem]):
                    if alias and alias.lower() != 'csv' and alias.lower() not in (a.lower() for a in aliases):
                        con.execute(f'CREATE VIEW "{alias}" AS SELECT * FROM csv')
                        aliases.append(alias)
            con.execute("SET enable_external_access=false")
            con.execute("SET lock_configuration=true")
            timer = threading.Timer(15, con.interrupt)
            timer.start()
            try:
                cur = con.execute(sql)
                if not cur.description:
                    raise ValueError('Only SELECT queries that return rows are allowed')
                cols = [d[0] for d in cur.description]
                rows = cur.fetchmany(limit + 1)
            finally:
                timer.cancel()
        finally:
            con.close()
        more = len(rows) > limit
        rows = [[jsonable(v) for v in r] for r in rows[:limit]]
        user_tables = [table_name(s) for s in frames] + [a.lower() for a in aliases]
        if mask and not self._is_catalog_query(sql, user_tables):
            # belt and braces: anything still matching a known value is coded (exact only, never catalog metadata)
            vault = self._cached('vault', None, self.vault)
            rows = [[self.mask_value(v, vault) for v in r] for r in rows]
        return {'columns': cols, 'rows': rows, 'truncated': more}

    def link_code(self, url):
        """A secret link becomes a vault value with its own code (LINK_001). The model only ever handles the code;
        the gateway shows the person the real link, and codes the link again if it ever heads back out."""
        with privacy.session_lock(self.root):
            full = privacy._session_map(self.root)
            code = full.token(url, 'link')
            privacy._save(full)
        return code

    def restore(self, text):
        full = privacy._session_map(self.root)
        return TOKEN_RE.sub(lambda m: full.display.get(m.group(), m.group()), text)

    # ---------- minis ----------
    def publish(self, title, page, datasets=()):
        """Store a new version of a mini. The page keeps its codes on disk; real values are put back only when
        the page is served to someone holding its link."""
        slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40] or 'mini'
        d = self.root / 'minis' / slug
        with self.lock:
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
            mp = d / 'mini.json'
            meta = json.loads(mp.read_text()) if mp.exists() else {'title': title, 'token': secrets.token_urlsafe(18),
                                                                   'versions': []}
            for ds in datasets:
                if not self.approved(ds):
                    raise PermissionError(f'Dataset {ds} has not been approved')
            # Reject broken dashboards that fetch non-existent ./data/<invented>.json paths.
            ds_set = set(datasets)
            if './data/' in page:
                if not ds_set:
                    raise ValueError(
                        'HTML references ./data/ but datasets=[] is empty. Embed computed JSON directly inline in '
                        '<script>, or pass datasets=[<dataset_id>] and fetch ONLY ./data/<dataset_id>.json.'
                    )
                refs = re.findall(r'\./data/([A-Za-z0-9_.-]+)\.json', page)
                bad_refs = [m for m in refs if m not in ds_set]
                if bad_refs or not any(r in ds_set for r in refs):
                    allowed = ', '.join(f'./data/{d}.json' for d in sorted(ds_set))
                    raise ValueError(
                        f'HTML fetches invalid ./data/ path. Only {allowed} exists (never invent ./data/summary.json '
                        'or dynamic filenames), or embed your computed JSON inline in <script> instead of calling fetch().'
                    )
            v = len(meta['versions']) + 1
            (d / f'v{v}.html').write_text(page)
            meta['versions'].append({'v': v, 'at': now(), 'datasets': list(datasets)})
            meta['title'] = title
            privacy._write(mp, meta)
        return slug, v, meta['token']

    def mini(self, slug, token):
        d = self.root / 'minis' / slug
        meta = json.loads((d / 'mini.json').read_text())
        if not secrets.compare_digest(token or '', meta['token']):
            raise PermissionError('Bad link')
        v = meta['versions'][-1]
        return meta, v, (d / f"v{v['v']}.html").read_text()

    # ---------- exports ----------
    def export(self, ds, sql, title):
        from openpyxl import Workbook
        title = self.restore(title)  # the model writes codes; the person's file gets real words
        result = self.query(ds, sql, mask=False, limit=FULL_ROWS)
        wb = Workbook()
        ws = wb.active
        ws.title = re.sub(r'[\[\]:*?/\\]', ' ', title)[:31] or 'Export'
        ws.append(result['columns'])
        for r in result['rows']:
            ws.append(r)
        token = secrets.token_urlsafe(18)
        d = self.root / 'exports' / token
        d.mkdir(parents=True, mode=0o700)
        name = (re.sub(r'[^\w\- ]+', '', title).strip() or 'export')[:60] + '.xlsx'
        wb.save(d / name)
        return token, name, len(result['rows'])


# ---------- the consent page ----------
# The look of io's review sheet (the desktop app shown at the Pune event): dark grey, the file as a grid, hidden columns
# in orange, and a Preview of exactly what leaves.
PAGE = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{title}</title><style>
:root{{--bg:#1a1d21;--panel:#22262b;--gut:#2a2e34;--line:#33383f;--ink:#e8e6e1;--dim:#8b9096;--hi:#e8b26a;--hibg:rgba(232,178,106,.13);--grn:#7fbf7f}}
*{{box-sizing:border-box}} html,body{{height:100%}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,'Segoe UI',system-ui,sans-serif;display:flex;flex-direction:column}}
button,.btn{{font:inherit;color:var(--ink);background:none;border:1px solid var(--line);border-radius:10px;padding:8px 16px;cursor:pointer;display:inline-block;text-decoration:none}}
button:hover,.btn:hover{{border-color:var(--dim)}} button.go,.btn.go{{border-color:var(--hi);color:var(--hi)}} button:disabled{{opacity:.5;cursor:default}}
.dim{{color:var(--dim)}} code{{background:var(--panel);padding:1px 5px;border-radius:4px;color:var(--hi)}}
#top{{display:flex;align-items:center;gap:14px;padding:12px 18px;border-bottom:1px solid var(--line);flex-wrap:wrap}}
#top .file{{font-weight:600}} #tabs{{display:flex;gap:6px;overflow-x:auto}}
#tabs button{{padding:5px 12px;font-size:13px;white-space:nowrap}} #tabs button.on{{border-color:var(--hi);color:var(--hi)}}
#mode{{font-size:12.5px;margin-left:auto}}
#grid{{flex:1;overflow:auto}}
table{{border-collapse:separate;border-spacing:0;font-size:13.5px}}
th,td{{padding:6px 12px;border-bottom:1px solid var(--line);border-right:1px solid var(--line);text-align:left;white-space:nowrap;max-width:280px;overflow:hidden;text-overflow:ellipsis}}
thead th{{position:sticky;background:var(--panel);z-index:3}}
thead tr.letters th{{top:0;height:26px;padding:3px 12px;font-weight:400;font-size:11.5px;color:var(--dim);text-align:center;background:var(--gut)}}
thead tr.names th{{top:26px;cursor:pointer;user-select:none;vertical-align:top}}
thead tr.letters th.col{{cursor:pointer}}
th .why{{display:block;font-weight:400;font-size:11px;color:var(--hi)}}
th.rn,td.rn{{position:sticky;left:0;background:var(--gut);color:var(--dim);font-size:11.5px;text-align:right;padding:6px 8px;width:48px;min-width:48px;max-width:48px;z-index:2;box-shadow:1px 0 0 var(--line)}}
thead th.rn{{z-index:4}}
.hid{{background:var(--hibg)}} th.hid{{color:var(--hi);background:#3a3229}} thead tr.letters th.hid{{background:#3a3229;color:var(--hi)}}
th.qhint{{box-shadow:inset 0 -2px 0 rgba(139,179,217,.55)}} th.qhint .why{{color:#8bb3d9}}
thead tr.names th:not(.rn):hover{{box-shadow:inset 0 -2px 0 var(--hi)}}
td.tok{{background:var(--hibg);color:var(--hi)}}
td.odd{{background:rgba(224,122,122,.16);color:#e8a0a0}} tr.blk td:not(.rn){{background:rgba(139,179,217,.09)}}
#tabs button.guess{{border-style:dashed}}
#blockbar{{display:none;align-items:center;gap:12px;padding:10px 18px;border-bottom:1px solid var(--line);font-size:13px;background:var(--panel)}}
#blockbar.on{{display:flex}} #blockbar .why{{color:#8bb3d9}}
#bar{{display:flex;align-items:center;gap:10px;padding:12px 18px;border-top:1px solid var(--line)}}
#bar .note{{font-size:12.5px;margin-right:auto;max-width:720px;line-height:1.45}}
.card{{max-width:640px;margin:12vh auto;padding:0 24px}} .card h1{{font-size:22px;margin:0 0 6px;font-weight:600}}
.card.ok h1{{color:var(--hi)}}
#zone{{display:block;text-align:center;padding:56px 24px;border:2px dashed var(--line);border-radius:14px;cursor:pointer;margin-top:20px;background:var(--panel)}}
#zone:hover,#zone.over{{border-color:var(--hi)}} #zone b{{color:var(--hi)}}
#geo-pop{{position:fixed;z-index:20;background:var(--panel);border:1px solid var(--hi);border-radius:12px;padding:10px;width:320px;box-shadow:0 12px 32px rgba(0,0,0,.55);display:none}}
#geo-pop .pop-head{{font-size:12px;color:var(--dim);margin:0 4px 8px;display:flex;justify-content:space-between}}
#geo-pop button.opt{{display:block;width:100%;text-align:left;padding:8px 10px;margin:4px 0;border-radius:8px;border:1px solid var(--line);background:var(--bg)}}
#geo-pop button.opt:hover{{border-color:var(--dim)}}
#geo-pop button.opt.on{{border-color:var(--hi);background:var(--hibg)}}
#geo-pop .opt-t{{display:block;font-size:13px;font-weight:600;color:var(--ink)}}
#geo-pop button.opt.on .opt-t{{color:var(--hi)}}
#geo-pop .opt-d{{display:block;font-size:11.5px;color:var(--dim);margin-top:2px;line-height:1.35}}
</style></head><body>{body}</body></html>"""

REVIEW_JS = r"""
const D = JSON.parse(document.getElementById('data').textContent);
const $ = s => document.querySelector(s);
const esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const hidden = new Set(D.hidden);
const split = new Set(D.split || []);
const geoSet = new Set(D.geo || []);
const quasiSet = new Set(D.quasi || []);
const geoModes = Object.assign({}, D.geoModes || {});
const tiers = D.tiers || {};
const tierLabel = t => t === 'direct_id' ? 'direct id' : t === 'sensitive_measure' ? 'sensitive measure' : 'quasi-id';
let tab = 0, preview = null, openGeo = null;
const letter = i => { let s = ''; i += 1; while (i) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = (i - m - 1) / 26; } return s; };
function closeGeo(){ openGeo = null; const pop = $('#geo-pop'); if (pop) pop.style.display = 'none'; }
function showGeoMenu(col, anchor){
  const pop = $('#geo-pop');
  openGeo = col;
  const isHid = hidden.has(col);
  const mode = geoModes[col] || 'donut';
  const cur = !isHid ? 'show' : mode;
  pop.innerHTML = `<div class=pop-head><span>Location: <b>${esc(col)}</b></span><span>mode</span></div>`
    + `<button type=button class="opt ${cur === 'donut' ? 'on' : ''}" data-m="donut"><span class=opt-t>Donut (0.5-2 km) - default</span><span class=opt-d>Shifts points 0.5-2 km to hide exact spots.</span></button>`
    + `<button type=button class="opt ${cur === 'synthetic' ? 'on' : ''}" data-m="synthetic"><span class=opt-t>Synthetic numbers</span><span class=opt-d>Made-up coordinates; real points stay in exports and dashboards.</span></button>`
    + `<button type=button class="opt ${cur === 'show' ? 'on' : ''}" data-m="show"><span class=opt-t>Show real coordinates</span><span class=opt-d>Send exact coordinates.</span></button>`;
  const r = anchor.getBoundingClientRect();
  pop.style.display = 'block';
  const left = Math.min(Math.max(12, r.left), window.innerWidth - 336);
  const top = Math.min(r.bottom + 6, window.innerHeight - pop.offsetHeight - 16);
  pop.style.left = left + 'px';
  pop.style.top = top + 'px';
  pop.querySelectorAll('button.opt').forEach(btn => btn.onclick = e => {
    e.stopPropagation();
    const m = btn.dataset.m;
    if (m === 'show') { hidden.delete(col); }
    else { hidden.add(col); geoModes[col] = m; }
    closeGeo();
    render();
  });
}
document.addEventListener('click', e => { if (openGeo && !e.target.closest('#geo-pop') && !e.target.closest('thead th[data-c]')) closeGeo(); });
function render(){
  const s = D.sheets[tab];
  $('#tabs').innerHTML = D.sheets.length > 1 ? D.sheets.map((x, i) => {
    const guess = x.block && !split.has(x.block);
    return `<button type=button class="${i === tab ? 'on' : ''} ${guess ? 'guess' : ''}" data-i="${i}" title="${guess ? 'Our guess: a separate table' : ''}">${esc(x.name)}${guess ? '?' : ''}</button>`;
  }).join('') : '';
  const bb = $('#blockbar');
  if (s.block) {
    const yes = split.has(s.block);
    bb.className = 'on';
    bb.innerHTML = yes
      ? `<span>Separate table for Claude.</span><button type=button id=blk>Undo</button>`
      : `<span>Looks like a separate table: <span class=why>${esc(s.blockWhy.join('; '))}</span>. If not confirmed, sent as part of ${esc(s.parent)}.</span><button type=button class=go id=blk>Separate table</button>`;
    $('#blk').onclick = () => { yes ? split.delete(s.block) : split.add(s.block); render(); };
  } else { bb.className = ''; bb.innerHTML = ''; }
  document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => { closeGeo(); tab = +b.dataset.i; render(); });
  const p = preview && preview[s.name];
  $('#mode').innerHTML = p ? '<span style="color:var(--hi)">Preview: what Claude sees</span>'
                           : '<span class=dim>Click a column to hide or show it</span>';
  const cls = c => hidden.has(c) ? 'hid' : '';
  let h = '<table><thead><tr class=letters><th class=rn></th>' + s.columns.map((c, i) => `<th class="col ${cls(c)}" data-c="${i}">${(s.letters && s.letters[i]) || letter(i)}</th>`).join('') + '</tr>';
  h += '<tr class=names><th class=rn></th>' + s.columns.map((c, i) => {
    const isGeo = geoSet.has(c);
    const isQuasi = quasiSet.has(c);
    const gmode = geoModes[c] || 'donut';
    const tname = tierLabel(tiers[c] || 'quasi_id');
    let why = '', hcls = cls(c);
    if (hidden.has(c)) {
      if (isGeo) {
        why = gmode === 'donut' ? 'quasi-id: donut (0.5-2 km)' : 'quasi-id: synthetic';
      } else if (tiers[c] === 'sensitive_measure') {
        why = 'sensitive measure: synthetic';
      } else if (s.why[c] === 'free-text') {
        why = 'free-text: hidden';
      } else if (tiers[c] === 'direct_id') {
        why = 'direct id';
      } else {
        why = tname + ': hidden';
      }
    } else if (isGeo) {
      hcls = 'qhint';
      why = 'location: click to hide';
    } else if (isQuasi) {
      hcls = 'qhint';
      why = 'quasi-id: click to hide';
    }
    const tip = (s.why[c] ? s.why[c] + ' - ' : '') + (isGeo ? 'Click for Donut, Synthetic, or Show' : (hidden.has(c) ? 'Click to show' : 'Click to hide'));
    return `<th class="${hcls}" data-c="${i}" title="${esc(tip)}">${esc(c)}${why && !p ? `<span class=why>${esc(why)}</span>` : ''}</th>`;
  }).join('') + '</tr></thead><tbody>';
  const rows = p ? p.rows : s.rows;
  rows.forEach((row, ri) => {
    const ch = p ? new Set(p.changed[ri]) : null;
    const bid = !p && s.blockRows && s.blockRows[ri];
    const rcls = bid ? 'blk' : '';
    const rtip = bid ? ` title="${esc(split.has(bid) ? 'Sent as its own table' : 'Maybe a separate table: see its tab')}"` : '';
    h += `<tr class="${rcls}"${rtip}><td class=rn>${(s.rowNums && s.rowNums[ri]) || ri + 1}</td>` + row.map((v, ci) => {
      let k = p ? (ch.has(ci) ? 'tok' : '') : cls(s.columns[ci]);
      const odd = !p && s.odd && s.odd[ci] && s.odd[ci].includes(ri);
      if (odd) k += ' odd';
      return `<td class="${k}"${odd ? ' title="Not a number: empty in sums"' : ''}>${esc(String(v ?? '').slice(0, 120))}</td>`;
    }).join('') + '</tr>';
  });
  $('#grid').innerHTML = h + '</tbody></table>';
  if (!p) document.querySelectorAll('thead th[data-c]').forEach(el => el.onclick = e => {
    e.stopPropagation();
    const c = s.columns[+el.dataset.c];
    if (geoSet.has(c)) {
      if (openGeo === c) closeGeo();
      else showGeoMenu(c, el);
      return;
    }
    closeGeo();
    hidden.has(c) ? hidden.delete(c) : hidden.add(c);
    render();
  });
  const here = s.columns.filter(c => hidden.has(c)).length;
  const shown = rows.length < s.total ? `First ${rows.length} of ${s.total} rows` : `${s.total} rows`;
  $('#note').innerHTML = p
    ? esc(shown) + ' - orange cells are masked for Claude.'
    : esc(shown) + ` - <b>${here}</b> of ${s.columns.length} columns hidden` + (hidden.size > here ? ` (${hidden.size} across file)` : '')
      + (s.oddTotal ? ` - <span style="color:#e8a0a0">${s.oddTotal} text cells in number columns</span>` : '');
  $('#preview').style.display = p ? 'none' : '';
  $('#back').style.display = p ? '' : 'none';
}
$('#preview').onclick = async () => {
  closeGeo();
  const b = $('#preview'); b.disabled = true; b.textContent = 'Coding...';
  try {
    const r = await fetch(location.href, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({action: 'preview', hide: [...hidden], geo_modes: geoModes})});
    const ct = r.headers.get('content-type') || '';
    if (!ct.includes('application/json')) throw new Error('Preview failed (HTTP ' + r.status + ')');
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || 'Preview failed');
    preview = j.sheets;
  } catch (e) { alert(e.message); }
  b.disabled = false; b.textContent = 'Preview'; render();
};
$('#back').onclick = () => { preview = null; render(); };
$('#form').onsubmit = e => {
  closeGeo();
  const go = e.submitter && e.submitter.value === 'approve';
  document.querySelectorAll('#bar button').forEach(b => b.disabled = true);
  if (go) { const k = document.createElement('input'); k.type = 'hidden'; k.name = 'action'; k.value = 'approve'; $('#form').appendChild(k);
            $('#note').textContent = 'Coding file...'; }
  const hInputs = [...hidden].map(c => `<input type=hidden name=hide value="${esc(c)}">`).join('');
  const gInputs = [...hidden].filter(c => geoSet.has(c)).map(c => `<input type=hidden name=geo_mode value="${esc(c + '=' + (geoModes[c] || 'donut'))}">`).join('');
  const sInputs = [...split].map(b => `<input type=hidden name=split value="${esc(b)}">`).join('');
  $('#hide').innerHTML = hInputs + gInputs + sInputs;
};
render();
"""


def review_defaults(ws, ds, sugg):
    """What the review page starts with when the person has not chosen before: direct IDs, free-text notes and
    lat/long (Donut 0.5-2 km) hidden; other quasi-IDs shown with a click-to-hide hint. The bench uses the same, so it
    tests what a person who just clicks Share gets."""
    geo_cols, quasi_cols, default_hide, tiers, why = set(), set(), set(), {}, {}
    for sheet, frame in ws.sheets(ds).items():
        rows = sugg.get(sheet, [])
        for c in frame.columns:
            if geo_kind(c, frame[c]):
                geo_cols.add(str(c))
        for r in rows:
            c_str = r['column']
            t = r.get('tier') or privacy.column_tier(c_str, frame[c_str], is_meta_sheet=privacy._is_meta_sheet(sheet))
            if c_str not in tiers or t == 'direct_id':
                tiers[c_str] = t
            reason = str(r.get('reason') or '').lower()
            raw_reason = str(r.get('raw_reason') or reason).lower()
            is_quasi_hint = (t == 'quasi_id' and raw_reason != 'free-text' and c_str not in geo_cols
                             and bool(r.get('suggested_mask', r['mask'])))
            if is_quasi_hint:
                quasi_cols.add(c_str)
            if reason == 'you hid it last time':
                default_hide.add(c_str)
            elif reason == 'you showed it last time':
                pass
            elif r['mask'] and not is_quasi_hint:
                default_hide.add(c_str)
        why[sheet] = {r['column']: (r.get('raw_reason') if r.get('raw_reason') == 'free-text' else r['reason'].lower())
                      for r in rows if r['mask']}
    return {'hidden': sorted(default_hide | geo_cols), 'geo': geo_cols, 'quasi': quasi_cols - geo_cols,
            'geo_modes': {c: 'donut' for c in sorted(geo_cols)}, 'tiers': tiers, 'why': why}


def consent_page(ws, ds, token, sugg, n=PREVIEW_ROWS, editing=False, drop_url=None, embed=False):
    """The file as a grid. Direct IDs, free-text notes, and lat/long (donut 0.5-2 km) start hidden;
    non-geo quasi-IDs stay visible by default with a clickable indicator so we do not over-redact."""
    meta = ws.meta(ds)
    d = review_defaults(ws, ds, sugg)
    geo_cols, quasi_cols, tiers = d['geo'], d['quasi'], d['tiers']
    sheets = []
    try:
        lay = ws.layout(ds)
    except Exception:  # noqa: BLE001  the page works without the layout guesses
        lay = {}
    from openpyxl.utils import get_column_letter
    for sheet, frame in ws.sheets(ds).items():
        nums = frame.attrs.get('sheet_rows') or list(range(2, len(frame) + 2))
        at = frame.attrs.get('sheet_cols') or list(range(len(frame.columns)))
        letters = {str(c): get_column_letter(j + 1) for c, j in zip(frame.columns, at)}
        odd, odd_total = {}, 0
        for j, c in enumerate(frame.columns):  # labels in number columns: empty in Claude's sums
            idx = layout.stray_text(frame[c]) or []
            odd_total += len(idx)
            if any(i < n for i in idx):
                odd[j] = [i for i in idx if i < n]
        blocks = (lay.get(sheet) or {}).get('blocks') or []
        sheets.append({'name': sheet, 'columns': [str(c) for c in frame.columns], 'total': len(frame),
                       'rows': [[jsonable(v) for v in r] for r in frame.head(n).itertuples(index=False)],
                       'rowNums': nums[:n], 'odd': odd, 'oddTotal': odd_total,
                       'letters': [letters[str(c)] for c in frame.columns],
                       'blockRows': {i: b['id'] for b in blocks for i in b['index'] if i < n},
                       'why': d['why'].get(sheet, {})})
        for b in blocks:  # our guess: rows below the table that look like a table of their own
            part = frame.iloc[b['index']][[c for c in frame.columns if str(c) in set(b['columns'])]]
            sheets.append({'name': b['name'], 'block': b['id'], 'parent': sheet, 'blockWhy': b['why'],
                           'columns': [str(c) for c in part.columns], 'total': len(part),
                           'rows': [[jsonable(v) for v in r] for r in part.head(n).itertuples(index=False)],
                           'rowNums': b['rows'][:n], 'odd': {}, 'oddTotal': 0, 'blockRows': {},
                           'letters': [letters[str(c)] for c in part.columns],
                           'why': d['why'].get(sheet, {})})
    saved = (meta.get('consent') or {}) if editing and ws.approved(ds) else None
    if saved is not None:
        hidden = sorted(saved.get('hidden') or [])
        saved_gm = saved.get('geo_modes') or {}
        geo_modes = {c: saved_gm.get(c, 'donut') for c in sorted(geo_cols)}
    else:
        hidden = d['hidden']
        geo_modes = d['geo_modes']
    split = sorted((saved or {}).get('split') or [])
    data = json.dumps({'sheets': sheets, 'hidden': hidden, 'geo': sorted(geo_cols), 'split': split,
                       'quasi': sorted(quasi_cols),
                       'geoModes': geo_modes, 'tiers': tiers},
                      ensure_ascii=False).replace('<', '\\u003c')
    if embed:
        back_link = ('<button type=button class=dim style="border:none;padding:4px 8px;font-size:13px" '
                     'onclick="try{window.parent.postMessage({type:\'io-review-done\',action:\'close\'},location.origin)}catch(e){}">'
                     '&lt;- Back to chat</button>')
    else:
        back_link = f'<a href="{html.escape(drop_url)}" class=dim style="font-size:13px;text-decoration:none">&lt;- Files</a>' if drop_url else ''
    go_label = 'Update choices' if editing else 'Share with codes'
    body = f"""<div id=top>{back_link}<span class=file>{html.escape(meta['file'])}</span><div id=tabs></div><span id=mode></span></div>
<div id=blockbar></div><div id=grid></div><div id=geo-pop></div>
<form id=form method=post><div id=bar><span id=note class="note dim"></span><span id=hide></span>
<button type=button id=preview>Preview</button><button type=button id=back style="display:none">Back</button>
<button name=action value=cancel>Cancel</button><button class=go name=action value=approve>{go_label}</button></div></form>
<script id=data type="application/json">{data}</script><script>{REVIEW_JS}</script>
<script>const pos=sessionStorage.getItem('ioPos'); if(pos) document.querySelector('.file').textContent+=' - file '+pos;</script>"""
    return PAGE.format(title='Review ' + html.escape(meta['file']), body=body)


def drop_page(collections=(), has_session=False):
    col_data = json.dumps(list(collections), ensure_ascii=False).replace('<', '\\u003c')
    has_sess_js = 'true' if has_session else 'false'
    body = """<div class=card><h1>Add spreadsheets for Claude</h1>
<p class=dim>Excel (.xlsx) or CSV, up to 50 MB each.</p>
<label id=zone><b>Drop files or a folder here</b><br><span class=dim>or click to choose files</span>
<input id=f type=file multiple accept=".xlsx,.xlsm,.csv" style="display:none"></label>
<p id=pick class=dim><a href=# id=folder>Choose a folder instead</a>
<input id=d type=file webkitdirectory multiple style="display:none"></p>
<div id=work style="display:none"><p id=step></p><div class=track><div id=fill></div></div><p id=sub class=dim></p></div>
<div id=list style="display:none"><ul id=items></ul><p><button class=go id=review></button> <a href="" class=dim>Add more</a></p></div>
<p id=msg class=dim></p>
<section id=cols style="display:none"><h2>Already tokenized</h2>
<div id=cdrawer class=cdrawer style="display:none"></div><div id=cgrid class=cgrid></div></section></div>
<script id=cols-data type="application/json">""" + col_data + """</script>
<style>.track{height:6px;border-radius:3px;background:var(--panel);overflow:hidden;margin:6px 0 10px}
#fill{height:100%;width:0;background:var(--hi);transition:width .2s}
#fill.wait{width:30%;animation:slide 1.4s ease-in-out infinite}
@keyframes slide{0%{margin-left:-30%}100%{margin-left:100%}} #step{margin:20px 0 0;color:var(--hi)}
#items{padding-left:18px;line-height:1.7} #items .bad{color:var(--hi)} #pick a,#list a{color:var(--dim)}
#cols{margin-top:34px;padding-top:20px;border-top:1px solid var(--line)}
#cols h2{font-size:13px;font-weight:600;color:var(--dim);text-transform:uppercase;letter-spacing:.05em;margin:0 0 18px}
.cgrid{display:flex;flex-wrap:wrap;gap:22px;padding-top:10px}
.cwrap{position:relative;width:152px;min-height:146px;display:flex;flex-direction:column}
.cwrap.multi::before{content:"";position:absolute;inset:0;border-radius:14px;border:1px solid var(--line);background:var(--bg);transform:translate(5px,-5px);z-index:1;pointer-events:none;transition:border-color .15s}
.cwrap.multi3::after{content:"";position:absolute;inset:0;border-radius:14px;border:1px solid var(--line);background:var(--bg);transform:translate(10px,-10px);z-index:0;pointer-events:none;transition:border-color .15s}
.cwrap.multi:hover::before,.cwrap.multi.open::before{border-color:rgba(232,178,106,.6)}
.cwrap.multi3:hover::after,.cwrap.multi3.open::after{border-color:rgba(232,178,106,.32)}
.ccard{position:relative;z-index:2;width:100%;flex:1;padding:12px;border-radius:14px;background:var(--panel);border:1px solid var(--line);display:flex;flex-direction:column;justify-content:space-between;gap:6px;text-align:left;color:var(--ink);text-decoration:none;cursor:pointer;transition:border-color .15s}
.cwrap:hover .ccard,.cwrap.open .ccard{border-color:var(--hi)}
.cbadge{display:inline-block;align-self:flex-start;font-size:11px;font-weight:600;color:var(--hi);background:var(--hibg);padding:2px 7px;border-radius:6px}
.cbadge.in{color:var(--grn);background:rgba(127,191,127,.14)}
.cname{font-size:13px;font-weight:500;line-height:1.3;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}
.cmeta{font-size:11.5px;color:var(--dim)}
.cuse{position:relative;z-index:2;margin-top:6px;width:100%;padding:5px 8px;font-size:12px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--ink);cursor:pointer}
.cuse:hover{border-color:var(--hi);color:var(--hi)}
.cdrawer{margin-bottom:18px;padding:12px 14px;border-radius:12px;background:var(--panel);border:1px solid var(--hi)}
.cdrawer-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;font-size:12.5px;color:var(--dim)}
.cdrawer ul{list-style:none;margin:0;padding:0}
.cdrawer li{display:flex;align-items:center;justify-content:space-between;padding:6px 0;border-top:1px solid var(--line)}
.cdrawer li:first-child{border-top:none}
.cdrawer a.cfile{color:var(--ink);text-decoration:none;font-size:13.5px}
.cdrawer a.cfile:hover{color:var(--hi)}
.cdrawer button.small{padding:4px 10px;font-size:12px}</style>
<script>
const $=id=>document.getElementById(id);
const esc=t=>String(t??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const zone=$('zone'), msg=$('msg'), fill=$('fill');
const SHEET=/\\.(xlsx|xlsm|csv)$/i, MAX=50*1024*1024, ASK_ABOVE=5, LIMIT=100;
const HAS_SESS=""" + has_sess_js + """;
let busy=false, openCol=null;
const COLS=JSON.parse($('cols-data').textContent||'[]');
sessionStorage.removeItem('ioQueue'); sessionStorage.removeItem('ioPos');
window.addEventListener('beforeunload', e=>{ if(busy){ e.preventDefault(); e.returnValue=''; } });
async function pinDataset(ds, action){
  const r=await fetch(location.href,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,dataset:ds})});
  const j=await r.json().catch(()=>({}));
  if(!r.ok){ msg.textContent=j.error||'Could not update chat files'; return }
  msg.textContent=action==='pin' ? 'Added to this chat. Return to Claude and say "done".' : 'Removed from this chat.';
  for(const c of COLS){
    for(const f of c.files){ if((j.pinned||[]).includes(f.dataset)) f.pinned=true; else f.pinned=false; }
    c.pinned=c.files.some(f=>f.pinned);
  }
  renderCollections();
}
function renderCollections(){
  if(!COLS.length) return;
  $('cols').style.display='';
  const grid=$('cgrid'), drawer=$('cdrawer');
  grid.innerHTML=COLS.map((c,i)=>{
    const n=c.files.length, first=c.files[0];
    const ext=(first.file.split('.').pop()||'XLSX').toUpperCase().slice(0,4);
    const badge=c.pinned ? 'In this chat' : (n>1 ? `${n} files` : ext);
    const bcls=c.pinned ? 'cbadge in' : 'cbadge';
    const dt=(first.at||'').slice(5,10);
    const meta=(n>1 ? `+ ${n-1} more` : `${first.hidden} hidden`) + (dt ? ' - '+dt : '');
    const wcls='cwrap'+(n>1?' multi':'')+(n>2?' multi3':'')+(openCol===i?' open':'');
    const pinBtn=HAS_SESS ? `<button type=button class=cuse data-pin="${esc(first.dataset)}" data-act="${c.pinned?'unpin':'pin'}">${c.pinned?'Remove from chat':'Use in this chat'}</button>` : '';
    if(n===1) return `<div class="${wcls}"><a class="ccard" href="${esc(first.url)}" title="Update privacy choices for ${esc(first.file)}"><span class="${bcls}">${esc(badge)}</span><span class=cname>${esc(first.file)}</span><span class=cmeta>${esc(meta)}</span></a>${pinBtn}</div>`;
    return `<div class="${wcls}"><button type=button class="ccard" data-ci="${i}" title="View ${n} files in this collection"><span class="${bcls}">${esc(badge)}</span><span class=cname>${esc(first.file)}</span><span class=cmeta>${esc(meta)}</span></button>${pinBtn}</div>`;
  }).join('');
  grid.querySelectorAll('button[data-pin]').forEach(b=>b.onclick=()=>pinDataset(b.dataset.pin, b.dataset.act));
  grid.querySelectorAll('button[data-ci]').forEach(b=>b.onclick=()=>{
    const ci=+b.dataset.ci;
    openCol = openCol===ci ? null : ci;
    renderCollections();
  });
  if(openCol!==null && COLS[openCol]){
    const c=COLS[openCol];
    drawer.style.display='';
    drawer.innerHTML=`<div class=cdrawer-head><span>${c.files.length} files</span><button type=button class="go small" id=rev-all>Review all ${c.files.length}</button></div>`
      + '<ul>' + c.files.map(f=>`<li><a class=cfile href="${esc(f.url)}">${esc(f.file)}</a><span class=cmeta>${f.hidden} hidden</span></li>`).join('') + '</ul>';
    $('rev-all').onclick=()=>{
      const urls=c.files.map(f=>f.url);
      sessionStorage.setItem('ioQueue', JSON.stringify(urls.slice(1).map((u,idx)=>[u, idx+2, urls.length])));
      sessionStorage.setItem('ioPos', '1 of '+urls.length);
      location.href=urls[0];
    };
  } else {
    drawer.style.display='none';
  }
}
renderCollections();
function show(step, sub){ zone.style.display='none'; $('pick').style.display='none'; $('cols').style.display='none'; $('work').style.display='';
  $('step').textContent=step; $('sub').textContent=sub||''; }
function reset(text){ busy=false; $('work').style.display='none'; zone.style.display=''; $('pick').style.display='';
  if(COLS.length) $('cols').style.display='';
  msg.textContent=text||''; }
async function dropped(dt){  // files, and the files inside dropped folders
  const entries=[...(dt.items||[])].map(i=>i.webkitGetAsEntry&&i.webkitGetAsEntry()).filter(Boolean);
  if(!entries.length) return [...dt.files];
  const out=[];
  async function walk(e){
    if(e.isFile){ out.push(await new Promise((ok,no)=>e.file(ok,no))); return }
    const r=e.createReader(); let batch;
    do{ batch=await new Promise((ok,no)=>r.readEntries(ok,no)); for(const c of batch) await walk(c) }while(batch.length);
  }
  for(const e of entries) await walk(e);
  return out;
}
async function start(all){
  if(busy) return;
  all=[...all];
  const old=all.filter(f=>/\\.xls$/i.test(f.name));
  const files=all.filter(f=>SHEET.test(f.name)&&!f.name.startsWith('~$'));  // ~$ = Excel's lock files
  const skipped=all.length-files.length-old.length;
  if(!files.length){ reset(old.length ? 'Old Excel files (.xls) can\\'t be read yet. Open them in Excel and save as .xlsx.'
                                      : 'No Excel or CSV files there. IO adds spreadsheets only.'); return }
  if(files.length>LIMIT){ reset('That is '+files.length+' spreadsheets. Add at most '+LIMIT+' at a time.'); return }
  if(files.length>ASK_ABOVE && !confirm('Add '+files.length+' spreadsheets?'+(skipped+old.length?' '+(skipped+old.length)+' other files will be skipped.':'')
                                        +'\\nYou review each one before Claude sees it.')){ reset(); return }
  busy=true; msg.textContent='';
  const batch='col-'+Math.random().toString(36).slice(2,10)+Date.now().toString(36).slice(-4);
  const results=[];
  for(let i=0;i<files.length;i++){
    const f=files[i], of=files.length>1 ? ' ('+(i+1)+' of '+files.length+')' : '';
    try{ const [next, shared]=await upload(f, of, batch);
         if(shared&&files.length>1){ results.push({name:f.name, shared:true}); continue }  // reviewed before: nothing to do
         await check(f, next, of); results.push({name:f.name, next}) }
    catch(e){ results.push({name:f.name, error:e.message}) }
  }
  busy=false;
  const ready=[...new Set(results.filter(r=>r.next).map(r=>r.next))];
  if(results.length===1&&!skipped&&!old.length){ if(ready.length) location.href=ready[0]; else reset(results[0].error); return }
  summary(results, ready, skipped, old.length);
}
function upload(file, of, batch){
  return new Promise((ok, no)=>{
    if(file.size>MAX) return no(new Error('larger than 50 MB'));
    fill.className=''; fill.style.width='0';
    show('Uploading '+file.name+of+'...', '');
    const x=new XMLHttpRequest();
    x.open('POST', location.href);
    x.setRequestHeader('X-IO-Filename', encodeURIComponent(file.name));
    if(batch) x.setRequestHeader('X-IO-Collection', batch);
    x.upload.onprogress=e=>{ if(e.lengthComputable){ const p=Math.round(100*e.loaded/e.total);
      fill.style.width=p+'%'; $('step').textContent='Uploading '+file.name+of+': '+p+'%'; } };
    x.onerror=()=>no(new Error('upload failed; check your connection'));
    x.onload=()=>{ let j={}; try{ j=JSON.parse(x.responseText) }catch(e){}
      if(x.status===200&&j.next) ok([j.next, j.approved]); else no(new Error(j.error||'upload failed')); };
    x.send(file);
  });
}
async function check(file, next, of){
  fill.style.width=''; fill.className='wait';
  const t0=Date.now();
  const tick=()=>show('Checking '+file.name+of+'... '+Math.round((Date.now()-t0)/1000)+'s', '');
  tick(); const timer=setInterval(tick, 1000);
  try{ const r=await fetch(next); if(!r.ok) throw 0 }
  catch(e){ throw new Error('check failed; try again') }
  finally{ clearInterval(timer) }
}
function summary(results, ready, skipped, old){
  $('work').style.display='none'; $('list').style.display='';
  const ul=$('items');
  for(const r of results){ const li=document.createElement('li'); li.textContent=r.name+(r.error ? ': '+r.error : r.shared ? ': already shared' : '');
    if(r.error) li.className='bad'; ul.appendChild(li) }
  const notes=[];
  if(skipped) notes.push(skipped+' other file'+(skipped>1?'s':'')+' skipped');
  if(old) notes.push(old+' old .xls file'+(old>1?'s':'')+' skipped: save as .xlsx');
  msg.textContent=notes.join('. ');
  const b=$('review');
  if(!ready.length){ b.style.display='none'; return }
  b.textContent='Review '+ready.length+' file'+(ready.length>1?'s':'');
  b.onclick=()=>{ sessionStorage.setItem('ioQueue', JSON.stringify(ready.slice(1).map((u,i)=>[u, i+2, ready.length])));
                  sessionStorage.setItem('ioPos', '1 of '+ready.length); location.href=ready[0]; };
}
$('f').onchange=e=>start(e.target.files);
$('d').onchange=e=>start(e.target.files);
$('folder').onclick=e=>{ e.preventDefault(); $('d').click() };
zone.ondragover=e=>{e.preventDefault();zone.classList.add('over')};
zone.ondragleave=()=>zone.classList.remove('over');
zone.ondrop=async e=>{ e.preventDefault(); zone.classList.remove('over'); start(await dropped(e.dataTransfer)) };
</script>"""
    return PAGE.format(title='Add files', body=body)


# After a review: open the next file the person added in the same go, if any (kept in this tab only).
NEXT_JS = """<script>try{const q=JSON.parse(sessionStorage.getItem('ioQueue')||'[]');
if(q.length){const [u,i,n]=q.shift(); sessionStorage.setItem('ioQueue',JSON.stringify(q)); sessionStorage.setItem('ioPos',i+' of '+n);
document.querySelector('p.dim').textContent='Opening file '+i+' of '+n+'...'; setTimeout(()=>location.replace(u),800)}
else if(sessionStorage.getItem('ioPos')){sessionStorage.removeItem('ioPos');
document.querySelector('p.dim').textContent='All done. Return to Claude.'}}catch(e){}</script>"""


def done_page(text, sub='Return to Claude.', queue=False, back_url=None, embed=False):
    if embed:
        embed_js = ("<script>try{if(window.parent!==window){"
                    "window.parent.postMessage({type:'io-review-done'},location.origin);}}catch(e){}</script>")
        return PAGE.format(title='IO', body=f"<div class='card ok'><h1>{html.escape(text)}</h1>"
                                             f"<p class=dim>Returning to chat...</p></div>" + embed_js)
    back = f'<p style="margin-top:20px"><a class="btn go" href="{html.escape(back_url)}">&lt;- Back to files</a></p>' if back_url else ''
    return PAGE.format(title='IO', body=f"<div class='card ok'><h1>{html.escape(text)}</h1>"
                                         f"<p class=dim>{html.escape(sub)}</p>"
                                         f"{back}</div>"
                                         + (NEXT_JS if queue else ''))


def handle_public(gw, h, path):
    """Pages opened in a browser, guarded by the secret in the link: consent, minis, exports. Returns True if handled."""
    parts = path.strip('/').split('/')
    qs = parse_qs(h.path.split('?', 1)[1]) if '?' in h.path else {}
    t = (qs.get('t') or [''])[0]
    try:
        if parts[0] == 'consent' and len(parts) == 3:  # /consent/<user>/<dataset>?t=...
            ws = gw.workspace(parts[1])
            meta = ws.meta(parts[2])
            if not secrets.compare_digest(t, meta['token']):
                return send_html(h, 403, done_page('This link is not valid.'))
            editing = (qs.get('edit') or [''])[0] == '1'
            embed = (qs.get('embed') or [''])[0] == '1'
            sid = (qs.get('s') or [''])[0] or None
            if sid and not ws.valid_session_id(sid):
                sid = None
            s_qs = f'&s={quote(sid)}' if sid else ''
            drop_url = f"{gw.base_path}/drop/{parts[1]}?t={ws.drop_token()}{s_qs}"
            if h.command == 'POST':
                n = int(h.headers.get('Content-Length', '0') or 0)
                if n > 1_000_000:
                    return send_json(h, 413, {'error': 'Too large'})
                raw = h.rfile.read(n).decode()
                if h.headers.get('Content-Type', '').startswith('application/json'):  # Preview: nothing is saved
                    body = json.loads(raw or '{}')
                    cols = {r['column'] for rows in ws.suggestions(parts[2]).values() for r in rows}
                    hide = [c for c in body.get('hide', []) if c in cols]
                    gmodes = {c: m for c, m in (body.get('geo_modes') or {}).items()
                              if c in cols and m in ('donut', 'synthetic')}
                    return send_json(h, 200, {'sheets': ws.preview(parts[2], hide, geo_modes=gmodes)})
                form = parse_qs(raw)
                if (form.get('action') or [''])[0] != 'approve':
                    return send_html(h, 200, done_page('Nothing changed.' if editing else 'Nothing shared.',
                                                       queue=True, back_url=drop_url, embed=embed))
                hide = set(form.get('hide', []))
                cols = {r['column']: (r['column'] in hide) for rows in ws.suggestions(parts[2]).values() for r in rows}
                gmodes = {}
                for item in form.get('geo_mode', []):
                    if '=' in item:
                        c, m = item.rsplit('=', 1)
                        if c in cols and m in ('donut', 'synthetic'):
                            gmodes[c] = m
                ws.approve(parts[2], cols, geo_modes=gmodes, split=form.get('split', []))
                ws.pin_dataset(parts[2], sid=sid)
                if editing:
                    return send_html(h, 200, done_page('Choices updated.', sub='Return to Claude.',
                                                       queue=True, back_url=drop_url, embed=embed))
                return send_html(h, 200, done_page('Shared with codes.', sub='Return to Claude and say "done".',
                                                   queue=True, back_url=drop_url, embed=embed))
            if ws.approved(parts[2]) and not editing:
                ws.pin_dataset(parts[2], sid=sid)
                return send_html(h, 200, done_page('Already approved.', sub='Added to this chat. Return to Claude and say "done".',
                                                   queue=True, back_url=drop_url, embed=embed))
            return send_html(h, 200, consent_page(ws, parts[2], t, ws.suggestions(parts[2]),
                                                  editing=editing, drop_url=drop_url, embed=embed))
        if parts[0] == 'drop' and len(parts) == 2:  # /drop/<user>?t=...: the person adds a file in their browser
            ws = gw.workspace(parts[1])
            if not secrets.compare_digest(t, ws.drop_token()):
                return send_html(h, 403, done_page('This link is not valid.'))
            sid = (qs.get('s') or [''])[0] or None
            if sid and not ws.valid_session_id(sid):
                sid = None
            eff_sid = sid or ws.active_session()
            s_qs = f'&s={quote(sid)}' if sid else ''
            if h.command == 'POST':
                if not h.headers.get('X-IO-Filename') and h.headers.get('Content-Type', '').startswith('application/json'):
                    n = int(h.headers.get('Content-Length', '0') or 0)
                    if n > 100_000:
                        return send_json(h, 413, {'error': 'Too large'})
                    body = json.loads((h.rfile.read(n) if n else b'{}').decode())
                    act = body.get('action')
                    ds = str(body.get('dataset') or '')
                    if act == 'pin':
                        if not ws.approved(ds):
                            return send_json(h, 400, {'error': 'Dataset is not approved yet'})
                        pinned = ws.pin_dataset(ds, sid=eff_sid) or []
                        return send_json(h, 200, {'ok': True, 'pinned': pinned})
                    if act == 'unpin':
                        pinned = ws.unpin_dataset(ds, sid=eff_sid) or []
                        return send_json(h, 200, {'ok': True, 'pinned': pinned})
                    if act == 'archive':
                        ws.archive_dataset(ds, True)
                        return send_json(h, 200, {'ok': True})
                    return send_json(h, 400, {'error': 'Unknown action'})
                n = int(h.headers.get('Content-Length', '0') or 0)
                if not 0 < n <= 50 * 1024 * 1024:
                    return send_json(h, 413, {'error': 'The file is empty or larger than 50 MB.'})
                name = unquote(h.headers.get('X-IO-Filename', 'file.xlsx'))
                if re.search(r'\.xls$', name, re.I):
                    return send_json(h, 415, {'error': "old Excel files (.xls) can't be read yet; save it as .xlsx"})
                if not re.search(r'\.(xlsx|xlsm|csv)$', name, re.I):
                    return send_json(h, 415, {'error': 'not an Excel or CSV file'})
                col_id = h.headers.get('X-IO-Collection') or None
                ds = ws.add(name, h.rfile.read(n), collection=col_id)
                if not ws.readable(ds):
                    return send_json(h, 422, {'error': "IO couldn't read it as a table"})
                approved = ws.approved(ds)
                if approved:
                    ws.pin_dataset(ds, sid=eff_sid)
                return send_json(h, 200, {'next': f"{gw.base_path}/consent/{parts[1]}/{ds}?t={ws.meta(ds)['token']}{s_qs}",
                                          'dataset': ds, 'approved': approved})
            return send_html(h, 200, drop_page(ws.collections(parts[1], gw.base_path, sid=eff_sid),
                                               has_session=bool(eff_sid)))
        if parts[0] == 'm' and len(parts) >= 3:  # /m/<user>/<slug>/[data/<dataset>.json]?t=...
            ws = gw.workspace(parts[1])
            cookie = re.search(r'(?:^|;\s*)io_mini=([\w-]+)', h.headers.get('Cookie', ''))
            t = t or (cookie.group(1) if cookie else '')
            meta, v, page = ws.mini(parts[2], t)
            if len(parts) == 5 and parts[3] == 'data':  # data source substitution: real rows for approved datasets
                ds = parts[4].removesuffix('.json')
                if ds not in v['datasets']:
                    return send_json(h, 403, {'error': 'not part of this mini'})
                out = {}
                for sheet in ws._split(ds, ws.sheets(ds)):
                    out[table_name(sheet)] = ws.query(ds, f'SELECT * FROM "{table_name(sheet)}"', mask=False, limit=FULL_ROWS)
                return send_json(h, 200, out)
            if len(parts) == 4 and parts[3] == 'manifest.webmanifest':  # installable as an app (PWA)
                return send_json(h, 200, {'name': meta['title'], 'short_name': meta['title'][:12],
                                          'start_url': f'./?t={t}', 'scope': './', 'display': 'standalone',
                                          'background_color': '#ffffff', 'theme_color': '#1d6b4f',
                                          'icons': [{'src': 'icon.svg', 'sizes': 'any', 'type': 'image/svg+xml'}]},
                                 ctype='application/manifest+json')
            if len(parts) == 4 and parts[3] == 'icon.svg':
                letter = html.escape((meta['title'][:1] or 'M').upper())
                svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 96 96'><rect width='96' height='96' rx='20' "
                       f"fill='#1d6b4f'/><text x='48' y='64' font-size='52' text-anchor='middle' fill='#fff' "
                       f"font-family='sans-serif'>{letter}</text></svg>")
                return send_bytes(h, 200, svg.encode(), 'image/svg+xml')
            if len(parts) == 4 and parts[3] == 'sw.js':  # network only: real data is never cached on the device
                return send_bytes(h, 200, b"self.addEventListener('fetch', e => e.respondWith(fetch(e.request)));",
                                  'text/javascript')
            page = ws.restore(page)
            head = ('<link rel="manifest" href="manifest.webmanifest"><meta name="theme-color" content="#1d6b4f">'
                    '<script>if("serviceWorker" in navigator)navigator.serviceWorker.register("sw.js")</script>')
            page = page.replace('</head>', head + '</head>', 1) if '</head>' in page else head + page
            # The link's secret, kept for this mini's own data calls only (path-scoped, not readable by scripts).
            return send_html(h, 200, page, csp=True,
                             cookie=f'io_mini={t}; Path={gw.base_path}/m/{parts[1]}/{parts[2]}/; HttpOnly; SameSite=Strict'
                                    + ('; Secure' if gw.public_url.startswith('https://') else ''))
        if parts[0] == 'x' and len(parts) == 4:  # /x/<user>/<token>/<name>
            ws = gw.workspace(parts[1])
            parts[3] = unquote(parts[3])
            f = ws.root / 'exports' / parts[2] / parts[3]
            if (not re.fullmatch(r'[\w-]{20,}', parts[2]) or not f.is_file()
                    or f.resolve().parent != (ws.root / 'exports' / parts[2]).resolve()):
                return send_html(h, 404, done_page('Not found.'))
            data = f.read_bytes()
            h.send_response(200)
            h.send_header('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            h.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{quote(parts[3])}")
            h.send_header('Content-Length', str(len(data)))
            # Real data: never kept by a shared cache (Cloudflare caches .xlsx by default and served a renamed
            # export from its edge, 2026-12-01).
            h.send_header('Cache-Control', 'no-store, private')
            h.send_header('Referrer-Policy', 'no-referrer')
            h.end_headers()
            h.wfile.write(data)
            return True
    except (KeyError, FileNotFoundError, PermissionError, ValueError):
        if h.headers.get('Content-Type', '').startswith('application/json'):
            return send_json(h, 404, {'error': 'Not found'})
        return send_html(h, 404, done_page('Not found.'))
    return False


# A published mini may talk only to IO itself: no outside scripts, images, fonts or requests, so restored values
# can't be sent anywhere else from the page.
CSP = ("default-src 'none'; script-src 'unsafe-inline' 'self'; style-src 'unsafe-inline' 'self'; img-src 'self' data:; "
       "connect-src 'self'; font-src 'self' data:; manifest-src 'self'; worker-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")


def send_html(h, status, page, csp=False, cookie=None):
    data = page.encode()
    h.send_response(status)
    if cookie:
        h.send_header('Set-Cookie', cookie)
    h.send_header('Content-Type', 'text/html; charset=utf-8')
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store')
    h.send_header('Referrer-Policy', 'no-referrer')
    if csp:
        h.send_header('Content-Security-Policy', CSP)
    h.end_headers()
    h.wfile.write(data)
    return True


def send_bytes(h, status, data, ctype):
    h.send_response(status)
    h.send_header('Content-Type', ctype)
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store')
    h.end_headers()
    h.wfile.write(data)
    return True


def send_json(h, status, obj, ctype='application/json'):
    data = json.dumps(obj, ensure_ascii=False).encode()
    h.send_response(status)
    h.send_header('Content-Type', ctype)
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store')
    h.end_headers()
    h.wfile.write(data)
    return True


def handle_api(gw, h, user, path, base_url):
    """/io/* calls from the person's local MCP, authenticated with their IO key by the gateway."""
    n = int(h.headers.get('Content-Length', '0') or 0)
    raw = h.rfile.read(n) if n else b''
    parts = path.strip('/').split('/')[1:]
    qs = parse_qs(h.path.split('?', 1)[1]) if '?' in h.path else {}
    tables = [t for v in qs.get('tables', []) for t in v.split(',') if t.strip()] or None
    code, obj = api(gw, user, h.command, parts, raw, base_url,
                    filename=h.headers.get('X-IO-Filename', 'file.xlsx'), tables=tables)
    return send_json(h, code, obj)


def api(gw, user, method, parts, raw, base_url, filename='file.xlsx', tables=None, session_id=None, mask=True):
    """The IO calls behind both MCPs (local and hosted). Returns (status, object). Keys starting with _ hold real
    secret links and are for the person's computer only."""
    ws = gw.workspace(user)
    resolved_ds = None
    try:
        if parts == ['datasets'] and method == 'POST':
            return 200, status(ws, ws.add(filename, raw), user, base_url, mask=mask)
        if parts == ['datasets'] and method == 'GET':
            pinned = ws.pinned_datasets(session_id)
            ds_ids = [ds for ds in ws.datasets() if pinned is None or ds in pinned]
            out = {'datasets': [{k: v for k, v in status(ws, ds, user, base_url, include_schema=False, mask=mask).items()
                                 if k in ('dataset', 'file', 'approved', 'review_link', '_url')}
                                for ds in ds_ids]}
            if not ds_ids:
                eff_sid = session_id if ws.valid_session_id(session_id) else ws.active_session()
                s_qs = f'&s={quote(eff_sid)}' if eff_sid else ''
                drop_url = f'{base_url}/drop/{user}?t={ws.drop_token()}{s_qs}'
                out['upload_link'] = ws.link_code(drop_url)
                out['_url'] = drop_url
                out['note'] = ('No files are attached to this chat yet. Give the person upload_link exactly as '
                               'written (they see the real link) and ask them to say "done" once shared.')
            return 200, out
        if len(parts) == 2 and parts[0] == 'datasets' and method == 'GET':
            resolved_ds = ws.resolve_pinned_dataset(parts[1], session_id)
            return 200, status(ws, resolved_ds, user, base_url, include_schema=True, tables=tables, mask=mask)
        body = json.loads(raw or b'{}')
        if len(parts) == 3 and parts[0] == 'datasets' and parts[2] == 'query':
            resolved_ds = ws.resolve_pinned_dataset(parts[1], session_id)
            if not ws.approved(resolved_ds):
                return 403, status(ws, resolved_ds, user, base_url, include_schema=False, mask=mask)
            return 200, ws.query(resolved_ds, str(body.get('sql', '')), mask=mask)
        if parts == ['minis']:
            mini_ds = [ws.resolve_pinned_dataset(str(d), session_id) for d in (body.get('datasets') or [])]
            slug, v, token = ws.publish(str(body.get('title', 'Mini')), str(body.get('html', '')), mini_ds)
            url = f'{base_url}/m/{user}/{slug}/?t={token}'
            return 200, {'link': ws.link_code(url), '_url': url, 'version': v,
                         'note': 'Give the person the link code exactly as written; they see the real '
                                 'link. Same title next time means a new version at the same link.'}
        if parts == ['exports']:
            resolved_ds = ws.resolve_pinned_dataset(str(body.get('dataset', '')), session_id)
            if not ws.approved(resolved_ds):
                return 403, status(ws, resolved_ds, user, base_url, include_schema=False)
            token, name, nrows = ws.export(resolved_ds, str(body.get('sql', '')), str(body.get('title', 'Export')))
            url = f'{base_url}/x/{user}/{token}/{quote(name)}'
            return 200, {'link': ws.link_code(url), '_url': url, 'rows': nrows,
                         'note': 'Give the person the link code exactly as written; they see the real link.'}
        if parts == ['drop']:
            eff_sid = session_id if ws.valid_session_id(session_id) else ws.active_session()
            s_qs = f'&s={quote(eff_sid)}' if eff_sid else ''
            url = f'{base_url}/drop/{user}?t={ws.drop_token()}{s_qs}'
            return 200, {'link': ws.link_code(url), '_url': url}
    except PermissionError as e:
        return 403, {'error': str(e)}
    except KeyError:
        return 404, {'error': 'Unknown dataset'}
    except Exception as e:  # SQL errors are shown to the model with helpful schema hints (never masked metadata)
        raw_msg = str(e).split('\n')[0][:300]
        ename = type(e).__name__
        try:
            msg = ws.mask_value(raw_msg, ws._cached('vault', None, ws.vault)) if mask else raw_msg
        except Exception:
            msg = 'Query failed'
        hint = ''
        if len(parts) == 3 and parts[0] == 'datasets' and parts[2] == 'query':
            try:
                err_ds = resolved_ds or parts[1]
                frames, _, _ = ws._cached('frames', err_ds, lambda: ws.model_frames(err_ds))
                tmap = {table_name(s): [str(c) for c in f.columns] for s, f in frames.items()}
                if ename == 'CatalogException' or 'does not exist' in raw_msg.lower():
                    tok = TOKEN_RE.search(raw_msg)
                    if tok:
                        hint += f' Note: {tok.group()} is a privacy code, not a table name.'
                    hint += ' Available tables: ' + ', '.join(sorted(tmap)) + '.'
                elif ename == 'BinderException' or 'not found in FROM clause' in raw_msg:
                    sql_text = ''
                    try:
                        sql_text = str(json.loads(raw or b'{}').get('sql', '')).lower()
                    except ValueError:
                        pass
                    matched = [t for t in sorted(tmap) if re.search(rf'\b{re.escape(t)}\b', sql_text)]
                    if matched:
                        parts_h = [f'{t} ({", ".join(tmap[t][:35])})' for t in matched[:3]]
                        hint += ' Available columns: ' + '; '.join(parts_h) + '.'
            except Exception:
                pass
        return 400, {'error': ename + ': ' + msg + hint}
    return 404, {'error': 'Unknown call'}


def status(ws, ds, user, base_url, include_schema=True, tables=None, mask=True):
    meta = ws.meta(ds)
    if ws.approved(ds):
        if not include_schema:
            return {'dataset': ds, 'file': meta['file'], 'approved': True}
        return {'dataset': ds, 'file': meta['file'], 'approved': True, **ws.describe(ds, tables=tables, mask=mask)}
    url = f"{base_url}/consent/{user}/{ds}?t={meta['token']}"
    return {'dataset': ds, 'file': meta['file'], 'approved': False, 'review_link': ws.link_code(url), '_url': url}
