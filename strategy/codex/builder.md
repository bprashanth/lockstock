# From a goal to an installed Witness mini

29 December 2026 · Design proposal for the first POC. No implementation yet. [Course](course.md) · [Earlier unification test](unification.md) · [Service boundaries](services.md)

**The builder's job is to negotiate what the person will actually record and what the app can honestly tell them in return.** Its output is a named phone app with a private working folder, editable rules and a repeatable review. Start with six months of gym progress. Prove the builder with a second, very different workflow.

## Start with the review the person wants

> **Person** I want to gain muscle over the next six months.
>
> **Builder** Imagine it's Sunday. What would you want to know before going back to the gym? How your usual lifts changed, whether you followed your plan, or how your appearance changed?
>
> **Person** Show me which lifts improved. I want to speak between sets. I can photograph machines, but I won't fill out a diary every day.
>
> **Builder** Try saying what you would normally say after a set. We'll use a made-up example. Do you repeat the same exercises and machines? What should happen when a number is unclear?
>
> **Person** “Same press as Tuesday. Forty for ten, ten, eight.” Ask only when it matters.
>
> **Builder** I'll keep a shortcut for that machine. If there are two possible presses, I'll show both. I can compare the same machine at the same load. Would you like optional private photos or meal notes? Should originals stay on the server, sync to Dropbox or be discarded after review?

This is a proposed conversation, not a record of preferences. Also ask about existing plans, available equipment, check-in frequency, units and what must never leave the private workspace, only as needed. Offer a name, icon, colour and home screen. The user can change these later.

**Show the week-six screen before asking them to install anything.** Rehearse two fake weeks, including a mistake. Let them remove a chart and see which capture requests disappear. If they decline to log portions, remove calorie totals. If they choose only photos, offer a dated comparison journal. The six-month goal stays visible, with a clear distinction between observed performance, optional measurements and self-assessment. No invented muscle-gain estimate.

## One builder, two inputs

- **Start from life.** Work backwards from Sunday's question to the smallest useful observations and how to collect them. Simulate two entries and a correction.
- **Start from software.** Inspect a relevant public project's entities, calculations, exceptions and tests. Ask which ones matter. A workout logger may distinguish weight per dumbbell from total load, or a warm-up from a working set. Use those as interview questions. Preserve a familiar screen only where it saves effort.
- **Converge on the same package.** A voice note, a photo with a caption and a repeat-last-set button can all create the same observation. Do not require a repository for a new workflow. If the user wants a faithful port of a complex interactive application, price and test that separately.

A frontier model may research public material and draft the package from an approved abstract brief and synthetic fixtures. Keep the initial personal conversation private by default. Show the exact brief before any external handoff. No private folder access, real media, secrets or session histories for the builder. Generated packages use a supported set of controls, operations and local services. Reject unsupported actions and unreviewed executable code. Only offer models the box can run, with a visible manual alternative.

## What gets installed

One stable PWA shell per named mini, served by a common runtime. The package determines what appears. The home screen can open straight into capture. Keep the dashboard as a regenerable snapshot and the capture/review controls live.

| In the mini folder | Responsibility |
|---|---|
| `app.yaml` | App identity, theme, input modes, allowed local capabilities, schedule and storage choices |
| `plan.md`, `schema.json` | Goal, chosen measures, units, reference lists, comparison rules and unknowns |
| `skills/` | Journalist, Clerk and Historian instructions with defined outputs |
| `tests/` | Synthetic examples, expected records, correction and refusal cases |
| `observations/`, `decisions/` | Accepted observations, source references, corrections and rule versions, each with stable IDs |
| `views/` | Rebuildable spreadsheet, summaries and static HTML dashboard |

The runtime owns authentication, isolated storage, local model routing, validation and retries. The phone sends to the authenticated mini endpoint. The endpoint selects that user's installed package and only its approved local models. The server enforces the boundary even if a skill asks otherwise. A missing model leaves an item pending or available for manual entry. No external fallback.

Dropbox is a separate storage choice. A mounted synced folder can copy material off the server. Offer a mode that syncs only the agreed records and dashboard, keeping raw audio, selfies and food photos in private storage or deleting them after review. Let the owner inspect what will sync. Protect derived records too. Keep credentials outside the folder. Install or update reviewed package versions explicitly. Dropping a file in a shared folder must not change which tools can run.

## A real gym interaction

1. Open **Six Months**. Tap the microphone. Say “Leg press, forty kilos, ten, ten, eight.” Optionally attach the machine photo to the same entry.
2. Local speech and vision turn evidence into a transcript and possible equipment label. The Clerk proposes one exercise, one unit and three sets. The photo alone cannot establish completed repetitions. A plate label that disagrees with the voice note triggers a choice.
3. The user sees **Leg press · 40 kg · 10 / 10 / 8** with Edit and Repeat. Save the entry once even when an upload retries. A later “last one was nine” attaches to a confirmed set and supersedes the previous value.
4. The Historian links comparable sessions and surfaces changes. Code computes totals from accepted rows. With last week's 10 / 9 / 8 at the same load and machine, this week's corrected 10 / 10 / 9 is 29 versus 27 reps. A different machine starts a separate comparison unless the owner says otherwise.
5. The Sunday mini shows that change, missing records, optional photo pairs and a question worth resolving. An unlogged day remains unknown. Food photos can support a meal journal without claiming precise quantities. Tapping a number opens its sources and correction history.

For redesign, the private runtime can generate a synthetic example of a recurring problem, such as confusing two machines. The owner reviews that example before the builder sees it. Preview the new rules against saved tests and existing data locally. Preserve past definitions and approvals. Show any changed history before applying it.

## What would make this a builder POC?

**First slice.** Online phone capture, one spoken entry plus optional image, a correction, history across two synthetic weeks, a named installable mini and a local weekly review. Use a button to run the review before adding scheduling. Run it in the gym for a week to learn which prompts people skip. Exclude automated nutrition estimates, coaching and arbitrary source-to-source app conversion.

**Transfer test.** Give the same builder a field manager's goal, “Tell me which planned villages still need a visit on Friday.” Supply a roster, a voice note and one photo. Require a different home screen, a distinct-site count, a duplicate visit and a late correction. Only the generated package may change. If shared code needs a gym or village branch, record exactly which general capability is missing.

**Pass conditions.** Both packages install independently, keep data separate, survive duplicate delivery and a rule change, and rebuild the checked result from accepted records without reinterpreting media. A local model outage never invokes an external provider. Verify routing with synthetic traffic before using personal data. Try a second form of capture and confirm the same record results. Measure time to log, corrections, abandoned prompts and whether the weekly review changes a decision.

## Existing pieces and gaps

- [Hosted minis](../../gateway/ioservice.py#L1693-L1729) already have per-mini manifests, icons, scoped access and a network-only service worker. Reuse the install flow. A static dashboard and offline recording are separate features. Use owner-authenticated sessions for private writes.
- [Witness recorder](../../experiments/witness-lab/exp8_stt_recorder.py) demonstrates browser recording and local transcription. Verify the target phone's audio format, camera, permissions and interrupted uploads.
- [Silo's client contract](https://github.com/bprashanth/silo/blob/a3a784c62be954f0b2037956b76b63d095319a4a/docs/clients.md) covers the CLI. Its [server bridge](https://github.com/bprashanth/silo/blob/a3a784c62be954f0b2037956b76b63d095319a4a/bridges/api/server.py#L67-L69) explicitly selects a local judge, while the [CLI default](https://github.com/bprashanth/silo/blob/a3a784c62be954f0b2037956b76b63d095319a4a/core/lib/idlicli.py#L2028) can be hosted. Pin and verify every runtime role. Private vision and running a mini's own skills need explicit integration.
- The goal interview, package validation, write endpoint, correction flow and second-app test are the main new work. This proposal does not assume that redirecting Lockstock chat to another model supplies them.
