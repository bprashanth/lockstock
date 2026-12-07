# What IO can and can't hide

IO hides the columns you choose in your spreadsheets before anything reaches the AI model. A few things to keep in mind:

- **Exact matches are hidden automatically; spellings and nicknames may ask first.** Values from your hidden columns, plus phone numbers, emails, and ID numbers, are replaced with codes automatically. If you type a close spelling, part of a name, or an uncertain single word in chat, IO pauses to ask whether you want it hidden rather than guessing silently. Very short nicknames or abbreviations not in your spreadsheet may not be recognised.
- **Spreadsheets are masked column by column; PDFs and pictures are not.** IO cannot redact text inside a PDF or image, so it asks for your explicit yes before sending one as-is.
- **One clean table per tab works best.** A sheet with a title at the top and one table beneath it works well; multiple different tables stacked on the same tab may not read cleanly and are best split onto separate tabs.
- **Tables inside a tab are guessed, not known.** IO drops a row that repeats the heading row exactly (spaces and full
  stops at the ends ignored), offers rows below the table as separate tabs on the review page, and treats a few labels
  in a number column ("NA", "-") as empty. A heading repeated with different wording or case, tables side by side, or
  a second table in the middle of a tab are not found. Check the review page; when in doubt, split tables onto tabs.
- **Hidden number columns use made-up numbers while exploring.** When you hide a numeric column (like income or amounts), the AI sees made-up numbers of the same shape so it can write queries without learning the real figures. Real numbers appear only when you open an Excel export or a published dashboard link.
- **Column headings are not hidden.** Sheet names, column headings and file names reach the AI model as they are, so
  it can write queries. A sheet whose headings are people's names (one column per student, say) shares those names:
  put the names in a column instead. IO does not detect this yet.
- **A name on its own under a heading like "Col 1" may be missed.** Single-word names ("Rahul", "Gopalben") without
  a heading that says what they are can't be told apart from places or species, so IO may not suggest hiding them.
  Check the review page, or give the column a heading such as "Name".
