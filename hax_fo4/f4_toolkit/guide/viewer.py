"""The guide window: one tab per guide, each with its contents on the left and the text on the right, and one search
box over all of them.

Colours come from the application palette (Maya's dark theme), sizes from the toolkit's text size (Settings) times this
window's own zoom (Ctrl+plus, Ctrl+minus, Ctrl+0). The text column is capped to a comfortable line length and centred.
"""
import os
import time

from PySide6 import QtCore, QtGui, QtWidgets

from . import find_topic, load_library, load_state, save_state, user_paths
from . import search as gsearch

OBJECT_NAME = "F4ToolkitGuideWindow"
TITLE = "F4 Toolkit guide"
ZOOM_STEPS = (0.7, 0.8, 0.9, 1.0, 1.1, 1.25, 1.4, 1.6, 1.8, 2.0)
MAX_RECENT = 12
COLUMN_EMS = 46            # the text column is at most this many times the text size wide (about 90 characters)
WIDE_COLUMN_EMS = 66       # the same for a tab that holds a table of many columns
_window = None


# --------------------------------------------------------------------------- sizes and colours

def _common():
    try:
        from .. import common
        return common
    except Exception:
        return None


def toolkit_scale():
    """The toolkit's text size (setting ui_text_scale): the toolkit's own helper when it is there, else the setting."""
    c = _common()
    if c is not None and hasattr(c, "text_scale"):
        try:
            return float(c.text_scale())
        except Exception:
            pass
    up = user_paths()
    if up is not None and hasattr(up, "ui_text_scale"):
        try:
            return float(up.ui_text_scale())
        except Exception:
            pass
    return 1.5


def base_font_px():
    """Maya's interface font size in logical pixels, the toolkit's base before its text size."""
    c = _common()
    if c is not None and hasattr(c, "app_font_px"):
        try:
            return float(c.app_font_px())
        except Exception:
            pass
    f = QtWidgets.QApplication.font()
    if f.pixelSize() > 0:
        return float(f.pixelSize())
    screen = QtGui.QGuiApplication.primaryScreen()
    dpi = screen.logicalDotsPerInch() if screen is not None else 96.0
    return max(8.0, f.pointSizeF() * (dpi or 96.0) / 72.0)


def _mix(a, b, t):
    return QtGui.QColor.fromRgbF(a.redF() * (1 - t) + b.redF() * t, a.greenF() * (1 - t) + b.greenF() * t,
                                 a.blueF() * (1 - t) + b.blueF() * t)


def _lum(c):
    def ch(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c.redF()) + 0.7152 * ch(c.greenF()) + 0.0722 * ch(c.blueF())


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# The guide's text fonts, first installed wins: (family, size factor, letter spacing in percent). Bahnschrift ships with
# Windows 10 and 11: squared DIN shapes at a normal width. Agency FB (with Office) has the same shapes but is narrow, so
# it gets a little more size and letter spacing.
GUIDE_FONTS = (("Bahnschrift", 1.0, 100.0), ("Agency FB", 1.08, 103.0))


def guide_font_entry():
    """(family, size factor, letter spacing) of the first installed font of GUIDE_FONTS, else ("", 1.0, 100.0)."""
    try:
        have = set(QtGui.QFontDatabase.families())
    except Exception:
        have = set()
    for entry in GUIDE_FONTS:
        if entry[0] in have:
            return entry
    return ("", 1.0, 100.0)


def guide_family():
    """The guide's text font family, or "" for the application's own font."""
    return guide_font_entry()[0]


def guide_font(px):
    """The guide font at a pixel size, with the letter spacing; the application font when neither guide font is there."""
    f = QtGui.QFont(QtWidgets.QApplication.font())
    family, _size, spacing = guide_font_entry()
    if family:
        f.setFamily(family)
        if spacing != 100.0:
            f.setLetterSpacing(QtGui.QFont.SpacingType.PercentageSpacing, spacing)
    f.setPixelSize(max(1, int(px)))
    return f


def palette_theme(base_px):
    """The reading pane's colours, worked out from the application palette, and the text size."""
    pal = QtWidgets.QApplication.palette()
    page = pal.color(QtGui.QPalette.ColorRole.Base)
    text = pal.color(QtGui.QPalette.ColorRole.Text)
    dark = page.lightnessF() < 0.5
    if _contrast(text, page) < 4.5:
        text = QtGui.QColor("#dddddd" if dark else "#202020")
    white, black = QtGui.QColor("#ffffff"), QtGui.QColor("#000000")
    link = pal.color(QtGui.QPalette.ColorRole.Link)
    if _contrast(link, page) < 4.5:
        link = QtGui.QColor("#7ab8ff" if dark else "#0b5cad")
    accent = pal.color(QtGui.QPalette.ColorRole.Highlight)
    code_fg = _mix(text, QtGui.QColor("#f0c674" if dark else "#8a4b00"), 0.55)
    if dark:
        text = _mix(text, white, 0.6)          # brighter body text on the dark page
    t = {
        "base_px": base_px, "mono": "Consolas, 'Courier New', monospace", "page_bg": page.name(), "text": text.name(),
        "muted": _mix(text, page, 0.32).name(), "heading": _mix(text, white if dark else black, 0.45).name(),
        "link": link.name(), "code_bg": _mix(page, text, 0.11).name(), "code_fg": code_fg.name(),
        "block_bg": _mix(page, black if dark else white, 0.22 if dark else 0.6).name(),
        "block_head": _mix(page, text, 0.09).name(), "border": _mix(page, text, 0.24).name(),
        "th_bg": _mix(page, text, 0.15).name(), "alt_bg": _mix(page, text, 0.055).name(), "row_bg": page.name(),
        "accent": accent.name(),
        "mark_bg": "#8a6a10" if dark else "#ffe08a", "mark_fg": "#ffffff" if dark else "#000000",
        "current_bg": "#e08a1e" if dark else "#ff9d2e", "current_fg": "#000000",
        # Colours that tell the kinds of text apart: headings by level, bold, italics.
        "h1_fg": "#ffd479" if dark else "#8a5a00", "h2_fg": "#ffd479" if dark else "#8a5a00",
        "h3_fg": "#8fd0ff" if dark else "#0b5cad", "h4_fg": "#b6e3a8" if dark else "#2e7d32",
        "strong": "#ffffff" if dark else "#000000", "em": "#a9d4ff" if dark else "#1f4e79",
    }
    return t


# --------------------------------------------------------------------------- the reading pane

class GuideBrowser(QtWidgets.QTextBrowser):
    zoomRequested = QtCore.Signal(int)

    def __init__(self, parent=None):
        super(GuideBrowser, self).__init__(parent)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # Lines break between words, and inside a word only when the word alone is wider than its table column (long
        # code names in the wide tables); markdown_html.column_widths gives every column room for its ordinary words.
        self.setWordWrapMode(QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.column_px = 900
        self.pad_px = 24
        # [(anchor, character position)] in document order. Positions only: a QTextBlock kept across setHtml points
        # into freed memory (QTextDocumentLayout::blockBoundingRect then reads it: the access violation of 2026-11-16).
        self.headings = []
        self.rebuilding = False       # True while the text is replaced: every layout question waits until it ends
        self.marks = []               # [(start, end)] of the marked words
        self.current_mark = -1
        self.theme = {}
        self.pending = None           # a heading to go to once the pane has a size

    def wheelEvent(self, event):
        if event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            self.zoomRequested.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
            return
        super(GuideBrowser, self).wheelEvent(event)

    def resizeEvent(self, event):
        super(GuideBrowser, self).resizeEvent(event)
        if self.rebuilding:
            return
        self.update_column()
        QtCore.QTimer.singleShot(0, self.fix_overflow)
        if self.pending and self.layout_ready():
            QtCore.QTimer.singleShot(0, self._apply_pending)

    def update_column(self, force=False):
        """Centre a text column of at most column_px in the viewport (wide tables may still make it wider)."""
        doc = self.document()
        frame = doc.rootFrame()
        fmt = frame.frameFormat()
        # Whole pixels, one spare: a fractional margin can leave the text one pixel wider than the pane, which shows a
        # horizontal scroll bar for nothing.
        margin = max(self.pad_px, (self.viewport().width() - self.column_px) // 2 + 1)
        if force or abs(fmt.leftMargin() - margin) > 0.5 or abs(fmt.rightMargin() - margin) > 0.5:
            fmt.setLeftMargin(margin)
            fmt.setRightMargin(margin)
            fmt.setTopMargin(self.pad_px)
            fmt.setBottomMargin(self.pad_px * 3)
            frame.setFrameFormat(fmt)

    def index_headings(self, anchors):
        wanted = set(anchors)
        out = []
        block = self.document().begin()
        while block.isValid():
            it = block.begin()
            seen = 0
            while not it.atEnd() and seen < 4:
                frag = it.fragment()
                names = [n for n in frag.charFormat().anchorNames() if n in wanted]
                if names:
                    out.append((names[0], block.position()))
                    break
                it += 1
                seen += 1
            block = block.next()
        self.headings = out

    def block_at(self, position):
        """The live block at a character position of the current text, or None (during a rebuild, or a position past
        the end). Blocks are looked up at use and never kept."""
        if self.rebuilding:
            return None
        doc = self.document()
        if position < 0 or position >= doc.characterCount():
            return None
        block = doc.findBlock(position)
        return block if block.isValid() else None

    def heading_block(self, anchor):
        for a, pos in self.headings:
            if a == anchor:
                return self.block_at(pos)
        return None

    def block_top(self, block):
        if block is None or self.rebuilding or not block.isValid():
            return 0.0
        return self.document().documentLayout().blockBoundingRect(block).top()

    def position_top(self, position):
        return self.block_top(self.block_at(position))

    def layout_ready(self):
        """True once the text has been laid out at the pane's width (not before the window is first shown)."""
        return not self.rebuilding and self.document().pageSize().width() > 0 and self.viewport().width() > 50

    def _apply_pending(self):
        if self.rebuilding:
            return
        anchor, self.pending = self.pending, None
        if anchor and self.layout_ready():
            self.scroll_to(anchor)

    def scroll_to(self, anchor):
        """Put the heading of anchor at the top of the pane. Returns False when the anchor is not in this text.
        Before the pane has a size the move waits for its first resize."""
        block = self.heading_block(anchor) if anchor else None
        bar = self.verticalScrollBar()
        if anchor and block is None:
            return False
        if not self.layout_ready():
            self.pending = anchor or None
            return True
        self.pending = None
        # A little room above the heading, so it does not sit against the edge of the pane.
        room = self.document().defaultFont().pixelSize() * 0.6
        bar.setValue(0 if block is None else max(0, int(self.block_top(block) - room)))
        return True

    def fix_overflow(self):
        """Hide a horizontal scroll bar that would scroll a pixel or two only (rounding in table widths); show it
        when a wide table really is wider than the pane."""
        if self.rebuilding:
            return
        bar = self.horizontalScrollBar()
        width = self.document().size().width()
        over = width - self.viewport().width()
        policy = QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff if over <= 4 else QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        if self.horizontalScrollBarPolicy() != policy:
            self.setHorizontalScrollBarPolicy(policy)
        if policy == QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff:
            bar.setValue(0)

    def anchor_at_top(self):
        """The heading the reader is in: the last heading that starts above a line near the top of the pane."""
        if not self.headings or self.rebuilding:
            return ""
        if not self.layout_ready():
            return self.pending or self.headings[0][0]
        y = self.verticalScrollBar().value() + self.viewport().height() * 0.12 + 4
        current = self.headings[0][0]
        for a, pos in self.headings:
            if self.position_top(pos) <= y:
                current = a
            else:
                break
        return current

    def section_range(self, anchor):
        """(start, end) document positions of the section under anchor."""
        for k, (a, pos) in enumerate(self.headings):
            if a == anchor:
                end = self.headings[k + 1][1] if k + 1 < len(self.headings) else self.document().characterCount()
                return pos, end
        return 0, self.document().characterCount()

    def heading_visible_near_top(self, anchor):
        """True when the heading of anchor is on screen in the top quarter of the pane, or on screen with the pane
        scrolled to its end (a heading near the end cannot reach the top)."""
        block = self.heading_block(anchor)
        if block is None:
            return False
        y = self.block_top(block) - self.verticalScrollBar().value()
        h = self.viewport().height()
        bar = self.verticalScrollBar()
        if 0 <= y <= h * 0.25:
            return True
        return bar.value() >= bar.maximum() and 0 <= y < h

    # ---- marks
    def find_marks(self, query):
        phrase, words = gsearch.tokenize(query)
        if not words:
            return []
        doc = self.document()
        sep = "[\\s\\u00a0]+"

        def find_all(pattern, cap=4000):
            rx = QtCore.QRegularExpression(pattern, QtCore.QRegularExpression.PatternOption.CaseInsensitiveOption)
            out = []
            cur = QtGui.QTextCursor(doc)
            while len(out) < cap:
                cur = doc.find(rx, cur)
                if cur.isNull() or cur.selectionEnd() <= cur.selectionStart():
                    break
                out.append((cur.selectionStart(), cur.selectionEnd()))
            return out
        esc = QtCore.QRegularExpression.escape
        if len(words) > 1:
            found = find_all(sep.join(esc(w) for w in words))
            if found:
                return found
        spans = sorted(s for w in words for s in find_all(esc(w)))
        merged = []
        for a, b in spans:
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        return merged

    def set_marks(self, marks, current=-1):
        self.marks = list(marks)
        self.current_mark = current if marks else -1
        self._paint_marks()

    def _paint_marks(self):
        t = self.theme
        normal = QtGui.QTextCharFormat()
        normal.setBackground(QtGui.QColor(t.get("mark_bg", "#8a6a10")))
        normal.setForeground(QtGui.QColor(t.get("mark_fg", "#ffffff")))
        strong = QtGui.QTextCharFormat()
        strong.setBackground(QtGui.QColor(t.get("current_bg", "#e08a1e")))
        strong.setForeground(QtGui.QColor(t.get("current_fg", "#000000")))
        sels = []
        doc = self.document()
        for k, (a, b) in enumerate(self.marks):
            sel = QtWidgets.QTextEdit.ExtraSelection()
            cur = QtGui.QTextCursor(doc)
            cur.setPosition(a)
            cur.setPosition(b, QtGui.QTextCursor.MoveMode.KeepAnchor)
            sel.cursor = cur
            sel.format = strong if k == self.current_mark else normal
            sels.append(sel)
        self.setExtraSelections(sels)

    def show_mark(self, k):
        """Make mark k the current one and scroll it into view (about a third down the pane)."""
        if not self.marks:
            return False
        k %= len(self.marks)
        self.current_mark = k
        self._paint_marks()
        cur = QtGui.QTextCursor(self.document())
        cur.setPosition(self.marks[k][0])
        rect = self.cursorRect(cur)
        bar = self.verticalScrollBar()
        h = self.viewport().height()
        if rect.top() < h * 0.08 or rect.bottom() > h * 0.85:
            bar.setValue(int(bar.value() + rect.top() - h / 3.0))
        return True

    def mark_visible(self, k):
        if not (0 <= k < len(self.marks)):
            return False
        cur = QtGui.QTextCursor(self.document())
        cur.setPosition(self.marks[k][0])
        rect = self.cursorRect(cur)
        return 0 <= rect.top() and rect.bottom() <= self.viewport().height()


class GuidePage(QtWidgets.QWidget):
    """One tab: the contents tree and the reading pane."""

    def __init__(self, window, tab):
        super(GuidePage, self).__init__()
        self.window_ = window
        self.tab_id = tab.id
        self.title = tab.title
        self.dirty = True
        self.pinned = None            # the anchor the window just went to (kept as current while the pane cannot move)
        self.toc_items = {}
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.toc = QtWidgets.QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.toc.setObjectName("F4GuideContents")
        self.toc.setToolTip("Contents of this guide. Click a heading to go there; the heading you are reading is "
                            "highlighted as you scroll.")
        self.toc.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
        self.toc.setUniformRowHeights(False)
        self.browser = GuideBrowser()
        self.browser.setObjectName("F4GuideText")
        self.splitter.addWidget(self.toc)
        self.splitter.addWidget(self.browser)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setChildrenCollapsible(True)
        lay.addWidget(self.splitter)
        self.toc.itemClicked.connect(self._toc_clicked)
        self.toc.itemActivated.connect(self._toc_clicked)
        self.browser.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.browser.anchorClicked.connect(lambda url: window.follow_link(url, self))
        self.browser.highlighted.connect(window.link_hovered)
        self.browser.zoomRequested.connect(window.zoom_step)
        self.set_tab(tab)

    def set_tab(self, tab):
        self.tab = tab
        self.dirty = True
        self.toc.clear()
        self.toc_items = {}
        stack = []
        for h in tab.headings:
            item = QtWidgets.QTreeWidgetItem([h.title])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, h.anchor)
            item.setToolTip(0, h.title)
            while stack and stack[-1][0] >= h.level:
                stack.pop()
            if stack:
                stack[-1][1].addChild(item)
            else:
                self.toc.addTopLevelItem(item)
            stack.append((h.level, item))
            self.toc_items[h.anchor] = item
        self.toc.expandAll()

    def anchors(self):
        return [h.anchor for h in self.tab.headings]

    def render(self, html, css, font, theme, column_px, pad_px, keep_anchor=None):
        b = self.browser
        b.theme = theme
        b.column_px = column_px
        b.pad_px = pad_px
        doc = b.document()
        doc.setDefaultStyleSheet(css)
        doc.setDefaultFont(font)
        doc.setDocumentMargin(0)
        b.setStyleSheet("QTextBrowser { background-color: %s; color: %s; border: none; }" % (theme["page_bg"], theme["text"]))
        # setHtml moves the scroll bars while it replaces the text: their slots must not run then (they asked the
        # layout about blocks of the old text: the access violation in QTextDocumentLayout::blockBoundingRect of
        # 2026-11-16). The marks and the heading index are emptied first, the browser says it is rebuilding (every
        # layout question returns early), and the scroll bars' signals are blocked until the text is in.
        b.set_marks([])
        b.headings = []
        b.rebuilding = True
        bars = (b.verticalScrollBar(), b.horizontalScrollBar())
        blocked = [bar.blockSignals(True) for bar in bars]
        try:
            b.setHtml(html)
            doc.setDocumentMargin(0)
        finally:
            b.rebuilding = False
            for bar, was in zip(bars, blocked):
                bar.blockSignals(was)
        b.update_column(force=True)
        b.fix_overflow()
        b.index_headings(self.anchors())
        b.set_marks([])
        self.dirty = False
        if keep_anchor:
            self.go_to(keep_anchor)
        else:
            self.pinned = None
            self.highlight_toc(b.headings[0][0] if b.headings else "")

    def go_to(self, anchor):
        self.pinned = anchor or None
        self.browser.scroll_to(anchor)
        self.highlight_toc(anchor or (self.browser.headings[0][0] if self.browser.headings else ""))

    def highlight_toc(self, anchor):
        item = self.toc_items.get(anchor)
        if item is None or self.toc.currentItem() is item:
            return
        self.toc.blockSignals(True)
        self.toc.setCurrentItem(item)
        self.toc.scrollToItem(item, QtWidgets.QAbstractItemView.ScrollHint.EnsureVisible)
        self.toc.blockSignals(False)

    def current_anchor(self):
        bar = self.browser.verticalScrollBar()
        if self.pinned and (bar.value() >= bar.maximum() or self.browser.heading_visible_near_top(self.pinned)):
            return self.pinned
        return self.browser.anchor_at_top()

    def current_toc_anchor(self):
        item = self.toc.currentItem()
        return item.data(0, QtCore.Qt.ItemDataRole.UserRole) if item is not None else None

    def _toc_clicked(self, item, _column=0):
        anchor = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        self.window_.go_to(self.tab_id, anchor, push=True)

    def _scrolled(self, _value):
        if self.browser.rebuilding or not self.window_.alive():
            return
        if self.pinned and not self.browser.heading_visible_near_top(self.pinned):
            bar = self.browser.verticalScrollBar()
            if bar.value() < bar.maximum():
                self.pinned = None
        anchor = self.current_anchor()
        self.highlight_toc(anchor)
        self.window_.section_changed(self)


class GuideTabBar(QtWidgets.QTabBar):
    """The guide's tabs, drawn here so one tab can have its own colour (a style sheet cannot pick a tab).

    The open tab is bold, on a lighter background, underlined in the accent colour. Others are muted and
    turn brighter under the mouse. The tab whose data is START_TAB ("Start here") is green in every state."""

    START_TAB = "start"
    START_COLOUR = "#3fae6a"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.colours = {}

    def set_colours(self, theme, pad):
        self.colours = dict(theme)
        self.pad = pad
        self.updateGeometry()
        self.update()

    def _bold(self):
        f = QtGui.QFont(self.font())
        f.setBold(True)
        return f

    def tabSizeHint(self, index):
        pad = getattr(self, "pad", 4)
        fm = QtGui.QFontMetrics(self._bold())
        return QtCore.QSize(fm.horizontalAdvance(self.tabText(index)) + pad * 6 + 2, fm.height() + pad * 2 + 4)

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        self.update()
        super().mouseMoveEvent(event)

    def paintEvent(self, event):
        c = self.colours
        if not c:
            return super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
        hover = self.tabAt(self.mapFromGlobal(QtGui.QCursor.pos()))
        start = QtGui.QColor(self.START_COLOUR)
        for i in range(self.count()):
            r = self.tabRect(i).adjusted(0, 0, -2, 0)
            if not r.intersects(event.rect()):
                continue
            selected = i == self.currentIndex()
            is_start = self.tabData(i) == self.START_TAB
            bg = QtGui.QColor(c["th_bg"] if selected else c["block_bg"])
            if is_start:
                bg = _mix(bg, start, 0.32 if selected else 0.18)
            painter.fillRect(r, bg)
            painter.setPen(QtGui.QColor(c["border"]))
            painter.drawRect(r.adjusted(0, 0, -1, -1))
            line = start if is_start else (QtGui.QColor(c["accent"]) if selected else
                                          QtGui.QColor(c["border"]) if i == hover else bg)
            painter.fillRect(QtCore.QRect(r.left(), r.bottom() - 2, r.width(), 3), line)
            if is_start:
                fg = start.lighter(135) if selected or i == hover else start
            else:
                fg = QtGui.QColor(c["heading"] if selected else c["text"] if i == hover else c["muted"])
            painter.setFont(self._bold() if selected else self.font())
            painter.setPen(fg)
            painter.drawText(r.adjusted(0, 0, 0, -3), QtCore.Qt.AlignmentFlag.AlignCenter, self.tabText(i))
        painter.end()


class GuideTabs(QtWidgets.QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(GuideTabBar(self))


class ResultDelegate(QtWidgets.QStyledItemDelegate):
    """Draws a search result: its "Guide > Section" line and the snippet with the words marked."""

    def __init__(self, window):
        super(ResultDelegate, self).__init__(window)
        self.window_ = window

    def _doc(self, index, width):
        doc = QtGui.QTextDocument()
        doc.setDefaultFont(self.window_.ui_font)
        doc.setDocumentMargin(0)
        doc.setHtml(index.data(QtCore.Qt.ItemDataRole.UserRole + 1) or "")
        doc.setTextWidth(max(80, width))
        return doc

    def _pad(self):
        return max(4, int(self.window_.ui_px * 0.45))

    def paint(self, painter, option, index):
        painter.save()
        rect = option.rect
        pal = option.palette
        if option.state & QtWidgets.QStyle.StateFlag.State_Selected:
            painter.fillRect(rect, _mix(pal.color(QtGui.QPalette.ColorRole.Base), pal.color(QtGui.QPalette.ColorRole.Highlight), 0.55))
        elif index.row() % 2:
            painter.fillRect(rect, _mix(pal.color(QtGui.QPalette.ColorRole.Base), pal.color(QtGui.QPalette.ColorRole.Text), 0.05))
        pad = self._pad()
        doc = self._doc(index, rect.width() - 2 * pad)
        painter.translate(rect.left() + pad, rect.top() + pad)
        ctx = QtGui.QAbstractTextDocumentLayout.PaintContext()
        ctx.palette.setColor(QtGui.QPalette.ColorRole.Text, pal.color(QtGui.QPalette.ColorRole.Text))
        doc.documentLayout().draw(painter, ctx)
        painter.restore()

    def sizeHint(self, option, index):
        pad = self._pad()
        view = self.window_.results
        width = (view.viewport().width() if view is not None else 400) - 2 * pad
        doc = self._doc(index, width)
        return QtCore.QSize(int(width + 2 * pad), int(doc.size().height() + 2 * pad))


# --------------------------------------------------------------------------- the window

class GuideWindow(QtWidgets.QWidget):
    def __init__(self, parent=None, topic=None):
        super(GuideWindow, self).__init__(parent)
        self.setObjectName(OBJECT_NAME)
        self.setWindowFlags(QtCore.Qt.WindowType.Window)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(TITLE)
        self.state = load_state()
        self.zoom = self._clean_zoom(self.state.get("zoom", 1.0))
        self.scale = toolkit_scale()
        self.ui_px = 12
        self.base_px = 18
        self.ui_font = QtGui.QFont(QtWidgets.QApplication.font())
        self.theme = {}
        self.css = ""
        self.lib = None
        self.pages = {}
        self.results_data = []
        self.active_query = ""
        self.history = []
        self._pending_state = {}
        self._render_depth = 0        # >0 while a page re-renders (the text size poll waits)
        self._closing = False
        self._build()
        self._sizes()
        self.reload(first=True)
        self._restore(topic)
        # Follow the toolkit's text size live: its Settings page changes it while this window is open.
        self._scale_timer = QtCore.QTimer(self)
        self._scale_timer.setInterval(600)
        self._scale_timer.timeout.connect(self._poll_scale)
        self._scale_timer.start()

    # ---- build
    def _build(self):
        outer = QtWidgets.QVBoxLayout(self)
        self._outer = outer
        top = QtWidgets.QHBoxLayout()
        self._top = top
        self.back_button = QtWidgets.QPushButton("Back")
        self.back_button.setToolTip("Go back to where you were before the last link, result or contents click (Alt+Left)")
        self.back_button.clicked.connect(self.go_back)
        self.back_button.setEnabled(False)
        self.search_box = QtWidgets.QLineEdit()
        self.search_box.setObjectName("F4GuideSearch")
        self.search_box.setPlaceholderText("Search all guides: words in any order, control names, button labels (Ctrl+F)")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setToolTip("Searches every guide as you type, also inside tables and code. Enter opens the selected "
                                   "result, Down and Up pick one, Esc clears.")
        self.search_box.installEventFilter(self)
        self.recent_button = QtWidgets.QToolButton()
        self.recent_button.setText("Recent")
        self.recent_button.setToolTip("Searches you opened a result of. Pick one to search it again.")
        self.recent_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.recent_menu = QtWidgets.QMenu(self.recent_button)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.recent_button.setMenu(self.recent_menu)
        self.scope_box = QtWidgets.QCheckBox("This guide only")
        self.scope_box.setToolTip("Search only the guide of the open tab")
        self.scope_box.setChecked(bool(self.state.get("this_guide_only", False)))
        self.scope_box.toggled.connect(self._scope_toggled)
        self.prev_button = QtWidgets.QPushButton("Previous")
        self.prev_button.setToolTip("Previous marked word in the text (Shift+F3)")
        self.prev_button.clicked.connect(lambda: self.step_mark(-1))
        self.next_button = QtWidgets.QPushButton("Next")
        self.next_button.setToolTip("Next marked word in the text (F3)")
        self.next_button.clicked.connect(lambda: self.step_mark(1))
        self.match_label = QtWidgets.QLabel("")
        self.match_label.setToolTip("Which marked word is the current one, of how many in this guide")
        self.reload_button = QtWidgets.QPushButton("Reload")
        self.reload_button.setToolTip("Read the guide files again (after someone edited them), keeping your place")
        self.reload_button.clicked.connect(lambda: self.reload())
        self.zoom_out_button = QtWidgets.QPushButton("A-")
        self.zoom_out_button.setToolTip("Smaller text in this window (Ctrl+minus)")
        self.zoom_out_button.clicked.connect(lambda: self.zoom_step(-1))
        self.zoom_button = QtWidgets.QPushButton("100 %")
        self.zoom_button.setToolTip("This window's text size on top of the toolkit's text size. Click to go back to 100 % "
                                    "(Ctrl+0).")
        self.zoom_button.clicked.connect(lambda: self.set_zoom(1.0))
        self.zoom_in_button = QtWidgets.QPushButton("A+")
        self.zoom_in_button.setToolTip("Bigger text in this window (Ctrl+plus)")
        self.zoom_in_button.clicked.connect(lambda: self.zoom_step(1))
        for w in (self.back_button, self.search_box, self.recent_button, self.scope_box, self.prev_button, self.next_button,
                  self.match_label):
            top.addWidget(w, 1 if w is self.search_box else 0)
        outer.addLayout(top)

        self.vsplit = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        self.results_box = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(self.results_box)
        rl.setContentsMargins(0, 0, 0, 0)
        self.results_label = QtWidgets.QLabel("")
        self.results_label.setObjectName("F4GuideResultsLabel")
        self.results = QtWidgets.QListWidget()
        self.results.setObjectName("F4GuideResults")
        self.results.setItemDelegate(ResultDelegate(self))
        self.results.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.results.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.results.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setWordWrap(True)
        self.results.setToolTip("Click a result, or press Enter, to open its section with the words marked")
        self.results.itemClicked.connect(lambda item: self.open_result(self.results.row(item)))
        self.results.itemActivated.connect(lambda item: self.open_result(self.results.row(item)))
        rl.addWidget(self.results_label)
        rl.addWidget(self.results, 1)
        self.results_box.setVisible(False)
        self.tabs = GuideTabs()
        self.tabs.setObjectName("F4GuideTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.vsplit.addWidget(self.results_box)
        self.vsplit.addWidget(self.tabs)
        self.vsplit.setStretchFactor(0, 0)
        self.vsplit.setStretchFactor(1, 1)
        self.vsplit.setChildrenCollapsible(False)
        outer.addWidget(self.vsplit, 1)

        bottom = QtWidgets.QHBoxLayout()
        self.source_label = QtWidgets.QLabel("")
        self.source_label.setObjectName("F4GuideSource")
        self.source_label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.source_label.linkActivated.connect(self._open_folder)
        self.source_label.setToolTip("The file this tab shows. Open folder shows it in Explorer.")
        self.message_label = QtWidgets.QLabel("")
        self.message_label.setObjectName("F4GuideMessage")
        self.message_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        bottom.addWidget(self.source_label, 3)
        bottom.addWidget(self.message_label, 2)
        for w in (self.reload_button, self.zoom_out_button, self.zoom_button, self.zoom_in_button):
            bottom.addWidget(w, 0)
        self._bottom = bottom
        outer.addLayout(bottom)
        # Labels whose text can be long (file paths, link targets, the results line) must never widen the window:
        # they take the width they are given and cut the rest.
        for label in (self.source_label, self.message_label, self.results_label):
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            label.setMinimumWidth(10)
        bar = self.tabs.tabBar()
        bar.setUsesScrollButtons(True)
        bar.setElideMode(QtCore.Qt.TextElideMode.ElideNone)
        bar.setExpanding(False)

        self._debounce = QtCore.QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(220)
        self._debounce.timeout.connect(self.run_search)
        self.search_box.textChanged.connect(lambda _t: self._debounce.start())
        self._save_timer = QtCore.QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(900)
        self._save_timer.timeout.connect(self._flush_state)
        self._message_timer = QtCore.QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.setInterval(5000)
        self._message_timer.timeout.connect(lambda: self.message_label.setText(""))

        def shortcut(keys, fn):
            for k in keys:
                s = QtGui.QShortcut(QtGui.QKeySequence(k), self)
                s.setContext(QtCore.Qt.ShortcutContext.WindowShortcut)
                s.activated.connect(fn)
                # Maya registers some keys application-wide (Ctrl+0 among them); Qt then calls the key ambiguous and
                # fires neither. In this window the guide's meaning wins.
                s.activatedAmbiguously.connect(fn)
        shortcut(["Ctrl+F"], self.focus_search)
        shortcut(["F3"], lambda: self.step_mark(1))
        shortcut(["Shift+F3"], lambda: self.step_mark(-1))
        shortcut(["Ctrl++", "Ctrl+=", "Ctrl+Shift+="], lambda: self.zoom_step(1))
        shortcut(["Ctrl+-"], lambda: self.zoom_step(-1))
        shortcut(["Ctrl+0"], lambda: self.set_zoom(1.0))
        shortcut(["Escape"], self.clear_search)
        shortcut(["Alt+Left"], self.go_back)

    # ---- sizes
    @staticmethod
    def _clean_zoom(z):
        try:
            z = float(z)
        except (TypeError, ValueError):
            return 1.0
        return min(ZOOM_STEPS, key=lambda s: abs(s - z))

    def _sizes(self):
        """Work out the text sizes from the toolkit's text size and this window's zoom, and style the controls."""
        base = base_font_px()
        self.ui_px = max(8, int(round(base * self.scale)))
        self.base_px = max(8, int(round(base * self.scale * self.zoom)))
        size = guide_font_entry()[1]
        if size != 1.0:
            self.base_px = max(8, int(round(self.base_px * size)))
            self.ui_px = max(8, int(round(self.ui_px * size)))
        self.ui_font = guide_font(self.ui_px)
        self.setFont(self.ui_font)
        self.theme = palette_theme(self.base_px)
        from .markdown_html import stylesheet
        self.css = stylesheet(self.theme)
        pad = max(3, int(self.ui_px * 0.3))
        accent = self.theme["accent"]
        self.setStyleSheet(
            "QWidget#%(n)s, QWidget#%(n)s QWidget { font-size: %(px)dpx;%(family)s }\n"
            "QLineEdit#F4GuideSearch { padding: %(pad)dpx %(pad2)dpx; }\n"
            "QTreeWidget#F4GuideContents::item { padding: %(ipad)dpx 2px; }\n"
            "QTreeWidget#F4GuideContents::item:selected { background-color: %(acc)s; color: #ffffff; }\n"
            "QLabel#F4GuideResultsLabel { font-weight: bold; padding: %(pad)dpx 0px; }\n"
            "QLabel#F4GuideSource, QLabel#F4GuideMessage { color: %(muted)s; }\n"
            % {"n": OBJECT_NAME, "px": self.ui_px, "pad": pad, "pad2": pad * 2, "ipad": max(1, pad // 2), "acc": accent,
               "muted": self.theme["muted"],
               "family": (' font-family: "%s";' % guide_family()) if guide_family() else ""})
        self.tabs.tabBar().set_colours(self.theme, pad)
        m = max(4, int(self.ui_px * 0.5))
        self._outer.setContentsMargins(m, m, m, m)
        self._outer.setSpacing(m)
        self._top.setSpacing(max(3, m // 2))
        self._bottom.setSpacing(max(3, m // 2))
        self.zoom_button.setText("%d %%" % int(round(self.zoom * 100)))
        self.zoom_button.setEnabled(abs(self.zoom - 1.0) > 1e-6)
        self.zoom_out_button.setEnabled(self.zoom > ZOOM_STEPS[0] + 1e-6)
        self.zoom_in_button.setEnabled(self.zoom < ZOOM_STEPS[-1] - 1e-6)

    def _font(self):
        return guide_font(self.base_px)

    def column_px(self, page=None):
        """The text column's width cap. A tab with a table of many columns gets a wider column."""
        from .markdown_html import WIDE_COLUMNS, max_columns
        wide = page is not None and any(max_columns(p.parsed) > WIDE_COLUMNS for p in page.tab.parts if p.parsed)
        return int(self.base_px * (WIDE_COLUMN_EMS if wide else COLUMN_EMS))

    def apply_sizes(self):
        """Re-render after a text size or zoom change, keeping the reader's place in the open tab."""
        page = self.current_page()
        keep = page.current_anchor() if page is not None and not page.dirty else None
        self._sizes()
        for p in self.pages.values():
            p.dirty = True
        if page is not None:
            self._render(page, keep)
        self.results.doItemsLayout()

    def alive(self):
        """False once the window is closing or its C++ side is gone (a queued slot may still arrive then)."""
        return not self._closing and _alive(self)

    def _poll_scale(self):
        if self._render_depth or not self.isVisible() or not self.alive():
            return
        s = toolkit_scale()
        if abs(s - self.scale) > 1e-6:
            self.scale = s
            self.apply_sizes()

    def zoom_step(self, direction):
        i = ZOOM_STEPS.index(self._clean_zoom(self.zoom))
        self.set_zoom(ZOOM_STEPS[max(0, min(len(ZOOM_STEPS) - 1, i + direction))])

    def set_zoom(self, z):
        z = self._clean_zoom(z)
        if abs(z - self.zoom) < 1e-6:
            self._sizes()
            return
        self.zoom = z
        self.apply_sizes()
        self.say("Text size %d %% of the toolkit's" % int(round(z * 100)))
        self._queue_state(zoom=z)

    # ---- content
    def reload(self, first=False):
        """Read every guide file again and rebuild the tabs and the search index, keeping the place in the open tab."""
        page = self.current_page()
        keep_tab = page.tab_id if page is not None else None
        keep_anchor = page.current_anchor() if page is not None and not page.dirty else None
        started = time.time()
        self.lib = load_library()
        self.tabs.blockSignals(True)
        if first or set(self.pages) != set(t.id for t in self.lib.tabs):
            old = list(self.pages.values())
            self.tabs.clear()
            self.pages = {}
            for p in old:                 # the tab widget lets go of removed pages; delete them, signals and all
                p.browser.rebuilding = True
                p.deleteLater()
            for tab in self.lib.tabs:
                p = GuidePage(self, tab)
                self.pages[tab.id] = p
                self.tabs.tabBar().setTabData(self.tabs.addTab(p, tab.title), tab.id)
        for i, tab in enumerate(self.lib.tabs):
            self.pages[tab.id].set_tab(tab)
            missing = [os.path.basename(part.rel) for part in tab.parts if part.missing]
            self.tabs.setTabToolTip(i, ("%s. Not found: %s" % (tab.title, ", ".join(missing))) if missing else
                                    "%s: %s" % (tab.title, ", ".join(os.path.basename(part.rel) for part in tab.parts)))
        self.tabs.blockSignals(False)
        if keep_tab in self.pages:
            self.tabs.setCurrentWidget(self.pages[keep_tab])
            self._render(self.pages[keep_tab], keep_anchor)
        if not first:
            n = sum(1 for t in self.lib.tabs for part in t.parts if not part.missing)
            gone = self.lib.missing()
            self.say("Read %d guide files again in %.2f s%s" % (n, time.time() - started,
                                                                 (", %d not found" % len(gone)) if gone else ""))
            if self.search_box.text().strip():
                self.run_search()
        for part in self.lib.missing():
            print("[F4 Toolkit] guide file not found: %s (looked in %s)" % (part.rel, "; ".join(part.places)))

    def _render(self, page, anchor=None):
        html, _links = self.lib.render(page.tab_id)
        self._render_depth += 1
        try:
            page.render(html, self.css, self._font(), self.theme, self.column_px(page), max(12, int(self.base_px * 1.2)), anchor)
        finally:
            self._render_depth -= 1
        if self.active_query and page is self.current_page():
            page.browser.set_marks(page.browser.find_marks(self.active_query))
            self._update_match_label()
        self._show_source(page)

    def current_page(self):
        w = self.tabs.currentWidget() if hasattr(self, "tabs") else None
        return w if isinstance(w, GuidePage) else None

    def _tab_changed(self, _index):
        page = self.current_page()
        if page is None:
            return
        if page.dirty:
            self._render(page, (self.state.get("anchors") or {}).get(page.tab_id))
        self._show_source(page)
        if self.active_query:
            page.browser.set_marks(page.browser.find_marks(self.active_query))
        self._update_match_label()
        if self.scope_box.isChecked() and self.search_box.text().strip():
            self.run_search()
        self.section_changed(page)

    def _show_source(self, page):
        parts = [part for part in page.tab.parts]
        bits = []
        for part in parts:
            if part.path:
                when = time.strftime("%Y-%m-%d %H:%M", time.localtime(part.mtime)) if part.mtime else ""
                # The link first: a narrow window cuts the end of this line, and the path matters less than the button.
                bits.append("<a href=\"%s\">Open folder</a> %s (%s)" % (_h(os.path.dirname(part.path)), _h(part.path), when))
            else:
                bits.append("%s not found" % _h(os.path.basename(part.rel)))
        self.source_label.setText("; ".join(bits))

    def _open_folder(self, folder):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))

    # ---- navigation
    def position(self):
        page = self.current_page()
        if page is None or page.dirty:
            return None
        return page.tab_id, page.current_anchor()

    def go_to(self, tab_id, anchor="", query=None, push=False):
        """Show tab_id at anchor (its top when empty). With query, mark its words and go to the first one in the
        section. Returns True when the tab and anchor exist."""
        page = self.pages.get(tab_id)
        if page is None:
            return False
        if push:
            here = self.position()
            if here and here != (tab_id, anchor):
                self.history.append(here)
                del self.history[:-50]
                self.back_button.setEnabled(True)
        if self.tabs.currentWidget() is not page:
            self.tabs.setCurrentWidget(page)
        if page.dirty:
            self._render(page)
        ok = anchor == "" or page.browser.heading_block(anchor) is not None
        page.go_to(anchor if ok else "")
        if query is not None:
            self.active_query = query
            b = page.browser
            marks = b.find_marks(query)
            start, end = b.section_range(anchor) if anchor else (0, b.document().characterCount())
            first = next((k for k, (a, _e) in enumerate(marks) if start <= a < end), -1)
            b.set_marks(marks, first)
            if first >= 0 and not b.mark_visible(first):
                b.show_mark(first)
            self._update_match_label()
        self.section_changed(page)
        return ok

    def go_back(self):
        if not self.history:
            return
        tab_id, anchor = self.history.pop()
        self.back_button.setEnabled(bool(self.history))
        self.go_to(tab_id, anchor)

    def open_topic(self, topic):
        """Go to a topic (see guide.find_topic). Returns the (tab, anchor, words) used, or None."""
        found = find_topic(self.lib, topic)
        if found is None:
            self.say("Nothing in the guides matches \"%s\"" % topic)
            return None
        tab_id, anchor, words = found
        self.go_to(tab_id, anchor, query=words, push=True)
        return found

    def section_changed(self, page):
        if page is not self.current_page() or not page.browser.layout_ready():
            return
        anchor = page.current_anchor()
        anchors = dict(self.state.get("anchors") or {})
        if anchors.get(page.tab_id) != anchor or self.state.get("tab") != page.tab_id:
            anchors[page.tab_id] = anchor
            self.state["anchors"] = anchors
            self._queue_state(tab=page.tab_id, anchor=anchor, anchors=anchors)

    def follow_link(self, url, page=None):
        scheme = url.scheme().lower()
        if scheme == "guide":
            target = url.path()
            anchor = url.fragment()
            if not self.go_to(target, anchor, push=True):
                self.say("That section is not in the guides any more: %s#%s" % (target, anchor))
            return
        if scheme == "copy":
            try:
                part, n = (int(x) for x in url.path().split(":"))
            except ValueError:
                return
            code = self.lib.code_block((page or self.current_page()).tab_id, part, n)
            if code is not None:
                QtWidgets.QApplication.clipboard().setText(code)
                lines = code.count("\n") + 1
                self.say("Copied %d line%s to the clipboard" % (lines, "" if lines == 1 else "s"))
            return
        if scheme in ("http", "https", "mailto"):
            QtGui.QDesktopServices.openUrl(url)
            return
        if scheme == "local":
            rel = url.toString()[len("local:"):]
            rel = QtCore.QUrl.fromPercentEncoding(rel.encode("utf-8"))
            page = page or self.current_page()
            for part in page.tab.parts:
                if part.path:
                    cand = os.path.normpath(os.path.join(os.path.dirname(part.path), rel.split("#")[0]))
                    if os.path.exists(cand):
                        folder = cand if os.path.isdir(cand) else os.path.dirname(cand)
                        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))
                        self.say("Opened the folder of %s" % os.path.basename(cand))
                        return
            self.say("Not found next to this guide: %s" % rel)

    def link_hovered(self, url):
        if url is None or url.isEmpty():
            self.message_label.setText("")
            return
        scheme = url.scheme().lower()
        if scheme == "guide":
            tab = self.lib.tab(url.path())
            title = tab.title if tab else url.path()
            heading = next((h.title for h in (tab.headings if tab else []) if h.anchor == url.fragment()), "")
            self.message_label.setText("Opens %s%s" % (title, (" > " + heading) if heading else ""))
        elif scheme == "copy":
            self.message_label.setText("Copies this code to the clipboard")
        elif scheme == "local":
            self.message_label.setText("Opens the folder of %s" % url.toString()[len("local:"):])
        else:
            self.message_label.setText("Opens %s in your browser" % url.toString())

    # ---- search
    def focus_search(self):
        self.search_box.setFocus(QtCore.Qt.FocusReason.ShortcutFocusReason)
        self.search_box.selectAll()

    def clear_search(self):
        if self.search_box.text():
            self.search_box.clear()
        self._debounce.stop()
        self.run_search()

    def _scope_toggled(self, on):
        self._queue_state(this_guide_only=bool(on))
        if self.search_box.text().strip():
            self.run_search()

    def run_search(self):
        """Search with the text in the box and list the results (called a moment after typing stops)."""
        query = self.search_box.text().strip()
        self.results.clear()
        self.results_data = []
        page = self.current_page()
        if page is not None and query != self.active_query:
            # The open text marks the new words as you type; Enter or a click then goes to a section.
            self.active_query = query
            for p in self.pages.values():
                if p is not page and p.browser.marks:
                    p.browser.set_marks([])
            if not page.dirty:
                page.browser.set_marks(page.browser.find_marks(query) if query else [])
            self._update_match_label()
        if not query:
            self.results_box.setVisible(False)
            self.active_query = ""
            for p in self.pages.values():
                if p.browser.marks:
                    p.browser.set_marks([])
            self._update_match_label()
            return
        page = self.current_page()
        only = page.tab_id if (self.scope_box.isChecked() and page is not None) else None
        style = "background-color:%s; color:%s; font-weight:bold;" % (self.theme["mark_bg"], self.theme["mark_fg"])
        results = self.lib.index.search(query, guide_id=only, mark_style=style)
        self.results_data = results
        head = self.theme["heading"]
        for r in results:
            item = QtWidgets.QListWidgetItem()
            item.setData(QtCore.Qt.ItemDataRole.UserRole + 1,
                         '<div style="color:%s;"><b>%s</b></div><div style="color:%s;">%s</div>'
                         % (head, _h(r.label), self.theme["text"], r.snippet_html))
            item.setToolTip(r.label)
            self.results.addItem(item)
        where = (" in %s" % page.title) if only else ""
        if results:
            self.results_label.setText("%d result%s for \"%s\"%s. Enter or a click opens one." %
                                       (len(results), "" if len(results) == 1 else "s", query, where))
            self.results.setCurrentRow(0)
        else:
            self.results_label.setText("No results for \"%s\"%s.%s" % (
                query, where, " Untick \"This guide only\" to search every guide." if only else
                " Try fewer or shorter words."))
        self.results_box.setVisible(True)
        if not self.vsplit.property("sized"):
            h = max(200, self.vsplit.height())
            self.vsplit.setSizes([int(h * 0.36), int(h * 0.64)])
            self.vsplit.setProperty("sized", True)

    def open_result(self, row):
        if not (0 <= row < len(self.results_data)):
            return False
        r = self.results_data[row]
        query = self.search_box.text().strip()
        self.remember_search(query)
        self.results.setCurrentRow(row)
        return self.go_to(r.entry.guide_id, r.entry.anchor, query=query, push=True)

    def remember_search(self, query):
        if not query:
            return
        recent = [q for q in (self.state.get("recent") or []) if q.lower() != query.lower()]
        recent.insert(0, query)
        self.state["recent"] = recent[:MAX_RECENT]
        self._queue_state(recent=self.state["recent"])
        self.recent_button.setEnabled(True)

    def _fill_recent(self):
        self.recent_menu.clear()
        recent = self.state.get("recent") or []
        for q in recent:
            act = self.recent_menu.addAction(q)
            act.triggered.connect(lambda _c=False, text=q: self._use_recent(text))
        if recent:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear recent searches").triggered.connect(self._clear_recent)

    def _use_recent(self, text):
        self.search_box.setText(text)
        self._debounce.stop()
        self.run_search()
        self.focus_search()

    def _clear_recent(self):
        self.state["recent"] = []
        self._queue_state(recent=[])
        self.recent_button.setEnabled(False)

    def step_mark(self, direction):
        """Go to the next (1) or previous (-1) marked word. With nothing marked yet, open the selected result."""
        page = self.current_page()
        if page is None:
            return False
        b = page.browser
        if not b.marks:
            if self.results_data:
                return self.open_result(max(0, self.results.currentRow()))
            return False
        k = b.current_mark + direction if b.current_mark >= 0 else (0 if direction > 0 else len(b.marks) - 1)
        b.show_mark(k)
        self._update_match_label()
        return True

    def _update_match_label(self):
        page = self.current_page()
        b = page.browser if page is not None else None
        if b is None or not b.marks:
            self.match_label.setText("")
            self.prev_button.setEnabled(bool(self.results_data))
            self.next_button.setEnabled(bool(self.results_data))
            return
        if b.current_mark >= 0:
            self.match_label.setText("%d of %d" % (b.current_mark + 1, len(b.marks)))
        else:
            self.match_label.setText("%d in this guide" % len(b.marks))
        self.prev_button.setEnabled(True)
        self.next_button.setEnabled(True)

    def eventFilter(self, obj, event):
        if obj is self.search_box and event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                if self._debounce.isActive():
                    self._debounce.stop()
                    self.run_search()
                self.open_result(max(0, self.results.currentRow()))
                return True
            if key in (QtCore.Qt.Key.Key_Down, QtCore.Qt.Key.Key_Up) and self.results_data:
                row = self.results.currentRow() + (1 if key == QtCore.Qt.Key.Key_Down else -1)
                self.results.setCurrentRow(max(0, min(len(self.results_data) - 1, row)))
                return True
            if key == QtCore.Qt.Key.Key_Escape:
                self.clear_search()
                return True
        return super(GuideWindow, self).eventFilter(obj, event)

    # ---- messages and state
    def say(self, text):
        self.message_label.setText(text)
        self._message_timer.start()

    def _queue_state(self, **values):
        self._pending_state.update(values)
        self.state.update(values)
        self._save_timer.start()

    def _flush_state(self):
        if self._pending_state:
            values, self._pending_state = self._pending_state, {}
            save_state(**values)

    def _restore(self, topic):
        saved_tab, saved_anchor = self.state.get("tab"), self.state.get("anchor")
        geo = self.state.get("geometry")
        restored = False
        if geo:
            try:
                restored = self.restoreGeometry(QtCore.QByteArray.fromHex(geo.encode("ascii")))
            except Exception:
                restored = False
        if restored:
            screen = QtGui.QGuiApplication.screenAt(self.geometry().center())
            restored = screen is not None
        if not restored:
            screen = QtGui.QGuiApplication.primaryScreen()
            avail = screen.availableGeometry() if screen is not None else QtCore.QRect(0, 0, 1600, 1000)
            w = min(int(avail.width() * 0.85), int(self.ui_px * 95))
            h = min(int(avail.height() * 0.88), int(self.ui_px * 62))
            self.resize(w, h)
            self.move(avail.center() - QtCore.QPoint(w // 2, h // 2))
        toc = self.state.get("toc_width")
        for p in self.pages.values():
            width = int(toc) if toc else int(self.ui_px * 21)
            p.splitter.setSizes([width, max(200, self.width() - width)])
            p.splitter.splitterMoved.connect(lambda _pos, _i, sp=p.splitter: self._queue_state(toc_width=sp.sizes()[0]))
        self.recent_button.setEnabled(bool(self.state.get("recent")))
        self._update_match_label()
        if topic and self.open_topic(topic):
            return
        tab_id = saved_tab if saved_tab in self.pages else self.lib.tabs[0].id
        page = self.pages[tab_id]
        if self.tabs.currentWidget() is not page:
            self.tabs.setCurrentWidget(page)
        else:
            self._tab_changed(self.tabs.currentIndex())
        anchor = saved_anchor if saved_tab == tab_id else ""
        if anchor:
            self.go_to(tab_id, anchor)

    def save_geometry(self):
        self._queue_state(geometry=bytes(self.saveGeometry().toHex()).decode("ascii"))

    def closeEvent(self, event):
        # The window deletes itself on close (WA_DeleteOnClose, a deferred delete): from here on it counts as gone, so
        # show() builds a new window instead of showing this one again just before Qt deletes it, and late slots
        # (scroll, timers) return at once.
        self._closing = True
        try:
            self.save_geometry()
            page = self.current_page()
            if page is not None:
                self._pending_state.update(tab=page.tab_id, anchor=page.current_anchor())
            self._save_timer.stop()
            self._scale_timer.stop()
            self._debounce.stop()
            self._message_timer.stop()
            self._flush_state()
        except Exception as e:
            print("[F4 Toolkit] the guide could not save its state at close: %s" % e)
        super(GuideWindow, self).closeEvent(event)

    def showEvent(self, event):
        super(GuideWindow, self).showEvent(event)
        if hasattr(self, "_scale_timer") and not self._scale_timer.isActive():
            self._scale_timer.start()     # stopped while hidden or closed; a reopened window follows the size again
            QtCore.QTimer.singleShot(0, self._poll_scale)

    def hideEvent(self, event):
        super(GuideWindow, self).hideEvent(event)
        if hasattr(self, "_scale_timer"):
            self._scale_timer.stop()

    def moveEvent(self, event):
        super(GuideWindow, self).moveEvent(event)
        if self.isVisible():
            self.save_geometry()

    def resizeEvent(self, event):
        super(GuideWindow, self).resizeEvent(event)
        if self.isVisible():
            self.save_geometry()


def _h(text):
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# --------------------------------------------------------------------------- entry points

def _maya_main_window():
    c = _common()
    if c is not None:
        try:
            return c.maya_window()
        except Exception:
            pass
    return None


def _alive(w):
    if w is None:
        return False
    try:
        import shiboken6
        if not shiboken6.isValid(w):
            return False
    except Exception:
        pass
    try:
        return w.objectName() == OBJECT_NAME and not getattr(w, "_closing", False)
    except RuntimeError:
        return False


def instance():
    global _window
    if _alive(_window):
        return _window
    _window = None
    return None


def _close_stale():
    """Close guide windows left by an earlier load of this module (the toolkit's Reload imports it again)."""
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        try:
            if w.objectName() == OBJECT_NAME and w is not _window:
                w.close()
        except RuntimeError:
            pass


def show(topic=None):
    """Open the guide window, or bring it forward, at topic when given."""
    global _window
    w = instance()
    if w is None:
        _close_stale()
        w = GuideWindow(_maya_main_window())
        _window = w
        w.show()
        if topic:
            # After the first layout at the window's size, so the marks and the section land where they should.
            QtCore.QTimer.singleShot(0, lambda: _alive(w) and w.open_topic(topic))
        return w
    if w.isMinimized():
        w.showNormal()
    w.show()
    w.raise_()
    w.activateWindow()
    if topic:
        w.open_topic(topic)
    return w


def help_button(parent, topic, text="?"):
    """A small button that opens the guide at topic: a string, or a function that returns one (called on click)."""
    b = QtWidgets.QPushButton(text, parent)
    b.setObjectName("F4GuideHelpButton")
    b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    if callable(topic):
        b.setToolTip("Open the guide at this page's section")
    else:
        b.setToolTip("Open the guide: %s" % topic)

    def clicked(*_a):
        t = topic() if callable(topic) else topic
        try:
            show(t)
        except Exception as e:
            import traceback
            print(traceback.format_exc())
            QtWidgets.QMessageBox.warning(b, TITLE, "The guide could not open:\n%s" % e)
    b.clicked.connect(clicked)
    c = _common()
    try:
        if c is not None and hasattr(c, "sized"):
            c.sized(b, "setFixedWidth", 30)
        else:
            b.setFixedWidth(b.fontMetrics().horizontalAdvance(text) + 24)
    except Exception:
        pass
    return b
