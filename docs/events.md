# Running lockstock at an event

**Status, 2026-12-01: this is the latest plan for installing at events, and this doc is the authority on it.**
The whole path was run in stock Claude Desktop on the DGX (Linux arm64). That covers a fresh install, the config
file, the hosted IO tools, the drop page and a correct answer. **Mac and Windows are not tested yet**: the steps for
them below come from Anthropic's documentation for the same app. What each step rests on is under "What is proven".

## The idea

A participant installs **stock Claude Desktop** and loads **one file** that we give them. They don't need a
terminal, Python, an Anthropic account or admin rights (Windows may ask for admin approval to install the app
itself). The file points Desktop at IO:
- **The model** goes through the IO gateway. The gateway checks the person's key, hides private values and
  keeps to their budget.
- **IO's tools** are a hosted MCP on IO, so nothing else is installed on the laptop.

People don't attach spreadsheets in Claude. Claude gives them a private link; they drop the file on that page,
tick what to hide, and come back. IO keeps the file; the model only ever sees codes in the hidden columns.

## For participants (Mac and Windows)

You need the app and your own `io-<your name>.json` file from the organisers. Keep the file to yourself: it
holds your key.

1. **Install Claude** from [claude.com/download](https://claude.com/download) and open it. Don't sign in.
   On Windows, approve the administrator prompt if one appears.
2. **Turn on developer mode.** Mac: menu bar **Help → Troubleshooting → Enable Developer Mode… → Enable**.
   Windows: **☰** (top left of the Claude window) **→ Help → Troubleshooting → Enable Developer Mode… → Enable**.
3. **Load your file.** **Developer → Configure Third-Party Inference…**. At the top right, click **Default ▾ →
   Import configuration…**, choose your `io-<your name>.json`, then **Apply Changes** and **Relaunch**.
4. **Click Continue** on "Claude is set up to run through a custom inference gateway… No Claude.ai account
   needed."
5. **Ask about your data**, e.g. "I have our 2025 applicants spreadsheet. Which cities have the most applicants?"
   Claude gives you a link. Open it, **drop your file in**, tick the columns to hide (we suggest some), click
   **Share with codes**, go back to Claude and say **done**.

You'll see real names in Claude's answers. The AI model saw codes such as `NAME_001`; IO swaps them back on your
screen. Ask for a dashboard and Claude publishes it as a private IO link that opens in a browser, even with Claude
closed.

## For organisers

Before the event:
1. **Give the gateway an https address.** People's laptops can't reach `127.0.0.1`, and Desktop wants https for
   a remote MCP. Run the gateway behind the Cloudflare tunnel that already serves `privacy.idli.cc`, under a new
   hostname (say `io.idli.cc`). Start it with that address:
   `LOCKSTOCK_PUBLIC_URL=https://io.idli.cc gateway/ctl.sh start`. Config files, review links and dashboard links
   are all built from this address. **Not done yet: it's the owner's call.**
2. **Make one file per participant:**
   `../io/desktop/.venv/bin/python -I gateway/gateway.py event-config asha --budget-usd 3 --out io-asha.json`.
   Each file has the person's own key, their budget and their MCP link. Hand each file only to its person (USB
   stick, or a direct message). Anyone with the file can spend that budget.
3. **Choose the model.** By default Desktop's two names (`anthropic/claude-sonnet-5.5`, `anthropic/claude-haiku-5.5`)
   go to those Claude models on idli-remote. To serve them from an open-weights model instead, start the gateway
   with `LOCKSTOCK_ROUTES='{"anthropic/claude-sonnet-5.5": "deepseek/deepseek-v4.1-flash"}'`. Desktop's menu
   keeps showing the Claude name, whichever model answers; tell people which model they are really using.
4. **Bring sample data.** `../io/simulations/*/data/` has 18 synthetic files that all load (lila-scholarships,
   asha-kiran, krishi-jal-vikas, sunrise-shiksha, …).

On the day: watch `~/lockstock-data/<person>/gateway.jsonl` (calls) and `usage.jsonl` (spend) per person.
`gateway/ctl.sh restart` is safe; Desktop retries its request.

## What is proven, and what isn't

| Step | State | Evidence |
|---|---|---|
| Fresh install, then Help → Troubleshooting → Enable Developer Mode | **Seen** on Linux. Mac and Windows from Anthropic's docs. | [70](shots/70-fresh.png), [73](shots/73-troubleshooting.png), [74](shots/74-devmode.png) |
| Developer → Configure Third-Party Inference → Import configuration | **Menu seen.** The file dialog itself didn't hand over the file on this headless test machine (its desktop portal can't mount). I put the same file where an import puts it, and Desktop accepted it on relaunch. **The click-through import needs one test on a real Mac or PC.** | [77](shots/77-developer.png), [79](shots/79-picker.png), [83](shots/83-after-library.png) |
| No account needed; key, models and IO tools from the one file | **Seen.** | [83](shots/83-after-library.png), [84](shots/84-home.png) |
| Claude asks for the file through IO and shows a real link | **Seen.** | [85](shots/85-add-file-link.png), [86](shots/86-click-link.png) |
| Drop page, then review, then share | **Seen** (choosing the file in a browser driven by `tests/desktop/drop_and_share.py`). Dragging a file by hand isn't tested. | [88](shots/88-drop-page.png), [89](shots/89-drop-review.png), [90](shots/90-drop-shared.png) |
| Correct answer, private values kept back | **Seen.** 200 applicants, 8 cities tied at 25, all averages match the file. 0 of 600 names, phones and emails reached the model. | [93](shots/93-event-answer.png) |
| Remote MCP over plain http | Only on `127.0.0.1`. Use https for the event. | |
| Mac, Windows | **Not tested.** | |

## Known rough edges

- **Developer mode** is the only way into the setup window without IT tools. Anthropic warns "Only enable this if
  you know what you're doing". Say so to people, and tell them they can turn it off afterwards (Developer → Open
  Developer Config File, set `allowDevTools` to `false`).
- **The link doesn't always open by itself.** Desktop asks "Open external link"; on this test machine the browser
  didn't open, so I pasted the link. On a normal laptop the default browser should open: not verified.
- **Attaching a file in Claude does nothing useful**: Desktop only sends the model the file's path. The gateway
  withholds any local read of it and tells Claude to give the person the drop link instead.
- **First request after a big file is slow.** A 200-row file adds ~600 private values, and io's matching of the
  ~21k-character system prompt against them takes ~5 seconds, once (it is cached after that). Before today's fix
  in io it took minutes.
- **Large vaults.** Each person's values build up over every file they share. Very large shares (thousands of
  values) will slow the first request after each new file. Not measured beyond 6,341 values.

## The other ways to set Desktop up (not for events)

- **IT-managed:** the same keys as a macOS configuration profile, a Windows registry policy or
  `/etc/claude-desktop/managed-settings.json` on Linux ([desktop/managed-settings.json](../desktop/managed-settings.json)
  uses the local MCP, `mcp/io_mcp.py`, which needs Python on the computer). Managed settings override an imported
  file.
- **Bootstrap URL:** Desktop can fetch its whole config from an https address after a sign-in. That would let
  people paste one link instead of loading a file, but it still starts in the same setup window. Not tried.
