"""Clean-up steps mocap needs after the MoCap Matcher bake, which AdvancedSkeleton has no button for. Maya only.

    lock_feet(rig_ns, spans)        hold each IK foot still over its planted spans, blended in and out
    planted_spans(...)              planted spans from the source foot (speed and height)
    floor_fix(rig_ns, first, last)  raise or lower the body and IK feet so the lowest foot point meets the floor
    make_loop(rig_ns, first, last)  blend the last frames onto the first pose for cyclic clips
    trim(rig_ns, first, last, new_start)   drop keys outside a range and move the range to a new start
    reduce_keys(rig_ns, tolerance)  remove keys that the curve does not need (value tolerance)
    smooth(rig_ns, width)           smooth the baked curves (mocap jitter)

Every function works on the rig's animation controls only and is one undo step.
"""
import math

import maya.api.OpenMaya as om
import maya.cmds as cmds

from .fbxsource import world_matrix

BODY = ("RootX_M", "FKRoot_M", "FKSpine1_M", "FKSpine2_M", "FKChest_M", "FKNeck_M", "FKHead_M")
LIMB = ("FKScapula", "FKShoulder", "FKElbow", "FKWrist", "FKHip", "FKKnee", "FKAnkle", "FKToes", "IKArm", "IKLeg",
        "PoleArm", "PoleLeg", "IKToes")
FINGERS = ["FK%sFinger%d" % (f, k) for f in ("Thumb", "Index", "Middle", "Ring", "Pinky") for k in (1, 2, 3)]


def _ns(n):
    return (n.rstrip(":") + ":") if n else ""


class _chunk(object):
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        cmds.undoInfo(openChunk=True, chunkName=self.name)

    def __exit__(self, *a):
        cmds.undoInfo(closeChunk=True)
        return False


def animated_controls(rig_ns=""):
    ns = _ns(rig_ns)
    out = [ns + c for c in BODY]
    for base in LIMB + tuple(FINGERS):
        for s in ("_L", "_R"):
            out.append(ns + base + s)
    out.append(ns + "RootMotion_M")
    return [c for c in out if cmds.objExists(c)]


def _curves(controls, attrs=("tx", "ty", "tz", "rx", "ry", "rz")):
    out = []
    for c in controls:
        for a in attrs:
            if cmds.attributeQuery(a, node=c, exists=True):
                out += cmds.listConnections("%s.%s" % (c, a), s=True, d=False, type="animCurve") or []
    return out


def _frames(first, last):
    return [float(f) for f in range(int(math.ceil(first - 1e-6)), int(math.floor(last + 1e-6)) + 1)]


def _channel_frame(ctrl, t=None):
    """The frame a control's translate channels live in (offsetParentMatrix times the parent's world matrix), at time t.
    A control's translate channels are not world axes on every rig (rig 2.0.0 gives controls their game joint's axes)."""
    if t is not None and abs(cmds.currentTime(q=True) - t) > 1e-9:
        cmds.currentTime(t, edit=True, update=True)      # evaluated at the frame, as the sampler reads the rig
    return om.MMatrix(cmds.getAttr(ctrl + ".parentInverseMatrix[0]")).inverse()


def _world_to_channels(ctrl, world_vec, t=None):
    """Translate channel change (tx, ty, tz) that moves the control by world_vec (an om.MVector) at time t."""
    v = world_vec * _channel_frame(ctrl, t).inverse()
    return (v.x, v.y, v.z)


def move_in_world(ctrl, world_vec, first=None, last=None):
    """Move a control by world_vec (om.MVector) over [first, last] (every key there) or, unkeyed, now. Through the
    control's channel frame at each key time, so it works whatever axes the control's translate channels have."""
    plugs = [ctrl + "." + a for a in ("tx", "ty", "tz")]
    settable = [cmds.getAttr(p, settable=True) for p in plugs]
    times = set()
    for p in plugs:
        kw = {} if first is None else {"time": (first, last)}
        times.update(cmds.keyframe(p, q=True, tc=True, **kw) or [])
    if not times:
        d = _world_to_channels(ctrl, world_vec)
        for p, ok, x in zip(plugs, settable, d):
            if ok and abs(x) > 1e-12:
                cmds.setAttr(p, cmds.getAttr(p) + x)
        return 0
    times = sorted(times)
    now = cmds.currentTime(q=True)
    try:
        return _move_keys(ctrl, world_vec, plugs, settable, times)
    finally:
        cmds.currentTime(now, edit=True)


def _move_keys(ctrl, world_vec, plugs, settable, times):
    # every channel gets a key at every time any of them has one, so the move is exact on those keys
    for p, ok in zip(plugs, settable):
        if ok and cmds.keyframe(p, q=True, keyframeCount=True):
            for t in times:
                cmds.setKeyframe(p, insert=True, time=t)
    for t in times:
        d = _world_to_channels(ctrl, world_vec, t)
        for p, ok, x in zip(plugs, settable, d):
            if not ok or abs(x) < 1e-12:
                continue
            if cmds.keyframe(p, q=True, keyframeCount=True):
                v = cmds.keyframe(p, q=True, eval=True, time=(t, t))[0]
                cmds.setKeyframe(p, time=t, value=v + x)
            else:
                cmds.setKeyframe(p, time=t, value=cmds.getAttr(p, time=t) + x)
    return len(times)


def vertical_channel(ctrl, t=None):
    """"tx", "ty" or "tz": the translate channel of a control that runs closest to world up."""
    f = _channel_frame(ctrl, t)
    best, name = -1.0, "ty"
    for i, a in enumerate(("tx", "ty", "tz")):
        row = om.MVector(f[4 * i], f[4 * i + 1], f[4 * i + 2])
        d = abs(row.normal().y) if row.length() > 1e-12 else 0.0
        if d > best:
            best, name = d, a
    return name


def planted_spans(node, first, last, fps=30.0, speed=15.0, height=3.0, min_frames=3):
    """[(start, end)] frames where `node` moves slower than `speed` units per second within `height`
    units of its lowest point."""
    fr = _frames(first, last)
    pts = [om.MVector(*[world_matrix(node, f)[12 + k] for k in range(3)]) for f in fr]
    if len(pts) < 3:
        return []
    ymin = min(p.y for p in pts)
    flags = []
    for i in range(len(pts)):
        a, b = pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]
        dt = (min(len(pts) - 1, i + 1) - max(0, i - 1)) / fps
        flags.append((b - a).length() / dt < speed and pts[i].y - ymin < height)
    spans, i = [], 0
    while i < len(flags):
        if flags[i]:
            j = i
            while j + 1 < len(flags) and flags[j + 1]:
                j += 1
            if j - i + 1 >= min_frames:
                spans.append((fr[i], fr[j]))
            i = j + 1
        else:
            i += 1
    return spans


def lock_feet(rig_ns, spans, blend=3):
    """Hold IKLeg_L / IKLeg_R at the mean world position of each planted span (rotation untouched),
    with smooth blends over `blend` frames on each side. spans: {"L": [(a, b)], "R": [...]}.
    Returns {side: largest correction in units}."""
    ns = _ns(rig_ns)
    out = {}
    with _chunk("FO4 mocap: lock feet"):
        for side, sp in spans.items():
            ctrl = ns + "IKLeg_" + side
            if not cmds.objExists(ctrl) or not sp:
                continue
            par = cmds.listRelatives(ctrl, parent=True, fullPath=True)
            first = min(a for a, b in sp) - blend
            last = max(b for a, b in sp) + blend
            fr = _frames(first, last)
            wpos = {f: om.MVector(*[world_matrix(ctrl, f)[12 + k] for k in range(3)]) for f in fr}
            # correction per frame: inside a span the foot sits on the span mean; outside, the
            # correction at the span edge fades out over `blend` frames (the offset blends, the foot
            # is never pulled back towards where it stood, so a step keeps its own motion)
            delta = {f: om.MVector() for f in fr}
            weight = {f: 0.0 for f in fr}
            for a, b in sp:
                inside = [f for f in fr if a <= f <= b]
                if not inside:
                    continue
                mean = sum((wpos[f] for f in inside), om.MVector()) / float(len(inside))
                for f in inside:
                    delta[f], weight[f] = mean - wpos[f], 1.0
                for k in range(1, blend + 1):
                    x = 1.0 - k / float(blend + 1)
                    w = x * x * (3 - 2 * x)
                    for f, edge in ((a - k, a), (b + k, b)):
                        if f in weight and edge in wpos and w > weight[f]:
                            delta[f], weight[f] = (mean - wpos[edge]) * w, w
            worst = 0.0
            for f in fr:
                if weight[f] <= 0.0:
                    continue
                p = om.MPoint(wpos[f] + delta[f])
                worst = max(worst, delta[f].length())
                opm = om.MMatrix(cmds.getAttr(ctrl + ".offsetParentMatrix"))
                pinv = (opm * world_matrix(par[0], f)).inverse() if par else opm.inverse()
                loc = p * pinv
                for at, v in zip(("tx", "ty", "tz"), (loc.x, loc.y, loc.z)):
                    cmds.setKeyframe(ctrl + "." + at, time=f, value=v)
            out[side] = worst
    return out


def floor_fix(rig_ns, first, last, floor=0.0, mode="lowest", tolerance=0.05, frames=None, source_nodes=None):
    """Move the body (RootX_M) and both IK legs up or down by one amount so the lowest point of the
    game foot and toe joints, measured against their build pose heights, meets the floor.
    mode "lowest": lowest point to the floor; "penetration": only lift when below. source_nodes (the
    source's ankle and toe joints) makes the target's lowest point match the source's instead of the
    floor. frames limits the
    measurement to those frames (pass the planted spans: a foot lying on its side in a kneel or a
    fall is legitimately lower than its standing height). Returns the offset applied in units."""
    ns = _ns(rig_ns)
    joints = []
    for n in ("LLeg_Foot", "RLeg_Foot", "LLeg_Toe1", "RLeg_Toe1"):
        hit = cmds.ls(ns + n) or cmds.ls(n, recursive=True)      # any namespace depth (audit A12 N4)
        if hit:
            joints.append(hit[0])
    if not joints:
        return 0.0
    rest = {j: world_matrix(j, -1.0)[13] for j in joints}
    fr = sorted(set(frames)) if frames else _frames(first, last)
    low = min(world_matrix(j, f)[13] - rest[j] for f in fr for j in joints)
    if source_nodes:
        # match the source's own lowest point (each joint against its frame -1 reference height), so a
        # kneel or a fall where the source foot lies lower than standing is left alone
        srest = {n: world_matrix(n, -1.0)[13] for n in source_nodes}
        floor = min(world_matrix(n, f)[13] - srest[n] for f in fr for n in source_nodes)
    off = floor - low
    if mode == "penetration" and off <= 0:
        return 0.0
    if abs(off) < tolerance:
        return 0.0
    with _chunk("FO4 mocap: floor fix"):
        for c in ("RootX_M", "IKLeg_L", "IKLeg_R", "PoleLeg_L", "PoleLeg_R"):
            if not cmds.objExists(ns + c):
                continue
            # straight up in world, through each control's own channel frame (its translate channels need not be world axes)
            move_in_world(ns + c, om.MVector(0.0, off, 0.0), first, last)
    return off


def make_loop(rig_ns, first, last, blend_frames=8, keep_travel=True):
    """Blend the last `blend_frames` frames so the last frame equals the first one. With keep_travel
    the horizontal translation of RootX_M and RootMotion_M is left alone (a walk keeps moving)."""
    ns = _ns(rig_ns)
    n = 0
    with _chunk("FO4 mocap: make loop"):
        for c in animated_controls(rig_ns):
            # the travel is the horizontal motion in world; which channels carry it depends on the control's axes
            up = vertical_channel(c, first) if keep_travel and c in (ns + "RootX_M", ns + "RootMotion_M") else None
            for a in ("tx", "ty", "tz", "rx", "ry", "rz"):
                if up and a[0] == "t" and a != up:
                    continue
                plug = "%s.%s" % (c, a)
                if not cmds.keyframe(plug, q=True, keyframeCount=True):
                    continue
                v0 = cmds.keyframe(plug, q=True, eval=True, time=(first, first))[0]
                v1 = cmds.keyframe(plug, q=True, eval=True, time=(last, last))[0]
                d = v0 - v1
                if abs(d) < 1e-6:
                    continue
                for f in _frames(last - blend_frames, last):
                    x = (f - (last - blend_frames)) / float(blend_frames)
                    w = x * x * (3 - 2 * x)
                    v = cmds.keyframe(plug, q=True, eval=True, time=(f, f))[0]
                    cmds.setKeyframe(plug, time=f, value=v + d * w)
                n += 1
    return n


def trim(rig_ns, first, last, new_start=None):
    """Remove control keys outside [first, last]; with new_start, move the range to start there."""
    curves = _curves(animated_controls(rig_ns), ("tx", "ty", "tz", "rx", "ry", "rz", "FKIKBlend"))
    with _chunk("FO4 mocap: trim"):
        for cv in curves:
            times = cmds.keyframe(cv, q=True, tc=True) or []
            if not times:
                continue
            lo, hi = min(times), max(times)
            # keys on the range ends first, so cutting outside keeps the curve's shape inside
            for t in (first, last):
                if lo < t < hi:
                    cmds.setKeyframe(cv, insert=True, time=t)
            if lo < first - 1e-6:
                cmds.cutKey(cv, time=(lo - 1, first - 1e-3), clear=True)
            if hi > last + 1e-6:
                cmds.cutKey(cv, time=(last + 1e-3, hi + 1), clear=True)
        # cutKey deletes a curve whose keys all went, so only the curves that are left move
        curves = [c for c in curves if cmds.objExists(c)]
        if new_start is not None and abs(new_start - first) > 1e-6 and curves:
            cmds.keyframe(curves, e=True, relative=True, timeChange=new_start - first)
            last = last + (new_start - first)
            first = new_start
        cmds.playbackOptions(minTime=first, maxTime=last)
    return first, last


def reduce_keys(rig_ns, tolerance=0.01):
    """Remove keys the curves do not need (Maya's simplify filter). Returns (keys before, keys after)."""
    curves = _curves(animated_controls(rig_ns))
    before = sum(cmds.keyframe(c, q=True, keyframeCount=True) for c in curves)
    with _chunk("FO4 mocap: key reduction"):
        if curves:
            cmds.filterCurve(curves, filter="simplify", timeTolerance=0.05, tolerance=tolerance)
    after = sum(cmds.keyframe(c, q=True, keyframeCount=True) for c in curves)
    return before, after


def smooth(rig_ns, width=1.0, controls=None):
    """Smooth the baked curves (Maya's smooth filter over `width` seconds' neighbours)."""
    curves = _curves(controls or animated_controls(rig_ns))
    with _chunk("FO4 mocap: smooth"):
        if curves:
            cmds.filterCurve(curves, filter="smooth", timeTolerance=width)
            cmds.filterCurve([c for c in curves if cmds.nodeType(c) == "animCurveTA"], filter="euler")
    return len(curves)
