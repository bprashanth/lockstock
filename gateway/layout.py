"""How a sheet is laid out, beyond its column names: number columns with a few stray labels, what the file's own
formulas say (computed columns, rows that total the rows above), and blocks of rows at the bottom that look like a
separate table. All of it is a guess shown to the person and described to the model; nothing here changes data
unless the person confirms a block on the review page.

Found on a household survey (2026-12-07): 24 households, then a totals row, a within/outside-village split and a
side table in the same columns. The labels in the split rows made 65 cost columns text, so sums failed, and the model
spent about 30 queries working out what `Expenditure` was, which the file's own `=SUM(O4:OK4)` says.
"""
import re

import pandas as pd

DIGIT = re.compile(r'\d')
CELL = re.compile(r"(?<![A-Za-z_\"'])(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(])")
RANGE_SAME_COL = re.compile(r"\$?([A-Z]{1,3})\$?(\d*):\$?([A-Z]{1,3})\$?(\d*)")
STRING_LIT = re.compile(r'"[^"]*"')
MISSING = {'na', 'n/a', 'n.a.', 'nan', 'null', 'none', 'nil', '-', '--', '.', '?', 'x', 'nd'}
MAX_FORMULA_ROWS = 20000
MAX_FORMULA_BYTES = 25_000_000


def _filled(frame):
    return frame.apply(lambda s: s.astype(str).str.strip().ne('') & s.notna())


# ---------- number columns with a few stray labels ----------
def stray_text(series):
    """Row positions of the stray labels in a number column, or None when the column is not one.
    A column is a number column with stray labels when at most max(3, 10%) of its filled cells are not numbers,
    the numbers outnumber them three to one, and none of them has a digit: 'seed', 'NA', '-' are labels;
    '12A', 'Rs 8,500' and 'Org 02' are values someone may look up, so those columns stay text."""
    vals = series.astype(str).str.strip()
    vals = vals[series.notna() & vals.ne('') & ~vals.str.lower().isin(('nan', 'none'))]
    if vals.empty:
        return None
    num = pd.to_numeric(vals, errors='coerce')
    odd = vals[num.isna()]
    if odd.empty or len(odd) > max(3, .1 * len(vals)) or num.notna().sum() < max(5, 3 * len(odd)):
        return None
    if odd.str.contains(DIGIT).any():
        return None
    return [int(i) for i in odd.index]


def sql_frame(frame):
    """The frame as SQL gets it: number columns become numbers (blanks and stray labels empty); others stay text."""
    frame = frame.copy()
    for c in frame.columns:
        conv = frame[c].replace('', None)
        num = pd.to_numeric(conv, errors='coerce')
        filled = conv.notna().sum()
        if filled and (num.notna().sum() == filled or stray_text(frame[c]) is not None):
            frame[c] = num
    return frame


def stray_summary(frame, rows, mask=lambda v: v, limit=12):
    """[{column, rows, examples}] for io_read: which number columns had labels set to empty in SQL."""
    out = []
    for c in frame.columns:
        if str(c) == '_row':
            continue
        idx = stray_text(frame[c])
        if idx:
            out.append({'column': str(c), 'rows': [rows[i] if i < len(rows) else i for i in idx][:5],
                        'examples': [mask(str(frame[c].iloc[i]).strip()) for i in idx][:3]})
    return out[:limit], max(0, len(out) - limit)


# ---------- the heading repeated inside the table ----------
def _bare(v):
    return str(v).strip().rstrip('.').strip()


def drop_repeated_headings(frame):
    """Rows that repeat the heading row (a second batch pasted below the first, headings and all) are not data:
    drop a row when every filled cell equals its column's heading, ignoring spaces and full stops at the ends, and at
    least two cells are filled. Anything less exact stays, and io_read lists it under labels_in_number_columns."""
    if frame.empty or len(frame.columns) < 2:
        return frame
    heads = [_bare(c) for c in frame.columns]
    keep = []
    for i, row in enumerate(frame.itertuples(index=False, name=None)):
        cells = [(_bare(v), h) for v, h in zip(row, heads) if v is not None and _bare(v) not in ('', 'nan', 'None')]
        keep.append(not (len(cells) >= 2 and all(v == h for v, h in cells)))
    if all(keep):
        return frame
    return _rows(frame, [i for i, k in enumerate(keep) if k], list(frame.columns))


# ---------- the file's own formulas ----------
def _norm(formula, row):
    """=SUM(O4:OK4) in row 4 -> =SUM(O{row}:OK{row}); other rows' references stay as they are."""
    return CELL.sub(lambda m: f'{m[1]}{m[2]}{m[3]}{{row}}' if int(m[4]) == row else m[0], formula)


def _totals_rows_above(formula, col_letter, row):
    """True when the formula adds up cells of its own column from other rows: =SUM(Q4:Q27), =SUMIFS(Q:Q, ...)."""
    for a, r1, b, r2 in RANGE_SAME_COL.findall(formula):
        if a == b and (not r1 or (int(r1) != row and int(r2 or r1) != row and int(r2 or r1) > int(r1))):
            if a == col_letter or not r1:
                return True
    return False


def formulas(path, frames, mask=lambda v: v):
    """{sheet: {'computed': [{column, excel_column, formula, rows}], 'totals_rows': {frame row index: example}}}.
    Read with openpyxl (formulas, not their values). xlsx/xlsm only; very large files are skipped."""
    from pathlib import Path
    p = Path(path)
    if p.suffix.lower() not in ('.xlsx', '.xlsm') or p.stat().st_size > MAX_FORMULA_BYTES:
        return {}
    import openpyxl
    from openpyxl.utils import get_column_letter
    try:
        wb = openpyxl.load_workbook(p, read_only=True, data_only=False)
    except Exception:  # noqa: BLE001  an unreadable formula layer only costs the hints
        return {}
    out = {}
    try:
        for sheet, frame in frames.items():
            if sheet not in wb.sheetnames:
                continue
            rows = frame.attrs.get('sheet_rows') or []
            cols = frame.attrs.get('sheet_cols') or []
            if not rows or not cols or rows[-1] > MAX_FORMULA_ROWS:
                continue
            at_row = {r: i for i, r in enumerate(rows)}
            name_of = {j: str(c) for c, j in zip(frame.columns, cols)}
            cells = {}  # (frame row index, column index) -> formula
            for r, row in enumerate(wb[sheet].iter_rows(min_row=rows[0], max_row=rows[-1]), start=rows[0]):
                if r not in at_row:
                    continue
                for cell in row:
                    v = getattr(cell, 'value', None)
                    j = getattr(cell, 'column', None)
                    if isinstance(v, str) and v.startswith('=') and j is not None and (j - 1) in name_of:
                        cells[(at_row[r], j - 1)] = v
            if not cells:
                continue
            filled = _filled(frame)
            totals, per_row = {}, {}
            for (i, j), f in cells.items():
                per_row[i] = per_row.get(i, 0) + 1
                if _totals_rows_above(f, get_column_letter(j + 1), rows[i]):
                    totals.setdefault(i, []).append(f)
            # a totals row: most of its formulas add up rows of their column (labels beside them don't count)
            totals = {i: fs for i, fs in totals.items() if len(fs) >= .5 * per_row[i]}
            computed = []
            for j, name in name_of.items():
                fs = [(i, f) for (i, jj), f in cells.items() if jj == j and i not in totals]
                n_filled = int(filled[frame.columns[cols.index(j)]].drop(index=list(totals)).sum())
                if len(fs) < max(2, .8 * n_filled):
                    continue
                forms = pd.Series([_norm(f, rows[i]) for i, f in fs]).value_counts()
                if forms.iloc[0] >= .8 * len(fs):
                    computed.append({'column': name, 'excel_column': get_column_letter(j + 1),
                                     'formula': _clean(forms.index[0], mask), 'rows': int(forms.iloc[0])})
            out[sheet] = {'computed': computed,
                          'totals_rows': {i: _clean(fs[0], mask) for i, fs in sorted(totals.items())}}
    finally:
        wb.close()
    return out


def _clean(formula, mask):
    """Formulas show cell positions; quoted text in them goes through the same coding as any other text."""
    formula = STRING_LIT.sub(lambda m: '"' + str(mask(m[0][1:-1])) + '"', formula)
    return formula if len(formula) <= 200 else formula[:197] + '...'


# ---------- blocks of rows that look like another table ----------
def blocks(frame, totals_rows=()):
    """Runs of rows at the bottom of a sheet that don't look like the rows above: they leave most of the main
    columns (those filled in nearly every top row) empty, put labels into number columns, or total the rows above
    (the file's formulas say so). Each run with its own set of filled columns is one block.
    [{'first': i, 'last': j, 'index': [i..j], 'columns': [...], 'why': [...]}], frame row indexes."""
    n = len(frame)
    if n < 6:
        return []
    filled = _filled(frame).to_numpy()
    top = max(3, n // 4)
    main = filled[:top].mean(axis=0) >= .8
    if main.sum() < 2:
        return []
    stray = {}  # labels, not missing-value marks: a row of 'NA' is a row with gaps, not another table
    for k, c in enumerate(frame.columns):
        for i in stray_text(frame[c]) or ():
            if str(frame[c].iloc[i]).strip().lower() not in MISSING:
                stray.setdefault(i, set()).add(k)
    totals_rows = set(totals_rows)
    labels_needed = max(2, min(3, len({k for v in stray.values() for k in v})))

    def why(i):
        out = []
        if filled[i][main].mean() < 1 / 3:
            out.append('main columns empty')
        if len(stray.get(i, ())) >= labels_needed:
            out.append(f'text in {len(stray[i])} number columns')
        if i in totals_rows:
            out.append('totals of the rows above')
        return out

    last_main = max((i for i in range(n) if not why(i)), default=-1)
    if last_main < 2 or last_main == n - 1:
        return []
    out, cur = [], None
    for i in range(last_main + 1, n):
        cols = set(filled[i].nonzero()[0])
        if not cols:
            continue
        if cur and len(cols & cur['cols']) / len(cols | cur['cols']) >= .5:
            cur['index'].append(i)
            cur['cols'] |= cols
            cur['why'].update(why(i))
        else:
            cur = {'index': [i], 'cols': cols, 'why': set(why(i))}
            out.append(cur)
    return [{'first': b['index'][0], 'last': b['index'][-1], 'index': b['index'],
             'columns': [str(frame.columns[k]) for k in sorted(b['cols'])],
             'why': sorted(b['why'])} for b in out]


def block_id(sheet, rows, b):
    return f"{sheet}!{rows[b['first']]}-{rows[b['last']]}"


def block_name(sheet, rows, b):
    return f"{sheet} rows {rows[b['first']]}-{rows[b['last']]}"


def split(frames, found, confirmed, rows_of):
    """Take confirmed blocks out of their sheet into tables of their own. frames: {sheet: frame}; found:
    {sheet: [block]}; rows_of(sheet) -> spreadsheet rows of the frame. Returns a new dict; sheets with nothing
    confirmed are the same objects."""
    if not confirmed:
        return frames
    out = {}
    for sheet, frame in frames.items():
        mine = [b for b in found.get(sheet, ()) if block_id(sheet, rows_of(sheet), b) in confirmed]
        if not mine:
            out[sheet] = frame
            continue
        rows = rows_of(sheet)
        taken = {i for b in mine for i in b['index']}
        keep = [i for i in range(len(frame)) if i not in taken]
        out[sheet] = _rows(frame, keep, list(frame.columns))
        for b in mine:
            out[block_name(sheet, rows, b)] = _rows(frame, b['index'], [c for c in frame.columns
                                                                         if str(c) in set(b['columns'])])
    return out


def _rows(frame, index, columns):
    part = frame.iloc[index][columns].reset_index(drop=True)
    part.attrs = dict(frame.attrs)
    if frame.attrs.get('sheet_rows'):
        part.attrs['sheet_rows'] = [frame.attrs['sheet_rows'][i] for i in index]
    if frame.attrs.get('sheet_cols'):
        pos = {c: k for k, c in enumerate(frame.columns)}
        part.attrs['sheet_cols'] = [frame.attrs['sheet_cols'][pos[c]] for c in columns]
    return part
