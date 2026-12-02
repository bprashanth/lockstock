# Design notes: IO's tables, what the model sees, and when an agent is worth it

Answers to the owner's questions on 2026-12-01 and 2026-12-02. The code is `gateway/ioservice.py` (the IO service) and
`gateway/hosted_mcp.py` (the tools Claude sees).

## Why DuckDB, and why in memory

**Why SQL at all.** Without it the model would have to read every coded row in its context and count by reading.
A 5,000-row sheet is hundreds of thousands of tokens, and counting that way is unreliable. With SQL the model writes
`SELECT site, sum(count) … GROUP BY …`, IO runs it, and only the small result goes back. Dashboards with live real
numbers and Excel exports with real values also depend on IO holding the data and running the queries.

**Why in memory, a new connection per query** (`Workspace.query`):
- **No database file.** Nothing private lands on disk as a `.duckdb` file to leak, back up or commit.
- **Locked down.** Each query gets a fresh connection with external access off and settings locked. Writing
  keywords are refused, and a 15-second timer stops long queries.
- **Two copies.** Queries from the model run on the **coded** copy, where every hidden cell is already its code, so
  no function (`substr`, `length`, ...) can pull out a real value. Exports and dashboards for the person run on the
  **real** copy, with codes in the SQL turned back into values first. Those results never go to the model.
- **Cheap.** The sheets are cached as pandas frames; registering them in DuckDB takes milliseconds at these sizes.
  A long-lived database would be more state to keep in step for no gain.

## Files, sheets and tables

- **A file is a dataset; each sheet is a table.** Table names are the sheet name in lower case with other characters
  turned into `_` (`table_name()`): "Site Info" → `site_info`, "_lists" → `lists`. A CSV is one table. Every table
  also has `_row`, the spreadsheet row, so the model can cite cells such as E15.
- **What the model gets from `io_read`** (`Workspace.describe`): per table, every column's name, Excel letter,
  whether it is coded or synthetic, counts of numbers, text and blanks, the number of distinct values (with the
  values and counts when there are 12 or fewer), min and max for numbers, and 5 coded sample rows. The profile is
  there so the model doesn't spend a query per column finding it out.
- **A query sees one file.** `io_execute` takes one dataset. A question across two files is answered by two queries
  that the model combines itself. Fine for small results; a real SQL join across files would need several datasets
  in one connection (not built).

## Does a job need the agent loop? A quick framework

| If the job is… | Use |
|---|---|
| One question on one table, answered by a count, total, filter or ranking | **Simple chatbot**: one query, one reply |
| The same report again and again | **Neither**: write the SQL once, save it as a dashboard or export |
| A question that first needs a look at the data (which column is the date, messy headings, numbers mixed with text) | **Agent** |
| Several steps that depend on each other (top site, then break it down, then compare with last year) | **Agent** |
| Making something (a dashboard, a cleaned file, an export) and checking it | **Agent** |
| Combining files, or files and other sources | **Agent** |
| Every number must be trusted or audited | **Simple chatbot**, or the agent with its queries shown |

Rules of thumb:
- **Do you know the steps before you start?** Then one query or a script. If the next step depends on what the last
  one found, you need the agent.
- **Clean data, known question shape?** The simple chatbot is faster and cheaper: each extra model call costs 10-20 s
  with DeepSeek, and every call re-sends the whole chat.
- **Measured here:** simple questions took 1-3 model calls; a question across two files 8 (66 s); a dashboard 20+
  queries. The 2026-12-02 tester chat took 85 queries for one question; see
  [handoff/2026-12-02-tester-slow-chat.md](../handoff/2026-12-02-tester-slow-chat.md).
- **Failure modes.** The agent can wander (46 exploratory queries once; 63 failing ones in the tester chat). The
  simple chatbot fails quietly when the data is messier than it assumed.

What lockstock runs is the agent on a short leash. Moving work out of the loop (column profiles, `_row`, cached
coding) cut one dashboard from 378 s to 171 s. A fast path that answers a one-query question in one round trip is
not built.
