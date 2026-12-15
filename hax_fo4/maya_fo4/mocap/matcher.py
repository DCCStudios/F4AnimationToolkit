"""Drive AdvancedSkeleton's MoCap Matcher on an FO4 rig. Maya GUI only (the matcher reads its own window).

    from maya_fo4.mocap import matcher
    res = matcher.retarget_fbx(r"...\\DoorEnter_LH_UE5.FBX", rig_namespace="", options={})

The matcher does the transfer. This module only does the parts it has no button for, in the
order its own window lists them:

    1  import the MoCap skeleton           fbxsource.import_fbx (own namespace and group)
    2  scan (namespace)                    the namespace field is filled from the import
    -  mapping                             a preset typed into the window's Side and Joints fields
    3  scale the MoCap skeleton            leg length ratio, start of the clip at the origin facing +Z
    4  zero-out and align                  calibrate: reference pose keyed on frame -1, rig in build pose
    -  connect                             asMappingUIFunction MoCapConnect, on frame -1
    -  bake                                asMoCapMatcherBake, frames -1 to the clip end, in DG evaluation
    -  disconnect                          asMoCapMatcherDisconnect
    and after it: fo4_rig_tools.fix_twist_wrap on both arms, root motion onto RootMotion_M, the
    source kept in a display layer or deleted. One undo chunk; the evaluation mode is put back.

Nothing here edits AdvancedSkeleton or the rig files.
"""
import json
import math
import os
import sys
import time

import maya.cmds as cmds
import maya.mel as mel

from . import calibrate
from . import fbxsource
from . import presets as presetmod
from .. import user_paths

DEFAULT_OPTIONS = {
    "preset": "auto",              # preset name, "auto" (detect), or "as:<name>" for one of AdvancedSkeleton's own .txt files
    "calibrate": True,             # key the aligned reference pose on frame -1 (False: AS step 4 as written, zero-out)
    "zero_out": False,             # run the matcher's own "zero-out MoCap joints" before connecting
    "fix_pole_children": True,     # put hand and foot first under elbow and knee so the matcher's pole vectors aim right
    "scale": "legs",               # "legs" (leg length ratio), a number, or "none"
    "align_start": True,           # clip starts at the origin facing +Z (under Master_M: it moves with the master)
    "extra": False,                # the matcher's "Extra" checkbox (FKExtra controls)
    "dg_evaluation": True,         # bake in DG evaluation with cached playback off (evalguard), mode put back after
    "euler_filter": True,          # Euler filter the baked rotation curves (the matcher's bake leaves 360 degree jumps)
    "fix_twist_wrap": True,
    "root_motion": "auto",         # "auto", "source_root", "hips", "none": see rootmotion.apply
    "keep_source": True,           # keep the source skeleton in a display layer (False deletes it)
    "arms": "fk",                  # FKIKBlend after the bake: "fk" or "ik" (the matcher bakes both)
    "legs": "ik",
    "undo_chunk": True,
}


def _log_default(m):
    print("// FO4 mocap: " + m)


def advancedskeleton_status():
    """(loaded or found, text): whether the matcher can run, and a line for the panel."""
    if mel.eval('exists "asMappingUIFunction"'):
        return True, "AdvancedSkeleton is loaded."
    path = user_paths.location("advanced_skeleton_mel")
    if path and os.path.isfile(path):
        return True, "AdvancedSkeleton: %s (loaded when needed)." % path
    return False, ("AdvancedSkeleton was not found, so Retarget cannot run (its MoCap Matcher does the transfer). %s "
                   "Press Locations to set it (saved in %s)." % (user_paths.HINTS["advanced_skeleton_mel"], user_paths.settings_path()))


def ensure_advancedskeleton(as_mel=None):
    """Source AdvancedSkeleton when its procedures are not loaded. Returns the script location.

    The file is `as_mel`, else the user setting advanced_skeleton_mel (FO4_AS_MEL overrides it;
    found by user_paths detection when unset)."""
    if not mel.eval('exists "asMappingUIFunction"'):
        path = (as_mel or user_paths.location("advanced_skeleton_mel") or "").replace("\\", "/")
        if not path or not os.path.isfile(path):
            raise RuntimeError(advancedskeleton_status()[1] if not as_mel else "AdvancedSkeleton.mel does not exist: %s" % path)
        mel.eval('source "%s";' % path)
    return mel.eval("asGetScriptLocationFromSelector")


def open_matcher(rig_namespace=""):
    """Open the MoCap Matcher window for the rig in rig_namespace ("" or "B:")."""
    if cmds.about(batch=True):
        raise RuntimeError("the MoCap Matcher needs GUI Maya (it reads its own window)")
    ns = (rig_namespace.rstrip(":") + ":") if rig_namespace else ""
    mel.eval('asMoCapMatcherUI ""')
    cmds.textField("asMappingUINameSpacesTextFieldA1", e=True, tx=ns)
    return "asMappingUI"


def set_mapping(preset):
    """Type a preset into the matcher's Side and Joints fields (as the window's own Load does)."""
    mel.eval("asMappingUIClearAll")
    s = preset["side"]
    cmds.textFieldGrp("asMappingUISideRightTextFieldGrp", e=True, tx=s["right"])
    cmds.textFieldGrp("asMappingUISideLeftTextFieldGrp", e=True, tx=s["left"])
    cmds.textFieldGrp("asMappingUISideMiddleTextFieldGrp", e=True, tx=s["middle"])
    cmds.checkBox("asMappingUISideBeforeNameCheckBox", e=True, v=bool(s["before_name"]))
    cmds.checkBox("asMappingUISideUnderScoreCheckBox", e=True, v=bool(s["underscore"]))
    for i, (a, b) in enumerate(preset["joints"].items()):
        mel.eval("asMappingUIAddJoint")
        cmds.textField("asMappingUIJointsTextFieldA%d" % (i + 1), e=True, tx=a)
        cmds.textField("asMappingUIJointsTextFieldB%d" % (i + 1), e=True, tx=b)
    mel.eval("asMappingUISideOptionChanged")


def read_window_mapping(name="matcher window"):
    """The Side and Joints fields of the open matcher window as a preset dict."""
    rows = 0
    while cmds.rowLayout("asMappingUIJointsRowLayout%d" % (rows + 1), q=True, exists=True):
        rows += 1
    joints = {}
    for i in range(1, rows + 1):
        a = cmds.textField("asMappingUIJointsTextFieldA%d" % i, q=True, tx=True)
        b = cmds.textField("asMappingUIJointsTextFieldB%d" % i, q=True, tx=True)
        if a and b:
            joints[a] = b
    side = {"right": cmds.textFieldGrp("asMappingUISideRightTextFieldGrp", q=True, tx=True),
            "left": cmds.textFieldGrp("asMappingUISideLeftTextFieldGrp", q=True, tx=True),
            "middle": cmds.textFieldGrp("asMappingUISideMiddleTextFieldGrp", q=True, tx=True),
            "before_name": bool(cmds.checkBox("asMappingUISideBeforeNameCheckBox", q=True, v=True)),
            "underscore": bool(cmds.checkBox("asMappingUISideUnderScoreCheckBox", q=True, v=True))}
    return {"name": name, "label": name, "format": presetmod.FORMAT, "side": side, "joints": joints, "detect": {},
            "rest": {"method": "bind"}, "root_bone": None, "pole_children": {}}


def use_as_preset(name):
    """Select one of AdvancedSkeleton's own moCapMatchers/<name>.txt in the window (its Load path)."""
    cmds.optionMenu("asMappingUIFiles", e=True, v=name)
    mel.eval("asMappingUIFileOptionMenuChanged moCapMatcher")
    p = read_window_mapping("as:" + name)
    p["label"] = "AdvancedSkeleton " + name
    return p


def preview_fbx(path, rig_namespace="", options=None, log=None, beside=80.0):
    """Import, scale, place and calibrate the source without connecting it, standing `beside` units
    to the side of the rig (0 puts it over the rig). Earlier previews are removed."""
    from .. import rig_utils
    problem = rig_utils.master_problem(rig_namespace.rstrip(":"))
    if problem:
        raise RuntimeError(problem)
    rest = rig_utils.master_at_rest(rig_namespace.rstrip(":"))
    with rest:
        out = _preview(path, rig_namespace, options, log, beside)
    if _follow_master(out.get("_info"), rig_namespace, rest.moved(), log or _log_default):
        out["master_placed"] = True
    return out


def _preview(path, rig_namespace, options, log, beside):
    log = log or _log_default
    o = dict(DEFAULT_OPTIONS)
    o.update(options or {})
    for ns in cmds.namespaceInfo(":", listOnlyNamespaces=True) or []:
        if ns.startswith("MOCAPPREVIEW"):
            fbxsource.delete_source({"group": ns + ":" + fbxsource.GROUP, "namespace": ns})
    info = fbxsource.import_fbx(path, fbxsource.free_namespace("MOCAPPREVIEW"), True, log)
    preset = presetmod.load(info["preset"] if o["preset"] in ("auto", None) or str(o["preset"]).startswith("as:") else o["preset"])
    cmds.currentTime(calibrate.REF_FRAME, edit=True)
    rig_pos = calibrate.rig_deform_positions(rig_namespace)
    method, rest = calibrate.source_rest(info, preset, log)
    first = info["first"] + (info["key_step"] if info.get("tpose_frame") == info["first"] else 0.0)
    aligned, arep = calibrate.aligned_rest(info, preset, rest, rig_pos, log)
    scale = calibrate.scale_for_rig(aligned, info, preset, rig_pos) or 1.0 if o["scale"] == "legs" else         (1.0 if o["scale"] == "none" else float(o["scale"]))
    yaw, xz = calibrate.start_alignment(info, preset, first) if o["align_start"] else (0.0, (0.0, 0.0))
    calibrate.place_group(info, scale, yaw, xz)
    if o["calibrate"]:
        top = [j for j in aligned if not calibrate._parent_joint(j, set(aligned))]
        pel = presetmod.source_name(preset, "Root_M", info["namespace"])
        calibrate.key_reference_pose(info, aligned, scale, calibrate.REF_FRAME,
                                     set(top) | set(j for j in aligned if j.split("|")[-1] == pel))
    cmds.setAttr(info["group"] + ".tx", cmds.getAttr(info["group"] + ".tx") + beside)
    fbxsource.keep_source_for_comparison(info)
    cmds.playbackOptions(minTime=calibrate.REF_FRAME, maxTime=info["last"])
    return {"source": {"name": info["name"]}, "scale": scale, "rest_method": method, "alignment": arep, "_info": info}


def set_source_namespace(ns):
    cmds.textField("asMappingUINameSpacesTextFieldB1", e=True, tx=ns.rstrip(":"))


def set_extra(on):
    if cmds.checkBox("asMappingUIExtraCheckBox", q=True, exists=True):
        cmds.checkBox("asMappingUIExtraCheckBox", e=True, v=bool(on))


def find_rigs():
    """Namespace prefixes ("" or "name:") of every FO4 rig in the scene, from their fo4RigInfo nodes."""
    out = []
    for n in cmds.ls("fo4RigInfo", "*:fo4RigInfo", recursive=True) or []:
        ns = n.rsplit(":", 1)[0] + ":" if ":" in n else ""
        if ns not in out:
            out.append(ns)
    return sorted(out)


def rig_tools(rig_namespace=None):
    """The rig's fo4_rig_tools module, found from the rig itself (user_paths.find_rig_tools: the folder
    beside the rig's file or reference, fo4RigInfo, or the rig_tools_folder setting). Raises with the
    places it looked when it is not there."""
    mod = user_paths.find_rig_tools(rig_namespace)
    if mod is None:
        raise RuntimeError(user_paths.rig_tools_missing_message(rig_namespace))
    return mod


def go_to_build_pose(rig_namespace=""):
    """AdvancedSkeleton's own Go to Build Pose on the rig (it takes the rig from the selection)."""
    ns = (rig_namespace.rstrip(":") + ":") if rig_namespace else ""
    cmds.select(ns + "Main", replace=True)
    try:
        mel.eval('asGoToBuildPose ""')
    finally:
        cmds.select(clear=True)


def connected_controls():
    """Controls the matcher constrained (through MoCapConstraints.disableConstraints)."""
    if not cmds.objExists("MoCapConstraints.disableConstraints"):
        return []
    out = []
    for c in cmds.listConnections("MoCapConstraints.disableConstraints", s=False, d=True) or []:
        t = cmds.listConnections(c + ".constraintParentInverseMatrix") or []
        if t:
            out.append(t[0])
    return sorted(set(out))


def euler_filter(controls, rig_namespace=""):
    """Euler filter the rotation curves of the given controls. Returns (curves filtered, largest jump
    in degrees between neighbouring keys before the filter)."""
    curves = []
    for c in controls:
        for a in ("rotateX", "rotateY", "rotateZ"):
            curves += cmds.listConnections("%s.%s" % (c, a), s=True, d=False, type="animCurve") or []
    worst = 0.0
    for cv in curves:
        v = cmds.keyframe(cv, q=True, vc=True) or []
        for x, y in zip(v[:-1], v[1:]):
            worst = max(worst, abs(y - x))
    if curves:
        cmds.filterCurve(curves, filter="euler")
    return len(curves), round(worst, 2)


def set_limb_modes(rig_namespace, arms, legs, time_=None):
    ns = (rig_namespace.rstrip(":") + ":") if rig_namespace else ""
    for s in ("_L", "_R"):
        for limb, mode in (("Arm", arms), ("Leg", legs)):
            plug = "%sFKIK%s%s.FKIKBlend" % (ns, limb, s)
            if cmds.objExists(plug):
                v = 10.0 if mode == "ik" else 0.0
                cmds.cutKey(plug, clear=True)
                cmds.setAttr(plug, v)
                if time_ is not None:
                    cmds.setKeyframe(plug, time=time_, value=v)


IK_SPACE_CONTROLS = ("IKArm_", "IKLeg_", "IKHand_", "IKFoot_")


def ik_spaces_default(rig_namespace="", time_=None):
    """Rig 2.2.0 gives the IK hand and foot controls a space enum (fo4RigInfo.spaceSwitch). Set each one to the rig's
    default (and key it at time_ when given) so the matcher's bake runs in a known space. A rig without those entries is
    left as it is. Returns ["IKArm_L: COG", ...]."""
    from .. import space_switch
    ns = (rig_namespace or "").rstrip(":")
    done = []
    try:
        entries = space_switch.list_space_controls(namespace=ns)
    except Exception:
        return done
    for e in entries:
        name = str(e.get("name") or e.get("control") or "").split("|")[-1].rsplit(":", 1)[-1]
        if not name.startswith(IK_SPACE_CONTROLS) or e.get("default") not in (e.get("spaces") or []):
            continue
        try:
            space_switch.set_space_static(e, e["default"], key_time=time_)
            done.append("%s: %s" % (name, e["default"]))
        except Exception:
            continue
    return done


def retarget_fbx(path, rig_namespace="", options=None, log=None, steps=None):
    """Import an FBX clip and bring it onto the rig through the MoCap Matcher. Returns a report dict.

    steps, when given, collects (step, ok, detail, seconds) for every matcher step."""
    log = log or _log_default
    o = dict(DEFAULT_OPTIONS)
    o.update(options or {})
    steps = steps if steps is not None else []
    rep = {"path": path, "options": dict(o), "steps": steps, "rig_namespace": rig_namespace}

    def step(name, fn, *a, **k):
        t = time.time()
        try:
            r = fn(*a, **k)
            steps.append((name, True, "" if r is None else str(r)[:300], round(time.time() - t, 2)))
            return r
        except Exception as exc:
            steps.append((name, False, "%s: %s" % (type(exc).__name__, exc), round(time.time() - t, 2)))
            raise

    from ..evalguard import dg_evaluation
    from .. import rig_utils
    problem = rig_utils.master_problem(rig_namespace.rstrip(":"))
    if problem:
        raise RuntimeError(problem)
    guard = dg_evaluation() if o["dg_evaluation"] else _NullGuard()
    chunk = o["undo_chunk"] and cmds.undoInfo(q=True, state=True)
    if chunk:
        cmds.undoInfo(openChunk=True, chunkName="FO4 mocap through the MoCap Matcher")
    try:
        with guard:
            # Rig 1.4.0: the matcher works at the origin (AS's Go to Build Pose also zeroes Master_M), so the
            # retarget runs with the master at rest; the baked controls hang under it, so putting it back
            # carries the clip, root motion included, to where the master placed the character.
            rest = rig_utils.master_at_rest(rig_namespace.rstrip(":"))
            with rest:
                rep.update(_run(path, rig_namespace, o, log, step))
            rep["master_placed"] = _follow_master(rep.get("_info"), rig_namespace, rest.moved(), log)
    finally:
        if chunk:
            cmds.undoInfo(closeChunk=True)
    return rep


def _follow_master(info, rig_namespace, moved, log):
    """Move the kept source skeleton by the master placement, so it stands with the result. True when the master
    is away from rest."""
    if not moved:
        return False
    from .. import rig_utils
    p = rig_utils.master_placement(rig_namespace.rstrip(":"))
    group = (info or {}).get("group")
    if group and cmds.objExists(group):
        import maya.api.OpenMaya as om
        w = om.MMatrix(cmds.xform(group, q=True, worldSpace=True, matrix=True)) * p
        cmds.xform(group, worldSpace=True, matrix=list(w))
    log("The rig's master control is away from the origin: the clip was retargeted at the origin and moves with it.")
    return True


class _NullGuard(object):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def zero_pose_for_retarget(namespace="", log=None):
    """Empty the zero pose groups of the IK controls before a retarget (see _run). A control with keys gets the group's
    pose back on every key (zero_pose.clear); a control without keys under a keyed group has nothing to keep (the
    retarget keys it), so the group's keys are removed and the group goes to zero. Returns the controls handled, [] on
    a rig without the groups."""
    from .. import zero_pose
    log = log or _log_default
    if not zero_pose.supported(namespace):
        return []
    done = []
    for c, h in sorted(zero_pose.holders(namespace).items()):
        if not zero_pose._bare(c).startswith("IK") or not zero_pose.status_of(c)["holds"]:
            continue
        rep = zero_pose.clear([c])
        if rep["failed"] or zero_pose.status_of(c)["holds"]:
            for a in zero_pose.CHANNELS:
                cmds.cutKey(h, attribute=a, clear=True)
                cmds.setAttr("%s.%s" % (h, a), 0.0)
        done.append(zero_pose._bare(c))
    if done:
        log("Zero pose: the groups of %s are back at zero for the retarget, their poses are on the controls (the MoCap "
            "Matcher measures its offsets with the groups at zero)." % ", ".join(done))
    return done


def _run(path, rig_ns, o, log, step):
    out = {}
    ns_rig = (rig_ns.rstrip(":") + ":") if rig_ns else ""
    step("source AdvancedSkeleton", ensure_advancedskeleton)
    for pns in cmds.namespaceInfo(":", listOnlyNamespaces=True) or []:
        if pns.startswith("MOCAPPREVIEW"):
            fbxsource.delete_source({"group": pns + ":" + fbxsource.GROUP, "namespace": pns})
    # A retarget starts a new animation: bone lengths an imported HKX clip left on the game joints do not belong to it.
    try:
        from .. import bone_offsets
        line = bone_offsets.clear_for_new_animation(rig_ns.rstrip(":") if rig_ns else "", log)
        if line:
            out["bone_lengths"] = line
    except Exception:
        pass
    # Zero pose groups (human rig 2.2.8, power armor 2.2.6-pa) above the IK hands: the matcher's point and orient
    # constraints keep their offsets in the IK control's parent frame, which includes the group, and measure them right
    # after Go to Build Pose has set the group to zero. A group keyed per clip (a batch import) then brings its own values
    # back on other frames and the hands land elsewhere (8 units, 66 degrees measured). So the groups' poses go back onto
    # the controls first (zero_pose.clear: the world pose on every key stays), and the matcher works on groups at zero.
    try:
        out["zero_pose"] = zero_pose_for_retarget(rig_ns.rstrip(":") if rig_ns else "", log)
    except Exception as exc:
        log("Zero pose: the IK hands' groups were left as they are (%s)." % exc)
    info = step("1 import MoCap skeleton", fbxsource.import_fbx, path, None, True, log)
    out["source"] = {k: info[k] for k in ("name", "namespace", "fps", "frames", "first", "last", "key_step", "resampled",
                                           "preset", "preset_score", "meshes", "cameras")}
    out["source"]["joints"] = len(info["joints"])
    step("open matcher window", open_matcher, rig_ns)
    if o["preset"] == "auto":
        if not info["preset"]:
            raise RuntimeError("skeleton type not recognised; choose a mapping preset")
        preset = presetmod.load(info["preset"])
        step("mapping into the window", set_mapping, preset)
    elif str(o["preset"]).startswith("as:"):
        preset = step("mapping into the window (AdvancedSkeleton preset)", use_as_preset, o["preset"][3:])
    else:
        preset = presetmod.load(o["preset"])
        step("mapping into the window", set_mapping, preset)
    out["preset"] = preset.get("name")
    step("2 scan (namespace)", set_source_namespace, info["namespace"])
    set_extra(o["extra"])
    first, last = info["first"], info["last"]
    ref = calibrate.REF_FRAME
    cmds.currentTime(ref, edit=True)
    step("rig in build pose", go_to_build_pose, rig_ns)
    out["ik_spaces"] = ik_spaces_default(rig_ns, ref)
    if out["ik_spaces"]:
        log("IK hand and foot spaces set to the rig's default: %s." % ", ".join(out["ik_spaces"]))
    rig_pos = calibrate.rig_deform_positions(rig_ns)
    if o["fix_pole_children"]:
        out["pole_children_moved"] = step("pole vector children first", calibrate.reorder_pole_children, info, preset)
    method, rest = step("source rest pose", calibrate.source_rest, info, preset, log)
    out["rest_method"] = method
    if info.get("tpose_frame") is not None and abs(info["tpose_frame"] - first) < 1e-6:
        first = first + info["key_step"]
        out["skipped_tpose_frame"] = info["tpose_frame"]
    aligned, arep = calibrate.aligned_rest(info, preset, rest, rig_pos, log)
    out["alignment"] = arep
    if o["scale"] == "legs":
        scale = calibrate.scale_for_rig(aligned, info, preset, rig_pos) or 1.0
    elif o["scale"] == "none":
        scale = 1.0
    else:
        scale = float(o["scale"])
    yaw, xz = calibrate.start_alignment(info, preset, first) if o["align_start"] else (0.0, (0.0, 0.0))
    out["placement"] = step("3 scale and place MoCap skeleton", calibrate.place_group, info, scale, yaw, xz)
    if o["calibrate"]:
        top = [j for j in aligned if not calibrate._parent_joint(j, set(aligned))]
        pel = presetmod.source_name(preset, "Root_M", info["namespace"])
        tj = set(top) | set(j for j in aligned if j.split("|")[-1] == pel)
        n = step("4 reference pose on frame -1", calibrate.key_reference_pose, info, aligned, scale, ref, tj)
        out["reference_pose_joints"] = n
        out["reference_pose_error_deg"] = calibrate.check_pose(info, aligned, scale, ref)
    if o["zero_out"]:
        cmds.currentTime(ref if o["calibrate"] else first, edit=True)
        step("4 zero-out MoCap joints (matcher)", mel.eval, "asMappingUIFunction MoCapZeroOut")
    connect_time = ref if o["calibrate"] else first
    cmds.currentTime(connect_time, edit=True)
    cmds.playbackOptions(minTime=ref, maxTime=last, animationStartTime=ref, animationEndTime=last)
    step("connect", mel.eval, "asMappingUIFunction MoCapConnect")
    out["connected_controls"] = connected_controls()
    t = time.time()
    step("bake", mel.eval, "asMoCapMatcherBake")
    out["bake_seconds"] = round(time.time() - t, 2)
    step("disconnect", mel.eval, "asMoCapMatcherDisconnect")
    if o["euler_filter"]:
        out["euler_filter"] = step("Euler filter on baked rotations", euler_filter, out["connected_controls"], rig_ns)
    out["leftover"] = [n for n in ("MoCapConstraints",) if cmds.objExists(n)]
    set_limb_modes(rig_ns, o["arms"], o["legs"], ref)
    if o["fix_twist_wrap"]:
        try:
            frt = rig_tools(rig_ns)
            fixes = {}
            for arm in ("L", "R"):
                fixes[arm] = step("fix twist wrap %s" % arm, frt.fix_twist_wrap, arm, (first, last), rig_ns or None)
            out["twist_wrap"] = fixes
        except Exception as exc:
            out["twist_wrap"] = "not run: %s" % exc
    if o["root_motion"] != "none":
        from . import rootmotion
        out["root_motion"] = step("root motion onto RootMotion_M", rootmotion.apply, info, preset, rig_ns,
                                  o["root_motion"], first, last, scale)
    cmds.playbackOptions(minTime=first, maxTime=last, animationStartTime=ref, animationEndTime=last)
    out["clip_range"] = [first, last]
    out["scale"] = scale
    out["_info"] = info
    out["_preset"] = preset
    if not o["keep_source"]:
        fbxsource.delete_source(info)
        out["source_kept"] = False
    else:
        fbxsource.keep_source_for_comparison(info)
        out["source_kept"] = True
    log("%s on %s: %d controls baked, frames %g..%g, scale %.4f" % (info["name"], rig_ns or "(no namespace)",
                                                                   len(out["connected_controls"]), first, last, scale))
    return out
