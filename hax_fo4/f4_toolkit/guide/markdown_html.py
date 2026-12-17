"""Markdown to HTML for the guide window (QTextBrowser rich text). Standard library only, no Qt.

The guides are plain Markdown files that other people keep editing, so this converter handles the constructs they
use and stays tolerant of the rest. It knows:

  headings 1 to 6 (also with code spans in them), each with a GitHub style anchor, unique in the document
  paragraphs (lines joined; two trailing spaces make a line break)
  bullet lists (-, * or +) and numbered lists, nested by indentation, with continuation lines and paragraphs
  tables with a header row, alignment colons, and pipes inside code spans (`Group|FitSkeleton`)
  fenced code blocks (``` or ~~~), with a language label and a Copy link
  inline code spans of any backtick count, bold, italic (only where the markers clearly open and close)
  links [text](target), <https://...> and bare web addresses
  block quotes and horizontal rules
  backslash escapes of Markdown markers; every other backslash stays (Windows paths)

Two kinds of links are added: a code span that names a guide file (`docs\\rig\\FO4_Rig_Guide.md`) links to that guide,
and a quoted section name ("Control axes") links to that section of the guide named just before it, or of the same
guide. Everything else is literal text with HTML special characters escaped.

parse() reads a document into blocks, headings and search sections; render() turns that into HTML with the colours
and sizes of a theme. Links come out as guide:<guide>#<anchor>, copy:<part>:<n>, local:<path> or the web address.
"""
import html as _html
import re

# --------------------------------------------------------------------------- small helpers

_ESCAPABLE = set("\\`*_[]|#!")      # not < and >: C:\Users\<you>\ keeps its backslashes
_FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})\s*([^`\s]*)[^`]*$")
_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_HR = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_LIST = re.compile(r"^( *)([-*+]|\d{1,9}[.)])(?:([ \t]+)(.*))?$")
_DELIM_CELL = re.compile(r"^\s*:?-+:?\s*$")
_QUOTE = re.compile(r"^ {0,3}> ?(.*)$")
_URL = re.compile(r"(?<![\w/\"'=])(https?://[^\s<>()\"']+[^\s<>()\"'.,;:!?])")
_GUIDE_FILE = re.compile(r"(?:^|[\\/])([A-Za-z0-9_\-]+\.md)$", re.I)


def esc(text):
    """HTML text with &, < and > escaped (quotes stay as they are; they are text, never attribute values here)."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def attr(text):
    return _html.escape(text, quote=True)


def slugify(text):
    """GitHub's heading anchor: lower case, punctuation other than - and _ removed, spaces become hyphens."""
    s = text.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def unique_slug(base, used):
    """base, or base-1, base-2 ... whichever is not in used yet (the set is updated)."""
    if base not in used:
        used.add(base)
        return base
    n = 1
    while "%s-%d" % (base, n) in used:
        n += 1
    slug = "%s-%d" % (base, n)
    used.add(slug)
    return slug


def heading_key(title):
    """A heading title for matching a quoted name: lower case, a trailing "(rig 1.4.0)" style part removed."""
    t = title.strip().lower()
    t = re.sub(r"\s*\([^()]*\)\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip(" .")


def _indent(line):
    n = 0
    for ch in line:
        if ch == " ":
            n += 1
        elif ch == "\t":
            n += 4 - (n % 4)
        else:
            break
    return n


def _dedent(line, amount):
    """line without its first `amount` columns of indentation (tabs count to the next multiple of 4)."""
    col = 0
    i = 0
    while i < len(line) and col < amount and line[i] in " \t":
        col += 1 if line[i] == " " else 4 - (col % 4)
        i += 1
    return (" " * (col - amount) if col > amount else "") + line[i:]


def _backtick_close(s, start, run):
    """Index of a closing backtick run of exactly `run` backticks at or after start, or None."""
    i = start
    n = len(s)
    while i < n:
        if s[i] == "`":
            j = i
            while j < n and s[j] == "`":
                j += 1
            if j - i == run:
                return i
            i = j
        else:
            i += 1
    return None


# --------------------------------------------------------------------------- data

class Heading(object):
    def __init__(self, level, inline, title, anchor, local_slug, line):
        self.level = level
        self.inline = inline          # the Markdown text of the heading
        self.title = title            # its plain text
        self.anchor = anchor          # unique in the tab it is shown in
        self.local_slug = local_slug  # the anchor GitHub gives it inside its own file
        self.line = line              # 1-based line in the file

    def __repr__(self):
        return "Heading(%d, %r, #%s)" % (self.level, self.title, self.anchor)


class Section(object):
    """One heading and the text under it up to the next heading: the unit search finds and opens."""

    def __init__(self, heading, path):
        self.heading = heading
        self.anchor = heading.anchor if heading else ""
        self.title = heading.title if heading else ""
        self.level = heading.level if heading else 0
        self.path = path              # titles from the top heading down to this one
        self.parts = []               # plain text pieces of the body

    @property
    def text(self):
        return " ".join(p for p in self.parts if p)


class Parsed(object):
    def __init__(self, source=""):
        self.source = source
        self.blocks = []
        self.headings = []
        self.sections = []
        self.code_blocks = []         # text of each fenced block, in order (the Copy links point here)
        self.problems = []            # (line, text): things the converter had to guess at
        self.title = ""

    def anchor_for_slug(self, slug):
        """The anchor in this tab of a heading GitHub knows as `slug` inside this file, or None."""
        for h in self.headings:
            if h.local_slug == slug or h.anchor == slug:
                return h.anchor
        return None


# --------------------------------------------------------------------------- block parser

def parse(text, used=None, source=""):
    """Read Markdown text. used is the set of anchors already taken in the tab (shared by the files of one tab)."""
    p = Parsed(source)
    p._used = set() if used is None else used
    p._local = set()
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    p.blocks = _blocks(p, lines, 0)
    for h in p.headings:
        if h.level == 1:
            p.title = h.title
            break
    if not p.title and p.headings:
        p.title = p.headings[0].title
    _sections(p)
    del p._used, p._local
    return p


def _starts_block(line):
    s = line.strip()
    return bool(_HEADING.match(line) or _FENCE.match(line) or _HR.match(line) or s.startswith("|") or _QUOTE.match(line))


def _is_delim_row(line):
    s = line.strip()
    if "-" not in s or ("|" not in s):
        return False
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return all(_DELIM_CELL.match(c) for c in s.split("|"))


def split_row(line):
    """The cells of a table row. A pipe inside a code span stays in the cell, unless the would-be span holds
    " | " (then the backtick is a lone one and the pipes separate cells); an escaped pipe stays too."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells, cur = [], []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] == "|":
            cur.append("\\|")
            i += 2
            continue
        if c == "`":
            j = i
            while j < n and s[j] == "`":
                j += 1
            k = _backtick_close(s, j, j - i)
            if k is not None and " | " not in s[j:k]:
                cur.append(s[i:k + (j - i)])
                i = k + (j - i)
            else:
                cur.append(s[i:j])
                i = j
            continue
        if c == "|":
            cells.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def _blocks(p, lines, base_line):
    """Parse lines into a list of blocks. base_line is the file line of lines[0] minus 1 (for headings and problems)."""
    out = []
    i = 0
    n = len(lines)
    para = []
    para_line = 0

    def end_para():
        if para:
            out.append(("para", list(para)))
            del para[:]

    while i < n:
        line = lines[i]
        if not line.strip():
            end_para()
            i += 1
            continue
        m = _FENCE.match(line)
        if m:
            end_para()
            fence, lang, ind = m.group(2), m.group(3), len(m.group(1))
            body = []
            i += 1
            while i < n:
                s = lines[i]
                if s.strip().startswith(fence[0] * len(fence)) and set(s.strip()) == {fence[0]}:
                    i += 1
                    break
                body.append(_dedent(s, ind).replace("\t", "    "))
                i += 1
            else:
                p.problems.append((base_line + i, "a code block is not closed"))
            p.code_blocks.append("\n".join(body))
            out.append(("code", lang, "\n".join(body), len(p.code_blocks) - 1))
            continue
        m = _HEADING.match(line)
        if m:
            end_para()
            level = len(m.group(1))
            inline = (m.group(2) or "").strip()
            title = inline_plain(inline)
            local = unique_slug(slugify(title), p._local)
            if local not in p._used:
                anchor = local
                p._used.add(anchor)
            else:
                anchor = unique_slug(slugify(title), p._used)
            h = Heading(level, inline, title, anchor, local, base_line + i + 1)
            p.headings.append(h)
            out.append(("heading", h))
            i += 1
            continue
        if _HR.match(line) and not para:
            out.append(("hr",))
            i += 1
            continue
        if line.strip().startswith("|") and i + 1 < n and _is_delim_row(lines[i + 1]):
            end_para()
            header = split_row(line)
            aligns = []
            for c in split_row(lines[i + 1]):
                c = c.strip()
                aligns.append("center" if c.startswith(":") and c.endswith(":") else "right" if c.endswith(":") else
                              "left" if c.startswith(":") else "")
            rows = []
            j = i + 2
            while j < n and lines[j].strip().startswith("|"):
                cells = split_row(lines[j])
                if len(cells) != len(header):
                    p.problems.append((base_line + j + 1, "a table row has %d cells, its header %d" % (len(cells), len(header))))
                    cells = (cells + [""] * len(header))[:len(header)]
                rows.append(cells)
                j += 1
            while len(aligns) < len(header):
                aligns.append("")
            out.append(("table", aligns[:len(header)], header, rows))
            i = j
            continue
        m = _QUOTE.match(line)
        if m:
            end_para()
            inner = []
            while i < n and lines[i].strip():
                mq = _QUOTE.match(lines[i])
                inner.append(mq.group(1) if mq else lines[i].strip())
                i += 1
            out.append(("quote", _blocks(p, inner, base_line + i - len(inner))))
            continue
        m = _LIST.match(line)
        if m and (m.group(3) or not m.group(4)) and (not para or m.group(2)[0] in "-*+" or m.group(2)[:-1] == "1"):
            end_para()
            block, i = _list(p, lines, i, base_line)
            out.append(block)
            continue
        if para and _starts_block(line):
            end_para()
            continue
        if not para:
            para_line = base_line + i + 1
        para.append(line)
        i += 1
    end_para()
    return out


def _list(p, lines, i, base_line):
    """A list starting at lines[i]. Returns (("list", ordered, start, items, loose), next index)."""
    n = len(lines)
    m = _LIST.match(lines[i])
    list_indent = len(m.group(1))
    marker = m.group(2)
    ordered = marker[0].isdigit()
    kind = marker[-1] if ordered else marker
    start = int(marker[:-1]) if ordered else 1
    items = []
    loose = False
    while i < n:
        m = _LIST.match(lines[i])
        if not m or not (m.group(3) or not m.group(4)):
            break
        mk = m.group(2)
        if (mk[0].isdigit()) != ordered or (mk[-1] if ordered else mk) != kind or len(m.group(1)) > list_indent + 3:
            break
        spaces = len((m.group(3) or " ").replace("\t", "    "))
        content = len(m.group(1)) + len(mk) + (spaces if spaces <= 4 else 1)
        item = [m.group(4) or ""]
        first_line = base_line + i
        i += 1
        while i < n:
            line = lines[i]
            if not line.strip():
                j = i
                while j < n and not lines[j].strip():
                    j += 1
                if j < n and _indent(lines[j]) >= content:
                    item.extend([""] * (j - i))
                    i = j
                    continue
                break
            if _indent(line) >= content:
                item.append(_dedent(line, content))
                i += 1
                continue
            if _LIST.match(line) and (_LIST.match(line).group(3) or not _LIST.match(line).group(4)):
                break
            if item[-1].strip() and not _starts_block(line) and _indent(line) > list_indent:
                # A lazy continuation line of the item's paragraph. A line back at the marker's column ends the list
                # instead (CommonMark would continue the paragraph; the guides mean a new paragraph there).
                item.append(line.strip())
                i += 1
                continue
            break
        blocks = _blocks(p, item, first_line)
        if "" in item[1:-1] or (item and not item[-1].strip()):
            if sum(1 for b in blocks if b[0] in ("para", "code", "table", "quote")) > 1:
                loose = True
        items.append(blocks)
        # blank lines between items make the list loose, and the list goes on when the next item follows
        j = i
        while j < n and not lines[j].strip():
            j += 1
        if j > i and j < n:
            m2 = _LIST.match(lines[j])
            if m2 and len(m2.group(1)) <= list_indent + 3 and (m2.group(2)[0].isdigit()) == ordered and \
                    (m2.group(2)[-1] if ordered else m2.group(2)) == kind and (m2.group(3) or not m2.group(4)):
                loose = True
                i = j
                continue
            break
    return ("list", ordered, start, items, loose), i


# --------------------------------------------------------------------------- search sections

def _sections(p):
    stack = []
    current = None
    for block in p.blocks:
        if block[0] == "heading":
            h = block[1]
            while stack and stack[-1].level >= h.level:
                stack.pop()
            stack.append(h)
            current = Section(h, [x.title for x in stack])
            p.sections.append(current)
            continue
        if current is None:
            current = Section(None, [])
            p.sections.append(current)
        current.parts.append(block_plain(block))


def block_plain(block):
    """The plain text of a block, the way search reads it: markers gone, table cells separated by " | "."""
    kind = block[0]
    if kind == "para":
        return inline_plain(" ".join(s.strip() for s in block[1]))
    if kind == "heading":
        return block[1].title
    if kind == "code":
        return block[2]
    if kind == "table":
        rows = [block[2]] + block[3]
        return " / ".join(" | ".join(inline_plain(c) for c in row) for row in rows)
    if kind == "list":
        return " ".join(" ".join(block_plain(b) for b in item) for item in block[3])
    if kind == "quote":
        return " ".join(block_plain(b) for b in block[1])
    return ""


# --------------------------------------------------------------------------- inline

class LinkContext(object):
    """What render needs to know about the other guides. The defaults treat the document as standing alone.

    guide_id                the id of the guide being rendered
    guide_for_file(name)    the guide id shown for a file name (only the base name is used), or None
    anchor_for(gid, slug)   the anchor in guide gid of the heading its file calls slug, or None
    heading_anchor(gid, t)  the anchor of the heading titled t (heading_key match) in guide gid, or None
    """

    def __init__(self, guide_id="", guide_for_file=None, anchor_for=None, heading_anchor=None, image_path=None):
        self.guide_id = guide_id
        self._image_path = image_path   # image_path(target, part) -> absolute file path or None
        self._guide_for_file = guide_for_file
        self._anchor_for = anchor_for
        self._heading_anchor = heading_anchor
        self.links = []               # (href, resolved, text) of every link written

    def guide_for_file(self, name):
        return self._guide_for_file(name) if self._guide_for_file else None

    def image_path(self, target, part=0):
        return self._image_path(target, part) if self._image_path else None

    def anchor_for(self, gid, slug):
        return self._anchor_for(gid, slug) if self._anchor_for else slug

    def heading_anchor(self, gid, title):
        return self._heading_anchor(gid, title) if self._heading_anchor else None


class _Inline(object):
    """State of one inline run: the HTML pieces, the plain pieces, and the guide a code span just named."""

    def __init__(self, ctx, links=True, part=0):
        self.ctx = ctx
        self.links = links and ctx is not None
        self.hint = None
        self.part = part


def inline_plain(s):
    return _inline(s, _Inline(None, links=False))[1]


def inline_html(s, ctx=None, part=0):
    return _inline(s, _Inline(ctx, links=ctx is not None, part=part))[0]


def _find_close(s, start, delim):
    """Index of delim at or after start, skipping code spans and escapes, or None."""
    i, n = start, len(s)
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n:
            i += 2
            continue
        if c == "`":
            j = i
            while j < n and s[j] == "`":
                j += 1
            k = _backtick_close(s, j, j - i)
            i = (k + (j - i)) if k is not None else j
            continue
        if s.startswith(delim, i):
            return i
        i += 1
    return None


def _match_link(s, i):
    """[label](target) at s[i]. Returns (label, target, end) or None."""
    depth = 0
    j, n = i, len(s)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "`":
            k = j
            while k < n and s[k] == "`":
                k += 1
            close = _backtick_close(s, k, k - j)
            j = (close + (k - j)) if close is not None else k
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                break
        j += 1
    if j >= n or j + 1 >= n or s[j + 1] != "(":
        return None
    k = s.find(")", j + 2)
    if k < 0:
        return None
    target = s[j + 2:k].strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1]
    target = target.split(' "')[0].strip()
    if not target:
        return None
    return s[i + 1:j], target, k + 1


def _emph_open(s, i, ch):
    n = len(s)
    if i + 1 >= n or s[i + 1].isspace() or s[i + 1] == ch:
        return False
    if ch == "_" and i > 0 and (s[i - 1].isalnum() or s[i - 1] == "_"):
        return False
    return True


def _emph_close(s, start, ch):
    """Closing single emphasis marker for an opener before start, or None."""
    i, n = start, len(s)
    while True:
        k = _find_close(s, i, ch)
        if k is None:
            return None
        double = (k + 1 < n and s[k + 1] == ch) or (k > 0 and s[k - 1] == ch)
        ok = not s[k - 1].isspace() and not double
        if ch == "_" and k + 1 < n and (s[k + 1].isalnum() or s[k + 1] == "_"):
            ok = False
        if ok and k > start:
            return k
        i = k + 1


def _inline(s, st):
    """(html, plain) of an inline Markdown string."""
    h, p = [], []
    buf = []
    i, n = 0, len(s)

    def flush():
        if buf:
            text = "".join(buf)
            del buf[:]
            h.append(_text_html(text, st))
            p.append(text)

    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in _ESCAPABLE:
            buf.append(s[i + 1])
            i += 2
            continue
        if c == "`":
            j = i
            while j < n and s[j] == "`":
                j += 1
            k = _backtick_close(s, j, j - i)
            if k is None:
                buf.append(s[i:j])
                i = j
                continue
            flush()
            code = s[j:k]
            if len(code) > 2 and code[0] == " " and code[-1] == " " and code.strip():
                code = code[1:-1]
            h.append(_code_html(code, st))
            p.append(code)
            i = k + (j - i)
            continue
        if c == "!" and i + 1 < n and s[i + 1] == "[":
            m = _match_link(s, i + 1)
            if m:
                alt, target, end = m
                flush()
                h.append(_image_html(target, inline_plain(alt), st))
                p.append(re.sub(r"\s*\|\s*\d+\s*$", "", inline_plain(alt)))
                i = end
                continue
        if c == "[":
            m = _match_link(s, i)
            if m:
                label, target, end = m
                flush()
                inner = _Inline(st.ctx, links=False, part=st.part)
                lh, lp = _inline(label, inner)
                h.append(_link_html(target, lh, lp, st))
                p.append(lp)
                i = end
                continue
        if c == "<":
            m = re.match(r"<(https?://[^\s<>]+)>", s[i:])
            if m:
                flush()
                url = m.group(1)
                h.append(_link_html(url, esc(url), url, st))
                p.append(url)
                i += m.end()
                continue
        if (s.startswith("**", i) or s.startswith("__", i)) and i + 2 < n and not s[i + 2].isspace():
            d = s[i:i + 2]
            if not (d == "__" and i > 0 and s[i - 1].isalnum()):
                k = _find_close(s, i + 2, d)
                if k is not None and k > i + 2 and not s[k - 1].isspace():
                    flush()
                    ih, ip = _inline(s[i + 2:k], st)
                    h.append("<b>%s</b>" % ih)
                    p.append(ip)
                    i = k + 2
                    continue
        if c in "*_" and _emph_open(s, i, c):
            k = _emph_close(s, i + 1, c)
            if k is not None:
                flush()
                ih, ip = _inline(s[i + 1:k], st)
                h.append("<i>%s</i>" % ih)
                p.append(ip)
                i = k + 1
                continue
        if c == '"' and st.links:
            k = s.find('"', i + 1)
            if 2 < k - i < 90:
                inner_md = s[i + 1:k]
                plain = inline_plain(inner_md)
                target = _quote_target(plain, st)
                if target:
                    flush()
                    ih, _ip = _inline(inner_md, _Inline(st.ctx, links=False, part=st.part))
                    h.append('"<a href="%s">%s</a>"' % (attr(target), ih))
                    st.ctx.links.append((target, True, plain))
                    p.append('"%s"' % plain)
                    i = k + 1
                    continue
        buf.append(c)
        i += 1
    flush()
    return "".join(h), "".join(p)


IMAGE_MAX_PX = 820      # an image wider than this is shown at this width; the file keeps its own size


def _png_size(path):
    """(width, height) of a PNG from its header, or None."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            import struct
            return struct.unpack(">II", head[16:24])
    except OSError:
        pass
    return None


def _image_html(target, alt, st):
    """An image from the guide's images. A file that is not found shows its caption in place of the picture.
    A caption ending in |N (![The importer|420](images/x.png)) shows the picture N pixels wide."""
    want = None
    m = re.match(r"^(.*?)\s*\|\s*(\d+)\s*$", alt or "")
    if m:
        alt, want = m.group(1), int(m.group(2))
    path = st.ctx.image_path(target, st.part) if st.ctx is not None else None
    if not path:
        return '<i>[Picture not found: %s]</i>' % esc(alt or target)
    from urllib.parse import quote
    url = "file:///" + quote(path.replace("\\", "/"), safe="/:")
    size = _png_size(path)
    w = want or (size[0] if size else None)
    width = ' width="%d"' % min(w, IMAGE_MAX_PX) if w else ""
    return '<img src="%s"%s alt="%s">' % (attr(url), width, attr(alt))


def _text_html(text, st):
    if not st.links or "http" not in text:
        return esc(text)
    out, last = [], 0
    for m in _URL.finditer(text):
        out.append(esc(text[last:m.start()]))
        url = m.group(1)
        out.append(_link_html(url, esc(url), url, st))
        last = m.end()
    out.append(esc(text[last:]))
    return "".join(out)


def _code_html(code, st):
    body = "<code>%s</code>" % esc(code)
    if not st.links:
        return body
    m = _GUIDE_FILE.search(code.strip())
    if m:
        gid = st.ctx.guide_for_file(m.group(1))
        if gid:
            st.hint = gid
            href = "guide:%s" % gid
            st.ctx.links.append((href, True, code))
            return '<a href="%s"><code class="link">%s</code></a>' % (attr(href), esc(code))
    return body


def _quote_target(plain, st):
    key = heading_key(plain)
    if len(key) < 3:
        return None
    for gid in ([st.hint] if st.hint else []) + [st.ctx.guide_id]:
        anchor = st.ctx.heading_anchor(gid, key)
        if anchor:
            return "guide:%s#%s" % (gid, anchor)
    return None


def _link_html(target, label_html, label_plain, st):
    if not st.links:
        return label_html
    href, resolved = resolve_href(target, st.ctx)
    st.ctx.links.append((href, resolved, label_plain))
    return '<a href="%s">%s</a>' % (attr(href), label_html)


def resolve_href(target, ctx):
    """(href for the browser, resolved) of a Markdown link target."""
    t = target.strip()
    low = t.lower()
    if low.startswith(("http://", "https://", "mailto:")):
        return t, True
    if t.startswith("#"):
        anchor = ctx.anchor_for(ctx.guide_id, t[1:])
        return "guide:%s#%s" % (ctx.guide_id, anchor or t[1:]), anchor is not None
    path, _sep, frag = t.partition("#")
    m = _GUIDE_FILE.search(path.replace("/", "\\"))
    if m:
        gid = ctx.guide_for_file(m.group(1))
        if gid:
            if not frag:
                return "guide:%s" % gid, True
            anchor = ctx.anchor_for(gid, frag)
            return "guide:%s#%s" % (gid, anchor or frag), anchor is not None
    return "local:%s" % t, False


# --------------------------------------------------------------------------- render

DARK = {
    "base_px": 18, "mono": "Consolas, 'Courier New', monospace", "text": "#d6d6d6", "muted": "#9a9a9a",
    "heading": "#f2f2f2", "link": "#7ab8ff", "code_bg": "#33373d", "code_fg": "#e8d9a8", "block_bg": "#1f2226",
    "block_head": "#2a2e33", "border": "#4a4f56", "th_bg": "#353a40", "alt_bg": "#262a2e", "row_bg": "#202326",
    "accent": "#3d8fd6", "page_bg": "#1b1d20",
    "h1_fg": "#ffd479", "h2_fg": "#ffd479", "h3_fg": "#8fd0ff", "h4_fg": "#b6e3a8", "strong": "#ffffff", "em": "#a9d4ff",
}


def stylesheet(theme=None):
    """The QTextDocument default style sheet for a theme (colours and base_px)."""
    t = dict(DARK)
    t.update(theme or {})
    px = float(t["base_px"])

    def s(f):
        return "%dpx" % max(1, int(round(px * f)))
    return """
body { color: %(text)s; }
p { margin-top: 0px; margin-bottom: %(pgap)s; line-height: 140%%; }
p.h1 { font-size: %(h1)s; font-weight: bold; color: %(h1_fg)s; text-decoration: underline; margin-top: %(h1top)s; margin-bottom: %(h1gap)s; line-height: 120%%; }
p.h2 { font-size: %(h2)s; font-weight: bold; color: %(h2_fg)s; text-decoration: underline; margin-top: %(h2top)s; margin-bottom: %(hgap)s; line-height: 120%%; }
p.h3 { font-size: %(h3)s; font-weight: bold; color: %(h3_fg)s; margin-top: %(h3top)s; margin-bottom: %(hgap)s; line-height: 120%%; }
p.h4 { font-size: %(h4)s; font-weight: bold; color: %(h4_fg)s; margin-top: %(h4top)s; margin-bottom: %(hgap)s; }
p.h5, p.h6 { font-size: %(h5)s; font-weight: bold; color: %(muted)s; margin-top: %(h4top)s; margin-bottom: %(hgap)s; }
p.missing { color: %(muted)s; }
a { color: %(link)s; text-decoration: underline; }
b { color: %(strong)s; }
i { color: %(em)s; }
code { font-family: %(mono)s; font-size: %(code)s; color: %(code_fg)s; background-color: %(code_bg)s; }
code.link { color: %(link)s; text-decoration: underline; }
pre { font-family: %(mono)s; font-size: %(code)s; color: %(text)s; margin-top: 0px; margin-bottom: 0px; white-space: pre-wrap; }
ul, ol { margin-top: 0px; margin-bottom: %(pgap)s; }
li { margin-bottom: %(ligap)s; line-height: 140%%; }
table.md { border-color: %(border)s; border-style: solid; margin-top: %(tgap)s; margin-bottom: %(pgap)s; }
table.md td, table.md th { border-color: %(border)s; border-style: solid; }
table.wide { border-color: %(border)s; border-style: solid; margin-top: %(tgap)s; margin-bottom: %(pgap)s; }
table.wide td, table.wide th { border-color: %(border)s; border-style: solid; font-size: %(small)s; }
table.wide code { font-size: %(small)s; }
th { background-color: %(th_bg)s; color: %(heading)s; font-weight: bold; text-align: left; }
tr.alt { background-color: %(alt_bg)s; }
tr.row { background-color: %(row_bg)s; }
table.code { background-color: %(block_bg)s; border-color: %(border)s; border-style: solid; margin-top: %(tgap)s; margin-bottom: %(pgap)s; }
td.codehead { background-color: %(block_head)s; color: %(muted)s; font-size: %(small)s; }
td.codebody { background-color: %(block_bg)s; }
table.quote { margin-top: %(tgap)s; margin-bottom: %(pgap)s; }
td.quotebar { background-color: %(accent)s; }
td.quotebody { color: %(muted)s; }
""" % dict(t, pgap=s(0.75), h1=s(2.0), h2=s(1.55), h3=s(1.25), h4=s(1.1), h5=s(1.0), h1top=s(0.4), h1gap=s(0.9),
           h2top=s(1.9), h3top=s(1.4), h4top=s(1.1), hgap=s(0.55), code=s(0.92), ligap=s(0.35), tgap=s(0.3), small=s(0.8))


WIDE_COLUMNS = 6        # a table with more columns than this is drawn in the smaller text


def max_columns(parsed):
    """The column count of the widest table in a parsed document (0 without tables)."""
    best = 0
    stack = list(parsed.blocks)
    while stack:
        b = stack.pop()
        if b[0] == "table":
            best = max(best, len(b[2]))
        elif b[0] == "list":
            for item in b[3]:
                stack.extend(item)
        elif b[0] == "quote":
            stack.extend(b[1])
    return best


def column_widths(header, rows):
    """Percent widths of a table's columns from the length of their text: a column of short names stays narrow and the
    column of sentences gets the room (Qt would otherwise share the width about equally). A column weighs its average
    cell length, at least its header's, at least its longest word (up to 24 characters, so "Skeleton" is never split
    while a long code name may wrap) and at least 6 characters, at most 80."""
    weights = []
    for k in range(len(header)):
        texts = [inline_plain(r[k]) for r in rows if k < len(r)] or [""]
        mean = sum(len(t) for t in texts) / float(len(texts))
        word = max([len(w) for t in texts + [inline_plain(header[k])] for w in t.split()] or [0])
        # A word needs about 1.4 times its letter count in the average letter widths the weights count in, plus the
        # cell padding (about 3 letters).
        weights.append(min(80.0, max(6.0, float(len(inline_plain(header[k]))), mean, 1.4 * min(24, word) + 3)))
    total = float(sum(weights)) or 1.0
    exact = [100.0 * w / total for w in weights]
    out = [int(e) for e in exact]
    # Largest remainders first, so the widths add up to 100 without squeezing any one column.
    for k in sorted(range(len(exact)), key=lambda i: exact[i] - out[i], reverse=True)[:100 - sum(out)]:
        out[k] += 1
    return out


def render(parsed, ctx=None, part=0, cell_padding=None):
    """HTML of a parsed document. ctx is a LinkContext (links resolved against the other guides); part numbers the
    Copy links of this file inside its tab (copy:<part>:<n>)."""
    ctx = ctx or LinkContext()
    pad = cell_padding or 6
    out = []
    for block in parsed.blocks:
        out.append(_render_block(block, ctx, part, pad))
    return "\n".join(out)


def _render_block(block, ctx, part, pad, tight=False):
    kind = block[0]
    if kind == "heading":
        h = block[1]
        level = min(h.level, 6)
        return '<p class="h%d"><a name="%s"></a>%s</p>' % (level, attr(h.anchor),
                                                            _inline(h.inline, _Inline(ctx, links=False, part=part))[0])
    if kind == "para":
        lines = block[1]
        pieces = []
        for k, line in enumerate(lines):
            text = line.strip()
            brk = line.endswith("  ") and k < len(lines) - 1
            pieces.append(text + ("\x00" if brk else ""))
        text = " ".join(pieces)
        body = _inline(text.replace("\x00", ""), _Inline(ctx, part=part))[0] if "\x00" not in text else \
            "<br/>".join(_inline(seg.strip(), _Inline(ctx, part=part))[0] for seg in text.split("\x00"))
        return body if tight else "<p>%s</p>" % body
    if kind == "code":
        lang, code, index = block[1], block[2], block[3]
        return ('<table class="code" width="100%%" cellspacing="0" cellpadding="%d" border="1" style="border-collapse: collapse;">'
                '<tr><td class="codehead" align="right">%s<a href="copy:%d:%d">Copy</a></td></tr>'
                '<tr><td class="codebody"><pre>%s</pre></td></tr></table>'
                % (pad, (esc(lang) + "&nbsp;&nbsp;&nbsp;") if lang else "", part, index, esc(code)))
    if kind == "table":
        aligns, header, rows = block[1], block[2], block[3]
        # A table of many columns (the AdvancedSkeleton matrix) uses a smaller text so its columns keep their words.
        o = ['<table class="%s" width="100%%" cellspacing="0" cellpadding="%d" border="1" style="border-collapse: collapse;">'
             % ("wide" if len(header) > WIDE_COLUMNS else "md", pad), "<tr>"]
        widths = column_widths(header, rows)
        for c, a, w in zip(header, aligns, widths):
            o.append('<th%s width="%d%%" valign="top">%s</th>' % (' align="%s"' % a if a else "", w,
                                                                 _inline(c, _Inline(ctx, part=part))[0]))
        o.append("</tr>")
        for r, row in enumerate(rows):
            o.append('<tr class="%s">' % ("alt" if r % 2 else "row"))
            for c, a in zip(row, aligns):
                o.append('<td%s valign="top">%s</td>' % (' align="%s"' % a if a else "", _inline(c, _Inline(ctx, part=part))[0]))
            o.append("</tr>")
        o.append("</table>")
        return "".join(o)
    if kind == "list":
        ordered, start, items, loose = block[1], block[2], block[3], block[4]
        if ordered and start != 1:
            # Qt's rich text has no start number: a list that does not begin at 1 is written as numbered paragraphs.
            o = []
            for k, item in enumerate(items):
                inner = [_render_block(b, ctx, part, pad, tight=(j == 0 and b[0] == "para")) for j, b in enumerate(item)]
                first = inner[0] if inner and item[0][0] == "para" else ""
                rest = inner[1:] if first else inner
                o.append("<p><b>%d.</b> %s</p>%s" % (start + k, first, "".join(rest)))
            return "".join(o)
        tag = "ol" if ordered else "ul"
        o = ["<%s>" % tag]
        for item in items:
            parts = []
            for j, b in enumerate(item):
                parts.append(_render_block(b, ctx, part, pad, tight=(b[0] == "para" and (j == 0 or not loose))))
                if b[0] == "para" and j + 1 < len(item) and item[j + 1][0] == "para":
                    parts.append("<br/><br/>")
                elif b[0] == "list" and j + 1 < len(item) and item[j + 1][0] == "para":
                    parts.append("")
            o.append("<li>%s</li>" % "".join(parts))
        o.append("</%s>" % tag)
        return "".join(o)
    if kind == "quote":
        inner = "".join(_render_block(b, ctx, part, pad) for b in block[1])
        return ('<table class="quote" width="100%%" cellspacing="0" cellpadding="%d"><tr><td class="quotebar" width="4"></td>'
                '<td class="quotebody">%s</td></tr></table>' % (pad, inner))
    if kind == "hr":
        return "<hr/>"
    return ""


def to_html(text, ctx=None):
    """parse() and render() in one call, for a document that stands alone."""
    return render(parse(text), ctx)
