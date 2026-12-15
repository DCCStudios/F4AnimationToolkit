"""Zero pose groups: the natural pose of a control held above it, so the control reads zero there.

Rigs from human 2.2.8 and power armor 2.2.6-pa on carry one group per weapon control, anim object control and IK hand
control, and the power armor's PelvisArmor_M (Zero<Control>, below FO4Extras|fo4ZeroPose; built by tools\\fo4rig_zeropose.py). The group's matrix
feeds the control's own offsetParentMatrix, so it is a group directly above the control:

    control world = control local matrix x group matrix x (what was there before) x parent world

Why: a control whose natural pose is far from where it reads zero sits near gimbal lock. Weapon_R reads
(-98, 81, -20) degrees with a rifle in first person; with rotate order xyz, rotate X and rotate Z then turn about
almost the same axis and no channel does one thing. With that pose in the group the control reads (0, 0, 0) and its
channels are the object's own axes.

    from maya_fo4 import zero_pose
    zero_pose.supported("")                              # does this rig have the groups
    zero_pose.zero_here(["Weapon_R"])                    # static pose, or the control's whole animation
    zero_pose.zero_here(["IKArm_L"], start=0, end=40)    # one range of a longer timeline
    zero_pose.clear(["Weapon_R"])                        # put the pose back onto the control
    zero_pose.convert_scene("")                          # a scene animated before the groups existed
    zero_pose.status("")                                 # what each group holds

Every one of these changes numbers only: the control's world matrix on every keyed frame is what it was (the group
takes a pose, the control's keys are rewritten by its inverse). Between sparse keys the motion can differ a little,
because the same curve shape in other axes is another motion; every_frame=True keys every frame of the range first.

Several clips on one timeline: a group that serves one range is a plain value; one that serves several is keyed with
stepped keys, one per range, so each clip has its own zero. The importer does that for every clip it appends.

What sets a group: the HKX importer (each clip's first frame; a control that the clip turns so far from that frame that
more of its frames would sit near gimbal lock than in its rest frame stays in its rest frame, see import_finish), the
weapon import's seated pose and the grip and weapon pose presets (weapon_pose), zero_here by hand. What puts a group back to zero: clear, Reset to rig defaults, and
AdvancedSkeleton's Go to Build Pose (which, as for any channel, holds only until the next frame change when the
group is keyed).
"""
import json
import math
import os

import maya.cmds as cmds
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma

RIG_INFO = "fo4RigInfo"
RECORD_ATTR = "zeroPose"
CHANNELS = ("tx", "ty", "tz", "rx", "ry", "rz")
SINCE = {"human": "2.2.8", "pa": "2.2.6-pa"}
IMPORT_SKIP = ()                # controls that have a group but that an import leaves at the rig's own zero (none)
IDENTITY_TOL = 1e-10


class ZeroPoseError(RuntimeError):
    """A zero pose action that cannot be done; the text says why and what to do."""


# --------------------------------------------------------------------------- the rig's record

def _prefix(namespace):
    return (namespace + ":") if namespace else ""


def _namespace_of(node):
    return node.split("|")[-1].rpartition(":")[0]


def _bare(node):
    return node.split("|")[-1].rsplit(":", 1)[-1]


def record(namespace=""):
    """fo4RigInfo.zeroPose of the rig in this namespace as a dict, or None on a rig without the groups."""
    info = _prefix(namespace or "") + RIG_INFO
    if not cmds.objExists(info) or not cmds.attributeQuery(RECORD_ATTR, node=info, exists=True):
        return None
    try:
        data = json.loads(cmds.getAttr("%s.%s" % (info, RECORD_ATTR)) or "{}")
    except Exception:
        return None
    return data if data.get("controls") else None


def supported(namespace=""):
    return record(namespace) is not None


def rig_version(namespace=""):
    info = _prefix(namespace or "") + RIG_INFO
    try:
        return cmds.getAttr(info + ".rigVersion") or ""
    except Exception:
        return ""


def unsupported_message(namespace=""):
    """One sentence for a rig without the groups."""
    v = rig_version(namespace)
    return ("This rig (%s) has no zero pose groups: they come with the human rig %s and the power armor rig %s. Its "
            "controls keep reading their rest frame, so a weapon control or an IK hand can sit near gimbal lock. Update the rig "
            "to use them." % (("version " + v) if v else "no FO4 rig found in namespace %r" % (namespace or ""), SINCE["human"], SINCE["pa"]))


def wired(control, holder):
    """True when holder.matrix feeds control.offsetParentMatrix, directly or as matrixIn[0] of the one multMatrix
    between them (the joint based IK hands): what makes the group a group above the control."""
    src = cmds.listConnections(control + ".offsetParentMatrix", source=True, destination=False, plugs=True) or []
    if not src:
        return False
    node, attr = src[0].split(".", 1)
    if cmds.nodeType(node) == "multMatrix":
        src = cmds.listConnections(node + ".matrixIn[0]", source=True, destination=False, plugs=True) or []
        if not src:
            return False
        node, attr = src[0].split(".", 1)
    return attr == "matrix" and _bare(node) == _bare(holder) and _namespace_of(node) == _namespace_of(holder)


def holders(namespace=""):
    """{control: group}, both with the namespace, for the controls of this rig whose group exists and is wired to that
    control's offsetParentMatrix (a record entry whose wiring is gone, or crossed, is left out)."""
    rec = record(namespace)
    out = {}
    if rec:
        pre = _prefix(namespace or "")
        for control, e in rec["controls"].items():
            c, h = pre + control, pre + e["holder"]
            if cmds.objExists(c) and cmds.objExists(h) and wired(c, h):
                out[c] = h
    return out


def holder_of(control):
    """The group of a control (any name form), or None."""
    short = control.split("|")[-1]
    return holders(_namespace_of(short)).get(short)


def import_controls(namespace=""):
    """The controls an import zeroes: every control with a group except IMPORT_SKIP."""
    return {c: h for c, h in holders(namespace).items() if _bare(c) not in IMPORT_SKIP}


# --------------------------------------------------------------------------- matrices and channels

def _matrix(plug, time=None):
    return om.MMatrix(cmds.getAttr(plug, time=time) if time is not None else cmds.getAttr(plug))


def _local(node, time=None):
    """The local matrix (.matrix) of a control or group, built from its six channel values: rotation in its rotate
    order, times the joint orient for a joint, then the translation. Not read from the .matrix plug: a matrix plug read
    at another time, or right after its channels' keys were edited, can return what it held before (measured in Maya
    2025: 6 units off on a group whose stepped key had just been set). Channel values come straight from the curves.
    The rig's controls with a group have no pivots, rotate axis or scale (the build step refuses others)."""
    if time is None:
        v = [cmds.getAttr("%s.%s" % (node, a)) for a in CHANNELS]
    else:
        v = [cmds.getAttr("%s.%s" % (node, a), time=time) for a in CHANNELS]
    m = om.MEulerRotation(math.radians(v[3]), math.radians(v[4]), math.radians(v[5]), cmds.getAttr(node + ".rotateOrder")).asMatrix()
    if cmds.nodeType(node) == "joint":
        m = m * local_zero(node)
    m[12], m[13], m[14] = v[0], v[1], v[2]
    return m


def _curve_fn(plug, types):
    """MFnAnimCurve of the animation curve that drives plug straight from its .output, or None (no input, or anything
    else: a constraint, a blend, a curve through a unit conversion, a curve without keys or with its time input
    connected, which its keys alone do not describe)."""
    src = cmds.listConnections(plug, source=True, destination=False, plugs=True) or []
    if len(src) != 1:
        return None
    node, attr = src[0].split(".", 1)
    if attr != "output" or cmds.nodeType(node) not in types:
        return None
    if cmds.listConnections(node + ".input", source=True, destination=False):
        return None
    sel = om.MSelectionList()
    sel.add(node)
    fn = oma.MFnAnimCurve(sel.getDependNode(0))
    return fn if fn.numKeys else None


def _locals(node, times):
    """_local(node, t) for every t, read in one pass: a channel an animation curve drives is evaluated through the API
    (MFnAnimCurve.evaluate gives what getAttr at that time gives, read from the keys as they are now), any other channel
    by getAttr. On a 480 fps clip the importer reads thousands of frames per control; one getAttr per channel and frame
    was most of the import's time (3.8 million calls on the SCAR-H's 2801 frame idle)."""
    times = list(times)
    if not times:
        return []
    if any(t is None for t in times):
        return [_local(node, t) for t in times]
    unit = om.MTime.uiUnit()
    mt = None
    lin = om.MDistance(1.0, om.MDistance.kCentimeters).asUnits(om.MDistance.uiUnit())
    cols = []
    for k, a in enumerate(CHANNELS):
        plug = "%s.%s" % (node, a)
        rot = k >= 3
        fn = _curve_fn(plug, ("animCurveTA",) if rot else ("animCurveTL",))
        if fn is not None:
            if mt is None:
                mt = [om.MTime(t, unit) for t in times]
            cols.append([fn.evaluate(x) for x in mt] if rot else [fn.evaluate(x) * lin for x in mt])
            continue
        if cmds.listConnections(plug, source=True, destination=False):
            vals = [cmds.getAttr(plug, time=t) for t in times]
        else:
            vals = [cmds.getAttr(plug)] * len(times)
        cols.append([math.radians(v) for v in vals] if rot else vals)
    order = cmds.getAttr(node + ".rotateOrder")
    zero = local_zero(node) if cmds.nodeType(node) == "joint" else None
    out = []
    for i in range(len(times)):
        m = om.MEulerRotation(cols[3][i], cols[4][i], cols[5][i], order).asMatrix()
        if zero is not None:
            m = m * zero
        m[12], m[13], m[14] = cols[0][i], cols[1][i], cols[2][i]
        out.append(m)
    return out


def _diff(a, b):
    return max(abs(a[i] - b[i]) for i in range(16))


def is_identity(m, tol=IDENTITY_TOL):
    return _diff(m, om.MMatrix()) <= tol


def local_zero(control):
    """The control's local matrix with every channel at zero: the joint orient for a joint, identity for a transform."""
    if cmds.nodeType(control) == "joint":
        jo = cmds.getAttr(control + ".jointOrient")[0]
        return om.MEulerRotation(math.radians(jo[0]), math.radians(jo[1]), math.radians(jo[2])).asMatrix()
    return om.MMatrix()


def channels_from_local(node, local, previous=None):
    """(translate, Euler rotation) that give `node` the local matrix `local` (its .matrix), the Euler solution closest
    to `previous`. For a transform or joint without pivots or rotate axis, which is what the rig's controls are."""
    from . import space_switch
    tm = om.MTransformationMatrix(local)
    tv = tm.translation(om.MSpace.kTransform)
    rot = tm.rotation(asQuaternion=True).asMatrix()
    if cmds.nodeType(node) == "joint":
        jo = cmds.getAttr(node + ".jointOrient")[0]
        if max(abs(v) for v in jo) > 1e-12:
            rot = rot * om.MEulerRotation([math.radians(v) for v in jo]).asMatrix().inverse()
    order = cmds.getAttr(node + ".rotateOrder")
    e = om.MTransformationMatrix(rot).rotation(asQuaternion=False).reorder(order)
    if previous is None:
        previous = om.MEulerRotation(0.0, 0.0, 0.0, order)
    e = space_switch.closest_euler(e, previous)
    return (tv.x, tv.y, tv.z), e


def _values(node, local, previous=None):
    t, e = channels_from_local(node, local, previous)
    return {"tx": t[0], "ty": t[1], "tz": t[2], "rx": math.degrees(e.x), "ry": math.degrees(e.y), "rz": math.degrees(e.z)}, e


def _key_times(node, start=None, end=None):
    span = {} if start is None or end is None else {"time": (float(start), float(end))}
    out = set()
    for a in CHANNELS:
        out.update(cmds.keyframe("%s.%s" % (node, a), query=True, timeChange=True, **span) or [])
    return sorted(out)


def _tree_key_times(control):
    """Key times of the control and of every transform below it (the weapon controller rides Weapon_R and carries the
    weapon's keys when the import bakes them there): whatever depends on what the control's group holds."""
    out = set(_key_times(control))
    for n in cmds.listRelatives(control, allDescendents=True, type="transform", fullPath=True) or []:
        out.update(_key_times(n))
    return sorted(out)


def _refuse_unusable(node, what):
    """Channels must be free and driven by nothing but time based animation curves."""
    for a in CHANNELS:
        plug = "%s.%s" % (node, a)
        if cmds.getAttr(plug, lock=True):
            raise ZeroPoseError("%s: %s is locked." % (what, plug.split("|")[-1]))
        src = cmds.listConnections(plug, source=True, destination=False) or []
        if src and cmds.nodeType(src[0]) not in ("animCurveTL", "animCurveTA", "animCurveTU"):
            raise ZeroPoseError("%s: %s is driven by %s (a constraint, a driver or an animation layer). Bake or remove that "
                                "first." % (what, plug.split("|")[-1], src[0]))


def holds(control, time=None):
    """True when the control's group holds a pose (is off zero) at this time (default: now)."""
    h = holder_of(control)
    return bool(h) and not is_identity(_local(h, time))


def _status_row(c, h):
    times = _key_times(h)
    holds_now = not is_identity(_local(h))
    ever = holds_now or any(not is_identity(m) for m in _locals(h, times))
    return {"control": _bare(c), "group": _bare(h), "holds": bool(ever), "now": holds_now, "keyed": bool(times), "ranges": times}


def status(namespace=""):
    """[{"control", "group", "holds", "keyed", "ranges"}] for every control with a group. ranges: the frames at which
    the group's stepped keys start, when it is keyed."""
    return [_status_row(c, h) for c, h in sorted(holders(namespace).items())]


def status_of(control):
    """The status row of one control (see status), or None when it has no group."""
    h = holder_of(control)
    return _status_row(control, h) if h else None


# --------------------------------------------------------------------------- writing a group

def _dirty(*nodes):
    """Tell Maya these nodes changed. Measured in Maya 2025: after a stepped key is set on a group at the current time
    its value, and the control's offsetParentMatrix that reads it, stay what they were until something dirties them
    (the importer then measured its constraint offsets on a rig that was not at rest, 6 units off). A getAttr at
    another time reads the same stale value."""
    for n in nodes:
        if n:
            cmds.dgdirty(n)


def _set_holder(holder, control, matrix, start, end, replace_all=False, keyed_always=False):
    """Give the group `matrix` on start..end and leave what it holds outside that range as it was.

    A plain value when nothing else needs the group: it has no keys and neither the control nor anything below it has
    keys outside the range (or replace_all: the caller replaces everything the control has). Otherwise, and always
    with keyed_always (an import that appends to a timeline), stepped keys: the new value at start, the old value
    again on the first frame after end when anything lies after it, and, when the group had a plain value that keys
    before start rely on, that value keyed at the first of those keys. Returns "static" or "keyed"."""
    values, _e = _values(holder, matrix)
    keyed = bool(_key_times(holder))
    ctrl_times = _tree_key_times(control)
    outside_before = [t for t in ctrl_times if start is not None and t < start - 1e-6]
    outside_after = [t for t in ctrl_times if end is not None and t > end + 1e-6]
    holder_after = [t for t in _key_times(holder) if end is not None and t > end + 1e-6]
    if replace_all or start is None or (not keyed and not keyed_always and not outside_before and not outside_after):
        for a in CHANNELS:
            cmds.cutKey(holder, attribute=a, clear=True)
            cmds.setAttr("%s.%s" % (holder, a), values[a])
        _dirty(holder, control)
        return "static"
    old_before = {a: cmds.getAttr("%s.%s" % (holder, a), time=start - 1.0) for a in CHANNELS}
    old_after = {a: cmds.getAttr("%s.%s" % (holder, a), time=end + 1.0) for a in CHANNELS}
    for a in CHANNELS:
        if not keyed and outside_before:
            cmds.setKeyframe(holder, attribute=a, time=outside_before[0], value=old_before[a], inTangentType="linear", outTangentType="step")
        cmds.cutKey(holder, attribute=a, time=(float(start), float(end)), clear=True)
        if (outside_after or holder_after) and not cmds.keyframe("%s.%s" % (holder, a), query=True, time=(end + 1.0, end + 1.0), timeChange=True):
            cmds.setKeyframe(holder, attribute=a, time=end + 1.0, value=old_after[a], inTangentType="linear", outTangentType="step")
        cmds.setKeyframe(holder, attribute=a, time=float(start), value=values[a], inTangentType="linear", outTangentType="step")
    _dirty(holder, control)
    return "keyed"


def _write_control(control, times, locals_new, static, first_previous=None, anchor=0):
    """Channel values for the new local matrices: plain values when static, else the keys at `times` (existing keys
    keep their tangent types; a channel without a key at a time gets one). The Euler solutions are chained outward from
    locals_new[anchor] (its solution closest to first_previous, or to zero), so the control reads exactly zero on the
    frame it was zeroed on, also when that is not the first key."""
    rows = [None] * len(locals_new)
    rows[anchor], e0 = _values(control, locals_new[anchor], first_previous)
    prev = e0
    for i in range(anchor + 1, len(locals_new)):
        rows[i], prev = _values(control, locals_new[i], prev)
    prev = e0
    for i in range(anchor - 1, -1, -1):
        rows[i], prev = _values(control, locals_new[i], prev)
    if static:
        for a in CHANNELS:
            cmds.setAttr("%s.%s" % (control, a), rows[0][a])
        _dirty(control)
        return
    for a in CHANNELS:
        plug = "%s.%s" % (control, a)
        if _write_keys_bulk(plug, times, [r[a] for r in rows]):
            continue
        have = set(round(t, 6) for t in (cmds.keyframe(plug, query=True, timeChange=True) or []))
        for t, values in zip(times, rows):
            if round(t, 6) in have:
                cmds.keyframe(plug, edit=True, time=(t, t), valueChange=values[a], absolute=True)
            else:
                cmds.setKeyframe(control, attribute=a, time=t, value=values[a])
    _dirty(control)


def _write_keys_bulk(plug, times, values):
    """What _write_control's loop does on one channel (the key at each time gets the value, a time without a key gets
    one with the default tangents, other keys stay), on a copy of the channel's curve that then takes its place and its
    name: duplicate, connect, delete and rename are commands, so one undo puts the old curve back and redo the new
    one, and the values in between go in through the API, about 40 times faster than a keyframe command per key.
    values in the scene's units (degrees, the linear unit). False, with nothing changed, when the channel is not driven
    straight by one animation curve that only it uses, or the curve is referenced or locked."""
    fn = _curve_fn(plug, ("animCurveTA", "animCurveTL", "animCurveTU"))
    if fn is None:
        return False
    old = fn.name()
    if cmds.referenceQuery(old, isNodeReferenced=True) or (cmds.lockNode(old, query=True, lock=True) or [False])[0]:
        return False
    if len(cmds.listConnections(old + ".output", source=False, destination=True, plugs=True) or []) != 1:
        return False
    if cmds.listConnections(old, source=True, destination=False):
        return False
    if not old.startswith(":"):
        old = ":" + old                    # absolute, so the rename lands in the curve's own namespace
    ctype = cmds.nodeType(old)
    if ctype == "animCurveTA":
        scale = om.MAngle(1.0, om.MAngle.uiUnit()).asRadians()
    elif ctype == "animCurveTL":
        scale = om.MDistance(1.0, om.MDistance.uiUnit()).asCentimeters()
    else:
        scale = 1.0
    unit = om.MTime.uiUnit()
    new = cmds.duplicate(old, name=old.split(":")[-1] + "_fo4bulk")[0]
    try:
        sel = om.MSelectionList()
        sel.add(new)
        nf = oma.MFnAnimCurve(sel.getDependNode(0))
        index = {round(nf.input(i).asUnits(unit), 6): i for i in range(nf.numKeys)}
        add = []
        for t, v in zip(times, values):
            i = index.get(round(t, 6))
            if i is None:
                add.append((t, v))
            else:
                nf.setValue(i, v * scale)
        for t, v in add:
            nf.addKey(om.MTime(t, unit), v * scale, oma.MFnAnimCurve.kTangentGlobal, oma.MFnAnimCurve.kTangentGlobal)
    except Exception:
        cmds.delete(new)                   # nothing else changed yet: the caller's key by key loop does the channel
        return False
    cmds.connectAttr(new + ".output", plug, force=True)
    cmds.delete(old)
    cmds.rename(new, old)
    return True


WORLD_TOL = 1e-6          # largest change of any matrix value a rewrite may leave on a whole frame (units, about radians)
CHANNEL_TOL = 1e-9        # a channel this close to the value a frame needs is left without a new key


def _whole_frames(start, end):
    return [float(f) for f in range(int(math.ceil(start - 1e-6)), int(math.floor(end + 1e-6)) + 1)]


def _keep_motion(control, holder, frames, old, passes=5):
    """After a rewrite: every whole frame whose pose (control x group) is no longer what it was gets keys, only on the
    channels that differ, with the values that frame needs. A key changes how its neighbours interpolate, so it runs
    again until nothing is off; whatever is still off after `passes` gets all six channels keyed. Returns (frames keyed,
    largest change left over every frame)."""
    order = cmds.getAttr(control + ".rotateOrder")
    keyed = set()

    def off():
        bad, worst = [], 0.0
        for f, p, lc, lh in zip(frames, old, _locals(control, frames), _locals(holder, frames)):
            d = _diff(lc * lh, p)
            worst = max(worst, d)
            if d > WORLD_TOL:
                bad.append((f, p))
        return bad, worst

    def key(f, p, every):
        r = [cmds.getAttr("%s.%s" % (control, a), time=f) for a in CHANNELS]
        prev = om.MEulerRotation(math.radians(r[3]), math.radians(r[4]), math.radians(r[5]), order)
        vals, _e = _values(control, p * _local(holder, f).inverse(), prev)
        for a, cur in zip(CHANNELS, r):
            if every or abs(cur - vals[a]) > CHANNEL_TOL:
                cmds.setKeyframe(control, attribute=a, time=f, value=vals[a])
        keyed.add(f)

    bad, worst = off()
    for _i in range(passes):
        if not bad:
            break
        for f, p in bad:
            key(f, p, False)
        _dirty(control)
        bad, worst = off()
    if bad:
        for f, p in bad:
            key(f, p, True)
        _dirty(control)
        bad, worst = off()
    return sorted(keyed), worst


def rebase(control, start=None, end=None, target=None, frame=None, every_frame=False, replace_all=False, keyed_always=False):
    """Change what the control's group holds without moving the control on any frame.

    target None: the control's pose on `frame` (default: the first keyed frame of the range, or now for a pose without
    keys) goes into the group, so the control reads zero there. target a matrix: the group gets it (identity puts the
    pose back onto the control). start, end: the range; None means everything the control and its group have.
    The keys of the control and of its group in the range are rewritten (a group key where the control has none gets a
    control key there). Then every whole frame of the range is measured against what it was, and a frame whose pose
    moved between sparse keys gets keys on the channels that need them (_keep_motion), so the motion is kept on every
    frame, not only on the keys. every_frame: key every whole frame of the range first.
    Returns {"control", "group", "mode", "frames", "largest_change" (over every whole frame and key of the range),
    "keyed_between" (frames that got keys to keep the motion), "changed"}; "changed" False when the group already held
    the target (nothing is written then)."""
    holder = holder_of(control)
    if not holder:
        ns = _namespace_of(control.split("|")[-1])
        raise ZeroPoseError(unsupported_message(ns) if not supported(ns) else "%s has no zero pose group." % _bare(control))
    control = cmds.ls(control, long=True)[0]
    _refuse_unusable(control, _bare(control))
    _refuse_unusable(holder, _bare(holder))
    now = cmds.currentTime(query=True)
    all_times = _key_times(control)
    holder_times = _key_times(holder)
    static = not all_times
    if static and holder_times:
        return _rebase_unkeyed_control(control, holder, holder_times, target)
    if start is None or end is None:
        both = sorted(set(all_times) | set(holder_times))
        start, end = (both[0], both[-1]) if both else (None, None)
    inside = lambda t: start is not None and start - 1e-6 <= t <= end + 1e-6
    times = sorted(set(t for t in all_times if inside(t)) | set(t for t in holder_times if inside(t)))
    if not static:
        if every_frame or not [t for t in all_times if inside(t)]:
            times = sorted(set(times) | set(_whole_frames(start, end)))
        if not times:
            raise ZeroPoseError("%s: no frame in the range %s to %s." % (_bare(control), start, end))
    sample = [None] if static else times
    old_l = _locals(control, sample)
    old_h = _locals(holder, sample)
    anchor = 0
    from_frame = target is None
    if target is None:
        tf = (now if static else times[0]) if frame is None else float(frame)
        target = local_zero(control).inverse() * _local(control, None if static else tf) * _local(holder, None if static else tf)
        if not static:
            if not any(abs(t - tf) < 1e-6 for t in times):
                times = sorted(set(times) | {tf})          # the frame it reads zero on gets a key
                sample = times
                old_l = _locals(control, sample)
                old_h = _locals(holder, sample)
            anchor = min(range(len(times)), key=lambda i: abs(times[i] - tf))
    else:
        target = om.MMatrix(target)
    out = {"control": _bare(control), "group": _bare(holder), "frames": len(sample), "largest_change": 0.0, "changed": False,
           "keyed_between": 0, "mode": "static" if static else "keyed"}
    if all(_diff(h, target) <= IDENTITY_TOL for h in old_h):
        return out
    # the pose on every whole frame of the range, before anything is written, and out to the nearest key on either side
    # (a rewritten key at the edge changes how the frames up to the next key interpolate)
    if static:
        between = []
    else:
        lo = max([t for t in all_times if t < start - 1e-6] or [start])
        hi = min([t for t in all_times if t > end + 1e-6] or [end])
        between = [f for f in _whole_frames(lo, hi) if not any(abs(f - t) < 1e-6 for t in times)
                   and not any(abs(f - t) < 1e-6 for t in all_times)]
    old_between = [lc * lh for lc, lh in zip(_locals(control, between), _locals(holder, between))]
    inv = target.inverse()
    new_l = [l * h * inv for l, h in zip(old_l, old_h)]
    first_prev = None
    if not from_frame and not is_identity(new_l[0] * local_zero(control).inverse(), 1e-9):
        r = cmds.getAttr(control + ".rotate", time=sample[0])[0] if not static else cmds.getAttr(control + ".rotate")[0]
        first_prev = om.MEulerRotation(math.radians(r[0]), math.radians(r[1]), math.radians(r[2]), cmds.getAttr(control + ".rotateOrder"))
    mode = _set_holder(holder, control, target, start, end, replace_all=replace_all or static, keyed_always=keyed_always and not static)
    _write_control(control, times, new_l, static, first_prev, anchor)
    worst = 0.0
    for l, h, lc, lh in zip(old_l, old_h, _locals(control, sample), _locals(holder, sample)):
        worst = max(worst, _diff(lc * lh, l * h))
    added = []
    if between:
        added, w2 = _keep_motion(control, holder, between, old_between)
        worst = max(worst, w2)
    out.update({"largest_change": worst, "changed": True, "keyed_between": len(added), "mode": "static" if static else mode})
    return out


def normalise(control, start=None, end=None):
    """Rewrite the control's rotate values as the Euler solution chained from zero, without changing any rotation. A bake
    can leave a control that stands in its zero pose reading (180, 180, 180), which is the same rotation; this makes it
    read (0, 0, 0) and carries the choice along its keys. Returns True when it changed a value."""
    control = cmds.ls(control, long=True)[0]
    times = _key_times(control, start, end)
    static = not _key_times(control)
    if not static and not times:
        return False
    sample = [None] if static else times
    first = [cmds.getAttr("%s.%s" % (control, a), time=sample[0]) if not static else cmds.getAttr("%s.%s" % (control, a)) for a in CHANNELS[3:]]
    if not is_identity(_local(control, sample[0]) * local_zero(control).inverse(), 1e-7) or max(abs(v) for v in first) < 1e-6:
        return False
    _refuse_unusable(control, _bare(control))
    _write_control(control, times, _locals(control, sample), static)
    return True


def _rebase_unkeyed_control(control, holder, holder_times, target):
    """A control without keys whose group is keyed (one stepped key per clip; the weapon control when the import put the
    weapon's keys on the weapon controller): its plain pose goes into every one of the group's keys and the control to
    zero, which moves nothing on any frame. Putting such a group back is refused: the control would need a different
    value per clip, and it has no keys to hold them."""
    out = {"control": _bare(control), "group": _bare(holder), "frames": len(holder_times), "largest_change": 0.0, "changed": False, "mode": "keyed"}
    if target is not None:
        if all(_diff(m, om.MMatrix(target)) <= IDENTITY_TOL for m in _locals(holder, holder_times)):
            return out
        raise ZeroPoseError("%s has no keys, and its group holds one pose per clip (keys at %s). Putting those back needs keys "
                            "on the control to hold them: key the control on each clip's first frame, then put back per range."
                            % (_bare(control), ", ".join("%g" % t for t in holder_times[:6])))
    local = _local(control)
    left = local_zero(control).inverse() * local
    if is_identity(left):
        return out
    rows = [(t, _values(holder, left * m)[0]) for t, m in zip(holder_times, _locals(holder, holder_times))]
    for t, values in rows:
        for a in CHANNELS:
            if cmds.keyframe("%s.%s" % (holder, a), query=True, time=(t, t), timeChange=True):
                cmds.keyframe("%s.%s" % (holder, a), edit=True, time=(t, t), valueChange=values[a], absolute=True)
            else:
                cmds.setKeyframe(holder, attribute=a, time=t, value=values[a], inTangentType="linear", outTangentType="step")
    for a in CHANNELS:
        cmds.setAttr("%s.%s" % (control, a), 0.0)
    _dirty(holder, control)
    out["changed"] = True
    return out


def _each(controls, fn, chunk, log):
    log = log or (lambda m: None)
    done, failed = [], []
    cmds.undoInfo(openChunk=True, chunkName=chunk)
    try:
        for c in controls:
            try:
                done.append(fn(c))
            except ZeroPoseError as e:
                failed.append((_bare(c), str(e)))
                log("Zero pose: %s" % e)
    finally:
        cmds.undoInfo(closeChunk=True)
    return {"done": done, "failed": failed}


def _motion_note(changed):
    worst = max([r["largest_change"] for r in changed] or [0.0])
    between = sum(r.get("keyed_between", 0) for r in changed)
    return "largest change on any frame %.2g%s" % (worst, (", %d frame(s) between sparse keys got keys so the motion stays"
                                                           % between) if between else "")


def zero_here(controls, start=None, end=None, frame=None, every_frame=False, log=None):
    """Move the pose of each control into its group, so the control reads zero on `frame` (default: the first keyed
    frame of the range, or now for a control without keys; the Rig utilities button passes the current frame) and
    keeps its motion on every frame. The frame is recorded on the group (reference_frames). One undo step.
    Returns {"done": [rebase reports], "failed": [(control, why)], "line"}."""
    def one(c):
        r = rebase(c, start, end, None, frame, every_frame)
        if r["changed"]:
            h = holder_of(c)
            times = _key_times(c, start, end) if start is not None else _key_times(c)
            s, e = (start, end) if start is not None else ((times[0], times[-1]) if times else (None, None))
            used = float(frame) if frame is not None else (times[0] if times else cmds.currentTime(query=True))
            _record_reference(h, s, e, {"frame": used, "by": "zero here"})
        return r
    rep = _each(controls, one, "FO4 zero pose here", log)
    changed = [r for r in rep["done"] if r["changed"]]
    rep["line"] = ("Zero pose: %d control(s) read zero%s, their groups hold the pose (%s)%s; %s."
                   % (len(changed), "" if frame is None else " on frame %g" % float(frame),
                      ", ".join(r["control"] for r in changed[:8]) + (" and %d more" % (len(changed) - 8) if len(changed) > 8 else ""),
                      "" if start is None else ", frames %g to %g" % (start, end), _motion_note(changed))) if changed else \
        "Zero pose: nothing to do, the controls already read zero in their pose."
    (log or (lambda m: None))(rep["line"])
    return rep


def clear(controls, start=None, end=None, every_frame=False, log=None):
    """Put each group back to zero and the pose back onto the control, motion kept on every frame. One undo step."""
    def one(c):
        r = rebase(c, start, end, om.MMatrix(), None, every_frame)
        if r["changed"]:
            _record_reference(holder_of(c), start, end, None)
        return r
    rep = _each(controls, one, "FO4 zero pose put back", log)
    changed = [r for r in rep["done"] if r["changed"]]
    rep["line"] = ("Zero pose: %d group(s) back at zero, the pose is on the control again (%s); %s."
                   % (len(changed), ", ".join(r["control"] for r in changed[:8]), _motion_note(changed))) if changed else \
        "Zero pose: nothing to put back, these groups are at zero."
    (log or (lambda m: None))(rep["line"])
    return rep


def zero_static(controls, log=None):
    """For the seated pose and the pose presets: each control WITHOUT keys gives its pose to its group. Controls with keys
    and controls without a group are left as they are. Returns the names done."""
    done = []
    for c in controls:
        if not holder_of(c) or _key_times(c):
            continue
        try:
            if rebase(c)["changed"] or normalise(c):
                done.append(_bare(c))
        except ZeroPoseError as e:
            (log or (lambda m: None))("Zero pose: %s" % e)
    return done


def reset(namespace=""):
    """Reset to rig defaults: every group of this rig back to zero, as the rig file opens. This moves the controls that
    read zero on top of a group. Returns ([groups changed], [groups whose animation curve brings the value back])."""
    changed, animated = [], []
    for _c, h in sorted(holders(namespace).items()):
        off = False
        for a in CHANNELS:
            plug = "%s.%s" % (h, a)
            if abs(cmds.getAttr(plug)) > 1e-12 and cmds.getAttr(plug, settable=True):
                cmds.setAttr(plug, 0.0)
                off = True
        if off:
            _dirty(h, _c)
            changed.append(_bare(h))
            if _key_times(h):
                animated.append(_bare(h))
    return changed, animated


# --------------------------------------------------------------------------- the importer's two steps

def import_begin(controls, start, end, appending):
    """Before the importer measures its constraint offsets: the group of each control the clip is baked onto goes to
    zero on the clip's range, so the rig is at rest there. An import that appends to a timeline has already removed
    the controls' keys from the clip's first frame on; the groups' keys from there on go with them. Returns the
    {control: group} it handles."""
    out = {}
    for c in controls:
        h = holder_of(c)
        if not h:
            continue
        try:
            _refuse_unusable(h, _bare(h))
        except ZeroPoseError:
            continue
        if appending:
            for a in CHANNELS:
                cmds.cutKey(h, attribute=a, time=(float(end) + 1e-3, 1e9), clear=True)
        _set_holder(h, c, om.MMatrix(), start, end, replace_all=not appending, keyed_always=appending)
        out[c] = h
    # The importer measures its offsets next, on the current frame: every group must read zero there, now.
    now = cmds.currentTime(query=True)
    late = [_bare(h) for h in out.values() if not is_identity(_local(h)) and start - 1e-6 <= now <= end + 1e-6]
    if late:
        raise ZeroPoseError("the zero pose groups did not go to zero for the import (%s)" % ", ".join(late[:4]))
    return out


NEAR_DEG = 20.0                                  # a frame is near gimbal lock when the middle angle is this close to 90
_MIDDLE = {0: 1, 1: 2, 2: 0, 3: 2, 4: 0, 5: 1}  # rotate order -> index of its middle angle in (x, y, z)


def near_frames(node, locals_):
    """How many of these local matrices of `node` put its middle Euler angle within NEAR_DEG of 90 degrees (Euler
    solutions chained from zero; whether a frame is near lock does not depend on which of the two solutions is used)."""
    k = _MIDDLE[cmds.getAttr(node + ".rotateOrder")]
    prev, n = None, 0
    for m in locals_:
        _t, prev = channels_from_local(node, m, prev)
        v = math.degrees((prev.x, prev.y, prev.z)[k])
        if abs(abs(((v + 180.0) % 360.0) - 180.0) - 90.0) < NEAR_DEG:
            n += 1
    return n


MARGIN_FRAMES = 3     # another reference frame (or the rest frame) must leave at least this many fewer frames near lock
MARGIN_SHARE = 0.05   # ... and at least this share of the clip's keyed frames fewer
# Why a margin: a frame whose middle angle sits at the 70 degree edge flips in or out of the count with a tiny change in
# the pose, so counts one or two apart say nothing about the animation, and a choice that flips on them would give a
# different reference frame on a re-import of a slightly edited clip. Three frames is a tenth of a second at 30 fps;
# five percent keeps the rule as strict on a long clip as on a short one. Among equal counts the first frame wins, so
# the control reads zero where the clip starts unless another frame is clearly better.
_MID_ELEMENT = {}


def _mid_element(order):
    """(row, column) of the matrix element whose absolute value is the sine of the middle angle, for a rotate order
    (found from MEulerRotation itself, once per order)."""
    if order not in _MID_ELEMENT:
        import random
        rnd = random.Random(7)
        k = _MIDDLE[order]
        votes = {}
        for _i in range(8):
            ang = [rnd.uniform(-1.3, 1.3) for _j in range(3)]
            m = om.MEulerRotation(ang[0], ang[1], ang[2], order).asMatrix()
            sn = abs(math.sin(ang[k]))
            for i in range(3):
                for j in range(3):
                    if abs(abs(m[4 * i + j]) - sn) < 1e-9:
                        votes[(i, j)] = votes.get((i, j), 0) + 1
        _MID_ELEMENT[order] = max(votes, key=votes.get)
    return _MID_ELEMENT[order]


def _rows(m):
    return [(m[4 * i], m[4 * i + 1], m[4 * i + 2]) for i in range(3)]


def reference_choice(control, start=None, end=None):
    """Which pose of the clip the group should hold: per control, over its keys in start..end (all keys when None).

    For every keyed frame k it counts the keyed frames whose middle angle would come within NEAR_DEG of 90 with the
    control reading zero at k (the channel rotation at t is then W(t) W(k)^T, W the whole pose, control x group), and
    the same for the rest frame (group at zero). The first frame is the reference unless another keyed frame leaves at
    least the margin fewer (MARGIN_FRAMES, MARGIN_SHARE); then the earliest of the best frames. The rest frame wins
    only by the same margin over that choice.
    Returns {"frame": the frame, or None for the rest frame, "near": frames near lock with that choice, "first",
    "rest", "best": [frame, count] over all keyed frames, "frames": keyed frames counted, "margin"}."""
    times = _key_times(control, start, end) if start is not None else _key_times(control)
    out = {"frame": None, "near": 0, "first": 0, "rest": 0, "best": [None, 0], "frames": len(times), "margin": MARGIN_FRAMES}
    if not times:
        return out
    h = holder_of(control)
    i, j = _mid_element(cmds.getAttr(control + ".rotateOrder"))
    rows = [_rows(lc * lh) for lc, lh in zip(_locals(control, times), _locals(h, times))]
    a = [r[i] for r in rows]
    b = [r[j] for r in rows]
    lim = math.sin(math.radians(90.0 - NEAR_DEG))
    try:
        import numpy as np
        e = np.abs(np.array(a) @ np.array(b).T) > lim          # e[t, k]: frame t near lock with reference k
        counts = [int(x) for x in e.sum(axis=0)]
    except ImportError:
        counts = [sum(1 for x in a if abs(x[0] * y[0] + x[1] * y[1] + x[2] * y[2]) > lim) for y in b]
    jo = _rows(local_zero(control))[j]
    rest = sum(1 for x in a if abs(x[0] * jo[0] + x[1] * jo[1] + x[2] * jo[2]) > lim)
    margin = max(MARGIN_FRAMES, int(math.ceil(MARGIN_SHARE * len(times))))
    best = min(range(len(times)), key=lambda k: (counts[k], k))
    chosen, n = times[0], counts[0]
    if counts[best] <= counts[0] - margin:
        chosen, n = times[best], counts[best]
    if rest <= n - margin:
        chosen, n = None, rest
    out.update({"frame": chosen, "near": n, "first": counts[0], "rest": rest, "best": [times[best], counts[best]], "margin": margin})
    return out


def lock_counts(control, start=None, end=None):
    """(frames near lock read from the first keyed frame of the range, frames near lock in the rest frame)."""
    ch = reference_choice(control, start, end)
    return ch["first"], ch["rest"]


REFERENCE_ATTR = "fo4ZeroReference"


def reference_frames(control_or_group):
    """What the group records about the frames it was zeroed on: [{"start", "end", "frame" (None: the rest frame),
    "near", "first", "rest", "by"}], one per range."""
    h = control_or_group if _bare(control_or_group).startswith("Zero") and cmds.objExists(control_or_group) else holder_of(control_or_group)
    if not h or not cmds.attributeQuery(REFERENCE_ATTR, node=h, exists=True):
        return []
    try:
        return json.loads(cmds.getAttr("%s.%s" % (h, REFERENCE_ATTR)) or "[]")
    except Exception:
        return []


def _record_reference(holder, start, end, entry, replace=False):
    """Keep `entry` for start..end on the group (a string attribute the Attribute Editor shows): entries that overlap
    the range go, then the entry is added (entry None only removes). replace: drop every entry first."""
    if not holder:
        return
    if not cmds.attributeQuery(REFERENCE_ATTR, node=holder, exists=True):
        cmds.addAttr(holder, longName=REFERENCE_ATTR, niceName="Zero Pose Reference", dataType="string")
    rows = [] if replace else reference_frames(holder)
    if start is None:
        rows = []
    else:
        rows = [r for r in rows if r.get("end", -1e9) < start - 1e-6 or r.get("start", 1e9) > end + 1e-6]
    if entry is not None:
        rows.append(dict(entry, start=float(start) if start is not None else None, end=float(end) if end is not None else None))
    rows.sort(key=lambda r: (r.get("start") is None, r.get("start") or 0.0))
    cmds.setAttr("%s.%s" % (holder, REFERENCE_ATTR), json.dumps(rows), type="string")


def _recorded(c, start, end):
    """The reference recorded for exactly this range, or None."""
    for r in reference_frames(c):
        if start is not None and r.get("start") is not None and abs(r["start"] - start) < 1e-6 and abs(r["end"] - end) < 1e-6:
            return r
    return None


def _zero_by_rule(c, start, end, appending, kept, moved, by, record_replace, convert=False, every_frame=False, done=None):
    """Zero one control over one clip range by reference_choice (or, for convert, by the choice recorded for exactly that
    range when there is one, so an import and a later conversion agree); record the choice. Returns True when keys
    changed. convert: rebase as Zero here does (stepped group keys only where other keys need them)."""
    h = holder_of(c)
    ch = reference_choice(c, start, end)
    rec = _recorded(c, start, end) if convert else None
    if rec is not None and "frame" in rec:
        ch["frame"] = rec["frame"]
    opts = {"every_frame": every_frame} if convert else {"replace_all": not appending, "keyed_always": appending}
    changed = False
    if ch["frame"] is None:
        r = rebase(c, start, end, target=om.MMatrix(), **opts)
        changed = r["changed"]
        kept.append((_bare(c), ch["first"], ch["rest"]))
    else:
        times = _key_times(c, start, end) if start is not None else _key_times(c)
        first = _local(c, ch["frame"]) * local_zero(c).inverse()
        r = None
        if is_identity(first, 1e-7):
            normalise(c, start, end)            # the same rotation written as (180, 180, 180): make it read zero
        else:
            r = rebase(c, start, end, frame=ch["frame"], **opts)
            changed = r["changed"]
        if times and abs(ch["frame"] - times[0]) > 1e-6:
            moved.append((_bare(c), ch["frame"], ch["near"], ch["first"]))
    if done is not None and changed and r is not None:
        done.append(r)
    if start is not None:
        _record_reference(h, start, end, {"frame": ch["frame"], "near": ch["near"], "first": ch["first"], "rest": ch["rest"],
                                          "by": by}, replace=record_replace)
    return changed


def import_finish(handled, start, end, appending, log=None, kept=None, moved=None):
    """After the bake, and again after the importer's last key edit (a space switch after the bake changes what a
    control reads): each control gives the pose of its reference frame (reference_choice: the clip's first frame unless
    another keyed frame, or the rest frame, leaves clearly fewer frames near gimbal lock) to its group, and its keys in
    the range are rewritten on top of that. The world pose on every frame is what the bake made it. The choice is
    recorded on the group (reference_frames). kept gets (control, near lock from the first frame, near lock in the rest
    frame) for controls left in their rest frame; moved gets (control, frame, near lock there, near lock from the first
    frame) for controls zeroed on another frame. Returns the names it changed."""
    changed = []
    kept = kept if kept is not None else []
    moved = moved if moved is not None else []
    for c in sorted(handled):
        if _bare(c) in IMPORT_SKIP:
            continue
        if not _key_times(c, start, end):
            continue
        try:
            if _zero_by_rule(c, start, end, appending, kept, moved, "import", record_replace=not appending):
                changed.append(_bare(c))
        except ZeroPoseError as e:
            (log or (lambda m: None))("Zero pose: %s" % e)
    return changed


def snapshot(handled):
    """What the groups without keys hold, to put back when an import fails after it changed them."""
    out = {}
    for _c, h in (handled or {}).items():
        if not _key_times(h):
            out[h] = [cmds.getAttr("%s.%s" % (h, a)) for a in CHANNELS]
    return out


def restore(state):
    for h, values in (state or {}).items():
        if cmds.objExists(h) and not _key_times(h):
            for a, v in zip(CHANNELS, values):
                cmds.setAttr("%s.%s" % (h, a), v)
            _dirty(h)


# --------------------------------------------------------------------------- existing scenes

def clip_ranges(namespace=""):
    """[(start, end, name)] of the clips imported into this rig, from the import records on the game Root joint."""
    out = []
    try:
        from . import importer, scene as scenemod
        gs = scenemod.find_game_skeleton(namespace=namespace or None)
        root = gs.joints.get(0) if hasattr(gs, "joints") else None
        if root and cmds.attributeQuery(importer.CLIP_INFO_ATTR, node=root, exists=True):
            for rec in json.loads(cmds.getAttr("%s.%s" % (root, importer.CLIP_INFO_ATTR)) or "[]"):
                if not isinstance(rec, dict):
                    continue
                # importer records hold startFrame and endFrame (importer.record_import_on_root); the first version of this
                # function read "start" and "end", found no range and converted every scene over its whole timeline
                s, e = rec.get("startFrame", rec.get("start")), rec.get("endFrame", rec.get("end"))
                if s is not None and e is not None:
                    out.append((float(s), float(e), os.path.basename(rec.get("sourcePath") or "") or rec.get("name") or ""))
    except Exception:
        pass
    return sorted(set(out))


def candidates(namespace=""):
    """Controls with keys where zeroing clearly helps: [(control, frames near lock now, frames near lock zeroed on the best
    frame, that frame (None: the rest frame))]. Now: the control's own channels on its keys, whatever its group holds.
    Best: over the control's whole animation, the keyed frame or the rest frame that leaves the fewest (reference_choice);
    offered only when that is at least the margin fewer than now, so a control where Zero here changes nothing or makes
    it worse is not offered."""
    out = []
    for c, h in sorted(holders(namespace).items()):
        times = _key_times(c)
        if not times:
            continue
        now = near_frames(c, _locals(c, times))
        if not now:
            continue
        ch = reference_choice(c)
        best_n, best_f = min([(ch["best"][1], ch["best"][0]), (ch["rest"], None)], key=lambda x: (x[0], x[1] is None))
        if best_n <= now - ch["margin"]:
            out.append((_bare(c), now, best_n, best_f))
    return out


def convert_scene(namespace="", every_frame=False, log=None):
    """A scene animated before the groups existed (or with the import option off): every control with a group and keys
    gets zeroed per imported clip range (the import records), or over its whole animation where the scene has no
    record, on the reference frame the import would choose (reference_choice; a range the import recorded keeps its
    recorded frame); a control without keys that is off zero gives its pose to its group. The motion is kept on every
    frame (rebase keys frames between sparse keys where needed). One undo step.
    Returns {"ranges", "done", "failed", "kept", "moved", "line", "controls"}."""
    log = log or (lambda m: None)
    if not supported(namespace):
        raise ZeroPoseError(unsupported_message(namespace))
    ranges = clip_ranges(namespace)
    done, failed, kept, moved = [], [], [], []
    cmds.undoInfo(openChunk=True, chunkName="FO4 zero pose: convert the scene")
    try:
        for c in sorted(import_controls(namespace)):
            times = _key_times(c)
            spans = [(s, e) for s, e, _n in ranges if any(s - 1e-6 <= t <= e + 1e-6 for t in times)] if times else []
            covered = set(t for t in times for s, e in spans if s - 1e-6 <= t <= e + 1e-6)
            try:
                if not times:
                    r = rebase(c)
                    if r["changed"]:
                        done.append(r)
                elif not spans or len(covered) < len(times):
                    # keys outside every record: one zero for the whole animation
                    _zero_by_rule(c, None, None, False, kept, moved, "convert", False, convert=True, every_frame=every_frame, done=done)
                else:
                    for s, e in spans:
                        _zero_by_rule(c, s, e, False, kept, moved, "convert", False, convert=True, every_frame=every_frame, done=done)
            except ZeroPoseError as e:
                failed.append((_bare(c), str(e)))
    finally:
        cmds.undoInfo(closeChunk=True)
    names = sorted(set(r["control"] for r in done))
    line = ("Zero pose: %d control(s) converted over %d clip range(s): their groups hold the pose of each clip's reference "
            "frame (the first frame unless another is clearly better) and the controls read zero there (%s); %s.%s"
            % (len(names), len(ranges) or 1, ", ".join(names[:10]) + (" and %d more" % (len(names) - 10) if len(names) > 10 else ""),
               _motion_note(done), (" Not done: " + "; ".join("%s (%s)" % f for f in failed[:4])) if failed else "")) if names else \
        "Zero pose: nothing to convert, every control with a group already reads zero in its pose or has no pose."
    if moved:
        line += (" Zeroed on another frame than the first, where fewer frames sit near gimbal lock: %s."
                 % ", ".join("%s frame %g (%d frames against %d)" % m for m in moved[:8]))
    if kept:
        line += (" Kept in their rest frame, where fewer frames sit near gimbal lock: %s."
                 % ", ".join("%s (%d frames from the first frame against %d)" % k for k in kept[:8]))
    log(line)
    return {"ranges": ranges, "done": done, "failed": failed, "kept": kept, "moved": moved, "line": line, "controls": names}
