# What IO can and can't hide

IO hides the columns you choose in your spreadsheets before anything reaches the AI model. A few things to keep in mind:

- **Exact matches are hidden automatically; spellings and nicknames may ask first.** Values from your hidden columns, plus phone numbers, emails, and ID numbers, are replaced with codes automatically. If you type a close spelling, part of a name, or an uncertain single word in chat, IO pauses to ask whether you want it hidden rather than guessing silently. Very short nicknames or abbreviations not in your spreadsheet may not be recognised.
- **Spreadsheets are masked column by column; PDFs and pictures are not.** IO cannot redact text inside a PDF or image, so it asks for your explicit yes before sending one as-is.
- **One clean table per tab works best.** A sheet with a title at the top and one table beneath it works well; multiple different tables stacked on the same tab may not read cleanly and are best split onto separate tabs.
- **Hidden number columns use made-up numbers while exploring.** When you hide a numeric column (like income or amounts), the AI sees made-up numbers of the same shape so it can write queries without learning the real figures. Real numbers appear only when you open an Excel export or a published dashboard link.
