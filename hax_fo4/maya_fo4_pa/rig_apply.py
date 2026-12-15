"""Bake a retarget Result (or any PA frames) onto the power armor rig controls. Maya only.

    from maya_fo4_pa import retarget as rt, rig_apply
    rig_apply.apply(res, namespace="PA:", mode="fk")       # fk, ik or mixed (legs IK, arms FK)

Method: for every control that drives one game bone with a constant offset (AS FK controls,
IK controls, FO4 extras), the control's world matrix that puts the bone on its target is
    ctrl_target = ctrl_rest * inverse(bone_rest) * bone_target        (Maya row-vector order)
Controls are set parents first, frame by frame, keyed, and Euler values take the solution
closest to the previous frame. Controls of rotation-only bones get rotation only. Twist rings
are baked through twistOffset with the automatic twist off (the rig guide's bake recipe), and
spaces are set to their defaults first. The function returns a report that samples the game
joints back and compares them with the requested locals.
"""
import json
import math

import maya.cmds as cmds
import maya.api.OpenMaya as om

from . import skeletons as S

FINGER_NAMES = {1: "Thumb", 2: "Index", 3: "Middle", 4: "Ring", 5: "Pinky"}


def _ns(namespace):
    if not namespace:
        return ""
    return namespace if namespace.endswith(":") else namespace + ":"


def fk_pairs():
    """(control, game joint) in parent-first order for the FK body."""
    out = [("RootMotion_M", "Root"), ("RootX_M", "COM"), ("FKRoot_M", "Pelvis"), ("FKSpine1_M", "SPINE1"),
           ("FKSpine2_M", "SPINE2"), ("FKChest_M", "Chest"), ("FKNeck_M", "Neck"), ("FKHead_M", "HEAD")]
    for s, side in (("_R", "R"), ("_L", "L")):
        out += [("FKScapula" + s, side + "Arm_Collarbone"), ("FKShoulder" + s, side + "Arm_UpperArm"),
                ("FKElbow" + s, side + "Arm_ForeArm1"), ("FKWrist" + s, side + "Arm_Hand")]
        for d in range(1, 6):
            for k in (1, 2, 3):
                out.append(("FK%sFinger%d%s" % (FINGER_NAMES[d], k, s), "%sArm_Finger%d%d" % (side, d, k)))
        out += [("FKHip" + s, side + "Leg_Thigh"), ("FKKnee" + s, side + "Leg_Calf"),
                ("FKAnkle" + s, side + "Leg_Foot"), ("FKToes" + s, side + "Leg_Toe1")]
    return out


def _mm(plug):
    return om.MMatrix(cmds.getAttr(plug))


def _gm(t, q):
    tm = om.MTransformationMatrix()
    tm.setRotation(om.MQuaternion(q[0], q[1], q[2], q[3]))
    tm.setTranslation(om.MVector(*t), om.MSpace.kTransform)
    return tm.asMatrix()


def _set_ctrl(ctrl, world, prev, rotate_only, key_time):
    parent = cmds.listRelatives(ctrl, parent=True, fullPath=True)
    pw = _mm(parent[0] + ".worldMatrix[0]") if parent else om.MMatrix()
    opm = _mm(ctrl + ".offsetParentMatrix")
    local = world * (opm * pw).inverse()
    tm = om.MTransformationMatrix(local)
    order = cmds.getAttr(ctrl + ".rotateOrder")
    # local = rotateAxis * rotate * jointOrient * translate (jointOrient on a control that is a joint): the rotate
    # channels turn about the control's own rotate axis, inside its joint orient.
    ra = cmds.getAttr(ctrl + ".rotateAxis")[0]
    jo = cmds.getAttr(ctrl + ".jointOrient")[0] if cmds.nodeType(ctrl) == "joint" else (0.0, 0.0, 0.0)
    if max(abs(v) for v in tuple(ra) + tuple(jo)) > 1e-12:
        ram = om.MEulerRotation([math.radians(v) for v in ra]).asMatrix()
        jom = om.MEulerRotation([math.radians(v) for v in jo]).asMatrix()
        e = om.MTransformationMatrix(ram.inverse() * tm.asRotateMatrix() * jom.inverse()).rotation()
    else:
        e = tm.rotation()
    e.reorderIt(order)
    if ctrl in prev:
        e = e.closestSolution(prev[ctrl])
    prev[ctrl] = e
    vals = [math.degrees(e.x), math.degrees(e.y), math.degrees(e.z)]
    for a, v in zip(("rx", "ry", "rz"), vals):
        plug = "%s.%s" % (ctrl, a)
        if cmds.getAttr(plug, settable=True):
            cmds.setAttr(plug, v)
            cmds.setKeyframe(plug, time=key_time, value=v)
    if not rotate_only:
        t = tm.translation(om.MSpace.kTransform)
        for a, v in zip(("tx", "ty", "tz"), (t.x, t.y, t.z)):
            plug = "%s.%s" % (ctrl, a)
            if cmds.getAttr(plug, settable=True):
                cmds.setAttr(plug, v)
                cmds.setKeyframe(plug, time=key_time, value=v)


def master_placement(ns):
    """World transform P the rig's master control applies (power armor 1.3.0-pa: Master_M above Main moves
    everything, the game Root included, while fo4_game_space stays): world = rest world * P. Identity when
    the master is at rest or the rig has none."""
    info = ns + "fo4RigInfo"
    name = "Master_M"
    if cmds.objExists(info) and cmds.attributeQuery("master", node=info, exists=True):
        try:
            name = (json.loads(cmds.getAttr(info + ".master") or "{}") or {}).get("control") or name
        except Exception:
            pass
    node = ns + name
    if not cmds.objExists(node):
        return om.MMatrix()
    parent = cmds.listRelatives(node, parent=True, fullPath=True)
    # The node's local matrix at zero channels (rotate axis and pivots kept), so any control axis convention works.
    sel = om.MSelectionList()
    sel.add(node)
    tm = om.MFnTransform(sel.getDagPath(0)).transformation()
    tm.setTranslation(om.MVector(0.0, 0.0, 0.0), om.MSpace.kTransform)
    tm.setRotation(om.MEulerRotation(0.0, 0.0, 0.0, tm.rotationOrder()))
    tm.setScale([1.0, 1.0, 1.0], om.MSpace.kTransform)
    rest = tm.asMatrix() * _mm(node + ".offsetParentMatrix") * (_mm(parent[0] + ".worldMatrix[0]") if parent else om.MMatrix())
    return rest.inverse() * _mm(node + ".worldMatrix[0]")


def master_problem(ns):
    """A message when a scale reaches the armor, else None: the shared check of the human toolkit
    (maya_fo4.rig_utils.master_problem: Master_M and Main, and the world scale of every group above the rig, the game
    Root and fo4_game_space), so one walk is tested for both rigs (audit A13 item 6). The local copy below runs only when
    maya_fo4 cannot be imported beside this package."""
    try:
        from maya_fo4 import rig_utils as _shared
    except Exception:
        _shared = None
    if _shared is not None:
        return _shared.master_problem(ns.rstrip(":"))
    return _local_master_problem(ns)


def _local_master_problem(ns):
    info = ns + "fo4RigInfo"
    name = "Master_M"
    if cmds.objExists(info) and cmds.attributeQuery("master", node=info, exists=True):
        try:
            name = (json.loads(cmds.getAttr(info + ".master") or "{}") or {}).get("control") or name
        except Exception:
            pass
    for node in (ns + name, ns + "Main"):
        if not cmds.objExists(node):
            continue
        s = cmds.getAttr(node + ".scale")[0]
        if max(abs(v - 1.0) for v in s) > 1e-4:
            return ("The rig's %s has a scale of %.4f, %.4f, %.4f. A clip cannot hold a scaled character: set its scale "
                    "back to 1 (nothing was changed)." % (node, s[0], s[1], s[2]))
    # Every node above Master_M, Main and the game Root, and fo4_game_space, by world scale (offset parent matrices,
    # negative and non-uniform scale included; audit A12 N2).
    starts = [ns + name, ns + "Main", ns + "Root", ns + "fo4_game_space"]
    for start in starts:
        if not cmds.objExists(start):
            continue
        chain = [cmds.ls(start, long=True)[0]] if start.endswith("fo4_game_space") else []
        parent = cmds.listRelatives(start, parent=True, fullPath=True)
        while parent:
            chain.append(parent[0])
            parent = cmds.listRelatives(parent[0], parent=True, fullPath=True)
        for node in reversed(chain):
            m = _mm(node + ".worldMatrix[0]")
            s = om.MTransformationMatrix(m).scale(om.MSpace.kWorld)
            det = m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8]) + m[2] * (m[4] * m[9] - m[5] * m[8])
            if max(abs(v - 1.0) for v in s) > 1e-4 or det < 0:
                return ("%s above the armor has a world scale of %.4f, %.4f, %.4f%s. A clip cannot hold a scaled character: set "
                        "its scale (and that of every group above the rig) back to 1 (nothing was changed)."
                        % (node.split("|")[-1], s[0], s[1], s[2], " (mirrored)" if det < 0 else ""))
    return None


def apply(res, namespace="", mode="mixed", start=0, verify=True):
    ns = _ns(namespace)
    info = ns + "fo4RigInfo"
    if cmds.getAttr(info + ".skeleton") != "PowerArmor":
        raise RuntimeError("%s is not a power armor rig" % info)
    problem = master_problem(ns)
    if problem:
        raise RuntimeError(problem)
    if res.skel.first_person:
        raise RuntimeError("first person results go on the human rig (the PA first person skeleton is the human one)")
    ctrl_bone = json.loads(cmds.getAttr(info + ".controlBoneMap"))
    spaces = json.loads(cmds.getAttr(info + ".spaceSwitch"))
    # A retarget starts a new animation: bone lengths an imported HKX clip left on the game joints do not belong to it.
    bone_lengths_line = ""
    try:
        from maya_fo4 import bone_offsets
        bone_lengths_line = bone_offsets.clear_for_new_animation(ns.rstrip(":"))
        if bone_lengths_line:
            print("[PA retarget] " + bone_lengths_line)
    except Exception:
        pass
    # Targets are placed in game space times the master placement, so the result stands where Master_M put the armor.
    gs = _mm(ns + "fo4_game_space.worldMatrix[0]") * master_placement(ns)
    for c, sp in spaces.items():
        cmds.setAttr(ns + sp["plug"], sp["default"])
    if cmds.objExists(ns + "Main.weaponRest"):
        cmds.setAttr(ns + "Main.weaponRest", 0)
    arms_ik = mode == "ik"
    legs_ik = mode in ("ik", "mixed")
    for s in ("_L", "_R"):
        cmds.setAttr("%sFKIKArm%s.FKIKBlend" % (ns, s), 10 if arms_ik else 0)
        cmds.setAttr("%sFKIKLeg%s.FKIKBlend" % (ns, s), 10 if legs_ik else 0)
        cmds.setAttr("%sFKIKLeg%s.footLock" % (ns, s), 1.0)
        cmds.setAttr("%sFKIKArm%s.autoForearmTwist" % (ns, s), 0)
        cmds.setAttr("%sFKIKArm%s.autoUpperArmTwist" % (ns, s), 0)
        for plug in ("FKIKArm%s.FKIKBlend", "FKIKLeg%s.FKIKBlend", "FKIKLeg%s.footLock",
                     "FKIKArm%s.autoForearmTwist", "FKIKArm%s.autoUpperArmTwist"):
            cmds.setKeyframe(ns + plug % s, time=start)

    # Pairs: body FK (or IK), then every FO4 extra control from the rig's own table.
    pairs = []
    for c, b in fk_pairs():
        if not legs_ik or not any(x in c for x in ("FKHip", "FKKnee", "FKAnkle")):
            if not arms_ik or not any(x in c for x in ("FKShoulder", "FKElbow", "FKWrist")):
                pairs.append((c, b))
    ik = []
    if legs_ik:
        ik += [("IKLeg_R", "RLeg_Foot", "PoleLeg_R", ("RLeg_Thigh", "RLeg_Calf")),
               ("IKLeg_L", "LLeg_Foot", "PoleLeg_L", ("LLeg_Thigh", "LLeg_Calf"))]
    if arms_ik:
        ik += [("IKArm_R", "RArm_Hand", "PoleArm_R", ("RArm_UpperArm", "RArm_ForeArm1")),
               ("IKArm_L", "LArm_Hand", "PoleArm_L", ("LArm_UpperArm", "LArm_ForeArm1"))]
    extras = [(c, b) for c, b in sorted(ctrl_bone.items(), key=lambda cb: cmds.getAttr(ns + cb[1] + ".fo4HkxIndex"))
              if not c.startswith("Twist") and c not in dict(fk_pairs())]
    # weapon parts after the weapon, magazine children after the magazine: HKX order already does it
    rest = {}
    for c, b in pairs + [(c, b) for c, b, _p, _ch in ik] + extras:
        rest[c] = (_mm(ns + c + ".worldMatrix[0]"), _mm(ns + b + ".worldMatrix[0]"))
    for c, b, p, _ch in ik:
        rest[p] = (_mm(ns + p + ".worldMatrix[0]"), None)
    names = res.skel.names
    from .skeletons import maya_safe_name
    joint_of = {}
    for i, n in enumerate(names):
        j = maya_safe_name({"Spine1": "SPINE1", "Spine2": "SPINE2", "Head": "HEAD", "Weapon": "WEAPON"}.get(n, n))
        joint_of[j] = i
    translate_bones = set(cmds.getAttr(info + ".translateBones[%d]" % k)
                          for k in range(cmds.getAttr(info + ".translateBones", size=True)))
    # Bend direction of each IK chain in the upper bone's rest frame (Maya row-vector, game space
    # times fo4_game_space): the part of (knee - hip) across the hip-to-end line at rest.
    bend_dir = {}
    turn = om.MTransformationMatrix(master_placement(ns)).asRotateMatrix()
    for c, b, p, chain in ik:
        u, m, e = (_mm(ns + n + ".worldMatrix[0]") for n in (chain[0], chain[1], b))
        hu, hm, he = (om.MVector(x[12], x[13], x[14]) for x in (u, m, e))
        line = (he - hu).normal()
        # Knees bend forward (+Z in Maya world at rest), elbows backward.
        fwd = (om.MVector(0.0, 0.0, 1.0) if "Leg" in c else om.MVector(0.0, 0.0, -1.0)) * turn
        v = fwd - line * (fwd * line)
        bend_dir[chain[0]] = v.normal() * om.MTransformationMatrix(u).asRotateMatrix().inverse()
    # FK controls that hang below an IK chain (fingers below the wrist, toes below the ankle)
    # are set after the IK controls, so their parents are where IK puts them.
    late = set(c for c, b in pairs if ("Finger" in c and arms_ik) or ("FKToes" in c and legs_ik))
    prev = {}
    now = cmds.currentTime(q=True)
    targets_world = []
    for f, row in enumerate(res.frames):
        cmds.currentTime(start + f)
        gw = S.fk(res.skel, row)
        tw = {j: _gm(*gw[i]) * gs for j, i in joint_of.items()}
        targets_world.append(tw)
        for c, b in pairs:
            if c in late:
                continue
            cw, bw = rest[c]
            _set_ctrl(ns + c, cw * bw.inverse() * tw[b], prev, b not in translate_bones, start + f)
        # IK controls before fingers, toes and extras: hand-space extras read the game hand, which IK moves.
        for c, b, p, chain in ik:
            cw, bw = rest[c]
            _set_ctrl(ns + c, cw * bw.inverse() * tw[b], prev, False, start + f)
            # Pole: the knee (elbow) bend direction carried by the upper bone's own rotation, so a
            # nearly straight limb keeps a stable pole instead of flipping with a tiny bend.
            hip = om.MVector(tw[chain[0]][12], tw[chain[0]][13], tw[chain[0]][14])
            knee = om.MVector(tw[chain[1]][12], tw[chain[1]][13], tw[chain[1]][14])
            end = om.MVector(tw[b][12], tw[b][13], tw[b][14])
            line = (end - hip).normal()
            out = (knee - hip) - line * ((knee - hip) * line)
            if out.length() < 0.5:
                # nearly straight: the bend direction carried by the upper bone's rotation
                upper_rot = om.MTransformationMatrix(tw[chain[0]]).asRotateMatrix()
                out = om.MVector(bend_dir[chain[0]]) * upper_rot
                out = out - line * (out * line)
            pole = knee + out.normal() * 40.0
            pw = cmds.listRelatives(ns + p, parent=True, fullPath=True)
            pm = (_mm(ns + p + ".offsetParentMatrix") * (_mm(pw[0] + ".worldMatrix[0]") if pw else om.MMatrix()))
            local = om.MPoint(pole) * pm.inverse()
            for a, v in zip(("tx", "ty", "tz"), (local.x, local.y, local.z)):
                cmds.setAttr("%s%s.%s" % (ns, p, a), v)
                cmds.setKeyframe("%s%s.%s" % (ns, p, a), time=start + f)
        for c, b in [(c, b) for c, b in pairs if c in late] + extras:
            cw, bw = rest[c]
            _set_ctrl(ns + c, cw * bw.inverse() * tw[b], prev, b not in translate_bones, start + f)
        # Twist rings: upper arm twist bones through twistOffset (forearm twist bones stay at rest).
        for s, side in (("_R", "R"), ("_L", "L")):
            for ring, bone, base in (("TwistUpperArm1", "Arm_UpperTwist1", "Arm_UpperArm"),
                                     ("TwistUpperArm2", "Arm_UpperTwist2", "Arm_UpperArm"),
                                     ("TwistForeArm2", "Arm_ForeArm2", "Arm_ForeArm1"),
                                     ("TwistForeArm3", "Arm_ForeArm3", "Arm_ForeArm1")):
                tb, bb = side + bone, side + base
                axis_bone = side + ("Arm_ForeArm1" if "Upper" in ring else "Arm_Hand")
                tw_deg = _twist_from(res.skel, row, tb, bb, axis_bone)
                plug = "%s%s%s.twistOffset" % (ns, ring, s)
                cmds.setAttr(plug, tw_deg)
                cmds.setKeyframe(plug, time=start + f)
    cmds.currentTime(now)
    report = {"mode": mode, "frames": len(res.frames), "controls": len(pairs) + len(extras) + 2 * len(ik)}
    if bone_lengths_line:
        report["bone_lengths"] = bone_lengths_line
    if verify:
        report["check"] = sample_back(res, ns, start)
    return report


def _twist_from(skel, row, bone, base, axis_bone):
    """Twist of `bone` against `base` about the base-to-axis_bone direction, from rest, degrees."""
    ib, ia, ix = skel.index(bone), skel.index(base), skel.index(axis_bone)
    w = S.fk(skel, row)
    rel = S.tmul(S.tinv(w[ia]), w[ib])[1]
    rrel = S.tmul(S.tinv(skel.rest_world[ia]), skel.rest_world[ib])[1]
    from fo4hkx import mathutil as mu
    d = mu.qmul(mu.qconj(rrel), rel)            # change in the twist bone's own rest frame
    axis = mu.qrotate(mu.qconj(rrel), _unit(skel.rest_local[ix][0]) if skel.parents[ix] == ia
                      else _unit(mu.vsub(skel.rest_world[ix][0], skel.rest_world[ia][0])))
    p = d[0] * axis[0] + d[1] * axis[1] + d[2] * axis[2]
    a = math.degrees(2.0 * math.atan2(p, d[3]))
    while a > 180.0:
        a -= 360.0
    while a <= -180.0:
        a += 360.0
    return a


def _unit(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def sample_back(res, ns, start):
    """Read the rig's game joints on every frame and compare their locals (relative to the HKX
    parent) with the result. Returns max translation and rotation error per bone group."""
    from fo4hkx import mathutil as mu
    from .skeletons import maya_safe_name
    names = res.skel.names
    joints = [ns + maya_safe_name({"Spine1": "SPINE1", "Spine2": "SPINE2", "Head": "HEAD", "Weapon": "WEAPON"}.get(n, n))
              for n in names]
    gs = _mm(ns + "fo4_game_space.worldMatrix[0]") * master_placement(ns)
    worst = {}
    wpos = {}
    now = cmds.currentTime(q=True)
    for f, row in enumerate(res.frames):
        cmds.currentTime(start + f)
        world = [_mm(j + ".worldMatrix[0]") * gs.inverse() for j in joints]
        gw = S.fk(res.skel, row)
        for i, n in enumerate(names):
            d = math.sqrt(sum((world[i][12 + k] - gw[i][0][k]) ** 2 for k in range(3)))
            q = om.MTransformationMatrix(world[i]).rotation(asQuaternion=True)
            dr = mu.qangle_degrees((q.x, q.y, q.z, q.w), gw[i][1])
            e = wpos.setdefault(n, [0.0, 0.0])
            e[0] = max(e[0], d)
            e[1] = max(e[1], dr)
        for i, n in enumerate(names):
            p = res.skel.parents[i]
            loc = world[i] * world[p].inverse() if p >= 0 else world[i]
            tm = om.MTransformationMatrix(loc)
            t = tm.translation(om.MSpace.kTransform)
            q = tm.rotation(asQuaternion=True)
            dt = math.sqrt(sum((a - b) ** 2 for a, b in zip((t.x, t.y, t.z), row[i][0])))
            dr = mu.qangle_degrees((q.x, q.y, q.z, q.w), row[i][1])
            g = _group(n)
            w = worst.setdefault(g, [0.0, 0.0, ""])
            if dt > w[0]:
                w[0] = dt
            if dr > w[1]:
                w[1], w[2] = dr, "%s frame %d" % (n, f)
    cmds.currentTime(now)
    out = {g: {"max_translation": v[0], "max_rotation_deg": v[1], "worst": v[2]} for g, v in worst.items()}
    out["world"] = {n: {"position": v[0], "rotation_deg": v[1]} for n, v in wpos.items()}
    return out


def _group(n):
    low = n.lower()
    if "finger" in low:
        return "fingers"
    if low.startswith("weapon"):
        return "weapon"
    if "armor" in low or "pauldron" in low:
        return "armor"
    if "leg_" in low:
        return "legs"
    if "arm_" in low or low == "pipboybone":
        return "arms"
    if low.startswith("animobject") or low.startswith("cam"):
        return "props_camera"
    return "body"
