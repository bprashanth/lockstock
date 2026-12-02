# Proposal 02: Two-Tier Vault, Bounded Fuzzy Matching, and Compiled Matchers

## Problem

1. **Flat vault conflation (`todos/p1/what-counts-as-distinctive.md`).**
   - Every hidden cell - even `"Yes"`, `"No"`, `"Self"`, `"Mobile"`, `"Innovator"`, `"Bengali"`, `"5"`, `"10"`, `"20"`, `"Theni"` from `_lists` dropdown sheets or hidden categorical columns - enters the same global text-hunting dictionary as `"Asha Patil"` and `"9822014477"`.
   - Once in the global dictionary, those ordinary words hijack column headings (`"Mobile number"` → `"PLACE_762 number"`), user questions (`"of affiliated organisations"` → `PLACE_850`), and the model's English (`"then I'll"` → `"PLACE_689'll"`).
2. **Unbounded multi-word `difflib` fuzzy matching.**
   - `privacy._redact` scans every 1-to-5-word n-gram in every string and matches against *every* vault value/core with `SequenceMatcher.ratio() >= 0.85`.
   - `"then I"` (2 words, 6 chars) has ratio `0.91` against `"Theni"` (1 word, 5 chars).
   - `"of affiliated organisations"` (3 words, 27 chars) has ratio `0.86` against `"Dvara Affiliated organisation"` (3 words, 29 chars).
3. **O(N × M) matcher recompilation per string (87 s `io_read`).**
   - `privacy._known(text, vault)` compiles two fresh 5,675-alternative regexes on *every single string* (`34 ms/call`).
   - `privacy._fuzzy_candidates(vault)` constructs ~5,675 `difflib.SequenceMatcher` objects on *every single string* (`65 ms/call`).
   - Profiling `mask_value("Training of farmers")` on the tester's vault took **127.7 ms for one 3-word string**; across 1,021 strings in `describe()`, that is ~100+ seconds.

## Design

### 1. Two-Tier Vault Policy (Cell-Local vs. Global Free-Text Hunt)
Keep **cell-level masking 100% intact** (every cell in every hidden column is still replaced with its code inside that column), while distinguishing which codes are eligible for **global free-text hunting** (`text_hunt_vault`):

A value enters the **global free-text hunt** only if ALL of the following hold:
- It passes `matched_in_text(v)` (not empty, not `NEVER_PRIVATE`, not <3 chars, not a year, not a short number),
- It is **not** a schema identifier (Proposal 01),
- It is **not** from a pure lookup/dropdown sheet (`_lists`, or a low-cardinality categorical column with ≤ 15 distinct values across ≥ 30 rows unless its values match a hard personal identifier / person-name class),
- It does **not** appear as a whole cell in any column the user explicitly left **visible** (the visible-column principle from `P1`: if the person deliberately showed `"West Bengal"` or `"Innovator"` in a visible column, hunting it in free text corrupts visible data and user questions - *except* hard validators like phone/email/Aadhaar/PAN which always remain protected),
- Its code is not a generic yes/no/boolean/status word (`yes`, `no`, `true`, `false`, `self`, `other`, `none`, `null`, `mobile`, `email`, `phone`, `male`, `female`, `active`, `inactive`, `pending`, `approved`, `rejected`, `open`, `closed`).

> **Note on `active_vault` vs. `proxy_vault`:** Unify the filtering rules in `privacy.py` so `ioservice` and `ccproxy` share the exact same view of what is hunted in free text. No more split-brain where `ioservice` emits `"vles"` and `ccproxy` rewrites it to `NAME_1237`.

### 2. Bounded Fuzzy Matching (User Prose Only, Single-Token Typos Only)
Fuzzy matching exists for one legitimate reason: catching typos in a human's typed question (e.g., `"yearwada"` for `"Yerawada"` in `test_privacy.py`).
- Add a parameter `fuzzy=True` (default `True` for backwards compatibility with `privacy.mask_text` / `plan`, **`False` for `Workspace.mask_value`, tool results, SQL, system prompts, and assistant history**).
- Tighten fuzzy matching rules inside `_redact`:
  1. **Match token count:** A fragment with `k` words may ONLY fuzzy-match a vault value/core with the **same number of words `k`** (immediately stops `"then I"` matching `"Theni"`!).
  2. **Require first-character or strong prefix agreement for single words, and word-by-word similarity for multi-word phrases:**
     - For `k == 1` (single word, length ≥ 5): `SequenceMatcher.ratio() >= 0.85` AND `len` within ±2 AND shares first letter (catches `"yearwada"` → `"Yerawada"`, rejects unrelated words).
     - For `k >= 2`: **every non-generic word** must individually match its counterpart (ratio ≥ 0.80) - immediately stops `"of affiliated organisations"` from matching `"Dvara - Affiliated organisation"` (where `"of"` vs `"Dvara"` is 0.0!).
  3. **Only match distinctive classes:** Never fuzzy-match `VALUE_` or `LINK_` codes; only `NAME_`, `PLACE_`, `ADDRESS_` (people and places a human might misspell).

### 3. Compile Matchers Once Per Vault Revision
Cache compiled matchers directly on `PseudonymMap` keyed by a fast vault fingerprint `(len(vault.display), id_or_hash_of_keys)`:
- `vault._compiled_known` → `(pattern, in_url)` built once per vault state instead of once per string.
- `vault._compiled_fuzzy` → `by_len_and_words` (`SequenceMatcher` table) built once per vault state instead of once per string.
- `vault._compiled_leak` → `leak_patterns(vault)` cached the same way.

Expected speedup on the tester's 5,675-value vault:
- `mask_value("Training of farmers")`: **127.7 ms → <0.3 ms** (~400× faster).
- `describe()` across all 18 sheets: **87 s → <0.5 s**.

## Privacy Analysis
- **Zero reduction in column masking:** Every cell in every hidden column is still pseudonymised before reaching DuckDB or the model.
- **Zero reduction in exact matching or regex validators:** Real names, phones, emails, Aadhaar, PAN, addresses, and exact places are still caught everywhere in user chat and unmasked text.
- **Reduced false positives with maintained typo catch:** `"yearwada"` → `"Yerawada"` still passes; `"of affiliated organisations"` → `PLACE_850` and `"then I"` → `PLACE_689` are eliminated.
