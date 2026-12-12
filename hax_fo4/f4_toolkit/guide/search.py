"""Search over every guide at once. Standard library only, no Qt.

A query is split into words. A section matches when every word appears in its heading or its text, in any order and
case-insensitively; words match inside longer words and inside code, so `weaponRest` finds `Main.weaponRest`. Results
are ranked: the whole query in a heading first, then every word in a heading, then the exact phrase in the text, then
words close together, then how often they occur. Each result has a short snippet with the words marked.
"""
import re

from .markdown_html import esc

STRIP = "\"'`,;:!?()[]{}<>"
MAX_RESULTS = 80


def normalize(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def tokenize(query):
    """(phrase, words) of a query, both lower case. Quotes and edge punctuation are dropped; a word keeps its own
    dots and underscores (Main.weaponRest, Master_M)."""
    words = []
    for raw in normalize(query).split(" "):
        w = raw.strip(STRIP).rstrip(".").strip(STRIP)
        if w and w not in words:
            words.append(w)
    return " ".join(words), words


class Entry(object):
    __slots__ = ("guide_id", "guide_title", "guide_order", "anchor", "title", "path", "level", "text", "text_l", "title_l",
                 "path_l", "weight")

    def __init__(self, guide_id, guide_title, guide_order, section, weight=1.0):
        self.guide_id = guide_id
        self.guide_title = guide_title
        self.guide_order = guide_order
        self.weight = weight
        self.anchor = section.anchor
        self.title = section.title or guide_title
        self.path = list(section.path) or [guide_title]
        self.level = section.level
        self.text = re.sub(r"\s+", " ", section.text).strip()
        self.text_l = self.text.lower()
        self.title_l = normalize(self.title)
        self.path_l = normalize(" ".join(self.path))

    def label(self):
        """"Guide > Section > Subsection" (the file's own top heading is left out below the guide name)."""
        path = self.path[1:] if len(self.path) > 1 else self.path
        return " > ".join([self.guide_title] + path)


class Result(object):
    def __init__(self, entry, score, snippet_html, snippet_text, words):
        self.entry = entry
        self.score = score
        self.snippet_html = snippet_html
        self.snippet_text = snippet_text
        self.words = words

    @property
    def label(self):
        return self.entry.label()

    def __repr__(self):
        return "Result(%s #%s, %d)" % (self.label, self.entry.anchor, self.score)


def _positions(text, word, cap=200):
    out, i = [], text.find(word)
    while i >= 0 and len(out) < cap:
        out.append(i)
        i = text.find(word, i + 1)
    return out


def _whole_word(text, word, positions):
    for p in positions:
        before = text[p - 1] if p > 0 else " "
        after = text[p + len(word)] if p + len(word) < len(text) else " "
        if not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_"):
            return True
    return False


def _min_span(lists):
    """(start, length) of the smallest stretch of text that holds one position of every word."""
    events = sorted((p, k) for k, ps in enumerate(lists) for p in ps)
    need = len(lists)
    have = {}
    best = None
    left = 0
    for right in range(len(events)):
        have[events[right][1]] = have.get(events[right][1], 0) + 1
        while len(have) == need:
            span = events[right][0] - events[left][0]
            if best is None or span < best[1]:
                best = (events[left][0], span)
            k = events[left][1]
            have[k] -= 1
            if not have[k]:
                del have[k]
            left += 1
    return best


class Index(object):
    def __init__(self):
        self.entries = []

    def add(self, guide_id, guide_title, guide_order, sections, weight=1.0):
        """weight scales the scores of this guide's sections (the Start here page names terms only as examples)."""
        for s in sections:
            self.entries.append(Entry(guide_id, guide_title, guide_order, s, weight))

    def search(self, query, guide_id=None, limit=MAX_RESULTS, mark_style=None):
        """Ranked results for query, best first. guide_id limits the search to one guide."""
        phrase, words = tokenize(query)
        if not words or len(phrase) < 2:
            return []
        out = []
        for e in self.entries:
            if guide_id and e.guide_id != guide_id:
                continue
            hay_title = e.title_l
            if not all(w in hay_title or w in e.text_l for w in words):
                continue
            score = 0.0
            if hay_title == phrase:
                score += 4000
            elif phrase in hay_title:
                score += 2500
            elif all(w in hay_title for w in words):
                score += 1800
            else:
                # Some words in the heading: worth more the larger the share of the query they are. Words of one or two
                # characters ("4", "to") say little about a heading and do not count.
                in_title = sum(1 for w in words if len(w) > 2 and w in hay_title)
                score += 600.0 * in_title / len(words)
            if all(w in e.path_l for w in words) and score < 1800:
                score += 120
            pos = [_positions(e.text_l, w) for w in words]
            count = sum(len(p) for p in pos)
            if len(words) > 1:
                n_phrase = len(_positions(e.text_l, phrase, 50))
                if n_phrase:
                    score += 700 + 25 * min(n_phrase, 8)
                elif all(pos):
                    span = _min_span(pos)
                    if span is not None:
                        score += max(0.0, 300.0 - span[1] * 1.5)
            score += 12 * min(count, 25)
            score += 40 * sum(1 for w, p in zip(words, pos) if p and _whole_word(e.text_l, w, p))
            if re.search(r"(?:^|\| |/ )%s(?: \||$| /)" % re.escape(phrase), e.text_l):
                score += 150                 # the whole query is a table cell: the row that describes it
            score = score * e.weight - 0.5 * e.guide_order - 0.1 * e.level
            snippet_text, snippet_html = self._snippet(e, phrase, words, pos, mark_style)
            out.append(Result(e, score, snippet_html, snippet_text, words))
        out.sort(key=lambda r: -r.score)
        return out[:limit]

    @staticmethod
    def _snippet(e, phrase, words, pos, mark_style, before=90, after=190):
        text, low = e.text, e.text_l
        at = -1
        if len(words) > 1:
            at = low.find(phrase)
            if at < 0 and all(pos):
                span = _min_span(pos)
                at = span[0] if span else -1
        if at < 0:
            firsts = [p[0] for p in pos if p]
            at = min(firsts) if firsts else 0
        start = max(0, at - before)
        if start > 0:
            sp = text.find(" ", start)
            start = sp + 1 if 0 <= sp < at else start
        end = min(len(text), at + after)
        if end < len(text):
            sp = text.rfind(" ", at, end)
            end = sp if sp > at else end
        piece = text[start:end]
        plain = ("... " if start > 0 else "") + piece + (" ..." if end < len(text) else "")
        return plain, ("... " if start > 0 else "") + mark(piece, words, mark_style) + (" ..." if end < len(text) else "")


def mark(text, words, style=None):
    """text as HTML with every occurrence of the words wrapped in a marked span (overlaps merged)."""
    low = text.lower()
    spans = []
    for w in words:
        for p in _positions(low, w, 500):
            spans.append((p, p + len(w)))
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    style = style or "background-color:#7a5c12; color:#ffffff; font-weight:bold;"
    out, last = [], 0
    for a, b in merged:
        out.append(esc(text[last:a]))
        out.append('<span style="%s">%s</span>' % (style, esc(text[a:b])))
        last = b
    out.append(esc(text[last:]))
    return "".join(out)
