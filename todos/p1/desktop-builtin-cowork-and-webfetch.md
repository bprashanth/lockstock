# P1: Desktop built-in Cowork / folder access and WebFetch tools surprise users

**Seen:** 2026-12-08 live testing with `mistralai/ministral-3b-2512` on Claude Desktop (2 separate screenshots):
1. After an `io_read` failure, the model triggered Claude Desktop's built-in local folder prompt:
   `"Claude would like to Cowork in a folder"` (`Decline` / `Choose folder`), surprising the user and attempting to
   bypass IO by reading spreadsheets directly from local disk.
2. When building a dashboard, the model tried to fetch `Chart.js` from an external CDN using Desktop's built-in web
   tool, triggering Desktop's scary banner:
   `"Your inference configuration blocks this website. Add it to Allowed egress hosts in Setup."` (`Open Setup`).

**Root cause:**
- `event_config()` in `gateway/gateway.py` only disables `['Bash']` in `disabledBuiltinTools`, and `WITHHELD_TOOLS` in
  `gateway/gateway.py` only strips file-read/edit tools (`Read`, `Write`, `Edit`, `Glob`, `Grep`, `NotebookEdit`,
  `Bash`).
- Desktop's built-in web tools (`WebFetch`, `WebSearch`) and folder/Cowork request tools are still offered in the
  `tools` array sent to the model.

**Directions to fix (after Proposal 05):**
1. Inspect a real Desktop wire payload's `tools` list to capture exact tool names for Cowork / folder-picker /
   `WebFetch` / `WebSearch`.
2. Add them to `WITHHELD_TOOLS` in `gateway/gateway.py` (immediate effect for all existing users without re-importing
   JSON configs) and to `disabledBuiltinTools` in `event_config()` for newly issued configs.
3. Add a unit test verifying those built-in tools are stripped before reaching upstream.
