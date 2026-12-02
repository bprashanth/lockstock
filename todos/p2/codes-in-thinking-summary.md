# P2: codes show in Claude's thinking summary

Seen 2026-12-01 (benchmark run, DeepSeek under the Sonnet name). Desktop's collapsed thinking line read "comparing
PLACE_001 and PLACE_0…", although the answer below it showed Gaya and Nalanda.

io's proxy restores codes in text and tool inputs, not in thinking. It can't simply restore them there:
- Claude's thinking is signed and goes back to the model unchanged next turn, so restored real values would reach
  the model;
- DeepSeek's thinking is unsigned, and the gateway drops it from history, so restoring it would be safe.

The proxy only learns which kind it is from the signature, at the end of the block. One option: restore only when
the gateway routes the request to a model that doesn't sign thinking (it knows from `LOCKSTOCK_ROUTES`).

Same family: Desktop's line for an IO tool call shows its input as sent, so a dashboard title reads "Nutrition
Screening Coverage 2023 - PLACE_001 vs PLACE_002". io's proxy leaves IO tool inputs coded on purpose, because IO
expects codes. Only the label is affected; the page itself shows real names.
