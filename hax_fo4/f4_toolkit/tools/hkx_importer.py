"""HKX importer panel. The work is in maya_fo4.importer, which scripts can call directly."""
import os

import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtWidgets

TOOL = {
    "name": "HKX importer",
    "category": "Animation",
    "tooltip": "Import a Fallout 4 .hkx onto the rig controls in FK or IK, or onto the bare game skeleton.",
    "order": 10,
}

FK_IK = [("FK", "fk"), ("IK", "ik")]


class ImporterPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(ImporterPanel, self).__init__(parent)
        self.importer = common.maya_fo4("importer")
        self.backend = common.maya_fo4("hkx_backend")
        self.clip = None
        self.last_report = None
        self._applying_preset = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        # ---- the file: first, and pinned above the scroll area (common.pin)
        self.file_frame, box = common.section("HKX file to import")
        self.path = common.PathEdit("file", (".hkx",), "Drop an .hkx file here, paste its path, or choose it")
        self.path.setToolTip("The Fallout 4 animation to import. Drop a file from Explorer, paste a path (quotes are fine) "
                             "or press Choose HKX file.")
        self.path.path_set.connect(lambda _p: self.describe())
        self.browse_button = common.button("Choose HKX file...", self.browse, "Pick the .hkx file to import")
        box.addWidget(common.row(self.path, self.browse_button, stretch=False))
        self.info = common.note("No file chosen.")
        self.info.setWordWrap(True)
        box.addWidget(self.info)
        lay.addWidget(self.file_frame)
        self.first_control = self.path

        # ---- everything below appears once a file (or a batch folder) is chosen
        self.empty_note = common.note("Choose an HKX file to see its import options.")
        lay.addWidget(self.empty_note)
        self.options_box = QtWidgets.QWidget()
        ob = QtWidgets.QVBoxLayout(self.options_box)
        ob.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.options_box)

        frame, box = common.section("Where it lands")
        self.target_form = form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.target = common.combo([("The rig's controls", "rig"), ("The game skeleton's joints (no rig)", "skeleton")],
                                   "The rig's controls: bakes the motion onto the controls of the rig under Working on at the top. "
                                   "The game skeleton's joints: keys the joints of a scene without a rig.")
        self.target.currentIndexChanged.connect(self._target_changed)
        form.addRow("Import onto", self.target)
        self.skeleton = common.combo([("Read from the file", "auto"), ("Third person", "3rd"), ("First person", "1st")],
                                     "Read from the file: the path (_1stperson) and the bones the clip animates tell first from third person. "
                                     "The import asks when they disagree.")
        form.addRow("First or third person", self.skeleton)
        self.start = QtWidgets.QDoubleSpinBox()
        self.start.setRange(-100000, 100000)
        self.start.setDecimals(0)
        self.start.setToolTip("The scene frame the clip's first frame lands on.")
        form.addRow("Start frame", common.row(self.start, common.button("Use the current frame", lambda: self.start.setValue(cmds.currentTime(q=True)),
                                                                        "Start the clip on the frame the time slider is on")))
        self.fps = common.combo([("Set the scene to the clip's rate", "set"),
                                 ("Resample the clip to a rate", "resample"),
                                 ("Keep the scene rate and the clip's timing", "keep_timing")],
                                "Set: the scene takes the clip's rate. When Maya has no such rate (28.8 fps) the clip is resampled to the scene rate.\n"
                                "Resample: the clip is resampled to the rate below, and the scene is set to it.\n"
                                "Keep timing: the scene rate stays, and each clip frame is keyed at its own time, between scene frames if needed.")
        self.fps.currentIndexChanged.connect(self._fps_changed)
        self.target_fps = common.combo([("Scene rate", None), ("30 fps", 30.0), ("60 fps", 60.0), ("120 fps", 120.0), ("24 fps", 24.0)],
                                       "The rate the clip is resampled to")
        form.addRow("Frame rate", self.fps)
        form.addRow("Resample to", self.target_fps)
        self.root_motion = common.combo([("Baked onto Root", "bake"), ("Kept as the file stores it", "in_place")],
                                        "The clip's travel. Baked onto Root: Root (RootMotion_M) moves through the scene as the character "
                                        "walks. Kept: Root stays as the file stores it, and the travel is kept on the Root joint for the exporter.")
        form.addRow("Root motion", self.root_motion)
        self.additive = common.combo([("Show on a base pose (rig and skeleton)", "base"),
                                      ("Key the stored differences (bare skeleton only)", "raw"),
                                      ("Automatic: base pose on a rig, stored differences on a bare skeleton", "auto")],
                                     "This clip is additive (blend hint 1 or 2): it stores differences, not a pose.\n"
                                     "Show on a base pose: the differences are composed onto the base below, the rig shows a pose, and the\n"
                                     "export removes the same base again, so an untouched clip comes back as it was.\n"
                                     "Key the stored differences: only the bare game skeleton can hold them; a rig import refuses.")
        self.additive.setCurrentIndex(self.additive.findData("auto"))
        self.additive.currentIndexChanged.connect(self._base_changed)
        form.addRow("Additive clip", self.additive)
        self.additive_base = common.combo([("The skeleton's reference pose", "reference"), ("A frame of a base clip", "clip")],
                                          "Vanilla additive clips are differences from the first frame of the matching normal clip.\n"
                                          "Pick that clip and frame to see the pose the game would show.")
        self.base_clip = common.PathEdit("file", (".hkx",), "The normal clip this additive clip was made from (.hkx)")
        self.base_frame = QtWidgets.QSpinBox()
        self.base_frame.setRange(0, 100000)
        self.base_frame.setToolTip("The frame of the base clip the differences are added to, counted from 0")
        self.base_row = common.row(self.base_clip, common.button("Choose base clip...", self.browse_base,
                                                                 "Pick the normal clip this additive clip was made from"),
                                   QtWidgets.QLabel("frame"), self.base_frame)
        self.additive_base.currentIndexChanged.connect(self._base_changed)
        form.addRow("Additive base", self.additive_base)
        form.addRow("Base clip", self.base_row)
        self.bookmarks = QtWidgets.QCheckBox("Make timeline bookmarks from the clip's events")
        self.bookmarks.setToolTip("Each event the game reads from the clip (an annotation) becomes a timeline bookmark the "
                                  "Annotation editor and the exporter use.")
        self.bookmarks.setChecked(True)
        self.replace_marks = QtWidgets.QCheckBox("Delete the bookmarks in the clip's frame range first")
        self.replace_marks.setToolTip("Removes the timeline bookmarks already inside the frames the clip lands on, so events of an "
                                      "older import do not pile up.")
        self.drop_empty = QtWidgets.QCheckBox("Leave out events with no text")
        self.drop_empty.setToolTip("Havok Content Tools sometimes writes events with no text. Kept (the default), they become bookmarks\n"
                                   "without a name and an export writes them back as they came. Left out, they are listed.")
        form.addRow("Events", self.bookmarks)
        self.exporter_clip = QtWidgets.QCheckBox("Add the clip to the Hax Game Exporter's list")
        self.exporter_clip.setToolTip("Adds a clip entry with the file's name and the imported frame range to the exporter, ticked for "
                                      "export. A clip of the same name gets the new range.")
        self.exporter_clip.setChecked(True)
        form.addRow("Exporter", self.exporter_clip)
        self.bake_weapon = QtWidgets.QCheckBox("Put the weapon's animation on the weapon controller")
        self.bake_weapon.setToolTip("With a weapon imported: the clip's weapon motion is keyed on the weapon controller (the green "
                                    "sphere, which turns about the middle of the weapon) and the rig's small weapon control holds the "
                                    "grip of the clip's first frame. The sphere starts at zero and its channels are the weapon's own "
                                    "axes: rotate X pitch, rotate Y roll about the barrel, rotate Z left and right. The weapon plays "
                                    "the same either way. Unticked, the keys stay on the rig's weapon control "
                                    "and the sphere is a layer on top.")
        self.bake_weapon.setChecked(True)
        form.addRow("Weapon", self.bake_weapon)
        self.zero_pose = QtWidgets.QCheckBox("Weapon controls and IK hands read zero on the first frame")
        self.zero_pose.setToolTip("The pose each weapon control, anim object control and IK hand has on the clip's first frame goes into\n"
                                  "the control's zero pose group, and the control is keyed from zero. Its rotate channels are then the\n"
                                  "object's own axes and stay away from gimbal lock (a weapon in the hand reads about 80 degrees on its\n"
                                  "middle rotate channel otherwise, where the other two fight each other). The game bones are the same\n"
                                  "either way. A control the clip turns so far from its first frame that more frames would sit near\n"
                                  "gimbal lock that way stays in its rest frame, and the log names it.\n"
                                  "Needs the human rig 2.2.8 or the power armor rig 2.2.6-pa; on an older rig the import\n"
                                  "says so and keys the controls as before. Unticked: the controls are keyed in their rest frames.")
        self.zero_pose.setChecked(False)
        form.addRow("Zero pose", self.zero_pose)
        form.addRow("", self.replace_marks)
        form.addRow("", self.drop_empty)
        ob.addWidget(frame)

        # ---- rig options
        self.rig_frame, box = common.section("How the clip lands on the rig")
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        items = [(spec["label"], key) for key, spec in sorted(self.importer.PRESETS.items())] + [("Custom (the settings below)", "custom")]
        self.preset = common.combo(items, "A preset sets the limbs and the twist below. Changing one of them makes it Custom.")
        self.preset.currentIndexChanged.connect(self._preset_changed)
        form.addRow("Preset", self.preset)
        self.preset_note = common.note("")
        box.addWidget(self.preset_note)
        box.addWidget(common.row(
            common.button("All limbs FK", lambda: self.set_limbs("fk", "fk"), "Import every limb onto its FK controls"),
            common.button("All limbs IK", lambda: self.set_limbs("ik", "ik"), "Import every limb onto its IK controls"),
            common.button("Arms FK, legs IK", lambda: self.set_limbs("fk", "ik"), "The usual setup for third person clips")))
        grid = QtWidgets.QGridLayout()
        box.addLayout(grid)
        self.limbs = {}
        for i, limb in enumerate(self.importer.LIMBS):
            self.limbs[limb] = common.combo(FK_IK, "The controls of this limb that receive the keys. Its FK/IK switch is set and keyed to match.")
            self.limbs[limb].currentIndexChanged.connect(self._custom)
            self.limbs[limb].currentIndexChanged.connect(lambda *_: self._hands_weapon_applicable())
            grid.addWidget(QtWidgets.QLabel(self.importer.LIMB_LABELS[limb]), i // 2, (i % 2) * 2)
            grid.addWidget(self.limbs[limb], i // 2, (i % 2) * 2 + 1)
        spine = QtWidgets.QLabel("Spine: always FK")
        spine.setToolTip(self.importer.SPINE_NOTE)
        grid.addWidget(spine, 2, 0, 1, 4)
        self.other_mode = QtWidgets.QCheckBox("Also key the controls of the other mode (FK and IK both)")
        self.other_mode.setToolTip("Also keys the controls of the mode each limb is not in, so you can switch a limb between FK and IK "
                                   "on any frame. Slower. When off, use Rig utilities to switch with a match.")
        box.addWidget(self.other_mode)
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.twist = common.combo([("From the clip", "bake"), ("The rig computes it (autotwist)", "zero_autotwist")],
                                  "From the clip: autotwist off, each ring's twistOffset keyed with the clip's twist. "
                                  "The rig computes it: autotwist on, rings at zero, the twist bones follow the rig's rule.")
        self.twist.currentIndexChanged.connect(self._custom)
        form.addRow("Arm twist", self.twist)
        self.weapon_space = common.combo([("Default spaces", "default"), ("Weapon in World", "World"), ("Weapon in COG", "COG"),
                                          ("Keep the scene's spaces", "keep")],
                                         "The space of the weapon controls during the bake, set and keyed on the start frame. Default: the weapon "
                                         "in the hand and the parts on the weapon, where the channels are the clip's own values. Weapon in World: "
                                         "for clips where the weapon is not carried. Weapon in COG: the weapon moves with the body.")
        self.weapon_space.currentIndexChanged.connect(lambda *_: self._hands_weapon_applicable())
        form.addRow("Weapon space", self.weapon_space)
        # Rig 2.2.2: the IK hands can follow the weapon control. Shown only when the rig has that space, an arm is in IK
        # and the clip moves the weapon.
        self.hands_weapon = common.combo(self.importer.HANDS_FOLLOW_WEAPON_LABELS,
                                         "Puts the IK hand controls in Weapon space, so moving the weapon control carries the hands. "
                                         "The weapon control then follows the body (COG), not a hand.")
        self.hands_weapon.currentIndexChanged.connect(lambda *_: self._hands_weapon_applicable())
        form.addRow("Hands in IK follow the weapon", self.hands_weapon)
        self.hands_weapon_form = form
        self.hands_note = common.note("")
        box.addWidget(self.hands_note)
        self.key_reduction = common.combo([("As the preset says", None), ("Off: a key on every frame", "off"),
                                           ("A key at each end on channels that hold one value (exact)", "static"),
                                           ("Also thin the FO4 extra controls (within 0.001 units, 0.01 degrees)", "extras")],
                                          "After the bake. Exact copy of the clip keeps a key at each end on channels that do not move; Animator friendly\n"
                                          "also thins the anim object, weapon part and camera controls and reports the largest change.")
        form.addRow("Fewer keys", self.key_reduction)
        self.restore_space = QtWidgets.QCheckBox("Return the weapon controls to their old spaces afterwards")
        self.restore_space.setToolTip("Re-spaces the baked keys to the space each weapon control was in before the import. World motion "
                                      "stays the same. The IK hands and feet keep the spaces the import gives them.")
        self.restore_space.toggled.connect(lambda *_: self._hands_weapon_applicable())
        form.addRow("", self.restore_space)
        self.rest_note = common.note("")
        box.addWidget(self.rest_note)
        box.addWidget(common.note("The import replaces the animation on every control it bakes."))
        ob.addWidget(self.rig_frame)

        # ---- skeleton options
        self.skel_frame, box = common.section("Game skeleton options")
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        keys = [("Key what the clip animates, set the rest once", "animated"), ("Key every frame", "always"), ("Do not touch", "never")]
        self.translation = common.combo(keys, "Joint positions (translation) the clip stores")
        self.scale = common.combo(keys, "Joint scale the clip stores")
        self.missing = common.combo([("Leave bones the clip does not animate", "leave"), ("Put them in the reference pose", "rest")],
                                    "Bones the clip has no track for")
        form.addRow("Translation", self.translation)
        form.addRow("Scale", self.scale)
        form.addRow("Other bones", self.missing)
        ob.addWidget(self.skel_frame)

        frame, box = common.section("Batch import a folder")
        self.folder = common.PathEdit("folder", (), "Drop a folder of .hkx files here, or choose it")
        self.folder.setToolTip("Every .hkx in this folder is imported end to end, with the options above.")
        self.folder.path_set.connect(lambda _p: self._show_options())
        box.addWidget(common.row(self.folder, common.button("Choose folder...", self.browse_folder, "Pick the folder of .hkx files"), stretch=False))
        self.gap = QtWidgets.QSpinBox()
        self.gap.setRange(0, 1000)
        self.gap.setValue(10)
        self.gap.setToolTip("Empty frames between two clips")
        self.batch_button = common.button("Import every file in the folder", self.run_batch,
                                          "Imports every .hkx of the folder end to end from the start frame, with the settings above, "
                                          "and adds one exporter clip per file. One undo step.")
        box.addWidget(common.row(QtWidgets.QLabel("Gap (frames)"), self.gap, self.batch_button))
        box.addWidget(common.note("Each clip becomes an entry in the Hax Game Exporter's clip list, named after its file. Close and reopen "
                                  "the exporter window afterwards: an open window keeps its own copy of the list."))
        lay.addWidget(frame)

        # ---- bone lengths: what the rig's game joints hold off the rest pose (maya_fo4.bone_offsets)
        frame, box = common.section("Bone lengths")
        self.lengths = common.maya_fo4("bone_offsets")
        self.lengths_note = common.note("")
        box.addWidget(self.lengths_note)
        self.lengths_read = common.button("Read from the rig", self.read_lengths,
                                          "Reads the Bone Offset of every game joint of the rig under Working on and lists the "
                                          "bones that are off the rig's rest length, at the current frame and over their keys. "
                                          "An offset that lost its connection to the joint (a deleted node, a swapped reference) "
                                          "is reconnected.")
        self.lengths_select = common.button("Select these joints", self.select_lengths,
                                            "Selects the game joints that carry a Bone Offset. The Channel Box then shows "
                                            "Bone Offset X, Y and Z, which you can edit and key like any channel.")
        self.lengths_reset = common.button("Reset to the rig's lengths", self.reset_lengths,
                                           "Sets every Bone Offset of the rig to zero and removes its keys, so the mesh and an "
                                           "export are back at the rig's rest lengths. One undo step.")
        box.addWidget(common.flow(self.lengths_read, self.lengths_select, self.lengths_reset))
        box.addWidget(common.note("Some clips hold a bone at another length than the rig's rest pose, and the game shows that. The "
                                  "import puts it on the game joint as Bone Offset: the mesh stands where the game puts it and an "
                                  "export writes the rest pose plus the offset. On rigs from 2.2.7 and 2.2.5-pa the controls follow it; on older "
                                  "rigs they keep the rig's own lengths."))
        lay.addWidget(frame)

        frame, box = common.section("Result of the last import")
        self.result = QtWidgets.QTreeWidget()
        self.result.setColumnCount(3)
        self.result.setHeaderLabels(["Item", "Difference", "Why"])
        self.result.setRootIsDecorated(True)
        common.sized(self.result, "setMinimumHeight", 170)
        self.result.header().setStretchLastSection(True)
        common.sized(self.result, "setColumnWidth", 0, 170)
        common.sized(self.result, "setColumnWidth", 1, 105)
        box.addWidget(self.result)
        box.addWidget(common.note("Differences are between the clip and the rig's game joints after the import: world error for hands, "
                                  "feet, head and weapon, local rotation and translation for every bone."))
        lay.addWidget(frame)
        self.log = common.LogBox("FO4 Import")
        lay.addWidget(self.log)

        # ---- the run row: pinned below the scroll area
        self.run_button = common.button("Import", self.run, "Import the clip with these options. One undo step removes it.", "primary")
        self.cancel_button = common.button("Cancel", self.cancel, "Stop the running import. What it did so far is undone.")
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("Idle")
        self._cancelled = False
        # The bar has a row of its own at full width: in the wrapping button row it got only its small default width,
        # which clipped the step text at a large text size.
        self.progress.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        common.sized(self.progress, "setMinimumHeight", 22)
        self.run_row = QtWidgets.QWidget()
        run_lay = QtWidgets.QVBoxLayout(self.run_row)
        common.margins(run_lay, 0, spacing=4)
        run_lay.addWidget(common.flow(self.run_button, self.cancel_button))
        run_lay.addWidget(self.progress)
        lay.addWidget(self.run_row)
        common.pin(self, top=[self.file_frame], bottom=[self.run_row])

        self.preset.setCurrentIndex(self.preset.findData("exact"))
        self._preset_changed()
        self._fps_changed()
        self._target_changed()
        self._idle()
        self._show_options()
        self.refresh_lengths()

    # ---- state
    def set_limbs(self, arms, legs):
        for limb, box in self.limbs.items():
            box.setCurrentIndex(box.findData(arms if limb.startswith("arm") else legs))

    def _preset_changed(self, *_):
        key = self.preset.currentData()
        spec = self.importer.PRESETS.get(key)
        if spec is None:
            self.preset_note.setText("Custom: the limbs and the twist are as set below.")
            return
        self._applying_preset = True
        try:
            o = spec["options"]
            mode = o.get("mode", "fk")
            self.set_limbs(mode, mode)
            self.twist.setCurrentIndex(self.twist.findData(o.get("twist", "bake")))
        finally:
            self._applying_preset = False
        self.preset_note.setText("What to expect: " + spec["expect"])

    def _custom(self, *_):
        if self._applying_preset:
            return
        key = self.preset.currentData()
        spec = self.importer.PRESETS.get(key)
        if spec is None:
            return
        o = spec["options"]
        same = all(box.currentData() == o.get("mode") for box in self.limbs.values()) and self.twist.currentData() == o.get("twist")
        if not same:
            self.preset.blockSignals(True)
            self.preset.setCurrentIndex(self.preset.findData("custom"))
            self.preset.blockSignals(False)
            self.preset_note.setText("Custom: the limbs and the twist are as set below.")

    def _fps_changed(self, *_):
        # Only in resample mode does a target rate mean anything: the row is hidden otherwise.
        common.depends(self.target_fps, self.fps.currentData() == "resample", "", hide=True, form=self.target_form)

    def _target_changed(self, *_):
        rig = self.target.currentData() == "rig"
        self.rig_frame.setVisible(rig)
        self.skel_frame.setVisible(not rig)
        self._base_changed()

    def _idle(self):
        """The run row when no import runs: Import needs a readable file; Cancel only works during an import."""
        common.depends(self.run_button, self.clip is not None, "Choose an HKX file first (at the top of this panel).")
        common.depends(self.cancel_button, False, "Only while an import runs: it stops the import and undoes it.")

    def _show_options(self):
        """The options appear once there is something to import: a readable file, or a batch folder."""
        have = self.clip is not None or os.path.isdir(self.folder.path())
        self.options_box.setVisible(have)
        self.empty_note.setVisible(not have)
        self._applicable()

    def _applicable(self):
        """Show only the options that apply to the chosen clip: additive options for additive clips, root motion for clips
        that have it, event options for clips with events. With no clip (a batch folder) every option shows."""
        c = self.clip
        form = self.target_form
        additive = c is None or c.get("blend_hint") in (1, 2)
        common.depends(self.additive, additive, "", hide=True, form=form)
        common.depends(self.additive_base, additive, "", hide=True, form=form)
        common.depends(self.root_motion, c is None or bool(c.get("root_motion")), "", hide=True, form=form)
        events = c is None or bool(c.get("annotations") or c.get("annotation_tracks"))
        for w in (self.bookmarks, self.replace_marks):
            common.depends(w, events, "", hide=True, form=form)
        empty = c is None or any(not (t or "").strip() for _t, t in (c.get("annotations") or []))
        common.depends(self.drop_empty, empty, "", hide=True, form=form)
        self._base_changed()
        self._hands_weapon_applicable()

    def _hands_weapon_applicable(self):
        """Hands in IK follow the weapon: offered when the rig's IK hands have a Weapon space, at least one arm is in IK and
        the clip moves the Weapon bone (with no clip, a batch folder, it shows whenever the rig and the arms allow it)."""
        if not hasattr(self, "hands_weapon") or not hasattr(self, "restore_space"):
            return                      # still building the panel
        try:
            ns = common.rig_choice().get("namespace")
        except Exception:
            ns = None
        rig_ok = ns is not None and self.importer.hands_follow_weapon_available(ns)
        arms_ik = any(self.limbs[l].currentData() == "ik" for l in ("arm_L", "arm_R") if l in self.limbs)
        moves = True
        c = self.clip
        if c is not None:
            try:
                weapon_grip = common.maya_fo4("weapon_grip")
                skel = self.importer.skeleton_data.get(c.get("skeleton") if c.get("skeleton") in ("1st", "3rd", "pa1st", "pa3rd") else "3rd")
                moves = weapon_grip.animates_weapon(c, skel)
            except Exception:
                moves = True
        show = bool(rig_ok and arms_ik and moves)
        common.depends(self.hands_weapon, show, "", hide=True, form=self.hands_weapon_form)
        note = ""
        if show and self.hands_weapon.currentData() != "off":
            ws = self.weapon_space.currentData()
            if ws in ("default", "COG"):
                note = "After the bake the weapon control goes to COG and the chosen IK hands to Weapon space, pose kept."
            elif ws == "World":
                note = "After the bake the weapon control goes to World and the chosen IK hands to Weapon space, pose kept."
            else:
                note = ("With Keep the scene's spaces the weapon control must already be in COG or World; in a hand space the "
                        "import is refused (the weapon would follow a hand that follows the weapon).")
            if self.hands_weapon.currentData() == "grip":
                note += (" Hands that grip the weapon: a hand counts when it stays within 1 unit and 10 degrees of the weapon "
                         "through the clip; the summary lists the hands and their drift.")
        # "Return the weapon controls to their old spaces" never moves the IK hands and feet back; with the hands following the
        # weapon it also leaves the weapon control in COG or World. Its tooltip says which case applies.
        base_tip = ("Re-spaces the baked keys to the space each weapon control was in before the import. World motion stays the same. "
                    "The IK hands and feet keep the spaces the import gives them.")
        if show and self.hands_weapon.currentData() != "off":
            self.restore_space.setToolTip(base_tip + " With Hands in IK follow the weapon on, the weapon control also stays in COG or "
                                          "World (the hands follow it); only the weapon part controls go back.")
            if self.restore_space.isChecked():
                note += (" Return the weapon controls to their old spaces: only the weapon part controls go back; the weapon control "
                         "and the IK hands keep their new spaces.")
        else:
            self.restore_space.setToolTip(base_tip)
        self.hands_note.setText(note.strip())
        self.hands_note.setVisible(bool(note))

    def refresh(self):
        try:
            ns = common.require_rig()
        except RuntimeError:
            ns = None
        plug = self.importer.weapon_rest_plug(ns) if ns is not None else None
        if ns is None:
            self.rest_note.setText("")
        elif plug:
            self.rest_note.setText("Weapon rest: a first person clip sets %s to FirstPerson before the bake, any other clip to ThirdPerson. "
                                   "It decides what zero means on the weapon part controls." % plug.split("|")[-1])
        else:
            self.rest_note.setText("This rig has no weapon rest switch. Weapon part controls use the third person rest pose.")
        self._hands_weapon_applicable()
        self.refresh_lengths()

    # ---- bone lengths
    def refresh_lengths(self):
        """The Bone lengths section: what the rig under Working on holds now."""
        try:
            ns = common.require_rig()
            rows = self.lengths.list_offsets(ns)
            text = self.lengths.summary(ns, rows)        # one read of the rig, not two
        except Exception as e:
            rows, text = [], "No rig to read: %s" % e
        # A scene made on a rig whose controls did not follow bone lengths, on one whose controls do: limbs imported in
        # IK with an offset changed pose. Shown with the bone lengths, where the animator picks the working rig.
        try:
            old_ik = self.lengths.old_rig_ik_warning(common.require_rig()) if rows else ""
        except Exception:
            old_ik = ""
        if old_ik:
            text += "\n\nWARNING. " + old_ik
            if getattr(self, "_old_ik_said", None) != old_ik:
                self._old_ik_said = old_ik
                self.log.say("WARNING: " + old_ik)
        self.lengths_note.setText(text)
        return rows

    def read_lengths(self):
        """Read from the rig: reconnect what lost its connection, then read."""
        got = common.guarded(self.log, lambda: self.lengths.repair(common.require_rig()))
        if got and got[0]:
            self.log.say("Bone Offset reconnected to its joint: %s." % ", ".join(got[0]))
        if got and got[1]:
            self.log.say("Bone Offset that cannot be connected (the viewport does not show it, and an export leaves it out): %s."
                         % "; ".join("%s (%s)" % x for x in got[1]))
        rows = self.refresh_lengths()
        self.log.say("Bone lengths: %s" % self.lengths_note.text())
        return rows

    def select_lengths(self):
        found = common.guarded(self.log, lambda: self.lengths.select(common.require_rig()))
        self.refresh_lengths()
        if found:
            self.log.say("Selected %d game joint(s) with a Bone Offset. See Bone Offset X, Y, Z in the Channel Box." % len(found))
        elif found is not None:
            self.log.say("Nothing to select: no bone of this rig is off its rest length.")
        return found

    def reset_lengths(self):
        done = common.guarded(self.log, lambda: self.lengths.reset(common.require_rig()))
        if done:
            self.log.say("Bone lengths reset to the rig's own on %d bone(s): %s. Undo brings them back."
                         % (len(done), ", ".join(done[:8]) + (" ..." if len(done) > 8 else "")))
        elif done is not None:
            self.log.say("Nothing to reset: no bone of this rig is off its rest length.")
        left = list(self.lengths.LAST_SKIPPED)
        if left:
            self.log.say("Left as they are, because the channel is locked or driven: %s. An export writes them."
                         % "; ".join("%s (%s)" % x for x in left[:8]))
        self.refresh_lengths()
        return done

    def browse(self):
        path = common.choose_file(self, "HKX file to import", "hkx_import", "Havok animation (*.hkx)", self.path.path())
        if path:
            self.set_path(path)

    def set_path(self, path):
        self.path.setText(path)
        self.describe()

    def _base_changed(self, *_):
        # The base clip row only when the additive base is a frame of a clip (and the clip is additive at all).
        common.depends(self.base_row, not self.additive.isHidden() and not self.additive_base.isHidden()
                       and self.additive_base.currentData() == "clip", "", hide=True, form=self.target_form)

    def browse_base(self):
        path = common.choose_file(self, "Base clip of this additive clip", "hkx_base", "Havok animation (*.hkx)",
                                  self.base_clip.path() or self.path.path())
        if path:
            self.base_clip.setText(path)

    def ask_skeleton(self, kind, confidence, reason):
        """Asked by the importer when the skeleton is Auto and the evidence is weak or conflicts."""
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("First or third person?")
        box.setText("This clip's skeleton is not clear: %s.\n\nThe best guess is %s person. Which skeleton does it use?"
                    % (reason, "first" if kind == "1st" else "third"))
        first = box.addButton("First person", QtWidgets.QMessageBox.AcceptRole)
        third = box.addButton("Third person", QtWidgets.QMessageBox.AcceptRole)
        box.addButton("Cancel", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(first if kind == "1st" else third)
        box.exec_() if hasattr(box, "exec_") else box.exec()
        if box.clickedButton() is first:
            return "1st"
        if box.clickedButton() is third:
            return "3rd"
        return None

    def describe(self):
        path = self.path.path()
        self.clip = None
        try:
            self._describe(path)
        finally:
            self._idle()
            self._show_options()

    def _describe(self, path):
        if not os.path.isfile(path):
            self.info.setText("File not found: %s" % path if path else "No file chosen.")
            return
        try:
            c = self.backend.read_clip(path)
            self.clip = c
            rm = c.get("root_motion")
            other = sum(len(v) for v in (c.get("annotation_tracks") or {}).values())
            kind = {"1st": "first person", "3rd": "third person", "pa1st": "power armor first person",
                    "pa3rd": "power armor third person"}.get(c.get("skeleton"), "first or third person unclear")
            self.info.setText("%d frames at %g fps, %s, %s%s, %s, %d events%s, %d bone tracks (%s, blend hint %d)"
                              % (len(c["frames"]), c["fps"], kind,
                                 "additive" if c["blend_hint"] in (1, 2) else "a normal clip (not additive)",
                                 ", paired" if c.get("sync_offset") else "",
                                 "root motion: %d samples" % len(rm["samples"]) if rm else "no root motion",
                                 len(c.get("annotations") or []), (" plus %d on other tracks" % other) if other else "",
                                 len(c["bone_names"]), c["source"].get("class", ""), c["blend_hint"]))
            kind, conf, why = self.importer.skeleton_data.guess_kind_detail(path, c)
            if self.skeleton.currentData() == "auto" and conf in ("weak", "conflict"):
                self.info.setText(self.info.text() + ". First or third person is unclear (%s): the import will ask, or set it "
                                                     "under First or third person below." % why)
            if c.get("skeleton") in ("1st", "pa1st"):
                self.info.setText(self.info.text() + ". First person clip: keep Arm twist on From the clip; vanilla first person "
                                                     "upper arm twist follows no single rule, so the rig's automatic twist cannot match it.")
        except Exception as e:
            self.clip = None
            self.info.setText("Cannot read this file: %s" % e)

    def options(self):
        preset = self.preset.currentData()
        return {
            "skeleton": self.skeleton.currentData(),
            "namespace": common.rig_namespace() if self.target.currentData() == "rig" else None,
            "start_frame": self.start.value(),
            "fps_mode": self.fps.currentData(),
            "target_fps": self.target_fps.currentData() if self.fps.currentData() == "resample" else None,
            "root_motion": self.root_motion.currentData(),
            "additive": self.additive.currentData(),
            "additive_base": self.additive_base.currentData(),
            "additive_base_clip": self.base_clip.text().strip() or None,
            "additive_base_frame": self.base_frame.value(),
            "empty_annotations": "drop" if self.drop_empty.isChecked() else "keep",
            "skeleton_ask": self.ask_skeleton if not cmds.about(batch=True) else None,
            "annotations": self.bookmarks.isChecked(),
            "replace_bookmarks": self.replace_marks.isChecked(),
            "exporter_clip": self.exporter_clip.isChecked(),
            "bake_weapon_control": self.bake_weapon.isChecked(),
            "zero_pose": self.zero_pose.isChecked(),
            "translation": self.translation.currentData(),
            "scale": self.scale.currentData(),
            "missing_tracks": self.missing.currentData(),
            "preset": preset if preset in self.importer.PRESETS else None,
            "mode": "mixed",
            "limb_modes": dict((limb, box.currentData()) for limb, box in self.limbs.items()),
            "bake_other_mode": self.other_mode.isChecked(),
            "twist": self.twist.currentData(),
            "weapon_space": self.weapon_space.currentData(),
            "restore_weapon_space": self.restore_space.isChecked(),
            "hands_follow_weapon": self.hands_weapon.currentData() if not self.hands_weapon.isHidden() else "off",
            **({"key_reduction": self.key_reduction.currentData()} if self.key_reduction.currentData() else {}),
        }

    # ---- result
    def show_result(self, rep):
        self.result.clear()
        if not rep:
            return
        fid = rep.get("fidelity") or {}

        def group(title, rows):
            top = QtWidgets.QTreeWidgetItem([title, "", ""])
            for r in rows:
                top.addChild(QtWidgets.QTreeWidgetItem([str(x) for x in r]))
            self.result.addTopLevelItem(top)
            top.setExpanded(bool(rows) and len(rows) <= 8)
            return top

        lengths = rep.get("bone_offsets") or {}
        if lengths.get("bones") or lengths.get("not_shown") or lengths.get("cleared"):
            top = group("Bone lengths the clip holds (now on the rig)",
                        [(text.split(" ", 1)[0], text.split(" ", 1)[-1], "Bone Offset on the game joint") for text in lengths.get("bones") or []]
                        + [(b, "not written", why) for b, why in lengths.get("not_shown") or []]
                        + [(b, "back to the rig's length", "left by the clip before") for b in lengths.get("cleared") or []])
            top.setExpanded(True)
        tw = sorted((fid.get("twist") or {}).items(), key=lambda kv: -kv[1][1])
        if tw:
            group("Twist bones (forearm and upper arm)", [(b, "%.3f deg" % v[1], v[0]) for b, v in tw])
        group("World error of hands, feet, head, weapon",
              [(b, "%.4f u, %.3f deg" % v, "") for b, v in (fid.get("key_bones") or {}).items()])
        per = sorted((fid.get("per_bone") or {}).items(), key=lambda kv: -kv[1][1])
        approx = fid.get("approximate") or {}
        group("Largest local rotation differences (of %d bones)" % len(per),
              [(b, "%.3f deg" % v[1], approx[b][0] if b in approx else "") for b, v in per[:12]])
        per_t = [kv for kv in sorted((fid.get("per_bone") or {}).items(), key=lambda kv: -kv[1][0]) if kv[1][0] > 1e-3]
        group("Local translation differences above 0.001 units", [(b, "%.4f u" % v[0], "") for b, v in per_t[:12]])
        group("Source channels the rig ignored",
              [(b + " " + ch, "%.4g" % size, why) for b, ch, size, why in sorted(rep.get("ignored_channels") or [], key=lambda x: -x[2])])
        group("Not reproduced (the self test fails on these)", [(g.split(":")[0], "", g.split(":", 1)[1].strip()) for g in rep.get("coverage_gaps") or []])
        notes = list(rep.get("notes") or [])
        fix = rep.get("fixup") or {}
        if fix.get("controls"):
            notes.append("Re-matched %d controls after the bake (IK chains evaluate late inside one bake)." % len(fix["controls"]))
        group("Notes", [(n, "", "") for n in notes])
        self.result.resizeColumnToContents(0)
        self.result.setColumnWidth(0, min(max(self.result.columnWidth(0), common.px(150)), common.px(230)))
        common.sized(self.result, "setColumnWidth", 1, 105)

    # ---- batch
    def browse_folder(self):
        folder = common.choose_folder(self, "Folder of .hkx clips", "hkx_batch", self.folder.path())
        if folder:
            self.folder.setText(folder)
            self._show_options()

    def run_batch(self):
        folder = self.folder.path()
        if not os.path.isdir(folder):
            self.log.say("Choose a folder of .hkx files first.")
            return None
        if self.target.currentData() == "rig":
            try:
                common.require_rig()
            except RuntimeError as e:
                self.log.say(str(e))
                return None
        batch = common.maya_fo4("batch_import")
        opts = self.options()
        target = self.target.currentData()
        res = common.guarded(self.log, lambda: batch.import_folder(folder, target=target, start=self.start.value(), gap=self.gap.value(),
                                                                   options=opts, log=self.log.say))
        if res:
            ok = [c for c in res["clips"] if "error" not in c]
            self.log.say("Batch: %d of %d clips imported, %d exporter clips in the scene." % (len(ok), len(res["clips"]), len(res["exporter_clips"])))
            if ok:
                self.last_report = ok[-1]["report"]
                self.show_result(self.last_report)
            self.refresh_lengths()
        return res

    # ---- run
    def cancel(self):
        self._cancelled = True

    def run(self, show_progress=True):
        path = self.path.path()
        if not os.path.isfile(path):
            self.log.say("Choose an existing .hkx file first.")
            return None
        if self.target.currentData() == "rig":
            try:
                common.require_rig()
            except RuntimeError as e:
                self.log.say(str(e))
                return None
        opts = self.options()
        self._cancelled = False
        if show_progress:
            common.depends(self.run_button, False, "An import is running.")
            common.depends(self.cancel_button, True, "")

            def progress(fraction, text):
                self.progress.setFormat("%s  %d%%" % (text, int(fraction * 100)))
                self.progress.setValue(int(fraction * 100))
                # Lets the bar repaint and the Cancel button take a click.
                QtWidgets.QApplication.processEvents()
                return not self._cancelled
            opts["progress"] = progress
        try:
            if self.target.currentData() == "rig":
                rep = self.importer.import_to_rig(path, None, opts, log=self.log.say)
                self.log.say("Limbs: %s. Spine FK." % ", ".join("%s %s" % (self.importer.LIMB_LABELS.get(k, k), v.upper()) for k, v in sorted(rep["limb_modes"].items())))
                if rep["missing_controls"]:
                    self.log.say("Controls in the map but not in the scene: %s" % ", ".join(rep["missing_controls"][:12]))
                if rep["twist_swing"]:
                    self.log.say("Twist rings keyed. Largest swing they cannot reproduce: %.2f degrees." % max(rep["twist_swing"].values()))
            else:
                rep = self.importer.import_to_skeleton(path, opts, log=self.log.say)
            self.last_report = rep
            self.show_result(rep)
            self.refresh_lengths()
            return rep
        except self.importer.ImportCancelled:
            self.log.say("Import cancelled.")
        except Exception as e:
            import traceback
            print(traceback.format_exc())
            self.log.say("Import failed: %s" % e)
        finally:
            self._idle()
            self.progress.setFormat("Idle")
            self.progress.setValue(0)
        return None


def create_widget(parent):
    return ImporterPanel(parent)
