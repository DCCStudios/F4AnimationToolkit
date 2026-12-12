"""Import window for Fallout 4 HKX animation.

    import maya_fo4.importer_ui as ui
    ui.show_import_ui()

The window only collects options. The work is in importer.import_to_skeleton and
importer.import_to_rig, which scripts can call directly.
"""
import os
import traceback

import maya.cmds as cmds
import maya.OpenMayaUI as omui

try:
    from PySide6 import QtCore, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:
    from PySide2 import QtCore, QtWidgets
    from shiboken2 import wrapInstance

from . import hkx_backend
from . import importer

WINDOW_NAME = "HaxFo4HkxImportDialog"
LAST_FOLDER_VAR = "haxFo4ImportLastFolder"


def _maya_window():
    ptr = omui.MQtUtil.mainWindow()
    return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None


def _combo(items):
    box = QtWidgets.QComboBox()
    for label, value in items:
        box.addItem(label, value)
    return box


class ImportDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super(ImportDialog, self).__init__(parent)
        self.setObjectName(WINDOW_NAME)
        self.setWindowTitle("Import Fallout 4 HKX")
        self.setMinimumWidth(560)
        self.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.WindowCloseButtonHint)
        self._build()

    def _build(self):
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        layout.addLayout(form)

        self.path = QtWidgets.QLineEdit()
        self.path.editingFinished.connect(self._describe)
        browse = QtWidgets.QPushButton("Browse")
        browse.clicked.connect(self._browse)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.path)
        row.addWidget(browse)
        form.addRow("HKX file:", row)
        self.info = QtWidgets.QLabel("Pick an animation .hkx file.")
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color: #999;")
        form.addRow("", self.info)

        self.target = _combo([("Game skeleton joints (bare skeleton)", "skeleton"), ("Rig controls (bake through constraints)", "rig")])
        self.target.currentIndexChanged.connect(self._target_changed)
        form.addRow("Import onto:", self.target)
        self.skeleton = _combo([("Auto (from the file path and binding)", "auto"), ("3rd person", "3rd"), ("1st person", "1st")])
        form.addRow("Skeleton:", self.skeleton)
        self.namespace = QtWidgets.QLineEdit()
        self.namespace.setPlaceholderText("Leave empty to find the character automatically")
        form.addRow("Namespace:", self.namespace)
        self.start = QtWidgets.QDoubleSpinBox()
        self.start.setRange(-100000, 100000)
        self.start.setDecimals(0)
        now = QtWidgets.QPushButton("Current frame")
        now.clicked.connect(lambda: self.start.setValue(cmds.currentTime(q=True)))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.start)
        row.addWidget(now)
        row.addStretch()
        form.addRow("Start frame:", row)
        self.fps = _combo([("Set the scene to the clip's frame rate", "set"), ("Keep the scene rate and resample the clip", "resample")])
        form.addRow("Frame rate:", self.fps)
        self.root_motion = _combo([("Bake root motion onto Root", "bake"), ("Leave in place (Root as stored in the file)", "in_place")])
        form.addRow("Root motion:", self.root_motion)
        self.additive = _combo([("Key the stored values", "raw"), ("Additive clip: show it on the reference pose", "on_rest")])
        form.addRow("Additive clips:", self.additive)
        self.bookmarks = QtWidgets.QCheckBox("Create timeline bookmarks from the annotations")
        self.bookmarks.setChecked(True)
        self.replace_marks = QtWidgets.QCheckBox("Replace bookmarks in the clip's range")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.bookmarks)
        row.addWidget(self.replace_marks)
        row.addStretch()
        form.addRow("", row)

        self.skel_box = QtWidgets.QGroupBox("Skeleton import")
        f = QtWidgets.QFormLayout(self.skel_box)
        keys = [("Key what the clip animates, set the rest once", "animated"), ("Key always", "always"), ("Do not touch", "never")]
        self.translation = _combo(keys)
        self.scale = _combo(keys)
        f.addRow("Translation:", self.translation)
        f.addRow("Scale:", self.scale)
        self.missing = _combo([("Leave bones the clip does not animate", "leave"), ("Put them in the reference pose", "rest")])
        f.addRow("Other bones:", self.missing)
        layout.addWidget(self.skel_box)

        self.rig_box = QtWidgets.QGroupBox("Rig import")
        f = QtWidgets.QFormLayout(self.rig_box)
        self.mode = _combo([("Mixed (per limb, from the mapping)", "mixed"), ("FK only", "fk"), ("IK limbs", "ik")])
        f.addRow("Limbs:", self.mode)
        self.twist = _combo([("Zero twist controls, leave autotwist on", "zero_autotwist"), ("Bake twist controls, autotwist off", "bake")])
        f.addRow("Twist:", self.twist)
        self.mapping = QtWidgets.QLineEdit(importer.DEFAULT_MAPPING)
        pick = QtWidgets.QPushButton("Browse")
        pick.clicked.connect(self._browse_mapping)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.mapping)
        row.addWidget(pick)
        f.addRow("Control map:", row)
        note = QtWidgets.QLabel("The import replaces the animation on every mapped control.")
        note.setStyleSheet("color: #999;")
        f.addRow("", note)
        layout.addWidget(self.rig_box)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        layout.addWidget(self.log)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        run = QtWidgets.QPushButton("Import")
        run.setDefault(True)
        run.clicked.connect(self._run)
        buttons.addWidget(close)
        buttons.addWidget(run)
        layout.addLayout(buttons)
        self._target_changed()

    def _target_changed(self, *_):
        rig = self.target.currentData() == "rig"
        self.rig_box.setVisible(rig)
        self.skel_box.setVisible(not rig)
        self.adjustSize()

    def _browse(self):
        start = cmds.optionVar(q=LAST_FOLDER_VAR) if cmds.optionVar(exists=LAST_FOLDER_VAR) else ""
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Fallout 4 animation", start, "Havok animation (*.hkx)")
        if path:
            cmds.optionVar(stringValue=(LAST_FOLDER_VAR, os.path.dirname(path)))
            self.path.setText(path)
            self._describe()

    def _browse_mapping(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Control map", os.path.dirname(self.mapping.text()), "JSON (*.json)")
        if path:
            self.mapping.setText(path)

    def _describe(self):
        path = self.path.text().strip()
        if not os.path.isfile(path):
            self.info.setText("File not found.")
            return
        try:
            c = hkx_backend.read_clip(path)
            rm = c.get("root_motion")
            self.info.setText("%d frames at %g fps, %d tracks, %s, %d annotations, %s, blend hint %d, rig guess: %s"
                              % (len(c["frames"]), c["fps"], len(c["bone_names"]), c["source"].get("class", ""),
                                 len(c["annotations"]), "%d root motion samples" % len(rm["samples"]) if rm else "no root motion",
                                 c["blend_hint"], c.get("skeleton") or "unknown"))
        except Exception as e:
            self.info.setText("Cannot read this file: %s" % e)

    def options(self):
        ns = self.namespace.text().strip()
        return {
            "skeleton": self.skeleton.currentData(),
            "namespace": ns or None,
            "start_frame": self.start.value(),
            "fps_mode": self.fps.currentData(),
            "root_motion": self.root_motion.currentData(),
            "additive": self.additive.currentData(),
            "annotations": self.bookmarks.isChecked(),
            "replace_bookmarks": self.replace_marks.isChecked(),
            "translation": self.translation.currentData(),
            "scale": self.scale.currentData(),
            "missing_tracks": self.missing.currentData(),
            "mode": self.mode.currentData(),
            "twist": self.twist.currentData(),
        }

    def _say(self, text):
        self.log.appendPlainText(str(text))
        print("[FO4 Import] " + str(text))

    def _run(self):
        path = self.path.text().strip()
        if not os.path.isfile(path):
            self._say("Pick an existing .hkx file first.")
            return
        try:
            if self.target.currentData() == "rig":
                rep = importer.import_to_rig(path, self.mapping.text().strip() or None, self.options(), log=self._say)
                if rep["missing_controls"]:
                    self._say("Controls in the map but not in the scene: %s" % ", ".join(rep["missing_controls"][:12]))
            else:
                importer.import_to_skeleton(path, self.options(), log=self._say)
        except Exception as e:
            self._say("Import failed: %s" % e)
            print(traceback.format_exc())


def show_import_ui():
    """Show the import window (one instance)."""
    app = QtWidgets.QApplication.instance()
    for w in app.topLevelWidgets() if app else []:
        try:
            if w.objectName() == WINDOW_NAME:
                w.close()
                w.deleteLater()
        except RuntimeError:
            continue
    dialog = ImportDialog(_maya_window())
    dialog.show()
    dialog.raise_()
    return dialog
