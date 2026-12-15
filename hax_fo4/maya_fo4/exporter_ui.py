"""Settings panel of the Fallout 4 export process (PySide6, falls back to PySide2).

ExportProcess_Fallout4.py wraps this panel in the widget class it registers with the
exporter's settings dialog. The panel reads and writes exporter.load_settings() and
exporter.save_settings(), which store one JSON string in the scene.
"""
import maya.cmds as cmds

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtWidgets

from . import annotations as annmod
from . import exporter
from . import hkx_backend
from . import verify

AUTO_LABEL = "Auto (from the imported clip, else the preset)"
SKELETONS = [("Auto (imported clip, else by joints present)", "auto"), ("3rd person (95 bones, power armor 110)", "3rd"), ("1st person (94 bones)", "1st")]
KINDS = [(AUTO_LABEL, "auto"), ("Normal", "normal"), ("Additive, first frame", "additive_first_frame"),
         ("Additive, reference pose", "additive_reference_pose"),
         ("Additive, keyed deltas (blend hint 2)", "additive_keyed"),
         ("Additive deprecated, keyed deltas (blend hint 1)", "additive_deprecated_keyed")]
COMPRESSIONS = [("Spline (as the game ships)", "spline"), ("Lossless (exact, large)", "lossless"),
                ("Uncompressed, interleaved (for debugging)", "interleaved")]
QUANTS = [(AUTO_LABEL, "auto"), ("THREECOMP40 (vanilla 3rd person, kit presets)", "THREECOMP40"),
          ("THREECOMP48 (vanilla 1st person)", "THREECOMP48")]
PAIRED = [("Auto (an imported paired clip keeps its SyncAnimOffset)", "auto"),
          ("On: from Root's first frame in this scene", "on"), ("Off: no SyncAnimOffset", "off")]
MOTIONS = [(AUTO_LABEL, "auto"), ("Off (no reference frame)", "off"), ("Extract from Root", "extract"),
           ("Write a zero reference frame", "zero")]
SOURCES = [("Root joint", "root"), ("COM joint", "com")]
OUTPUTS = [("Beside the FBX (exporter path)", "beside_fbx"), ("This folder", "folder")]
BINDINGS = [(AUTO_LABEL, "auto"), ("Keep identity binding (vanilla)", "keep"), ("Prune identity binding (HCT presets)", "prune")]
RESOURCES = [(AUTO_LABEL, "auto"), ("Add it", "on"), ("Leave it out", "off")]
PARTIALS = [(AUTO_LABEL, "auto"), ("Every bone of the skeleton", "all"), ("Only the bones listed below", "listed")]


def _tri(value, on, off):
    """Combo data from a setting that is "auto", True or False."""
    return "auto" if value == "auto" else (on if value else off)


def _untri(data, on):
    return "auto" if data == "auto" else data == on
BAKES = [("Off", "off"), ("On, for this clip", "on")]
FITS = [("Havok fit (tolerance driven knot removal)", "havok"), ("Linear (one knot per frame, safe)", "linear")]
OFFSETS = [(AUTO_LABEL, "auto"), ("Whole frames (as your own HCT exports)", 0.0),
           ("Whole frames + 0.00001 s (as most vanilla clips)", 1e-5)]
LOCK_SOURCES = [("skeleton.hkx reference pose", "hkx_reference"), ("NIF rest pose (fo4RestLocalMatrix)", "nif_rest")]
MISSING = [("Write the reference pose", "rest"), ("Stop with an error", "error")]
AXIS_NAMES = ["X", "Y", "Z"]


def _combo(items):
    box = QtWidgets.QComboBox()
    for label, value in items:
        box.addItem(label, value)
    return box


def _set_combo(box, value):
    i = box.findData(value)
    if i >= 0:
        box.setCurrentIndex(i)


def _spin(lo, hi, decimals, step):
    s = QtWidgets.QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(step)
    return s


class Fallout4SettingsPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(Fallout4SettingsPanel, self).__init__(parent)
        self._loading = False
        self._build()
        self.set_settings(exporter.load_settings())

    # ---- layout
    def _build(self):
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        tabs = QtWidgets.QTabWidget()
        outer.addWidget(tabs)

        # Clip tab
        clip = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(clip)
        self.preset = QtWidgets.QComboBox()
        for pid, info in exporter.load_presets().items():
            self.preset.addItem(info.get("label", pid), pid)
        self.preset.addItem("Custom", "custom")
        self.preset.setToolTip("Fills the compression, root motion and container fields. Edit them afterwards as needed.")
        self.preset.activated.connect(self._preset_picked)
        f.addRow("Preset:", self.preset)
        self.skeleton = _combo(SKELETONS)
        self.skeleton.setToolTip("Auto: the skeleton of the imported clip when the range comes from one; else 95 tracks\n"
                                 "when the CamTarget joint exists, 94 without it.")
        f.addRow("Skeleton:", self.skeleton)
        self.kind = _combo(KINDS)
        self.kind.setToolTip("Additive stores each bone as the difference to its first frame or to the\n"
                             "skeleton reference pose, with blend hint 2. Keyed deltas: the scene already holds the\n"
                             "differences (an imported additive clip), written as they are with blend hint 2 or 1.\n"
                             "Additive clips never get travel in their reference frame. Auto: the imported clip's\n"
                             "blend hint (keyed deltas for an additive clip), Normal for a new clip.")
        f.addRow("Animation kind:", self.kind)
        self.align = QtWidgets.QCheckBox("Align to Root at the first frame (X, Y and rotation)")
        self.align.setToolTip("Moves the whole clip so Root sits at the origin, unrotated, on the first frame.\n"
                              "Vanilla clips never keep an offset there. The log states the offset removed.")
        self.align_z = QtWidgets.QCheckBox("also Z (height)")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.align)
        row.addWidget(self.align_z)
        row.addStretch()
        f.addRow("", row)
        self.origin = QtWidgets.QCheckBox("Move to origin (subtract Root's first frame translation)")
        f.addRow("", self.origin)
        self.paired = _combo(PAIRED)
        self.paired.setToolTip("SyncAnimOffset places the two actors of a paired clip (with 'Resource Data').\n"
                               "Auto: an imported paired clip writes its own offset back, unchanged when the clip is untouched,\n"
                               "moved with Root on the first frame when it was edited. A new clip gets none.\n"
                               "On: the world placement of this character's Root on the first frame, in game axes; export\n"
                               "each actor of the pair from the same scene.")
        f.addRow("Paired clip:", self.paired)
        self.bake_l = _combo(BAKES)
        self.bake_l.setToolTip("On: WeaponIKTargetL gets the left hand in Weapon space on every frame, as vanilla third\n"
                               "person weapon fire, reload and assembly clips hold it. It replaces whatever the track\n"
                               "holds, so turn it on only for such clips. The export suggests it when it fits.")
        f.addRow("Bake WeaponIKTargetL from the left hand:", self.bake_l)
        self.bake_m = _combo(BAKES)
        self.bake_m.setToolTip("On: WeaponIKTargetLMirror gets the right hand in Weapon space, mirrored, as vanilla\n"
                               "third person assembly poses hold it. It replaces whatever the track holds.")
        f.addRow("Bake WeaponIKTargetLMirror from the right hand:", self.bake_m)
        self.annotations = QtWidgets.QCheckBox("Write timeline bookmarks as annotations")
        self.annotations.setToolTip("Every bookmark inside a clip's frame range becomes an event on track 0, on the nearest\n"
                                    "whole frame. The bookmark name is the event text.")
        f.addRow("", self.annotations)
        self.bone_names = QtWidgets.QCheckBox("Write bone names into the clip")
        self.bone_names.setToolTip("Stores each track's bone name in the file. The game ignores it, and the animation is\n"
                                   "the same either way. Open Animation Replacer's planned dynamic bones use the names to\n"
                                   "match tracks to bones. Leave it off unless a mod asks for it.")
        f.addRow("", self.bone_names)
        self.partial = _combo(PARTIALS)
        self.partial.setToolTip("Auto: an imported clip keeps its own track list (a partial or 94 track clip stays so);\n"
                                "a newly authored clip gets every bone.")
        f.addRow("Tracks:", self.partial)
        self.partial_bones = QtWidgets.QLineEdit()
        self.partial_bones.setPlaceholderText("Bone names separated by commas, for example Camera, CamTarget")
        grab = QtWidgets.QPushButton("Use selected joints")
        grab.clicked.connect(self._grab_bones)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.partial_bones)
        row.addWidget(grab)
        f.addRow("Bones:", row)
        tabs.addTab(clip, "Clip")

        # Compression tab
        comp = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(comp)
        self.compression = _combo(COMPRESSIONS)
        f.addRow("Compression:", self.compression)
        self.quant = _combo(QUANTS)
        f.addRow("Rotation quantization:", self.quant)
        self.tol_t = _spin(0.0, 100.0, 6, 0.0001)
        self.tol_r = _spin(0.0, 100.0, 6, 0.00001)
        self.tol_s = _spin(0.0, 100.0, 6, 0.0001)
        f.addRow("Translation tolerance:", self.tol_t)
        f.addRow("Rotation tolerance:", self.tol_r)
        f.addRow("Scale tolerance:", self.tol_s)
        self.degree = QtWidgets.QSpinBox()
        self.degree.setRange(1, 3)
        f.addRow("Spline degree:", self.degree)
        self.block = QtWidgets.QSpinBox()
        self.block.setRange(2, 256)
        f.addRow("Frames per block:", self.block)
        self.binding = _combo(BINDINGS)
        f.addRow("Binding:", self.binding)
        self.container = QtWidgets.QLineEdit()
        self.container.setPlaceholderText("Auto: the imported clip's name, else the preset's")
        f.addRow("Container name:", self.container)
        self.resource = _combo(RESOURCES)
        self.resource.setToolTip("The empty 'Resource Data' variant most vanilla clips have. Auto: as the imported clip,\n"
                                 "else as the preset writes for a new clip.")
        f.addRow("Resource Data:", self.resource)
        self.backend_label = QtWidgets.QLabel()
        self.backend_label.setWordWrap(True)
        self.backend_label.setStyleSheet("color: #999;")
        f.addRow("", self.backend_label)
        tabs.addTab(comp, "Compression")

        # Root motion tab
        mot = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(mot)
        self.motion = _combo(MOTIONS)
        f.addRow("Root motion:", self.motion)
        self.source = _combo(SOURCES)
        self.source.setToolTip("Root: the Root joint's own animation becomes the reference frame.\n"
                               "COM: the COM joint's travel becomes the reference frame and Root stays put.")
        f.addRow("Take motion from:", self.source)
        self.up = QtWidgets.QComboBox()
        self.up.addItems(AXIS_NAMES)
        self.forward = QtWidgets.QComboBox()
        self.forward.addItems(AXIS_NAMES)
        f.addRow("Up axis:", self.up)
        f.addRow("Forward axis:", self.forward)
        self.fb = QtWidgets.QCheckBox("Front and back")
        self.rl = QtWidgets.QCheckBox("Right and left")
        self.ud = QtWidgets.QCheckBox("Up and down")
        self.turn = QtWidgets.QCheckBox("Turning")
        row = QtWidgets.QHBoxLayout()
        for w in (self.fb, self.rl, self.ud, self.turn):
            row.addWidget(w)
        row.addStretch()
        f.addRow("Extract:", row)
        self.per_frame = QtWidgets.QCheckBox("One sample per frame")
        self.samples = QtWidgets.QSpinBox()
        self.samples.setRange(2, 10000)
        self.per_frame.toggled.connect(lambda on: self.samples.setEnabled(not on))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.per_frame)
        row.addWidget(QtWidgets.QLabel("or"))
        row.addWidget(self.samples)
        row.addWidget(QtWidgets.QLabel("samples"))
        row.addStretch()
        f.addRow("Samples:", row)
        tabs.addTab(mot, "Root motion")

        # Output tab
        out = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(out)
        self.output = _combo(OUTPUTS)
        f.addRow("Write the HKX:", self.output)
        self.folder = QtWidgets.QLineEdit()
        browse = QtWidgets.QPushButton("Browse")
        browse.clicked.connect(self._browse)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(browse)
        f.addRow("Folder:", row)
        self.ask_replace = QtWidgets.QCheckBox("Ask before replacing an HKX that is already in the folder")
        f.addRow("", self.ask_replace)
        self.keep_fbx = QtWidgets.QCheckBox("Keep the intermediate FBX")
        f.addRow("", self.keep_fbx)
        self.verify = QtWidgets.QCheckBox("Verify after export (parse, decode and rewrite the file)")
        f.addRow("", self.verify)
        self.previewer = QtWidgets.QCheckBox("Also run the FO4 Animation Previewer check")
        self.previewer.setToolTip("Runs the project's tools\\verify_hkx.ps1 once per clip. Slow, and only one run at a time.\n"
                                  "Needs the script path below (or FO4_PREVIEWER_SCRIPT); without it the box stays off.")
        f.addRow("", self.previewer)
        self.previewer_script = QtWidgets.QLineEdit()
        self.previewer_script.setToolTip("Full path of tools\\verify_hkx.ps1 in the project folder. Empty: FO4_PREVIEWER_SCRIPT.")
        self.previewer_script.textChanged.connect(self._previewer_state)
        f.addRow("Previewer script:", self.previewer_script)
        self.summary = QtWidgets.QCheckBox("Show a summary dialog after export")
        f.addRow("", self.summary)
        tabs.addTab(out, "Output")

        # Advanced tab
        adv = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(adv)
        self.fit = _combo(FITS)
        f.addRow("Spline fit:", self.fit)
        self.faithful = QtWidgets.QCheckBox("Havok's own error accounting (no tolerance enforcement, truncating quantizers)")
        self.faithful.setToolTip("Off: every channel is decoded after writing and redone until it is inside its tolerance.\n"
                                 "On: written once, as Havok Content Tools does; the log still reports the true error.")
        f.addRow("", self.faithful)
        self.offset = _combo(OFFSETS)
        self.offset.setToolTip("Havok Content Tools adds 0.00001 s to event times. 138 of 164 annotated clips in\n"
                               "your own HCT exports have plain whole frames, 26 carry the offset. Either plays the same.")
        f.addRow("Annotation times:", self.offset)
        self.lock_rest = QtWidgets.QCheckBox("Write a constant translation on bones the rig drives in rotation only")
        self.lock_rest.setToolTip("On: bones with fo4AllowTranslate off get the translation chosen below on every frame, as in\n"
                                  "the game. Off: their sampled translation is written, including any drift the rig adds.\n"
                                  "Either way a joint's Bone Offset (set by the importer from the clip) is added to it.")
        self.lock_rest.toggled.connect(lambda on: self.lock_source.setEnabled(on))
        f.addRow("", self.lock_rest)
        self.lock_source = _combo(LOCK_SOURCES)
        self.lock_source.setToolTip("Bones the rig drives in rotation only get this constant translation.\n"
                                    "The two sources differ by up to 0.0013 units (right hand fingers).")
        f.addRow("Locked translations from:", self.lock_source)
        self.missing = _combo(MISSING)
        f.addRow("Bone without a joint:", self.missing)
        tabs.addTab(adv, "Advanced")

        # Annotation helper tab
        ann = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(ann)
        v.addWidget(QtWidgets.QLabel("Add a timeline bookmark at the current frame. Its name is the event text."))
        self.event = QtWidgets.QLineEdit()
        self.event.setPlaceholderText("Event, for example SoundPlay.WPNPistolReloadMagIn")
        completer = QtWidgets.QCompleter(annmod.vocabulary_words(), self)
        completer.setCaseSensitivity(QtCore.Qt.CaseInsensitive)
        completer.setFilterMode(QtCore.Qt.MatchContains)
        self.event.setCompleter(completer)
        add = QtWidgets.QPushButton("Add bookmark")
        add.clicked.connect(self._add_bookmark)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.event)
        row.addWidget(add)
        v.addLayout(row)
        vocab = QtWidgets.QLabel("Vocabulary file (edit to add events):\n%s" % annmod.VOCABULARY_FILE)
        vocab.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        vocab.setWordWrap(True)
        vocab.setStyleSheet("color: #999;")
        v.addWidget(vocab)
        v.addStretch()
        tabs.addTab(ann, "Annotations")

        self.warning = QtWidgets.QLabel()
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color: #e0a030;")
        outer.addWidget(self.warning)

        # Every field a preset fills switches the preset menu to Custom when edited by hand.
        for w in (self.compression, self.quant, self.binding, self.motion, self.source, self.up, self.forward, self.fit,
                  self.resource, self.kind, self.partial, self.offset):
            w.activated.connect(self._edited)
        for w in (self.tol_t, self.tol_r, self.tol_s, self.degree, self.block, self.samples):
            w.editingFinished.connect(self._edited)
        for w in (self.align, self.align_z, self.origin, self.fb, self.rl, self.ud, self.turn,
                  self.per_frame, self.faithful):
            w.clicked.connect(self._edited)
        self.container.textEdited.connect(self._edited)
        self.compression.activated.connect(self._update_backend_label)

    # ---- behaviour
    def _edited(self, *_):
        i = self.preset.findData("custom")
        if i >= 0 and not self._loading:
            self.preset.setCurrentIndex(i)

    def _preset_picked(self, *_):
        pid = self.preset.currentData()
        if pid and pid != "custom":
            self.set_settings(exporter.apply_preset(self.get_settings(), pid))

    def _grab_bones(self):
        names = exporter.selected_bone_names()
        if names:
            self.partial_bones.setText(", ".join(names))
            _set_combo(self.partial, "listed")

    def _browse(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "HKX output folder", self.folder.text())
        if path:
            self.folder.setText(path)
            _set_combo(self.output, "folder")

    def _add_bookmark(self):
        text = self.event.text().strip()
        if text:
            annmod.create_bookmark(cmds.currentTime(q=True), text)
            self.event.clear()

    def _update_backend_label(self, *_):
        if "fo4hkx" in hkx_backend.available_backends():
            text = "HKX writer: the fo4hkx library."
        else:
            text = ("The fo4hkx library did not load, so exports will fail. Run install_fo4_tools.py, which puts "
                    "it beside maya_fo4.")
        self.backend_label.setText(text)

    def _previewer_state(self, *_):
        """The previewer box works only with a script on disk; without one it is off and greyed out."""
        import os
        script = self.previewer_script.text().strip() or verify.default_previewer_script()
        ok = bool(script) and os.path.isfile(script)
        self.previewer.setEnabled(ok)
        if not ok:
            self.previewer.setChecked(False)

    def set_settings(self, s):
        self._loading = True
        try:
            _set_combo(self.preset, s.get("preset", "custom") if self.preset.findData(s.get("preset")) >= 0 else "custom")
            _set_combo(self.skeleton, s["skeleton"])
            _set_combo(self.kind, s["animationKind"])
            self.align.setChecked(bool(s["alignToRoot"]))
            self.align_z.setChecked(bool(s.get("alignZ", True)))
            self.origin.setChecked(bool(s["moveToOrigin"]))
            paired = s.get("pairedClip", "auto")
            _set_combo(self.paired, {True: "on", False: "off", None: "off"}.get(paired, paired) if not isinstance(paired, str) else paired)
            _set_combo(self.bake_l, "on" if s.get("bakeWeaponIKTargetL") == "on" else "off")
            _set_combo(self.bake_m, "on" if s.get("bakeWeaponIKTargetLMirror") == "on" else "off")
            self.annotations.setChecked(bool(s["embedAnnotations"]))
            self.bone_names.setChecked(bool(s.get("writeBoneNames")))
            self._new_clip_defaults = dict(s.get("newClipDefaults") or {})
            _set_combo(self.partial, _tri(s["partialExport"], "listed", "all"))
            self.partial_bones.setText(", ".join(s.get("partialBones") or []))
            _set_combo(self.compression, s["compression"])
            _set_combo(self.quant, s["rotationQuantization"])
            self.tol_t.setValue(float(s["translationTolerance"]))
            self.tol_r.setValue(float(s["rotationTolerance"]))
            self.tol_s.setValue(float(s["scaleTolerance"]))
            self.degree.setValue(int(s["degree"]))
            self.block.setValue(int(s["maxFramesPerBlock"]))
            _set_combo(self.binding, s["identityBinding"])
            self.container.setText("" if s["containerName"] == "auto" else s["containerName"])
            _set_combo(self.resource, _tri(s["resourceData"], "on", "off"))
            _set_combo(self.motion, s["rootMotion"])
            _set_combo(self.source, s["motionSource"])
            self.up.setCurrentIndex(max(0, AXIS_NAMES.index(s["upAxis"]) if s["upAxis"] in AXIS_NAMES else 2))
            self.forward.setCurrentIndex(max(0, AXIS_NAMES.index(s["forwardAxis"]) if s["forwardAxis"] in AXIS_NAMES else 1))
            self.fb.setChecked(bool(s["allowFrontBack"]))
            self.rl.setChecked(bool(s["allowRightLeft"]))
            self.ud.setChecked(bool(s["allowUpDown"]))
            self.turn.setChecked(bool(s["allowTurning"]))
            n = int(s["numSamples"])
            self.per_frame.setChecked(n < 0)
            self.samples.setValue(max(2, n))
            self.samples.setEnabled(n >= 0)
            _set_combo(self.output, s["outputMode"])
            self.folder.setText(s["outputFolder"])
            self.ask_replace.setChecked(bool(s.get("askBeforeReplacing", True)))
            self.keep_fbx.setChecked(bool(s["keepFbx"]))
            self.verify.setChecked(bool(s["verifyAfterExport"]))
            self.previewer.setChecked(bool(s["verifyWithPreviewer"]))
            self.previewer_script.setText(s.get("previewerScript") or verify.default_previewer_script())
            self._previewer_state()
            self.summary.setChecked(bool(s["showSummaryDialog"]))
            _set_combo(self.fit, s.get("splineFit") or "havok")
            self.faithful.setChecked(bool(s.get("splineFaithful")))
            off = s.get("annotationTimeOffset", "auto")
            self.offset.setCurrentIndex(0 if off == "auto" else (2 if float(off or 0.0) > 0 else 1))
            self.lock_rest.setChecked(bool(s.get("lockRestTranslations", True)))
            self.lock_source.setEnabled(bool(s.get("lockRestTranslations", True)))
            _set_combo(self.lock_source, s.get("lockedTranslationSource", "hkx_reference"))
            _set_combo(self.missing, s.get("missingBones", "rest"))
            self._update_backend_label()
            notes = []
            if exporter.exporter_bake_from_constraints_is_on():
                notes.append("'Bake from Constraints' is ticked in the exporter. The Fallout 4 process samples the joints "
                             "directly and skips that bake. Untick it, it would destroy a constrained rig.")
            notes += exporter.exporter_option_errors()
            self.warning.setText("\n".join(notes))
            self.warning.setVisible(bool(notes))
        finally:
            self._loading = False

    def get_settings(self):
        s = exporter.load_settings()
        s.update({
            "preset": self.preset.currentData() or "custom",
            "skeleton": self.skeleton.currentData(),
            "animationKind": self.kind.currentData(),
            "alignToRoot": self.align.isChecked(),
            "alignZ": self.align_z.isChecked(),
            "moveToOrigin": self.origin.isChecked(),
            "pairedClip": self.paired.currentData(),
            "bakeWeaponIKTargetL": self.bake_l.currentData(),
            "bakeWeaponIKTargetLMirror": self.bake_m.currentData(),
            "embedAnnotations": self.annotations.isChecked(),
            "writeBoneNames": self.bone_names.isChecked(),
            "partialExport": _untri(self.partial.currentData(), "listed"),
            "newClipDefaults": dict(getattr(self, "_new_clip_defaults", {}) or {}),
            "partialBones": [b.strip() for b in self.partial_bones.text().split(",") if b.strip()],
            "compression": self.compression.currentData(),
            "rotationQuantization": self.quant.currentData(),
            "translationTolerance": self.tol_t.value(),
            "rotationTolerance": self.tol_r.value(),
            "scaleTolerance": self.tol_s.value(),
            "degree": self.degree.value(),
            "maxFramesPerBlock": self.block.value(),
            "identityBinding": self.binding.currentData(),
            "containerName": self.container.text().strip() or "auto",
            "resourceData": _untri(self.resource.currentData(), "on"),
            "rootMotion": self.motion.currentData(),
            "motionSource": self.source.currentData(),
            "upAxis": self.up.currentText(),
            "forwardAxis": self.forward.currentText(),
            "allowFrontBack": self.fb.isChecked(),
            "allowRightLeft": self.rl.isChecked(),
            "allowUpDown": self.ud.isChecked(),
            "allowTurning": self.turn.isChecked(),
            "numSamples": -1 if self.per_frame.isChecked() else self.samples.value(),
            "outputMode": self.output.currentData(),
            "outputFolder": self.folder.text().strip(),
            "askBeforeReplacing": self.ask_replace.isChecked(),
            "keepFbx": self.keep_fbx.isChecked(),
            "verifyAfterExport": self.verify.isChecked(),
            "verifyWithPreviewer": self.previewer.isChecked(),
            "previewerScript": self.previewer_script.text().strip(),
            "showSummaryDialog": self.summary.isChecked(),
            "splineFit": self.fit.currentData(),
            "splineFaithful": self.faithful.isChecked(),
            "annotationTimeOffset": self.offset.currentData(),
            "lockRestTranslations": self.lock_rest.isChecked(),
            "lockedTranslationSource": self.lock_source.currentData(),
            "missingBones": self.missing.currentData(),
        })
        return s

    def validate(self):
        s = self.get_settings()
        problems = []
        if s["upAxis"] == s["forwardAxis"] and s["rootMotion"] != "off":
            problems.append("Up axis and forward axis must differ.")
        if s["partialExport"] is True and not s["partialBones"]:
            problems.append("Tracks is set to the listed bones but no bones are listed.")
        if s["outputMode"] == "folder" and not s["outputFolder"]:
            problems.append("Pick the output folder or write the HKX beside the FBX.")
        if s["pairedClip"] == "on" and s["animationKind"] not in ("normal", "auto"):
            problems.append("A paired clip cannot be additive.")
        if "fo4hkx" not in hkx_backend.available_backends():
            problems.append("The fo4hkx library did not load, so no HKX can be written. Run install_fo4_tools.py.")
        if s["partialExport"] is True:
            from . import skeleton_data
            unknown = [b for b in s["partialBones"] if all(skeleton_data.get(k).index(b) < 0 for k in ("3rd", "pa3rd"))]
            if unknown:
                problems.append("Unknown bones: %s" % ", ".join(unknown))
        if problems:
            QtWidgets.QMessageBox.warning(self, "Fallout 4 export settings", "\n".join(problems))
            return False
        return True

    def save_settings(self):
        exporter.save_settings(self.get_settings())
