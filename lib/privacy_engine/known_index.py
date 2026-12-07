"""Find known (vault) values in text without one giant regular expression.

The old matcher joined every value into one alternation. With 49,000 hidden values (a complaints register whose
free-text column was hidden) compiling it took about 9 s, and a preview minted codes as it went, so the pattern was
rebuilt 7 times: 62 s of an 82 s preview (lockstock bench, 2026-12-03).

Here each value is filed under its first word (or first character when it starts with punctuation). At a position
where a value may start, only the values filed under the word found there are compared. The result is the same as
the alternation sorted longest first:

  text values  (?<!\\w)VALUE(?!\\w), case-insensitive
  numbers      (?<![\\w.])VALUE0*(?!\\w|\\.\\d)   (trailing zeros only after a decimal point)

leftmost match first, then the longest value, matches not overlapping. Inside links, '_', '-', '+' and '%20' count
as spaces on both sides (the old link pattern allowed them between a value's words only), so a link can match a
little more than before, never less. New values are added as the vault grows; nothing is rebuilt.
"""
import re

NUMBER = re.compile(r'[+-]?\d+(?:\.\d+)?')
WORD = re.compile(r'\w+')
RUN = re.compile(r'\d+(?:\.\d+)?')
URL_SEP = re.compile(r'(?:%20|[_+\-])+')


class Match:
    __slots__ = ('string', '_start', '_end')

    def __init__(self, string, start, end):
        self.string, self._start, self._end = string, start, end

    def group(self, n=0):
        return self.string[self._start:self._end]

    def start(self):
        return self._start

    def end(self):
        return self._end

    def span(self):
        return self._start, self._end


def _is_word(ch):
    return ch.isalnum() or ch == '_' or bool(WORD.fullmatch(ch))


class KnownIndex:
    def __init__(self, values=()):
        self.words = {}     # first word (lower) -> [value_lower, ...] longest first
        self.lead = {}      # first char (lower) of values starting with punctuation -> [...]
        self.numbers = {}   # number text -> original value
        self.originals = {}  # value_lower -> original
        self.odd = []       # values whose lower() changes length: matched with a small regex
        self._odd_pat = None
        self.n_seen, self.first = 0, None
        self.add(values)

    # ---------- building ----------
    def add(self, values):
        dirty = set()
        for v in values:
            if not v:
                continue
            if NUMBER.fullmatch(v):
                self.numbers.setdefault(v, v)
                continue
            low = v.lower()
            if len(low) != len(v):
                self.odd.append(v)
                self._odd_pat = None
                continue
            if low in self.originals:
                continue
            self.originals[low] = v
            m = WORD.match(low)
            if m:
                self.words.setdefault(m.group(), []).append(low)
                dirty.add(('w', m.group()))
            else:
                self.lead.setdefault(low[0], []).append(low)
                dirty.add(('l', low[0]))
        for kind, key in dirty:
            (self.words if kind == 'w' else self.lead)[key].sort(key=len, reverse=True)

    def __bool__(self):
        return bool(self.originals or self.numbers or self.odd)

    def odd_pattern(self):
        if self.odd and self._odd_pat is None:
            self._odd_pat = re.compile('|'.join(r'(?<!\w)' + re.escape(v) + r'(?!\w)'
                                                for v in sorted(self.odd, key=len, reverse=True)), re.I)
        return self._odd_pat

    # ---------- matching ----------
    def _number_at(self, text, i):
        """Longest known number starting at i, as (end, value_len) or None."""
        sign = ''
        j = i
        if text[i] in '+-':
            sign, j = text[i], i + 1
        r = RUN.match(text, j)
        if not r:
            return None
        run = r.group()
        e = r.end()
        if e < len(text) and (_is_word(text[e]) or (text[e] == '.' and e + 1 < len(text) and text[e + 1].isdigit())):
            return None
        options = [run]
        if '.' in run:
            k = run
            while k.endswith('0'):
                k = k[:-1]
                if not k.endswith('.'):
                    options.append(k)
        best = None
        for u in options:
            v = sign + u if sign else u
            if v in self.numbers and (best is None or len(v) > best[1]):
                best = (e, len(v))
        return best

    def _all_at(self, text, low, i, longest_only):
        """Matches starting at i: [(end, value_len)], longest value first."""
        out = []
        if i > 0 and _is_word(text[i - 1]):
            return out
        ch = low[i]
        bucket = None
        if _is_word(ch):
            m = WORD.match(low, i)
            bucket = self.words.get(m.group())
        else:
            bucket = self.lead.get(ch)
        if bucket:
            for v in bucket:
                end = i + len(v)
                if low.startswith(v, i) and (end == len(text) or not _is_word(text[end])):
                    out.append((end, len(v)))
                    if longest_only:
                        break
        if self.numbers and (ch.isdigit() or (ch in '+-' and i + 1 < len(text) and text[i + 1].isdigit())) \
                and not (i > 0 and text[i - 1] == '.'):
            n = self._number_at(text, i)
            if n:
                out.append(n)
        out.sort(key=lambda x: x[1], reverse=True)
        return out[:1] if longest_only else out

    def finditer(self, text):
        """Non-overlapping matches, leftmost first, longest value first (the old alternation's result)."""
        if not text or not self:
            return
        low = text.lower()
        if len(low) != len(text):  # a character whose lower case is longer: fall back to a per-text regex
            yield from self._fallback(text)
            return
        odd = self.odd_pattern()
        odd_hits = {m.start(): m for m in odd.finditer(text)} if odd else {}
        i, n = 0, len(text)
        while i < n:
            hit = self._all_at(text, low, i, True)
            o = odd_hits.get(i)
            if o and (not hit or len(o.group()) > hit[0][1]):
                yield Match(text, i, o.end())
                i = o.end()
                continue
            if hit:
                yield Match(text, i, hit[0][0])
                i = hit[0][0]
            else:
                i += 1

    def _fallback(self, text):
        values = list(self.originals.values()) + list(self.numbers) + self.odd
        pat = re.compile('|'.join(
            (r'(?<![\w.])' + re.escape(v) + ('0*' if '.' in v else '') + r'(?!\w|\.\d)') if NUMBER.fullmatch(v)
            else (r'(?<!\w)' + re.escape(v) + r'(?!\w)') for v in sorted(values, key=len, reverse=True)), re.I)
        for m in pat.finditer(text):
            yield Match(text, m.start(), m.end())

    def sub(self, repl, text):
        out, last = [], 0
        for m in self.finditer(text):
            out.append(text[last:m.start()])
            out.append(repl(m) if callable(repl) else repl)
            last = m.end()
        out.append(text[last:])
        return ''.join(out)

    def search(self, text):
        return next(iter(self.finditer(text)), None)

    def found_values(self, text):
        """Every known value occurring anywhere in text (overlaps allowed), as originals: the leak check's answer."""
        found = set()
        if not text or not self:
            return found
        low = text.lower()
        if len(low) != len(text):
            for v in list(self.originals.values()) + list(self.numbers) + self.odd:
                pat = (r'(?<![\w.])' + re.escape(v) + ('0*' if '.' in v else '') + r'(?!\w|\.\d)') \
                    if NUMBER.fullmatch(v) else (r'(?<!\w)' + re.escape(v) + r'(?!\w)')
                if re.search(pat, text, re.I):
                    found.add(v)
            return found
        for i in range(len(text)):
            if i > 0 and _is_word(text[i - 1]):
                continue
            ch = low[i]
            bucket = self.words.get(WORD.match(low, i).group()) if _is_word(ch) else self.lead.get(ch)
            for v in bucket or ():
                end = i + len(v)
                if low.startswith(v, i) and (end == len(text) or not _is_word(text[end])):
                    found.add(self.originals[v])
            if self.numbers and (ch.isdigit() or ch in '+-') and not (i > 0 and text[i - 1] == '.'):
                sign, j = ('', i) if ch.isdigit() else (ch, i + 1)
                r = RUN.match(text, j)
                if r:
                    e = r.end()
                    if not (e < len(text) and (_is_word(text[e]) or (text[e] == '.' and e + 1 < len(text)
                                                                       and text[e + 1].isdigit()))):
                        run = r.group()
                        opts = [run]
                        k = run
                        while '.' in run and k.endswith('0'):
                            k = k[:-1]
                            if not k.endswith('.'):
                                opts.append(k)
                        for u in opts:
                            v = sign + u
                            if v in self.numbers:
                                found.add(self.numbers[v])
        odd = self.odd_pattern()
        if odd:
            for v in self.odd:
                if re.search(r'(?<!\w)' + re.escape(v) + r'(?!\w)', text, re.I):
                    found.add(v)
        return found


def url_view(text):
    """The text with link separators ('_', '-', '+', '%20') as spaces, and a map back to the original offsets."""
    out, back, i = [], [], 0
    for m in URL_SEP.finditer(text):
        out.append(text[i:m.start()])
        back.extend(range(i, m.start()))
        out.append(' ')
        back.append(m.start())
        i = m.end()
    out.append(text[i:])
    back.extend(range(i, len(text)))
    back.append(len(text))
    return ''.join(out), back, [m.end() for m in URL_SEP.finditer(text)]


class UrlIndex:
    """Text values inside links, where '_', '-', '+' and '%20' stand for spaces (numbers use the main index)."""

    def __init__(self):
        self.index = KnownIndex()

    def add(self, values):
        self.index.add(' '.join(URL_SEP.sub(' ', v).split()) for v in values if not NUMBER.fullmatch(v))

    def _view_matches(self, text):
        view, back, _ = url_view(text)
        for m in self.index.finditer(view):
            a, b = m.span()
            yield back[a], back[b - 1] + 1

    def sub(self, repl, text):
        out, last = [], 0
        for a, b in self._view_matches(text):
            out.append(text[last:a])
            out.append(repl(Match(text, a, b)) if callable(repl) else repl)
            last = b
        out.append(text[last:])
        return ''.join(out)

    def found_values(self, text):
        view, _, _ = url_view(text)
        return self.index.found_values(view)
