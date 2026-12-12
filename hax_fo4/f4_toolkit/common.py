"""Shared pieces of the F4 Toolkit: Qt names, paths, saved state, small widgets, the style sheet."""
import json
import os
import sys

import maya.cmds as cmds
import maya.OpenMayaUI as omui

from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import wrapInstance

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_VAR = "f4ToolkitState"


# --------------------------------------------------------------------------- paths

def package_folder():
    """Folder that holds the maya_fo4 package: HAX_FO4_HOME, the installed place, or the source tree."""
    scripts = os.path.dirname(os.path.dirname(HERE))
    for folder in (os.environ.get("HAX_FO4_HOME", ""), os.path.join(scripts, "hax_exporter_data", "fo4"), os.path.dirname(HERE)):
        if folder and os.path.isfile(os.path.join(folder, "maya_fo4", "__init__.py")):
            return os.path.normpath(folder)
    return None


def maya_fo4(module):
    """Import maya_fo4.<module>. Raises ImportError with the fix when the package is missing."""
    folder = package_folder()
    if folder is None:
        raise ImportError("The maya_fo4 package was not found. Run install_fo4_tools.py again.")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import importlib
    return importlib.import_module("maya_fo4." + module)


def scripts_folder():
    """The Maya user scripts folder the exporter lives in. F4_TOOLKIT_SCRIPTS_DIR overrides it for tests."""
    return os.environ.get("F4_TOOLKIT_SCRIPTS_DIR") or cmds.internalVar(userScriptDir=True)


def guide_path():
    for cand in (os.path.join(HERE, "F4_Toolkit_Guide.md"), os.path.join(os.path.dirname(HERE), "docs", "F4_Toolkit_Guide.md"),
                 os.path.join(HERE, "README_F4_TOOLKIT.md")):
        if os.path.isfile(cand):
            return cand
    return None


# --------------------------------------------------------------------------- the rig the tools act on

_rig = {"namespace": None}      # None: not chosen, tools work the rig out themselves


def set_rig(namespace):
    """Older name of set_rig_choice: a namespace (resolved) or None (no rig to act on)."""
    set_rig_choice(namespace, namespace is not None)


def rig_namespace():
    """Namespace of the rig the header resolves to ("" for a rig without one), or None when there is none to act on.
    Tools that act on a rig call require_rig(), which refuses with the reason instead of returning None."""
    return rig_choice()["namespace"]


# --------------------------------------------------------------------------- saved state

def load_state():
    try:
        if cmds.optionVar(exists=STATE_VAR):
            return json.loads(cmds.optionVar(query=STATE_VAR))
    except Exception:
        pass
    return {}


def save_state(**values):
    state = load_state()
    state.update(values)
    try:
        cmds.optionVar(stringValue=(STATE_VAR, json.dumps(state)))
    except Exception:
        pass


def maya_window():
    ptr = omui.MQtUtil.mainWindow()
    return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None


# --------------------------------------------------------------------------- text size
#
# One value scales every text size in the toolkit: the user's "Text size" (settings.json, key ui_text_scale, through
# maya_fo4.user_paths), 1.5 by default. Sizes in this module are Qt logical pixels. Maya's own interface scaling and the
# Windows display scaling reach the toolkit through Qt's device pixel ratio and Maya's application font, so they are not
# multiplied in again here: the base text size is the application font's, and the user's value multiplies that.
# Everything that must grow with the text (fixed widths and heights, icon and grid sizes, margins, the style sheet's
# padding) goes through px() or sized(), so a change applies live: apply_text_scale() re-runs them on every widget.

DEFAULT_TEXT_SCALE = 1.5
TEXT_SCALE_RANGE = (0.8, 2.5)
TEXT_SCALE_STEP = 0.05
_text = {"scale": None}


def _user_paths():
    try:
        return maya_fo4("user_paths")
    except Exception:
        return None


def text_scale():
    """The toolkit's text scale (the user's setting, read once per session and kept here after set_text_scale)."""
    if _text["scale"] is None:
        up = _user_paths()
        try:
            _text["scale"] = up.ui_text_scale() if up else DEFAULT_TEXT_SCALE
        except Exception:
            _text["scale"] = DEFAULT_TEXT_SCALE
    return _text["scale"]


def clean_text_scale(value):
    up = _user_paths()
    if up is not None and hasattr(up, "clean_ui_text_scale"):
        return up.clean_ui_text_scale(value)
    try:
        v = min(TEXT_SCALE_RANGE[1], max(TEXT_SCALE_RANGE[0], float(value)))
    except (TypeError, ValueError):
        return DEFAULT_TEXT_SCALE
    return round(round(v / TEXT_SCALE_STEP) * TEXT_SCALE_STEP, 2)


def set_text_scale(value, save=True):
    """Use value as the text scale from now on (and store it in settings.json when save). Returns the cleaned value.
    The open window follows when the caller runs apply_text_scale (the Settings page does)."""
    v = clean_text_scale(value)
    _text["scale"] = v
    if save:
        up = _user_paths()
        if up is not None:
            try:
                up.set_ui_text_scale(v)
            except Exception as e:
                print("[F4 Toolkit] could not save the text size: %s" % e)
    return v


def reset_text_scale_cache():
    """Read the setting again on the next text_scale() (a reload, or tests)."""
    _text["scale"] = None


def px(value, scale=None):
    """value logical pixels at text scale 1, at the current text scale."""
    s = text_scale() if scale is None else scale
    return int(round(value * s))


def app_font_px():
    """The application font's size in logical pixels: Maya's UI font, the toolkit's base before the user's scale."""
    f = QtWidgets.QApplication.font()
    if f.pixelSize() > 0:
        return float(f.pixelSize())
    dpi = 96.0
    try:
        screen = QtGui.QGuiApplication.primaryScreen()
        if screen is not None:
            dpi = screen.logicalDotsPerInch() or 96.0
    except Exception:
        pass
    return max(1.0, f.pointSizeF() * dpi / 72.0)


_SIZE_METHODS = {"setMinimumHeight": "n", "setMaximumHeight": "n", "setMinimumWidth": "n", "setMaximumWidth": "n",
                 "setFixedWidth": "n", "setFixedHeight": "n", "setFixedSize": "nn", "setIconSize": "size",
                 "setGridSize": "size", "setColumnWidth": "col"}


def _apply_size(widget, method, values, scale):
    kind = _SIZE_METHODS[method]
    fn = getattr(widget, method)
    if kind == "n":
        fn(px(values[0], scale))
    elif kind == "nn":
        fn(px(values[0], scale), px(values[1], scale))
    elif kind == "size":
        fn(QtCore.QSize(px(values[0], scale), px(values[1], scale)))
    else:
        fn(int(values[0]), px(values[1], scale))


def sized(widget, method, *values):
    """widget.method(...) with the pixel values scaled by the text scale, remembered on the widget so a text size
    change applies it again. method: setMinimumHeight, setMaximumHeight, setMinimumWidth, setMaximumWidth, setFixedWidth,
    setFixedHeight, setFixedSize (w, h), setIconSize and setGridSize (w, h), setColumnWidth (column, width; the column
    number is not scaled). Returns the widget."""
    if method not in _SIZE_METHODS:
        raise ValueError("sized: unknown method %r" % method)
    calls = json.loads(widget.property("f4Sizes") or "[]")
    calls = [c for c in calls if not (c[0] == method and (method != "setColumnWidth" or c[1][0] == values[0]))]
    calls.append([method, list(values)])
    widget.setProperty("f4Sizes", json.dumps(calls))
    _apply_size(widget, method, values, text_scale())
    return widget


def margins(layout, left, top=None, right=None, bottom=None, spacing=None):
    """layout.setContentsMargins and setSpacing in scaled pixels, remembered on the layout's widget when it has one."""
    top = left if top is None else top
    right = left if right is None else right
    bottom = top if bottom is None else bottom
    layout.setContentsMargins(px(left), px(top), px(right), px(bottom))
    if spacing is not None:
        layout.setSpacing(px(spacing))
    layout.setProperty("f4Margins", json.dumps([left, top, right, bottom, spacing]))
    return layout


def style(scale=None):
    """The toolkit's style sheet at a text scale: every pixel size of STYLE times the scale (1 pixel borders stay 1
    pixel), and the base text size (the application font's) on every widget of the toolkit, its tooltips included."""
    import re
    s = text_scale() if scale is None else scale

    def one(m):
        v = float(m.group(1))
        return "%dpx" % (1 if v <= 1 else max(1, int(round(v * s))))
    base = max(1, int(round(app_font_px() * s)))
    head = ("QWidget#F4ToolkitRoot, QWidget#F4ToolkitRoot QWidget { font-size: %dpx; }\n"
            "QToolTip { font-size: %dpx; }\n" % (base, base))
    return head + re.sub(r"(\d+(?:\.\d+)?)px", one, STYLE)


def apply_text_scale(root, scale=None):
    """Apply the text scale to a toolkit root widget and everything in it, live: the style sheet, the root font, every
    size given through sized() or margins(), and each widget's own on_text_scale(scale) when it has one (tools that
    size things from text, such as column widths). Fonts of widgets outside root (Maya, other tools) are not touched.
    Returns the scale."""
    s = text_scale() if scale is None else clean_text_scale(scale)
    _text["scale"] = s                       # panels built later size themselves by it
    root.setProperty("f4TextScale", s)
    f = QtGui.QFont(QtWidgets.QApplication.font())
    f.setPixelSize(max(1, int(round(app_font_px() * s))))
    root.setFont(f)
    root.setStyleSheet(style(s))
    for w in [root] + root.findChildren(QtWidgets.QWidget):
        calls = w.property("f4Sizes")
        if calls:
            for method, values in json.loads(calls):
                try:
                    _apply_size(w, method, values, s)
                except Exception:
                    pass
    for lay in root.findChildren(QtWidgets.QLayout):
        m = lay.property("f4Margins")
        if m:
            left, top, right, bottom, spacing = json.loads(m)
            lay.setContentsMargins(px(left, s), px(top, s), px(right, s), px(bottom, s))
            if spacing is not None:
                lay.setSpacing(px(spacing, s))
    for w in root.findChildren(QtWidgets.QWidget):
        hook = getattr(w, "on_text_scale", None)
        if callable(hook) and w is not root:
            try:
                hook(s)
            except Exception:
                import traceback
                print(traceback.format_exc())
    return s


# --------------------------------------------------------------------------- widgets

def fit_combo(box, chars=10):
    """Let a combo box shrink to a few characters and grow with the panel, so a narrow dock
    shortens the box instead of cutting the form's labels."""
    box.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(chars)
    box.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
    return box


def fit_panel(widget):
    """Applied to every tool panel by the window: form fields grow to the panel width, combo boxes can shrink,
    and a combo's full item text is in its tooltip when the box is too narrow to show it."""
    for form in widget.findChildren(QtWidgets.QFormLayout):
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for i in range(form.rowCount()):
            item = form.itemAt(i, QtWidgets.QFormLayout.ItemRole.FieldRole)
            box = item.widget() if item is not None else None
            if isinstance(box, QtWidgets.QComboBox) and not box.isEditable():
                fit_combo(box)


def combo(items, tooltip=None):
    box = QtWidgets.QComboBox()
    for label, value in items:
        box.addItem(label, value)
    if tooltip:
        box.setToolTip(tooltip)
    return fit_combo(box)


def button(text, slot, tooltip=None, kind=None):
    b = QtWidgets.QPushButton(text)
    b.clicked.connect(lambda *_: slot())
    if tooltip:
        b.setToolTip(tooltip)
    if kind:
        b.setProperty("f4", kind)
    return b


def row(*widgets, stretch=True):
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w)
    margins(lay, 0, spacing=6)
    for item in widgets:
        lay.addWidget(item)
    if stretch:
        lay.addStretch()
    return w


class FlowLayout(QtWidgets.QLayout):
    """Lays its widgets out left to right and wraps onto the next line when the width runs out (Qt's flow layout
    example), so a row of buttons never makes the panel wider than the window at a large text size."""

    def __init__(self, parent=None, spacing=6):
        super(FlowLayout, self).__init__(parent)
        self._items = []
        self._space = spacing

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return QtCore.Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do(QtCore.QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super(FlowLayout, self).setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do(self, rect, test):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line = r.x(), r.y(), 0
        space = px(self._space)
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            hint = item.sizeHint()
            if x + hint.width() > r.right() + 1 and line > 0:
                x, y, line = r.x(), y + line + space, 0
            if not test:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))
            x += hint.width() + space
            line = max(line, hint.height())
        return y + line - rect.y() + m.bottom()


def flow(*widgets):
    """A row of widgets that wraps onto more lines when the panel is narrow (FlowLayout). Use for button rows that are
    pinned outside a scroll area."""
    w = QtWidgets.QWidget()
    lay = FlowLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    for item in widgets:
        lay.addWidget(item)
    return w


def section(title):
    """A titled frame in the toolkit's style. Returns (frame, its vertical layout)."""
    frame = QtWidgets.QFrame()
    frame.setProperty("f4", "section")
    lay = QtWidgets.QVBoxLayout(frame)
    margins(lay, 10, spacing=6)
    label = QtWidgets.QLabel(title)
    label.setProperty("f4", "section-label")
    lay.addWidget(label)
    return frame, lay


def note(text):
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setProperty("f4", "note")
    return label


def depends(widget, enabled, why, hide=False, form=None):
    """Enable or disable a control that only applies sometimes, and say why while it is off.

    The control's own tooltip is kept (first call) and shown while it is on; while it is off the tooltip is why ("Only
    used when Additive base is 'A frame of a base clip'"): Qt shows tooltips on disabled widgets. hide=True hides the
    control instead (and its label in form, a QFormLayout, when given): for sub-options that only make sense after a
    parent choice, so a disabled twin of a main button never sits on screen."""
    if widget.property("f4Tip") is None:
        widget.setProperty("f4Tip", widget.toolTip() or "")
    if hide:
        widget.setVisible(bool(enabled))
        if form is not None:
            label = form.labelForField(widget)
            if label is not None:
                label.setVisible(bool(enabled))
        widget.setEnabled(True)
        widget.setToolTip(widget.property("f4Tip") or "")
        return bool(enabled)
    widget.setEnabled(bool(enabled))
    widget.setToolTip((widget.property("f4Tip") or "") if enabled else why)
    return bool(enabled)


def clean_path(text):
    """A typed, pasted or dropped path as a plain path: quotes, a file:/// prefix and surrounding blanks removed."""
    t = (text or "").strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        t = t[1:-1].strip()
    if t.lower().startswith("file:///"):
        t = QtCore.QUrl(t).toLocalFile() or t[8:]
    return os.path.normpath(t) if t else ""


class PathEdit(QtWidgets.QLineEdit):
    """A path field that takes a dropped file or folder from Explorer and a pasted path with or without quotes.

    kinds: "file" (with exts, for example (".hkx",)), "folder", or "file_or_folder". A drop or a finished edit sets the
    clean path and emits path_set(path)."""
    path_set = QtCore.Signal(str)

    def __init__(self, kinds="file", exts=(), placeholder=""):
        super(PathEdit, self).__init__()
        self.kinds = kinds
        self.exts = tuple(e.lower() for e in exts)
        self.setAcceptDrops(True)
        if placeholder:
            self.setPlaceholderText(placeholder)
        self._cleaning = False
        self.textChanged.connect(self._clean_quotes)
        self.editingFinished.connect(lambda: self.path_set.emit(self.path()))

    def path(self):
        return clean_path(self.text())

    def _clean_quotes(self, text):
        if self._cleaning:
            return
        t = text.strip()
        if (len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'") or t.lower().startswith("file:///"):
            self._cleaning = True
            try:
                self.setText(clean_path(t))
            finally:
                self._cleaning = False

    def accepts(self, path):
        if os.path.isdir(path):
            return self.kinds in ("folder", "file_or_folder")
        if os.path.isfile(path):
            return self.kinds in ("file", "file_or_folder") and (not self.exts or path.lower().endswith(self.exts))
        return False

    def _dropped(self, mime):
        for url in (mime.urls() if mime.hasUrls() else []):
            p = url.toLocalFile()
            if p and self.accepts(p):
                return os.path.normpath(p)
        if mime.hasText():
            p = clean_path(mime.text())
            if p and self.accepts(p):
                return p
        return None

    def dragEnterEvent(self, event):
        if self._dropped(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._dropped(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        p = self._dropped(event.mimeData())
        if p:
            self.setText(p)
            event.acceptProposedAction()
            self.path_set.emit(p)
        else:
            event.ignore()


def _up_last(field):
    up = _user_paths()
    try:
        return up.last_folder(field) if up else ""
    except Exception:
        return ""


def _up_remember(field, folder):
    up = _user_paths()
    try:
        if up:
            up.set_last_folder(field, folder)
    except Exception:
        pass


def choose_file(parent, title, field, file_filter, current=""):
    """A file dialog that starts in the folder this field last picked from (settings.json), else the user's animation
    folder for HKX fields, and remembers the new folder. Returns the path or ""."""
    start = os.path.dirname(clean_path(current)) if current and os.path.exists(os.path.dirname(clean_path(current))) else _up_last(field)
    path, _f = QtWidgets.QFileDialog.getOpenFileName(parent, title, start, file_filter)
    if path:
        _up_remember(field, os.path.dirname(path))
    return path or ""


def choose_folder(parent, title, field, current=""):
    """A folder dialog with the same memory as choose_file. Returns the folder or ""."""
    start = clean_path(current) if current and os.path.isdir(clean_path(current)) else _up_last(field)
    folder = QtWidgets.QFileDialog.getExistingDirectory(parent, title, start)
    if folder:
        _up_remember(field, os.path.dirname(folder) or folder)
    return folder or ""


# --------------------------------------------------------------------------- the rig the tools act on (header choice)
#
# The header holds the choice ("Working on"): a rig picked by hand, or Automatic (the rig of the selection; with one rig in
# the scene that rig; with several and nothing of a rig selected, the rig selected last, else none). set_rig_choice is
# what the header calls; tools ask require_rig() and refuse with its message when there is no rig to act on.

NO_RIG_CHOSEN = "Select a control of the rig to work on (or pick the rig under Working on at the top)."
NO_RIG_IN_SCENE = "This scene has no FO4 rig. Open one with the buttons under Working on at the top."
_choice = {"resolved": False, "reason": NO_RIG_IN_SCENE, "header": False}


def set_rig_choice(namespace, resolved, reason=""):
    """The header's resolved target: namespace ("" for a rig without one) when resolved, else the reason tools give."""
    _rig["namespace"] = namespace if resolved else None
    _choice["resolved"] = bool(resolved)
    _choice["reason"] = reason or (NO_RIG_CHOSEN if not resolved else "")
    _choice["header"] = True


def _automatic():
    """A panel used without the toolkit window (a script, a test): the Automatic rule itself, the rig of the selection, else
    the only rig of the scene, else none."""
    try:
        ru = maya_fo4("rig_utils")
        rigs = ru.rigs()
        sel = ru.rig_of_selection()
    except Exception:
        return None, False, NO_RIG_IN_SCENE
    if sel is not None and any(r["namespace"] == sel for r in rigs):
        return sel, True, ""
    if len(rigs) == 1:
        return rigs[0]["namespace"], True, ""
    return None, False, (NO_RIG_CHOSEN if rigs else NO_RIG_IN_SCENE)


def rig_choice():
    """{"namespace", "resolved", "reason"} of the header's choice (the Automatic rule when no toolkit window set one)."""
    if not _choice["header"]:
        ns, ok, reason = _automatic()
        return {"namespace": ns if ok else None, "resolved": ok, "reason": reason}
    return {"namespace": _rig["namespace"], "resolved": _choice["resolved"], "reason": _choice["reason"]}


def require_rig():
    """The namespace of the rig the tools act on ("" for a rig without one). Raises RuntimeError with the sentence to
    show when there is none to act on (no rig, or several and none chosen): a tool never picks one by itself."""
    c = rig_choice()
    if c["resolved"] and c["namespace"] is not None:
        return c["namespace"]
    raise RuntimeError(c["reason"] or NO_RIG_CHOSEN)


def pin(panel, top=(), bottom=()):
    """Mark widgets of a panel to stay in view: top ones above its scroll area (what to do first, such as the file to
    read), bottom ones below it (the run button row). The toolkit window moves them out of the scroll area when it
    hosts the panel. Returns the panel."""
    panel.pin_top = list(top)
    panel.pin_bottom = list(bottom)
    return panel


class LogBox(QtWidgets.QPlainTextEdit):
    """Read only text box that tools write their results to. Lines also go to the script editor."""

    def __init__(self, prefix, height=110):
        super(LogBox, self).__init__()
        self.setReadOnly(True)
        sized(self, "setMinimumHeight", height)
        self._prefix = prefix

    def say(self, text):
        self.appendPlainText(str(text))
        print("[%s] %s" % (self._prefix, text))


def alive(widget):
    """True while a Qt object still exists on the C++ side. Slots that run later (timers, Maya callbacks, queued
    signals) check it before touching a widget a rebuild, a close or a toolkit reload may have deleted."""
    if widget is None:
        return False
    try:
        import shiboken6
        return bool(shiboken6.isValid(widget))
    except Exception:
        return False


class JobBar(QtWidgets.QProgressBar):
    """A full width bar for a job that blocks Maya (a weapon build, a folder scan). The job reports stages through a
    hook (maya_fo4.weapon_assembly.PROGRESS); the bar shows the stage, and a count where the job gives one. The total
    is not known beforehand, so the bar fills towards the end of each stage without claiming a percentage.

        with self.job.running("Importing the weapon"):
            ...the blocking call...
    """

    def __init__(self, parent=None):
        super(JobBar, self).__init__(parent)
        self.setRange(0, 1000)
        self.setValue(0)
        self.setFormat("Idle")
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        sized(self, "setMinimumHeight", 22)
        self._stages = 0

    def report(self, stage, count=None):
        if count is None or count <= 1:
            self._stages += 1
        base = 1.0 - 0.75 ** self._stages                       # each stage takes a share of what is left
        step = (0.75 ** self._stages) * 0.25 * (1.0 - 0.97 ** (count or 0))
        self.setValue(int(1000 * min(0.98, base + step)))
        self.setFormat("%s%s" % (stage, (" (%d)" % count) if count else ""))
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)

    def running(self, title):
        return _Job(self, title)


class _Job(object):
    def __init__(self, bar, title):
        self.bar, self.title = bar, title

    def __enter__(self):
        wa = maya_fo4("weapon_assembly")
        self.wa, self.before = wa, wa.PROGRESS
        self.bar._stages = 0
        self.bar.setValue(0)
        self.bar.setFormat(self.title)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
        wa.PROGRESS = self.bar.report
        return self

    def __exit__(self, kind, value, tb):
        self.wa.PROGRESS = self.before
        QtWidgets.QApplication.restoreOverrideCursor()
        self.bar.setValue(0)
        self.bar.setFormat("Idle" if kind is None else "Stopped")
        return False


def guarded(log, fn):
    """Run fn. A failure goes to the log box and the script editor, never up into Qt."""
    try:
        return fn()
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        log.say("Failed: %s" % e)
        return None


# The look follows the STALKER2 Toolkit: dark panels, blue accent, section labels with a
# blue bar, tall tool buttons with a name and a description.
STYLE = """
QWidget#F4ToolkitRoot { background-color: #1a1a1a; color: #e0e0e0; }
QWidget#F4ToolkitRoot QLabel { color: #e0e0e0; font-size: 12px; background: transparent; }
QWidget#F4ToolkitRoot QLabel[f4="title"] { color: #ffffff; font-size: 18px; font-weight: bold; padding: 8px;
    background-color: #2a2a2a; border: 1px solid #444444; border-radius: 6px; }
QWidget#F4ToolkitRoot QLabel[f4="version"] { color: #888888; font-size: 10px; }
QWidget#F4ToolkitRoot QLabel[f4="section-label"] { color: #cccccc; font-size: 13px; font-weight: bold; padding: 6px 4px;
    background-color: #252525; border-left: 3px solid #0078d4; }
QWidget#F4ToolkitRoot QLabel[f4="note"] { color: #999999; font-size: 11px; }
QWidget#F4ToolkitRoot QLabel[f4="bad"] { color: #e08060; }
QWidget#F4ToolkitRoot QLabel[f4="good"] { color: #70c070; }
QWidget#F4ToolkitRoot QLabel[f4="dot-ok"] { color: #70c070; font-size: 14px; }
QWidget#F4ToolkitRoot QLabel[f4="dot-warn"] { color: #e0c060; font-size: 14px; }
QWidget#F4ToolkitRoot QLabel[f4="dot-bad"] { color: #e08060; font-size: 14px; }
QWidget#F4ToolkitRoot QLabel[f4="rig-name"] { color: #ffffff; font-size: 13px; font-weight: bold; }
QWidget#F4ToolkitRoot QLabel[f4="hint"] { color: #b0b0b0; font-size: 11px; }
QWidget#F4ToolkitRoot QFrame[f4="update-note"] { border: 1px solid #c8a040; border-radius: 4px; background: #3a3424; }
QWidget#F4ToolkitRoot QFrame[f4="section"] { background-color: #222222; border: 1px solid #333333; border-radius: 4px; }
QWidget#F4ToolkitRoot QPushButton { background-color: #2d2d2d; color: #ffffff; border: 1px solid #555555; padding: 5px 10px;
    border-radius: 4px; font-size: 12px; }
QWidget#F4ToolkitRoot QPushButton:hover { background-color: #3a3a3a; border: 1px solid #0078d4; }
QWidget#F4ToolkitRoot QPushButton:pressed { background-color: #1a1a1a; }
QWidget#F4ToolkitRoot QPushButton:disabled { background-color: #1e1e1e; color: #666666; border: 1px solid #333333; }
QWidget#F4ToolkitRoot QPushButton[f4="tool"] { padding: 10px 14px; border-radius: 8px; font-weight: bold; min-height: 60px; text-align: left; }
QWidget#F4ToolkitRoot QPushButton[f4="tool"]:hover { background-color: #0078d4; border: 1px solid #106ebe; }
QWidget#F4ToolkitRoot QPushButton[f4="tool"]:pressed { background-color: #005a9e; }
QWidget#F4ToolkitRoot QPushButton[f4="primary"] { background-color: #0078d4; border: 1px solid #106ebe; font-weight: bold; padding: 7px 16px; }
QWidget#F4ToolkitRoot QPushButton[f4="primary"]:hover { background-color: #106ebe; }
QWidget#F4ToolkitRoot QPushButton[f4="primary"]:disabled { background-color: #1e1e1e; color: #666666; border: 1px solid #333333; }
QWidget#F4ToolkitRoot QPushButton[f4="footer"] { background-color: #404040; color: #cccccc; padding: 6px 12px; font-size: 11px; }
QWidget#F4ToolkitRoot QPushButton[f4="footer"]:hover { background-color: #505050; color: #ffffff; }
QWidget#F4ToolkitRoot QScrollArea { background-color: #1a1a1a; border: none; }
QWidget#F4ToolkitRoot QWidget[f4="page"] { background-color: #1a1a1a; }
QWidget#F4ToolkitRoot QLineEdit, QWidget#F4ToolkitRoot QComboBox, QWidget#F4ToolkitRoot QSpinBox,
QWidget#F4ToolkitRoot QDoubleSpinBox, QWidget#F4ToolkitRoot QPlainTextEdit, QWidget#F4ToolkitRoot QTreeWidget,
QWidget#F4ToolkitRoot QTableWidget { background-color: #2a2a2a; color: #e0e0e0; border: 1px solid #444444; border-radius: 3px; }
QWidget#F4ToolkitRoot QHeaderView::section { background-color: #303030; color: #cccccc; border: 1px solid #444444; padding: 3px; }
QWidget#F4ToolkitRoot QCheckBox, QWidget#F4ToolkitRoot QRadioButton { color: #e0e0e0; background: transparent; spacing: 6px; }
QWidget#F4ToolkitRoot QCheckBox::indicator { width: 13px; height: 13px; border: 1px solid #808080; border-radius: 2px; background-color: #2a2a2a; }
QWidget#F4ToolkitRoot QCheckBox::indicator:checked { background-color: #0078d4; border: 1px solid #3a9be8; }
QWidget#F4ToolkitRoot QCheckBox::indicator:disabled { border: 1px solid #444444; background-color: #1e1e1e; }
"""
