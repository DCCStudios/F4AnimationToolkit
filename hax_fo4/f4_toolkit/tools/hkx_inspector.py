"""HKX inspector: what is inside an .hkx file, and whether it passes the checks."""
import os

import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtWidgets

TOOL = {
    "name": "HKX inspector",
    "category": "Files",
    "tooltip": "Show what an .hkx file holds (frames, tracks, root motion, events) and verify it.",
    "order": 10,
}

LAST_FOLDER = "haxFo4ImportLastFolder"
BLEND = {0: "0 (normal)", 1: "1 (additive, old form)", 2: "2 (additive)"}


def describe(clip, size=None):
    """Lines of text for a clip read by maya_fo4.hkx_backend."""
    src = clip.get("source", {})
    frames = len(clip["frames"])
    lines = ["Class: %s" % src.get("class", "unknown"),
             "Frames: %d at %g fps, duration %.4f s" % (frames, clip["fps"], clip.get("duration", 0.0)),
             "Tracks: %d, skeleton guess: %s, first bones: %s" % (len(clip["bone_names"]), {"1st": "1st person", "3rd": "3rd person", "pa1st": "power armor 1st person", "pa3rd": "power armor 3rd person"}.get(clip.get("skeleton"), "unknown"),
                                                                   ", ".join(clip["bone_names"][:4])),
             "Binding: skeleton name %s, track to bone list %s" % (clip.get("skeleton_name", ""), "stored" if src.get("identity_binding_stored") else "left out (identity)"),
             "Blend hint: %s" % BLEND.get(clip.get("blend_hint", 0), clip.get("blend_hint")),
             "Containers: %s" % ", ".join(src.get("variants") or [])]
    rm = clip.get("root_motion")
    if rm and rm["samples"]:
        a, b = rm["samples"][0], rm["samples"][-1]
        import math
        lines.append("Reference frame: %d samples, travel (%.3f, %.3f, %.3f), yaw %.2f degrees, up %s, forward %s"
                     % (len(rm["samples"]), b[0] - a[0], b[1] - a[1], b[2] - a[2], math.degrees(b[3] - a[3]),
                        tuple(round(v, 2) for v in rm["up"][:3]), tuple(round(v, 2) for v in rm["forward"][:3])))
    else:
        lines.append("Reference frame: none")
    if clip.get("float_frames"):
        lines.append("Float tracks: %d" % len(clip["float_frames"][0]))
    events = clip.get("annotations") or []
    lines.append("Annotations: %d" % len(events))
    for t, text in events:
        lines.append("    %.4f s (frame %g)  %s" % (t, round(t * clip["fps"], 3), text))
    for track, items in sorted((clip.get("annotation_tracks") or {}).items()):
        lines.append("    track %d: %d more events" % (track, len(items)))
    if size is not None:
        lines.insert(0, "Size: %d bytes" % size)
    return lines


class InspectorPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(InspectorPanel, self).__init__(parent)
        self.backend = common.maya_fo4("hkx_backend")
        self.verify = common.maya_fo4("verify")
        self.clip = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.file_frame, box = common.section("HKX file to look at")
        self.path = common.PathEdit("file", (".hkx",), "Drop an .hkx file here, paste its path, or choose it")
        self.path.path_set.connect(lambda _p: self.inspect())
        box.addWidget(common.row(self.path, common.button("Choose HKX file...", self.browse, "Pick the .hkx file to look at"), stretch=False))
        lay.addWidget(self.file_frame)
        frame, box = common.section("What the file holds")
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setReadOnly(True)
        common.sized(self.text, "setMinimumHeight", 260)
        box.addWidget(self.text)
        lay.addWidget(frame)
        frame, box = common.section("Verify result")
        self.previewer = QtWidgets.QCheckBox("Also run the FO4 Animation Previewer check")
        self.verify_button = common.button("Verify the file", self.run_verify,
                                           "Parse, decode and rewrite the file, and compare the rewrite byte for byte", "primary")
        self.run_button = self.verify_button
        self.result = QtWidgets.QLabel("Not verified yet.")
        self.result.setWordWrap(True)
        box.addWidget(self.result)
        lay.addWidget(frame)
        self.run_row = common.flow(self.verify_button, self.previewer)
        lay.addWidget(self.run_row)
        self.first_control = self.path
        common.pin(self, top=[self.file_frame], bottom=[self.run_row])
        self.refresh()

    def refresh(self):
        script = self.verify.default_previewer_script()
        have = self.verify.previewer_available(script) and os.path.isdir(os.path.join(os.path.dirname(os.path.dirname(script)), "work", "previewer"))
        if not have:
            self.previewer.setChecked(False)
        self.previewer.setProperty("f4Tip", "Runs tools\\verify_hkx.ps1 against the private previewer copy. Takes up to a few minutes.")
        common.depends(self.previewer, bool(have),
                       "Not available: set FO4_PREVIEWER_SCRIPT to the project's tools\\verify_hkx.ps1 (it needs the "
                       "previewer copy in work\\previewer)." if not script else
                       "Not available: the wrapper %s or its previewer copy is not on this machine." % script)

    def browse(self):
        path = common.choose_file(self, "HKX file to look at", "hkx_inspect", "Havok animation (*.hkx)", self.path.path())
        if path:
            self.set_path(path)

    def set_path(self, path):
        self.path.setText(path)
        self.inspect()

    def inspect(self):
        path = self.path.path()
        self.clip = None
        self._result("Not verified yet.", None)
        if not os.path.isfile(path):
            self.text.setPlainText("File not found." if path else "")
            return False
        try:
            self.clip = self.backend.read_clip(path)
            self.text.setPlainText("\n".join(describe(self.clip, os.path.getsize(path))))
            return True
        except Exception as e:
            self.text.setPlainText("Cannot read this file as a Fallout 4 animation:\n%s" % e)
            return False

    def _result(self, text, passed):
        self.result.setText(text)
        self.result.setProperty("f4", {True: "good", False: "bad"}.get(passed, "note"))
        self.result.style().unpolish(self.result)
        self.result.style().polish(self.result)

    def run_verify(self):
        path = self.path.path()
        if not os.path.isfile(path):
            self._result("Pick an existing .hkx file first.", None)
            return None
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            lines = []
            try:
                problems = self.verify.structural(path)
            except Exception as e:
                problems = ["the file could not be parsed: %s" % e]
            passed = not problems
            lines.append("Structural check: %s" % ("PASS (parsed, every frame decoded, rewrite is byte identical)" if passed
                                                   else "FAIL\n  " + "\n  ".join(str(p) for p in problems[:8])))
            if self.previewer.isChecked() and self.previewer.isEnabled():
                kind = (self.clip or {}).get("skeleton") or "3rd"
                ok, out = self.verify.previewer(path, self.verify.game_path_for(path, kind))
                if ok is None:
                    lines.append("Previewer check: not run. %s" % out)
                else:
                    passed = passed and bool(ok)
                    lines.append("Previewer check: %s\n  %s" % ("PASS" if ok else "FAIL", "\n  ".join(out.splitlines()[:10])))
            self._result("\n".join(lines), passed)
            return passed
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()


def create_widget(parent):
    return InspectorPanel(parent)
