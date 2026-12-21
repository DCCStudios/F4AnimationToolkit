"""Weapon builder: make a user weapon for the Weapon browser from a folder of modded weapon NIFs.

Pick the folder (and the mod's plugin if you have it), press Analyse, check what the builder
found, correct it, preview it on the rig, and add it to your library. The analysis is in
maya_fo4.weapon_builder, the library in maya_fo4.weapon_library.
"""
import os
import tempfile

import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtGui, QtWidgets

TOOL = {
    "name": "Weapon builder",
    "category": "Rig",
    "tooltip": "Turn a folder of modded weapon NIFs (and optionally the mod's plugin) into a weapon in your library: "
               "it finds the receiver and parts, proposes a default setup, and lets you check and fix it first.",
    "order": 22,
}

LAST_FOLDER = "fo4WeaponBuilderLastFolder"
NONE = "(none)"
ROLE_LABELS = {"receiver": "Receivers", "part": "Parts", "first_person": "First person models", "ammo": "Ammo, casings, projectiles",
               "world": "World models", "dummy": "Files without shapes", "unknown": "Not classified"}


def _short(path):
    return os.path.splitext(os.path.basename(path or ""))[0]


class BuilderPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(BuilderPanel, self).__init__(parent)
        self.wb = common.maya_fo4("weapon_builder")
        self.wl = common.maya_fo4("weapon_library")
        self.wa = common.maya_fo4("weapon_assembly")
        self.up = common.maya_fo4("user_paths")
        self.result = None
        self.proposals = []
        self.current = None
        self.part_boxes = {}
        self.confirm = True              # ask before adding to the library
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(common.note("Point the builder at a mod's weapon folder (Meshes\\Weapons\\<Name>). It reads the connect points and "
                                  "weapon bones in the NIFs to find the receiver and the parts, and proposes a setup. With the mod's "
                                  "plugin it uses the game data instead of guessing. Check the result, then add it to your library."))

        # ---- source
        frame, box = common.section("Source")
        self.folder = common.PathEdit("folder", (), "Folder with the weapon NIFs, searched with its subfolders")
        self.folder.path_set.connect(lambda p: self.set_folder(p) if p else None)
        self.run_top = common.button("Analyse the folder", self.analyse, "Scan the folder and propose one weapon per receiver", "primary")
        self.folder_row = common.row(QtWidgets.QLabel("NIF folder"), self.folder, common.button("Choose NIF folder...", self.browse_folder, "Pick the folder of NIFs"),
                                     self.run_top, stretch=False)
        box.addWidget(self.folder_row)
        self.mod_root = common.PathEdit("folder", (), "Mod folder (the one holding Meshes): found from the NIF folder when left empty")
        self.mod_root.setToolTip("Materials and textures are looked up here first (loose files and the mod's .ba2 archives), then in the game.")
        box.addWidget(common.row(QtWidgets.QLabel("Mod folder"), self.mod_root,
                                 common.button("Choose mod folder...", self.browse_mod_root, "Pick the mod folder: the one that holds Meshes"),
                                 stretch=False))
        box.addWidget(QtWidgets.QLabel("Plugins of the mod (optional)"))
        self.plugin_receivers_only = QtWidgets.QCheckBox("Leave out receiver files the plugin does not name")
        self.plugin_receivers_only.setToolTip("With a plugin: receiver-like NIFs of the folder that no weapon or receiver mod of the plugin "
                                              "uses (backups, test files) stay out of the weapon. Unticked, they become choices of its "
                                              "Receiver slot. Analyse again after changing it.")
        self.plugin_receivers_only.setChecked(True)
        self.plugins = QtWidgets.QListWidget()
        common.sized(self.plugins, "setMaximumHeight", 60)
        self.plugins.setToolTip("Plugins (.esp, .esm, .esl) whose weapon records describe these files. Optional.")
        box.addWidget(self.plugins)
        box.addWidget(common.row(common.button("Add a plugin...", self.browse_plugin, "Add the mod's plugin so the builder reads its weapon records"),
                                 common.button("Remove the selected plugin", self.remove_plugin, "Remove the selected plugin from the list")))
        self.batch = QtWidgets.QComboBox()
        self.batch.setToolTip("The weapons found. Each is reviewed and added on its own.")
        self.batch.currentIndexChanged.connect(lambda i: self.show_proposal(i))
        self.min_conf = QtWidgets.QDoubleSpinBox()
        self.min_conf.setRange(0.0, 1.0)
        self.min_conf.setSingleStep(0.05)
        self.min_conf.setValue(0.9)
        self.min_conf.setToolTip("Accept all adds every proposal with at least this confidence, without asking one by one")
        box.addWidget(common.row(QtWidgets.QLabel("Weapon"), self.batch, common.button("Previous weapon", lambda: self.step(-1), "Show the previous weapon found"),
                                 common.button("Next weapon", lambda: self.step(1), "Show the next weapon found"), stretch=False))
        box.addWidget(common.row(common.button("Accept all with confidence at least", self.accept_high,
                                               "Add every proposal at or above this confidence to the library"), self.min_conf))
        self.summary = common.note("Nothing analysed yet.")
        box.addWidget(self.summary)
        lay.addWidget(frame)

        # ---- files
        frame, box = common.section("Files by role")
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["File", "Confidence", "Why"])
        common.sized(self.tree, "setColumnWidth", 0, 230)
        common.sized(self.tree, "setColumnWidth", 1, 80)
        common.sized(self.tree, "setMinimumHeight", 200)
        box.addWidget(self.tree)
        self.role = common.combo([(ROLE_LABELS[r], r) for r in self.wb.ROLES], "The role to give the selected file")
        box.addWidget(common.row(QtWidgets.QLabel("Role"), self.role,
                                 common.button("Set role", self.set_role, "Give the selected file this role"),
                                 common.button("Use as receiver", self.use_receiver, "Make the selected file this weapon's receiver"),
                                 common.button("Exclude or include", self.toggle_exclude, "Leave the selected file out of this weapon, or bring it back")))
        lay.addWidget(frame)

        # ---- weapon
        frame, box = common.section("Weapon")
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText("Display name")
        self.name.editingFinished.connect(self._name_changed)
        self.category = common.combo([(c.capitalize(), c) for c in self.wb.CATEGORIES], "The category the browser files it under")
        self.category.currentIndexChanged.connect(self._category_changed)
        box.addWidget(common.row(QtWidgets.QLabel("Name"), self.name, QtWidgets.QLabel("Category"), self.category, stretch=False))
        self.receiver_label = common.note("")
        box.addWidget(self.receiver_label)
        # Where the weapon's control sphere sits: at the middle of the weapon, moved by this much.
        self.control_offset = []
        offset_row = [QtWidgets.QLabel("Weapon offset control: pivot")]
        for label, tip in (("right", "Moves the weapon control sphere to the weapon's right (minus: left)"),
                           ("forward", "Moves it towards the muzzle (minus: towards the stock)"),
                           ("up", "Moves it up (minus: down)")):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(-300.0, 300.0)
            spin.setSingleStep(0.5)
            spin.setDecimals(2)
            spin.setToolTip(tip + ". The sphere starts at the middle of the weapon. Used by the next preview or import.")
            spin.valueChanged.connect(self._control_offset_changed)
            self.control_offset.append(spin)
            offset_row += [QtWidgets.QLabel(label), spin]
        self.control_scale = QtWidgets.QDoubleSpinBox()
        self.control_scale.setRange(0.1, 10.0)
        self.control_scale.setSingleStep(0.1)
        self.control_scale.setDecimals(2)
        self.control_scale.setValue(1.0)
        self.control_scale.setToolTip("Size of the weapon offset control's sphere: 1 is the size worked out from the weapon, 2 twice that. "
                                      "Used by the next preview or import.")
        self.control_scale.valueChanged.connect(self._control_offset_changed)
        offset_row += [QtWidgets.QLabel("size"), self.control_scale]
        box.addWidget(common.row(*offset_row, stretch=False))
        self.first_person = QtWidgets.QComboBox()
        self.first_person.setToolTip("The receiver's first person model. The same mesh is used when the mod has none.")
        self.first_person.currentIndexChanged.connect(self._first_person_changed)
        box.addWidget(common.row(QtWidgets.QLabel("First person receiver"), self.first_person, stretch=False))
        self.parts_widget = QtWidgets.QWidget()
        self.parts_form = QtWidgets.QFormLayout(self.parts_widget)
        self.parts_form.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.parts_widget)
        self.hand_part = QtWidgets.QComboBox()
        self.hand_part.setToolTip("Any file of the folder")
        self.hand_socket = QtWidgets.QComboBox()
        self.hand_socket.setEditable(True)
        self.hand_socket.setToolTip("A socket name without its two-character prefix (Barrel, Mag, ...)")
        box.addWidget(common.row(QtWidgets.QLabel("Put"), self.hand_part, QtWidgets.QLabel("on"), self.hand_socket,
                                 common.button("Put it on the socket", self.assign_by_hand, "Put this file on this socket in the default setup"), stretch=False))
        self.warn = common.note("")
        box.addWidget(self.warn)
        lay.addWidget(frame)

        # ---- preview and pose
        frame, box = common.section("Preview and seated pose")
        self.preview_on = common.combo([("The rig under Working on", "rig"), ("A bare weapon root at the origin", "bare")],
                                       "Where Preview shows the weapon")
        self.preview_view = common.combo([("Third person", "3rd"), ("First person", "1st")], "Which model Preview shows")
        box.addWidget(common.row(QtWidgets.QLabel("Preview on"), self.preview_on, self.preview_view,
                                 common.button("Preview the weapon", self.preview, "Assemble the default setup and show it"),
                                 common.button("Remove preview", self.remove_preview, "Take the preview out of the scene")))
        self.live = QtWidgets.QCheckBox("Update the preview when a part changes")
        self.live.setChecked(True)
        box.addWidget(self.live)
        self.pose_nif = QtWidgets.QRadioButton("Seated pose from the NIF node layout (right about nine times in ten)")
        self.pose_clip = QtWidgets.QRadioButton("Seated pose from one of the mod's clips")
        self.pose_nif.setChecked(True)
        box.addWidget(self.pose_nif)
        box.addWidget(self.pose_clip)
        self.clip = QtWidgets.QLineEdit()
        self.clip.setPlaceholderText("An idle or reload .hkx of this weapon")
        self.frame = QtWidgets.QSpinBox()
        self.frame.setRange(0, 100000)
        self.frame.setToolTip("Frame of the clip, counted from 0")
        box.addWidget(common.row(self.clip, common.button("Choose clip...", self.browse_clip, "Pick a clip of the weapon"), QtWidgets.QLabel("Frame"),
                                 self.frame, stretch=False))
        self.store_grip = QtWidgets.QCheckBox("Also store Weapon_R's grip from the clip")
        self.store_grip.setToolTip("The browser's 'Also set Weapon_R to this weapon's grip' then uses it")
        box.addWidget(self.store_grip)
        self.run_button = common.button("Add to library", self.save, "Add this weapon to your library (asks first)", "primary")
        self.run_row = common.flow(self.run_button,
                                  common.button("Save changes to the library weapon", lambda: self.save(update=True),
                                                "Write the changes into the library weapon being edited"))
        lay.addWidget(frame)

        # ---- library
        frame, box = common.section("Your library")
        self.data_label = common.note("")
        box.addWidget(common.row(self.data_label, common.button("Change the data folder...", self.change_data_folder,
                                                                "Pick where your weapons and the texture cache are kept"),
                                 common.button("Locations...", self.edit_locations,
                                               "Where the game's Data folder, extracted meshes and textures and more archives are"),
                                 stretch=False))
        self.library = QtWidgets.QListWidget()
        common.sized(self.library, "setMaximumHeight", 120)
        box.addWidget(self.library)
        box.addWidget(common.row(common.button("Edit in the builder", lambda: self.edit_entry(self._picked_entry()), "Reopen the selected weapon in the builder"),
                                 common.button("Duplicate", self.duplicate, "Copy the selected weapon under a new name"),
                                 common.button("Remove from the library", self.remove_entry, "Delete the selected weapon from your library"),
                                 common.button("Rescan its folder", self.rescan, "Read the weapon's folder again and update it where its files changed")))
        box.addWidget(common.row(common.button("Export as .f4weapon...", self.export_entry, "Save the weapon picked in the list, or the library weapon "
                                                                "open in the builder, as one .f4weapon file to share"),
                                 common.button("Import a .f4weapon...", self.import_entry, "Add a weapon from a .f4weapon file")))
        lay.addWidget(frame)
        self.log = common.LogBox("FO4 Weapon builder", 80)
        lay.addWidget(self.log)
        # The run buttons and, under them at full width, the bar that shows what a build or scan is doing.
        self.job = common.JobBar()
        self.run_holder = QtWidgets.QWidget()
        _hold = QtWidgets.QVBoxLayout(self.run_holder)
        common.margins(_hold, 0, spacing=4)
        _hold.addWidget(self.run_row)
        _hold.addWidget(self.job)
        lay.addWidget(self.run_holder)
        self.first_control = self.folder
        common.pin(self, top=[self.folder_row], bottom=[self.run_holder])
        self.refresh()

    def edit_locations(self):
        if self.up.show_locations_dialog(self, ["game_data_folder", "mesh_folders", "texture_folders", "archives", "mod_folders"]):
            common.maya_fo4("weapon_assembly").library(refresh=True)
            self.refresh()

    # ------------------------------------------------------------------ library list
    def refresh(self):
        text = "Library, texture cache and settings (locations): %s" % self.up.data_folder()
        missing = self.up.missing_message(["game_data_folder", "mesh_folders"], "parts and textures from the base game cannot load "
                                          "(a mod's own files still do)")
        self.data_label.setText(text + ("\n" + missing if missing else ""))
        keep = self._picked_entry()
        self.library.clear()
        try:
            entries = self.wl.entries()
        except Exception as e:
            self.library.addItem("The library cannot be read: %s" % e)
            return
        for e in entries:
            item = QtWidgets.QListWidgetItem("%s  (%s, %s)" % (e["name"], e["category"], e.get("modified", "")[:10]))
            item.setData(QtCore.Qt.UserRole, e["id"])
            thumb = self.wa.thumbnail_path(e)
            if thumb and os.path.isfile(thumb):
                item.setIcon(QtGui.QIcon(thumb))
            item.setToolTip(e.get("source_folder", ""))
            self.library.addItem(item)
            if e["id"] == keep:
                self.library.setCurrentItem(item)

    def _picked_entry(self):
        item = self.library.currentItem() if hasattr(self, "library") else None
        return item.data(QtCore.Qt.UserRole) if item is not None else None

    def _target_entry(self):
        """The weapon picked in "Your library", else the library weapon open in the builder (Edit in the builder)."""
        return self._picked_entry() or ((self.current or {}).get("entry_id") if getattr(self, "current", None) else None)

    def _no_target(self):
        """Why there is no weapon to act on, for the log."""
        if getattr(self, "current", None) and not self.current.get("entry_id"):
            return ("The weapon in the builder is not in your library yet. Press \"Add to library\" first, or pick a "
                    "weapon in the \"Your library\" list above these buttons.")
        return "Pick a weapon in the \"Your library\" list above these buttons first."

    # ------------------------------------------------------------------ source
    def browse_folder(self):
        start = cmds.optionVar(q=LAST_FOLDER) if cmds.optionVar(exists=LAST_FOLDER) else ""
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with the weapon NIFs", start)
        if folder:
            cmds.optionVar(stringValue=(LAST_FOLDER, folder))
            self.set_folder(folder)

    def set_folder(self, folder, mod_root=None):
        self.folder.setText(folder)
        root = mod_root or self.wb.mod_root_of(folder) or ""
        self.mod_root.setText(root)
        if root and not self.plugins.count():
            for f in sorted(os.listdir(root)):
                if f.lower().endswith((".esp", ".esm", ".esl")):
                    self.add_plugin(os.path.join(root, f))

    def browse_mod_root(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Mod folder (the one holding Meshes)", self.folder.text())
        if folder:
            self.mod_root.setText(folder)

    def browse_plugin(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Plugins", self.mod_root.text() or self.folder.text(),
                                                          "Plugins (*.esp *.esm *.esl)")
        for p in paths:
            self.add_plugin(p)

    def add_plugin(self, path):
        if path and path not in self.plugin_paths():
            self.plugins.addItem(path)

    def remove_plugin(self):
        for item in self.plugins.selectedItems():
            self.plugins.takeItem(self.plugins.row(item))

    def clear_plugins(self):
        self.plugins.clear()

    def plugin_paths(self):
        return [self.plugins.item(i).text() for i in range(self.plugins.count())]

    def analyse(self):
        def go():
            folder = self.folder.text().strip()
            if not os.path.isdir(folder):
                self.log.say("Pick a folder of NIFs first.")
                return None
            with self.job.running("Analysing the folder"):
                self.result = self.wb.analyse(folder, plugins=self.plugin_paths(), mod_root=self.mod_root.text().strip() or None,
                                              log=self.log.say, plugin_receivers_only=self.plugin_receivers_only.isChecked())
            self.proposals = self.result["proposals"]
            if self.result.get("mod_root") and os.path.normcase(os.path.normpath(self.mod_root.text().strip() or ".")) != os.path.normcase(self.result["mod_root"]):
                self.mod_root.setText(self.result["mod_root"])       # the folder that holds Meshes, as the builder used it
            roles = {}
            for f in self.result["files"]:
                roles[f["role"]] = roles.get(f["role"], 0) + 1
            pr = self.result.get("plugin_report")
            text = "%d NIF files: %s. %d %s proposed in %.1f s." % (
                len(self.result["files"]), ", ".join("%d %s" % (n, r.replace("_", " ")) for r, n in sorted(roles.items())), len(self.proposals),
                "weapon" if len(self.proposals) == 1 else "weapons", self.result["seconds"])
            if pr:
                text += " Plugins: %d weapon records, %d use files of this folder." % (pr["weapons_in_plugins"], pr["weapons_matching_folder"])
                if pr["missing_masters"]:
                    text += " Masters not found: %s." % ", ".join(pr["missing_masters"])
            self.summary.setText(text)
            self._fill_batch()
            self.show_proposal(0)
            return self.result
        return common.guarded(self.log, go)

    def _fill_batch(self):
        self.batch.blockSignals(True)
        self.batch.clear()
        for i, p in enumerate(self.proposals):
            self.batch.addItem("%d of %d: %s (%s, confidence %.2f)" % (i + 1, len(self.proposals), p["name"],
                                                                       "plugin" if p["source"] == "plugin" else "guess", p["confidence"]), i)
        self.batch.blockSignals(False)

    def step(self, d):
        if self.proposals:
            self.batch.setCurrentIndex(max(0, min(len(self.proposals) - 1, self.batch.currentIndex() + d)))

    def show_proposal(self, index):
        if not self.proposals or index is None or index < 0 or index >= len(self.proposals):
            self.current = None
            self.tree.clear()
            return
        self.current = self.proposals[index]
        if self.batch.currentIndex() != index:
            self.batch.blockSignals(True)
            self.batch.setCurrentIndex(index)
            self.batch.blockSignals(False)
        self.fill()

    # ------------------------------------------------------------------ review
    def fill(self):
        p = self.current
        if p is None:
            return
        self.tree.clear()
        by_role = {}
        for f in p["files"]:
            by_role.setdefault(f["role"], []).append(f)
        for role in self.wb.ROLES:
            files = by_role.get(role)
            if not files:
                continue
            top = QtWidgets.QTreeWidgetItem(["%s (%d)" % (ROLE_LABELS[role], len(files)), "", ""])
            self.tree.addTopLevelItem(top)
            for f in sorted(files, key=lambda x: x["name"].lower()):
                label = f["name"] + ("  [excluded]" if f.get("excluded") else "") + ("  [receiver]" if f["key"] == p["receiver"] else "")
                item = QtWidgets.QTreeWidgetItem([label, "%d%%" % round(100 * f["confidence"]), f["reason"]])
                item.setData(0, QtCore.Qt.UserRole, f["key"])
                item.setToolTip(0, f["path"])
                item.setToolTip(2, f["reason"])
                top.addChild(item)
            top.setExpanded(role in ("receiver", "part") and len(files) < 40 or role in ("receiver", "first_person"))
        self.name.setText(p["name"])
        self.control_scale.blockSignals(True)
        self.control_scale.setValue(float(p.get("control_scale") or 1.0))
        self.control_scale.blockSignals(False)
        for spin, value in zip(self.control_offset, list(p.get("control_offset") or (0.0, 0.0, 0.0)) + [0.0, 0.0, 0.0]):
            spin.blockSignals(True)
            spin.setValue(float(value))
            spin.blockSignals(False)
        idx = self.category.findData(p["category"])
        self.category.blockSignals(True)
        self.category.setCurrentIndex(idx if idx >= 0 else 0)
        self.category.blockSignals(False)
        src = "the plugin (%s, %s template)" % (p["plugin_weapon"]["edid"], p["plugin_weapon"].get("template") or "default") \
            if p.get("plugin_weapon") else "the builder's guess"
        self.receiver_label.setText("Receiver: %s. Setup from %s. Category: %s. Confidence %.2f."
                                    % (_short(p["receiver"]), src, p.get("category_reason", ""), p["confidence"]))
        self.first_person.blockSignals(True)
        self.first_person.clear()
        self.first_person.addItem("(the same mesh)", "")
        for f in p["files"]:
            if f["role"] == "first_person":
                self.first_person.addItem(f["name"], f["key"])
        if p.get("receiver_1st") and self.first_person.findData(p["receiver_1st"]) < 0:
            self.first_person.addItem(_short(p["receiver_1st"]), p["receiver_1st"])
        self.first_person.setCurrentIndex(max(0, self.first_person.findData(p.get("receiver_1st") or "")))
        self.first_person.blockSignals(False)
        self.build_parts()
        self.hand_part.clear()
        for f in sorted(p["files"], key=lambda x: x["name"].lower()):
            if not f.get("excluded") and f["key"] != p["receiver"]:
                self.hand_part.addItem(f["name"], f["key"])
        self.hand_socket.clear()
        for s in sorted(set([s["name"] for s in p["sockets"]] + list(p.get("available_sockets") or []))):
            self.hand_socket.addItem(s)
        pose = p.get("pose") or {}
        self.pose_clip.setChecked(pose.get("source") == "clip")
        self.pose_nif.setChecked(pose.get("source") != "clip")
        self.clip.setText(pose.get("clip") or "")
        self.frame.setValue(int(pose.get("frame") or 0))
        self.store_grip.setChecked(bool(pose.get("store_grip")))
        self.show_warnings()

    def show_warnings(self):
        p = self.current
        lines = ["%s: %s" % ("Problem" if w["level"] == "problem" else "Note", w["text"]) for w in p["warnings"][:12]]
        if len(p["warnings"]) > 12:
            lines.append("... and %d more." % (len(p["warnings"]) - 12))
        self.warn.setText("\n".join(lines) if lines else "No problems found.")

    def build_parts(self):
        while self.parts_form.rowCount():
            self.parts_form.removeRow(0)
        self.part_boxes = {}
        p = self.current
        if not p["sockets"]:
            self.parts_form.addRow(common.note("No part fits this receiver."))
        for s in p["sockets"]:
            box = QtWidgets.QComboBox()
            box.addItem(NONE, "")
            for c in s["candidates"]:
                nm = (s.get("names") or {}).get(c)
                box.addItem("%s (%s)" % (nm, _short(c)) if nm else _short(c), c)
            want = p["default_parts"].get(s["name"]) or ""
            i = box.findData(want)
            box.setCurrentIndex(i if i >= 0 else 0)
            box.setToolTip("Parts that plug into the %s socket. %d found." % (s["name"], len(s["candidates"])))
            common.fit_combo(box)
            box.currentIndexChanged.connect(lambda _i, n=s["name"], b=box: self._part_changed(n, b))
            self.part_boxes[s["name"]] = box
            self.parts_form.addRow(s["name"] + (" *" if s.get("required") else ""), box)

    def _part_changed(self, socket, box):
        self.set_part(socket, box.currentData() or "")

    def set_part(self, socket, key):
        """Choose a part for a socket ("" leaves it empty), from code or a drop-down."""
        if self.current is None:
            return
        self.wb.assign(self.current, socket, key)
        self.show_warnings()
        if self.live.isChecked() and self._preview_shown():
            QtCore.QTimer.singleShot(0, self.preview)

    def _selected_file(self):
        item = self.tree.currentItem()
        return item.data(0, QtCore.Qt.UserRole) if item is not None else None

    def select_file(self, key):
        """Select a file row by its key (from code)."""
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                if top.child(j).data(0, QtCore.Qt.UserRole) == key:
                    self.tree.setCurrentItem(top.child(j))
                    return True
        return False

    def set_role(self, key=None, role=None):
        key = key or self._selected_file()
        if not key or self.current is None:
            self.log.say("Pick a file in the list first.")
            return
        self.wb.set_role(self.current, key, role or self.role.currentData())
        self.fill()

    def use_receiver(self, key=None):
        key = key or self._selected_file()
        if not key or self.current is None:
            self.log.say("Pick a file in the list first.")
            return
        self.wb.set_receiver(self.current, key)
        self.fill()
        self.log.say("Receiver is now %s." % _short(key))

    def toggle_exclude(self, key=None):
        key = key or self._selected_file()
        if not key or self.current is None:
            self.log.say("Pick a file in the list first.")
            return
        f = next(x for x in self.current["files"] if x["key"] == key)
        self.wb.exclude(self.current, key, not f.get("excluded"))
        self.fill()

    def assign_by_hand(self):
        if self.current is None:
            return
        key, socket = self.hand_part.currentData(), self.hand_socket.currentText().strip()
        if not key or not socket:
            self.log.say("Pick a file and type a socket name.")
            return
        self.wb.assign(self.current, socket, key)
        self.fill()
        self.log.say("%s goes on %s." % (_short(key), socket))

    def _name_changed(self):
        if self.current is not None and self.name.text().strip():
            self.current["name"] = self.name.text().strip()

    def _control_offset_changed(self, *_):
        if self.current is not None:
            self.current["control_offset"] = [s.value() for s in self.control_offset]
            self.current["control_scale"] = self.control_scale.value()
            # Only the controller's pivot and sphere change: set them on the preview in place. Rebuilding the weapon
            # for this took as long as importing it.
            wc = common.maya_fo4("weapon_control")
            for g in cmds.ls("fo4Weapon*", type="transform", long=True) or []:
                if cmds.attributeQuery("fo4BuilderPreview", node=g, exists=True):
                    try:
                        wc.retune_weapon_control(g, self.current["control_offset"], self.current["control_scale"])
                    except Exception as e:
                        self.log.say("The weapon offset control was not updated: %s" % e)

    def _category_changed(self):
        if self.current is not None:
            self.current["category"] = self.category.currentData()

    def _first_person_changed(self):
        if self.current is not None:
            self.current["receiver_1st"] = self.first_person.currentData() or None

    # ------------------------------------------------------------------ preview and pose
    def _rig(self):
        """The rig under Working on, or None when the scene has no rig (the preview then stands at the origin). With
        several rigs and none chosen it refuses (RuntimeError with the reason), never picking one by itself."""
        if not common.maya_fo4("rig_utils").rigs():
            return None
        return common.require_rig()

    def _preview_shown(self):
        return any(cmds.attributeQuery("fo4BuilderPreview", node=g, exists=True) for g in cmds.ls("fo4Weapon*", type="transform") or [])

    def preview(self):
        def go():
            if self.current is None:
                self.log.say("Analyse a folder first.")
                return None
            ns = self._rig() if self.preview_on.currentData() == "rig" else None
            with self.job.running("Building the preview"):
                grp = self.wb.preview(self.current, namespace=ns, view=self.preview_view.currentData(), log=self.log.say)
            self.log.say("Preview of %s %s." % (self.current["name"], "on the rig" if ns is not None else "at the origin"))
            return grp
        return common.guarded(self.log, go)

    def remove_preview(self):
        return common.guarded(self.log, lambda: self.log.say("Removed %d previews." % self.wb.remove_preview()))

    def browse_clip(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Clip of the weapon", self.mod_root.text(), "Havok animation (*.hkx)")
        if path:
            self.clip.setText(path)
            self.pose_clip.setChecked(True)

    def set_pose_source(self, source, clip="", frame=0, store_grip=False):
        """From code: "nif", or "clip" with a clip path and frame."""
        self.pose_clip.setChecked(source == "clip")
        self.pose_nif.setChecked(source != "clip")
        self.clip.setText(clip or "")
        self.frame.setValue(int(frame))
        self.store_grip.setChecked(bool(store_grip))

    def _apply_pose(self):
        p = self.current
        if self.pose_clip.isChecked():
            path = self.clip.text().strip()
            if not os.path.isfile(path):
                raise RuntimeError("The clip for the seated pose is not found: %s" % path)
            presets = self.wb.clip_presets(path, self.frame.value(), self.store_grip.isChecked())
            p["pose"] = {"source": "clip", "clip": path, "frame": self.frame.value(), "store_grip": self.store_grip.isChecked(),
                         "presets": presets}
        else:
            p["pose"] = {"source": "nif", "clip": "", "frame": 0, "store_grip": False}

    # ------------------------------------------------------------------ saving
    def save(self, update=False, proposal=None, ask=None):
        def go():
            p = proposal or self.current
            if p is None:
                self.log.say("Analyse a folder first.")
                return None
            if proposal is None:
                self._name_changed()
                self._apply_pose()
            if update and not p.get("entry_id"):
                self.log.say("This weapon is not in the library yet. Use Add to library.")
                return None
            if (self.confirm if ask is None else ask) and not update:
                answer = QtWidgets.QMessageBox.question(self, "Add to library", "Add %s to your weapon library?\n%s"
                                                        % (p["name"], self.up.weapon_library_folder()))
                if answer != QtWidgets.QMessageBox.Yes:
                    self.log.say("Not added.")
                    return None
            with self.job.running("Building the weapon for the library"):
                entry = self.wb.build_entry(p, entry_id=p.get("entry_id") if update else None)
                if not update:
                    entry["id"] = self.wl.unique_id(entry["name"])
                self.job.report("Rendering its picture")
                saved = self.wl.save(entry, thumbnail=self.picture(entry))
            p["entry_id"] = saved["id"]
            self.log.say("%s %s in your library (%s)." % ("Updated" if update else "Added", saved["name"], saved["id"]))
            self.refresh()
            self._refresh_browser()
            return saved
        return common.guarded(self.log, go)

    def accept_high(self):
        done = []
        for p in self.proposals:
            if p["confidence"] >= self.min_conf.value() and not p.get("entry_id"):
                r = self.save(proposal=p, ask=False)
                if r:
                    done.append(r)
        self.log.say("Added %d of %d weapons with confidence at least %.2f." % (len(done), len(self.proposals), self.min_conf.value()))
        return done

    def _refresh_browser(self):
        try:
            from .. import window
            w = window.instance()
            panel = w.widgets.get("weapon_setup") if w else None
            if panel is not None:
                panel.fill_grid()
        except Exception:
            pass

    # ------------------------------------------------------------------ library actions
    def edit_entry(self, entry_id):
        def go():
            if not entry_id:
                self.log.say(self._no_target())
                return None
            entry = self.wl.get(entry_id)
            p, changes = self.wb.reopen(entry, log=self.log.say)
            self.proposals = [p]
            self.result = None
            self.folder.setText(entry.get("source_folder", ""))
            self.mod_root.setText((entry.get("mod_folders") or [""])[0])
            self.clear_plugins()
            for x in entry.get("plugins") or []:
                self.add_plugin(x)
            self._fill_batch()
            self.show_proposal(0)
            self.summary.setText("Editing %s. %s" % (entry["name"], ("Changes in the folder: " + "; ".join(changes[:6])) if changes else
                                                     "The folder has not changed."))
            return p
        return common.guarded(self.log, go)

    def picture(self, entry):
        """Render an entry's library picture (an isolated assembly, see weapon_builder.render_thumbnail).
        Returns the file, or None when it cannot be made."""
        try:
            return self.wb.render_thumbnail(entry, os.path.join(tempfile.gettempdir(), "fo4_weapon_thumb.png"))
        except Exception as e:
            self.log.say("No picture: %s" % e)
            return None

    def duplicate(self):
        def go():
            eid = self._target_entry()
            if not eid:
                self.log.say(self._no_target())
                return None
            e = self.wl.duplicate(eid)
            self.log.say("Copied to %s." % e["name"])
            self.refresh()
            self._refresh_browser()
            return e
        return common.guarded(self.log, go)

    def remove_entry(self, entry_id=None, ask=True):
        def go():
            eid = entry_id or self._picked_entry()
            if not eid:
                self.log.say(self._no_target())
                return None
            if ask and QtWidgets.QMessageBox.question(self, "Remove", "Delete %s from your library?" % eid) != QtWidgets.QMessageBox.Yes:
                return None
            ok = self.wl.remove(eid)
            self.log.say("Removed %s." % eid if ok else "Not in the library: %s" % eid)
            self.refresh()
            self._refresh_browser()
            return ok
        return common.guarded(self.log, go)

    def rescan(self, entry_id=None):
        def go():
            eid = entry_id or self._target_entry()
            if not eid:
                self.log.say(self._no_target())
                return None
            entry = self.wl.get(eid)
            p, changes = self.wb.reopen(entry, log=self.log.say)
            new = self.wb.build_entry(p, entry_id=eid)
            new["thumbnail"] = entry.get("thumbnail")
            saved = self.wl.save(new, thumbnail=self.picture(new))      # a new picture of the rescanned setup
            self.log.say("Rescanned %s: %s" % (saved["name"], "; ".join(changes) if changes else "no file changed."))
            self.refresh()
            return changes
        return common.guarded(self.log, go)

    def export_entry(self, path=None, entry_id=None):
        def go():
            eid = entry_id or self._target_entry()
            if not eid:
                self.log.say(self._no_target())
                return None
            target = path
            if not target:
                target, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export weapon", eid.split(":")[-1] + ".f4weapon", "F4 weapon (*.f4weapon)")
            if not target:
                return None
            self.wl.export_entry(eid, target)
            self.log.say("Exported %s to %s (as saved in your library: save changes first to include them)."
                         % (self.wl.get(eid)["name"], target))
            return target
        return common.guarded(self.log, go)

    def import_entry(self, path=None, mods_root=None):
        def go():
            src = path
            if not src:
                src, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import weapon", "", "F4 weapon (*.f4weapon)")
            if not src:
                return None
            # The sharer's paths: kept when they exist here, otherwise the user says where they are.
            shared = self.wl.read_file(src)
            folder_map, plugin_map = {}, {}
            start = ""
            for f in shared.get("mod_folders") or []:
                if os.path.isdir(f) or mods_root:
                    continue
                found = self.up.find_moved_folder(f)       # another drive, a Mod Organizer 2 mods folder, a known move
                if found:
                    folder_map[f] = found
                    start = os.path.dirname(found)
                    self.log.say("Mod folder %s is %s on this computer." % (f, found))
                    continue
                new = QtWidgets.QFileDialog.getExistingDirectory(
                    self, "%s: where is the mod folder \"%s\" on this computer?" % (shared.get("name", "Weapon"),
                                                                                    os.path.basename(os.path.normpath(f))), start)
                if new:
                    folder_map[f] = new
                    start = os.path.dirname(new)
            for p in shared.get("plugins") or []:
                if os.path.isfile(p) or os.path.isfile(self.wl.remap(p, folder_map)):
                    continue
                guess = os.path.dirname(self.wl.remap(p, folder_map))
                new, _ = QtWidgets.QFileDialog.getOpenFileName(
                    self, "%s: where is the plugin \"%s\" on this computer?" % (shared.get("name", "Weapon"), os.path.basename(p)),
                    guess if os.path.isdir(guess) else start, "Plugins (*.esp *.esm *.esl)")
                if new:
                    plugin_map[p] = new
            e = self.wl.import_file(src, mods_root=mods_root, folder_map=folder_map, plugin_map=plugin_map)
            if not e.get("thumbnail") and not e.get("missing_folders"):
                e = self.wl.save(e, thumbnail=self.picture(e))         # the file carried no picture: make one here
            gaps = []
            if e.get("missing_folders"):
                gaps.append("these mod folders are not on this computer: %s" % ", ".join(e["missing_folders"]))
            if e.get("missing_plugins"):
                gaps.append("these plugins were not found, so its plugin-based slots are missing: %s"
                            % ", ".join(e["missing_plugins"]))
            if gaps:
                self.log.say("Imported %s, but %s. Delete it and import it again to point at them." % (e["name"], "; ".join(gaps)))
            else:
                self.log.say("Imported %s." % e["name"])
            self.refresh()
            self._refresh_browser()
            return e
        return common.guarded(self.log, go)

    def change_data_folder(self, folder=None):
        folder = folder or QtWidgets.QFileDialog.getExistingDirectory(self, "Folder for your weapons and the texture cache", self.up.data_folder())
        if not folder:
            return None
        self.up.set_data_folder(folder)
        self.log.say("Library and texture cache now in %s. Weapons in the old folder stay there." % self.up.data_folder())
        self.refresh()
        self._refresh_browser()
        return folder


def create_widget(parent):
    return BuilderPanel(parent)
