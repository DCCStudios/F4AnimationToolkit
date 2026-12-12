"""FK/IK switch with match for one limb, worked out from the game bones.

    from maya_fo4 import fkik
    fkik.limb_state()                       # {"arm_L": "fk", ...} for the limbs the rig has
    fkik.switch_limb("arm_L", "ik")         # match the IK controls to the pose, then switch
    fkik.switch_limb("leg_R", "fk", key=True)

The match uses the importer's control map: it records where the limb's game bones are,
flips the limb's FKIKBlend, and moves the target mode's controls until the bones are back.
It needs no AdvancedSkeleton script, so it also runs in mayapy. AdvancedSkeleton's own
switch (asSwitchFK2IK, asSwitchIK2FK) does the same job in its own way when it is loaded,
and the F4 Toolkit prefers it.
"""
import maya.api.OpenMaya as om
import maya.cmds as cmds

from . import importer
from . import scene as scenemod
from . import skeleton_data
from . import space_switch


def _mapping(mapping=None, namespace=""):
    if mapping is None or isinstance(mapping, str):
        mapping = importer.load_mapping(mapping)
    return mapping


def _blend_plug(mapping, limb, namespace=""):
    info = mapping.get("limbs", {}).get(limb)
    if not info or not info.get("blend_attr"):
        return None, None
    plug = importer._ctrl_name(namespace, info["blend_attr"])
    return (plug if cmds.objExists(plug) else None), info


def limb_state(mapping=None, namespace=""):
    """Mode of every limb whose switch attribute exists: {"arm_L": "fk" or "ik"}."""
    mapping = _mapping(mapping)
    out = {}
    for limb in mapping.get("limbs", {}):
        plug, info = _blend_plug(mapping, limb, namespace)
        if plug is None:
            continue
        value = cmds.getAttr(plug)
        mid = (info.get("ik_value", 10) + info.get("fk_value", 0)) / 2.0
        out[limb] = "ik" if (value > mid) == (info.get("ik_value", 10) > info.get("fk_value", 0)) else "fk"
    return out


def _pole_point(a, b, c, scale):
    """Pole position for a limb with joints at a, b, c (MPoint): out from the middle joint, in the limb's plane."""
    ac = c - a
    ab = b - a
    length2 = ac * ac
    proj = a + ac * ((ab * ac) / length2) if length2 > 1e-12 else a
    d = b - proj
    reach = ab.length() + (c - b).length()
    if d.length() < 1e-7 * max(reach, 1.0):
        return None
    return b + d.normal() * (reach * scale)


class SwitchResult(tuple):
    """(units, degrees) left after the match, with .notes (lines for the user) and .keyed."""

    def __new__(cls, worst, notes=(), keyed=False):
        obj = tuple.__new__(cls, worst)
        obj.notes = list(notes)
        obj.keyed = keyed
        return obj


MATCH_TOLERANCE = (1e-3, 0.01)     # units, degrees: a larger residual is reported as a failed match


def switch_limb(limb, mode, key=False, mapping=None, namespace="", passes=16):
    """Switch one limb with a match, in DG evaluation. See _switch_limb."""
    from .evalguard import dg_evaluation
    with dg_evaluation():
        return _switch_limb(limb, mode, key, mapping, namespace, passes)


_REQUIRED = {"orient": ("rx", "ry", "rz"), "point": ("tx", "ty", "tz"), "pole": ("tx", "ty", "tz"),
             "parent": ("tx", "ty", "tz", "rx", "ry", "rz")}


def _hold(plug_node, attrs, time):
    """Keys at time that keep the current curve shape (inserted), on channels that already have keys."""
    for a in attrs:
        if cmds.keyframe(plug_node, attribute=a, query=True, keyframeCount=True):
            cmds.setKeyframe(plug_node, attribute=a, time=time, insert=True)


def _switch_limb(limb, mode, key=False, mapping=None, namespace="", passes=16):
    """Switch one limb to "fk" or "ik" and keep its pose. Returns a SwitchResult: the largest bone
    error left as (units, degrees), with notes.

    key=True switches this frame only and leaves every other frame as it was: the FK/IK blend
    gets stepped keys (the old value on the frames before and after, the new value on this
    frame), and the matched controls get keys on this frame with hold keys on the frames
    before and after, so their curves keep their shape elsewhere. Between the frame before and
    this frame nothing moves (the blend steps on this frame). Between this frame and the next the
    blend holds the new mode while the matched controls go from their switched values back to
    their own keys, so the limb moves on half frames there (audit A9: 0.2 to 0.43 units on the SMG
    reload). Stepping those controls would be worse: they would hold while the body moves on
    (measured 3.5 units at the next half frame). The exporter samples whole frames only.
    key=False on a blend that has keys: the switch lasts until the time changes, and the notes
    say so (use key=True to keep it).
    A required channel that is locked stops the switch before anything changes. The whole
    switch is one undo step."""
    mapping = _mapping(mapping)
    plug, info = _blend_plug(mapping, limb, namespace)
    if plug is None:
        raise RuntimeError("This rig has no FK/IK switch for %s." % limb)
    gs = scenemod.find_game_skeleton(namespace=namespace)
    skel = skeleton_data.get(gs.kind)
    jobs = []
    for e in mapping.get("controls", []):
        if e.get("limb") != limb or e.get("group") != mode:
            continue
        ctrl = importer._find_control(namespace, e["control"])
        bones = [gs.joint_for(importer._bone_index(skel, b, namespace)) for b in (e.get("bones") or [e["bone"]])]
        if ctrl is None or None in bones:
            continue
        jobs.append((e, ctrl, bones))
    if not jobs:
        raise RuntimeError("No %s controls of %s are in the scene." % (mode.upper(), limb))
    locked = []
    for e, ctrl, _b in jobs:
        for a in _REQUIRED.get(e.get("constraint", "orient"), ()):
            if cmds.attributeQuery(a, node=ctrl, exists=True) and cmds.getAttr("%s.%s" % (ctrl, a), lock=True):
                locked.append("%s.%s" % (ctrl.split("|")[-1], a))
    if cmds.getAttr(plug, lock=True):
        locked.append(plug.split("|")[-1])
    if locked:
        raise RuntimeError("The %s match needs these channels, which are locked: %s. Unlock them and switch again; nothing was "
                           "changed." % (mode.upper(), ", ".join(locked)))
    targets = {}
    for _e, _c, bones in jobs:
        for b in bones:
            targets[b] = space_switch.world_matrix(b)
    notes = []
    now = cmds.currentTime(query=True)
    blend_keyed = bool(cmds.keyframe(plug, query=True, keyframeCount=True))
    value = info.get("ik_value", 10) if mode == "ik" else info.get("fk_value", 0)
    old_value = cmds.getAttr(plug)
    cmds.undoInfo(openChunk=True, chunkName="FO4 FK/IK switch")
    try:
        if key:
            # Hold the shape of every curve this switch keys, on the frames before and after.
            for t in (now - 1.0, now + 1.0):
                for _e, ctrl, _b in jobs:
                    _hold(ctrl, space_switch._settable_channels(ctrl), t)
                node, attr = plug.rsplit(".", 1)
                if blend_keyed:
                    cmds.setKeyframe(node, attribute=attr, time=t, insert=True)
                else:
                    cmds.setKeyframe(node, attribute=attr, time=t, value=old_value)
            cmds.currentTime(now, edit=True)
        cmds.setAttr(plug, value)
        worst = (0.0, 0.0)
        for n in range(passes):
            for e, ctrl, bones in jobs:
                kind = e.get("constraint", "orient")
                if kind == "pole":
                    pts = [om.MPoint(targets[b][12], targets[b][13], targets[b][14]) for b in bones]
                    m = om.MMatrix(space_switch.world_matrix(ctrl))
                    if n == 0:
                        p = _pole_point(pts[0], pts[1], pts[2], e.get("distance_scale", 1.0))
                        if p is None:
                            continue
                    else:
                        # The rig may solve the game limb with other bone lengths than the limb the
                        # pole steers. Move the pole by what the game elbow or knee is still off,
                        # scaled up by how much further out the pole sits.
                        mid = space_switch.world_matrix(bones[1])
                        off = om.MVector(pts[1].x - mid[12], pts[1].y - mid[13], pts[1].z - mid[14])
                        if off.length() < 1e-7:
                            continue
                        axis = pts[2] - pts[0]
                        along = axis.normal() if axis.length() > 1e-9 else om.MVector(0, 1, 0)

                        def out_from_axis(point):
                            v = point - pts[0]
                            return (v - along * (v * along)).length()
                        gain = out_from_axis(om.MPoint(m[12], m[13], m[14])) / max(out_from_axis(pts[1]), 1e-3)
                        gain = max(1.0, min(gain, 20.0))
                        p = om.MPoint(m[12] + off.x * gain, m[13] + off.y * gain, m[14] + off.z * gain)
                    m[12], m[13], m[14] = p.x, p.y, p.z
                    space_switch.set_world_matrix(ctrl, m, [a for a in space_switch._settable_channels(ctrl) if a[0] == "t"])
                    continue
                # Move the control by the world change that takes the bone to its target.
                delta = space_switch.world_matrix(bones[0]).inverse() * targets[bones[0]]
                want = space_switch.world_matrix(ctrl) * delta
                channels = space_switch._settable_channels(ctrl)
                if kind == "orient":
                    channels = [a for a in channels if a[0] == "r"]
                elif kind == "point":
                    channels = [a for a in channels if a[0] == "t"]
                if channels:
                    space_switch.set_world_matrix(ctrl, want, channels)
            worst = (0.0, 0.0)
            for b, target in targets.items():
                d, r = space_switch.matrix_error(space_switch.world_matrix(b), target)
                worst = (max(worst[0], d), max(worst[1], r))
            if worst[0] < 1e-5 and worst[1] < 1e-4:
                break
        if key:
            node, attr = plug.rsplit(".", 1)
            cmds.setKeyframe(node, attribute=attr, time=now, value=value)
            # Stepped: the old value holds up to this frame, the new one up to the next frame.
            cmds.keyTangent(node, attribute=attr, time=(now - 1.0, now), outTangentType="step")
            if not blend_keyed:
                cmds.keyTangent(node, attribute=attr, time=(now + 1.0, now + 1.0), outTangentType="step")
            for _e, ctrl, _b in jobs:
                channels = space_switch._settable_channels(ctrl)
                if channels:
                    cmds.setKeyframe(ctrl, attribute=channels, time=now)
            notes.append("Keyed on frame %g only: the blend steps to %s there and back on frame %g; the frames before and after "
                         "keep their pose." % (now, mode.upper(), now + 1.0))
        elif blend_keyed:
            notes.append("The FK/IK blend has keys, so this switch is not kept: the next time change puts the blend back to its "
                         "keys. Tick \"Key the switch\" to keep it on this frame.")
        if worst[0] > MATCH_TOLERANCE[0] or worst[1] > MATCH_TOLERANCE[1]:
            notes.append("The match left the limb %.4f units and %.3f degrees away from where it was (the rig cannot reach the "
                         "pose exactly in %s)." % (worst[0], worst[1], mode.upper()))
        for line in notes:
            try:
                cmds.warning("[FK/IK] " + line) if "not kept" in line or "away from" in line else None
            except Exception:
                pass
        return SwitchResult(worst, notes, bool(key))
    finally:
        cmds.undoInfo(closeChunk=True)
