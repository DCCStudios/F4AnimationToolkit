"""Rig utilities. Every name is read from the rig. A control whose attribute is missing is disabled and says why."""
import os

import maya.cmds as cmds

from .. import common
from ..common import QtWidgets

TOOL = {
    "name": "Rig utilities",
    "category": "Rig",
    "tooltip": "Reset pose or reset to rig defaults, FK/IK switch with match, first person view, meshes, outfit, hair colour, "
               "visibility, foot lock and autotwist switches, AS Control Panel.",
    "order": 10,
}


class RigPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(RigPanel, self).__init__(parent)
        self.ru = common.maya_fo4("rig_utils")
        self.fkik = common.maya_fo4("fkik")
        self.importer = common.maya_fo4("importer")
        self.rig_reference = common.maya_fo4("rig_reference")
        self.toggles = []           # (checkbox, plug)
        self._building = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        frame, box = common.section("Character")
        self.status = common.note("")
        self.repair_button = common.button("Repair rig reference", self.repair_reference,
                                           "Load the FO4 rig references of this scene that did not resolve, from the rig folder, through "
                                           "$FO4RIG_ROOT, keeping your animation (fo4rig_root.repair_rig_references)")
        self.reread_button = common.button("Read the rig again", self.refresh, "Read the rig under Working on and its manifest again")
        box.addWidget(common.row(self.reread_button, self.repair_button))
        box.addWidget(self.status)
        lay.addWidget(frame)
        self.first_control = self.reread_button

        frame, box = common.section("Pose and selection")
        self.reset_sel = common.button("Reset selected controls", self.reset_selected,
                                       "Put every channel of the selected controls back to the rig's default (from the rig manifest)")
        self.reset_all = common.button("Reset pose (all controls)", self.reset_everything,
                                       "Put every control of the rig back to the rig's default pose. The FK/IK mode of each limb, the "
                                       "space switches, the view settings and Master_M (where the character stands) stay as they are, and "
                                       "so do bone lengths from an imported clip (the log names them).")
        self.reset_defaults = common.button("Reset to rig defaults", self.reset_rig_defaults,
                                            "Everything back as the rig file opens: pose, FK/IK blends (arms and legs IK, spine FK on rig "
                                            "1.4.0), space switches, view and mesh settings, Master_M, and bone lengths from an imported clip "
                                            "(Bone Offset back to zero). One undo step.")
        self.sel_ctrls = common.button("Select all controls", self.select_controls, "Select the members of the rig's ControlSet")
        self.sel_joints = common.button("Select export joints", self.select_joints, "Select the game joints in HKX bone order")
        self.check_button = common.button("Check the rig against its manifest", self.check_manifest,
                                          "List controls, attributes and rotate orders that differ from the rig's interface manifest")
        box.addWidget(common.row(self.reset_sel, self.reset_all, self.reset_defaults))
        box.addWidget(common.row(self.sel_ctrls, self.sel_joints))
        box.addWidget(common.row(self.check_button))
        box.addWidget(common.note("Rig 1.4.0: move Master_M to place a character with its root; Main offsets the body over a fixed root."))
        lay.addWidget(frame)

        # Zero pose groups (maya_fo4.zero_pose; human rig 2.2.8, power armor 2.2.6-pa).
        frame, box = common.section("Zero pose")
        self.zp_note = common.note("")
        self.zp_here = common.button("Zero here", self.zero_pose_here,
                                     "The selected controls read zero on the current frame, in the pose they have there, and their rotate\n"
                                     "channels become the object's own axes there (no gimbal lock). The pose goes into the control's zero\n"
                                     "pose group (Zero<Control>); nothing moves on any frame. A control with keys is done over its whole\n"
                                     "animation, or over the playback range with the box below; frames between far apart keys get keys\n"
                                     "where the motion would otherwise change, and the log says how many. The frame is recorded on the group.\n"
                                     "For the weapon controls, the anim object controls and the IK hands. One undo step.")
        self.zp_back = common.button("Put back", self.zero_pose_back,
                                     "The opposite: the group of each selected control goes back to zero and the pose is on the\n"
                                     "control again. Nothing moves. One undo step.")
        self.zp_scene = common.button("Zero the whole scene", self.zero_pose_scene,
                                      "For a scene animated before the rig had the groups: every weapon control, anim object control and\n"
                                      "IK hand is zeroed on each imported clip's reference frame: the first frame, unless another frame of\n"
                                      "the clip (or the rest frame) leaves clearly fewer frames near gimbal lock (the log names those), the\n"
                                      "same choice the import makes. The game bones keep their pose on every frame. One undo step.")
        self.zp_select = common.button("Select the groups", self.zero_pose_select,
                                       "Select the zero pose groups of the selected controls (all of the rig's with nothing selected), to\n"
                                       "look at or edit what they hold. Editing a group moves its control.")
        self.zp_range = QtWidgets.QCheckBox("Only the playback range")
        self.zp_range.setToolTip("Zero here and Put back work on the frames of the playback range only. The group is then keyed with\n"
                                 "stepped keys, so the frames outside the range keep what they had.")
        self.zp_every = QtWidgets.QCheckBox("Key every frame")
        self.zp_every.setToolTip("Key every frame of the range first. Without it the existing keys are rewritten and only the frames\n"
                                 "between them whose pose would change get keys (on the channels that need them): the motion is the\n"
                                 "same on every frame either way.")
        box.addWidget(self.zp_note)
        box.addWidget(common.row(self.zp_here, self.zp_back, self.zp_scene, self.zp_select))
        box.addWidget(common.row(self.zp_range, self.zp_every))
        lay.addWidget(frame)

        frame, box = common.section("FK/IK switch with match")
        self.limb_box = QtWidgets.QVBoxLayout()
        box.addLayout(self.limb_box)
        self.key_switch = QtWidgets.QCheckBox("Key the switch on the current frame")
        self.key_switch.setChecked(True)
        self.key_switch.setToolTip("Keys the switch on this frame only: the FK/IK blend steps there and back on the next frame, and the\n"
                                   "matched controls get hold keys before and after, so the other frames keep their pose.\n"
                                   "Unticked on a blend that has keys, the switch is lost at the next time change.")
        box.addWidget(self.key_switch)
        box.addWidget(common.note("The match keeps the game bones where they are. Legs match exactly in both directions, arms to FK "
                                  "exactly. An arm switched to IK keeps the hand and the elbow, and the IK chain sets the roll of "
                                  "the upper arm and forearm."))
        lay.addWidget(frame)

        frame, box = common.section("First person view")
        self.fp_button = common.button("Look through first person camera", lambda: self.look(True),
                                       "Point the active viewport at the rig's first person camera")
        self.persp_button = common.button("Look through perspective", lambda: self.look(None), "Point the active viewport at the perspective camera")
        box.addWidget(common.row(self.fp_button, self.persp_button))
        self.steer_button = QtWidgets.QCheckBox("Alt navigation steers the first person camera")
        self.steer_button.setToolTip("On: with Camera_M selected, Maya's own navigation moves FirstPersonCam. Alt + left drag turns the\n"
                                     "view about the eye, Alt + middle drag moves it sideways, Alt + right drag moves it forward. When you let\n"
                                     "go of the mouse, the move goes onto Camera_M (Auto Key keys it as it keys any control), and one undo\n"
                                     "puts the camera back. With Camera_M not selected, or this off, the camera does not move.\n"
                                     "Needs human rig 2.2.11 or power armor rig 2.2.9-pa or later. Remembered between sessions.")
        self.steer_button.toggled.connect(self.toggle_steer)
        self.steer_key = common.button("Key camera", self.key_camera, "Key Camera_M's translate and rotate on this frame")
        box.addWidget(common.row(self.steer_button, self.steer_key))
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.mesh_mode = QtWidgets.QComboBox()
        self.mesh_mode.setToolTip("View_M.meshMode: which meshes show. FirstPerson shows only the first person arms, as the game draws them.")
        self.mesh_mode.currentIndexChanged.connect(self._mesh_mode_changed)
        form.addRow("Mesh mode", self.mesh_mode)
        self.fov = QtWidgets.QDoubleSpinBox()
        self.fov.setRange(5.0, 170.0)
        self.fov.setDecimals(1)
        self.fov.setToolTip("View_M.fov: the game's first person FOV, the horizontal angle of a 16:9 picture")
        self.fov.valueChanged.connect(lambda v: self._set_view("fov", v))
        self.fov_shown = QtWidgets.QLabel("")
        form.addRow("FOV", common.row(self.fov, self.fov_shown))
        self.sighted = QtWidgets.QDoubleSpinBox()
        self.sighted.setRange(0.0, 1.0)
        self.sighted.setSingleStep(0.25)
        self.sighted.setDecimals(2)
        self.sighted.setToolTip("View_M.sightedBlend: preview of aiming down sights. Moves the eye by the zoom offset times this. Never exported.")
        self.sighted.valueChanged.connect(lambda v: self._set_view("sightedBlend", v))
        self.zoom = []
        for axis in "XYZ":
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(-50.0, 50.0)
            s.setDecimals(2)
            s.setSingleStep(0.05)
            s.setToolTip("View_M.zoomOffset%s: eye offset when sighted (x right, y forward, z up)" % axis)
            s.valueChanged.connect(lambda v, a=axis: self._set_view("zoomOffset" + a, v))
            self.zoom.append(s)
        form.addRow("Sighted preview", self.sighted)
        form.addRow("Zoom offset X Y Z", common.row(*self.zoom))
        lay.addWidget(frame)

        frame, box = common.section("Meshes, weapon rest, environment")
        self.mesh_button = common.button("Body mesh", self.toggle_mesh, "Switch between the male and the female meshes (View_M.bodyMesh)")
        self.pipboy_button = common.button("Pip-Boy", self.toggle_pipboy, "Show or hide the worn Pip-Boy (View_M.pipboy)")
        self.hair_button = common.button("Hair", self.toggle_hair, "Show or hide the default hair (View_M.hair, rig 1.3.0)")
        self.rest_button = common.button("Weapon rest", self.toggle_rest, "Switch what zero means on the weapon part controls: third or first person rest pose")
        box.addWidget(common.row(self.mesh_button, self.pipboy_button, self.hair_button, self.rest_button))
        look = QtWidgets.QFormLayout()
        box.addLayout(look)
        self.outfit = QtWidgets.QComboBox()
        self.outfit.setToolTip("View_M.outfit (rig 1.4.0): the clothes shown. The entries are read from the rig.")
        self.outfit.currentIndexChanged.connect(lambda i: self._enum_changed("outfit_plug", self.outfit, "Outfit", i))
        look.addRow("Outfit", self.outfit)
        self.hair_color = QtWidgets.QComboBox()
        self.hair_color.setToolTip("View_M.hairColor (rig 1.4.0): one of the game's hair colours. The entries are read from the rig.")
        self.hair_color.currentIndexChanged.connect(lambda i: self._enum_changed("hair_color_plug", self.hair_color, "Hair colour", i))
        look.addRow("Hair colour", self.hair_color)
        self.ao_box = QtWidgets.QCheckBox("Show the AnimObject controls")
        self.ao_box.setToolTip("View_M.animObjectControls (rig 1.4.0): show or hide the curves of the eight AnimObject controls. "
                               "Hidden controls stay keyed and selectable. An import that moves AnimObject bones, or a prop "
                               "attached to one, shows them.")
        self.ao_box.toggled.connect(self.set_anim_objects)
        box.addWidget(self.ao_box)
        # Rig 2.2.0: View_M.camTargetControl shows or hides the Cam Target control (entries read from the rig); the row
        # is hidden on rigs without it.
        self.cam_target = QtWidgets.QComboBox()
        self.cam_target.setToolTip("View_M.camTargetControl (rig 2.2.0): show or hide the Cam Target control, the third person "
                                   "camera's aim. An import whose clip moves CamTarget shows it.")
        self.cam_target.currentIndexChanged.connect(lambda i: self._enum_changed("cam_target_plug", self.cam_target, "Cam Target control", i))
        self.cam_target_row = common.row(QtWidgets.QLabel("Cam Target control"), self.cam_target, stretch=False)
        box.addWidget(self.cam_target_row)
        self.env_box = QtWidgets.QCheckBox("Show the environment (floor and space markers)")
        self.env_box.toggled.connect(self.set_environment)
        box.addWidget(self.env_box)
        self.vis_box = QtWidgets.QGridLayout()
        box.addLayout(self.vis_box)
        lay.addWidget(frame)

        frame, box = common.section("Foot lock and automatic twist")
        self.leg_box = QtWidgets.QGridLayout()
        box.addLayout(self.leg_box)
        box.addWidget(common.note("Foot lock (on IK legs) puts the game foot on the IK ankle with the game leg's own lengths. "
                                  "Automatic twist computes the arm twist bones from the hand and the upper arm."))
        self.twist_box = QtWidgets.QGridLayout()
        box.addLayout(self.twist_box)
        self.wrap_button = common.button("Fix twist wrap", self.fix_wrap,
                                         "Where the hand turns past 180 degrees against the forearm (or the upper arm against the collarbone), "
                                         "key the twist rings so the twist bones carry on instead of jumping. Both arms, over the playback range. "
                                         "One undo step. fo4_rig_tools.fix_twist_wrap")
        self.unwrap_button = common.button("Remove twist wrap fix", self.remove_wrap, "Take back what Fix twist wrap wrote on both arms")
        box.addWidget(common.row(self.wrap_button, self.unwrap_button))
        lay.addWidget(frame)
        frame, box = common.section("AdvancedSkeleton tools made safe for the FO4 controls")
        box.addWidget(common.note("AdvancedSkeleton's own mirror copies the twist ring offsets with the wrong sign and misplaces the "
                                  "FO4 centre controls, and its Rebuild works from the fit scene beside the rig. These run the rig's "
                                  "own versions (fo4_rig_tools)."))
        self.mirror_r2l = common.button("Mirror pose R to L", lambda: self.rig_tool("mirror_pose", "R2L"), "fo4_rig_tools.mirror_pose(\"R2L\")")
        self.mirror_l2r = common.button("Mirror pose L to R", lambda: self.rig_tool("mirror_pose", "L2R"), "fo4_rig_tools.mirror_pose(\"L2R\")")
        self.mirror_swap = common.button("Swap left and right", lambda: self.rig_tool("mirror_pose", "swap"),
                                         "Swap the pose of the left and right sides (fo4_rig_tools.mirror_pose(\"swap\"))")
        box.addWidget(common.row(self.mirror_r2l, self.mirror_l2r, self.mirror_swap))
        self.convert_button = common.button("Convert scene to this rig", self.convert_axes,
                                            "Re-key animation made on an older rig for this one, in the order the rig needs: control axes "
                                            "(fo4_rig_tools.convert_scene_axes), then IK hand and foot spaces (convert_scene_spaces, rig "
                                            "2.2.0), so the game joints keep their pose and motion. Only when the rig says the scene "
                                            "needs it; each step refuses a second run.")
        self.axes_note = common.note("")
        box.addWidget(common.row(self.convert_button))
        box.addWidget(self.axes_note)
        # A scene made on a rig whose controls did not follow bone lengths, on a rig whose controls do: limbs imported
        # in IK with an offset changed pose. The note says which; the button is the animator's word that the scene is right.
        self.old_ik_note = common.note("")
        self.old_ik_note.setVisible(False)
        self.old_ik_button = common.button("I have checked this scene", self.mark_old_ik_checked,
                                           "Stops the warning about limbs imported in IK with bone lengths on an older rig, for "
                                           "this character in this scene, here and in every export. Press it after importing "
                                           "the clip again or fixing the IK controls by hand. It changes no animation.")
        self.old_ik_button.setVisible(False)
        box.addWidget(self.old_ik_note)
        box.addWidget(common.row(self.old_ik_button))
        self.dyn_button = common.button("Add dynamics to the selected controls", lambda: self.rig_tool("as_dyn_add"),
                                        "fo4_rig_tools.as_dyn_add: AdvancedSkeleton dynamics on the selected FO4 controls")
        self.selector_button = common.button("FO4 control picker", self.show_selector,
                                             "AdvancedSkeleton's Picker (the rig's own fo4 tab) when AdvancedSkeleton is loaded, else "
                                             "fo4_selector.show(), a picker page for the FO4 controls")
        self.panel_button = common.button("AdvancedSkeleton Control Panel", self.show_control_panel,
                                          "AdvancedSkeleton's Control Panel with the rig's own FO4 layout (Panel3D, rig 1.4.0): selection, "
                                          "spaces, FK/IK, view. Needs AdvancedSkeleton loaded in this session.")
        box.addWidget(common.row(self.dyn_button, self.selector_button, self.panel_button))
        self.fit_button = common.button("Open the fit scene", lambda: self.rig_tool("open_fit_scene"),
                                        "fo4_rig_tools.open_fit_scene(): FO4_Rig_Fit.ma beside the rig, where AdvancedSkeleton's fit and rebuild run")
        self.rebuild_button = common.button("Rebuild the rig from the fit", self.rebuild_from_fit,
                                            "fo4_rig_tools.rebuild_rig_from_fit(promote=False): builds a new rig from the fit scene into staging")
        box.addWidget(common.row(self.fit_button, self.rebuild_button))
        lay.addWidget(frame)
        self.log = common.LogBox("FO4 Rig", 70)
        lay.addWidget(self.log)
        self.refresh()

    NO_RIG = "__no_rig_chosen__"     # a namespace no node has: with no rig to act on, every lookup finds nothing

    def namespace(self):
        """The rig under Working on. With none to act on, a namespace no node has, so every control that needs the rig is
        off and says why (never a rig picked by this panel itself)."""
        choice = common.rig_choice()
        return choice["namespace"] if choice["resolved"] else self.NO_RIG

    def refresh(self):
        self.rebuild()

    def refresh_old_ik(self, ns):
        """The old rig IK warning for the working rig (bone_offsets.old_rig_ik_warning), shown only when there is one."""
        try:
            text = common.maya_fo4("bone_offsets").old_rig_ik_warning(ns)
        except Exception:
            text = ""
        self.old_ik_note.setText(("WARNING. " + text) if text else "")
        self.old_ik_note.setVisible(bool(text))
        self.old_ik_button.setVisible(bool(text))
        return text

    # ----------------------------------------------------------------- zero pose

    def refresh_zero_pose(self, ns):
        """What the working rig's zero pose groups hold, or why the buttons are off."""
        try:
            zp = common.maya_fo4("zero_pose")
            ok = zp.supported(ns) if ns != self.NO_RIG else False
            why = "" if ok else (zp.unsupported_message(ns) if ns != self.NO_RIG else "")
            for w in (self.zp_here, self.zp_back, self.zp_scene, self.zp_select, self.zp_range, self.zp_every):
                self._enable(w, ok, why)
            if not ok:
                text = why
            else:
                rows = [r for r in zp.status(ns) if r["holds"]]
                near = zp.candidates(ns)
                text = ("%d of the rig's zero pose groups hold a pose: %s." % (len(rows), ", ".join(
                    r["control"] + (" (keyed)" if r["keyed"] else "") for r in rows[:6]) + (" and %d more" % (len(rows) - 6) if len(rows) > 6 else ""))
                        if rows else "No zero pose group holds a pose: every control reads its rest frame.")
                if near:
                    text += (" Zeroing would take these off gimbal lock (rotate channels fight each other): %s. Go to that frame, "
                             "select them and press Zero here, or press Zero the whole scene." % ", ".join(
                                 "%s %d frame(s), %d %s" % (n[0], n[1], n[2], "in its rest frame (Put back)" if n[3] is None
                                                            else "zeroed on frame %g" % n[3]) for n in near[:5]))
            self.zp_note.setText(text)
            return text
        except Exception as e:
            self.zp_note.setText("Zero pose: %s" % e)
            return ""

    def _zero_pose_selection(self, zp):
        sel = cmds.ls(selection=True, long=True, type="transform") or []
        have = [c for c in sel if zp.holder_of(c)]
        rest = [c.split("|")[-1] for c in sel if c not in have]
        return have, rest

    def _zero_pose_span(self):
        if self.zp_range.isChecked():
            return float(cmds.playbackOptions(query=True, minTime=True)), float(cmds.playbackOptions(query=True, maxTime=True))
        return None, None

    def _zero_pose_run(self, fn):
        zp = common.maya_fo4("zero_pose")
        have, rest = self._zero_pose_selection(zp)
        if not have:
            self.log.say("Select weapon controls, anim object controls or IK hand controls first%s."
                         % ((": %s have no zero pose group" % ", ".join(rest[:5])) if rest else ""))
            return
        start, end = self._zero_pose_span()
        rep = common.guarded(self.log, lambda: fn(zp, have, start, end))
        if rep:
            self.log.say(rep["line"])
            for name, why in rep.get("failed", []):
                self.log.say("Not done: %s" % why)
        if rest:
            self.log.say("No zero pose group, left alone: %s." % ", ".join(rest[:8]))
        self.refresh_zero_pose(self.namespace())

    def zero_pose_here(self):
        self._zero_pose_run(lambda zp, have, s, e: zp.zero_here(have, s, e, frame=cmds.currentTime(query=True),
                                                                every_frame=self.zp_every.isChecked()))
        self._warn_worse_reference()

    def _warn_worse_reference(self):
        """After Zero here: name the controls where the current frame leaves clearly more frames near gimbal lock than the
        best keyed frame of their animation (the frame an import picks), with that frame, so the choice is not undone
        without the animator knowing."""
        try:
            zp = common.maya_fo4("zero_pose")
            sel = set(zp._bare(n) for n in (cmds.ls(selection=True) or []))
            start, end = self._zero_pose_span()
            for c, _h in sorted(zp.holders(self.namespace()).items()):
                if zp._bare(c) not in sel:
                    continue
                times = zp._key_times(c, start, end) if start is not None else zp._key_times(c)
                if not times:
                    continue
                now = zp.near_frames(c, [zp._local(c, t) for t in times])
                ch = zp.reference_choice(c, start, end) if start is not None else zp.reference_choice(c)
                best_n, best_f = ch["best"][1], ch["best"][0]
                if now >= best_n + ch["margin"]:
                    self.log.say("Note: %s zeroed on this frame has %d frame(s) near gimbal lock; zeroed on frame %g it has %d. "
                                 "Use Put back, go to frame %g and press Zero here, if you want that."
                                 % (zp._bare(c), now, best_f, best_n, best_f))
        except Exception as e:
            self.log.say("Note: the gimbal lock comparison after Zero here was not made (%s)." % e)

    def zero_pose_back(self):
        self._zero_pose_run(lambda zp, have, s, e: zp.clear(have, s, e, every_frame=self.zp_every.isChecked()))

    def zero_pose_scene(self):
        ns = self.namespace()
        rep = common.guarded(self.log, lambda: common.maya_fo4("zero_pose").convert_scene(ns, every_frame=self.zp_every.isChecked()))
        if rep:
            self.log.say(rep["line"])
        self.refresh_zero_pose(ns)

    def zero_pose_select(self):
        zp = common.maya_fo4("zero_pose")
        have, _rest = self._zero_pose_selection(zp)
        groups = [zp.holder_of(c) for c in have] or sorted(zp.holders(self.namespace()).values())
        if groups:
            cmds.select(groups, replace=True)
            self.log.say("Selected %d zero pose group(s). Editing one moves its control; Put back empties it." % len(groups))

    def mark_old_ik_checked(self):
        ns = self.namespace()
        if ns == self.NO_RIG:
            return
        if common.guarded(self.log, lambda: common.maya_fo4("bone_offsets").mark_old_rig_ik_checked(ns)):
            self.log.say("Marked as checked: the warning about limbs imported in IK with bone lengths on an older rig is off for "
                         "this character. No animation was changed.")
        self.refresh_old_ik(ns)

    @staticmethod
    def _clear(layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _enable(self, widget, plug_or_flag, why):
        """On when the rig has what the control needs; off with a tooltip that says why (the header's reason when there
        is no rig to act on at all)."""
        choice = common.rig_choice()
        common.depends(widget, bool(plug_or_flag), why if choice["resolved"] else choice["reason"])

    def rebuild(self):
        self._building = True
        try:
            self._rebuild()
        finally:
            self._building = False

    def _rebuild(self):
        ns = self.namespace()
        main = self.ru.main_node(ns)
        controls = self.ru.all_controls(ns)
        joints = self.ru.export_joints(ns)
        manifest = self.ru.manifest_path(ns)
        choice = common.rig_choice()
        named = [r["name"] for r in self.ru.rigs() if r["namespace"] == ns]
        self.status.setText(("%s: %d controls, %d export joints. Manifest: %s." % (named[0] if named else "The rig", len(controls), len(joints),
                                                                                manifest.replace("\\", "/").split("/")[-1] if manifest else "not found, defaults come from the attributes"))
                            if main else choice["reason"] + " Buttons that need a rig are off." if not choice["resolved"] else
                            "No rig in this scene (no node named Main). Open the FO4 rig. Buttons that need it are off.")
        for b in (self.reset_all, self.sel_ctrls):
            self._enable(b, controls, "Needs the rig's ControlSet, which this scene does not have.")
        self._enable(self.reset_defaults, manifest, "Needs the rig's manifest file, which holds the rig defaults.")
        self._enable(self.reset_sel, main, "Needs the rig.")
        self._enable(self.sel_joints, joints, "This scene has no game joints.")
        self._enable(self.check_button, manifest, "The rig's manifest file was not found next to the rig file.")
        # limbs
        self._clear(self.limb_box)
        try:
            state = self.fkik.limb_state(namespace=ns)
        except Exception:
            state = {}
        self.limb_labels = {}
        for limb in self.importer.LIMBS:
            label = QtWidgets.QLabel("%s: %s" % (self.importer.LIMB_LABELS[limb], state[limb].upper() if limb in state else "not on this rig"))
            common.sized(label, "setMinimumWidth", 110)
            name = self.importer.LIMB_LABELS[limb]
            to_fk = common.button("%s to FK" % name, lambda l=limb: self.switch(l, "fk"),
                                  "Switch the %s to FK and match the FK controls to the pose" % name.lower())
            to_ik = common.button("%s to IK" % name, lambda l=limb: self.switch(l, "ik"),
                                  "Switch the %s to IK and match the IK controls to the pose" % name.lower())
            for b in (to_fk, to_ik):
                self._enable(b, limb in state, "This rig has no FK/IK switch for this limb.")
            self.limb_labels[limb] = label
            self.limb_box.addWidget(common.row(label, to_fk, to_ik))
        # view
        self.fp_camera = self.ru.camera(ns, True)
        self._enable(self.fp_button, self.fp_camera, "This rig has no first person camera. It comes with rig revision 4.")
        common.depends(self.persp_button, cmds.objExists("persp"), "This scene has no perspective camera (persp).")
        camera_steer = common.maya_fo4("camera_steer")
        steer_ok = bool(self.fp_camera) and cmds.objExists(self._ns_name(ns, camera_steer.CONTROL))
        self._enable(self.steer_button, steer_ok, "This rig has no first person camera control (Camera_M).")
        self._enable(self.steer_key, steer_ok, "This rig has no first person camera control (Camera_M).")
        self.steer_button.blockSignals(True)
        self.steer_button.setChecked(camera_steer.auto_enabled())
        self.steer_button.blockSignals(False)
        self.mode_plug = self.ru.view_plug(ns, self.ru.MESH_MODE_ATTR)
        self.mesh_mode.blockSignals(True)
        self.mesh_mode.clear()
        if self.mode_plug:
            for i, name in enumerate(self.ru.view_table(ns).get("mesh_modes") or self.ru.enum_names(self.mode_plug)):
                self.mesh_mode.addItem(name, i)
            self.mesh_mode.setCurrentIndex(int(cmds.getAttr(self.mode_plug)))
        self.mesh_mode.blockSignals(False)
        self._enable(self.mesh_mode, self.mode_plug, "This rig has no View_M.meshMode (rig revision 4 adds it).")
        for widget, attr in ((self.fov, "fov"), (self.sighted, "sightedBlend")) + tuple(zip(self.zoom, ("zoomOffsetX", "zoomOffsetY", "zoomOffsetZ"))):
            p = self.ru.view_plug(ns, attr)
            widget.blockSignals(True)
            if p:
                widget.setValue(float(cmds.getAttr(p)))
            widget.blockSignals(False)
            self._enable(widget, p, "This rig has no View_M.%s (rig revision 4 adds it)." % attr)
        self._show_fov()
        tools = self.importer.rig_tools_module()
        for b, name in ((self.wrap_button, "fix_twist_wrap"), (self.unwrap_button, "remove_twist_wrap_fix")):
            self._enable(b, tools is not None and hasattr(tools, name),
                         "Needs fo4_rig_tools.%s from the rig's tools folder (rig revision 5). Set FO4_RIG_TOOLS to that folder." % name)
        # meshes, rest, environment
        self.mesh_plug = self.ru.mesh_plug(ns, "bodyMesh")
        self._enable(self.mesh_button, self.mesh_plug, "This rig has no body mesh switch.")
        self.mesh_button.setText("Body mesh: %s (switch)" % self._enum_label(self.mesh_plug) if self.mesh_plug else "Body mesh (not on this rig)")
        self.pipboy_plug = self.ru.mesh_plug(ns, "pipboy")
        self._enable(self.pipboy_button, self.pipboy_plug, "This rig has no Pip-Boy switch (rig 1.2.0 adds View_M.pipboy).")
        self.pipboy_button.setText("Pip-Boy: %s (switch)" % self._enum_label(self.pipboy_plug) if self.pipboy_plug else "Pip-Boy (not on this rig)")
        self.hair_plug = self.ru.mesh_plug(ns, "hair")
        self._enable(self.hair_button, self.hair_plug, "This rig has no hair switch (rig 1.3.0 adds View_M.hair).")
        self.hair_button.setText("Hair: %s (switch)" % self._enum_label(self.hair_plug) if self.hair_plug else "Hair (not on this rig)")
        for combo, getter, why in ((self.outfit, self.ru.outfit_plug, "This rig has no outfit switch (rig 1.4.0 adds View_M.outfit)."),
                                   (self.hair_color, self.ru.hair_color_plug, "This rig has no hair colour switch (rig 1.4.0 adds View_M.hairColor).")):
            p = getter(ns)
            combo.blockSignals(True)
            combo.clear()
            if p:
                for i, name in enumerate(self.ru.enum_names(p)):
                    combo.addItem(name, i)
                combo.setCurrentIndex(int(cmds.getAttr(p)))
            combo.blockSignals(False)
            self._enable(combo, p, why)
        self.ao_plug = self.ru.anim_object_controls_plug(ns)
        self.ao_box.blockSignals(True)
        self.ao_box.setChecked(bool(self.ao_plug) and int(cmds.getAttr(self.ao_plug)) == 1)
        self.ao_box.blockSignals(False)
        self._enable(self.ao_box, self.ao_plug, "This rig has no AnimObject control switch (rig 1.4.0 adds View_M.animObjectControls).")
        cam = self.ru.cam_target_plug(ns) if hasattr(self.ru, "cam_target_plug") else None
        self.cam_target.blockSignals(True)
        self.cam_target.clear()
        if cam:
            for i, name in enumerate(self.ru.enum_names(cam)):
                self.cam_target.addItem(name, i)
            self.cam_target.setCurrentIndex(int(cmds.getAttr(cam)))
        self.cam_target.blockSignals(False)
        self.cam_target_row.setVisible(bool(cam))
        self._enable(self.panel_button, self._as_loaded(),
                     "AdvancedSkeleton is not loaded in this Maya session. Open it from your AdvancedSkeleton shelf (or run "
                     "AdvancedSkeleton.mel), then press this button again.")
        if self._as_loaded():
            self.panel_button.setToolTip("AdvancedSkeleton's Control Panel with the rig's own FO4 layout (Panel3D, rig 1.4.0).")
        missing = self.rig_reference.unresolved()
        self._enable(self.repair_button, missing, "Every FO4 rig reference of this scene is loaded; nothing to repair.")
        if missing:
            self.repair_button.setToolTip("Not loaded: %s. Loads it from the rig folder through $FO4RIG_ROOT, keeping your animation."
                                          % ", ".join(raw for _rn, raw in missing[:3]))
        for b, name in ((self.mirror_r2l, "mirror_pose"), (self.mirror_l2r, "mirror_pose"), (self.mirror_swap, "mirror_pose"),
                        (self.dyn_button, "as_dyn_add"), (self.fit_button, "open_fit_scene"), (self.rebuild_button, "rebuild_rig_from_fit")):
            self._enable(b, tools is not None and hasattr(tools, name),
                         "Needs fo4_rig_tools.%s from the rig's tools folder (rig 1.2.0). Set FO4_RIG_TOOLS to that folder." % name)
        self._rebuild_axes(ns, tools)
        # A release ships the run time rig tools only; the rebuild runs the rig build script beside them.
        if tools is not None and hasattr(tools, "rebuild_rig_from_fit") and \
                not os.path.isfile(os.path.join(os.path.dirname(tools.__file__), "build_fo4_rig.py")):
            self._enable(self.rebuild_button, False, "The rig build script (tools\\build_fo4_rig.py) is not in this release; "
                                                     "rebuilding the rig needs the rig project's tools folder.")
        self._enable(self.selector_button, self._as_picker_loaded() or self._selector_module() is not None,
                     "Needs AdvancedSkeleton loaded (its Picker), or fo4_selector.py from the rig's tools folder (rig 1.2.0). "
                     "Set the rig tools folder with Locations.")
        self.rest_plug = self.importer.weapon_rest_plug(ns)
        self._enable(self.rest_button, self.rest_plug, "This rig has no weapon rest switch.")
        self.rest_button.setText("Weapon rest: %s (switch)" % self._enum_label(self.rest_plug) if self.rest_plug else "Weapon rest (not on this rig)")
        env = self.ru.environment_nodes()
        self.env_box.blockSignals(True)
        self.env_box.setChecked(bool(env) and all(cmds.getAttr(n + ".visibility") for n in env))
        self.env_box.blockSignals(False)
        self._enable(self.env_box, env, "This scene has no environment. FO4_Rig_Final.ma references FO4_Environment.ma in the namespace ENV.")
        # switches
        self.toggles = []
        for layout, items, empty in ((self.vis_box, self.ru.visibility_attrs(ns), "This rig has no visibility switches on Main."),
                                     (self.leg_box, self.ru.foot_lock_plugs(ns), "This rig has no foot lock (rig revision 3 adds it)."),
                                     (self.twist_box, self.ru.autotwist_plugs(ns), "This rig has no automatic twist switches.")):
            self._clear(layout)
            if not items:
                layout.addWidget(common.note(empty), 0, 0)
            for i, (label, plug) in enumerate(items):
                if ".auto" in label:
                    label = "%s %s" % ("Left" if "_L." in label else "Right", "forearm twist" if "Forearm" in label else "upper arm twist")
                box = QtWidgets.QCheckBox(label)
                box.setToolTip(plug)
                box.setChecked(bool(cmds.getAttr(plug)))
                box.toggled.connect(lambda on, p=plug: self.set_plug(p, on))
                layout.addWidget(box, i // 2, i % 2)
                self.toggles.append((box, plug))

    def _rebuild_axes(self, ns, tools):
        """Rig 2.0.0: the conversion button and its note, the scene stamp, and AS's Mirror fix."""
        ax = common.maya_fo4("rig_axes")
        try:
            ax.stamp_scene()
            ax.install_as_mirror_fix(self.log.say)
        except Exception as e:
            self.log.say("rig 2.0 axes check: %s" % e)
        axes = ax.has_control_axes(ns)
        has_fn = tools is not None and hasattr(tools, "convert_scene_axes")
        conv = ax.scene_conversions(ns) if axes else None
        need = conv[:2] if conv else None
        known = ax.animated_version(ns) if axes else None
        unknown_with_keys = axes and not known and ax.keyed_controls(ns) > 0
        # On only when the rig says this scene needs it, or when the scene's rig version is unknown (then the button asks).
        self._enable(self.convert_button, axes and has_fn and bool(need or unknown_with_keys),
                     "This rig has no control axes table (fo4RigInfo.controlAxes): nothing to convert." if not axes else
                     "Needs fo4_rig_tools.convert_scene_axes from the rig's tools folder." if not has_fn else
                     "Nothing to convert: this scene's animation is on rig %s, which the rig says needs no conversion." % (known or "?")
                     if known else "Nothing to convert: the rig has no keys.")
        self.refresh_old_ik(ns)
        self.refresh_zero_pose(ns)
        if need:
            self.axes_note.setText("This scene's animation was made on rig %s; the rig is now %s. Convert it (%s) so the game "
                                   "joints keep their pose." % (need[0], need[1], " and ".join(ax.STEP_LABELS[k] for k in conv[2])))
        elif axes:
            self.axes_note.setText("Rig %s: controls turn about the game joints' axes. %s" % (
                ax.rig_version(ns), "Animated on rig %s; nothing to convert." % known if known else
                "The rig version this scene was animated on is not recorded: the Convert button asks which it was." if unknown_with_keys
                else ""))
        else:
            self.axes_note.setText("")

    def convert_axes(self):
        ns = self.namespace()
        ax = common.maya_fo4("rig_axes")
        current = ax.rig_version(ns)
        need = ax.scene_conversions(ns)
        source = need[0] if need else None
        if source is None:
            # The scene's rig version is unknown: ask, never guess. Answering this rig's version converts nothing.
            nothing = "%s (this rig: nothing to do)" % current
            choices = ax.convert_from_choices(ns)
            answer = cmds.confirmDialog(title="Convert scene to this rig",
                                        message="Which rig version was this scene's animation made on?\n\nThe toolkit has no record "
                                                "of it. Converting animation that is already on rig %s would move the pose." % current,
                                        button=choices + [nothing, "Cancel"], defaultButton="Cancel", cancelButton="Cancel",
                                        dismissString="Cancel")
            if answer in ("Cancel", "dismiss", None):
                return
            if answer == nothing:
                ax.write_stamp(dict(ax.read_stamp(), **{ns: current}))
                self.log.say("Recorded: this scene's animation is on rig %s. Nothing to convert." % current)
                self.rebuild()
                return
            source = answer
        answer = cmds.confirmDialog(title="Convert scene to this rig",
                                    message="Convert animation made on rig %s for rig %s?\n\nThis re-keys the controls the rig says "
                                            "changed (control axes, then the IK hand and foot spaces of rig 2.2.0) so the game joints "
                                            "keep the pose and motion they had." % (source, current),
                                    button=["Convert", "Cancel"], defaultButton="Convert", cancelButton="Cancel", dismissString="Cancel")
        if answer != "Convert":
            return
        report = common.guarded(self.log, lambda: ax.convert_scene(ns, log=self.log.say, source=source))
        if report is not None:
            self.log.say("Converted from rig %s to rig %s: %s" % (source, current, report))
        self.rebuild()

    def _show_fov(self):
        info = self.ru.camera_fov(self.namespace())
        tz = info[1] if info and abs(info[1]) >= 0.05 else 0.0
        self.fov_shown.setText("camera shows %.1f deg (Camera Control tz %.1f)" % (info[2], tz) if info else "")

    def _enum_label(self, plug):
        names = self.ru.enum_names(plug)
        value = int(cmds.getAttr(plug))
        return names[value] if 0 <= value < len(names) else str(value)

    # ---- actions
    def set_plug(self, plug, on):
        common.guarded(self.log, lambda: cmds.setAttr(plug, 1 if on else 0))

    def _set_view(self, attr, value):
        if self._building:
            return
        p = self.ru.view_plug(self.namespace(), attr)
        if p:
            common.guarded(self.log, lambda: cmds.setAttr(p, value))
            self._show_fov()

    def _mesh_mode_changed(self, index):
        if self._building or not self.mode_plug or index < 0:
            return
        common.guarded(self.log, lambda: cmds.setAttr(self.mode_plug, index))
        self.log.say("Mesh mode: %s" % self.mesh_mode.currentText())

    def set_environment(self, on):
        for n in self.ru.environment_nodes():
            common.guarded(self.log, lambda n=n: cmds.setAttr(n + ".visibility", bool(on)))
        self.log.say("Environment %s." % ("shown" if on else "hidden"))

    def reset_selected(self):
        nodes = cmds.ls(selection=True, long=True, type="transform") or []
        if not nodes:
            self.log.say("Select the controls to reset.")
            return
        n = common.guarded(self.log, lambda: self.ru.reset_pose_from_manifest(self.namespace(), nodes))
        if n is None:
            n = common.guarded(self.log, lambda: self.ru.reset_controls(nodes))
        self.log.say("Reset %s channels on %d controls." % (n, len(nodes)))
        self._say_skipped()

    def reset_everything(self):
        n = common.guarded(self.log, lambda: self.ru.reset_pose(self.namespace()))
        self.log.say("Reset pose: %s channels changed. FK/IK modes, spaces, view settings and Master_M kept." % n)
        self._say_skipped()
        # Bone lengths belong to the imported clip, like its keys on other frames: a pose reset on one frame keeps them
        # and says so, because an export writes them. Reset to rig defaults clears them.
        try:
            bo = common.maya_fo4("bone_offsets")
            rows = bo.list_offsets(self.namespace())
            if rows:
                self.log.say("Bone lengths kept: %s An export writes them. To clear them use Reset to rig defaults, or HKX "
                             "importer, Bone lengths, Reset to the rig's lengths." % bo.summary(self.namespace(), rows))
        except Exception:
            pass

    def _groups_holding(self):
        """Zero pose groups of the working rig that hold a pose (keys, or a value other than zero)."""
        try:
            zp = common.maya_fo4("zero_pose")
            out = []
            for c, h in sorted(zp.holders(self.namespace()).items()):
                if zp._key_times(h) or not zp.is_identity(zp._local(h)):
                    out.append(zp._bare(c))
            return out
        except Exception:
            return []

    def reset_rig_defaults(self, ask=True):
        held = self._groups_holding()
        if ask and held:
            answer = QtWidgets.QMessageBox.question(
                self, "Reset to rig defaults",
                "%d control(s) hold a pose in their zero pose group: %s%s.\n\nReset to rig defaults sets those groups back to "
                "zero. An imported clip's grip and hand placement and a weapon's seated pose go with them, so the weapon and "
                "the hands move off the clip (Undo brings them back). A group with keys, like a keyed control, takes its "
                "keys again on the next frame change.\n\nReset pose keeps the groups and only zeroes the controls."
                "\n\nSet the groups to zero and reset?"
                % (len(held), ", ".join(held[:6]), " and %d more" % (len(held) - 6) if len(held) > 6 else ""))
            if answer != QtWidgets.QMessageBox.Yes:
                self.log.say("Reset to rig defaults: not done.")
                return None
        n = common.guarded(self.log, lambda: self.ru.reset_to_rig_defaults(self.namespace()))
        if n is None:
            self.log.say("The rig's manifest was not found, so the rig defaults are unknown. Nothing changed.")
        else:
            self.log.say("Reset to rig defaults: %s channels changed (pose, FK/IK, spaces, view settings, Master_M)." % n)
            self._say_skipped()
            groups = list(getattr(self.ru, "LAST_ZERO_POSE", []))
            if groups:
                self.log.say("Zero pose groups back at zero on %d control(s) (%s%s): those controls rest where the rig file has "
                             "them again. A weapon's seated pose is gone with it; import the weapon again or use Set the seated "
                             "pose." % (len(groups), ", ".join(g[4:] if g.startswith("Zero") else g for g in groups[:6]),
                                        " ..." if len(groups) > 6 else ""))
            lengths = list(getattr(self.ru, "LAST_BONE_LENGTHS", []))
            if lengths:
                self.log.say("Bone lengths reset to the rig's own on %d bone(s): %s%s." % (len(lengths), ", ".join(lengths[:8]),
                                                                                          " ..." if len(lengths) > 8 else ""))
            try:
                left = list(common.maya_fo4("bone_offsets").LAST_SKIPPED)
            except Exception:
                left = []
            if left:
                self.log.say("Bone Offset channels that are locked or driven were left as they are: %s." % ", ".join(b for b, _w in left[:8]))
        self.rebuild()

    def _say_skipped(self):
        msg = self.ru.skipped_message() if hasattr(self.ru, "skipped_message") else ""
        if msg:
            self.log.say(msg)

    def _enum_changed(self, getter, combo, label, index):
        if self._building or index < 0:
            return
        p = getattr(self.ru, getter)(self.namespace())
        if not p:
            return
        common.guarded(self.log, lambda: cmds.setAttr(p, index))
        self.log.say("%s: %s" % (label, combo.currentText()))

    def set_anim_objects(self, on):
        if self._building or not self.ao_plug:
            return
        common.guarded(self.log, lambda: cmds.setAttr(self.ao_plug, 1 if on else 0))
        self.log.say("AnimObject controls %s." % ("shown" if on else "hidden"))

    @staticmethod
    def _as_loaded():
        """True when AdvancedSkeleton is loaded in this Maya session."""
        import maya.mel as mel
        try:
            return bool(mel.eval('exists "asGoToBuildPose"')) or bool(mel.eval('exists "asSelChange"'))
        except Exception:
            return False

    @staticmethod
    def _as_folder():
        """The folder of the AdvancedSkeleton.mel this session loaded (whatIs), else the one Locations names."""
        import maya.mel as mel
        try:
            where = mel.eval('whatIs "asGoToBuildPose"') or ""
            if "found in:" in where:
                path = where.split("found in:", 1)[1].strip()
                if os.path.isfile(path):
                    return os.path.dirname(path)
        except Exception:
            pass
        try:
            path = common.maya_fo4("user_paths").location("advanced_skeleton_mel", detect=False)
        except Exception:
            path = None
        return os.path.dirname(path) if path and os.path.isfile(path) else None

    def _ensure_as_for_rig_tools(self):
        """Load AdvancedSkeleton from the file Locations names when it is not loaded, so the rig tools'
        AdvancedSkeleton wrappers never fall back to the rig build machine's path. Also points fo4_selector at it."""
        import maya.mel as mel
        folder = self._as_folder()
        if not self._as_loaded() and folder:
            mel.eval('source "%s";' % os.path.join(folder, "AdvancedSkeleton.mel").replace("\\", "/"))
        mod = self._selector_module()
        if mod is not None and folder:
            mod.AS_MEL = os.path.join(folder, "AdvancedSkeleton.mel").replace("\\", "/")
            mod.SELECTOR_MEL = os.path.join(folder, "AdvancedSkeletonFiles", "Selector", "biped.mel").replace("\\", "/")
        return folder

    def show_control_panel(self):
        """AdvancedSkeleton's Control Panel (its panel.mel from the AS folder), then the rig's own layout."""
        if not self._as_loaded():
            self.log.say("AdvancedSkeleton is not loaded in this Maya session, so its Control Panel cannot open. Open "
                         "AdvancedSkeleton from your shelf (or source AdvancedSkeleton.mel), then press AS Control Panel again.")
            return
        folder = self._as_folder()
        panel = os.path.join(folder, "AdvancedSkeletonFiles", "panel", "panel.mel") if folder else None
        if not panel or not os.path.isfile(panel):
            self.log.say("AdvancedSkeleton is loaded, but its Control Panel (AdvancedSkeletonFiles\\panel\\panel.mel) was not found "
                         "beside it%s. The panel comes with AdvancedSkeleton 6.9 and later. To update: press the "
                         "AdvancedSkeleton shelf button, open the About section, press Check For Updates, then Update."
                         % (" (%s)" % folder if folder else ""))
            return
        ns = self.namespace()
        layout = (ns + ":Panel3D") if ns else "Panel3D"

        def work():
            import maya.mel as mel
            mel.eval('source "%s";' % panel.replace("\\", "/"))
            found = cmds.ls(layout, long=True, type="transform") or []
            loaded = False
            if found:
                try:
                    import __main__
                    ui = getattr(__main__, "panel_ui", None)
                    if ui is not None and hasattr(ui, "maya_to_panel"):
                        ui.maya_to_panel(src_override=found[0])
                        loaded = True
                except Exception:
                    loaded = False
            if loaded:
                self.log.say("AdvancedSkeleton's Control Panel is open with the rig's FO4 layout (%s)." % found[0])
            elif found:
                self.log.say("AdvancedSkeleton's Control Panel is open. For the FO4 layout pick Load Layout, \"[ Scene ] %s\"." % found[0])
            else:
                self.log.say("AdvancedSkeleton's Control Panel is open with AS's biped layout; this rig has no FO4 layout "
                             "(Panel3D comes with rig 1.4.0).")
        common.guarded(self.log, work)

    def check_manifest(self):
        res = common.guarded(self.log, lambda: self.ru.manifest_check(self.namespace()))
        if not res:
            return
        problems = res["missing_controls"] + res["missing_attributes"] + ["%s rotate order" % c for c in res["rotate_order"]]
        self.log.say("Manifest %s: %d controls. %s" % (res["manifest"], res["controls"],
                                                       "The rig matches it." if not problems else "Differences: " + ", ".join(problems[:12])))

    def select_controls(self):
        cmds.select(self.ru.all_controls(self.namespace()), replace=True)

    def select_joints(self):
        cmds.select(self.ru.export_joints(self.namespace()), replace=True)

    def toggle_pipboy(self):
        self.log.say("Pip-Boy: %s" % common.guarded(self.log, lambda: self.ru.cycle_enum(self.pipboy_plug)))
        self.rebuild()

    def rig_tool(self, name, *args):
        tools = self.importer.rig_tools_module()
        fn = getattr(tools, name, None) if tools else None
        if fn is None:
            self.log.say("fo4_rig_tools.%s is not available." % name)
            return None
        ns = self.namespace()
        kwargs = {"namespace": ns} if name in ("mirror_pose",) else {}
        if name in ("mirror_pose", "as_dyn_add"):
            common.guarded(self.log, self._ensure_as_for_rig_tools)
            common.guarded(self.log, lambda: common.maya_fo4("rig_axes").install_as_mirror_fix(self.log.say))
        result = common.guarded(self.log, lambda: fn(*args, **kwargs))
        self.log.say("%s%s done%s." % (name, "(%s)" % ", ".join(repr(a) for a in args) if args else "",
                                      ": %s" % result if isinstance(result, (str, int, float)) else ""))
        self.rebuild()
        return result

    def _selector_module(self):
        tools = self.importer.rig_tools_module()
        if tools is None:
            return None
        import importlib.util
        import sys
        if "fo4_selector" in sys.modules:
            return sys.modules["fo4_selector"]
        path = os.path.join(os.path.dirname(tools.__file__), "fo4_selector.py")
        if not os.path.isfile(path):
            return None
        try:
            spec = importlib.util.spec_from_file_location("fo4_selector", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            sys.modules["fo4_selector"] = mod
            return mod
        except Exception:
            return None

    @staticmethod
    def _as_picker_file():
        """AdvancedSkeleton's picker.mel beside the AdvancedSkeleton.mel the locations name, or None."""
        try:
            up = common.maya_fo4("user_paths")
            mel_file = up.location("advanced_skeleton_mel", detect=False)
        except Exception:
            return None
        if not mel_file:
            return None
        path = os.path.join(os.path.dirname(mel_file), "AdvancedSkeletonFiles", "picker", "picker.mel")
        return path if os.path.isfile(path) else None

    def _as_picker_loaded(self):
        """True when AdvancedSkeleton is loaded in this session (its selection procedures exist) and its Picker can open."""
        import maya.mel as mel
        try:
            loaded = bool(mel.eval("exists asSelChange")) or bool(mel.eval("exists asPicker"))
        except Exception:
            return False
        return loaded and (bool(mel.eval("exists asPicker")) or self._as_picker_file() is not None)

    def show_selector(self):
        import maya.mel as mel
        if self._as_picker_loaded():
            def work():
                if mel.eval("exists asPicker"):
                    mel.eval("asPicker;")
                else:
                    mel.eval('source "%s";' % self._as_picker_file().replace("\\", "/"))
                self.log.say("AdvancedSkeleton's Picker is open; the rig's own tab is fo4 (fo4pa on the power armor rig).")
            common.guarded(self.log, work)
            return
        mod = self._selector_module()
        if mod is not None:
            common.guarded(self.log, self._ensure_as_for_rig_tools)
            common.guarded(self.log, lambda: mod.show(self.namespace() or None))

    def repair_reference(self):
        def work():
            report = self.rig_reference.repair(log=self.log.say)
            if not report:
                self.log.say("No FO4 rig reference in this scene.")
            elif all(r[3] for r in report):
                self.log.say("Rig reference repaired: %d loaded from %s." % (len(report), self.rig_reference.rig_folder()))
            else:
                self.log.say("Some rig references are still not loaded; check the rig folder in Locations.")
        common.guarded(self.log, work)
        self.rebuild()

    def toggle_hair(self):
        self.log.say("Hair: %s" % common.guarded(self.log, lambda: self.ru.cycle_enum(self.hair_plug)))
        self.rebuild()

    def rebuild_from_fit(self):
        answer = cmds.confirmDialog(title="Rebuild the rig", message="Build a new rig from the fit scene into staging? The rig files in "
                                    "use are not replaced (promote off).", button=["Build", "Cancel"], defaultButton="Build",
                                    cancelButton="Cancel", dismissString="Cancel")
        if answer == "Build":
            self.rig_tool("rebuild_rig_from_fit")

    def toggle_mesh(self):
        self.log.say("Body mesh: %s" % common.guarded(self.log, lambda: self.ru.cycle_enum(self.mesh_plug)))
        self.rebuild()

    @staticmethod
    def _ns_name(ns, name):
        return ("%s:%s" % (ns.rstrip(":"), name)) if ns else name

    def toggle_steer(self, on):
        camera_steer = common.maya_fo4("camera_steer")
        common.guarded(self.log, lambda: camera_steer.set_auto(on))
        self.log.say("Alt navigation %s the first person camera in any viewport looking through it." %
                     ("now steers" if on else "no longer steers"))

    def key_camera(self):
        camera_steer = common.maya_fo4("camera_steer")
        ctrl = common.guarded(self.log, lambda: camera_steer.key(self.namespace()))
        if ctrl:
            self.log.say("Keyed %s translate and rotate at frame %g." % (ctrl, cmds.currentTime(query=True)))

    def look(self, first_person):
        camera = self.fp_camera if first_person else None
        panel = common.guarded(self.log, lambda: self.ru.look_through(camera))
        self.log.say("%s now looks through %s." % (panel, camera.split("|")[-1] if camera else "persp") if panel else "No viewport to change.")

    def toggle_rest(self):
        self.log.say("Weapon rest: %s" % common.guarded(self.log, lambda: self.ru.cycle_enum(self.rest_plug)))
        self.rebuild()

    def fix_wrap(self):
        tools = self.importer.rig_tools_module()
        lo, hi = cmds.playbackOptions(q=True, minTime=True), cmds.playbackOptions(q=True, maxTime=True)
        ns = self.namespace()

        def work():
            found = {}
            for side in ("L", "R"):
                found.update(tools.fix_twist_wrap(side, (lo, hi), namespace=ns))
            n = sum(len(v) for v in found.values())
            self.log.say("Twist wrap fix over frames %g to %g: %d crossing(s) on %d ring(s)." % (lo, hi, n, len(found)) if n
                         else "No twist wrap in frames %g to %g. Nothing changed." % (lo, hi))
        common.guarded(self.log, work)

    def remove_wrap(self):
        tools = self.importer.rig_tools_module()
        ns = self.namespace()
        rings = common.guarded(self.log, lambda: [r for side in ("L", "R") for r in tools.remove_twist_wrap_fix(side, namespace=ns)])
        if rings is not None:
            self.log.say("Removed the twist wrap fix from %d ring(s)." % len(rings))

    def switch(self, limb, mode):
        def work():
            res = self.fkik.switch_limb(limb, mode, key=self.key_switch.isChecked(), namespace=self.namespace())
            d, r = res[0], res[1]
            if d > self.fkik.MATCH_TOLERANCE[0] or r > self.fkik.MATCH_TOLERANCE[1]:
                self.log.say("%s to %s, but the match is off: the game bones moved by up to %.4f units and %.3f degrees."
                             % (self.importer.LIMB_LABELS[limb], mode.upper(), d, r))
            else:
                self.log.say("%s to %s. Game bones held in place (at most %.1e units and %.1e degrees)." % (self.importer.LIMB_LABELS[limb], mode.upper(), d, r))
            for line in getattr(res, "notes", []):
                if "only" not in line:
                    self.log.say(line)
        common.guarded(self.log, work)
        self.rebuild()


def create_widget(parent):
    return RigPanel(parent)
