"""What an import onto the rig can reproduce, and how close the result came.

    rows = bone_coverage(mapping, real_joints, kind, limb_modes, twist_mode, namespace)
    gaps, ignored = coverage_gaps(rows, clip, kind)
    summary = fidelity(clip, sampled, kind, rows)

bone_coverage builds one row per game bone from the control map, the rig's own
fo4RigInfo.controlBoneMap (already merged into the mapping by the importer) and each game
joint's fo4AllowTranslate. A row names the path that reproduces the bone's rotation and its
translation, or says why there is none. coverage_gaps checks a clip against the table: a
bone the clip rotates with no rotation path, or a translating bone the clip moves with no
translation path, is a gap, and the importer's self test fails on it. A channel the rig
ignores by design (translation on a rotation-only bone, scale) is listed with its size.

fidelity compares the clip with what the rig's game joints show after the import.
Pure Python apart from reading joint attributes in bone_coverage.
"""
import maya.cmds as cmds

from . import qsmath as qm
from . import scene as scenemod
from . import skeleton_data

ROT_EPS = 0.01          # degrees: a rotation track differs from the reference pose
POS_EPS = 1e-3          # units: a translation track differs from the reference pose
SCALE_EPS = 1e-3
KEY_BONES = ("LArm_Hand", "RArm_Hand", "LLeg_Calf", "RLeg_Calf", "LLeg_Foot", "RLeg_Foot", "Head", "Weapon")
# Upper arm, forearm and twist bones: their roll is the IK chain's when an arm is imported in IK.
ARM_ROLL_PREFIXES = ("larm_upperarm", "larm_forearm", "larm_uppertwist", "rarm_upperarm", "rarm_forearm", "rarm_uppertwist")


def _allow_translate(real_joints, index, translate_names, bone):
    joint = real_joints.get(index)
    if joint and cmds.objExists(joint) and cmds.attributeQuery(scenemod.ALLOW_TRANSLATE_ATTR, node=joint, exists=True):
        return bool(cmds.getAttr(joint + "." + scenemod.ALLOW_TRANSLATE_ATTR))
    if translate_names is not None:
        return bone.lower() in translate_names
    return True


def _translate_names(namespace):
    info = scenemod.rig_info_for(namespace or "")
    if not info or not cmds.attributeQuery("translateBones", node=info, exists=True):
        return None
    out = set()
    for i in cmds.getAttr(info + ".translateBones", multiIndices=True) or []:
        name = cmds.getAttr("%s.translateBones[%d]" % (info, i)) or ""
        j = cmds.ls(scenemod._ns_name(namespace or "", name), long=True) or []
        if j and cmds.attributeQuery(scenemod.HKX_NAME_ATTR, node=j[0], exists=True):
            name = cmds.getAttr(j[0] + "." + scenemod.HKX_NAME_ATTR) or name
        out.add(name.lower())
    return out


def _free(ctrl, axes):
    out = []
    for a in axes:
        try:
            plug = "%s.%s" % (ctrl, a)
            if cmds.attributeQuery(a, node=ctrl, exists=True) and cmds.getAttr(plug, settable=True) and cmds.getAttr(plug, keyable=True):
                out.append(a)
        except Exception:
            pass
    return out


def bone_coverage(mapping, real_joints, kind, limb_modes, twist_mode, namespace="", find_control=None, bone_index=None):
    """One row per bone of the skeleton: {"bone", "index", "allow_translate", "rotation", "translation", "approx", "notes"}.

    rotation and translation hold the text of the path (control and constraint), or None.
    approx is True when the path is a rig rule that is not exact (autotwist, an IK solve).
    find_control(name) returns the control's long name or None, bone_index(name) the bone index.
    """
    skel = skeleton_data.get(kind)
    names = _translate_names(namespace)
    rows = {}
    for i, bone in enumerate(skel.bones):
        rows[i] = {"bone": bone, "index": i, "allow_translate": _allow_translate(real_joints, i, names, bone),
                   "rotation": None, "translation": None, "approx": False, "notes": []}
    for e in mapping.get("controls", []):
        limb, group = e.get("limb"), e.get("group", "body")
        if limb and group in ("fk", "ik") and limb_modes.get(limb, "fk") != group:
            continue
        ctrl = find_control(e["control"]) if find_control else e["control"]
        if not ctrl:
            continue
        bones = e.get("bones") or [e.get("bone")]
        idx = [bone_index(b) if bone_index else skel.index(b) for b in bones]
        if min(idx) < 0:
            continue
        kind_c = e.get("constraint", "orient")
        if kind_c == "pole":
            # The IK solve places the upper and middle bone. Their roll about their own axis is the chain's.
            for i in idx[:2]:
                r = rows[i]
                if r["rotation"] is None:
                    r["rotation"] = "IK solve (%s and %s)" % (e["control"], "the IK end control")
                    r["approx"] = True
                    r["notes"].append("the IK chain sets the roll about the bone's own axis")
            continue
        r = rows[idx[0]]
        free_t = _free(ctrl, ("tx", "ty", "tz"))
        free_r = _free(ctrl, ("rx", "ry", "rz"))
        if kind_c in ("orient", "parent") and free_r:
            r["rotation"] = "%s (%s constraint, rotation)" % (e["control"], kind_c)
            r["approx"] = False
        if kind_c in ("parent", "point") and free_t:
            if r["allow_translate"]:
                r["translation"] = "%s (%s constraint, translation)" % (e["control"], kind_c)
    for e in mapping.get("twist", []):
        ctrl = find_control(e["control"]) if find_control else e["control"]
        i = bone_index(e["bone"]) if bone_index else skel.index(e["bone"])
        if not ctrl or i < 0:
            continue
        r = rows[i]
        if twist_mode == "bake":
            r["rotation"] = "%s.%s keyed from the clip (twist ring)" % (e["control"], e.get("offset_attr") or "twistOffset")
            r["notes"].append("a ring turns about the bone axis only; swing off that axis is not reproduced")
            r["approx"] = False
        else:
            r["rotation"] = "rig rule: automatic twist (%s)" % (e.get("autotwist_attr") or "autotwist")
            r["approx"] = True
            r["notes"].append("the rig computes this twist from the hand or the upper arm, not from the clip")
    for r in rows.values():
        if r["rotation"] is None:
            r["reason_rotation"] = "no control in the map or in fo4RigInfo.controlBoneMap drives this bone"
        if r["translation"] is None:
            r["reason_translation"] = ("the rig drives this bone in rotation only (fo4AllowTranslate off), as vanilla clips do"
                                       if not r["allow_translate"] else "no control with a free translation drives this bone")
    return rows


def _rot_dev(row_q, ref_q):
    return qm.q_angle_deg(row_q, ref_q)


def coverage_gaps(rows, clip, kind):
    """Check a clip against the coverage table. Returns (gaps, ignored).

    gaps: [text] for a bone the clip rotates without a rotation path, or a translating bone
    the clip moves without a translation path. ignored: [(bone, channel, size, reason)] for
    channels the rig does not reproduce by design.
    """
    skel = skeleton_data.get(kind)
    gaps, ignored = [], []
    for t, b in enumerate(clip["bone_indices"]):
        if b not in rows:
            continue
        r = rows[b]
        ref = skel.reference_pose[b] if b < len(skel) else ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1))
        rot = max(_rot_dev(row[t][1], ref[1]) for row in clip["frames"])
        pos = max(qm.v_len(qm.v_sub(row[t][0], ref[0])) for row in clip["frames"])
        scl = max(max(abs(s - 1.0) for s in row[t][2]) for row in clip["frames"])
        if rot > ROT_EPS and r["rotation"] is None:
            gaps.append("%s: the clip rotates it by up to %.3f degrees and %s" % (r["bone"], rot, r.get("reason_rotation")))
        if pos > POS_EPS and r["translation"] is None:
            if r["allow_translate"]:
                gaps.append("%s: the clip moves it by up to %.4f units and %s" % (r["bone"], pos, r.get("reason_translation")))
            else:
                ignored.append((r["bone"], "translation", pos, r.get("reason_translation")))
        if scl > SCALE_EPS:
            ignored.append((r["bone"], "scale", scl, "the rig has no bone scale (controls have scale locked); the game scales the whole actor"))
    return gaps, ignored


def _full_rows(clip, skel):
    track_of = {b: t for t, b in enumerate(clip["bone_indices"])}
    return [[row[track_of[i]] if i in track_of else skel.reference_pose[i] for i in range(len(skel))] for row in clip["frames"]]


def fidelity(clip, sampled, kind, rows=None, ignored=None):
    """Compare a clip with the game joints sampled after the import.

    Returns {"per_bone": {bone: (max local translation, max local rotation deg, max world position, max world rotation deg)},
             "key_bones": {bone: (world units, world degrees)}, "ignored": [...], "frames": n,
             "worst_rotation": (bone, deg), "worst_translation": (bone, units)}.
    Bones the clip has no track for are left out. Frames are compared one to one, so the
    sampled clip must be taken at the clip's own rate over the same range.
    """
    skel = skeleton_data.get(kind)
    src = _full_rows(clip, skel)
    n = min(len(src), len(sampled["frames"]))
    have = set(clip["bone_indices"])
    per = {}
    for f in range(n):
        ra, rb = src[f], sampled["frames"][f]
        wa = qm.world_transforms(ra, skel.parents)
        wb = qm.world_transforms(rb, skel.parents)
        for i, bone in enumerate(skel.bones):
            if i not in have:
                continue
            e = per.setdefault(bone, [0.0, 0.0, 0.0, 0.0])
            e[0] = max(e[0], qm.v_len(qm.v_sub(ra[i][0], rb[i][0])))
            e[1] = max(e[1], qm.q_angle_deg(ra[i][1], rb[i][1]))
            e[2] = max(e[2], qm.v_len(qm.v_sub(wa[i][0], wb[i][0])))
            e[3] = max(e[3], qm.q_angle_deg(wa[i][1], wb[i][1]))
    key = {}
    for b in KEY_BONES:
        i = skel.index(b)
        if i >= 0 and skel.bones[i] in per:
            v = per[skel.bones[i]]
            key[skel.bones[i]] = (v[2], v[3])
    wr = max(per.items(), key=lambda kv: kv[1][1]) if per else ("", [0, 0, 0, 0])
    wt = max(per.items(), key=lambda kv: kv[1][0]) if per else ("", [0, 0, 0, 0])
    out = {"per_bone": {k: tuple(v) for k, v in per.items()}, "key_bones": key, "frames": n,
           "worst_rotation": (wr[0], wr[1][1]), "worst_translation": (wt[0], wt[1][0]),
           "ignored": list(ignored or [])}
    if rows is not None:
        approx, twist = {}, {}
        for r in rows.values():
            if r["approx"] and r["bone"] in per:
                approx[r["bone"]] = (r["rotation"], per[r["bone"]][1])
            if r["rotation"] and "twist" in r["rotation"].lower() and r["bone"] in per:
                twist[r["bone"]] = (r["rotation"], per[r["bone"]][1])
        out["approximate"] = approx
        out["twist"] = twist
    return out


def summary_lines(fid, limit=8):
    """Short text for the import log and the panel."""
    lines = []
    if not fid:
        return lines
    ctx = fid.get("context") or {}
    kb = fid.get("key_bones") or {}
    if kb:
        lines.append("World error of hands, knees, feet, head and weapon: " + ", ".join(
            "%s %.4f u %.3f deg" % (b, v[0], v[1]) for b, v in kb.items()))
    per = dict(fid.get("per_bone") or {})
    roll = {}
    if ctx.get("ik_arms") and skeleton_data.is_first(ctx.get("kind")):
        # First person arms in IK: one plain sentence instead of a long list of large angles.
        roll = {b: v for b, v in per.items() if b.lower().startswith(ARM_ROLL_PREFIXES)}
        if roll:
            wb, wv = max(roll.items(), key=lambda kv: kv[1][1])
            hands = [kb[h][0] for h in ("LArm_Hand", "RArm_Hand") if h in kb]
            lines.append("First person arms in IK: the IK chain sets the roll of the upper arms, forearms and twist bones (up to "
                         "%.1f degrees, on %s) while the hands stay within %.4f units of the clip. That is how the IK arm works; "
                         "pick \"Exact copy of the clip\" to copy the roll." % (wv[1], wb, max(hands) if hands else 0.0))
            for b in roll:
                per.pop(b, None)
    worst = sorted(per.items(), key=lambda kv: -kv[1][1])[:limit]
    if worst:
        lines.append("Largest local rotation differences: " + ", ".join("%s %.3f deg" % (b, v[1]) for b, v in worst))
    worst_t = sorted(per.items(), key=lambda kv: -kv[1][0])[:limit]
    if worst_t and worst_t[0][1][0] > POS_EPS:
        lines.append("Largest local translation differences: " + ", ".join("%s %.4f u" % (b, v[0]) for b, v in worst_t if v[0] > POS_EPS))
    tw = {b: v for b, v in (fid.get("twist") or {}).items() if b not in roll}
    if tw:
        auto = [b for b, (path, _d) in tw.items() if "automatic" in path]
        worst = sorted(tw.items(), key=lambda kv: -kv[1][1])
        lines.append("Twist bones (%s): %s" % (
            "the rig computes them, autotwist is on; pick twist from the clip to copy them" if auto else "keyed from the clip on the twist rings",
            ", ".join("%s %.3f deg" % (b, v[1]) for b, v in worst)))
    for b, (path, deg) in sorted((fid.get("approximate") or {}).items(), key=lambda kv: -kv[1][1])[:limit]:
        if deg > ROT_EPS and b not in tw and b not in roll:
            lines.append("Rig rule, not the clip: %s %.3f deg (%s)" % (b, deg, path))
    ign = fid.get("ignored") or []
    if ign:
        lines.append("Source channels the rig ignored: " + ", ".join(
            "%s %s %.4g" % (b, ch, size) for b, ch, size, _why in sorted(ign, key=lambda x: -x[2])[:limit]))
    return lines
