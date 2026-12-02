# P1: Fuzzy matching removed from chat; partial-name matching and human-in-the-loop confirmation

Opened 2026-12-02 after the tester incident and redesign review.

## Decision
- **No blind fuzzy matching on chat traffic (`ccproxy`).** Unbounded edit-distance matching silently corrupted user questions (`"of affiliated organisations"` → `PLACE_850`), prose (`"then I'll"` → `"PLACE_689'll"`), and table names (`"innovators"` → `PLACE_869`).
- **Exact matches + hard validators (phone, email, Aadhaar, PAN, etc.) + high-confidence multi-word names** are replaced automatically.
- **Doubtful / non-exact matches pause and ask the person first** (human-in-the-loop confirmation in `gateway/gateway.py`): near-spellings of hidden people/places, single-word name parts (e.g. `"Deshmukh"` when `"Meera Deshmukh"` is hidden), and uncertain/single-word NER hits ask the user (`yes` to hide with codes, `no` to send as written) rather than silently rewriting their message.
- Disclosed in [`docs/LIMITATIONS.md`](../../docs/LIMITATIONS.md).

## Open work for P1
1. **Whole-word partial name matching (safe, no substring traps):**
   - If `"Meera Deshmukh"` is in the vault, matching whole-word `"Meera"` or `"Deshmukh"` (using strict word boundaries `\b...\b`, never substring matching like `"ill"` inside `"dill"`) is useful - currently handled via human-in-the-loop confirmation when a single word unambiguously matches a part of a hidden `NAME_`.
   - Need a corpus test measuring precision vs. false positives on common surnames/first names (e.g., `"Devi"`, `"Kumar"`, `"Ram"`, `"Rao"` or short words) before ever promoting partial matches to automatic silent redaction.
2. **Word-for-word typo tolerance (if ever re-enabled automatically):**
   - Rule if revisited: *"a phrase matches only if it has the same number of words, and each word is a small typo of the corresponding word (not a different word)"* (`NAME_`/`PLACE_`/`ADDRESS_` only). Currently used only to *surface* suggestions in the human-in-the-loop prompt, never to silently redact chat.
3. **Evaluate chat-time NER noise:**
   - Watch in real events whether single-word / medium-confidence NER confirmation prompts help build trust or cause fatigue; consider an option to run NER only during spreadsheet review if chat-time prompts get noisy.
