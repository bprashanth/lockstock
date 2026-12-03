# P1: people's names as column headings are shared

**Seen:** bench synthetic rounds 2-4 (2026-12-03/04): a sheet with one column per person (attendance or scores by
student) leaked every heading name, 42/42 cases. io_read, the catalog and SQL results carry column names as they
are, and since 2026-12-03 the chat shield keeps headings whole. No file in the ../io or ../totalrecall corpus has the
layout, so it was documented (docs/LIMITATIONS.md) rather than fixed overnight.

**Design (not built):**
1. Detect at suggestion time: run the name model on a sheet's headings ("Headings: h1; h2; ...") and flag headings
   covered by person spans (or Indian-script name shapes). Show them on the review page as a sheet-level choice:
   "These headings look like people's names: code them".
2. When chosen, `privacy.set(..., private_headings=[...])`; the vault gets them as person values; `schema_terms`
   and `active_vault`'s schema set leave them out, so the chat hunts them.
3. lockstock `model_frames` renames those columns to their codes; `positions()` maps coded names to Excel letters;
   describe/query/catalog then carry codes. Exports and minis (mask=False) already turn codes in SQL back into real
   values and use the real frames, so real headings come back for the person.
4. Tests: a register with 6 name columns; io_read, catalog and SELECT * carry no names; an export has them.
