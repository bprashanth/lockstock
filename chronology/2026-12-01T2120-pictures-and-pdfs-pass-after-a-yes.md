# 2026-12-01 about 21:20 to 21:45 IST: pictures and PDFs go through after the person says yes

Follows [2026-12-01T2100](2026-12-01T2100-csv-encoding-and-many-files.md). The owner: "lets make non-excel/csvs just
pass through for now. Maybe one 'warning' to the user… pdfs aren't redacted, which means the external model sees
the entire contents. please click 'yes im fine with this' to proceed. Same for image?"

Until now the gateway withheld every picture and PDF block, and every direct read of an attached file.

## Done (`gateway/gateway.py`)
- **The warning is a chat reply from IO.** Desktop has no place for our own button, so when a picture or PDF
  first appears in the newest turn, the gateway doesn't call the model and answers in Desktop's own message
  format: "**IO can't redact PDFs or pictures.** If you go on, the AI model (an outside company) sees all of
  facility_delivery_report.pdf, as it is. Reply **yes, I'm fine with this** to send it. Anything else keeps it
  out."
- **A reply starting with "yes"** sends it as it is from then on. The yes is kept per person in
  `workspace/attachments.json`: a picture by a hash of its bytes, an attached file by its path in Desktop's
  uploads folder (one per chat). Any other reply keeps it out of that chat (a note tells the model it wasn't
  shared); a "no" isn't kept, so attaching it again asks again.
- **Spreadsheets** read directly from the uploads folder are still withheld: they go through IO's review.
- Text read from a PDF still passes io's masking proxy, so values already in the person's vault are coded in it.
- **Found in Desktop:** Desktop puts a `system` message after the person's message, so "is it in the newest
  message?" missed the first picture and withheld it silently. The newest turn is now the last user or assistant
  message. Test 05 covers it.
- Tests 05 and 06 rewritten: warning without a model call (streamed and not), yes sends it and is remembered, no
  keeps it out, attaching again asks again, a PDF read from uploads, spreadsheets still withheld. 23 pass.

## Checked in Desktop (`e2e`, through `silo.idli.cc`)
- io benchmark `facility_delivery_report.pdf` attached, "What is the main finding?": the model asked to read it,
  IO answered with the warning (shot 135). "yes, I'm fine with this": answered in 16 s, Nalanda 70→79% and
  Kishanganj 50→60% as in the benchmark answer, but "9–10 points each" is wrong for Purnia (+11): a model slip
  (shot 136).
- A screenshot attached: the warning before any model call (137). "no, keep it out": no picture sent, the model
  carried on without it (138). Same picture in a new chat: asked again; "yes": sent (1 image block) and described
  correctly (139).
- The same PDF in a new chat is asked about again (each chat has its own uploads copy).

## Not touched
silo, Cloudflare, Docker Hub. Nothing pushed. The live gateway was restarted with this.
