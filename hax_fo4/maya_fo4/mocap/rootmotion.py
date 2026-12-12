"""Root motion for a mocap clip on the FO4 rig. Maya only.

The MoCap Matcher drives RootX_M from the source hips, so all travel lands on the body and the
rig's RootMotion_M (which drives the game Root bone, the track the FO4 exporter extracts root
motion from) stays at the origin. Moving RootMotion_M afterwards does not move the body: the
body bones are constrained in world space, so the exported COM changes to compensate.

Modes:
    "source_root"  RootMotion_M follows the source's root bone (UE root): ground position and
                   heading, scaled with the source
    "hips"         RootMotion_M follows the ground projection of the rig's hips, smoothed over
                   half a second, no turn
    "auto"         source_root when the source root bone travels more than 2 units, else hips
                   when the hips end more than 10 units from where they start, else nothing
    "none"         leave RootMotion_M alone (travel stays on the hips)
"""
import math

import maya.api.OpenMaya as om
import maya.cmds as cmds

from . import presets as presetmod
from .fbxsource import world_matrix

REF_FRAME = -1.0


def _ns(n):
    return (n.rstrip(":") + ":") if n else ""


def _frames(first, last):
    f = int(math.floor(first + 1e-6))
    out = []
    while f <= last + 1e-6:
        out.append(float(f))
        f += 1
    return out


def _yaw_of(m, ref):
    """Heading change of matrix m against ref about world Y, radians."""
    r = om.MTransformationMatrix(m).asRotateMatrix() * om.MTransformationMatrix(ref).asRotateMatrix().inverse()
    v = om.MVector(0, 0, 1) * r
    return math.atan2(v.x, v.z)


def _unwrap(a):
    out = []
    for x in a:
        if out:
            while x - out[-1] > math.pi:
                x -= 2 * math.pi
            while x - out[-1] < -math.pi:
                x += 2 * math.pi
        out.append(x)
    return out


def _smooth(vals, radius):
    """Centred moving average whose window shrinks symmetrically at the ends, so the first and last
    values (start and end of the travel) stay exact."""
    n = len(vals)
    out = []
    for i in range(n):
        r = min(radius, i, n - 1 - i)
        out.append(sum(vals[i - r:i + r + 1]) / float(2 * r + 1))
    return out


def apply(info, preset, rig_namespace, mode, first, last, scale):
    ns = _ns(rig_namespace)
    ctrl = ns + "RootMotion_M"
    if not cmds.objExists(ctrl):
        return {"mode": "none", "reason": "no RootMotion_M on this rig"}
    frames = _frames(first, last)
    root_name = preset.get("root_bone")
    root = info["short"].get(root_name) if root_name else None
    if root is None and root_name:
        hits = cmds.ls("%s:%s" % (info["namespace"], root_name), long=True)
        root = hits[0] if hits else None
    src_path = []
    if root:
        src_path = [world_matrix(root, f) for f in frames]
        travel = max(math.hypot(m[12] - src_path[0][12], m[14] - src_path[0][14]) for m in src_path)
    else:
        travel = 0.0
    com = None
    for cand in (ns + "COM", ns + "RootX_M"):
        if cmds.objExists(cand):
            com = cand
            break
    hips = [world_matrix(com, f) for f in frames] if com else []
    hip_net = math.hypot(hips[-1][12] - hips[0][12], hips[-1][14] - hips[0][14]) if hips else 0.0
    chosen = mode
    if mode == "auto":
        chosen = "source_root" if travel > 2.0 else ("hips" if hip_net > 10.0 else "none")
    rep = {"mode": chosen, "requested": mode, "source_root_travel": travel, "hips_net_travel": hip_net}
    if chosen == "none":
        return rep
    if chosen == "source_root":
        if not src_path:
            return dict(rep, mode="none", reason="the source has no root bone")
        ref = world_matrix(root, REF_FRAME)
        xs = [m[12] for m in src_path]
        zs = [m[14] for m in src_path]
        yaw = _unwrap([_yaw_of(m, ref) for m in src_path])
        ref_xz = (ref[12], ref[14])
    else:
        r = 7
        xs = _smooth([m[12] for m in hips], r)
        zs = _smooth([m[14] for m in hips], r)
        yaw = [0.0] * len(frames)
        ref_xz = (xs[0], zs[0])
    # The control's own axes need not be world axes (its offset group can carry the game space turn),
    # so each frame's world matrix (turn about world Y, position on the ground) is converted into the
    # control's local channels through its parent and offsetParentMatrix.
    par = cmds.listRelatives(ctrl, parent=True, fullPath=True)
    opm = om.MMatrix(cmds.getAttr(ctrl + ".offsetParentMatrix"))
    order = cmds.getAttr(ctrl + ".rotateOrder")
    # The control's own rotate axis: its rotate channels turn about those axes (local = rotateAxis * rotate * translate),
    # so the keys below take it out whatever axis convention the rig builds its controls with.
    ra = cmds.getAttr(ctrl + ".rotateAxis")[0]
    ram = om.MEulerRotation([math.radians(v) for v in ra]).asMatrix()
    # a control that is a joint has a joint orient after its rotation (local = rotateAxis * rotate * jointOrient * translate)
    jo = cmds.getAttr(ctrl + ".jointOrient")[0] if cmds.nodeType(ctrl) == "joint" else (0.0, 0.0, 0.0)
    jom = om.MEulerRotation([math.radians(v) for v in jo]).asMatrix()
    for a in ("tx", "ty", "tz", "rx", "ry", "rz"):
        cmds.cutKey(ctrl + "." + a, clear=True)
        cmds.setAttr(ctrl + "." + a, 0.0)
    # the control's world matrix with zero channels, the frame every key is measured against
    base = ram * jom * opm * (world_matrix(par[0], frames[0]) if par else om.MMatrix())
    base_rot = om.MTransformationMatrix(base).asRotateMatrix()
    for a in ("tx", "ty", "tz", "rx", "ry", "rz"):
        cmds.setKeyframe(ctrl + "." + a, time=REF_FRAME, value=0.0)
    # the root starts at the origin with no turn, as the exporter's alignment to Root at frame 0 expects
    x0, z0 = xs[0], zs[0]
    yaw = [y - yaw[0] for y in yaw]
    prev = None
    for f, x, z, y in zip(frames, xs, zs, yaw):
        turn = om.MEulerRotation(0.0, y, 0.0).asMatrix()
        want = om.MTransformationMatrix(base_rot * turn)
        bt = om.MVector(base[12], base[13], base[14])
        want.setTranslation(bt + om.MVector(x - x0, 0.0, z - z0), om.MSpace.kWorld)
        pw = opm * (world_matrix(par[0], f) if par else om.MMatrix())
        loc = om.MTransformationMatrix(want.asMatrix() * pw.inverse())
        t = loc.translation(om.MSpace.kTransform)
        e = om.MTransformationMatrix(ram.inverse() * loc.asRotateMatrix() * jom.inverse()).rotation()
        e.reorderIt(order)
        if prev is not None:
            e = e.closestSolution(prev)
        prev = e
        for a, v in zip(("tx", "ty", "tz"), (t.x, t.y, t.z)):
            cmds.setKeyframe(ctrl + "." + a, time=f, value=v)
        for a, v in zip(("rx", "ry", "rz"), (e.x, e.y, e.z)):
            cmds.setKeyframe(ctrl + "." + a, time=f, value=math.degrees(v))
    rep.update({"end": [xs[-1] - x0, zs[-1] - z0], "end_yaw_deg": math.degrees(yaw[-1]),
                "travel": math.hypot(xs[-1] - x0, zs[-1] - z0)})
    return rep
