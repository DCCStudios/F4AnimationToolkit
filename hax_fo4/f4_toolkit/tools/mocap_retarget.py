"""Mocap retarget panel: FBX mocap onto the FO4 rigs through AdvancedSkeleton's MoCap Matcher.

The work is in maya_fo4.mocap (matcher, calibrate, rootmotion, cleanup, metrics), which scripts can
call directly. The panel needs AdvancedSkeleton (its MoCap Matcher does the transfer) and GUI Maya.
"""
import glob
import os

import maya.cmds as cmds

from .. import common
from ..common import QtWidgets

TOOL = {
    "name": "Mocap retarget",
    "category": "Animation",
    "tooltip": "Bring FBX mocap (UE5, UE4, Mixamo and others) onto the human or power armor rig with AdvancedSkeleton's MoCap Matcher.",
    "order": 30,
}

LAST_FOLDER = "haxFo4MocapLastFolder"
AS_PRESETS = ("Unreal", "Mixamo", "MotionBuilder", "Rokoko", "DeepMotion", "CharacterCreator")


def _mod(name):
    return common.maya_fo4("mocap." + name)


class MocapPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(MocapPanel, self).__init__(parent)
        self.info = None              # source info of the last import in this panel
        self.preset = None
        self.result = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        # ---- source
        self.file_frame, box = common.section("Mocap file")
        self.path = common.PathEdit("file_or_folder", (".fbx",), "Drop an FBX file or a folder of them here, paste a path, or choose")
        self.path.path_set.connect(lambda _p: self.describe())
        box.addWidget(common.row(self.path,
                                 common.button("Choose FBX file...", self.browse_file, "Pick one FBX file"),
                                 common.button("Choose folder...", self.browse_folder, "Pick a folder: Retarget then runs on every FBX in it"),
                                 stretch=False))
        self.src_note = common.note("No file chosen.")
        box.addWidget(self.src_note)
        lay.addWidget(self.file_frame)
        self.first_control = self.path

        # ---- rig and mapping
        frame, box = common.section("Rig and mapping")
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.rig_note = common.note("")
        form.addRow("Retarget onto", self.rig_note)
        self.as_note = common.note("")
        form.addRow("AdvancedSkeleton", common.row(self.as_note, common.button(
            "Locations...", self.edit_locations, "Where AdvancedSkeleton.mel and the rig's tools folder are (saved in your toolkit settings file)"),
            stretch=False))
        items = [("Detect from the joint names", "auto")]
        for name, label, _p in _mod("presets").list_presets():
            items.append((label, name))
        for name in AS_PRESETS:
            items.append(("AdvancedSkeleton preset: %s" % name, "as:" + name))
        self.mapping = common.combo(items, "The joint mapping typed into the MoCap Matcher. Detect picks the preset whose joint names the file has.")
        form.addRow("Mapping", self.mapping)
        box.addWidget(common.row(
            common.button("Show in matcher window", self.show_in_matcher,
                          "Open AdvancedSkeleton's MoCap Matcher with this mapping typed in, to read or edit it"),
            common.button("Save matcher window as preset", self.save_from_matcher,
                          "Save the Side and Joints fields of the open MoCap Matcher window as a preset of your own")))
        lay.addWidget(frame)

        # ---- options
        frame, box = common.section("Options")
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.calibrate = QtWidgets.QCheckBox("Reference pose on frame -1, matched to the rig's build pose")
        self.calibrate.setChecked(True)
        self.calibrate.setToolTip("Keys the source in its rest pose (T pose frame, stored rest or bind pose), turned so every mapped bone "
                                  "points where the rig's bone points, on frame -1, and connects there. Off: the matcher's own step 4 "
                                  "(zero-out) on the first frame, which folds UE skeletons into a line.")
        form.addRow("Source rest pose", self.calibrate)
        self.scale = common.combo([("Leg length of the rig", "legs"), ("No scale", "none")],
                                  "The matcher copies hip and IK positions in the source's units, so the source is scaled first.")
        form.addRow("Scale", self.scale)
        self.align = QtWidgets.QCheckBox("Start at the origin facing +Z")
        self.align.setChecked(True)
        self.align.setToolTip("Places and turns the source so its first frame stands at the origin facing forward, "
                              "as the exporter's alignment to Root expects.\nRig 1.4.0: when Master_M has moved the character, "
                              "the retarget runs with Master_M at rest and the result moves with Master_M, root motion included.")
        form.addRow("Placement", self.align)
        self.arms = common.combo([("FK", "fk"), ("IK", "ik")], "The matcher bakes both. This sets FKIKBlend of the arms after the bake.")
        self.legs = common.combo([("IK", "ik"), ("FK", "fk")], "The matcher bakes both. This sets FKIKBlend of the legs after the bake.")
        form.addRow("Arms", self.arms)
        form.addRow("Legs", self.legs)
        self.root_motion = common.combo([("Auto", "auto"), ("From the source root bone", "source_root"),
                                         ("From the hips on the ground", "hips"), ("None (travel stays on the hips)", "none")],
                                        "Travel onto RootMotion_M, the track the exporter extracts root motion from. Auto: the source "
                                        "root bone when it moves, else the hips when they travel more than 10 units.")
        form.addRow("Root motion", self.root_motion)
        self.keep = QtWidgets.QCheckBox("Keep the source skeleton in a display layer")
        self.keep.setChecked(True)
        self.keep.setToolTip("Needed for Preview, the foot lock from the source and the result numbers. Off deletes it after the bake.")
        form.addRow("Source skeleton", self.keep)
        self.filter = QtWidgets.QCheckBox("Euler filter after the bake")
        self.filter.setChecked(True)
        self.filter.setToolTip("The matcher's bake leaves 360 degree jumps in rotation curves that flip limbs between frames.")
        self.poles = QtWidgets.QCheckBox("Hand and foot first under elbow and knee")
        self.poles.setChecked(True)
        self.poles.setToolTip("The matcher aims IK pole vectors at the first child of the source elbow and knee; UE skeletons list "
                              "twist joints first.")
        self.wrap = QtWidgets.QCheckBox("Fix twist wraps on both arms")
        self.wrap.setChecked(True)
        self.wrap.setToolTip("fo4_rig_tools.fix_twist_wrap over the clip, so twist bones do not jump when a hand turns past 180 degrees")
        form.addRow("Fixes", self.filter)
        form.addRow("", self.poles)
        form.addRow("", self.wrap)
        self.run_button = common.button("Retarget", self.retarget, "Run the MoCap Matcher: connect on frame -1, bake, disconnect, then the fixes",
                                        kind="primary")
        self.run_row = common.flow(
            common.button("Preview the source", self.preview, "Import, scale and place the source and key its reference pose, without touching the rig"),
            self.run_button)
        lay.addWidget(frame)

        # ---- clean-up
        frame, box = common.section("Clean-up")
        box.addWidget(common.row(
            common.button("Lock the feet", self.lock_feet, "Hold each IK foot still over the spans where the source foot is planted"),
            common.button("Put the feet on the floor", self.floor_fix, "Move body and IK feet so the lowest foot point meets the floor"),
            common.button("Report foot slide", self.slide_report, "Print how far each foot moves over the planted spans")))
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.loop_frames = QtWidgets.QSpinBox()
        self.loop_frames.setRange(2, 60)
        self.loop_frames.setValue(8)
        form.addRow("Loop blend frames", common.row(self.loop_frames, common.button("Make it loop", self.make_loop,
                                                                                   "Blend the last frames onto the first pose (travel kept)")))
        self.trim_a = QtWidgets.QSpinBox()
        self.trim_b = QtWidgets.QSpinBox()
        self.trim_to = QtWidgets.QSpinBox()
        for w in (self.trim_a, self.trim_b, self.trim_to):
            w.setRange(-100000, 100000)
        form.addRow("Trim", common.row(self.trim_a, self.trim_b, QtWidgets.QLabel("start at"), self.trim_to,
                                       common.button("Trim the clip", self.trim, "Remove keys outside the range and move it to the new start")))
        self.tol = QtWidgets.QDoubleSpinBox()
        self.tol.setRange(0.0001, 5.0)
        self.tol.setDecimals(4)
        self.tol.setValue(0.01)
        form.addRow("Key reduction", common.row(self.tol, common.button("Reduce keys", self.reduce, "Remove keys the curves do not need"),
                                                common.button("Smooth the curves", self.smooth, "Smooth the baked curves against mocap jitter")))
        lay.addWidget(frame)

        frame, box = common.section("Result")
        self.log = common.LogBox("Mocap retarget", 150)
        box.addWidget(self.log)
        box.addWidget(common.row(common.button("Measure against the source", self.measure,
                                               "Bone directions, end effectors, hips, foot slide, floor, knee and elbow limits, flips")))
        lay.addWidget(frame)
        lay.addWidget(self.run_row)
        lay.addStretch()
        common.pin(self, top=[self.file_frame], bottom=[self.run_row])
        self.refresh_rig()

    # ---------------------------------------------------------------- helpers
    def rig_ns(self):
        """The rig under Working on; refuses (RuntimeError with the reason) when there is none to act on."""
        return common.require_rig() or ""

    def refresh_locations(self):
        ok, text = _mod("matcher").advancedskeleton_status()
        if ok and _mod("matcher").find_rigs() and common.rig_choice()["resolved"]:
            up = common.maya_fo4("user_paths")
            ns = self.rig_ns()
            if up.find_rig_tools(ns) is None:
                text += " " + up.rig_tools_missing_message(ns) + " Without them the twist wrap fix is skipped."
        self.as_note.setText(text)
        return ok

    def edit_locations(self):
        up = common.maya_fo4("user_paths")
        if up.show_locations_dialog(self, ["advanced_skeleton_mel", "rig_tools_folder"]):
            self.refresh_locations()

    def refresh(self):
        self.refresh_rig()

    def refresh_rig(self):
        self.refresh_locations()
        choice = common.rig_choice()
        if not choice["resolved"]:
            self.rig_note.setText(choice["reason"])
            return
        ns = choice["namespace"] or ""
        named = [r for r in common.maya_fo4("rig_utils").rigs() if r["namespace"] == ns]
        if not named:
            self.rig_note.setText("No FO4 rig in the scene. Open FO4_Rig_Final.ma or FO4_PA_Rig_Final.ma.")
            return
        self.rig_note.setText("%s (the rig under Working on)" % named[0]["name"])
        self.rig_note.setToolTip(named[0]["details"])

    def options(self):
        return {"preset": self.mapping.currentData(), "calibrate": self.calibrate.isChecked(),
                "zero_out": not self.calibrate.isChecked(), "scale": self.scale.currentData(),
                "align_start": self.align.isChecked(), "arms": self.arms.currentData(), "legs": self.legs.currentData(),
                "root_motion": self.root_motion.currentData(), "keep_source": self.keep.isChecked(),
                "euler_filter": self.filter.isChecked(), "fix_pole_children": self.poles.isChecked(),
                "fix_twist_wrap": self.wrap.isChecked()}

    def files(self):
        p = self.path.path()
        if os.path.isdir(p):
            return sorted(set(glob.glob(os.path.join(p, "*.fbx")) + glob.glob(os.path.join(p, "*.FBX"))))
        return [p] if p else []

    # ---------------------------------------------------------------- source
    def browse_file(self):
        start = cmds.optionVar(q=LAST_FOLDER) if cmds.optionVar(exists=LAST_FOLDER) else ""
        r = cmds.fileDialog2(fileMode=1, fileFilter="FBX (*.fbx *.FBX)", startingDirectory=start or None, caption="Mocap FBX")
        if r:
            self.path.setText(r[0])
            cmds.optionVar(sv=(LAST_FOLDER, os.path.dirname(r[0])))
            self.describe()

    def browse_folder(self):
        r = cmds.fileDialog2(fileMode=3, caption="Folder of mocap FBX files")
        if r:
            self.path.setText(r[0])
            self.describe()

    def describe(self):
        files = self.files()
        if not files:
            self.src_note.setText("No file chosen.")
            return
        if len(files) > 1:
            self.src_note.setText("%d FBX files in the folder. Retarget runs on each and saves a scene per clip." % len(files))
            return
        fbx = _mod("fbxsource")
        undo = cmds.undoInfo(q=True, state=True)
        cmds.undoInfo(stateWithoutFlush=False)
        try:
            info = fbx.import_fbx(files[0], namespace=fbx.free_namespace("MOCAPPEEK"), quaternion_curves=False)
            self.src_note.setText("%s: %d joints, skeleton %s, frames %g to %g (%d), keys %.3g per second%s" % (
                info["name"], len(info["joints"]), info["preset"] or "not recognised", info["first"], info["last"], info["frames"],
                info["fps"], ", resampled to the scene rate" if info["resampled"] else ""))
            fbx.delete_source(info)
        except Exception as e:
            self.src_note.setText("Cannot use this file: %s" % e)
        finally:
            if undo:
                cmds.undoInfo(stateWithoutFlush=True)

    # ---------------------------------------------------------------- matcher window
    def show_in_matcher(self):
        def run():
            m = _mod("matcher")
            m.ensure_advancedskeleton()
            m.open_matcher(self.rig_ns())
            key = self.mapping.currentData()
            if key == "auto":
                self.log.say("Detect needs a file: pick one and press Retarget, or choose a preset to show.")
                return
            if key.startswith("as:"):
                m.use_as_preset(key[3:])
            else:
                m.set_mapping(_mod("presets").load(key))
            self.log.say("Mapping %s typed into the MoCap Matcher window." % key)
        common.guarded(self.log, run)

    def save_from_matcher(self):
        def run():
            if not cmds.window("asMappingUI", exists=True):
                self.log.say("Open the MoCap Matcher window first (Show in matcher window).")
                return
            r = cmds.promptDialog(title="Save mapping", message="Preset name", button=["Save", "Cancel"], defaultButton="Save",
                                  cancelButton="Cancel", dismissString="Cancel")
            if r != "Save":
                return
            name = cmds.promptDialog(q=True, text=True)
            m = _mod("matcher")
            p = m.read_window_mapping()
            path = _mod("presets").save_user(name, p)
            self.mapping.addItem(name, os.path.basename(path)[4:-5])
            self.log.say("Saved %s" % path)
        common.guarded(self.log, run)

    # ---------------------------------------------------------------- run
    def preview(self):
        def run():
            files = self.files()
            if len(files) != 1:
                self.log.say("Preview works on one file.")
                return
            r = _mod("matcher").preview_fbx(files[0], self.rig_ns(), self.options(), log=self.log.say)
            self.log.say("Source %s placed with scale %.4f, rest from %s. It stands beside the rig; Retarget connects it."
                         % (r["source"]["name"], r["scale"], r["rest_method"]))
        common.guarded(self.log, run)

    def retarget(self):
        def run():
            self.refresh_rig()
            files = self.files()
            if not files:
                self.log.say("Pick a file or a folder first.")
                return
            m = _mod("matcher")
            if len(files) == 1:
                self.result = m.retarget_fbx(files[0], self.rig_ns(), self.options(), log=self.log.say)
                self._report(self.result)
                return
            scene = cmds.file(q=True, sceneName=True)
            if not scene:
                self.log.say("Save the scene first: a batch reopens it for every clip and saves one scene per clip beside it.")
                return
            out_dir = os.path.join(os.path.dirname(scene), "mocap_batch")
            os.makedirs(out_dir, exist_ok=True)
            for f in files:
                cmds.file(scene, open=True, force=True)
                try:
                    r = m.retarget_fbx(f, self.rig_ns(), self.options(), log=self.log.say)
                    path = os.path.join(out_dir, os.path.splitext(os.path.basename(f))[0] + ".ma")
                    cmds.file(rename=path)
                    cmds.file(save=True, type="mayaAscii")
                    self.log.say("saved %s" % path)
                except Exception as e:
                    self.log.say("%s failed: %s" % (os.path.basename(f), e))
            cmds.file(scene, open=True, force=True)
        common.guarded(self.log, run)

    def _report(self, r):
        steps = r.get("steps") or []
        bad = [s for s in steps if not s[1]]
        self.log.say("%s: %d steps, %d failed. Controls baked: %d. Frames %g to %g. Scale %.4f. Rest: %s." % (
            r.get("source", {}).get("name"), len(steps), len(bad), len(r.get("connected_controls") or []),
            r["clip_range"][0], r["clip_range"][1], r["scale"], r.get("rest_method")))
        rm = r.get("root_motion") or {}
        if rm:
            self.log.say("Root motion: %s, travel %.1f units." % (rm.get("mode"), rm.get("travel", 0.0)))
        self.trim_a.setValue(int(r["clip_range"][0]))
        self.trim_b.setValue(int(r["clip_range"][1]))
        self.trim_to.setValue(0)

    def _need_result(self):
        if not self.result or not self.result.get("_info"):
            self.log.say("Run Retarget in this panel first.")
            return False
        return True

    # ---------------------------------------------------------------- clean-up
    def lock_feet(self):
        def run():
            if not self._need_result():
                return
            c = _mod("cleanup")
            first, last = self.result["clip_range"]
            info, preset = self.result["_info"], self.result["_preset"]
            spans = {}
            for s in ("L", "R"):
                src = _mod("presets").source_name(preset, "Ankle_" + s, info["namespace"])
                node = src if (src and cmds.objExists(src)) else (self.rig_ns() + "IKLeg_" + s)
                spans[s] = c.planted_spans(node, first, last)
            res = c.lock_feet(self.rig_ns(), spans)
            self.log.say("Feet locked over %s; largest correction %s units." % (
                {k: len(v) for k, v in spans.items()}, {k: round(v, 3) for k, v in res.items()}))
        common.guarded(self.log, run)

    def floor_fix(self):
        def run():
            first, last = cmds.playbackOptions(q=True, min=True), cmds.playbackOptions(q=True, max=True)
            c = _mod("cleanup")
            nodes = []
            if self.result and self.result.get("_info"):
                info, preset = self.result["_info"], self.result["_preset"]
                for role in ("Ankle_L", "Ankle_R", "Toes_L", "Toes_R"):
                    src = _mod("presets").source_name(preset, role, info["namespace"])
                    if src and cmds.objExists(src):
                        nodes.append(src)
            off = c.floor_fix(self.rig_ns(), first, last, source_nodes=nodes or None)
            self.log.say("Floor fix moved the body and feet by %.3f units (%s)." % (
                off, "lowest foot point matched to the source's" if nodes else "lowest foot point to the floor"))
        common.guarded(self.log, run)

    def slide_report(self):
        def run():
            if not self._need_result():
                return
            m = self._measure()
            for s, f in m["feet"].items():
                self.log.say("Foot %s: %d planted spans, slide %.2f units (source %.2f), lowest %.2f units below rest (source %.2f)."
                             % (s, len(f["planted_spans"]), f["tgt_slide"], f["src_slide"], f["tgt_below_rest"], f["src_below_rest"]))
        common.guarded(self.log, run)

    def make_loop(self):
        def run():
            first, last = cmds.playbackOptions(q=True, min=True), cmds.playbackOptions(q=True, max=True)
            n = _mod("cleanup").make_loop(self.rig_ns(), first, last, self.loop_frames.value())
            self.log.say("Loop: %d curves blended over the last %d frames." % (n, self.loop_frames.value()))
        common.guarded(self.log, run)

    def trim(self):
        def run():
            a, b = _mod("cleanup").trim(self.rig_ns(), self.trim_a.value(), self.trim_b.value(), self.trim_to.value())
            self.log.say("Trimmed: the clip now runs from %g to %g." % (a, b))
        common.guarded(self.log, run)

    def reduce(self):
        def run():
            before, after = _mod("cleanup").reduce_keys(self.rig_ns(), self.tol.value())
            self.log.say("Keys: %d before, %d after." % (before, after))
        common.guarded(self.log, run)

    def smooth(self):
        def run():
            n = _mod("cleanup").smooth(self.rig_ns())
            self.log.say("Smoothed %d curves." % n)
        common.guarded(self.log, run)

    # ---------------------------------------------------------------- numbers
    def _measure(self):
        first, last = self.result["clip_range"]
        return _mod("metrics").measure(self.result["_info"], self.result["_preset"], self.rig_ns(), first, last, 0.5)

    def measure(self):
        def run():
            if not self._need_result():
                return
            mt = _mod("metrics")
            m = self._measure()
            s = mt.summary(m)
            ok, reasons = mt.verdict(m)
            self.log.say("Bone direction error: worst segment mean %.1f deg (%s), largest %.1f deg. End effectors: mean %.3f, "
                         "largest %.3f limb lengths. Foot slide %.2f units (source %.2f). Largest half-frame bone turn %.1f deg (%s)."
                         % (s["dir_mean_worst"], s["dir_worst_segment"], s["dir_max"], s["eff_mean"], s["eff_max"], s["slide_max"],
                            s["src_slide_max"], s["flip_max"], s["flip_bone"]))
            self.log.say("PASS" if ok else "FAIL: " + "; ".join(reasons))
        common.guarded(self.log, run)


def create_widget(parent):
    return MocapPanel(parent)
