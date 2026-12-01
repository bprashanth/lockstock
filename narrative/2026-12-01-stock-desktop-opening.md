# Stock Claude Desktop, with IO behind it

Between 2026-11-30 and 12-01 the question was whether an NGO person could use **stock Claude Desktop**, with no
Claude account, while IO decides what the AI model may see. It can. In io we built our own front ends, and in silo
the private core. Here we keep both and drop the front end: Anthropic's app is the front end, and IO sits behind it.
[Full report](../docs/report.md), [event install](../docs/events.md), [chronology](../chronology/).

What a session looks like:
- **The person loads one file into Desktop's setup window.** It holds their IO key, the gateway address and IO's
  tools. They don't need an account, a terminal or Python.
- **They ask about their spreadsheet.** Claude gives them a private link. They drop the file on it, tick what to
  hide, and say done.
- **Claude works on a coded copy.** It sees `NAME_001` where a name was, runs SQL inside IO, and answers. The
  person sees real names, because the gateway swaps the codes back as the answer streams in.
- **Dashboards are IO minis.** Claude writes the page against codes; IO serves it with real data at a private
  link that works with Claude closed.

What we learnt:
- **Stock Desktop is enough.** Its gateway mode, managed tools and MCP did everything we needed. Forking it,
  writing our own chat app, or running a second agent loop isn't needed.
- **Attachments are the wrong door.** Desktop sends the model only the file's path, and its own tools then try to
  read the file and send the contents out. The gateway blocks those reads, and files come in through IO's drop
  page instead.
- **Let the model write code against codes, and let IO bind the real data where the person looks.** It held up
  for answers, dashboards and Excel exports. Two traps came from checking answers against the file:
  - **mixed cells** ("Rs 4,210" among numbers) silently broke averages; now `io_read` reports what each column
    really holds;
  - **SQL on the original data** could spell out a hidden name letter by letter; so queries run on the coded
    copy.
- **Any model can answer, under a Claude name.** Desktop's menu lists only Claude models, but the gateway picks
  what serves each name. DeepSeek answered a file question correctly from inside Desktop. Sarvam, our production
  choice, needs one more piece: a bridge from Anthropic's API format to OpenAI's.
- **Measure on real sizes.** Two problems only showed with realistic data:
  - io's fuzzy matching took minutes once a person had shared a 200-row file (fixed in io, ~10× faster, same
    results);
  - open-weights reasoning came back unmasked (fixed in the gateway).

  Neither showed up in the small fixtures.

The decision: for events, people install stock Claude Desktop and import one file per person. IO runs the gateway,
the hosted tools and the drop page on one https address. Before an event that still needs three things: that
address, one run on a real Mac and a real Windows PC, and an easier way to hand out the files than a USB stick.
