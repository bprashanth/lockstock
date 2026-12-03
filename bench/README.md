# bench: looking for weaknesses instead of re-running the same files

The loop: **explore -> check -> group -> dig in -> fix -> lock in**, then explore again.

1. **Explore.** Real test files (`corpus.py` indexes ../io and ../totalrecall, one per distinct layout) and synthetic
   workbooks (`gen.py`) that mix hard axes: layout, language, heading kind, name style, phone format, IDs, free
   text, distractors, size, linked sheets, names as headings. Each synthetic case knows its private values, the
   values that must stay visible and, for linked sheets, the join answer.
2. **Check, with no human** (`tier0.py`). One file the way a person uses it: the review page's starting choices
   (`ioservice.review_defaults`), share, then everything the model can get (io_read whole and per table, every table
   through io_execute, the catalog, a chat message coded by io's proxy).
   Failure kinds: `leak`, `planted_leak`, `overcoded`, `planted_coded`, `ident_coded`, `overhidden`, `join`, `sql`,
   `slow`, `crash`, `hard_visible`. "Shared" (a hidden value inside a shown cell, coded on purpose) is not a failure.
3. **Group.** `run_round.py` ranks axis values by how much more often their cases fail (lift) and appends every
   failure, with its axes, to `out/ledger.jsonl`.
4. **Dig in.** Generate the next round around the axes that fail (`gen.py --weights` or `--fix AXIS=VALUE`), and add
   new axes when a real file shows a layout the generator can't make.
5. **Fix at the root, then lock in** with a failing test in lockstock or io, and compare against a frozen copy of the
   committed code (`BENCH_GATEWAY=... IO_DESKTOP=...`).

Real chats: `tier2.py` plays Claude Desktop against the live gateway with DeepSeek (idli-remote), on a budgeted test
person per worker (`bench<N>`, $3 each; the gateway refuses requests past the budget). `run_chats.py` runs batches
and checks answers against pandas, steps, tool errors, time, and hidden values on the wire; `--followup` asks a
second question with the first answer's value typed back.

Other tools: `diff_matcher.py` (io's value matcher against the old regex, on corpus text), `name_rate.py` (how often
a name column is suggested for hiding).

```
.venv/bin/python bench/corpus.py                                   # -> out/corpus.jsonl
cd bench && ../.venv/bin/python gen.py g4 160 --seed 4 && cd ..    # -> out/cases/g4.jsonl
.venv/bin/python bench/run_round.py r-corpus corpus --procs 4      # tier 0/1 on the corpus
.venv/bin/python bench/run_round.py r-g4 bench/out/cases/g4.jsonl  # tier 0/1 on synthetic cases
.venv/bin/python bench/run_chats.py c bench/out/chat-files.txt --n 50 --parallel 3 [--followup]
```

`out/` is not in Git (it holds copies of test files and wire captures).
