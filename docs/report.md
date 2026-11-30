# Stock Claude Desktop with IO behind it: what works (POC, 2026-11-30 to 12-01)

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

## How it fits together

```
Person's computer                                   IO (the DGX for this POC)               Outside
┌──────────────────────────────┐                    ┌──────────────────────────────┐
│ Stock Claude Desktop (3P)    │  /v1/messages      │ IO gateway  gateway/gateway.py│  codes    idli-remote
│  chat, local agent, tools ───┼───────────────────▶│  IO key check, budget, notes  ├────────▶ (Claude models)
│                              │◀── real values ────│  io masking proxy (ccproxy)   │◀────────
│ IO MCP  mcp/io_mcp.py (stdio)│  /io/* + IO key    │ IO service  gateway/ioservice │
│  reads the attached file ────┼───────────────────▶│  files, vault, consent page,  │
│  opens the review page       │                    │  DuckDB, minis, exports       │
└──────────────────────────────┘                    └──────────────────────────────┘
        browser ◀──── consent page, minis, exports (secret links) ────┘
```

- **Desktop config** is one root-owned file, [desktop/managed-settings.json](../desktop/managed-settings.json),
  installed at `/etc/claude-desktop/managed-settings.json`. It sets the gateway, the models and the IO MCP; turns
  off Code, telemetry and the shell tool; and points at a credential helper that reads the person's IO key.
- **The gateway** checks the IO key, swaps in the idli-remote key, and adds a short note telling the model what
  codes are. It withholds images and screenshot tools, and withholds any local read of an attached file. Then it
  hands the request to io's masking proxy (`io/desktop/lib/ccproxy.py`, imported, not copied). The proxy does the
  masking, the streamed restore and the refusal when a known value would still leave.
- **The IO service** keeps the original files and the vault, using io's `privacy.py` for suggestions, codes and the
  session vault. It also serves the consent page, the coded query engine, minis and Excel exports.
- **The IO MCP** is a ~200-line stdio server with only the standard library. It runs on the person's computer
  because only it can read the attached file. It has five tools: `io_open`, `io_read`, `io_execute`,
  `io_publish`, `io_export`.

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
- **Only Claude models appear in the picker.** Desktop drops IDs it can't match to a Claude model, even with
  `behavesAs` ("is not an Anthropic model and was removed from the list"). DeepSeek can't be offered by its own
  name. I didn't disguise it under a Claude name. The gateway still accepts any model it lists, so this is a
  picker rule, not a routing limit.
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
- Images and screenshots can't be masked. The gateway replaces image and document blocks with a note, and removes
  the `screenshot_artifact` and `screenshot_file_preview` tools from what the model is offered.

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

## Privacy: what is covered, and what isn't

How privacy was checked: `tests/audit_wire.py` searches every body the gateway forwarded for each known private
value (names, phones, household IDs, villages, secret tokens). It prints only counts, never bodies. In the live
session: 46 requests, 0 hits. `tests/test_gateway.py` (14 tests, fake upstream and fake scanner, no internet)
covers:
- refusal of unknown keys, and the upstream key swap;
- typed values coded, then restored across 3-character stream chunks;
- history coded again;
- images and screenshot tools withheld;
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
- synthetic numbers.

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
  carry over.

## Setup for a new person (Linux, as done here)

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
  prompt (`desktop/run-headless.sh`). A normal Linux desktop has both.

## Cost

This session used about **$1.08** of idli-remote for ~38 Sonnet 5.5 turns, mostly from the cache: 1.19M tokens
cache-read, 167k cache-written, 40k output. The gateway records usage per person (`usage.jsonl`) and returns 402
when the budget is spent. Haiku 5.5 is about 20 times cheaper, and Desktop already uses it for chat titles.

## Not verified (needs a person or another machine)

- Mac and Windows, and Install as app there with gateway mode.
- Installing a mini on a phone, and opening it over a real hostname (it needs `https://`, as `privacy.idli.cc`
  already has through the tunnel).
- The review page opening by itself in a normal browser.
- Licensing.
- Scenario 5 typed through the Desktop UI (tested through the API only).
- A second person: keys, workspaces and vaults are per person in code, but only one person was used.

## Next steps

1. Run the gateway on IO's hostname behind the existing Cloudflare tunnel, and point `inferenceGatewayBaseUrl`
   at it.
2. Pairing instead of key files.
3. Restore codes in Write tool inputs for `.html` files, so native artifacts can show real values on the person's
   own computer. This needs care with Edit.
4. Expiring and revocable mini links, and organisation sharing.
5. A Mac test.

## What not to build

- Our own chat app or a fork of Claude. Stock Desktop did everything above.
- A second agent loop. Claude plus five MCP tools was enough.
- Our own artifact runtime inside Desktop. Minis served by IO already work without Claude.
- Tricks to put non-Claude models in the picker under Claude names.
- Attachment interception in the gateway. Attachments never reach it, so the MCP is the place.

## Files

- `gateway/gateway.py`: the gateway.
- `gateway/ioservice.py`: the IO service.
- `gateway/ctl.sh`: start and stop.
- `mcp/io_mcp.py`: the IO MCP.
- `desktop/`:
  - `managed-settings.json` and `io-key-helper`: Desktop's config and key helper;
  - `run-headless.sh`, `drive.sh` and `round.sh`: the headless test harness.
- `tests/`:
  - `test_gateway.py`: the tests;
  - `audit_wire.py`: the wire audit;
  - `make_fixture.py` and `fixtures/`: the synthetic data.
- Runtime state (not in Git): `~/lockstock-data/<person>/`, holding the workspace, vault, wire captures, usage
  and screenshots.
