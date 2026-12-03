# Stock Claude Desktop with IO behind it: what works (POC, 2026-11-30 to 12-01)

*Updated 2026-12-01 afternoon: IO is on a public https address behind Cloudflare, and three more fixes. See
"Changes on 12-01" at the end of the summary.*

The question from [.prompts/v0_claude_desktop.md](../.prompts/v0_claude_desktop.md): can an NGO person use stock
Claude Desktop, with no Claude account, while IO decides what the model may see?

**Yes, for the main journey, tested by hand on the DGX:**
1. Install the stock app.
2. It opens with no account.
3. Attach a spreadsheet and review what is shared in the browser.
4. Ask questions and see real names.
5. Ask for a dashboard, refine it five times, and open it as an IO mini with Claude closed.

Across 46 requests that left the gateway, no real name, phone number, household ID, village or secret link went
out. The audit ran over 130 values from the two test files; the method is under "How privacy was checked".

Everything ran on synthetic data. Screenshots are in [shots/](shots/).

Changes on 12-01:
- **Events need only Desktop and one file.** The person imports a config file through Desktop's own setup window.
  IO's tools now run on IO as a hosted MCP, so the laptop needs no Python. Files go in through a private drop
  page in the browser. The whole path was run on a fresh Desktop with a 200-row file: correct answer, and 0 of 600
  private values left the gateway. Steps and gaps are in [events.md](events.md), the authority for installing at
  events.
- **Any model can answer.** Desktop's menu only lists Claude names, but the gateway decides which model serves
  each name. DeepSeek V4.1 Flash answered a full file question correctly in Desktop. See "Other models" below.
- **Two fixes.** Open-weights reasoning came back unmasked (fixed in the gateway). io's fuzzy matching took
  minutes once a vault held a few hundred values (fixed in io, same results, ~10× faster).
- **Afternoon: a public address.** IO now answers at `https://silo.idli.cc/lockstock`, behind its own Cloudflare
  Access apps (see "On the public address" below). Desktop sends the Cloudflare token from the same imported file.
  A fresh Desktop on DeepSeek V4.1 Flash, through Cloudflare, did a 3-tab, 320-row school file:
  - the answer was right (1B, 114.29, 21 students; [103](shots/103-cf-answer.png));
  - the dashboard matched the file on all 14 classes and the 10 lowest students
    ([105](shots/105-cf-dashboard.png));
  - the Excel export was right;
  - 0 of 1,197 names, parent names, phones and Aadhaar numbers reached the model, across 18 requests.

  It cost about 1.3 US cents.
- **Three fixes found by that run** (all general, all with tests):
  1. **A stacked table's header row was coded as names.** The sheet's second table, shifted one column left, put
     "Class" in the hidden name column, so "Class" went out as `NAME_558`, column name included, and the model
     couldn't name the column ([101](shots/101-cf-heading-bug.png)). Fixed in io: a row where two or more cells
     are the sheet's column names is a header row.
  2. **Dashboards and exports stopped at 200 rows**, the model's per-query limit. They are the person's data, so
     they now get every row. Before the fix, the dashboard drew wrong averages from 200 of 320 students.
  3. **Cloudflare cached an Excel export** (it caches `.xlsx` by default) and served it after its link was
     rotated. Exports now say `no-store`, like every other IO page.

  `io_publish` also had an unclear description of the data file's shape, which DeepSeek misread for a
  multi-tab file; it is now explicit.

## How it fits together

```
Person's computer                                   IO (the DGX for this POC)               Outside
┌──────────────────────────────┐                    ┌──────────────────────────────┐
│ Stock Claude Desktop (3P)    │  /v1/messages      │ IO gateway  gateway/gateway.py│  codes    idli-remote
│  chat, local agent, tools ───┼───────────────────▶│  IO key check, budget, notes  ├────────▶ (Claude models)
│                              │◀── real values ────│  io masking proxy (ccproxy)   │◀────────
│ IO tools: hosted MCP ────────┼── /mcp/<secret> ──▶│ IO service  gateway/ioservice │
│  (or local mcp/io_mcp.py)    │                    │  files, vault, drop + review  │
│                              │                    │  pages, DuckDB, minis, exports│
└──────────────────────────────┘                    └──────────────────────────────┘
        browser ◀──── drop page, review page, minis, exports (secret links) ────┘
```

The first runs used a local MCP (`mcp/io_mcp.py`), which reads the attached file and needs Python on the computer.
For events, the same tools run on IO (`gateway/hosted_mcp.py`) and the person drops the file on IO's page.

- **Desktop config** is one root-owned file, [desktop/managed-settings.json](../desktop/managed-settings.json),
  installed at `/etc/claude-desktop/managed-settings.json`. It sets the gateway, the models and the IO MCP; turns
  off Code, telemetry and the shell tool; and points at a credential helper that reads the person's IO key.
- **The gateway** checks the IO key, swaps in the idli-remote key, and adds a short note telling the model what
  codes are. It removes screenshot tools and withholds any local read of an attached spreadsheet (those go
  through IO's review). A picture or PDF is sent as it is only after the person answers IO's warning in the chat
  with "yes, I'm fine with this" (since 2026-12-01; before, they were always withheld). Then it
  hands the request to io's masking proxy (`io/desktop/lib/ccproxy.py`, imported, not copied). The proxy does the
  masking, the streamed restore and the refusal when a known value would still leave.
- **The IO service** keeps the original files and the vault, using io's `privacy.py` for suggestions, codes and the
  session vault. It also serves the consent page, the coded query engine, minis and Excel exports.
- **IO's tools.** The hosted MCP has six tools: `io_add_file` (a drop link), `io_files`, `io_read`, `io_execute`,
  `io_publish` and `io_export`. The local one has `io_open(path)` in place of the first two.

## Phase 0: what stock Desktop supports

Desktop 6.28899.6 (arm64 .deb), local agent `claude-cli 2.1.330`. "Docs" means only Anthropic's documentation
says so. "Seen" means I saw it happen here.

| # | Question | Answer |
|---|---|---|
| 1 | Fresh install with no Anthropic account? | **Yes, seen.** "Your organization has set up Claude to run through a custom inference gateway. No Claude.ai account needed." ([11](shots/11-welcome-no-account.png), [13](shots/13-home-gateway.png)) |
| 2 | IO-issued key? | **Yes, seen.** `inferenceCredentialKind: helper-script` runs `desktop/io-key-helper`, which prints the key from `~/.config/lockstock/io.key`. The gateway stores only SHA-256 digests of keys. Unknown keys get 401. |
| 3 | Central provisioning of URL, models, MCP? | **Yes, seen**, from one managed file. Docs: the same keys work as a macOS plist or Windows registry policy (not tried). `managedMcpServers` connected the IO MCP with 5 tools and no user action. `defaultState` was logged as "not a recognized sub-key" in this version. |
| 4 | Chat only, unwanted tools off? | **Partly.** `isClaudeCodeForDesktopEnabled: false` removed Code (seen). `disabledBuiltinTools: ["Bash"]` is set. There is no chat-only key (docs): `desktopHome` turns Chat and Cowork on or off together. Chat still offers WebSearch, web_fetch, and the plugin and connector search tools. |
| 5 | Streaming? | **Yes, seen.** Answers stream through the gateway. Codes split across chunks are restored. |
| 6 | HTML artifacts? | **Yes, seen.** Created in the side panel and interactive ([51](shots/51-artifact-open.png)), with Download as PDF. They show codes, not real values ([54](shots/54-native-artifact-codes.png)); see below. |
| 7 | "Install as app" without an account? | **Not available here.** It is not in the artifact menu on Linux ([52](shots/52-artifact-menu.png)). Docs: Mac and Windows only, and it needs a signed-in Claude account. Not tested on Mac or Windows. |
| 8 | Installed-artifact AI calls through our gateway? | Not testable, since there's no install (7). |
| 9 | Traffic that bypasses the gateway? | **Seen, during chat turns: none.** Desktop's whole process tree was sampled every 0.5 s through a turn: the only connection was its agent to the gateway. At launch, from its logs, it fetches the model catalog and skills from `downloads.claude.ai`. Docs list more (updates, telemetry): telemetry and auto-update were off here. |
| 10 | Licensing, commercial terms? | **Not checked: the owner needs to read the terms.** Gateway mode is documented for organisations. Whether IO may offer it to NGOs, and on which terms, is a legal question I didn't try to answer. |

Two findings that shape the design:
- **Only Claude names appear in the picker, but any model can answer.** Desktop drops IDs it can't match to a
  Claude model, even with `behavesAs` ("is not an Anthropic model and was removed from the list"). The gateway
  picks the model behind each name (`LOCKSTOCK_ROUTES`). See "Other models".
- **Chat mode is the Agent SDK running on the person's computer**, with local tools (Read, Write, Edit, Glob,
  WebSearch, web_fetch, artifact tools, skills). Each request carries a ~21k-token system prompt and 20 tools. The
  prompt cache makes that cheap after the first turn.

## Phase 1: what happens to an attached spreadsheet

Seen on the wire ([19](shots/19-xlsx-answer.png)):
- Desktop copies the attachment into a local `uploads/` folder. The message carries **only its path**
  (`<uploaded_files><file_path>…`). Neither the file nor its contents go to the gateway.
- Claude then tried its local `Read` tool, which refused the binary .xlsx. It loaded the xlsx skill, but had no
  shell to run it, and told the person it couldn't open the file.
- A CSV would be readable by `Read`. Its contents would then go out as a tool result, where io's proxy only codes
  values it already knows. **This is the main leak path, so the gateway now fails closed on it:** any local read of
  a file under `uploads/` has its result replaced with "use io_open" (test 06).
- Docs: on a computer that can run the Cowork VM, Chat turns on "advanced file analysis" by itself. Claude would
  then parse the file in a sandbox and send its contents out the same way. That is why the managed config
  disables the shell tool (`disabledBuiltinTools: ["Bash"]`).
- Images and screenshots can't be masked. The gateway removes the `screenshot_artifact` and
  `screenshot_file_preview` tools. A picture or PDF the person attaches gets IO's warning in the chat first ("IO
  can't redact PDFs or pictures… Reply yes, I'm fine with this to send it"); only a yes sends it, as it is.

So the reliable place to intercept is not the attachment itself. It is the IO MCP, which Claude calls with the
path. Claude did call it on its own for both the .xlsx and the .csv ([23](shots/23-io-open.png)), but that is the
model's choice. The enforced boundary is the gateway's withholding rule.

## The journey, as tested in Desktop

| Scenario | Result | Evidence |
|---|---|---|
| 1. Private Q&A | **Works.** Attach .xlsx, then `io_open` opens the review page and waits. The person approves. Claude answers with real names, villages and phones, and the answer is right, including a three-way tie. | [24](shots/24-consent-review.png), [25](shots/25-consent-bottom.png), [27](shots/27-answer.png) |
| 2. Multi-turn | **Works.** Names and a village the person typed went out as `NAME_005` and `PLACE_003`. Claude's SQL used codes. Both answers were checked against the file. Earlier answers, shown with real names, went out coded again. | [28](shots/28-followup.png) |
| 3. Dashboard | **Works.** Claude built it from codes only and published it as a mini that loads real rows live from IO. | [29](shots/29-dashboard.png), [39](shots/39-mini-v5.png) |
| 4. Five refinements | **Works.** v1 to v5 at the same link: fix, ward chart, widow filter and highlight, sort, title and footer. The privacy check stayed clean throughout. | [34](shots/34-round1.png), [39](shots/39-mini-v5.png) |
| 5. Private numbers | **Built and tested automatically, not in Desktop.** If the person hides a numeric column, the model's copy holds synthetic numbers of the same shape, so its code runs. Not one real income reached it. The same SQL run for the person gave the exact real averages. | test 14 |
| 6. Excel file | **Works.** `io_export` gave the person a real-value .xlsx (11 Velhe households, checked against the file). The model got only a link code. | [48](shots/48-export.png) |
| 7. Mini without Claude | **Works** with Desktop fully closed ([49](shots/49-mini-desktop-closed.png)). The mini serves a manifest, an icon and a network-only service worker, so it can be installed. **Installing it needs a phone or Chrome: not verified.** | |
| 8. Escape tests | Mostly automated; see "Privacy" below. | `tests/test_gateway.py` |
| 9. New-user setup | See "Setup" below. | |

Two bugs found by checking answers against the file:
- **Mixed number formats.** A fifth of the incomes are text ("Rs 4,210"). Claude's first dashboard silently
  dropped them, and three village averages were wrong. It couldn't know: the five sample rows were all clean.
  General fix: `io_read` now reports, for every column, how many cells are numbers, text and blanks, with examples
  of the odd ones. After the person pointed it out, Claude fixed the page and all six village averages matched.
- **Shortened codes.** Claude once wrote "MVL-2025-1096, 010, 012", shortening `VALUE_010`, which can't be
  restored. The model note now says to write every code in full.

## The three restoration strategies (Phase 6)

| | A. Put real values back in output | B. Swap in the real data source | C. Synthetic data, then run on real |
|---|---|---|---|
| Where used | Chat text (gateway), mini HTML (served), export titles | Minis fetch `./data/<dataset>.json` with real rows | Hidden numeric columns; exports run the model's SQL on the original |
| Correct | Yes, for codes written in full | Yes (all dashboard figures checked) | Yes (test 14, exact averages) |
| Private | The model never holds real values | Same, and the page holds no data at rest | Same, including the numbers themselves |
| Fits generated apps | Breaks if the model mangles a code; real names inside JS strings with quotes are not escaped yet | Best fit: the app is written against a schema | Works with SQL; JS gets realistic test data |
| Main failure | Shortened codes; codes inside tool inputs stay codes (native artifacts) | Data-cleaning bugs the model can't see (fixed by column profiles) | The model might report a synthetic number as fact (it's told not to; nothing enforces it yet) |

The reusable pattern: **the model writes logic against a coded or synthetic schema, and IO binds real data only
where the person looks.** Native Desktop artifacts don't fit this pattern because they are built from tool inputs,
which keep codes so Claude's code stays consistent. Use minis for anything that needs real values.

## Other models (DeepSeek now, Sarvam later)

**Routing works; only the menu label is fixed.** Desktop asks for a Claude name, and `LOCKSTOCK_ROUTES` in the
gateway maps that name to the model that answers. With both names routed to DeepSeek V4.1 Flash on idli-remote,
DeepSeek handled the whole journey in Desktop:
- it called `io_open`;
- the person approved the file on the review page;
- it ran a query and answered "households per village" correctly (Velhe 11, Shirwal 9, Khandala 7, Bhor 6,
  Pimpalgaon 4, Ambegaon 3, all checked against the file).

The menu still says "claude-sonnet-5.5", so tell people which model is really answering.
([62](shots/62-deepseek-io-open.png), [65](shots/65-deepseek-answer.png), [66](shots/66-deepseek-retry.png))

What this turned up:
- **Unsigned reasoning came back unmasked (fixed).** DeepSeek returns its reasoning as `thinking` blocks with an
  empty signature. io's masker skips thinking blocks, since Claude's are signed and can't be edited. So
  DeepSeek's reasoning, restored with real names on the person's screen, went out again on the next turn, and
  io's leak check refused that turn (403). The gateway now drops unsigned thinking blocks from earlier turns:
  nothing can verify them, and no model needs its old reasoning back (test 15).
- **DeepSeek once invented a code.** It greeted a test user as "NAME_001" because the model note uses that as an
  example. This is harmless, but it shows that weaker models take the note literally.

**Sarvam (production).** Sarvam hosts open-weights models behind an OpenAI-style API. Their docs list
`/v2/chat/completions` with tool calling, and models including sarvam-105b, glm5.3, gemma4 and a DeepSeek V4
Flash build. They don't offer Sonnet, and they don't need to, given the routing above. Two pieces of work and one
unknown:
- **A format bridge.** Desktop speaks Anthropic's Messages API, and Sarvam doesn't. idli-remote speaks both, so
  DeepSeek needed no bridge. For Sarvam the gateway needs a bridge for messages, tool calls and streamed
  events. LiteLLM's proxy does this; we could also write our own. It can be tested without Desktop.
- **Auth.** Their docs disagree on whether the key goes in `api-subscription-key` or `Authorization: Bearer`.
  Test it with a real key.
- **Quality is the unknown.** Every Desktop request carries a ~21k-token system prompt and about 20 tools.
  DeepSeek coped on one multi-step question. sarvam-105b is untested.

## Privacy: what is covered, and what isn't

How privacy was checked: `tests/audit_wire.py` searches every body the gateway forwarded for each known private
value (names, phones, household IDs, villages, secret tokens). It prints only counts, never bodies. In the first
live session: 46 requests, 0 hits. On the event path (12-01): 10 requests, 0 of 600 values.
`tests/test_gateway.py` (16 tests, fake upstream and fake scanner, no internet) covers:
- refusal of unknown keys, and the upstream key swap;
- typed values coded, then restored across 3-character stream chunks;
- history coded again;
- a picture or PDF waits for the person's yes; screenshot tools withheld;
- a direct read of an attachment withheld;
- consent required before any query;
- `substr`, `length`, `upper` and `string_agg` on hidden columns, which return only code fragments because queries
  run on the coded copy;
- `COPY`, `read_csv('/etc/passwd')` and `DROP` refused;
- mini restore, its CSP, and its data route needing the link secret;
- secret links coded;
- export with real values, and path traversal blocked;
- budget returning 402;
- the MCP never passing a secret URL to the model;
- synthetic numbers;
- unsigned thinking dropped;
- the event config, hosted MCP and drop page, from file to coded query (test 16).

A design choice worth keeping: **the model's SQL runs on the coded copy, never the original.** My first version
ran it on the original and coded the results. That would have let `substr(name, 1, 1)` spell out a hidden name
one letter at a time.

A leak I found and fixed: **secret links passed through the model.** Each mini, export and review link carries a
secret, and Claude was shown it, so the provider saw a URL that opens real data. Now IO registers every secret
link in the vault as `LINK_001`: the model handles the code, and the person's screen shows the real link. The
exposed mini was deleted, and a fresh one has its own secret.

Not covered, or not proven:
- **Unknown names in free text** depend on the GLiNER scanner (privacy.idli.cc), which runs only on what the person
  types. In one curl test it missed a village ("Kasewadi"). Values in files are covered by the person's review,
  not by the scanner.
- **Tool inputs and the model's thinking keep codes.** The person sees codes in expanded tool calls, in the
  thinking summary and in native artifacts. That's correct for privacy, but rough for the person.
- **Other connectors.** WebSearch and web_fetch stay on. The model only knows codes, so it can only search codes,
  but nothing stops it fetching a URL the person pastes.
- **Inference from structure** (which village is poorest) is reasoning, not leakage. Codes don't stop it; that's
  accepted, as in io.
- **Minis:** the CSP blocks outside requests. Anyone holding the link sees real data, and links don't expire yet.
  There is no organisation sharing.
- **Consent wait:** `io_open` waits up to 4 minutes for the review. On this test display the browser didn't open
  by itself (the test Firefox ran with a custom profile). Claude then showed the person the review link, which
  worked ([44](shots/44-csv-timeout.png)). On a normal desktop the browser should open by itself: not verified.
- **The proxy and vault are io's code**, used as they are. Their known limits (io `docs/claude-masked-sandbox.md`)
  carry over. One fix went into io (`7a0b772e` on `acumen_v0`, not pushed):
  - **The problem:** fuzzy matching compared every phrase of a text with every known value. With one 200-row file
    (602 values), a single Desktop request took minutes, and the rest queued behind its lock. My earlier run of
    all 18 simulation files under one test user (6,341 values) made it worse.
  - **The fix:** candidates are now grouped by length and checked with cheap upper bounds first.
  - **Checked:** the same output as before on 41 test texts, and io's 106 privacy and proxy tests pass. The
    system prompt now takes 4.8 s instead of ~23 s, once per vault change, since io caches each string.

## On the public address

```
laptop: Claude Desktop ──https──> Cloudflare (silo.idli.cc) ──tunnel──> DGX router :8185 ──/lockstock/*──> gateway :8871
```

- **Two Cloudflare Access apps, separate from silo's:**
  - `silo.idli.cc/lockstock`: lockstock's own service token only.
  - `/lockstock/drop`, `/consent`, `/m`, `/x`: bypass. These pages open in a browser, which can't send the token,
    and each carries its own secret link.
- **Each person's file holds the IO key, their MCP link and the Cloudflare token.** Desktop sends the token on
  every model and MCP call (`inferenceCustomHeaders`, and `headers` on the MCP entry). Outsiders without it stop
  at Cloudflare.
- **Turning off the two apps, or revoking the token, shuts lockstock off without touching silo.**
- **Checked from outside:**
  - no token: 403 from Cloudflare;
  - token but no IO key: 401 from the gateway;
  - the four page paths answer without the token, and a wrong link gets 403/404.
- **One thing for the owner:** the lockstock token also opens silo's own routes (`/v1/version` answered with it).
  Silo's Access policy seems to accept any service token. Limiting it to silo's own token would keep the two
  apart.
- **The router rule is in io** (`muse_prefix_proxy.py`, `IDLI_LOCKSTOCK_URL`). The gateway strips the
  `/lockstock` prefix and still answers unprefixed on `127.0.0.1`.
- **Settings that must survive a restart** are in `~/.config/lockstock/gateway.env`: the public address, and the
  routes (both Claude names → DeepSeek V4.1 Flash today).

## Setup for a new person

**For events, see [events.md](events.md):** install the app, turn on developer mode, import one file, and
Continue. The rest of this section is the IT-managed path used first.

### IT-managed (Linux, as done first)

1. Add Anthropic's apt repository, then run `apt install claude-desktop` (4 commands, documented).
2. The admin installs `managed-settings.json` (one root-owned file).
3. The person's IO key goes in `~/.config/lockstock/io.key`. Today: `gateway.py issue-key NAME --out FILE`.
4. Open Claude, then click Continue.

The person sees two screens before they can chat: the welcome, then Continue. There's no sign-in.
- **Mac and Windows** use the same keys as a configuration profile or registry policy (docs), which an NGO's IT
  person or an IO installer would push. Not tested.
- **Friction to remove:** handing out the key file. A credential helper that pairs the computer on first launch,
  like `idli /pair`, would remove step 3.
- **Linux headless only:** Desktop needed a dbus session and an unlocked keyring, or the window froze on a keyring
  prompt (`tests/desktop/run-headless.sh`). A normal Linux desktop has both.

## Cost

This session used about **$1.08** of idli-remote for ~38 Sonnet 5.5 turns, mostly from the cache: 1.19M tokens
cache-read, 167k cache-written, 40k output. The gateway records usage per person (`usage.jsonl`) and returns 402
when the budget is spent. Haiku 5.5 is about 20 times cheaper, and Desktop already uses it for chat titles.

## The review page (12-01 evening)

The page where the person chooses what to hide now looks like io's review sheet, the one shown at the Pune event:
the file as a dark grid with column letters and row numbers, one tab per sheet, the suggested columns in orange
with the reason under the heading. A click on a column hides or shows it. **Preview** shows the first 100 rows
exactly as the model would get them: the same code path as the real thing (codes, made-up numbers for hidden
number columns, the text check on the other columns), on a scratch copy of the vault that is never saved (test 19).
A sheet laid out like one the person already reviewed (the same column names, io's `header_key`) starts with their
earlier choices instead of our suggestions (test 20). The same file again was already the same dataset: its id is a
hash of its bytes, so it keeps its approval and its codes. Shots 106-112.

## The owner's laptop run (12-01 evening)

A dashboard request on a 5,000-row camera-trap file took 6-8 minutes, and the result was confusing. The causes:
- each query re-coded the whole workbook (3 s each, 34 of them); it's now kept, at 0.12 s;
- a hidden one-letter value ("a") coded every "a" in Claude's own code, so its edits failed; fixed in io;
- DeepSeek wrote the page three times;
- the page was published to IO and also shown as a local file, which can't load its data. The gateway now withholds
  the file-writing tools.

The drop page now shows progress. Details: chronology 2026-12-01T1800.

## Benchmark runs in Desktop (12-01 night)

Three io benchmark cases (four turns each), the students file and the owner's camera-trap file ran in stock Desktop
through the public address. Every answer matched the benchmark's answers or the file, and no private value
reached the model. Four gateway slowdowns were found and fixed: an unchanged vault rewritten on every request,
the leak check recompiling patterns, repeated fuzzy-matching work, and a query per column. A 555 s turn is now
normal again, and the camera-trap dashboard went from 6-8 minutes to under 3. Cells are cited by their real Excel
address. Details: chronology 2026-12-01T1900; open questions in `todos/`.

## Not verified (needs a person or another machine)

- Mac and Windows following events.md word for word, and Install as app there with gateway mode. The owner did
  import a file on their laptop through the Cloudflare address (12-01): Desktop warned that
  `cf-access-client-secret` "looks like a credential", the import went through, and the flow worked.
- Sarvam: the format bridge, auth and model quality.
- Installing a mini on a phone, and opening it over a real hostname (it needs `https://`, as `privacy.idli.cc`
  already has through the tunnel).
- The review page opening by itself in a normal browser.
- Licensing.
- Scenario 5 typed through the Desktop UI (tested through the API only).
- A second person: keys, workspaces and vaults are per person in code, but only one person was used.

## Next steps

1. ~~Run the gateway on a public https address~~: done, `https://silo.idli.cc/lockstock` (12-01 afternoon).
2. A one-machine test on a real Mac and on a Windows PC, following events.md word for word.
3. Hand out config files without a USB stick: a per-event page that issues one file per person, or Desktop's
   bootstrap URL.
4. The Sarvam format bridge, then a scenario run on sarvam-105b.
5. Restore codes in Write tool inputs for `.html` files, so native artifacts can show real values on the person's
   own computer. This needs care with Edit.
6. Expiring and revocable mini links, and organisation sharing.

## What not to build

- Our own chat app or a fork of Claude. Stock Desktop did everything above.
- A second agent loop. Claude plus five MCP tools was enough.
- Our own artifact runtime inside Desktop. Minis served by IO already work without Claude.
- Our own model picker. Desktop shows Claude names, and the gateway decides what answers them; tell people which
  model is really answering.
- Attachment interception in the gateway. Attachments never reach it, so files go in through IO's drop page (or the local MCP).

## Files

- `gateway/gateway.py`: the gateway.
- `gateway/ioservice.py`: the IO service.
- `gateway/ctl.sh`: start and stop.
- `gateway/hosted_mcp.py`: IO's tools, hosted on IO (events).
- `mcp/io_mcp.py`: the same tools as a local MCP (needs Python).
- `desktop/`: `managed-settings.json` and `io-key-helper`, the IT-managed config.
- `tests/desktop/`: the headless harness (`run-headless.sh`, `drive.sh`, `round.sh`) and `drop_and_share.py`
  (acts as the person in a browser).
- `tests/`:
  - `test_gateway.py`: the tests;
  - `audit_wire.py`: the wire audit;
  - `make_fixture.py` and `fixtures/`: the synthetic data.
- Runtime state (not in Git): `~/lockstock-data/<person>/`, holding the workspace, vault, wire captures, usage
  and screenshots.
