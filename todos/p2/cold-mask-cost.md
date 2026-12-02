# P2: masking a long conversation from scratch is slow

Measured 2026-12-01: io's proxy took 22 s to mask a 31-message, 94 KB conversation against a 2,233-value vault
(four workbooks, one of them 320 students with names, parents, phones and Aadhaar), with a cold cache. Warm, it
takes 0.0 s.

It happens:
- on the first request after the gateway restarts;
- whenever the vault gains a value other than a link, e.g. after the person shares another file mid-conversation.

The cost grows with the conversation and with the vault, mostly in `_redact`'s fuzzy matching. Options:
- keep the masked conversation on disk across restarts;
- after a new file, re-mask only the strings that could contain one of its new values;
- profile `_fuzzy_candidates` at this size.

Fixed already: unchanged vault rewrites caused this on every request (io `privacy._save`).
