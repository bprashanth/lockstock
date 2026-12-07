# From stock Desktop to benchmarked privacy and a browser Web UI

Between 2026-12-02 and 12-07, Lockstock moved from a single-user proof of concept to something tested across hundreds
of real NGO spreadsheets, packaged standalone, and usable from any browser without installing Claude Desktop.
[Opening chapter](2026-12-01-stock-desktop-opening.md), [chronology](../chronology/),
[current handoff](../handoff/2026-12-07-web-app-and-current-state.md).

## What real files broke first

The first real tester session on 12-02 exposed what clean fixtures hid: a real person's workspace accumulates many
files, wide spreadsheets, mixed languages, and messy tables.

- **A single global vault hurt accuracy and speed.** Hidden words from last week's workbook leaked into today's chat
  matching, turning ordinary words into false codes and stalling requests. Scoping the chat vault to the active upload
  collection, switching to a first-word index (`KnownIndex`), and recording masked assistant text and tool inputs in an
  immutable ledger brought a 40-minute 18-sheet stress run down to under a minute.
- **Over-hiding broke analysis as badly as under-hiding broke privacy.** Hiding every quasi-identifier by default
  stripped out villages, dates, and counts people actually needed to ask about. Splitting columns into three classes
  (direct identifiers hidden with codes, coordinates blurred with a 0.5-2 km donut or synthetic range, other
  quasi-identifiers shown with a one-click hide hint on the Review page) gave people clear defaults without guessing
  blindly.
- **Real spreadsheets are not neat rectangles.** A 404-column field workbook (`lipok.xlsx`) hid totals and split tables
  underneath the main rows, turning 65 numeric columns into text so SQL `SUM` failed and the model burned 67 queries.
  Cleaning digit-free stray labels (`NA`, `-`, `seed`) in SQL, dropping repeated header rows, reading Excel formulas for
  `io_read`, and surfacing guessed bottom blocks as confirmable tabs on the Review page solved it cleanly.

## Proving it on real scale

Instead of fixing one file at a time, an adaptive benchmark (`bench/`) ran across 344 distinct real workbook layouts,
150 adversarial synthetic workbooks, and the 64-question `idli-bench` suite:

- Real corpus failures dropped from **82 to 13** (11 timing-only, **0 leaks**, **0 coded identifiers**).
- Linked-sheet joins on hidden keys matched **51/51** (including canonical phone/ID formatting across `+91`, leading
  zeros, and spaces).
- Live DeepSeek chats passed **48/49** single-turn and **25/25** two-turn questions with **0 of 3,321** hidden values on
  the wire, and `idli-bench` showed no accuracy penalty from privacy coding above normal run-to-run variance.

## Closing the two deployment gaps

By 12-07 two practical gaps remained before handing Lockstock to a wider group:

1. **Cross-repo coupling:** Lockstock still imported its privacy engine from a sibling `../io` checkout. We cleaned and
   pushed both repos and vendored the 11 shared privacy modules into `lockstock/lib/`, making `lockstock` standalone
   while keeping `IO_DESKTOP` as an optional override.
2. **Intel Macs and zero-install users:** Stock Claude Desktop is still great where it installs cleanly, but Intel Mac
   and Chromebook users could not run it. Since everything except the chat box already lived on
   `https://silo.idli.cc/lockstock`, we added a dark-mode browser Web UI at `https://silo.idli.cc/lockstock/app`.

## What the browser flow looks like now

- **No install, same invite file:** A person opens `https://silo.idli.cc/lockstock/app` and drops the exact same
  `io-<name>.json` config file used for Desktop. The browser extracts the key, sets an `HttpOnly; SameSite=Strict`
  cookie scoped to `/lockstock/app`, and opens their workspace.
- **No tab juggling:** Dropping a spreadsheet opens the familiar dark Review grid right over the chat in a modal;
  clicking `Share with codes` or `Update choices` closes it and returns to chat.
- **One-click privacy checks:** If a typed message has an ambiguous surname or near-match to a hidden value, IO pauses
  before calling the model and shows inline buttons (`Pick <Full Name>`, `Hide with code`, `Send as written`) instead of
  a back-and-forth text warning.
- **Dashboards beside chat:** Published minis open directly in a docked right-hand split pane (`frame-ancestors 'self'`)
  with real values restored only inside the person's browser, alongside downloadable real-value Excel exports.

Every turn from `/app` still routes through the gateway's own `/v1/messages` proxy and `hosted_mcp` tools, so there is
still only one privacy boundary to reason about, whether a person uses Claude Desktop or a browser.
