# P1: what counts as a "distinctive" value, without a pile of special cases

Opened 2026-12-01 after the owner's laptop run.

## The problem
A hidden column's cells are always coded where they sit. Separately, IO looks for those same values in the rest of
the text: other columns, Claude's messages, Claude's own code. That second pass is only safe for values that
identify someone on their own. When it hits a common value, ordinary text turns into codes:
- **"a"** (a block code) coded every "a", including in Claude's JavaScript, so its edits failed (2026-12-01);
- **"5A"** (class labels sitting in a hidden name column, from a stacked table) coded the visible Class column;
- **dates** in a hidden start-date column coded the same dates in a visible timestamp column (`DOB_002 00:01:51`);
- earlier, in io, **short numbers** like 12 turned counts into codes, hence the "four digits or more" rule.

## Rules today (io `privacy.matched_in_text`)
- numbers: four digits or more, or four decimal places (GPS); never a year;
- text: three characters or more (added 2026-12-01);
- the product's own words (`NEVER_PRIVATE`).

## Why this is P1
Each fix so far is a rule written after a failure. That approach can keep growing: units, codes like "NA", months,
yes/no, short village names. The question for later:
- **Is there one principle instead of a list?** For example, code text matches only for values that are
  distinctive in this person's own data. A value that also fills whole cells of a column they left visible has
  been shown on purpose, so don't hunt for it elsewhere (this would cover "5A" and the dates).
- **How do we measure it?** We need a fixed corpus that scores overcatch (ordinary text coded) and leaks
  (private values missed) together, so a new rule can't fix one by quietly worsening the other.
- **Accepted leftover:** short values that are private on their own (initials "RK" in a notes column).

Not doing the visible-column rule yet (owner, 2026-12-01).

More examples (2026-12-01, camera-trap rerun):
- an average computed by SQL (`avg(uncertainty)`, about 0.5032) came back to the model as `GPS_008`, because
  four or more decimals count as a GPS coordinate. Numbers the query computed aren't anyone's location.
- the hidden title row "Table 2. Secondary school attendance…" (in a hidden Block column) went out as a code, and
  the model listed it as a fourth block on the dashboard.
- the heading rule hides any column whose name holds "name": `acc_name` (accepted species name) and
  `Forest_name` in the owner's restoration CSVs. The person can show them with a click, but a field ecologist's
  files are full of species and site names that identify no one (2026-12-01).
