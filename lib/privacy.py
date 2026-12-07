"""Per-file privacy (engine and local review page).

What leaves: the configured HTTP scanner receives column sample windows and only
unmatched question text. Claude receives masked questions, form ids/labels,
masked filter choices and earlier masked question/spec pairs. No rows, answers,
SQL, workbook paths or vault are included in planner prompts. A final local
leak check refuses prompts containing known private values.
What never leaves: the vault and original workbook. Real samples on /privacy are
served only by the authenticated loopback formserver. Scanner failure is reported
as 'regex only'; names/places unknown to the vault may then be missed. Review=ask
is a setting for callers to enforce before invoking plan; plan itself sends.
"""
import builtins
import difflib
from contextlib import contextmanager
import functools
import inspect
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import weakref
import urllib.request

from . import filekit as fk
from .privacy_engine.columns import classify_columns
from .privacy_engine.detect import regex_engine
from .privacy_engine.pseudonymize import PseudonymMap, TOKEN_RE, normalise, pseudonymise_frame, redact_text

_LOCK = threading.RLock()
_HELD = threading.local()


@contextmanager
def session_lock(data_dir):
    """Serialize vault read/modify/write across the proxy and the form server."""
    import fcntl
    root = Path(data_dir).resolve()
    with _LOCK:
        held = getattr(_HELD, 'roots', frozenset())
        if root in held:
            yield
            return
        folder = root / '.idli'
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(folder / 'privacy.lock', os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _HELD.roots = held | {root}
            try:
                yield
            finally:
                _HELD.roots = held


def locked(fn):
    directory = next(iter(inspect.signature(fn).parameters), None) == 'data_dir'
    @functools.wraps(fn)
    def call(*args, **kwargs):
        guard = session_lock(args[0] if args else kwargs['data_dir']) if directory else _LOCK
        with guard:
            return fn(*args, **kwargs)
    return call


def _key(data_dir, file):
    root = Path(data_dir).resolve()
    path = (root / file).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError('File must be inside the data directory')
    return path.relative_to(root).as_posix()


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@locked
def get(data_dir, file):
    key = _key(data_dir, file)
    path = Path(data_dir) / 'privacy.json'
    saved = json.loads(path.read_text()) if path.exists() else {}
    return {'mode': None, 'review': 'ask', 'columns': {}, **saved.get(key, {})}


@locked
def set(data_dir, file, **changes):
    if changes.keys() - {'mode', 'review', 'columns', 'tiers'}:
        raise ValueError('Unknown privacy setting')
    settings = {**get(data_dir, file), **changes}
    if 'tiers' in settings and (not isinstance(settings['tiers'], dict) or any(
            not isinstance(k, str) or v not in ('direct_id', 'quasi_id', 'sensitive_measure')
            for k, v in settings['tiers'].items())):
        raise ValueError('Tiers must map names to direct_id, quasi_id or sensitive_measure')
    if settings['mode'] not in (None, 'fake', 'mask') or settings['review'] not in ('ask', 'auto'):
        raise ValueError('Invalid mode or review')
    if not isinstance(settings['columns'], dict) or any(
            not isinstance(k, str) or type(v) is not bool for k, v in settings['columns'].items()):
        raise ValueError('Columns must map names to booleans')
    path = Path(data_dir) / 'privacy.json'
    saved = json.loads(path.read_text()) if path.exists() else {}
    saved[_key(data_dir, file)] = settings
    _write(path, saved)
    return settings


def _vault(data_dir, file):
    _key(data_dir, file)  # retain the per-file path validation
    return _session_map(data_dir)


def _session_map(data_dir):
    """One code namespace for the directory, including existing per-file vaults.

    Conflicting legacy codes cannot be safely reinterpreted: refuse migration rather
    than silently restore a tool call to a different person's value.
    """
    path = Path(data_dir) / 'vault' / 'session.json'
    vault = PseudonymMap(path)
    if not path.exists():
        for old in sorted(path.parent.glob('*.json')):
            legacy = PseudonymMap(old)
            for code, real in legacy.display.items():
                key = normalise(real)
                if ((code in vault.display and normalise(vault.display[code]) != key)
                        or (key in vault.forward and vault.forward[key] != code)):
                    raise ValueError('Conflicting legacy vaults; use a new data directory')
                vault.display[code], vault.forward[key] = real, code
            for prefix, count in legacy.counters.items():
                vault.counters[prefix] = max(vault.counters.get(prefix, 0), count)
    return vault


@locked
def session_vault(data_dir):
    """Seed every selected cell in every mask-mode file into the shared vault."""
    vault = _session_map(data_dir)
    path = Path(data_dir) / 'privacy.json'
    settings = json.loads(path.read_text()) if path.exists() else {}
    for file, options in sorted(settings.items()):
        if options.get('mode') != 'mask':
            continue
        key = _key(data_dir, file)
        sheets, _ = fk.raw_sheets(str(Path(data_dir) / key))
        for frame in sheets.values():
            _code_frame(frame, options.get('columns', {}), vault)
    _save(vault)
    return vault


def _table_slug(sheet):
    """Canonical SQL table name for a sheet (matches lockstock ioservice.table_name)."""
    name = re.sub(r'[^a-z0-9]+', '_', str(sheet).lower()).strip('_') or 'sheet'
    return name if not name[0].isdigit() else 't_' + name


def _is_hard_identifier(value):
    """True when a value matches a hard structured/checksummed PII validator (email, phone, Aadhaar, PAN, etc.)."""
    return bool(regex_engine(str(value)))


def _is_meta_sheet(sheet_name):
    """Hidden/lookup/metadata sheets (e.g. _lists, _about) hold dropdown vocabularies, not person records."""
    return str(sheet_name).strip().startswith('_')


_MEASURE_HEADING = re.compile(
    r'\b(income|amount|salary|salaries|revenue|expense|expenses|price|cost|balance|debt|debts|'
    r'savings|loan|grant|budget|fee|fees|wage|wages|turnover|spend|spending|payout|transfer)\b', re.I
)
_GEO_HEADING = re.compile(r'(^|[_\s\-])(lat|latitude|lon|lng|long|longitude|gps|coord|coordinates?)($|[_\s\-])', re.I)
# 'account' in an ID heading is a bank account, not an accounting line: 'Account head', 'Head of account' or
# 'Account code' hold budget lines ('Field staff', 'Shared office'), and hiding them as IDs cost the model a line in a
# reconciliation (idli-bench through IO, 2026-12-05). Use ACCOUNT_WORD wherever a heading rule means a bank account.
ACCOUNT_WORD = (r'(?<!head of )(?<!head_of_)(?<!head-of-)account'
                r'(?![\s_-]*(?:head|group|code|type|categor\w*|class|ledger|book|section)s?\b)')
_DIRECT_ID_HEADING = re.compile(
    r'\b(id|ids|phone|mobile|contact|email|aadha?r|pan|' + ACCOUNT_WORD + r'|acct|ifsc|upi|pin|pincode|ration\s*(card|no|num|number|id)|voter|passport|ssn|vehicle)\b|_id\b',
    re.I,
)
_NUM_TEXT_RE = re.compile(r'^(?:(?:Rs\.?|INR|USD|EUR|GBP|[$₹€£])\s*)?[+-]?\d[\d,]*(?:\.\d+)?\s*%?$', re.I)


_DIRECT_MODEL_CLASSES = {
    'person_name', 'address', 'email', 'phone', 'aadhaar', 'pan',
    'bank_account', 'ifsc', 'upi_id', 'ration_card', 'voter_id',
    'vehicle_number', 'ssn', 'passport',
}
_QUASI_MODEL_CLASSES = {'village', 'dob', 'gps', 'caste_category', 'age', 'org', 'place'}


def column_tier(column, series=None, is_meta_sheet=False, detected_class=None):
    """NIST SP 800-188 / ISO 20889 three-class column model:
      - 'direct_id': directly identifies a person (name, phone, email, address, government/account IDs)
      - 'sensitive_measure': numeric/currency measure (income, salary, amount, balance) -> synthetic when hidden
      - 'quasi_id': contextual/indirect attribute (village, district, org, DOB, lat/long, category, lookup list)

    Uses the GLiNER/validator detected_class from classify_columns() first when available, then falls back
    to heading and cell-shape heuristics when called without a scanner result.
    """
    c_str = str(column)
    if is_meta_sheet:
        return 'quasi_id'
    if detected_class in _DIRECT_MODEL_CLASSES:
        return 'direct_id'
    if detected_class in _QUASI_MODEL_CLASSES:
        return 'quasi_id'
    cls = _class(c_str)
    # A column of plain numbers under a people word ('Farmers trained', 'Beneficiaries reached') is a count, not a
    # person: it was hidden as codes and the model could not rank villages (real Desktop run, 2026-12-04). Phone
    # and ID headings still make numbers a direct identifier.
    counts = False
    if series is not None and cls in ('person_name', 'address') and not _DIRECT_ID_HEADING.search(c_str):
        vals = [str(v).strip() for v in series.head(200) if str(v).strip() not in ('', 'nan', 'None')]
        counts = bool(vals) and sum(bool(_NUM_TEXT_RE.match(v)) for v in vals) >= 0.9 * len(vals)
    if not counts and (cls in ('person_name', 'phone', 'email', 'address') or _DIRECT_ID_HEADING.search(c_str)):
        return 'direct_id'
    if _GEO_HEADING.search(c_str):
        return 'quasi_id'
    if series is not None:
        vals = [str(v).strip() for v in series.head(200) if str(v).strip() not in ('', 'nan', 'None')]
        if vals:
            if _looks_like_names(series, latin=detected_class is None):
                return 'direct_id'
            # Check for hard direct identifiers in cells (email, phone, Aadhaar, PAN, etc.)
            hard_hits = sum(1 for v in vals[:50] if any(lab not in ('dob', 'gps') for _, _, lab, _ in regex_engine(v)))
            if hard_hits >= 0.5 * min(len(vals), 50):
                return 'direct_id'
            # Precise coordinates (4+ decimals in [-180, 180]) are quasi-identifiers, not measures
            num_like = sum(bool(_NUM_TEXT_RE.match(v)) for v in vals)
            if num_like >= 0.9 * len(vals):
                decimals = sum(bool(re.search(r'\.\d{4,}$', v)) for v in vals)
                if decimals >= 0.8 * len(vals):
                    return 'quasi_id'
                return 'sensitive_measure'
    if _MEASURE_HEADING.search(c_str):
        return 'sensitive_measure'
    return 'quasi_id'


def get_scope(data_dir):
    """Return the active set of scoped file keys from active_scope.json, or None when unscoped."""
    p = Path(data_dir) / 'active_scope.json'
    if not p.exists():
        return None
    try:
        files = json.loads(p.read_text()).get('files')
        if isinstance(files, list):
            return builtins.set(str(f) for f in files if f)
    except (OSError, ValueError, AttributeError):
        pass
    return None


@locked
def set_scope(data_dir, files):
    """Set the active vault scope to the given list of file keys (relative to data_dir)."""
    p = Path(data_dir) / 'active_scope.json'
    clean = sorted({_key(data_dir, f) for f in files if f})
    _write(p, {'files': clean})
    return clean


def schema_terms(data_dir, scope_files=None):
    """Normalised sheet names, SQL table slugs and column headings across mask-mode files in scope.
    These belong to the catalog/schema plane (explicitly visible to the model), never the data plane."""
    path = Path(data_dir) / 'privacy.json'
    settings = json.loads(path.read_text()) if path.exists() else {}
    scope = scope_files if scope_files is not None else get_scope(data_dir)
    terms = builtins.set()
    for file, options in settings.items():
        if options.get('mode') != 'mask':
            continue
        fkey = _key(data_dir, file)
        if scope is not None and fkey not in scope:
            continue
        # The file's own name reaches the model in io_files; typed in a question it is an identifier, not data.
        for s in (Path(fkey).name, Path(fkey).stem):
            if normalise(s):
                terms.add(normalise(s))
        try:
            sheets, _ = fk.raw_sheets(str(Path(data_dir) / fkey))
        except (OSError, ValueError):
            continue
        for sname, frame in sheets.items():
            for s in (str(sname), _table_slug(sname)):
                ns = normalise(s)
                if ns:
                    terms.add(ns)
            for col in frame.columns:
                c = str(col).strip()
                if not re.fullmatch(r'column_\d+|unnamed(: ?\d+)?|\d+', c.casefold()):
                    nc = normalise(c)
                    if nc:
                        terms.add(nc)
    return terms


def shown_values(data_dir, scope_files=None):
    """Normalised text cells of the columns the person chose to show, in files in scope. The model gets them as they
    are, so a name/place detector must not code them in a message: 'Monsoon', 'Thane' and site names typed in chat
    went out as codes while io_read showed them plain, and queries stopped matching (bench, 2026-12-03)."""
    path = Path(data_dir) / 'privacy.json'
    settings = json.loads(path.read_text()) if path.exists() else {}
    scope = scope_files if scope_files is not None else get_scope(data_dir)
    out = builtins.set()
    for file, options in settings.items():
        if options.get('mode') != 'mask':
            continue
        fkey = _key(data_dir, file)
        if scope is not None and fkey not in scope:
            continue
        try:
            sheets, _ = fk.raw_sheets(str(Path(data_dir) / fkey))
        except (OSError, ValueError):
            continue
        cols_cfg = options.get('columns', {})
        for sname, frame in sheets.items():
            # Lookup sheets (_lists) count too: a column there that the person did not hide is shown to the model
            # like any other ('Jan Dhan' from _lists was asked about as a person's name; bench chat, 2026-12-04).
            for column in frame.columns:
                if cols_cfg.get(str(column)):
                    continue
                for v in frame[column].astype(str).unique():
                    v = v.strip()
                    if 3 <= len(v) <= 200 and re.search(r'[^\W\d_]', v):
                        out.add(normalise(v))
    return out


@locked
def active_vault(data_dir, vault=None, scope_files=None):
    """Keep stable codes in storage, but limit global free-text hunting to distinctive hidden values in the active scope.

    Scoped vault + 3-class policy:
    - Cell-level masking always hides every cell of every chosen column.
    - When active_scope.json is set (or scope_files passed), values that only belong to out-of-scope files
      stay in session.json for display/restore, but do not pollute the active free-text hunt.
    - Lookup/meta sheets (_lists, _about), synthetic sensitive_measure columns (in scoped mode), switched-off
      columns, and non-cell catalog schema names stay cell-local. Hard structured identifiers (phone, email,
      Aadhaar, PAN, etc.) in active scope are never exempted.
    """
    import copy
    vault = copy.deepcopy(vault or session_vault(data_dir))
    path = Path(data_dir) / 'privacy.json'
    settings = json.loads(path.read_text()) if path.exists() else {}
    scope = scope_files if scope_files is not None else get_scope(data_dir)
    active, inactive, cell_only, out_of_scope = builtins.set(), builtins.set(), builtins.set(), builtins.set()
    schemas = builtins.set()
    for file, options in settings.items():
        if options.get('mode') != 'mask':
            continue
        fkey = _key(data_dir, file)
        in_scope = (scope is None) or (fkey in scope)
        sheets, _ = fk.raw_sheets(str(Path(data_dir) / fkey))
        cols_cfg = options.get('columns', {})
        # The tier the person saw when they shared (scanner result included). Guessing it again here without the
        # scanner called a column of numeric IDs a measure, and typed IDs went out uncoded (bench, 2026-12-03).
        saved_tiers = options.get('tiers') or {}
        for sname, frame in sheets.items():
            if in_scope:
                for s in (str(sname), _table_slug(sname)):
                    ns = normalise(s)
                    if ns:
                        schemas.add(ns)
            meta_sheet = _is_meta_sheet(sname)
            for column in frame.columns:
                c_str = str(column)
                if in_scope and not re.fullmatch(r'column_\d+|unnamed(: ?\d+)?|\d+', c_str.strip().casefold()):
                    nc = normalise(c_str)
                    if nc:
                        schemas.add(nc)
                is_hidden = bool(cols_cfg.get(c_str))
                vals = [normalise(str(v)) for v in frame[column] if str(v).strip() and str(v).strip().casefold() not in ('nan', 'none')]
                if not vals:
                    continue
                if not in_scope:
                    out_of_scope.update(vals)
                    continue
                if not is_hidden:
                    inactive.update(vals)
                elif meta_sheet:
                    cell_only.update(vals)
                elif scope is not None and (saved_tiers.get(c_str) or column_tier(c_str, frame[column], is_meta_sheet=False)) == 'sensitive_measure':
                    # In scoped lockstock mode, hidden sensitive numeric measures use synthetic numbers in SQL
                    # and should not pollute global free-text hunting.
                    cell_only.update(vals)
                else:
                    active.update(vals)
    # Out-of-scope values not present in any active file stay dormant in session.json (still restorable for old
    # dashboards/exports, never colliding with today's collection).
    stale = out_of_scope - active
    excluded = (inactive - active) | (cell_only - active) | (schemas - active)
    def keep_for_text_hunt(code, real):
        nr = normalise(real)
        if nr in stale:
            return False
        if _is_hard_identifier(real):
            return True
        if nr in excluded or nr in NON_DISTINCTIVE:
            return False
        return True
    vault.display = {code: real for code, real in vault.display.items() if keep_for_text_hunt(code, real)}
    vault.forward = {normalise(real): code for code, real in vault.display.items()}
    vault.refresh()
    return vault


def _save(vault):
    """Write the vault only when it changed. Readers (the proxy, lockstock's query cache) notice a new file time and
    redo their work: an unchanged rewrite on every request made each turn re-mask the whole conversation, 21 s for
    31 messages, and the two sides kept setting each other off (lockstock, 2026-12-01)."""
    data = {'forward': vault.forward, 'display': vault.display, 'counters': vault.counters}
    try:
        if json.loads(Path(vault.path).read_text()) == data:
            return
    except (OSError, ValueError):
        pass
    _write(vault.path, data)


UNIDENTIFYING = {'age', 'dob', 'date_of_birth', 'date', 'birth_date'}


class Scanner:
    def __init__(self):
        self.status = 'ok'

    def __call__(self, text):
        if self.status != 'ok':
            return []
        # Cloudflare (privacy.idli.cc) refuses Python's default User-Agent with a 403
        headers = {'Content-Type': 'application/json', 'User-Agent': 'idli-privacy/1'}
        token = os.environ.get('IO_PRIVACY_TOKEN')
        if token:
            headers['Authorization'] = 'Bearer ' + token
        req = urllib.request.Request(os.environ.get('IDLI_SCANNER', 'https://privacy.idli.cc/scan'),
                                     json.dumps({'text': text}).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                spans = json.load(r)['spans']
            # An age or a date found in running text identifies no one ("All six scripts" was tagged as an age, and
            # today's date as a birth date). Ages and birth dates in a sheet are hidden by their column instead.
            return [(int(a), int(b), str(c), float(d)) for a, b, c, d in spans
                    if 0 <= int(a) < int(b) <= len(text) and float(d) >= .7
                    and str(c).casefold().replace(' ', '_') not in UNIDENTIFYING]
        except (OSError, ValueError, KeyError, TypeError):
            self.status = 'regex only'
            return []


LAND = re.compile(r'(^|_)(species|spp\w*|sp|taxon|genus|plants?|trees?|crops?|birds?|animals?|habit)($|_)')
ABOUT_A_PERSON = re.compile(r'owner|farmer|worker|recorder|collector|observer|surveyor|enumerator|head|member|person|'
                            r'staff|contact')


def _about_land(column):
    """A heading about plants, animals or crops ("Species name expanded"), not about a person who recorded them."""
    c = re.sub(r'[^a-z0-9]+', '_', str(column).casefold()).strip('_')
    return bool(LAND.search(c)) and not ABOUT_A_PERSON.search(c)


# Headings in Indian languages (Hindi, Marathi, Bengali, Gujarati, Punjabi, Odia, Tamil, Telugu, Kannada, Malayalam).
# English-only rules missed नाव, नाम, ಹೆಸರು and பெயர் columns entirely, so their names were shared (bench, 2026-12-03).
_IN_NAME = r'नाम|नाव|नांव|নাম|નામ|ਨਾਮ|ନାମ|பெயர்|పేరు|ಹೆಸರು|പേര്|लाभार्थी|लाभार्थ्याचे'
_IN_PHONE = r'मोबाइल|मोबाईल|फ़ोन|फोन|দূরভাষ|ফোন|মোবাইল|ફોન|મોબાઇલ|ਫ਼ੋਨ|ਫੋਨ|ਮੋਬਾਈਲ|ଫୋନ|ମୋବାଇଲ|கைபேசி|தொலைபேசி|ఫోన్|మొబైల్|ಮೊಬೈಲ್|ದೂರವಾಣಿ|ഫോൺ|മൊബൈൽ'
_IN_ADDRESS = r'पता|पत्ता|ঠিকানা|સરનામું|ਪਤਾ|ଠିକଣା|முகவரி|చిరునామా|ವಿಳಾಸ|വിലാസം'
_IN_PLACE = r'गांव|गाँव|गाव|গ্রাম|ગામ|ਪਿੰਡ|ଗ୍ରାମ|கிராமம்|గ్రామం|ಗ್ರಾಮ|ഗ്രാമം|जिला|जिल्हा|तालुका|प्रखंड'


def _class(column):
    c = str(column).casefold()
    # 'head' is a person only as the head of something ('Head of household', 'household_head', 'Village head'). An
    # 'Account head' or 'Head' of a budget holds budget lines ('Field staff', 'Shared office'): hidden as names,
    # the model could not match them to the approval trail and dropped a line (idli-bench through IO, 2026-12-05).
    # A bare 'Head' is left to its values.
    people = (r'beneficiary|employee|(household|family|hh|house|village|group|shg|department|team)[\s_]*head|'
              r'(^|_|\s)head[\s_]+of[\s_]+(the[\s_]+)?(household|family|hh|house|village|group|shg)|owner|respondent|farmer|guardian|father|mother|spouse|husband|wife|contact_person')
    if re.search(people, c):
        return 'person_name'
    if _about_land(column):
        return 'value'
    # A district_name or organisation_name is a contextual label, not a person's name.
    if re.search(r'ward|village|town|place|district|block|organi[sz]ation|programme|program|scheme|categor|company|institution|agency', c) \
            or re.search(_IN_PLACE, c):
        return 'village'
    for pattern, cls in [(r'name|' + _IN_NAME, 'person_name'), (r'address|' + _IN_ADDRESS, 'address'),
                         (r'phone|mobile|' + _IN_PHONE, 'phone'), (r'email', 'email')]:
        if re.search(pattern, c):
            return cls
    return 'value'


def column_class(column, series=None):
    """Reveal policy, independent of the person's masking switches. Unknowns stay personal."""
    c = re.sub(r'[^a-z0-9]+', '_', str(column).casefold()).strip('_')
    if re.search(r'phone|mobile|email|address|aadhaar|aadhar|voter|account|ifsc|upi|(^|_)(pan|ration|bank|id|lat|latitude|lon|lng|longitude|gps|coordinates?)($|_)', c):
        return 'personal'
    # Plants, animals and crops are about the land, not about people ("Species name expanded" is not a person's
    # name), unless the heading is about a person who recorded or owns them.
    if _about_land(column):
        return 'contextual'
    if _class(c) == 'person_name':
        return 'personal'
    if re.search(r'ward|village|district|block|town|place|organi[sz]ation|programme|program|scheme|categor|company|institution|agency', c):
        return 'contextual'
    # This also covers the names backstop. No unrecognised column is revealable.
    return 'personal'


@locked
def code_index(data_dir, vault=None):
    """Derive provenance from source cells in mask-mode files. Any personal use wins across files."""
    vault = vault or session_vault(data_dir)
    path = Path(data_dir) / 'privacy.json'
    settings = json.loads(path.read_text()) if path.exists() else {}
    out, rank = {}, {}
    for file, options in sorted(settings.items()):
        if options.get('mode') != 'mask':
            continue
        sheets, _ = fk.raw_sheets(str(Path(data_dir) / _key(data_dir, file)))
        saved_tiers = options.get('tiers') or {}
        for sname, frame in sheets.items():
            meta_sheet = _is_meta_sheet(sname)
            for column in frame.columns:
                info = {'file': file, 'column': str(column), 'class': column_class(column, frame[column]),
                        'tier': (None if meta_sheet else saved_tiers.get(str(column)))
                                or column_tier(column, frame[column], is_meta_sheet=meta_sheet),
                        'meta_sheet': meta_sheet}
                # A column without a heading (column_22) says nothing about what it holds: a named column decides.
                # Among named columns personal wins.
                named = not re.fullmatch(r'column_\d+|unnamed(: ?\d+)?|\d+', str(column).strip().casefold())
                info['named'] = named
                r = (0 if meta_sheet else (2 if info['class'] == 'personal' else 1)) if named else 0
                heading = normalise(str(column))
                for value in frame[column]:
                    if normalise(str(value)) == heading:
                        continue  # the heading repeated inside the sheet
                    code = vault.forward.get(normalise(str(value)))
                    if code and (code not in out or r > rank[code]):
                        out[code], rank[code] = info, r
    for code, info in list(out.items()):
        # Identifier codes are personal wherever they sit. NAME_ too, except in a column about plants or animals: an
        # older rule coded "Species name expanded" as names. Copy, since one record is shared by a column's codes.
        if (re.match(r'^(PHONE|EMAIL|AADHAAR|PAN|VOTER|RATION|ACCOUNT|IFSC|UPI|ADDRESS|GPS)_', code)
                or (code.startswith('NAME_') and not _about_land(info['column']))):
            out[code] = {**info, 'class': 'personal'}
    return out


@locked
def code_info(data_dir, code):
    vault = session_vault(data_dir)
    if code not in vault.display:
        return None
    info = code_index(data_dir, vault).get(code, {'file': '', 'column': '', 'class': 'personal'})
    return {k: info[k] for k in ('file', 'column', 'class')}


@locked
def reveals(data_dir):
    path = Path(data_dir) / '.idli/reveals.json'
    return json.loads(path.read_text()) if path.exists() else []


@locked
def revealed_values(data_dir, vault=None, index=None):
    vault = vault or session_vault(data_dir)
    index = index if index is not None else code_index(data_dir, vault)
    return {r['code']: vault.display[r['code']] for r in reveals(data_dir)
            if r.get('kind', 'unmask') == 'unmask' and r.get('code') in vault.display
            and index.get(r['code'], {}).get('class') == 'contextual'
            and r.get('value') == vault.display[r['code']]}


def heading_codes(data_dir, vault, index):
    """VALUE_ codes that only ever stood for a hidden column's own heading (or turn up only in columns without one). Older versions coded a header row
    repeated inside the sheet ("sppnam" under sppnam) as a private value, and every heading then reached Claude as a
    code (laptop, 2026-11-15). A code also found in a real cell, or with a name, phone or ID prefix, is kept."""
    path = Path(data_dir) / 'privacy.json'
    settings = json.loads(path.read_text()) if path.exists() else {}
    # (privacy.set is this module's own function, so no set() here)
    headings = {normalise(c) for options in settings.values() if options.get('mode') == 'mask'
                for c, on in options.get('columns', {}).items() if on}
    # Seen elsewhere only in columns without a heading (a side table's own header, a note in a Read me): still a
    # heading word.
    return {c for c, v in vault.display.items()
            if c.startswith('VALUE_') and normalise(v) in headings and not index.get(c, {}).get('named')}


@locked
def proxy_vault(data_dir, full=None, scope_files=None):
    """Reveals can exempt contextual values only. Personal values remain guarded even if switched off,
    except out-of-scope files, non-cell schema terms (e.g. NER hallucinations on table names), and generic UI words."""
    full = full or session_vault(data_dir)
    scope = scope_files if scope_files is not None else get_scope(data_dir)
    index = code_index(data_dir, full)
    active = active_vault(data_dir, full, scope_files=scope)
    allowed = revealed_values(data_dir, full, index)
    junk = heading_codes(data_dir, full, index)
    schemas = schema_terms(data_dir, scope_files=scope)
    active_vals = {normalise(v) for v in active.display.values()}
    def is_non_cell_schema_or_generic(real):
        nr = normalise(real)
        if _is_hard_identifier(real):
            return False
        if nr in NON_DISTINCTIVE:
            return True
        # Only exempt a schema term when it isn't actually a hidden data cell in active_vault.
        return nr in schemas and nr not in active_vals
    def in_scope_code(code):
        if scope is None:
            return True
        info = index.get(code)
        if not info or not info.get('file'):
            return True  # chat-minted or LINK_ codes stay active
        return _key(data_dir, info['file']) in scope
    def readd_for_text_hunt(code, real):
        info = index.get(code) or {}
        if info.get('class', 'personal') != 'personal':
            return False
        if not in_scope_code(code):
            return False
        if info.get('meta_sheet') and not _is_hard_identifier(real):
            return False
        if scope is not None and info.get('tier') == 'sensitive_measure' and not _is_hard_identifier(real):
            return False
        return code not in junk and not is_non_cell_schema_or_generic(real)
    active.display.update({c: v for c, v in full.display.items() if readd_for_text_hunt(c, v)})
    active.display = {c: v for c, v in active.display.items()
                      if c not in allowed and c not in junk and not is_non_cell_schema_or_generic(v)}
    active.forward = {normalise(v): c for c, v in active.display.items()}
    active.refresh()
    return active, allowed


def _frame(path, tab):
    sheets, _ = fk.raw_sheets(str(path))
    tab = tab or next(iter(sheets))
    if tab not in sheets:
        raise ValueError('Unknown workbook tab')
    return sheets[tab]


def _code_frame(frame, columns, vault):
    # Explicit choices always code the entire cell, including numbers, dates and GPS.
    classes = {c: _class(c) for c in frame.columns if columns.get(str(c), False)}
    # A header repeated inside the sheet ("sppnam" in the sppnam column) is the column's name, not a private value.
    # So is every cell of a header row: a row where two or more cells are this sheet's column names, like a second
    # table stacked under the first ("Student Name | Class | Reading Level" shifted one column left put "Class" in the
    # hidden name column, and "Class" then reached the model as NAME_558, column name included; lockstock,
    # 2026-12-01). A column named after one person ("Meena Raghavan") never makes such a row, so it stays private.
    headings = {normalise(str(c)) for c in frame.columns
                if not re.fullmatch(r'column_\d+|unnamed(: ?\d+)?|\d+', str(c).strip().casefold())}
    norm = frame.astype(str).apply(lambda col: col.map(normalise))
    header_row = norm.isin(headings).sum(axis=1) >= 2
    repeats = {}
    for c in classes:
        hit = (norm[c] == normalise(str(c))) | (header_row & norm[c].isin(headings))
        if hit.any():
            repeats[c] = hit
    original = frame
    if repeats:
        frame = frame.copy()
        for c, hit in repeats.items():
            frame.loc[hit, c] = ''
    result = pseudonymise_frame(frame, classes, vault)
    for c, hit in repeats.items():
        result.loc[hit, c] = original.loc[hit, c]
    return result


ID_HEADING = re.compile(r'\b(id|ids|phone|mobile|contact|aadha?r|pan|' + ACCOUNT_WORD + r'|acct|ifsc|pin|pincode|no|number|ration|voter|card)\b|_id\b', re.I)


NAME_LIKE = re.compile(r"^[A-Z][a-z'.-]+(?: [A-Z][a-z'.-]*){1,3}$")


_INDIC = re.compile(r'^[\u0900-\u0D7F]+(?:\s[\u0900-\u0D7F]+){1,3}$')


def _looks_like_names(series, latin=True):
    """A backstop when the name scanner misses: most values are two to four capitalised words (ALL CAPS counts:
    registers are often typed that way), or two to four words in an Indian script with few repeats (people's names
    repeat less than village or scheme names)."""
    values = [str(v).strip() for v in series.head(200) if str(v).strip() not in ('', 'nan', 'None')]
    if len(values) < 3:
        return False
    # Latin text is the name model's to judge when it ran ('Households Reached', 'Water Structures' are Title Case
    # but no one's name; real Desktop run, 2026-12-04); this backstop is for when it could not run.
    if latin and sum(bool(NAME_LIKE.match(v if not v.isupper() else v.title())) for v in values) / len(values) >= .6:
        return True
    indic = sum(bool(_INDIC.match(v)) for v in values) / len(values)
    return indic >= .6 and len(builtins.set(values)) / len(values) >= .5


_SUGGESTED = {}
_SUGGEST_CACHE = Path.home() / '.cache' / 'idli' / 'suggest'


def suggest(path, tab):
    """Column suggestions, cached per file version and tab (scanning every column takes seconds). Only answers from
    a reachable scanner are kept, so a scanner outage is never remembered. The cache stays on this computer (0600)."""
    import hashlib
    try:
        st = os.stat(path)
        key = hashlib.sha256(f'{os.path.realpath(path)}|{st.st_mtime_ns}|{st.st_size}|{tab}|v11'.encode()).hexdigest()
    except OSError:
        return _suggest(path, tab)
    if key in _SUGGESTED:
        return json.loads(_SUGGESTED[key])
    disk = _SUGGEST_CACHE / (key + '.json')
    try:
        rows = json.loads(disk.read_text())
        _SUGGESTED[key] = json.dumps(rows)
        return rows
    except (OSError, ValueError):
        pass
    rows = _suggest(path, tab)
    if not any('scanner unavailable' in r.get('reason', '') for r in rows):
        _SUGGESTED[key] = json.dumps(rows)
        try:
            _SUGGEST_CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(disk, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(_SUGGESTED[key])
        except OSError:
            pass
    return rows


def _machine_names(values):
    """Values that are names for a program, not people: 'water_short', 'yn', '1'. A Kobo or ODK form's 'name' and
    'list_name' columns hold these, and were hidden as people's names; a pasted note's 'Water' was then asked about
    as part of a hidden name (idli-bench through IO, 2026-12-05)."""
    v = values.astype(str).str.strip()
    v = v[v != '']
    if not len(v) or not v.str.fullmatch(r'[a-z0-9_]+').all():
        return False
    return bool((v.str.contains(r'[_\d]')).mean() >= .5)


@locked
def _suggest(path, tab):
    frame = _frame(path, tab)
    scanner = Scanner()
    classes = classify_columns(frame, scanner)
    vault = PseudonymMap()
    choices, reasons = {}, {}
    for c in frame.columns:
        info = classes[str(c)]
        mask = info['class'] not in ('none', 'age', 'record_id_non_pii')
        reason = info['rule']
        values = frame[c].replace('', None).dropna()
        if (info['rule'] in ('no-model', 'span-coverage', 'categorical') and _class(c) != 'value'
                and not (_class(c) == 'person_name' and _machine_names(values))):
            mask, reason = True, 'identifier column heading'
        import pandas as pd
        numbers = pd.to_numeric(values, errors='coerce')
        if len(values) and numbers.notna().mean() >= .95:
            if re.search(r'income|amount|salary|revenue|expense|price|cost|balance', str(c), re.I):
                mask, reason = False, 'numeric measure'
            elif ID_HEADING.search(str(c)) and not (re.search(r'\b(no|number)\b', str(c), re.I)
                                                    and not ID_HEADING.search(re.sub(r'\b(no|number)\b', '', str(c), flags=re.I))
                                                    and (values.astype(str).str.len() >= 6).mean() < .5):
                # 'No. of HH' with values like 151 (and a TOTAL of 2,868) is a count: 'no'/'number' alone, with short
                # numbers, is not an identifier heading (real Desktop run, 2026-12-04). 'Card No' with long numbers is.
                mask, reason = True, 'identifier column heading'
            elif (
                  not any(matched_in_text(str(v)) for v in values.astype(str).head(500))):
                mask, reason = False, 'counts or measures (small numbers)'
        if not mask and _looks_like_names(frame[c], latin=scanner.status != 'ok'):
            mask, reason = True, 'looks like people\'s names'
        choices[str(c)] = mask
        reasons[str(c)] = reason
    coded = _code_frame(frame, choices, vault)
    return [{'column': str(c), 'mask': choices[str(c)],
             'detected_class': classes[str(c)]['class'],
             'reason': reasons[str(c)] + ('; scanner unavailable — regex only' if scanner.status != 'ok' else ''),
             'samples': frame[c].head(3).astype(str).tolist(),
             'as_sent': coded[c].head(3).astype(str).tolist()} for c in frame.columns]


@locked
def masked_frame(data_dir, file, path, tab):
    vault = _vault(data_dir, file)
    frame = _code_frame(_frame(path, tab), get(data_dir, file)['columns'], vault)
    _save(vault)
    return frame


@locked
def _seed(data_dir, file, path):
    # All chosen cells, across tabs, before matching any question (not just samples).
    vault = _vault(data_dir, file)
    sheets, _ = fk.raw_sheets(str(path))
    for frame in sheets.values():
        _code_frame(frame, get(data_dir, file)['columns'], vault)
    _save(vault)
    return vault


SEP = r'(?:\s+|_|\+|-|%20)'
URL_SEP_RE = re.compile(r'%20|[_+\-]')
URL = re.compile(r'https?://[^\s"\'<>)\]\\]+')
# The product's own words are never private, even if a scanner tags them (a tool named mcp__idli__idli_show went out
# as mcp__NAME_032__NAME_032_show on the DGX, 2026-11-15).
NEVER_PRIVATE = {'idli', 'claude', 'drivey', 'paseo', 'mini', 'minis', 'anthropic', 'codex'}
# Generic boolean/status/form words that stay masked inside hidden columns (cell-local) but must never
# be hunted in free text, SQL, or column names ("Mobile number" -> "PLACE_762 number", 2026-12-02).
NON_DISTINCTIVE = {'yes', 'no', 'true', 'false', 'self', 'other', 'none', 'null', 'na', 'n/a',
                   'mobile', 'email', 'phone', 'male', 'female', 'active', 'inactive',
                   'pending', 'approved', 'rejected', 'open', 'closed', 'unknown', 'total'}


def matched_in_text(value):
    """Whether a known value is looked for in free text (messages, scripts, script output, other cells).

    A short number (up to three digits, like 6, 52 or 4.5) is not: it is common, says nothing about a person on its
    own, and masking it everywhere turns counts into codes, so Claude can't read its own results. Numbers with four or
    more digits (amounts, phones, Aadhaar, PIN codes) and precise decimals (GPS: four or more places) still are. Cells
    of a column the person chose to hide are coded whatever they hold."""
    v = value.strip()
    if not v or v.casefold() in NEVER_PRIVATE:
        return False
    # One or two letters ("a", "5A", "UP") are words, labels and variable names, not a person: a hidden block code
    # "a" coded every "a" in Claude's own messages and scripts, so (a,b) => went out as (PLACE_001,b) and its Edits
    # stopped matching the file (lockstock, 2026-12-01). known_regex already skipped values under three characters.
    if len(v) < 3 and not v.isdigit():
        return False
    if re.fullmatch(r'(?:19|20)\d\d', v):  # a year (1990, 2005) says nothing about a person
        return False
    v = re.sub(r'\s*%$', '', v)  # a percentage counts like its number: 92.6% is as common as 92.6
    m = re.fullmatch(r'[+-]?(\d+)(?:\.(\d+))?', v)
    if not m:
        return True
    return len(m[1]) + len(m[2] or '') >= 4 or len(m[2] or '') >= 4


def _value_pattern(value):
    """A known value as a whole word; decimals also with trailing zeros (73.7354 printed as 73.73540)."""
    if re.fullmatch(r'[+-]?\d+(?:\.\d+)?', value):
        return r'(?<![\w.])' + re.escape(value) + ('0*' if '.' in value else '') + r'(?!\w|\.\d)'
    return r'(?<!\w)' + re.escape(value) + r'(?!\w)'


def _url_pattern(value):
    """Inside a web link a value can be joined by _ + - or %20 (/wiki/Satpur_Kamil): DGX wire audit 2026-11-15."""
    if re.fullmatch(r'[+-]?\d+(?:\.\d+)?', value):
        return _value_pattern(value)
    return r'(?<![^\W_])' + SEP.join(re.escape(part) for part in value.split()) + r'(?![^\W_])'


def _code_for(vault, found):
    """The code for a matched variant of a known value."""
    for key in (found, re.sub(SEP, ' ', found), found.rstrip('0').rstrip('.') if re.fullmatch(r'[+-]?\d+\.\d+', found) else None):
        if key is not None and normalise(key) in vault.forward:
            return vault.forward[normalise(key)]
    target = normalise(re.sub(SEP, ' ', found))
    for code, real in vault.display.items():
        if normalise(re.sub(SEP, ' ', real)) == target:
            return code
    raise KeyError(found)


def _vault_cache_key(vault):
    """Fast revision key for caching compiled matchers on a PseudonymMap."""
    d = vault.display
    n = len(d)
    ver = getattr(vault, '_ver', 0)
    if n <= 32:
        return (ver, n, tuple(d.items()))
    return (ver, n, next(iter(d.items())), next(reversed(d.items())))


# Kept beside the vault, not on it: a deep copy of the vault (read-only requests) builds its own instead of copying.
_KNOWN_INDEXES = weakref.WeakKeyDictionary()


def _known_indexes(vault):
    """The vault's values as a KnownIndex (whole text) and a UrlIndex (inside links), kept on the vault and grown as
    codes are minted instead of rebuilt (see privacy_engine/known_index.py for why)."""
    from .privacy_engine.known_index import KnownIndex, UrlIndex
    d = vault.display
    first = next(iter(d.items()), None)
    cached = _KNOWN_INDEXES.get(vault)
    ver = getattr(vault, '_ver', 0)
    # Minting a code adds one value and bumps _ver by one; anything else (refresh(), a new dict) rebuilds.
    if cached and cached[0] is d and cached[1] == first and len(d) >= cached[3] \
            and ver - cached[2] == len(d) - cached[3]:
        main, url, n_seen = cached[4], cached[5], cached[3]
        if len(d) > n_seen:
            new = [v for v in list(d.values())[n_seen:] if matched_in_text(v)]
            main.add(new)
            url.add(new)
    else:
        values = [v for v in d.values() if matched_in_text(v)]
        main, url = KnownIndex(values), UrlIndex()
        url.add(values)
    _KNOWN_INDEXES[vault] = (d, first, ver, len(d), main, url)
    return main, url


def _known_patterns(vault):
    """Matchers for known values in text and inside links, or (None, None) when there are none. They answer
    finditer/sub/search like compiled patterns."""
    main, url = _known_indexes(vault)
    return (main, url) if main else (None, None)


def _known(text, vault):
    # Long numbers count, short plain numbers don't (matched_in_text); never match numbers inside code suffixes.
    pattern, in_url = _known_patterns(vault)
    if pattern is None:
        return text, []
    found = []
    def sub(m):
        code = _code_for(vault, m.group())
        found.append({'real': m.group(), 'code': code, 'why': 'known value'})
        return code
    text = URL.sub(lambda u: in_url.sub(sub, u.group()), text)
    return pattern.sub(sub, text), found


GENERIC = {'ward', 'village', 'block', 'district', 'taluka', 'taluk', 'gram', 'nagar', 'colony', 'area', 'zone',
           'the', 'of'}
FUZZY_PREFIXES = ('NAME_', 'PLACE_', 'ADDRESS_')


def _cores(vault):
    """Each known value, plus its distinctive part ('Yerawada Ward' -> 'Yerawada'), so a question that names a place
    the short way gets the same code as the file's value instead of a new one."""
    out = []
    for code, real in vault.display.items():
        out.append((code, real))
        core = ' '.join(w for w in re.findall(r'[^\W\d_]+', real) if w.casefold() not in GENERIC)
        if core and core.casefold() != real.casefold():
            out.append((code, core))
    return out


def _fuzzy_candidates(vault):
    """Known people/place values and cores that may match approximately, grouped by (word_count, length),
    cached once per vault revision instead of rebuilt per string."""
    key = _vault_cache_key(vault)
    cached = getattr(vault, '_fuzzy_cache', None)
    if cached and cached[0] == key:
        return cached[1]
    by_shape = {}
    for code, real in _cores(vault):
        if not code.startswith(FUZZY_PREFIXES):
            continue
        if len(real) >= 5 and matched_in_text(real):
            folded = real.casefold()
            if folded in NEVER_PRIVATE or folded in NON_DISTINCTIVE:
                continue
            rwords = re.findall(r'[^\W\d_]+', folded)
            if not rwords:
                continue
            sm = difflib.SequenceMatcher(None)
            sm.set_seq2(folded)
            by_shape.setdefault((len(rwords), len(real)), []).append((code, real, folded, rwords, sm))
    vault._fuzzy_cache = (key, by_shape)
    return by_shape


def _fuzzy_pair_ok(frag_words, real_words, folded, real_folded):
    """Structural guard against cross-word false positives:
    - single word: must share first or last character (typo on 'yearwada'->'yerawada' passes; unrelated words fail);
    - multi-word: every non-generic word must individually match its counterpart >= 0.75 (stops
      'of affiliated organisations' from matching 'Dvara Affiliated organisation')."""
    if len(frag_words) == 1:
        return folded[0] == real_folded[0] or folded[-1] == real_folded[-1]
    for fw, rw in zip(frag_words, real_words):
        if rw in GENERIC and fw in GENERIC:
            continue
        if difflib.SequenceMatcher(None, fw, rw).ratio() < .75:
            return False
    return True


def _kept_set(vault):
    key = _vault_cache_key(vault)
    cached = getattr(vault, '_kept_cache', None)
    if cached and cached[0] == key:
        return cached[1]
    res = {v.strip().casefold() for v in vault.display.values() if not matched_in_text(v)}
    vault._kept_cache = (key, res)
    return res


def _apply_spans(text, vault, raw_spans, kept):
    """Apply detector/regex spans directly without re-running known_regex (which _known already ran)."""
    if not raw_spans:
        return text, []
    existing = [(m.start(), m.end()) for m in TOKEN_RE.finditer(text)]
    spans = []
    for start, end, label, _score in raw_spans:
        if any(start < te and ts < end for ts, te in existing):
            continue
        if kept and text[start:end].casefold() in kept:
            continue
        spans.append((start, end, label))
    if not spans:
        return text, []
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    chosen, last_end = [], -1
    for start, end, label in spans:
        if start >= last_end:
            chosen.append((start, end, label))
            last_end = end
    out, events, cursor = [], [], 0
    for start, end, label in chosen:
        out.append(text[cursor:start])
        original = text[start:end]
        token = vault.token(original, label)
        out.append(token)
        events.append({'start': start, 'end': end, 'text': original, 'token': token})
        cursor = end
    out.append(text[cursor:])
    return ''.join(out), events


@functools.lru_cache(maxsize=1)
def _english_words():
    """Lower-case English words from the system word lists (proper names there are capitalised and left out),
    falling back to _COMMON_WORDS where none is installed."""
    words = builtins.set()
    for f in ('/usr/share/dict/american-english', '/usr/share/dict/british-english', '/usr/share/dict/words'):
        try:
            words |= {w for w in Path(f).read_text(errors='ignore').split() if w.isalpha() and w.islower()}
        except OSError:
            continue
    return frozenset(words) | frozenset(_COMMON_WORDS)


def _ordinary(fragment):
    """Typed in lower case and an ordinary English word ('publish', 'small'): not worth asking about as part of a
    hidden name. A capitalised word ('Shah') or a misspelling that is no word ('deakmukh') still is."""
    words = re.findall(r'[^\W\d_]+', fragment)
    return bool(words) and all(w.islower() and w in _english_words() for w in words)


_COMMON_WORDS = {
    'about', 'after', 'again', 'also', 'area', 'areas', 'average', 'back', 'been', 'before', 'below', 'between',
    'both', 'call', 'check', 'code', 'codes', 'column', 'columns', 'compare', 'count', 'counts', 'data', 'date',
    'details', 'district', 'districts', 'does', 'done', 'download', 'each', 'excel', 'file', 'files', 'find',
    'first', 'from', 'full', 'give', 'good', 'group', 'have', 'help', 'here', 'hide', 'highest', 'info', 'into',
    'just', 'keep', 'last', 'less', 'line', 'link', 'list', 'lists', 'load', 'look', 'lowest', 'make', 'many',
    'mean', 'more', 'most', 'much', 'name', 'names', 'need', 'next', 'note', 'notes', 'number', 'numbers', 'only',
    'open', 'order', 'organisation', 'organisations', 'organization', 'organizations', 'page', 'part', 'people',
    'person', 'please', 'query', 'question', 'read', 'record', 'records', 'report', 'rows', 'same', 'save',
    'send', 'share', 'sheet', 'sheets', 'show', 'site', 'sites', 'some', 'sort', 'spreadsheet', 'state', 'states',
    'status', 'summary', 'table', 'tables', 'tell', 'text', 'than', 'thank', 'thanks', 'that', 'their', 'them',
    'then', 'there', 'these', 'they', 'this', 'time', 'title', 'today', 'total', 'totals', 'type', 'upload',
    'user', 'users', 'value', 'values', 'very', 'village', 'villages', 'want', 'week', 'well', 'what', 'when',
    'where', 'which', 'while', 'will', 'with', 'word', 'words', 'work', 'workbook', 'write', 'year', 'years', 'your',
}


def _name_part_index(vault):
    """Map individual whole words (>=4 letters) of hidden NAME_ entries -> [(code, full_name)], cached per vault revision."""
    key = _vault_cache_key(vault)
    cached = getattr(vault, '_name_parts_cache', None)
    if cached and cached[0] == key:
        return cached[1]
    parts = {}
    for code, real in vault.display.items():
        if not code.startswith('NAME_'):
            continue
        words = re.findall(r'[^\W\d_]+', real)
        if len(words) < 2:
            continue
        for w in words:
            lw = w.casefold()
            if len(lw) < 4 or lw in GENERIC or lw in NEVER_PRIVATE or lw in NON_DISTINCTIVE or lw in _COMMON_WORDS:
                continue
            bucket = parts.setdefault(lw, [])
            if not any(c == code for c, _ in bucket):
                bucket.append((code, real))
    vault._name_parts_cache = (key, parts)
    return parts


def find_doubtful_pii(text, vault, scanner=None, schema_terms=(), skip=(), shield=None):
    """Inspect a newly typed user message for non-exact / doubtful PII that should be confirmed with the person
    rather than blindly redacted:
      1. Whole-word partial match against a part of a hidden NAME_ (e.g. 'Deshmukh' for 'Meera Deshmukh').
      2. Word-for-word typo near-match against a hidden NAME_/PLACE_/ADDRESS_ (e.g. 'yearwada' for 'Yerawada').
      3. Uncertain or single-word NER scanner hit (high-confidence multi-word NER hits auto-mask silently).
    Obvious exact matches and hard regex validators are blanked out first and never returned here."""
    cleaned = re.sub(r'<system-reminder\b[^>]*>.*?(?:</system-reminder\s*>|$)', ' ', text, flags=re.I | re.S)
    cleaned = re.sub(r'<uploaded_files\b[^>]*>.*?</uploaded_files\s*>', ' ', cleaned, flags=re.I | re.S)
    if not cleaned.strip():
        return []
    # Blank out existing codes, exact vault matches, and hard regex validators (those auto-mask silently).
    masked = TOKEN_RE.sub(lambda m: ' ' * len(m.group()), cleaned)
    pat, url_pat = _known_patterns(vault)
    if pat is not None:
        masked = URL.sub(lambda u: url_pat.sub(lambda m: ' ' * len(m.group()), u.group()), masked)
        masked = pat.sub(lambda m: ' ' * len(m.group()), masked)
    for s, e, _, _ in regex_engine(masked):
        masked = masked[:s] + (' ' * (e - s)) + masked[e:]
    # File, sheet and column names are identifiers the model already has: never ask about words inside them
    # ('traits' in a typed file name looked like a typo of a hidden 'tristis'; bench, 2026-12-03).
    if shield is not None:
        masked = shield.sub(lambda m: ' ' * len(m.group()), masked)

    skip_set = {normalise(x) for x in skip} | {normalise(x) for x in schema_terms} | NEVER_PRIVATE | NON_DISTINCTIVE
    hits = []
    seen_norm = builtins.set()

    def add(frag, kind, code, match, label='person_name', count=1):
        nf = normalise(frag)
        if not nf or nf in seen_norm or nf in skip_set:
            return
        seen_norm.add(nf)
        hits.append({'text': frag, 'kind': kind, 'code': code, 'match': match, 'label': label, 'count': count})

    # 1. Whole-word partial matches against hidden NAME_ parts (strict word boundary: 'ill' never hits 'dill').
    # Also catches simple single-word surname/name typos (e.g. 'deakmukh' -> 'deshmukh') for human confirmation.
    name_parts = _name_part_index(vault)
    if name_parts:
        for m in re.finditer(r'\b[^\W\d_]{4,}\b', masked):
            frag = m.group()
            lf = frag.casefold()
            if _ordinary(frag):
                continue  # 'publish' looked like a typo of a hidden 'Polish', 'small' a part of one (bench 2026-12-04)
            bucket = name_parts.get(lf)
            if not bucket and len(lf) >= 5 and lf not in skip_set and lf not in _COMMON_WORDS:
                min_ratio = 0.75 if len(lf) >= 6 else 0.85
                hits_part = [
                    (part, b) for part, b in name_parts.items()
                    if len(part) >= 5 and abs(len(part) - len(lf)) <= 1
                    and lf[0] == part[0] and lf[-1] == part[-1]
                    and difflib.SequenceMatcher(None, lf, part).ratio() >= min_ratio
                ]
                if len(hits_part) == 1:
                    bucket = hits_part[0][1]
            if bucket:
                if len(bucket) == 1:
                    add(frag, 'partial', bucket[0][0], bucket[0][1], 'person_name', count=1)
                else:
                    sample = ', '.join(r for _, r in bucket[:2]) + ('…' if len(bucket) > 2 else '')
                    add(frag, 'partial', None, sample, 'person_name', count=len(bucket))

    # 2. Word-for-word typo near-matches against hidden NAME_/PLACE_/ADDRESS_
    words = list(re.finditer(r'\b[^\W\d_]+(?:[\s-]+[^\W\d_]+)*\b', masked))
    by_shape = _fuzzy_candidates(vault) if words else {}
    if by_shape:
        for m in words:
            tokens = list(re.finditer(r'[^\W\d_]+', m.group()))
            for i in range(len(tokens)):
                for n in range(1, min(5, len(tokens) - i) + 1):
                    a, b = m.start() + tokens[i].start(), m.start() + tokens[i + n - 1].end()
                    frag = masked[a:b]
                    if len(frag) < 5:
                        continue
                    folded = frag.casefold()
                    if folded in skip_set or folded in seen_norm or folded in _COMMON_WORDS or _ordinary(frag):
                        continue
                    frag_words = [t.group().casefold() for t in tokens[i:i + n]]
                    matches = []
                    for size in range(len(frag) - 2, len(frag) + 3):
                        for code, real, real_folded, real_words, sm in by_shape.get((n, size), ()):
                            sm.set_seq1(folded)
                            if sm.real_quick_ratio() >= .85 and sm.quick_ratio() >= .85 and sm.ratio() >= .85 \
                                    and _fuzzy_pair_ok(frag_words, real_words, folded, real_folded) \
                                    and code not in [c for c, _ in matches]:
                                matches.append((code, real))
                    if len(matches) == 1:
                        add(frag, 'fuzzy', matches[0][0], matches[0][1], 'person_name')

    # 3. Uncertain or single-word NER hits (clear multi-word >=0.90 hits auto-mask without bothering the user)
    if scanner is not None and masked.strip():
        for a, b, label, score in scanner(masked):
            frag = masked[a:b].strip()
            if not frag or re.fullmatch(r'[+-]?\d+(?:\.\d+)?', frag):
                continue
            nf = normalise(frag)
            if nf in skip_set or nf in _COMMON_WORDS or _is_hard_identifier(frag) or _ordinary(frag):
                continue
            word_count = len(re.findall(r'[^\W\d_]+', frag))
            if word_count >= 2 and score >= .90:
                continue  # obvious full name: auto-masked silently by ccproxy
            add(frag, 'ner', None, label, label)

    return hits


def _redact(text, vault, scanner, fuzzy=True):
    text, found = _known(text, vault)
    if fuzzy:
        # Conservative edit-distance match against known people/place words/phrases only; unique winner.
        words = list(re.finditer(r'\b[^\W\d_]+(?:[\s-]+[^\W\d_]+)*\b', text))
        spans = []
        by_shape = _fuzzy_candidates(vault) if words else {}
        seen = {}
        for m in words:
            tokens = list(re.finditer(r'[^\W\d_]+', m.group()))
            for i in range(len(tokens)):
                for n in range(1, min(5, len(tokens) - i) + 1):
                    a, b = m.start() + tokens[i].start(), m.start() + tokens[i+n-1].end()
                    fragment = text[a:b]
                    if len(fragment) < 5:
                        continue
                    folded = fragment.casefold()
                    if folded in NEVER_PRIVATE or folded in NON_DISTINCTIVE:
                        continue  # "claude" in Claude's own folder path became NAME_007-masked (laptop, 2026-11-15)
                    if folded in seen:  # the same words again (a page repeats "function" and "Attendance" often)
                        matches = seen[folded]
                    else:
                        frag_words = [t.group().casefold() for t in tokens[i:i+n]]
                        matches = []
                        for size in range(len(fragment) - 2, len(fragment) + 3):
                            for code, real, real_folded, real_words, sm in by_shape.get((n, size), ()):
                                sm.set_seq1(folded)  # same as SequenceMatcher(None, folded, real_folded)
                                # real_quick_ratio and quick_ratio are upper bounds of ratio: same result, fewer full runs
                                if sm.real_quick_ratio() >= .85 and sm.quick_ratio() >= .85 and sm.ratio() >= .85 \
                                        and _fuzzy_pair_ok(frag_words, real_words, folded, real_folded) \
                                        and code not in [c for c, _ in matches]:
                                    matches.append((code, real))
                        seen[folded] = matches
                    if len(matches) == 1:
                        spans.append((a, b, *matches[0]))
        end = -1
        selected = []
        for a, b, code, real in sorted(spans, key=lambda x: (x[0], -(x[1]-x[0]))):
            if a >= end:
                selected.append((a, b, code))
                found.append({'real': text[a:b], 'code': code, 'why': 'close known value'})
                end = b
        for a, b, code in reversed(selected):
            text = text[:a] + code + text[b:]
    kept = _kept_set(vault)
    text, events = _apply_spans(text, vault, regex_engine(text), kept)
    found += [{'real': e['text'], 'code': e['token'], 'why': 'regex validator'} for e in events]
    # The scanner gets only the remaining text: blank out existing codes first.
    remaining = TOKEN_RE.sub(lambda m: ' ' * len(m.group()), text)
    spans = [s for s in scanner(remaining) if remaining[s[0]:s[1]].strip().casefold() not in NEVER_PRIVATE]
    if spans:
        text, events = _apply_spans(text, vault, spans, kept)
        found += [{'real': e['text'], 'code': e['token'], 'why': 'scanner'} for e in events]
    return text, found


@locked
def mask_text(data_dir, file, path, text, active=False):
    full = _seed(data_dir, file, path)
    vault = active_vault(data_dir, full) if active else full
    scanner = Scanner()
    masked, found = _redact(str(text), vault, scanner)
    if active:
        full.forward.update(vault.forward)
        full.display.update(vault.display)
        full.counters.update(vault.counters)
        _save(full)
    else:
        _save(vault)
    return {'masked': masked, 'found': found, 'scanner': scanner.status}


@locked
def unmask(data_dir, file, obj):
    vault = _vault(data_dir, file)
    def restore(v):
        if isinstance(v, str):
            return vault.rehydrate(v)
        if isinstance(v, list):
            return [restore(x) for x in v]
        if isinstance(v, dict):
            return {restore(k): restore(x) for k, x in v.items()}
        return v
    return restore(obj)


@locked
def leak_check(data_dir, file, outgoing):
    return known_leaks(outgoing, _vault(data_dir, file))


def leak_patterns(vault):
    """Every known value that counts in text, plus the matchers that find them in text and in links."""
    values = [v for v in vault.display.values() if matched_in_text(v)]
    main, url = _known_indexes(vault)
    return (values, main if values else None, url if values else None)


def known_leaks(outgoing, vault, patterns=None):
    # Decode JSON escapes as well, and remove codes so e.g. a masked '001' doesn't
    # match inside NAME_001. Fail closed for known values in labels or instructions.
    # Only this vault's own codes: a hidden value shaped like a code (HH_0017) must still count as a leak.
    text = TOKEN_RE.sub(lambda m: '' if m.group().replace('\\_', '_') in vault.display else m.group(), outgoing)
    text = re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m[1], 16)), text)
    urls = ' '.join(URL.findall(text))
    values, main, url = patterns or leak_patterns(vault)
    if not values or not (main.search(text) or (urls and url.found_values(urls))):
        return []
    found = main.found_values(text) | ({re.sub(r'\s+', ' ', f) for f in url.found_values(urls)} if urls else builtins.set())
    found_low = {f.lower() for f in found}
    return [v for v in values if v in found or v.lower() in found_low
            or ' '.join(URL_SEP_RE.sub(' ', v).split()).lower() in found_low]


def _shape(form, spec):
    if not isinstance(spec, dict):
        return 'Spec must be an object.'
    for key, available in [('measures', form['_measures']),
                           ('group_by', {g['id']: g for g in form['group_by']})]:
        vals = spec.get(key, [])
        if not isinstance(vals, list) or any(not isinstance(v, str) or v not in available for v in vals):
            return 'Invalid ' + key + ' ids or shape.'
    try:
        from . import formkit
        formkit.compile_spec(form, '_privacy_shape_check', spec)
    except Exception:
        return 'Invalid filter or preset shape.'
    return None


def _planner_env():
    """The person's own Claude, not Idli's: Idli's tools run with Idli's Claude config (CLAUDE_CONFIG_DIR, a base URL
    pointing at the private model), which would quietly send the 'Claude' plan to the private model instead."""
    return {k: v for k, v in os.environ.items()
            if k not in ('CLAUDE_CONFIG_DIR', 'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_MODEL',
                         'ANTHROPIC_DEFAULT_HAIKU_MODEL', 'ANTHROPIC_DEFAULT_SONNET_MODEL',
                         'ANTHROPIC_DEFAULT_OPUS_MODEL', 'ANTHROPIC_SMALL_FAST_MODEL', 'CLAUDECODE')
            and not k.startswith('PASEO_')}


def _claude(prompt):
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run(['claude', '-p', prompt, '--model', os.environ.get('IDLI_PLANNER_MODEL', 'haiku'),
                            '--output-format', 'json', '--tools=', '--strict-mcp-config', '--mcp-config',
                            '{"mcpServers":{}}', '--setting-sources', ''],
                           cwd=cwd, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                           env=_planner_env())
    if r.returncode:
        raise ValueError('Planner process failed')
    envelope = json.loads(r.stdout)
    if envelope.get('is_error'):
        raise ValueError('Planner returned an error')
    raw = envelope.get('result', '')
    match = re.search(r'\{.*\}', raw, re.S)
    return json.loads(match.group() if match else raw)


@locked
def plan(data_dir, file, path, tab, form, question, history, instructions=None):
    sent = ''
    attempts = []
    try:
        if get(data_dir, file)['mode'] != 'mask':
            raise ValueError('Choose mask mode before planning')
        vault = _seed(data_dir, file, path)
        scanner = Scanner()
        # Whitelist form metadata: no summary, SQL, numeric extrema, rows or answers.
        brief = {'measures': [{'id': k, 'label': v['label']} for k, v in form['_measures'].items()],
                 'group_by': [{k: g[k] for k in ('id', 'label')} for g in form['group_by']],
                 'filters': [{k: f[k] for k in ('column', 'label', 'kind', 'values') if k in f}
                             for f in form['filters']],
                 'columns': [{'id': k, 'label': (v.get('label') if isinstance(v, dict) else None) or k}
                             for k, v in (form.get('_kinds') or {}).items()],
                 'presets': [{k: p[k] for k in ('id', 'label') if k in p} for p in form.get('presets') or []]}
        thread = [{'question': h.get('question', h.get('q', '')), 'spec': h.get('spec', {})}
                  for h in (history or [])[-6:]]
        payload = {'form': brief, 'question': question, 'history': thread}
        # Preserve JSON types/structure; redact string leaves, including labels and ids.
        def clean(v):
            if isinstance(v, str):
                return _redact(v, vault, scanner)[0]
            if isinstance(v, list):
                return [clean(x) for x in v]
            if isinstance(v, dict):
                return {clean(k): clean(x) for k, x in v.items()}
            # Numeric literals in earlier specs may themselves be masked income values.
            if v is not None and normalise(str(v)) in vault.forward:
                return vault.forward[normalise(str(v))]
            return v
        payload = clean(payload)
        _save(vault)
        if instructions:
            prompt = instructions + '\n' + json.dumps(payload, ensure_ascii=False)
        else:
          prompt = ('Plan a local form query. Return JSON {"spec":{"measures":[ids],"group_by":[ids],'
                  '"filters":{column:[values]}}} or {"cannot":"reason"}. Use only supplied ids. '
                  'Keep codes exactly. Choice filters use lists or {"not":[values]}; number/date filters '
                  'use {"min":value,"max":value}; contains filters use strings. Never invent SQL.\n'
                  + json.dumps(payload, ensure_ascii=False))
        for attempt in range(2):
            if leak_check(data_dir, file, prompt):
                return {'spec': None, 'sent': sent, 'error': 'Refused: private values remain in the prompt'}
            sent = prompt  # on retry this is the exact final prompt; sent_attempts records both
            attempts.append(sent)
            got = _claude(sent)
            if got.get('cannot'):
                return {'spec': None, 'sent': sent, 'sent_attempts': attempts, 'error': 'Planner cannot express this question',
                        'why': unmask(data_dir, file, str(got['cannot']))[:300]}
            spec = unmask(data_dir, file, got.get('spec'))
            error = _shape(form, spec)
            if not error:
                return {'spec': spec, 'sent': sent, 'sent_attempts': attempts, 'error': None, 'scanner': scanner.status,
                        'note': str(got['note'])[:300] if got.get('note') else None}
            # One backtrack with a fixed shape-only message; never return local errors/data.
            prompt += ('\nPrevious spec: ' + json.dumps(got.get('spec'), ensure_ascii=False)
                       + '\nThe previous plan had an invalid shape: ' + error + ' Return a repaired JSON plan.')
        return {'spec': None, 'sent': sent, 'sent_attempts': attempts, 'error': error}
    except Exception as exc:
        return {'spec': None, 'sent': sent, 'error': 'Planner failed: ' + type(exc).__name__}


@locked
def review(data_dir, file, path, tab=None, columns=None):
    """Local-only preview, using the same stable vault and full-cell coding as export."""
    sheets, _ = fk.raw_sheets(str(path))
    tab = tab or next(iter(sheets))
    rows = suggest(path, tab)
    settings = get(data_dir, file)
    choices = {r['column']: settings['columns'].get(r['column'], r['mask']) for r in rows}
    if columns is not None:
        if not isinstance(columns, dict) or any(type(v) is not bool for v in columns.values()):
            raise ValueError('Columns must map names to booleans')
        choices.update(columns)
    vault = _vault(data_dir, file)
    coded = None
    for name, frame in sheets.items():
        preview = _code_frame(frame, choices, vault)
        if name == tab:
            coded = preview
    frame = sheets[tab]
    for row in rows:
        row['mask'] = choices[row['column']]
        # Show rows that hold something (a notes column is often blank at the top), and say when every cell is
        # blank or coded away: the page writes "<column> entirely withheld" (owner, 2026-11-18).
        col = row['column'] if row['column'] in coded.columns else next(
            (c for c in coded.columns if str(c) == row['column']), None)
        if col is None:
            row['as_sent'] = []
            continue
        filled = frame[col].astype(str).str.strip().replace({'nan': '', 'None': ''}) != '' if col in frame.columns \
            else coded[col].astype(str).str.strip() != ''
        idx = list(filled[filled].index[:3]) or list(coded.index[:3])
        row['samples'] = frame.loc[idx, col].astype(str).tolist() if col in frame.columns else row['samples']
        row['as_sent'] = coded.loc[idx, col].astype(str).tolist()
        # Whole cells of text (notes, remarks) each turned into one code: Claude gets none of it.
        whole = [a for a, b in zip(row['samples'], row['as_sent']) if a.strip() and len(a.split()) > 3 and
                 re.fullmatch(r'[A-Z][A-Z_]*_\d+', b.strip() or 'x')]
        row['withheld'] = bool(row['mask'] and (not filled.any() or whole and len(whole) == len(
            [a for a in row['samples'] if a.strip()])))
    return {**settings, 'columns': choices, 'tabs': list(sheets), 'tab': tab, 'suggestions': rows, 'warning': review_warning(data_dir)}


@locked
def review_warning(data_dir, files=None):
    """Count the mask-mode files in this question (or the proxy's active file set)."""
    path = Path(data_dir) / 'privacy.json'
    settings = json.loads(path.read_text()) if path.exists() else {}
    state = Path(data_dir) / '.idli/home.json'
    if files is None and state.exists():
        selected = json.loads(state.read_text()).get('files')
        if selected:
            files = [item['local'] for item in selected]
    chosen = builtins.set(files) if files is not None else builtins.set(settings)
    masked = [v for k, v in settings.items() if k in chosen and v.get('mode') == 'mask']
    if len(masked) > 10 and any(v.get('review', 'ask') == 'ask' for v in masked):
        return f'{len(masked)} files are masked for this question. Reviewing each one may take time. Consider switching review to Auto.'
    return ''


@locked
def mask_free_text(data_dir, text):
    """Mask text that isn't tied to one file (a request for the Builder) with this folder's known values, the regex
    rules and the name scanner. New codes are not saved: nothing else needs them back."""
    vault = active_vault(data_dir, _session_map(data_dir))
    masked, _ = _redact(str(text), vault, Scanner())
    return masked


def mask_account_text(data_dir, text):
    """Account content (an email, a calendar entry, a sheet row) for a sandbox's Claude: masked with this folder's
    known values, the regex rules and the name scanner, and the new codes saved, so Claude's replies show the person
    the real values again (narrative/SANDBOXES.md)."""
    full = _session_map(data_dir)
    vault = active_vault(data_dir, full)
    masked, _ = _redact(str(text), vault, Scanner())
    full.forward.update(vault.forward)
    full.display.update(vault.display)
    full.counters.update(vault.counters)
    _save(full)
    return masked

