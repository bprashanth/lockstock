# Where the folder ends

28 December 2026 · Proposed instructor guide · [Product comparisons](unification.md) · [Six classes](course.md)

## Three questions before building anything

1. **Can we rebuild the answer tomorrow from the same evidence and decisions?** If so, try a folder and a mini. A monthly utilisation report is a good candidate.
2. **Is the missing capability a specialised observation or transformation?** Add a model or tool with a review step. A speech recogniser can propose a transcript. The team decides what it means.
3. **Must someone enforce a rule before accepting work, stay awake, protect different users' records or change the world outside the folder?** Give that responsibility to a running service. This applies even to a single user sending one newsletter.

A single workflow can use all three. Ask what would happen if the laptop closed, the folder synced twice or the newest file arrived tomorrow. If the answer is merely a delayed report, a folder may be fine. If it means two messages, a missed urgent handoff or unauthorised disclosure, stop at an approved draft.

## A folder that tolerates disagreement

Call this **conflict-tolerant** until tested. Dropbox and Drive Desktop move files. Two people editing one workbook can still disagree, overwrite or produce conflict copies.

- Separate private inputs, review material and approved outputs by actual access rights. Keep secrets and provider credentials outside synced folders.
- Each contributor adds one uniquely named observation per event. Include stable event and subject IDs, source, occurrence and recording times. Keep corrections as new records pointing to the old ones, subject to retention and deletion requirements.
- Models propose rows. Save accepted extractions, rule versions and adjudications so an exact rebuild need not call the model again. Duplicate ID and identical content counts once. Different content under the same ID goes to review. Competing claims on the same subject stay visible until resolved.
- One designated publisher builds the dated workbook and mini from an identified input set. Missing expected sources mean incomplete coverage. Record the cutoff and version. Never take file modification time as the ruling.
- Test two devices offline, then synchronise in both orders with duplicate and late evidence. Compare accepted rows, unresolved disputes and totals. Keep a regression example for every difference.

### How chat works across minis

Give each mini a companion table and a short description of what one row means. A common index records the owner, audience, period, stable keys, definition, source version and freshness. Ask questions against the approved data beneath the page. Reading HTML risks losing filters, definitions and history.

**Available rehearsal.** For one authorised audience, combine four approved extracts as separate tabs in one workbook. Use [Lockstock's tools](../../gateway/hosted_mcp.py) through the browser or configured Desktop to query the dataset with DuckDB and publish a private page. Keep internal notes and public extracts in separate datasets. An offline HTML export needs its own embedded, audience-safe data. A hosted link can depend on the server.

**Still to build.** Automatic discovery across folders, permission-aware joins across minis, fresh version selection and execution of folder skills from browser chat. A configured Desktop chat is different from the [Code-mode Witness rehearsal](../../docs/witness-lab-participant-test-guide.md). A private link alone cannot make an export safe to redistribute. Use a separate release review for every audience. Do not send private work to a cloud fallback by default.

## Specialist course A · Add a model

Give the tutor one repeatable exercise. Replace a manual observation with a model proposal. Keep the rest of the workflow unchanged. Supply labelled examples, ambiguous cases, a way to abstain and a manual fallback. Record input reference, model version, output, uncertainty, elapsed time and human correction.

| Component | Where it plugs in | Pass condition for the exercise |
|---|---|---|
| Whisper or another speech recogniser | Before the Clerk, or called by a Journalist skill on a selected recording | Reviewer can replay the disputed time span and correct a name, amount or negation. |
| Species identifier | At photo intake or on demand for an uncertain record | An unfamiliar or ambiguous animal can remain unknown. A specialist can correct it without losing the original observation. |
| Face blurring | After story selection and before public preview | A missed face, including one in a later video frame, blocks release on review. Inspect other identifying details and permission separately. Keep originals restricted. |

Measure the cost of correcting errors as well as speed. A model reused across workflows is a candidate shared box service. A specialised model alone seldom requires rebuilding an entire departmental app.

## Specialist course B · Connect systems that act

**Worked example — an animal helpline.** Each service owns a different fact. Only the minimum approved information moves across a boundary.

| Step | Authority | What the next step gets |
|---|---|---|
| Answer a call | Telephony service owns call ID and connection status | Call reference and approved recording pointer. The human urgent-response route remains available even if transcription fails. |
| Document the call | Transcription and review workspace owns the draft and corrections | Reviewed observation with call ID, uncertainty and a proposed link to a case. |
| Open or update a case | Case service owns case ID, disposition, priority and assigned staff | A confirmed case reference and one approved request to contact a vet. Two calls can concern the same case. |
| Reach a vet | Messaging service owns recipient routing, provider message ID and delivery receipts | Delivery, reply and explicit acceptance are distinct events. A designated coordinator owns escalation when nobody accepts. |
| Resolve and learn | Case owner confirms resolution. Analytics reads approved, minimised extracts. | Closure evidence, unresolved queue and time to acceptance. A delivery receipt cannot close a case. |

Use one shared case reference after matching, plus distinct call, request and message IDs. Each handoff carries its source, version, timestamp and allowed recipient. A request has a stable ID across retries. Save the provider receipt. If the outcome is unknown, reconcile before resending. A human handles unresolved ambiguity. Rebuilding history never sends anything.

**Final exercise.** Disconnect messaging just after the provider accepts a request. Deliver the same receipt twice, then a late transcript correction. The class passes if the case stays visible, nobody is contacted twice, a human sees the uncertainty and the eventual report counts one case. A timed escalation must run even if the folder is closed.

For the first pilot, use a simulated outbox and a person at each handoff. Build an integration only after the team can say which fact each service owns and what failure it must survive.
