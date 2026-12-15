"""NIF animation: bring an animated NIF (a door, a container, a pickup) into the scene with its sequences, and write them back."""
import os

import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtWidgets

TOOL = {
    "name": "NIF animation",
    "category": "Animation",
    "tooltip": "Import a NIF with its animation sequences as keys on its nodes, edit them beside the character's clip on one "
               "timeline, edit the text keys, and export the sequences back into the NIF. Also adds sequences to a NIF that has none.",
    "order": 45,
}

CYCLES = (("Play once (clamp)", 2), ("Loop", 0), ("Back and forth (reverse)", 1))


class NifAnimationPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(NifAnimationPanel, self).__init__(parent)
        self.ns = common.maya_fo4("nif_scene")
        self.na = common.maya_fo4("nif_anim")
        self.mt = common.maya_fo4("materials")
        self._filling = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(common.note("A NIF's sequences lie one after the other on the scene timeline, so one of them can share its frames with "
                                  "the character's clip. Set the scene to 30 frames a second first: the game's files are made at 30."))

        frame, box = common.section("NIF file")
        self.path = common.PathEdit("file", (".nif",), "A NIF with animation sequences, or one without to add sequences to")
        self.path.path_set.connect(lambda _p: self.read_file())
        self.path_row = common.row(self.path, common.button("Choose NIF...", self.browse, "Pick the NIF to import"), stretch=False)
        box.addWidget(self.path_row)
        self.file_note = common.note("")
        box.addWidget(self.file_note)
        self.textured = QtWidgets.QCheckBox("Show game textures")
        self.textured.setChecked(self.mt.textured_default())
        self.textured.setToolTip("On: the meshes get their game textures. Off: the plain grey look. Shared with the Weapon browser and Props.")
        self.textured.toggled.connect(lambda on: cmds.optionVar(intValue=(self.mt.TEXTURED_VAR, int(bool(on)))))
        self.in_game_space = QtWidgets.QCheckBox("Stand it in the rig's game space")
        self.in_game_space.setChecked(True)
        self.in_game_space.setToolTip("On: the object is placed in the game's Z up space of the rig under Working on, so a world object "
                                      "made to fit a character clip lines up with the character. Off, or no rig: it comes in at the "
                                      "scene origin as the file has it.")
        self.at_current = QtWidgets.QCheckBox("First sequence starts at the current frame")
        self.at_current.setToolTip("On: the sequences are laid out from the current frame. Off: from frame 0. Move one later with "
                                   "'Use the timeline range' and by moving its keys.")
        box.addWidget(common.row(self.textured, self.in_game_space, self.at_current))
        lay.addWidget(frame)

        frame, box = common.section("In this scene")
        self.scenes = common.combo([], "The imported NIFs of this scene. The lists below show the one picked here.")
        self.scenes.currentIndexChanged.connect(lambda *_: self.fill_sequences())
        box.addWidget(common.row(self.scenes, common.button("Remove this NIF from the scene", self.remove_scene,
                                                           "Delete the picked NIF's nodes, meshes and keys from the scene, after asking "
                                                           "(the file is not touched; one undo brings it back)"),
                                 common.button("Point to its file...", self.relink,
                                               "Tell the scene where this NIF's file is now, when it was moved or renamed or the scene "
                                               "comes from another computer")))
        self.scene_note = common.note("")
        box.addWidget(self.scene_note)
        lay.addWidget(frame)

        frame, box = common.section("Sequences")
        self.seq_table = QtWidgets.QTableWidget(0, 6)
        self.seq_table.setHorizontalHeaderLabels(["Name", "From frame", "To frame", "Seconds", "Plays", "Moves"])
        self.seq_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.seq_table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.seq_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.seq_table.verticalHeader().setVisible(False)
        self.seq_table.horizontalHeader().setStretchLastSection(True)
        common.sized(self.seq_table, "setMinimumHeight", 120)
        self.seq_table.itemSelectionChanged.connect(self.sequence_picked)
        self.seq_table.itemDoubleClicked.connect(lambda *_: self.show_sequence())
        box.addWidget(self.seq_table)
        box.addWidget(common.row(
            common.button("Show on the timeline", self.show_sequence, "Set the playback range to the picked sequence and go to its first frame"),
            common.button("Show all", self.show_all, "Set the playback range to cover every sequence of this NIF"),
            common.button("Select its nodes", self.select_nodes, "Select the nodes the picked sequence moves, to see their keys")))
        self.seq_name = QtWidgets.QLineEdit()
        self.seq_name.setPlaceholderText("Sequence name, as the game or the behavior file calls it")
        self.seq_cycle = common.combo(list(CYCLES), "What the game does at the end of the sequence")
        box.addWidget(common.row(QtWidgets.QLabel("Name"), self.seq_name, QtWidgets.QLabel("Plays"), self.seq_cycle, stretch=False))
        box.addWidget(common.row(
            common.button("Apply name and plays", self.apply_sequence, "Give the picked sequence the name and the way of playing set above"),
            common.button("Use the timeline range", self.use_range, "Make the playback range the picked sequence's frames (keys are not moved; "
                                                                    "its length and its end text key follow). Refused when the range meets another sequence's frames."),
            common.button("Add a sequence", self.add_sequence, "A new sequence with the name and way of playing set above, over the "
                                                               "playback range, which must be clear of the other sequences. It moves the nodes you key inside that range."),
            common.button("Remove the sequence", self.remove_sequence, "Take the picked sequence off the list, after asking, so it is "
                                                                       "not exported. Its keys stay in the scene; undo brings it back.")))
        lay.addWidget(frame)

        frame, box = common.section("Text keys of the picked sequence")
        box.addWidget(common.note("The game reads these by name: every sequence begins with start and finishes with end. Double click a "
                                  "frame or a text to change it."))
        self.key_table = QtWidgets.QTableWidget(0, 3)
        self.key_table.setHorizontalHeaderLabels(["Frame", "Seconds", "Text"])
        self.key_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.key_table.verticalHeader().setVisible(False)
        self.key_table.horizontalHeader().setStretchLastSection(True)
        common.sized(self.key_table, "setMinimumHeight", 90)
        self.key_table.itemChanged.connect(self.key_edited)
        box.addWidget(self.key_table)
        self.key_text = QtWidgets.QLineEdit()
        self.key_text.setPlaceholderText("Text of a new key")
        box.addWidget(common.row(self.key_text,
                                 common.button("Add at the current frame", self.add_key, "Add a text key with this text at the current frame"),
                                 common.button("Remove the selected key", self.remove_key, "Remove the text key selected in the table"),
                                 stretch=False))
        lay.addWidget(frame)

        frame, box = common.section("Bones of a skinned NIF")
        box.addWidget(common.note("A NIF skinned to the character (an anim object the clip carries) is shown with the Props tool. Here "
                                  "you can write a copy of the NIF above that rides another bone."))
        self.bone_from = common.combo([], "A bone the NIF above is skinned to")
        self.bone_to = common.combo([(b, b) for b in common.maya_fo4("prop_attach").ANIMOBJECT_BONES], "The bone it should ride instead")
        box.addWidget(common.row(QtWidgets.QLabel("Skinned to"), self.bone_from, QtWidgets.QLabel("ride instead"), self.bone_to,
                                 common.button("Write a copy...", self.rebind, "Save a copy of the NIF with that bone renamed. The mesh "
                                                                               "keeps its place relative to the bone it rides.")))
        lay.addWidget(frame)

        self.resample = QtWidgets.QCheckBox("Read every channel from the scene's keys")
        self.resample.setToolTip("Off: a node whose keys you did not change is written exactly as the source file had it, and only "
                                 "changed nodes are read from the scene, one key per frame. On: every node is read from the scene.")
        self.import_button = common.button("Import the NIF", self.import_file, "Bring the NIF above into the scene with its sequences", "primary")
        self.export_button = common.button("Export the NIF...", self.export_file,
                                           "Write the picked NIF's file again with the sequences of this scene. A file you write over is "
                                           "first kept as a .bak beside it.", "primary")
        self.run_row = common.flow(self.import_button, self.export_button, self.resample)
        self.log = common.LogBox("FO4 NIF animation", 80)
        lay.addWidget(self.log)
        lay.addWidget(self.run_row)
        self.first_control = self.path
        common.pin(self, top=[self.path_row], bottom=[self.run_row])
        self._scene_callbacks = []
        self._shown_group = None
        self.dialogs_block = True          # tests set this off: dialogs are then shown without waiting, and kept in last_dialog
        self.last_dialog = None
        self.source_choice = None          # tests: "backup", "disk", a base file's path or "cancel" in place of the dialog
        self._watch_scene()
        self.refresh()

    # ------------------------------------------------------------------ what the animator must see
    def tell(self, title, lines):
        """A dialog with a list the animator has to close: errors and export warnings (the log box scrolls away)."""
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(title)
        lay = QtWidgets.QVBoxLayout(dlg)
        box = QtWidgets.QPlainTextEdit()
        box.setReadOnly(True)
        box.setPlainText("\n\n".join(str(x) for x in lines))
        lay.addWidget(box)
        ok = QtWidgets.QPushButton("OK")
        ok.clicked.connect(dlg.accept)
        lay.addWidget(ok)
        dlg.resize(common.px(620), common.px(320))
        self.last_dialog = {"title": title, "lines": [str(x) for x in lines], "widget": dlg}
        if self.dialogs_block:
            dlg.exec()
        else:
            dlg.show()
        return dlg

    def ask(self, title, text):
        return QtWidgets.QMessageBox.question(self, title, text) == QtWidgets.QMessageBox.StandardButton.Yes

    def guarded(self, fn):
        """Run fn. A failure goes to the log box, the script editor and a dialog, never up into Qt."""
        try:
            return fn()
        except Exception as e:
            import traceback
            print(traceback.format_exc())
            self.log.say("Failed: %s" % e)
            self.tell("NIF animation: this did not work", [str(e)])
            return None

    def _watch_scene(self):
        """Read the scene's NIFs again when a scene is opened or a new one is made (the lists would else show the last
        scene's). The callbacks go when the panel does."""
        try:
            import maya.api.OpenMaya as om

            def later(*_a):
                if common.alive(self):
                    try:
                        self.refresh()
                    except Exception:
                        pass
            for msg in (om.MSceneMessage.kAfterOpen, om.MSceneMessage.kAfterNew):
                self._scene_callbacks.append(om.MSceneMessage.addCallback(msg, later))
            for event in ("Undo", "Redo"):           # a sequence removed, renamed or added can be undone
                self._scene_callbacks.append(om.MEventMessage.addEventCallback(event, later))
            ids = self._scene_callbacks

            def drop(*_a):
                for i in ids:
                    try:
                        om.MMessage.removeCallback(i)
                    except Exception:
                        pass
                del ids[:]
            self.destroyed.connect(drop)
        except Exception as e:
            print("[FO4 NIF animation] scene callbacks not set: %s" % e)

    # ------------------------------------------------------------------ the file
    def browse(self):
        path = common.choose_file(self, "NIF to import", "nif_animation", "NIF (*.nif)", self.path.path())
        if path:
            self.set_path(path)

    def set_path(self, path):
        self.path.setText(path)
        self.read_file()

    def read_file(self):
        """Say what the file holds, and list its skin bones."""
        self.bone_from.clear()
        path = self.path.path()
        if not os.path.isfile(path):
            self.file_note.setText("")
            return None
        try:
            doc = self.na.NifDoc.load(path)
        except Exception as e:
            self.file_note.setText("Cannot read this file: %s" % e)
            return None
        seqs = doc.sequences()
        bones = []
        for sk in doc.skins():
            for b in sk["bones"]:
                if b is not None and b.name and str(b.name) not in bones:
                    bones.append(str(b.name))
        for b in bones:
            self.bone_from.addItem(b, b)
        text = "%d blocks. " % len(doc.blocks)
        text += ("Sequences: %s. " % ", ".join("%s (%.2f s)" % (s.name, s.stop_time - s.start_time) for s in seqs)) if seqs else \
            "No sequences: import it, key its nodes, add a sequence and export. "
        if bones:
            text += "Skinned to %s. " % ", ".join(bones)
        notes = [t for t in doc.by_type("NiTextKeyExtraData") if t.index not in [s.text_keys for s in seqs]]
        if notes:
            text += "Notes kept in the file: %s." % "; ".join(str(x).strip() for t in notes for _s, x in t.keys)
        self.file_note.setText(text)
        return doc

    def import_file(self):
        def go():
            path = self.path.path()
            if not os.path.isfile(path):
                self.log.say("Choose a NIF first.")
                return None
            start = cmds.currentTime(query=True) if self.at_current.isChecked() else 0
            rep = self.ns.import_nif(path, textured=self.textured.isChecked(), log=self.log.say, start_frame=start)
            if self.in_game_space.isChecked():
                choice = common.rig_choice()
                if choice["resolved"] and choice["namespace"] is not None:
                    try:
                        self.ns.follow_game_space(rep["group"], choice["namespace"])
                        self.log.say("Placed in the game space of the rig %s." % (choice["namespace"] or "(no namespace)"))
                    except Exception as e:
                        self.log.say("Not placed in a rig's game space: %s" % e)
                else:
                    self.log.say("No rig to stand it by, so it is at the scene origin as the file has it (Z up).")
            self.refresh(select=rep["group"])
            return rep
        return self.guarded(go)

    # ------------------------------------------------------------------ lists
    def group(self):
        return self.scenes.currentData()

    def refresh(self, select=None):
        if hasattr(self, "textured"):
            self.textured.blockSignals(True)
            self.textured.setChecked(self.mt.textured_default())
            self.textured.blockSignals(False)
        keep = select or self.group()
        self.scenes.blockSignals(True)
        self.scenes.clear()
        try:
            found = self.ns.find_scenes()
        except Exception as e:
            found = []
            self.log.say("The scene's NIFs could not be listed: %s" % e)
        for sc in found:
            self.scenes.addItem("%s  (%s)" % (sc["name"], os.path.basename(sc["source"])), sc["group"])
        if keep:
            i = self.scenes.findData(keep)
            if i >= 0:
                self.scenes.setCurrentIndex(i)
        self.scenes.blockSignals(False)
        self.fill_sequences()

    def fill_scene_note(self):
        """Under the NIF picked: where its file is and whether it is still the file the scene was made from, and keys
        that lie in no sequence's frames (they are not exported)."""
        group = self.group()
        if not group:
            self.scene_note.setText("")
            return
        lines = []
        try:
            st = self.ns.source_state(group)
            if not st["exists"]:
                lines.append("Its file is not there: %s. Use 'Point to its file...'." % st["source"])
            elif not st["matches"]:
                lines.append("Its file changed on disk since this scene's record of it (%s). Export will ask what to build on."
                             % os.path.basename(st["source"]))
            bare, driven = self.ns.keyless_nodes(group)
            if bare and len(bare) == len(driven):
                lines.append("None of the %d nodes its file animates has keys here. A group copied with Edit > Duplicate looks "
                             "like this: the keys are not copied (Duplicate Special with 'Duplicate input graph' keeps them). "
                             "Export will ask before writing still poses over the file's animation." % len(bare))
            stray = self.ns.stray_keys(group)
            if stray:
                some = sorted(stray.items())[:4]
                lines.append("Keys outside every sequence's frames, which are not exported: %s%s." % (
                    "; ".join("%s at %s" % (n, ", ".join("%g" % f for f in fr[:5]) + (", ..." if len(fr) > 5 else "")) for n, fr in some),
                    "; ..." if len(stray) > 4 else ""))
        except Exception as e:
            lines.append(str(e))
        self.scene_note.setText(" ".join(lines))

    def relink(self, path=None):
        def go():
            group = self.group()
            if not group:
                raise RuntimeError("There is no imported NIF in this scene.")
            new = path
            if not new:
                new = common.choose_file(self, "Where this NIF's file is now", "nif_animation", "NIF (*.nif)",
                                         cmds.getAttr("%s.%s" % (group, self.ns.SOURCE_ATTR)) or "")
            if not new:
                return None
            st = self.ns.relink(group, new)
            self.log.say("This NIF's file is now %s%s." % (st["source"], "" if st["matches"] else
                                                          ". It is not the same file by its bytes: export will ask what to build on"))
            self.refresh(select=group)
            return st
        return self.guarded(go)

    def picked(self):
        """Number (id) of the sequence picked in the table, or None. Names can repeat in a file, ids cannot."""
        row = self.seq_table.currentRow()
        item = self.seq_table.item(row, 0) if row >= 0 else None
        return item.data(QtCore.Qt.UserRole) if item is not None else None

    def fill_sequences(self, select=None):
        group = self.group()
        # the picked sequence belongs to the NIF shown: another NIF's list starts with nothing picked
        keep = select if select is not None else (self.picked() if group == self._shown_group else None)
        self._shown_group = group
        self._filling = True
        self.seq_table.setRowCount(0)
        self.seq_table.setCurrentCell(-1, -1)
        self.seq_table.clearSelection()
        self.key_table.setRowCount(0)
        self.fill_scene_note()
        recs = []
        if group:
            try:
                recs = self.ns.sequences(group)
            except Exception as e:
                self.log.say(str(e))
        cycle_names = {v: k for k, v in CYCLES}
        shown = {"sequences": recs}
        for rec in recs:
            row = self.seq_table.rowCount()
            self.seq_table.insertRow(row)
            cells = [self.ns.label(shown, rec), "%g" % round(rec["start_frame"], 3), "%g" % round(rec["end_frame"], 3),
                     "%.3f" % (rec["stop_time"] - rec["start_time"]), cycle_names.get(rec["cycle_type"], str(rec["cycle_type"])),
                     (", ".join(rec["channels"]) or "new: the nodes you key") + ((" and %d other channels kept" % rec["other"]) if rec.get("other") else "")]
            for c, text in enumerate(cells):
                item = QtWidgets.QTableWidgetItem(text)
                item.setData(QtCore.Qt.UserRole, rec["id"])
                self.seq_table.setItem(row, c, item)
            if rec["id"] == keep:
                self.seq_table.selectRow(row)
        self._filling = False
        self.seq_table.resizeColumnsToContents()
        self.sequence_picked()

    def _rec(self):
        key, group = self.picked(), self.group()
        if not group:
            raise RuntimeError("Import a NIF first.")
        if key is None:
            raise RuntimeError("Pick a sequence in the list first.")
        for rec in self.ns.sequences(group):
            if rec["id"] == key:
                return group, rec
        raise RuntimeError("That sequence is gone; refresh the list.")

    def sequence_picked(self):
        if self._filling:
            return
        self._filling = True
        self.key_table.setRowCount(0)
        try:
            group, rec = self._rec()
        except Exception:
            self.seq_name.clear()            # nothing picked: no name of an earlier pick left standing
            self._filling = False
            return
        self.seq_name.setText(rec["name"])
        i = self.seq_cycle.findData(rec["cycle_type"])
        if i >= 0:
            self.seq_cycle.setCurrentIndex(i)
        for t, text in rec["text_keys"]:
            row = self.key_table.rowCount()
            self.key_table.insertRow(row)
            self.key_table.setItem(row, 0, QtWidgets.QTableWidgetItem("%g" % round(self.ns.text_key_frame(rec, t), 3)))
            sec = QtWidgets.QTableWidgetItem("%.4f" % t)
            sec.setFlags(sec.flags() & ~QtCore.Qt.ItemIsEditable)
            sec.setData(QtCore.Qt.UserRole, t)
            self.key_table.setItem(row, 1, sec)
            self.key_table.setItem(row, 2, QtWidgets.QTableWidgetItem(text))
        self._filling = False

    # ------------------------------------------------------------------ sequences
    def show_sequence(self):
        def go():
            group, rec = self._rec()
            rng = self.ns.show_sequence(group, rec["id"])
            self.log.say("Timeline on %s: frames %g to %g." % (rec["name"], rng[0], rng[1]))
            return rng
        return self.guarded(go)

    def show_all(self):
        def go():
            if not self.group():
                raise RuntimeError("Import a NIF first.")
            rng = self.ns.show_sequence(self.group(), None)
            if rng:
                self.log.say("Timeline on every sequence: frames %g to %g." % rng)
            else:
                self.log.say("This NIF has no sequences yet.")
            return rng
        return self.guarded(go)

    def select_nodes(self):
        def go():
            group, rec = self._rec()
            nodes = self.ns.nodes_of(group)
            picked = [nodes[n] for n in rec["channels"] if n in nodes]
            if not picked:
                picked = [n for n in nodes.values() if self.ns.keys_inside(n, rec["start_frame"], rec["end_frame"])]
            if not picked:
                self.log.say("This sequence moves no node yet. Key the nodes inside its frames.")
                return []
            cmds.select(picked, replace=True)
            self.log.say("Selected %d nodes." % len(picked))
            return picked
        return self.guarded(go)

    def apply_sequence(self):
        def go():
            group, rec = self._rec()
            name = self.seq_name.text().strip()
            if not name:
                raise RuntimeError("A sequence needs a name.")
            self.ns.update_sequence(group, rec["id"], new_name=name, cycle_type=self.seq_cycle.currentData())
            self.log.say("Sequence %s: name %s, %s." % (rec["name"], name, self.seq_cycle.currentText()))
            self.fill_sequences(select=rec["id"])
            return name
        return self.guarded(go)

    def _range(self):
        return cmds.playbackOptions(query=True, minTime=True), cmds.playbackOptions(query=True, maxTime=True)

    def use_range(self):
        def go():
            group, rec = self._rec()
            lo, hi = self._range()
            new = self.ns.update_sequence(group, rec["id"], start_frame=lo, end_frame=hi)
            self.log.say("Sequence %s now covers frames %g to %g (%.3f s)." % (rec["name"], lo, hi, new["stop_time"] - new["start_time"]))
            self.fill_sequences(select=rec["id"])
            return new
        return self.guarded(go)

    def add_sequence(self):
        def go():
            if not self.group():
                raise RuntimeError("Import a NIF first.")
            name = self.seq_name.text().strip()
            if not name:
                raise RuntimeError("Type a name for the new sequence first.")
            lo, hi = self._range()
            rec = self.ns.add_sequence(self.group(), name, lo, hi, self.seq_cycle.currentData())
            self.log.say("Added the sequence %s over frames %g to %g. On export it moves the nodes that have keys inside those "
                         "frames." % (name, lo, hi))
            self.fill_sequences(select=rec["id"])
            return rec
        return self.guarded(go)

    def remove_sequence(self):
        def go():
            group, rec = self._rec()
            if not self.ask("Remove the sequence", "Take %s off the list of %s? It is then not exported. Its keys stay in the "
                                                   "scene, and undo brings it back." % (rec["name"], group.split("|")[-1])):
                return None
            self.ns.remove_sequence(group, rec["id"])
            self.log.say("Removed the sequence %s from the list. Its keys are still in the scene." % rec["name"])
            self.fill_sequences()
            return rec
        return self.guarded(go)

    def remove_scene(self):
        def go():
            group = self.group()
            if not group:
                raise RuntimeError("There is no imported NIF in this scene.")
            if not self.ask("Remove this NIF", "Remove %s with its nodes, meshes and keys from the scene? The file on disk is not "
                                               "touched, and undo brings it back." % group.split("|")[-1]):
                return None
            self.ns.remove_scene(group)
            self.log.say("Removed %s from the scene." % group.split("|")[-1])
            self.refresh()
            return True
        return self.guarded(go)

    # ------------------------------------------------------------------ text keys
    def _table_keys(self, rec):
        keys = []
        for row in range(self.key_table.rowCount()):
            text = self.key_table.item(row, 2).text()
            old = self.key_table.item(row, 1).data(QtCore.Qt.UserRole)
            try:
                frame = float(self.key_table.item(row, 0).text())
            except ValueError:
                raise RuntimeError("A frame must be a number.")
            # an untouched frame keeps the file's exact time
            seconds = old if old is not None and abs(self.ns.text_key_frame(rec, old) - frame) < 5e-4 else self.ns.text_key_seconds(rec, frame)
            keys.append([seconds, text])
        return keys

    def key_edited(self, _item=None):
        if self._filling:
            return None

        def go():
            group, rec = self._rec()
            keys = self.ns.set_text_keys(group, rec["id"], self._table_keys(rec))
            self.log.say("Text keys of %s: %s." % (rec["name"], ", ".join("%s at %.3f s" % (x, t) for t, x in keys)))
            self.sequence_picked()
            return keys
        return self.guarded(go)

    def add_key(self):
        def go():
            group, rec = self._rec()
            text = self.key_text.text().strip()
            if not text:
                raise RuntimeError("Type the text of the new key first.")
            frame = cmds.currentTime(query=True)
            if frame < rec["start_frame"] - 1e-6 or frame > rec["end_frame"] + 1e-6:
                raise RuntimeError("The current frame %g is outside this sequence (frames %g to %g)." % (frame, rec["start_frame"], rec["end_frame"]))
            keys = [list(k) for k in rec["text_keys"]] + [[self.ns.text_key_seconds(rec, frame), text]]
            self.ns.set_text_keys(group, rec["id"], keys)
            self.log.say("Added the text key %s at frame %g of %s." % (text, frame, rec["name"]))
            self.sequence_picked()
            return keys
        return self.guarded(go)

    def remove_key(self):
        def go():
            group, rec = self._rec()
            rows = sorted({i.row() for i in self.key_table.selectedItems()})
            if not rows:
                raise RuntimeError("Select a text key in the table first.")
            keys = [k for i, k in enumerate(self._table_keys(rec)) if i not in rows]
            self.ns.set_text_keys(group, rec["id"], keys)
            self.log.say("Removed %d text keys from %s." % (len(rows), rec["name"]))
            self.sequence_picked()
            return keys
        return self.guarded(go)

    # ------------------------------------------------------------------ files out
    def export_file(self, path=None):
        def go():
            group = self.group()
            if not group:
                raise RuntimeError("Import a NIF first.")
            source = cmds.getAttr("%s.%s" % (group, self.ns.SOURCE_ATTR)) or ""
            out = path
            if not out:
                stem, ext = os.path.splitext(source)
                out, _f = QtWidgets.QFileDialog.getSaveFileName(self, "Write the NIF", stem + "_edited" + (ext or ".nif"), "NIF (*.nif)")
            if not out:
                return None
            kw = {"resample": self.resample.isChecked(), "log": self.log.say}
            try:
                rep = self.ns.export_nif(group, out, **kw)
            except self.ns.NifNoKeys as e:
                if not self.ask("No keys in this group", "%s\n\nWrite the file like that anyway?" % e):
                    self.log.say("Nothing was written.")
                    return None
                rep = self.ns.export_nif(group, out, allow_static=True, **kw)
            except self.ns.NifSourceChanged as e:
                choice = self.source_choice or self.ask_source(str(e), e.backup)
                if choice == "cancel" or not choice:
                    self.log.say("Nothing was written.")
                    return None
                if choice == "backup":
                    rep = self.ns.export_nif(group, out, changed_source="backup", **kw)
                elif choice == "disk":
                    rep = self.ns.export_nif(group, out, changed_source="disk", **kw)
                else:
                    rep = self.ns.export_nif(group, out, base=choice, **kw)
            if rep["warnings"]:
                self.tell("NIF animation: the file was written, with %d notes" % len(rep["warnings"]), rep["warnings"])
            self.refresh(select=group)
            return rep
        return self.guarded(go)

    def ask_source(self, text, backup):
        """The source file is not the recorded one: let the animator choose. Returns "backup", "disk", a path or "cancel"."""
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("The NIF's file changed")
        box.setText(text)
        b_backup = box.addButton("Build on the backup %s" % os.path.basename(backup), QtWidgets.QMessageBox.AcceptRole) if backup else None
        b_disk = box.addButton("Take the file on disk as the source", QtWidgets.QMessageBox.AcceptRole)
        b_other = box.addButton("Choose a base file...", QtWidgets.QMessageBox.ActionRole)
        box.addButton("Cancel", QtWidgets.QMessageBox.RejectRole)
        box.exec()
        hit = box.clickedButton()
        if b_backup is not None and hit is b_backup:
            return "backup"
        if hit is b_disk:
            return "disk"
        if hit is b_other:
            return common.choose_file(self, "The NIF to build on", "nif_animation", "NIF (*.nif)", "") or "cancel"
        return "cancel"

    def rebind(self, path=None):
        def go():
            src = self.path.path()
            if not os.path.isfile(src):
                raise RuntimeError("Choose the skinned NIF at the top first.")
            old, new = self.bone_from.currentData(), self.bone_to.currentData()
            if not old:
                raise RuntimeError("This NIF is not skinned to any bone.")
            if old == new:
                raise RuntimeError("It already rides %s." % new)
            out = path
            if not out:
                stem, ext = os.path.splitext(src)
                out, _f = QtWidgets.QFileDialog.getSaveFileName(self, "Write the copy", "%s_%s%s" % (stem, new, ext or ".nif"), "NIF (*.nif)")
            if not out:
                return None
            doc = self.na.NifDoc.load(src)
            n = doc.rebind_bones({old: new})
            if os.path.isfile(out):
                import shutil
                kept = self.ns.backup_path(out)
                shutil.copy2(out, kept)
                self.log.say("The file that was there is kept as %s." % kept)
            doc.save(out)
            self.log.say("Wrote %s: %d skinned meshes now ride %s instead of %s." % (out, n, new, old))
            return out
        return self.guarded(go)


def create_widget(parent):
    return NifAnimationPanel(parent)
