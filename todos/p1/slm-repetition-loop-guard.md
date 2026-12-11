# P1: Small model repetition / degeneration loop in /lockstock/app

**Seen:** 2026-12-08 live testing in `/lockstock/app` with `mistralai/ministral-3b-2512`:
- With `irrigation_grant_impact_2026.xlsx` in scope and Shield active, the model entered a classic small-model
  degeneration loop, outputting `"Let me fetch the details. "` hundreds of times in a single response until hitting
  `max_tokens` (4096) instead of emitting a `tool_use` block.

**Root cause:**
- 3B dense models frequently enter greedy repetition loops under long system prompts + tool schemas, and `webapp.py`
  currently sends `max_tokens: 4096` with `stream: False` and no repetition cutoff or timeout/loop detection.

**Directions to fix (after Proposal 05):**
1. Stream tokens or detect repeated n-grams (e.g., identical 20-80 char clause repeated >= 5 consecutive times) in
   `gateway/webapp.py` (and optionally `gateway/gateway.py`), truncating cleanly with a short notice rather than dumping
   a wall of repeated text.
2. Check whether OpenRouter's `/api/v1/messages` forwards `frequency_penalty` / `repetition_penalty` or non-zero
   `temperature` for small models.
3. Add a unit test simulating a repetitive upstream response and confirming clean cutoff.
