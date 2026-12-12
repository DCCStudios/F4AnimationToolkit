"""Small PySide6 dialog for human to power armor retargeting. A toolkit can host the widget.

    from maya_fo4_pa import retarget_ui; retarget_ui.show()

The F4 Toolkit's "Power armor retarget" tool opens it with the installed package on the path; from
a script, the folder that holds maya_fo4_pa and fo4hkx must be importable. Nothing from the rig's
tools folder is needed.

RetargetWidget is a plain QWidget, so an F4 Toolkit tab can embed it: RetargetWidget(parent).
Source: a human .hkx file or the human rig in the open scene (by namespace). Target: the PA
rig controls (FK, IK or mixed bake), the PA game joints, or a .hkx file written straight away.
"""
import json
import os

try:
    from PySide6 import QtWidgets, QtCore
except ImportError:                                  # Maya before 2025
    from PySide2 import QtWidgets, QtCore            # type: ignore

from . import retarget as rt

_DIALOG = None


class RetargetWidget(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(RetargetWidget, self).__init__(parent)
        self.setObjectName("fo4PaRetargetWidget")
        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)

        self.source_kind = QtWidgets.QComboBox()
        self.source_kind.addItems(["Human HKX file", "Human rig in this scene"])
        form.addRow("Source", self.source_kind)
        row = QtWidgets.QHBoxLayout()
        self.source_path = QtWidgets.QLineEdit()
        browse = QtWidgets.QPushButton("...")
        browse.setFixedWidth(28)
        browse.clicked.connect(self._browse_source)
        row.addWidget(self.source_path)
        row.addWidget(browse)
        form.addRow("HKX file", row)
        self.source_ns = QtWidgets.QLineEdit()
        self.source_ns.setPlaceholderText("namespace of the human rig, empty for none")
        form.addRow("Human rig namespace", self.source_ns)
        self.frame_range = QtWidgets.QLineEdit()
        self.frame_range.setPlaceholderText("start end, empty for the playback range")
        form.addRow("Frames (rig source)", self.frame_range)

        self.hand_mode = QtWidgets.QComboBox()
        self.hand_mode.addItems(["body", "weapon", "left_follows"])
        self.hand_mode.setToolTip("body: hands follow body proportions. weapon: both hands stay on the weapon. "
                                  "left_follows: the left hand keeps its offset to the right hand.")
        form.addRow("Hands", self.hand_mode)
        self.feet = QtWidgets.QComboBox()
        self.feet.addItems(["ik", "fk"])
        self.feet.setToolTip("ik: feet solved onto scaled source paths with planted spans locked. fk: rotations only.")
        form.addRow("Feet", self.feet)
        self.margin = QtWidgets.QDoubleSpinBox()
        self.margin.setRange(0.0, 45.0)
        self.margin.setValue(0.0)
        self.margin.setSuffix(" deg")
        self.margin.setToolTip("Push the upper arms outward for the wider armor torso. 20 suits unarmed locomotion.")
        form.addRow("Arm margin", self.margin)
        self.leg_ratio = QtWidgets.QDoubleSpinBox()
        self.leg_ratio.setRange(0.0, 3.0)
        self.leg_ratio.setDecimals(3)
        self.leg_ratio.setSpecialValueText("auto (1.367)")
        form.addRow("Leg ratio", self.leg_ratio)
        self.twist = QtWidgets.QComboBox()
        self.twist.addItems(["pa_weights", "copy"])
        form.addRow("Upper arm twist", self.twist)
        self.elbow_hinge = QtWidgets.QCheckBox("Elbows as hinges (exact IK arm bakes)")
        form.addRow("", self.elbow_hinge)

        self.target = QtWidgets.QComboBox()
        self.target.addItems(["PA rig controls", "PA game joints", "HKX file only"])
        form.addRow("Target", self.target)
        self.bake_mode = QtWidgets.QComboBox()
        self.bake_mode.addItems(["mixed", "fk", "ik"])
        self.bake_mode.setToolTip("mixed: legs IK with foot lock, arms FK. fk: everything FK (exact). ik: arms and legs IK.")
        form.addRow("Bake mode", self.bake_mode)
        self.target_ns = QtWidgets.QLineEdit()
        self.target_ns.setPlaceholderText("namespace of the PA rig or skeleton, empty for none")
        form.addRow("PA namespace", self.target_ns)
        row = QtWidgets.QHBoxLayout()
        self.out_path = QtWidgets.QLineEdit()
        browse_out = QtWidgets.QPushButton("...")
        browse_out.setFixedWidth(28)
        browse_out.clicked.connect(self._browse_out)
        row.addWidget(self.out_path)
        row.addWidget(browse_out)
        form.addRow("Write HKX (optional)", row)

        go = QtWidgets.QPushButton("Retarget")
        go.clicked.connect(self.run)
        lay.addWidget(go)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(140)
        lay.addWidget(self.log)

    def _browse_source(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Human clip", self.source_path.text(), "Havok (*.hkx)")
        if p:
            self.source_path.setText(p)

    def _browse_out(self):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "PA clip", self.out_path.text(), "Havok (*.hkx)")
        if p:
            self.out_path.setText(p)

    def options(self):
        return rt.Options(hand_mode=self.hand_mode.currentText(), feet=self.feet.currentText(),
                          arm_margin_deg=self.margin.value(), leg_ratio=self.leg_ratio.value() or None,
                          twist_mode=self.twist.currentText(), elbow_hinge=self.elbow_hinge.isChecked())

    def run(self):
        try:
            if self.source_kind.currentIndex() == 0:
                src = rt.load_source(self.source_path.text())
            else:
                fr = self.frame_range.text().split()
                start, end = (float(fr[0]), float(fr[1])) if len(fr) == 2 else (None, None)
                src = rt.source_from_human_rig(self.source_ns.text(), start, end)
            res = rt.retarget(src, self.options())
            lines = ["retargeted %d frames (%s)" % (len(res.frames), res.report.get("mode", "third person"))]
            t = self.target.currentIndex()
            if t == 0 and not res.skel.first_person:
                rep = rt.apply_to_pa_rig(res, self.target_ns.text(), self.bake_mode.currentText())
                lines.append("baked on the rig: " + json.dumps({g: round(v["max_rotation_deg"], 4)
                                                                for g, v in rep.get("check", {}).items() if g != "world"}))
            elif t == 1:
                rt.apply_to_pa_skeleton(res, self.target_ns.text())
                lines.append("keyed the PA game joints")
            if self.out_path.text():
                rt.export_hkx(res, self.out_path.text())
                lines.append("wrote " + self.out_path.text())
            fs = res.report.get("foot_slide", {})
            for s in ("L", "R"):
                if s in fs:
                    lines.append("foot %s: planted spans %s, slide %.4f units" % (s, fs[s]["planted_spans"], fs[s]["target_slide"]))
            if "travel" in res.report:
                lines.append("travel %.1f units (source %.1f)" % (res.report["travel"]["target"], res.report["travel"]["source"]))
            self.log.setPlainText("\n".join(lines))
        except Exception as e:                                   # shown to the user, not raised into Maya
            import traceback
            self.log.setPlainText("FAILED: %s\n%s" % (e, traceback.format_exc()))


def _maya_main_window():
    try:
        import maya.OpenMayaUI as omui
        from shiboken6 import wrapInstance
        return wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)
    except Exception:
        return None


def show():
    global _DIALOG
    if _DIALOG is not None:
        try:
            _DIALOG.close()
        except Exception:
            pass
    dlg = QtWidgets.QDialog(_maya_main_window())
    dlg.setWindowTitle("FO4 human to power armor retarget")
    lay = QtWidgets.QVBoxLayout(dlg)
    lay.addWidget(RetargetWidget(dlg))
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
    dlg.resize(460, 560)
    dlg.show()
    _DIALOG = dlg
    return dlg
