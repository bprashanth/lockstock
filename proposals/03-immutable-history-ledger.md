# Proposal 03: Immutable History Ledger & IO-Certified Tool Results

## Problem

Claude Desktop is stateless over HTTP: on turn $N$, it re-sends the entire conversation (all prior user messages, assistant replies, `tool_use` inputs, and `tool_result` outputs).

Currently, `ccproxy.Transformer.outbound()` re-runs heuristic + fuzzy redaction across the **entire history** on every turn. This causes three severe failure modes:

1. **Model gaslighting:** The model wrote `SELECT ... FROM vles` (`msg[42]`) and it succeeded. On the next turn, `ccproxy` rewrote the model's *own* `tool_use` input in history to `FROM NAME_1237`. Seeing `FROM NAME_1237` paired with a successful result in its own context, the model repeated `FROM NAME_1237` 56 times.
2. **History drift & prompt-cache invalidation:** Whenever a single new value enters the vault (or a fuzzy match fires on prose), prior assistant turns mutate (`"then I'll"` → `"PLACE_689'll"`), invalidating upstream prompt caches and forcing 30+ seconds of cold re-masking.
3. **Redundant masking of IO's own outputs:** `hosted_mcp` generates `io_read` and `io_execute` results *inside IO on already-masked frames*, sends them to Desktop, and Desktop echoes them back to `/v1/messages` - where `ccproxy` burns CPU re-redacting IO's own output!

## Design

### 1. Exact Round-Trip Ledger for Assistant Outputs (in `ccproxy.py`)
The model **only ever sees codes**. Any real value present in an `assistant` message echoed back by Desktop was put there by `ccproxy`'s own `SSE` / `restore` pass.

- Add a bounded `OrderedDict` ledger (`self.assistant_ledger`, max 2,000 entries) on `ccproxy.Proxy` / `Transformer`:
  - When `SSE` (streaming) or `restore` (non-streaming) processes an upstream assistant response:
    - For each `text` block, capture both the **exact upstream masked text** (`raw_text`) and the **exact restored text sent to Desktop** (`shown_text`), and store `sha256(shown_text) -> raw_text`.
    - For each `tool_use` block, capture `tool_use_id -> exact_upstream_input` (since `ccproxy` already leaves non-display tool inputs un-restored, `exact_upstream_input` is already the model's exact masked input).
  - When `Transformer.outbound()` walks prior `assistant` messages:
    - If a `text` block's `sha256(text)` hits `assistant_ledger`, replay `raw_text` directly - then run **only an exact leak check** (in case a brand-new Tier-2 value was added from a *second* file uploaded later; if `raw_text` is leak-free, pass it straight through!).
    - If a `tool_use` block's `id` hits `tool_use_ledger` and its `input` matches (and passes exact leak check), pass it through verbatim - **never fuzzy-match or re-code a `tool_use` the model itself emitted!**
    - If a block is *not* in the ledger (e.g., synthetic unit test history or after a gateway restart), fall back to normal exact-only redaction (`fuzzy=False, scan=False`).

### 2. IO-Certified Tool Result Pass-Through (in `gateway.py` + `hosted_mcp.py` + `ccproxy.py`)
- When `hosted_mcp` returns a `tools/call` text payload for `io_files`, `io_read`, `io_execute`, `io_add_file`, `io_publish`, or `io_export`, record `sha256(payload_text)` in the user's proxy `certified_results` set (bounded LRU, max 2,000).
- When `Transformer.outbound()` sees a `tool_result` whose text content matches `certified_results` (and passes exact leak check against the current Tier-2 vault), it passes through verbatim in **0 ms** with zero fuzzy matching and zero NER scanning.

### 3. No Fuzzy Matching on Non-User-Prose History
- Even on a cache miss (e.g. after gateway restart), `Transformer.outbound()` only enables `fuzzy=True` and `scan=True` on the **newest user-typed text blocks** (`i == last_user`, `type == 'text'`), NEVER on `system`, `assistant`, `tool_use`, or `tool_result` blocks!

## Privacy Analysis
- **Fail-closed safety preserved:** Every outgoing request still passes `self.transformer.leaks(obj)` before a single byte leaves for idli-remote. If a user later hides a *new* column or uploads a *new* file containing a word that appeared in an earlier ledger entry, the exact leak check catches it and triggers exact redaction for that entry - so no real private value can ever leak, while normal turns have **zero drift and zero gaslighting**.
- **Prompt cache stability:** Prior turns stay byte-for-byte identical across the entire agent loop, maximizing cache hits.
