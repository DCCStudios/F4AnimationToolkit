"""Put a mocap skeleton into a reference pose that matches the rig's build pose. Maya only.

The AdvancedSkeleton MoCap Matcher connects with maintain-offset constraints, so whatever pose
the source and the rig have on the connect frame becomes their correspondence for the whole
clip. AdvancedSkeleton's own step 4 ("go to start and zero-out MoCap joints") gives a usable pose
only for skeletons whose zero rotation is a rest pose. UE4 and UE5 FBX exports keep the rest
orientation in the rotate channels (jointOrient is 0), so zero-out folds them into a straight
line. The user's own Skyrim importer solves the same problem with a stored reference pose keyed
on frame -1; this module does that for any skeleton:

    1. Rest pose of the source: a T pose frame in the file when there is one, else the stored
       rest of the preset (UE5 mannequin), else the skin cluster bind pose, else the first frame.
    2. Turned to face +Z with the hips over the origin, then every mapped bone is swung so it
       points where the rig's matching deform joint points in the build pose (hands also match
       the palm plane). Unmapped bones keep their rest pose.
    3. Keyed on frame -1 (keys of the clip are untouched, first-key tangents frozen so the clip's
       first segment keeps its shape).

The group that holds the source is scaled by the leg length ratio (matcher step 3) and placed
so the clip starts at the origin facing +Z (what the FO4 exporter's alignment expects).
"""
import math

import maya.api.OpenMaya as om
import maya.cmds as cmds

from . import presets as presetmod
from .fbxsource import world_matrix

REF_FRAME = -1.0
DIRECTION_CHILD = {
    "Root": "Spine1", "Spine1": "Spine2", "Spine2": "Chest", "Chest": "Neck", "Neck": "Head",
    "Scapula": "Shoulder", "Shoulder": "Elbow", "Elbow": "Wrist", "Wrist": "MiddleFinger1",
    "Hip": "Knee", "Knee": "Ankle", "Ankle": "Toes",
}
for _f in ("Thumb", "Index", "Middle", "Ring", "Pinky"):
    DIRECTION_CHILD["%sFinger1" % _f] = "%sFinger2" % _f
    DIRECTION_CHILD["%sFinger2" % _f] = "%sFinger3" % _f
# fallbacks when the preferred child is not mapped
DIRECTION_FALLBACK = {"Spine1": ["Chest", "Neck"], "Spine2": ["Neck"], "Root": ["Spine2", "Chest"],
                      "Chest": ["Head"], "Wrist": ["IndexFinger1", "RingFinger1"]}


def _ns(namespace):
    return (namespace.rstrip(":") + ":") if namespace else ""


def _vec(m):
    return om.MVector(m[12], m[13], m[14])


def _rot(m):
    return om.MTransformationMatrix(m).rotation(asQuaternion=True)


def _compose(q, t):
    tm = om.MTransformationMatrix()
    tm.setRotation(q)
    tm.setTranslation(om.MVector(t), om.MSpace.kTransform)
    return tm.asMatrix()


def rig_deform_positions(rig_ns=""):
    """World positions of the rig's AS deform joints (the matcher's left column), now."""
    ns = _ns(rig_ns)
    out = {}
    from .. import scene as scenemod
    for j in scenemod.skeleton_joints(cmds.listRelatives(ns + "DeformationSystem", allDescendents=True, type="joint") or []):
        out[j.split(":")[-1]] = om.MVector(cmds.xform(j, q=True, ws=True, t=True))
    return out


# --------------------------------------------------------------------------- source rest

def find_tpose_frame(info, preset, tolerance_deg=15.0):
    """First or last key frame where both arms are straight and horizontal and pointing outward."""
    ns = info["namespace"]
    names = {}
    for base in ("Shoulder", "Elbow", "Wrist"):
        for s in ("_L", "_R"):
            n = presetmod.source_name(preset, base + s, ns)
            if not n or not cmds.objExists(n):
                return None
            names[base + s] = n
    for frame in (info["first"], info["first"] + info["key_step"], info["last"]):
        ok = True
        for s in ("_L", "_R"):
            a = _vec(world_matrix(names["Shoulder" + s], frame))
            b = _vec(world_matrix(names["Elbow" + s], frame))
            c = _vec(world_matrix(names["Wrist" + s], frame))
            u, f = (b - a).normal(), (c - b).normal()
            horiz = math.degrees(math.asin(min(1.0, abs(u.y))))
            bend = math.degrees(u.angle(f))
            if horiz > tolerance_deg or bend > tolerance_deg or abs(u.x) < 0.8:
                ok = False
        if ok:
            return frame
    return None


def _bind_worlds(joints):
    """World matrices at bind from skin cluster bindPreMatrix, for the joints that have one."""
    out = {}
    for j in joints:
        for plug in cmds.listConnections(j + ".worldMatrix[0]", s=False, d=True, plugs=True, type="skinCluster") or []:
            sc, attr = plug.split(".", 1)
            if not attr.startswith("matrix["):
                continue
            idx = int(attr[7:-1])
            out[j] = om.MMatrix(cmds.getAttr("%s.bindPreMatrix[%d]" % (sc, idx))).inverse()
            break
    return out


def _file_rest(info, preset):
    """Rest worlds composed from the preset's stored rest locals (parent first)."""
    import json
    import os
    path = os.path.join(presetmod.DATA, preset["rest"]["file"])
    with open(path) as fh:
        data = json.load(fh)["joints"]
    worlds = {}

    def solve(name):
        if name in worlds:
            return worlds[name]
        d = data[name]
        q = om.MQuaternion(*d["q"])
        loc = _compose(q, d["t"])
        p = d.get("parent")
        w = loc * solve(p) if p in data else loc
        worlds[name] = w
        return w
    out = {}
    for short, full in info["short"].items():
        if short in data:
            out[full] = solve(short)
    return out


def source_rest(info, preset, log=None):
    """(method, {joint full path: rest world MMatrix in import space}) for every joint it can."""
    log = log or (lambda m: None)
    joints = info["joints"]
    tp = find_tpose_frame(info, preset)
    if tp is not None:
        info["tpose_frame"] = tp
        return "T pose frame %g" % tp, {j: world_matrix(j, tp) for j in joints}
    rest = preset.get("rest") or {}
    if rest.get("method") == "file":
        try:
            r = _file_rest(info, preset)
            if len(r) >= 0.5 * len(joints):
                return "stored rest pose (%s)" % rest["file"], r
        except Exception as exc:
            log("stored rest pose not usable: %s" % exc)
    b = _bind_worlds(joints)
    if len(b) >= 10:
        fill = {j: world_matrix(j, info["first"]) for j in joints if j not in b}
        b.update(fill)
        return "skin cluster bind pose", b
    return "first frame (no rest pose found)", {j: world_matrix(j, info["first"]) for j in joints}


# --------------------------------------------------------------------------- alignment

def _parent_joint(j, joints_set):
    p = cmds.listRelatives(j, parent=True, fullPath=True)
    while p:
        if p[0] in joints_set:
            return p[0]
        p = cmds.listRelatives(p[0], parent=True, fullPath=True)
    return None


def _order(joints):
    return sorted(joints, key=lambda j: j.count("|"))


def _from_to(a, b):
    a, b = a.normal(), b.normal()
    return om.MQuaternion(a, b)


def aligned_rest(info, preset, rest, rig_pos, log=None):
    """Rest worlds turned to face +Z over the origin, then mapped bones swung onto the rig's directions.

    Returns ({joint: world MMatrix, unit scale}, report)."""
    log = log or (lambda m: None)
    ns = info["namespace"]
    joints = [j for j in _order(info["joints"]) if j in rest]
    jset = set(joints)
    parent = {j: _parent_joint(j, jset) for j in joints}
    local = {}
    for j in joints:
        p = parent[j]
        local[j] = rest[j] * rest[p].inverse() if p else rest[j]
    top = [j for j in joints if parent[j] is None]
    # mapped joints
    as_of = {}
    for base in preset["joints"]:
        for side in ("_M", "_L", "_R"):
            src = presetmod.source_name(preset, base + side, ns)
            if src:
                hit = [j for j in joints if j.endswith("|" + src) or j.split("|")[-1] == src]
                if hit:
                    as_of[hit[0]] = base + side
    src_of = {v: k for k, v in as_of.items()}

    def fk(locs):
        w = {}
        for j in joints:
            p = parent[j]
            w[j] = locs[j] * w[p] if p else locs[j]
        return w

    # facing and placement from the hips
    w = fk(local)
    hl, hr = src_of.get("Hip_L"), src_of.get("Hip_R")
    if hl and hr:
        left = _vec(w[hl]) - _vec(w[hr])
        fwd = left ^ om.MVector(0, 1, 0)
        fwd.y = 0.0
        yaw = math.atan2(fwd.x, fwd.z) if fwd.length() > 1e-6 else 0.0
    else:
        yaw = 0.0
    turn = om.MTransformationMatrix()
    turn.setRotation(om.MEulerRotation(0.0, -yaw, 0.0))
    turn = turn.asMatrix()
    pelvis = src_of.get("Root_M")
    for j in top:
        local[j] = local[j] * turn
    w = fk(local)
    if pelvis:
        p = _vec(w[pelvis])
        shift = om.MMatrix()
        shift.setElement(3, 0, -p.x)
        shift.setElement(3, 2, -p.z)
        for j in top:
            local[j] = local[j] * shift
    report = {"facing_turn_deg": math.degrees(yaw), "swing_deg": {}}

    def chain_pos(locs, j, c):
        """World position of c with the current locals (FK of the whole skeleton is cheap enough)."""
        return _vec(fk(locs)[c])

    for j in joints:
        a = as_of.get(j)
        if not a:
            continue
        base, side = a[:-2], a[-2:]
        cands = [DIRECTION_CHILD.get(base)] + DIRECTION_FALLBACK.get(base, [])
        child, rig_child = None, None
        for cb in cands:
            if not cb:
                continue
            if src_of.get(cb + side) and (cb + side) in rig_pos and a in rig_pos:
                child, rig_child = src_of[cb + side], cb + side
                break
        if not child:
            continue
        wcur = fk(local)
        d_src = _vec(wcur[child]) - _vec(wcur[j])
        d_rig = rig_pos[rig_child] - rig_pos[a]
        if d_src.length() < 1e-6 or d_rig.length() < 1e-6:
            continue
        q = _from_to(d_src, d_rig)
        ang = math.degrees(d_src.angle(d_rig))
        if base == "Wrist":
            # second axis: the palm line from index to pinky knuckles
            si, sp = src_of.get("IndexFinger1" + side), src_of.get("PinkyFinger1" + side)
            if si and sp and ("IndexFinger1" + side) in rig_pos and ("PinkyFinger1" + side) in rig_pos:
                v_src = (_vec(wcur[si]) - _vec(wcur[sp])).rotateBy(q)
                v_rig = rig_pos["IndexFinger1" + side] - rig_pos["PinkyFinger1" + side]
                axis = d_rig.normal()
                a1 = v_src - axis * (v_src * axis)
                a2 = v_rig - axis * (v_rig * axis)
                if a1.length() > 1e-6 and a2.length() > 1e-6:
                    q = q * _from_to(a1, a2)
        report["swing_deg"][a] = round(ang, 2)
        wq = _rot(wcur[j]) * q
        p = parent[j]
        newworld = _compose(wq, _vec(wcur[j]))
        local[j] = newworld * wcur[p].inverse() if p else newworld
    return fk(local), report


# --------------------------------------------------------------------------- group placement

def leg_length_positions(p_hip, p_ankle):
    return abs(p_hip.y - p_ankle.y)


def scale_for_rig(aligned, info, preset, rig_pos):
    """Source scale that gives the source the rig's leg length (hip joint height over the ankle)."""
    ns = info["namespace"]
    src = {}
    for a in ("Hip_L", "Ankle_L", "Hip_R", "Ankle_R"):
        n = presetmod.source_name(preset, a, ns)
        hit = [j for j in aligned if j.split("|")[-1] == n]
        if not hit:
            return None
        src[a] = _vec(aligned[hit[0]])
    s_len = 0.5 * (leg_length_positions(src["Hip_L"], src["Ankle_L"]) + leg_length_positions(src["Hip_R"], src["Ankle_R"]))
    r_len = 0.5 * (leg_length_positions(rig_pos["Hip_L"], rig_pos["Ankle_L"]) +
                   leg_length_positions(rig_pos["Hip_R"], rig_pos["Ankle_R"]))
    return r_len / s_len if s_len > 1e-6 else None


def start_alignment(info, preset, frame):
    """(yaw radians, pelvis xz) of the source at a frame in import space, from its hips."""
    ns = info["namespace"]
    hl = presetmod.source_name(preset, "Hip_L", ns)
    hr = presetmod.source_name(preset, "Hip_R", ns)
    pv = presetmod.source_name(preset, "Root_M", ns)
    a = _vec(world_matrix(info["short"][hl.split(":")[-1]], frame))
    b = _vec(world_matrix(info["short"][hr.split(":")[-1]], frame))
    p = _vec(world_matrix(info["short"][pv.split(":")[-1]], frame))
    fwd = (a - b) ^ om.MVector(0, 1, 0)
    yaw = math.atan2(fwd.x, fwd.z)
    return yaw, (p.x, p.z)


def place_group(info, scale, yaw=0.0, offset_xz=(0.0, 0.0)):
    """Scale about the origin, turn by -yaw about Y, then move the start point to the origin."""
    g = info["group"]
    for a in ("sx", "sy", "sz"):
        cmds.setAttr(g + "." + a, scale)
    cmds.setAttr(g + ".ry", -math.degrees(yaw))
    c, s = math.cos(-yaw), math.sin(-yaw)
    x, z = offset_xz
    rx, rz = c * x + s * z, -s * x + c * z
    cmds.setAttr(g + ".tx", -scale * rx)
    cmds.setAttr(g + ".tz", -scale * rz)
    return {"scale": scale, "yaw_deg": math.degrees(yaw), "offset_xz": offset_xz}


# --------------------------------------------------------------------------- keying the pose

def _freeze_first_key(plug):
    cur = cmds.listConnections(plug, s=True, d=False, type="animCurve")
    if not cur:
        return None
    c = cur[0]
    times = cmds.keyframe(c, q=True, tc=True) or []
    if times:
        try:
            cmds.keyTangent(c, e=True, time=(times[0], times[0]), inTangentType="fixed", outTangentType="fixed")
        except Exception:
            pass
    return c


def _key_value(plug, value, time, first):
    """Key plug at `time` with a stepped out tangent, keeping the clip's own values elsewhere."""
    if not cmds.getAttr(plug, settable=True):
        return False
    curve = _freeze_first_key(plug)
    if curve is None:
        old = cmds.getAttr(plug)
        cmds.setKeyframe(plug, time=first, value=old)
    cmds.setKeyframe(plug, time=time, value=value)
    cmds.keyTangent(plug, e=True, time=(time, time), outTangentType="step")
    return True


def key_reference_pose(info, worlds_unit, scale, time=REF_FRAME, translate_joints=()):
    """Key the source joints so their world matrices equal worlds_unit (unit-scale, rig frame) times the
    group scale, on `time`. Parent first. translate_joints get translation too. Returns the count."""
    g = info["group"]
    gm = world_matrix(g, time)
    S = om.MMatrix()
    for i in range(3):
        S.setElement(i, i, scale)
    first = info["first"]
    n = 0
    cmds.currentTime(time, edit=True)
    for j in _order(list(worlds_unit)):
        desired = worlds_unit[j] * S
        par = cmds.listRelatives(j, parent=True, fullPath=True)
        pw = world_matrix(par[0], time) if par else om.MMatrix()
        loc = desired * pw.inverse()
        tm = om.MTransformationMatrix(loc)
        q = tm.rotation(asQuaternion=True)
        jo = om.MQuaternion()
        if cmds.objectType(j) == "joint":
            jo = om.MEulerRotation(*[math.radians(v) for v in cmds.getAttr(j + ".jointOrient")[0]]).asQuaternion()
        ra = om.MEulerRotation(*[math.radians(v) for v in cmds.getAttr(j + ".rotateAxis")[0]]).asQuaternion()
        r = ra.inverse() * q * jo.inverse()
        e = r.asEulerRotation()
        e.reorderIt(cmds.getAttr(j + ".rotateOrder"))
        for a, v in zip(("rx", "ry", "rz"), (e.x, e.y, e.z)):
            _key_value(j + "." + a, math.degrees(v), time, first)
        if j in translate_joints:
            t = tm.translation(om.MSpace.kTransform)
            for a, v in zip(("tx", "ty", "tz"), (t.x, t.y, t.z)):
                _key_value(j + "." + a, v, time, first)
        n += 1
    return n


def check_pose(info, worlds_unit, scale, time=REF_FRAME):
    """Largest rotation (degrees) and position (units) error of the keyed reference pose."""
    worst_r, worst_t = 0.0, 0.0
    for j, w in worlds_unit.items():
        m = world_matrix(j, time)
        wr = _rot(w)
        mr = _rot(m)
        worst_r = max(worst_r, math.degrees(2 * math.acos(min(1.0, abs(wr.x * mr.x + wr.y * mr.y + wr.z * mr.z + wr.w * mr.w)))))
    return worst_r


def reorder_pole_children(info, preset):
    """Put the hand and foot first under the elbow and knee joints. The matcher's pole vector setup
    takes the first child transform as the end of the limb; UE skeletons list twist and corrective
    joints first. Returns the list of joints moved."""
    moved = []
    ns = info["namespace"]
    for base, child in (preset.get("pole_children") or {}).items():
        for side in ("_L", "_R"):
            mid = presetmod.source_name(preset, base + side, ns)
            fake = dict(preset)
            fake = {"joints": {"X": child}, "side": preset["side"]}
            end = presetmod.source_name(fake, "X" + side, ns)
            if not (mid and end and cmds.objExists(mid) and cmds.objExists(end)):
                continue
            kids = cmds.listRelatives(mid, children=True, type="transform") or []
            if kids and kids[0].split(":")[-1] != end.split(":")[-1]:
                cmds.reorder(end, front=True)
                moved.append(end)
    return moved
