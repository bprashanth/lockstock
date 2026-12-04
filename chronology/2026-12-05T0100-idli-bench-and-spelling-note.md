# 2026-12-04 to 12-05: idli-bench as a held-out set, numbers coded by digits, a best-effort note

## Asked
Look at ../idli-bench (another agent's synthetic NGO benchmark): does any of it fall outside what the bench already
covers, and would its method help? Then: fix CSV reading, code phones by their digits, measure what coding costs on
idli-bench's questions. On spelling variants of names (Lakshmi R / Laxmi R / R. Lakshmi), the owner chose no
look-alike machinery: let codes fall as they may, and tell the person when an answer rests on a coded column.

## idli-bench
Four synthetic packs (household, livelihoods, fundraising, office close) of spreadsheets, CSV exports and handover
notes, a list of planted defects in six kinds, 92 employee-style questions with expected answers, dev / held-out /
clean versions, and small hand-graded trials. It tests reasoning over messy data, not privacy. Two parts of its method
are worth keeping: a held-out set we never tune on (its 67 files, written by another agent with other habits), and
comparing the same questions with and without coding.

## What its files found
| Found | Fix | Commit |
|---|---|---|
| 4 of 32 CSVs unreadable: UTF-16 (Excel "Unicode text") and semicolon separated | detect UTF-16 and the separator | io bbaec24a |
| One phone in four formats got four codes, so records could not be matched across files | numbers with spaces, hyphens, brackets or + are keyed by their digits; Indian mobiles drop 91/0 | io fd1a0a3e |
| A Kobo/ODK form's `name` column (`water_short`) hidden as people's names; a pasted note's "Water" then stopped the chat with the "is this private?" question | lower-case values with _ or digits under a name heading are field names | io 20d78108 |
| 'Account head' and a budget 'Head' hidden (people word 'head', bank word 'account'); the model then could not match 'Shared office' to the approval trail and dropped Rs 27,000 | 'head' is a person only as head of a household, family, village or group; ACCOUNT_WORD skips accounting phrases in every bank-account heading rule | io 9e4344bc, lockstock 983366e |

Names keep their spellings: case and spacing are ignored as before, nothing else. Instead the gateway adds one line
to an answer whose queries in that turn named a hidden name, place or address column: different spellings count
separately and one name counts once, so treat counts and matches as best effort (lockstock ed0134f). Phones and other
numbers need no note now.

Measured on what the cleaning would have bought (16 idli-bench names): ignoring punctuation and word order would match
all punctuation and order variants with no wrong merges; sound-alike rules 14 of 16 transliterations; another script
none. Not built, by choice.

## Checks
- Files (tier 0/1): idli-bench files failing 10 -> 6 (crashes 4 -> 0; the rest are time limits and small-number
  ID columns). Real corpus (344 layouts): 13 files failing, as before; no leaks, no coded identifiers. Only change in
  hidden columns across the corpus: a voucher file's budget 'Head' (Programme, Admin, Salaries) is now shown, people
  still hidden.
- Cost of coding (`bench/idli.py`, 64 single-turn questions with expected numbers, DeepSeek through the live gateway,
  each asked with the review page's hiding and with nothing hidden): run 1 coded 0.66 vs plain 0.71 (share of
  expected numbers in the answer); run 2, after the fixes, 0.67 vs 0.77. Tasks where coding hid nothing (identical
  setups) moved between -0.08 and +0.12 from run to run, so no cost of coding shows above this noise. Smaller effects
  would need about five repeats; not run.
- A first check said shared IDs got different codes in two files; it was a 200-row query limit. All 129 shared IDs
  in the first 200 rows have one code in both files.
- Harness: tier2 now allows 16,000 answer tokens; at 4,000 DeepSeek spent them thinking and 21 of 128 answers came
  back empty.
- Tests: io 145 (one older failure in tests/test_maskcopy.py, there before this work), lockstock 35. Spend $1.35.
- The live gateway was restarted three times to pick up fixes.
