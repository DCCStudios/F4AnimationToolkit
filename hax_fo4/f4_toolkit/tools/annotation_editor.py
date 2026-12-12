"""Annotation editor: Fallout 4 events as timeline bookmarks, listed per clip range, with validation.

Storage is the same as in the Skyrim workflow of the Hax Game Exporter: one
timeSliderBookmark node per event, the bookmark's name is the event text and its start
frame is the event time. The exporter's Fallout 4 and Skyrim processes both read them.
"""
import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtGui, QtWidgets

TOOL = {
    "name": "Annotation editor",
    "category": "Animation",
    "tooltip": "Add, edit, check and remove the events the game reads from a clip. They are stored as timeline bookmarks.",
    "order": 30,
}

SEVERITY_COLOURS = {"error": "#e08060", "warning": "#e0c060", "hint": "#80b0e0"}


class AnnotationPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(AnnotationPanel, self).__init__(parent)
        self.ann = common.maya_fo4("annotations")
        self.rows = []
        self.issues = []
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        frame, box = common.section("Clip")
        self.clip = QtWidgets.QComboBox()
        self.clip.setToolTip("Show and check the bookmarks inside this range. Exporter clips come from the Hax Game Exporter's clip list in this scene.")
        self.clip.currentIndexChanged.connect(lambda *_: self.reload_table())
        box.addWidget(common.row(self.clip, common.button("Read clips and bookmarks again", self.refresh,
                                                          "Read the exporter clips and the timeline bookmarks of this scene again"), stretch=False))
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.clip_name = QtWidgets.QLineEdit()
        self.clip_name.setPlaceholderText("Export name, for example WPNReload")
        self.clip_name.setToolTip("The clip type comes from this name, as the game's file names use it (WPNReload is a reload).")
        self.clip_name.textChanged.connect(lambda *_: self._update_type())
        form.addRow("Clip name", self.clip_name)
        self.clip_type = QtWidgets.QComboBox()
        self.clip_type.addItem("From the clip name", None)
        for key, label in sorted(self.ann.CLIP_TYPE_LABELS.items(), key=lambda kv: kv[1]):
            self.clip_type.addItem(label, key)
        self.clip_type.addItem("None of these", "none")
        self.clip_type.setToolTip("Decides which events the check expects: a reload needs reloadComplete, a fire clip weaponFire, and so on.")
        self.clip_type.currentIndexChanged.connect(lambda *_: self._update_type())
        self.type_note = QtWidgets.QLabel("")
        form.addRow("Clip type", self.clip_type)
        form.addRow("", self.type_note)
        self.skeleton = common.combo([("Third person", "3rd"), ("First person", "1st")], "The bone list CullBone is checked against.")
        form.addRow("Skeleton", self.skeleton)
        self.fps = common.note("")
        box.addWidget(self.fps)
        lay.addWidget(frame)

        frame, box = common.section("Events")
        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Frame", "Seconds", "Event", "Check"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        common.sized(self.table, "setMinimumHeight", 200)
        self.table.itemSelectionChanged.connect(self._row_selected)
        self.table.itemDoubleClicked.connect(lambda *_: self.go_to_selected())
        box.addWidget(self.table)
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.frame = QtWidgets.QDoubleSpinBox()
        self.frame.setRange(-100000, 100000)
        self.frame.setDecimals(0)
        form.addRow("Frame", common.row(self.frame, common.button("Use the current frame", lambda: self.frame.setValue(cmds.currentTime(q=True)),
                                                                  "Fill in the frame the time slider is on")))
        self.text = QtWidgets.QLineEdit()
        self.text.setPlaceholderText("Event, for example weaponFire or SoundPlay.WPNRifleReloadMagOut")
        self.words = self.ann.vocabulary_words()
        self.notes = self.ann.vocabulary_notes()
        completer = QtWidgets.QCompleter(self.words, self)
        completer.setCaseSensitivity(QtCore.Qt.CaseInsensitive)
        completer.setFilterMode(QtCore.Qt.MatchContains)
        self.text.setCompleter(completer)
        self.text.textChanged.connect(self._text_changed)
        form.addRow("Event", self.text)
        self.param = QtWidgets.QComboBox()
        self.param.setEditable(True)
        self.param.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.param.setMinimumContentsLength(28)
        self.param.setToolTip("Values used in vanilla clips first, then every vanilla record or skeleton bone. Type to search; any text is accepted.")
        self.param_completer = QtWidgets.QCompleter([], self)
        self.param_completer.setCaseSensitivity(QtCore.Qt.CaseInsensitive)
        self.param_completer.setFilterMode(QtCore.Qt.MatchContains)
        self.param.setCompleter(self.param_completer)
        self.param_button = common.button("Use this value", self.use_param, "Put this value after the event's dot")
        self.param_label = QtWidgets.QLabel("Parameter")
        form.addRow(self.param_label, common.row(self.param, self.param_button, stretch=False))
        self.hint = common.note("%d known events complete as you type." % len(self.words))
        box.addWidget(self.hint)
        self.run_button = common.button("Add the event", self.add, "Create a bookmark with this event on this frame", "primary")
        self.run_row = common.flow(
            self.run_button,
            common.button("Change the selected event", self.apply, "Change the selected event's text and frame to the values above"),
            common.button("Remove the selected events", self.remove, "Delete the selected bookmarks"),
            common.button("Go to the selected event", self.go_to_selected, "Move the time slider to the selected event"))
        lay.addWidget(frame)

        frame, box = common.section("Insert a typical set")
        self.typical = QtWidgets.QComboBox()
        for key in ("reload", "fire_single", "fire_auto", "melee", "throw", "footsteps", "paired"):
            self.typical.addItem(self.ann.TYPICAL_LABELS[key], key)
        self.typical.currentIndexChanged.connect(self._typical_changed)
        box.addWidget(common.row(self.typical, common.button("Insert the set", self.insert_typical,
                                                             "Add the set's events to the clip range at vanilla-typical timings. Existing identical events are kept.")))
        self.typical_note = common.note("")
        box.addWidget(self.typical_note)
        lay.addWidget(frame)

        frame, box = common.section("Check")
        self.summary = QtWidgets.QLabel("")
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.issue_list = QtWidgets.QTreeWidget()
        self.issue_list.setColumnCount(4)
        self.issue_list.setHeaderLabels(["Severity", "Event", "Problem", "Confidence"])
        self.issue_list.setRootIsDecorated(False)
        common.sized(self.issue_list, "setMinimumHeight", 150)
        self.issue_list.header().setStretchLastSection(False)
        self.issue_list.itemDoubleClicked.connect(lambda *_: self.go_to_issue())
        box.addWidget(self.issue_list)
        self.fix_button = common.button("Fix the selected spelling", self.fix_selected, "Replace the event with the suggested spelling (canonical case, typo or trimmed text)")
        self.fix_all_button = common.button("Fix every spelling", self.fix_all, "Apply every suggested spelling fix in this range")
        box.addWidget(common.row(common.button("Check the events", self.validate, "Check the events in this range against the rule set"),
                                 self.fix_button, self.fix_all_button))
        lay.addWidget(frame)
        self.log = common.LogBox("FO4 Annotations", 60)
        lay.addWidget(self.log)
        lay.addWidget(self.run_row)
        self.first_control = self.clip
        common.pin(self, bottom=[self.run_row])
        self._typical_changed()
        self.refresh()

    # ---- data
    def refresh(self):
        keep = self.clip.currentText()
        self.clip.blockSignals(True)
        self.clip.clear()
        lo = cmds.playbackOptions(q=True, minTime=True)
        hi = cmds.playbackOptions(q=True, maxTime=True)
        self.clip.addItem("Playback range (%g to %g)" % (lo, hi), (lo, hi, ""))
        self.clip.addItem("Whole scene", (None, None, ""))
        for c in self.ann.exporter_clips():
            self.clip.addItem("Clip: %s (%g to %g)" % (c["name"], c["start"], c["end"]), (c["start"], c["end"], c["name"]))
        index = self.clip.findText(keep)
        self.clip.setCurrentIndex(index if index >= 0 else 0)
        self.clip.blockSignals(False)
        self.frame.setValue(cmds.currentTime(q=True))
        self.reload_table()

    def clip_range(self):
        data = self.clip.currentData()
        return (data[0], data[1]) if data else (None, None)

    def _update_type(self):
        chosen = self.clip_type.currentData()
        if chosen is None:
            types = self.ann.clip_types(self.clip_name.text())
            self.type_note.setText("detected: %s" % (", ".join(self.ann.CLIP_TYPE_LABELS.get(t, t) for t in sorted(types)) or "none"))
        else:
            self.type_note.setText("")

    def _types(self):
        chosen = self.clip_type.currentData()
        if chosen is None:
            return None
        return ["__none__"] if chosen == "none" else [chosen]

    def reload_table(self):
        data = self.clip.currentData() or (None, None, "")
        start, end = data[0], data[1]
        if data[2] and not self.clip_name.text():
            self.clip_name.setText(data[2])
        fps = self.ann._scene_fps()
        self.fps.setText("Scene rate %g fps. On export an event's time is its frame minus the clip start, in seconds, on a whole export frame." % fps)
        self.rows = self.ann.bookmarks_in_range(start, end)
        self._fill_table()
        self.validate(quiet=True)

    def _fill_table(self, issues_by_node=None):
        start = self.clip_range()[0]
        fps = self.ann._scene_fps()
        issues_by_node = issues_by_node or {}
        self.table.setRowCount(len(self.rows))
        for i, b in enumerate(self.rows):
            seconds = "" if start is None else "%.4f" % ((b["frame"] - start) / fps)
            text = b["text"] + ("  (track %d)" % b["track"] if b.get("track") else "")
            found = issues_by_node.get(b["node"], [])
            worst = min(found, key=lambda it: {"error": 0, "warning": 1, "hint": 2}.get(it["severity"], 3)) if found else None
            check = "%s %s" % (worst["severity"], worst["id"]) if worst else ""
            for col, value in enumerate(("%g" % b["frame"], seconds, text, check)):
                item = QtWidgets.QTableWidgetItem(value)
                if worst and col == 3:
                    item.setForeground(QtGui.QColor(SEVERITY_COLOURS.get(worst["severity"], "#e0e0e0")))
                    item.setToolTip("\n".join(it["message"] for it in found))
                self.table.setItem(i, col, item)
        self.table.resizeColumnsToContents()

    def selected_rows(self):
        return sorted(set(i.row() for i in self.table.selectedIndexes()))

    def _row_selected(self):
        rows = self.selected_rows()
        if len(rows) == 1:
            b = self.rows[rows[0]]
            self.frame.setValue(b["frame"])
            self.text.setText(b["text"])

    def _text_changed(self, text):
        head, param = self.ann.split_event(text)
        base = head + "." if "." in text else text
        canon = self.ann.canonical_head(head)
        known = canon is not None
        self.hint.setText(self.notes.get(text) or self.notes.get(base) or self.notes.get((canon or "") + ".") or self.notes.get(canon or "")
                          or ("Known event." if known else ("Not a known event. Check the spelling." if text.strip() else
                                                           "%d known events complete as you type." % len(self.words))))
        choices = self.ann.parameter_choices(head, self.skeleton.currentData())
        self.param.blockSignals(True)
        keep = self.param.currentText()
        self.param.clear()
        self.param.addItems(choices)
        self.param_completer.setModel(QtCore.QStringListModel(choices, self.param_completer))
        self.param.setEditText(param if param is not None else keep if choices else "")
        self.param.blockSignals(False)
        self.param.setProperty("f4Tip", ("%d values for %s. Values used in vanilla clips come first. Any text is accepted."
                                         % (len(choices), canon or head)) if choices else "")
        why = "This event takes no parameter. Type an event that does (SoundPlay, AnimObjLoad, CullBone and others) to choose one."
        for w in (self.param, self.param_button, self.param_label):
            common.depends(w, bool(choices), why)

    def use_param(self):
        head, _param = self.ann.split_event(self.text.text())
        value = self.param.currentText().strip()
        if head and value:
            self.text.setText("%s.%s" % (self.ann.canonical_head(head) or head, value))

    def _typical_changed(self, *_):
        key = self.typical.currentData()
        self.typical_note.setText(self.ann.TYPICAL_SETS[key]["description"])

    # ---- actions
    def _own(self, nodes):
        """With several rigs in the scene (a paired clip), new events belong to the rig under Working on: only that
        rig's export writes them. With one rig they stay shared, as before. Returns the words for the log."""
        try:
            ns = common.rig_namespace()
            if not nodes or ns is None or len(common.maya_fo4("rig_utils").rigs()) < 2:
                return ""
            for n in nodes:
                self.ann.set_bookmark_rig(n, ns)
            return ", for the rig %s only" % (("in the namespace " + ns) if ns else "without a namespace")
        except Exception:
            return ""

    def add(self):
        text = self.text.text()
        if not text.strip():
            self.log.say("Type the event text first.")
            return
        if text != text.strip():
            self.log.say("Note: the text has spaces around it. The check reports it; Fix removes them.")
        node = common.guarded(self.log, lambda: self.ann.create_bookmark(self.frame.value(), text))
        owner = self._own([node] if node else [])
        self.log.say("Added %s on frame %g%s." % (text, self.frame.value(), owner))
        self.reload_table()

    def apply(self):
        rows = self.selected_rows()
        text = self.text.text()
        if len(rows) != 1 or not text.strip():
            self.log.say("Select one event and give it a text.")
            return
        node = self.rows[rows[0]]["node"]
        common.guarded(self.log, lambda: self.ann.edit_bookmark(node, text=text, frame=self.frame.value()))
        self.log.say("Changed to %s on frame %g." % (text, self.frame.value()))
        self.reload_table()

    def remove(self):
        nodes = [self.rows[r]["node"] for r in self.selected_rows()]
        if not nodes:
            self.log.say("Select the events to remove.")
            return
        count = common.guarded(self.log, lambda: self.ann.delete_bookmarks(nodes))
        self.log.say("Removed %s bookmarks." % count)
        self.reload_table()

    def go_to_selected(self):
        rows = self.selected_rows()
        if rows:
            cmds.currentTime(self.rows[rows[0]]["frame"], edit=True)

    def insert_typical(self):
        start, end = self.clip_range()
        if start is None:
            self.log.say("Pick the playback range or an exporter clip first; a typical set needs a clip range.")
            return
        key = self.typical.currentData()
        made = common.guarded(self.log, lambda: self.ann.insert_typical_set(key, start, end, anchor=cmds.currentTime(q=True),
                                                                            namespace=common.rig_namespace()))
        if made is not None:
            self._own(made)
            self.log.say("%s: added %d events." % (self.ann.TYPICAL_LABELS[key], len(made)) if made else
                         "%s: nothing added (no event fits the range, or they exist already)." % self.ann.TYPICAL_LABELS[key])
        self.reload_table()
        return made

    # ---- check
    def validate(self, quiet=False):
        start, end = self.clip_range()
        self.issue_list.clear()
        self.issues = []
        if start is None:
            self.summary.setText("Pick the playback range or an exporter clip to check its events as one clip.")
            self._fill_table()
            return None
        res = common.guarded(self.log, lambda: self.ann.validate_bookmarks(start, end, self.clip_name.text(), clip_type=self._types(),
                                                                           skeleton=self.skeleton.currentData()))
        if res is None:
            return None
        self.issues = res["items"]
        by_node = {}
        for it in self.issues:
            item = QtWidgets.QTreeWidgetItem([it["severity"], it["text"] or "(clip)", it["message"] + (" Fix: " + it["fix"] if it["fix"] else ""),
                                              it["confidence"]])
            item.setForeground(0, QtGui.QColor(SEVERITY_COLOURS.get(it["severity"], "#e0e0e0")))
            item.setToolTip(2, it["message"])
            item.setData(0, QtCore.Qt.UserRole, it)
            self.issue_list.addTopLevelItem(item)
            if it.get("node"):
                by_node.setdefault(it["node"], []).append(it)
        for i in range(4):
            self.issue_list.resizeColumnToContents(i)
        types = ", ".join(self.ann.CLIP_TYPE_LABELS.get(t, t) for t in res["clip_types"] if t != "__none__") or "none"
        self.summary.setText("%d errors, %d warnings, %d hints. Clip type: %s." % (len(res["errors"]), len(res["warnings"]), len(res["hints"]), types))
        self._fill_table(by_node)
        fixes = [it for it in self.issues if it["fix"] and it.get("node")]
        for b in (self.fix_all_button, self.fix_button):
            common.depends(b, bool(fixes), "No spelling to fix: Check the events found none with a suggested fix in this range.")
        if not quiet:
            self.log.say(self.summary.text())
        return res

    def go_to_issue(self):
        item = self.issue_list.currentItem()
        it = item.data(0, QtCore.Qt.UserRole) if item else None
        if it and it.get("time") is not None and self.clip_range()[0] is not None:
            cmds.currentTime(self.clip_range()[0] + it["time"] * self.ann._scene_fps(), edit=True)

    def _apply_fixes(self, items):
        done = 0
        for it in items:
            if it.get("fix") and it.get("node") and cmds.objExists(it["node"]):
                self.ann.edit_bookmark(it["node"], text=it["fix"])
                done += 1
        self.log.say("Fixed %d spellings." % done)
        self.reload_table()
        return done

    def fix_selected(self):
        item = self.issue_list.currentItem()
        it = item.data(0, QtCore.Qt.UserRole) if item else None
        if not it or not it.get("fix"):
            self.log.say("Select a problem that has a suggested fix.")
            return 0
        return common.guarded(self.log, lambda: self._apply_fixes([it]))

    def fix_all(self):
        return common.guarded(self.log, lambda: self._apply_fixes([it for it in self.issues if it.get("fix")]))


def create_widget(parent):
    return AnnotationPanel(parent)
