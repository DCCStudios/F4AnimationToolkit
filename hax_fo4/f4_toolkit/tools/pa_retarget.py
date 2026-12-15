"""Power armor retarget panel: a human clip (an .hkx file or a human rig in the scene) onto the power armor rig.

The work is in maya_fo4_pa.retarget, which scripts can call directly. The toolkit opens without that package; the panel
then says what is missing. "From" and "To" name the rigs the way the toolkit's Working on line does.
"""
import importlib
import json
import os
import sys

import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtWidgets

TOOL = {
    "name": "Power armor retarget",
    "category": "Animation",
    "tooltip": "Move a human animation (an .hkx file or a human rig in the scene) onto the power armor rig, or write it as a "
               "power armor .hkx. Needs the maya_fo4_pa package.",
    "order": 40,
}

FILE = "__file__"
PA_JOINTS = "__pa_joints__"
HKX_ONLY = "__hkx_only__"


def find_module():
    """maya_fo4_pa.retarget, or None when it is not beside maya_fo4."""
    folder = common.package_folder()
    if folder is None or not os.path.isfile(os.path.join(folder, "maya_fo4_pa", "retarget.py")):
        return None
    if folder not in sys.path:
        sys.path.insert(0, folder)
    return importlib.import_module("maya_fo4_pa.retarget")


class RetargetPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(RetargetPanel, self).__init__(parent)
        try:
            self.rt = find_module()
            self.missing = None if self.rt is not None else "The power armor retarget library (maya_fo4_pa) is not installed beside maya_fo4."
        except Exception as e:
            self.rt, self.missing = None, "The power armor retarget library could not load: %s" % e
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        frame, box = common.section("From: the human animation")
        self.from_form = form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.source = QtWidgets.QComboBox()
        self.source.setToolTip("Where the human animation comes from: an .hkx file, or a human rig of this scene (its game joints, "
                               "over the frames below).")
        common.fit_combo(self.source, 16)
        self.source.currentIndexChanged.connect(lambda *_: self._source_changed())
        form.addRow("From", self.source)
        self.path = common.PathEdit("file", (".hkx",), "Drop a human .hkx here, paste its path, or choose it")
        self.file_row = common.row(self.path, common.button("Choose human clip...", self.browse, "Pick the human .hkx to retarget"),
                                   stretch=False)
        form.addRow("Human clip", self.file_row)
        self.start = QtWidgets.QDoubleSpinBox()
        self.end = QtWidgets.QDoubleSpinBox()
        for s in (self.start, self.end):
            s.setRange(-100000, 100000)
            s.setDecimals(0)
        self.frames_row = common.row(self.start, QtWidgets.QLabel("to"), self.end,
                                     common.button("Use the playback range", self.range_from_timeline,
                                                   "Fill in the start and end of the time slider's playback range"))
        form.addRow("Frames", self.frames_row)
        lay.addWidget(frame)

        frame, box = common.section("To: the power armor")
        self.to_form = form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.target = QtWidgets.QComboBox()
        self.target.setToolTip("Where the power armor animation goes: a power armor rig of this scene (its controls are baked), "
                               "the power armor game skeleton without a rig, or only an .hkx file.")
        common.fit_combo(self.target, 16)
        self.target.currentIndexChanged.connect(lambda *_: self._target_changed())
        form.addRow("To", self.target)
        self.bake_mode = common.combo([("Legs IK with the feet locked, arms FK", "mixed"), ("Everything FK (exact)", "fk"),
                                       ("Arms and legs IK", "ik")], "How the power armor rig's controls receive the motion")
        form.addRow("Rig controls", self.bake_mode)
        self.out_path = common.PathEdit("file", (".hkx",), "Optional: also write a power armor .hkx here")
        self.out_row = common.row(self.out_path, common.button("Choose where to save...", self.browse_out,
                                                               "Pick the .hkx file to write the power armor clip to"), stretch=False)
        form.addRow("Also write an HKX", self.out_row)
        lay.addWidget(frame)

        frame, box = common.section("How the body is fitted")
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.hand_mode = common.combo([("Follow the body's proportions", "body"), ("Both hands stay on the weapon", "weapon"),
                                       ("The left hand keeps its offset to the right hand", "left_follows")],
                                      "Where the hands go on the bigger armor body")
        form.addRow("Hands", self.hand_mode)
        self.feet = common.combo([("IK: feet follow the scaled source paths, planted feet locked", "ik"), ("FK: rotations only", "fk")],
                                 "How the feet are fitted to the longer armor legs")
        form.addRow("Feet", self.feet)
        self.margin = QtWidgets.QDoubleSpinBox()
        self.margin.setRange(0.0, 45.0)
        self.margin.setValue(0.0)
        self.margin.setSuffix(" deg")
        self.margin.setToolTip("Push the upper arms outward for the wider armor torso. 20 suits unarmed locomotion.")
        form.addRow("Arms outward by", self.margin)
        self.leg_ratio = QtWidgets.QDoubleSpinBox()
        self.leg_ratio.setRange(0.0, 3.0)
        self.leg_ratio.setDecimals(3)
        self.leg_ratio.setSpecialValueText("automatic (1.367)")
        self.leg_ratio.setToolTip("How much longer the armor's stride is than the human's. Automatic uses the leg lengths.")
        form.addRow("Stride scale", self.leg_ratio)
        self.twist = common.combo([("The armor's own twist weights", "pa_weights"), ("Copy the human twist", "copy")],
                                  "How the armor's upper arm twist bones turn")
        form.addRow("Upper arm twist", self.twist)
        self.elbow_hinge = QtWidgets.QCheckBox("Elbows as hinges")
        self.elbow_hinge.setToolTip("Keeps each elbow in its own bend plane, so an IK arm bake of the armor reproduces it exactly.")
        box.addWidget(self.elbow_hinge)
        lay.addWidget(frame)

        self.note = common.note(self.missing or "")
        self.note.setVisible(bool(self.missing))
        lay.addWidget(self.note)
        self.log = common.LogBox("FO4 PA retarget", 120)
        lay.addWidget(self.log)
        self.run_button = common.button("Retarget", self.run, "Retarget the human animation onto the power armor as set above", "primary")
        self.run_row = common.flow(self.run_button)
        lay.addWidget(self.run_row)
        self.first_control = self.source
        common.pin(self, bottom=[self.run_row])
        self.range_from_timeline()
        self.refresh()

    # ---- choices
    def _rigs(self):
        try:
            return common.maya_fo4("rig_utils").rigs()
        except Exception:
            return []

    def refresh(self):
        rigs = self._rigs()
        header = common.rig_namespace()
        keep_s, keep_t = self.source.currentData(), self.target.currentData()
        self.source.blockSignals(True)
        self.target.blockSignals(True)
        self.source.clear()
        self.target.clear()
        self.source.addItem("A human .hkx file", FILE)
        for r in rigs:
            if r["kind"] == "human":
                self.source.addItem(r["name"], r["namespace"])
                self.source.setItemData(self.source.count() - 1, r["details"], QtCore.Qt.ToolTipRole)
        for r in rigs:
            if r["kind"] == "pa":
                self.target.addItem(r["name"], r["namespace"])
                self.target.setItemData(self.target.count() - 1, r["details"], QtCore.Qt.ToolTipRole)
        self.target.addItem("The power armor game skeleton (no rig)", PA_JOINTS)
        self.target.addItem("Only write the .hkx file below", HKX_ONLY)
        for box, keep, prefer in ((self.source, keep_s, header), (self.target, keep_t, header)):
            i = box.findData(keep) if keep is not None else -1
            if i < 0 and prefer is not None:
                i = box.findData(prefer)
            box.setCurrentIndex(i if i >= 0 else 0)
        self.source.blockSignals(False)
        self.target.blockSignals(False)
        self._source_changed()
        self._target_changed()
        common.depends(self.run_button, self.rt is not None, self.missing or "")

    def _source_changed(self):
        from_file = self.source.currentData() == FILE
        common.depends(self.file_row, from_file, "", hide=True, form=self.from_form)
        common.depends(self.frames_row, not from_file, "", hide=True, form=self.from_form)

    def _target_changed(self):
        t = self.target.currentData()
        common.depends(self.bake_mode, t not in (PA_JOINTS, HKX_ONLY), "", hide=True, form=self.to_form)

    def range_from_timeline(self):
        self.start.setValue(cmds.playbackOptions(q=True, minTime=True))
        self.end.setValue(cmds.playbackOptions(q=True, maxTime=True))

    def browse(self):
        p = common.choose_file(self, "Human clip to retarget", "hkx_pa_source", "Havok animation (*.hkx)", self.path.path())
        if p:
            self.path.setText(p)

    def browse_out(self):
        start = self.out_path.path() or common._up_last("hkx_pa_out")
        p, _f = QtWidgets.QFileDialog.getSaveFileName(self, "Power armor clip to write", start, "Havok animation (*.hkx)")
        if p:
            common._up_remember("hkx_pa_out", os.path.dirname(p))
            self.out_path.setText(p)

    # ---- run
    def options(self):
        return self.rt.Options(hand_mode=self.hand_mode.currentData(), feet=self.feet.currentData(),
                               arm_margin_deg=self.margin.value(), leg_ratio=self.leg_ratio.value() or None,
                               twist_mode=self.twist.currentData(), elbow_hinge=self.elbow_hinge.isChecked())

    def run(self):
        if self.rt is None:
            self.log.say(self.missing)
            return None

        def go():
            rt = self.rt
            src_choice = self.source.currentData()
            if src_choice == FILE:
                path = self.path.path()
                if not os.path.isfile(path):
                    self.log.say("Choose the human .hkx first.")
                    return None
                src = rt.load_source(path)
            else:
                src = rt.source_from_human_rig(src_choice, self.start.value(), self.end.value())
            res = rt.retarget(src, self.options())
            self.log.say("Retargeted %d frames (%s)." % (len(res.frames), res.report.get("mode", "third person")))
            t = self.target.currentData()
            out = self.out_path.path()
            if t == HKX_ONLY and not out:
                self.log.say("Choose where to write the .hkx (Also write an HKX), or pick a power armor rig under To.")
                return res
            if t not in (PA_JOINTS, HKX_ONLY):
                if res.skel.first_person:
                    self.log.say("A first person clip has no power armor rig bake; it can be written as an .hkx.")
                else:
                    rep = rt.apply_to_pa_rig(res, t, self.bake_mode.currentData())
                    if rep.get("bone_lengths"):
                        self.log.say(rep["bone_lengths"])
                    self.log.say("Baked on the rig: %s" % json.dumps({g: round(v["max_rotation_deg"], 4)
                                                                     for g, v in rep.get("check", {}).items() if g != "world"}))
            elif t == PA_JOINTS:
                rt.apply_to_pa_skeleton(res, "")
                self.log.say("Keyed the power armor game joints.")
            if out:
                rt.export_hkx(res, out)
                self.log.say("Wrote %s" % out)
            fs = res.report.get("foot_slide", {})
            for s in ("L", "R"):
                if s in fs:
                    self.log.say("Foot %s: planted spans %s, slide %.4f units" % (s, fs[s]["planted_spans"], fs[s]["target_slide"]))
            return res
        return common.guarded(self.log, go)


def create_widget(parent):
    return RetargetPanel(parent)
