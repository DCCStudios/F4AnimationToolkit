"""Space switcher panel. The work is in maya_fo4.space_switch, which scripts can call directly."""
import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtWidgets

TOOL = {
    "name": "Space switcher",
    "category": "Animation",
    "tooltip": "Change what a control follows, on one frame or over a range, without moving it in the world.",
    "order": 20,
}


class SpaceSwitcherPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(SpaceSwitcherPanel, self).__init__(parent)
        self.ss = common.maya_fo4("space_switch")
        self.entries = []
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        frame, box = common.section("Controls")
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Control", "Space now"])
        common.sized(self.tree, "setMinimumHeight", 130)     # fits a 600 pixel window at 150 % text; it grows with the panel
        self.tree.setRootIsDecorated(True)
        self.tree.itemChanged.connect(lambda *_: self._update_spaces())
        box.addWidget(self.tree)
        box.addWidget(common.row(
            common.button("Tick the selection", self.tick_selection, "Tick the controls that are selected in the scene"),
            common.button("Tick none", lambda: self.tick([]), "Untick every control"),
            common.button("Read the spaces again", self.refresh, "Read the rig's space table and each control's current space again")))
        self.source = common.note("")
        box.addWidget(self.source)
        lay.addWidget(frame)

        frame, box = common.section("Switch")
        self.form = form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.space = QtWidgets.QComboBox()
        self.space.setToolTip("The space to switch the ticked controls to. A control that has no such space is skipped.")
        form.addRow("Switch to space", self.space)
        self.mode = common.combo([("Current frame", "current"), ("Frame range", "range"), ("All keys", "all")],
                                 "Current frame: keys the old space on the frame before and the new space on this one, so nothing pops.\n"
                                 "Frame range: re-spaces the control over the range and keeps its world motion.\n"
                                 "All keys: the same over the control's whole animation.")
        self.mode.currentIndexChanged.connect(self._mode_changed)
        form.addRow("On which frames", self.mode)
        self.start = QtWidgets.QDoubleSpinBox()
        self.end = QtWidgets.QDoubleSpinBox()
        for spin in (self.start, self.end):
            spin.setRange(-100000, 100000)
            spin.setDecimals(0)
        self.range_row = common.row(self.start, QtWidgets.QLabel("to"), self.end,
                                    common.button("Use the playback range", self.range_from_timeline,
                                                  "Fill in the start and end of the time slider's playback range"))
        form.addRow("Range", self.range_row)
        self.every = common.combo([("Key every frame", True), ("Key only the times that already have keys", False)],
                                  "Every frame keeps the world motion exactly. Existing keys only keeps it on those keys and lets Maya interpolate between them.")
        form.addRow("Keys", self.every)
        self.restore = QtWidgets.QCheckBox("Go back to the old space after the range")
        self.restore.setToolTip("Keys the old space on the frame after the range, so the animation after it plays as before.")
        form.addRow("", self.restore)
        self.restore_note = common.note("")
        form.addRow("", self.restore_note)
        self.restore.toggled.connect(self._restore_note)
        self.layer = common.note("")
        box.addWidget(self.layer)
        self.run_button = common.button("Switch space", self.run, "Switch the ticked controls. One undo step.", "primary")
        self.run_row = common.flow(self.run_button)
        lay.addWidget(frame)

        # Rig 2.2.2: the weapon control can carry the IK hands. Hidden on rigs whose IK hands have no Weapon space.
        self.weapon_frame, box = common.section("Weapon and hands")
        box.addWidget(common.note("Uses the frames chosen above (current frame, range or all keys); the pose is kept."))
        self.hands_pick = common.combo([("Both hands", ("L", "R")), ("Right hand", ("R",)), ("Left hand", ("L",))],
                                       "The IK hands the two buttons act on.")
        self.weapon_follow = common.combo([("COG", "COG"), ("World", "World")],
                                          "Where the weapon control goes while it carries the hands: it cannot follow a hand then.")
        wform = QtWidgets.QFormLayout()
        wform.addRow("Hands", self.hands_pick)
        wform.addRow("Weapon follows", self.weapon_follow)
        box.addLayout(wform)
        self.weapon_drives = common.button("Weapon drives the hands", self.weapon_drives_hands,
                                           "Puts the weapon control in COG or World and the chosen IK hands in Weapon space, pose kept: "
                                           "moving the weapon control then carries the hands. One undo step.")
        self.hands_drive = common.button("Hands drive the weapon", self.hands_drive_weapon,
                                         "The chosen IK hands back to their default space and the weapon control back to following the "
                                         "hand, pose kept. One undo step.")
        box.addWidget(common.flow(self.weapon_drives, self.hands_drive))
        lay.addWidget(self.weapon_frame)
        lay.addWidget(self.run_row)
        self.first_control = self.tree
        common.pin(self, bottom=[self.run_row])
        self.log = common.LogBox("FO4 Space")
        lay.addWidget(self.log)
        self.range_from_timeline()
        self._mode_changed()
        self.refresh()

    # ---- list
    def refresh(self):
        ticked = set(self.ticked_names())
        choice = common.rig_choice()
        self.entries = self.ss.list_space_controls(namespace=choice["namespace"]) if choice["resolved"] else []
        self.tree.blockSignals(True)
        self.tree.clear()
        groups = {}
        for entry in self.entries:
            parent = groups.get(entry["group"])
            if parent is None:
                # A group a newer rig adds (rig 2.2.0: the IK hand and foot spaces) shows by its own name.
                parent = QtWidgets.QTreeWidgetItem([self.ss.GROUP_LABELS.get(entry["group"], str(entry["group"]).replace("_", " ").capitalize()), ""])
                parent.setFlags(parent.flags() | QtCore.Qt.ItemIsAutoTristate | QtCore.Qt.ItemIsUserCheckable)
                self.tree.addTopLevelItem(parent)
                groups[entry["group"]] = parent
            name = entry.get("label") or entry["name"]          # rig 2.2.0 IK entries read "Left hand IK" and so on
            label = name if not entry["namespace"] else "%s (%s)" % (name, entry["namespace"])
            try:
                now = self.ss.current_space(entry)
            except Exception:
                now = "?"
            item = QtWidgets.QTreeWidgetItem([label, now])
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(0, QtCore.Qt.Checked if entry["control"] in ticked else QtCore.Qt.Unchecked)
            item.setData(0, QtCore.Qt.UserRole, entry["control"])
            item.setToolTip(0, "%s. Spaces: %s. Default: %s." % (entry["control"].split("|")[-1], ", ".join(entry["spaces"]), entry["default"]))
            parent.addChild(item)
        for parent in groups.values():
            parent.setExpanded(True)
        self.tree.resizeColumnToContents(0)
        self.tree.blockSignals(False)
        sources = sorted(set(e["source"] for e in self.entries))
        words = {"rig": "the rig's own table (fo4RigInfo.spaceSwitch)", "legacy": "an older rig build (Main.weaponSpace)", "table": "the extra table file"}
        self.source.setText("%d controls from %s." % (len(self.entries), " and ".join(words[s] for s in sources)) if self.entries
                            else choice["reason"] if not choice["resolved"] else
                            "This rig has no controls that can switch space.")
        self._update_spaces()
        self._update_layer()
        has_weapon_hands = bool(choice["resolved"] and self.ss.weapon_hand_entries(choice["namespace"], self.entries))
        self.weapon_frame.setVisible(has_weapon_hands)

    def _weapon_hands(self, which):
        try:
            ns = common.require_rig()
        except RuntimeError as e:
            self.log.say(str(e))
            return None
        mode = self.mode.currentData()
        hands = self.hands_pick.currentData()

        def work():
            try:
                if which == "weapon":
                    rep = self.ss.weapon_drives_hands(ns, hands=hands, weapon_space=self.weapon_follow.currentData(), mode=mode,
                                                      start=self.start.value(), end=self.end.value(), log=self.log.say)
                else:
                    rep = self.ss.hands_drive_weapon(ns, hands=hands, mode=mode, start=self.start.value(), end=self.end.value(),
                                                     log=self.log.say)
            except self.ss.SpaceSwitchError as e:
                self.log.say(str(e))           # the rig's or the toolkit's refusal, as it is
                return None
            self.log.say("%s: done for the %s hand%s (%s)." % ("Weapon drives the hands" if which == "weapon" else "Hands drive the weapon",
                                                                " and ".join(self.ss.HAND_NAMES[h] for h in rep["hands"]),
                                                                "s" if len(rep["hands"]) > 1 else "",
                                                                "the rig's own function" if rep.get("by") == "rig" else "pose kept by the toolkit"))
            return rep
        rep = common.guarded(self.log, work)
        self.refresh()
        return rep

    def weapon_drives_hands(self):
        return self._weapon_hands("weapon")

    def hands_drive_weapon(self):
        return self._weapon_hands("hands")

    def _items(self):
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            for j in range(parent.childCount()):
                yield parent.child(j)

    def ticked_names(self):
        return [item.data(0, QtCore.Qt.UserRole) for item in self._items() if item.checkState(0) == QtCore.Qt.Checked]

    def tick(self, controls):
        wanted = set(controls)
        self.tree.blockSignals(True)
        for item in self._items():
            item.setCheckState(0, QtCore.Qt.Checked if item.data(0, QtCore.Qt.UserRole) in wanted else QtCore.Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update_spaces()

    def tick_selection(self):
        selected = set(cmds.ls(selection=True, long=True) or [])
        hits = [e["control"] for e in self.entries if e["control"] in selected]
        self.tick(hits)
        if not hits:
            self.log.say("Nothing in the selection can switch space.")

    def _update_spaces(self):
        ticked = set(self.ticked_names())
        keep = self.space.currentText()
        names = []
        for entry in self.entries:
            if entry["control"] in ticked or not ticked:
                for s in entry["spaces"]:
                    if s not in names:
                        names.append(s)
        self.space.clear()
        self.space.addItems(names)
        if keep in names:
            self.space.setCurrentText(keep)
        self._update_layer()

    def _update_layer(self):
        layers = [l for l in cmds.ls(type="animLayer") or [] if cmds.animLayer(l, q=True, selected=True)]
        if not cmds.ls(type="animLayer"):
            self.layer.setText("Animation layers: none in this scene. Keys go to the controls directly.")
        else:
            self.layer.setText("Animation layers: keys go to the selected layer a control is a member of (%s), else to BaseAnimation. "
                               "The result names the layer that was keyed." % (", ".join(layers) or "none selected"))

    def _mode_changed(self, *_):
        mode = self.mode.currentData()
        # Rows that only apply to some modes are hidden in the others.
        common.depends(self.range_row, mode == "range", "", hide=True, form=self.form)
        common.depends(self.restore, mode == "range", "", hide=True, form=self.form)
        common.depends(self.restore_note, mode == "range", "", hide=True, form=self.form)
        common.depends(self.every, mode != "current", "", hide=True, form=self.form)
        self._restore_note()

    def _restore_note(self, *_):
        if self.mode.currentData() != "range":
            self.restore_note.setText("")
        elif self.restore.isChecked():
            self.restore_note.setText("After the range the control goes back to its old space; later frames play as before.")
        else:
            self.restore_note.setText("Unticked (the default): the control stays in the new space after the range, so later "
                                      "frames are in the new space too.")

    def range_from_timeline(self):
        self.start.setValue(cmds.playbackOptions(q=True, minTime=True))
        self.end.setValue(cmds.playbackOptions(q=True, maxTime=True))

    # ---- run
    def run(self):
        try:
            common.require_rig()
        except RuntimeError as e:
            self.log.say(str(e))
            return None
        controls = self.ticked_names()
        if not controls:
            self.log.say("Tick at least one control.")
            return None
        space = self.space.currentText()
        mode = self.mode.currentData()

        def work():
            rep = self.ss.switch_space(controls, space, mode=mode, start=self.start.value(), end=self.end.value(),
                                       every_frame=bool(self.every.currentData()), restore_after=self.restore.isChecked(),
                                       entries=self.entries)
            done = [c for c in rep["controls"] if not c.get("skipped")]
            for c in rep["controls"]:
                if c.get("skipped"):
                    self.log.say("%s: skipped, %s" % (c["control"], c["skipped"]))
                elif c["max_position_error"] > self.ss.WORLD_TOLERANCE[0] or c["max_rotation_error_deg"] > self.ss.WORLD_TOLERANCE[1]:
                    self.log.say("%s: NOT KEPT IN PLACE. Switched %s to %s on %d keyed frames, but the control moved by up to %.4f units "
                                 "and %.3f degrees (a locked or limited channel cannot follow). Undo, or unlock the channel and "
                                 "switch again.%s" % (c["control"], c["from"], c["to"], c["keys"], c["max_position_error"],
                                                       c["max_rotation_error_deg"], " " + c["note"] if c.get("note") else ""))
                else:
                    self.log.say("%s: %s to %s, %d keyed frames, held in place (largest world change %.1e units, %.1e degrees)%s"
                                 % (c["control"], c["from"], c["to"], c["keys"], c["max_position_error"], c["max_rotation_error_deg"],
                                    ". " + c["note"] if c.get("note") else ""))
            if done:
                self.log.say("Frames %g to %g. Keys went to: %s." % (rep["start"], rep["end"], rep["layer"]))
            return rep
        rep = common.guarded(self.log, work)
        self.refresh()
        return rep


def create_widget(parent):
    return SpaceSwitcherPanel(parent)
