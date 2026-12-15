"""Bone length offsets: a keyable translation offset on a game joint the rig cannot translate from a clip.

Fallout 4 applies a clip's local translation on every bone, whatever the skeleton's lock flags say (verified in game,
DEVELOPMENT_STATUS.md 2026-12-14). Vanilla clips hold some bones at another offset from their parent than the
skeleton's rest pose (the power armor idle has thighs and calves 7.5 units shorter) and a few move such bones. The
rigs drive most game bones in rotation only, at the rig's own lengths, so those values were lost on import and the
export wrote the rest pose.

The offset lives on the game joint as fo4BoneOffset (X, Y, Z; keyable, zero by default, in game units, in the space
of the bone's HKX parent):

    game joint local translation = rest translation + fo4BoneOffset

In the viewport it is applied through the joint's offsetParentMatrix, so the joint, its children and the skinned mesh
stand where the game puts them, while the joint's own translate channels stay as the rig built them (locked at rest,
or driven). The exporter adds the same value to what it writes (sampling._Plan). The attribute and its two or three
utility nodes are built into the rigs from human 2.2.7 and power armor 2.2.5-pa on (tools/fo4rig_boneoffsets.py), on
every joint that can carry an offset, and there the control rig follows it: FK controls sit on their bones and the IK
chains solve at the clip's lengths (rig_follows). On an older rig the importer creates them the first time a clip needs
them, on the joints of the rig in the scene, as ordinary scene edits, and the controls keep the rig's own lengths.
A scene made that way and opened against a newer rig keeps its values; adopt() hands the joint back to the rig's own
node and removes the scene's addAttr edits, which fail against a rig that already has the attribute.

    bone_offsets.list_offsets(namespace)      what the rig holds now
    bone_offsets.reset(namespace)             back to the rig's own lengths (one undo step)
    bone_offsets.select(namespace)            select the joints that carry an offset (Channel Box: Bone Offset X Y Z)

What keeps an offset from being written unnoticed: an import clears every offset of the rig's namespace first and
restores them when it fails; a channel that is locked or driven is skipped and named, never an error; the exporter
warns (warnings list and summary) whenever it writes one, checks that each is wired to its joint, and repairs or drops
and names one that is not; "Reset to rig defaults", the mocap retarget and the power armor retarget clear them.

The module imports without Maya: analyse, describe, warning_lines and rig_model_rows are plain Python.
"""
try:                                    # analyse, describe, warning_lines and rig_model_rows need no Maya
    import maya.api.OpenMaya as om
    import maya.cmds as cmds
except ImportError:                     # plain Python: only the functions above the Maya section work
    om = cmds = None

from . import qsmath as qm

ATTR = "fo4BoneOffset"
AXES = ("X", "Y", "Z")
NODE_TAG = "_fo4BoneOffset"
# The node a rig with built in offsets holds for a joint: <joint> + RIG_NODE_SUFFIX. The name is a message. Tools older
# than this file know only NODE_TAG; they find the joint's offsetParentMatrix "driven by <joint>_fo4Offset_needsNewerF4Toolkit",
# refuse to write an offset there and name that node in their import warning. Without that an older importer on a newer
# rig would key IK controls where a chain of the rig's own lengths ends, on a rig whose chains have the clip's lengths.
RIG_NODE_SUFFIX = "_fo4Offset_needsNewerF4Toolkit"
FOLLOWS_SINCE = {"human": (2, 2, 7), "pa": (2, 2, 5)}      # first rig versions whose controls follow the offsets
LIMB_BONES = {"leg_L": ("LLeg_Thigh", "LLeg_Calf", "LLeg_Foot"), "leg_R": ("RLeg_Thigh", "RLeg_Calf", "RLeg_Foot"),
              "arm_L": ("LArm_UpperArm", "LArm_ForeArm1", "LArm_ForeArm2", "LArm_ForeArm3", "LArm_Hand"),
              "arm_R": ("RArm_UpperArm", "RArm_ForeArm1", "RArm_ForeArm2", "RArm_ForeArm3", "RArm_Hand")}
LIMB_BLEND = {"leg_L": "FKIKLeg_L", "leg_R": "FKIKLeg_R", "arm_L": "FKIKArm_L", "arm_R": "FKIKArm_R"}
LIMB_LABEL = {"leg_L": "left leg", "leg_R": "right leg", "arm_L": "left arm", "arm_R": "right arm"}
CHECKED_ATTR = "fo4OldRigIkChecked"     # on the game Root joint: the animator looked at the old rig IK warning
SIGNIFICANT = 0.05      # units: the threshold of tools/scan_clip_bone_lengths.py. A bone within this of the rest pose on
                        # every frame gets no offset; one that moves by more than this during the clip gets keys
LISTED = 6              # bones named in the one-line warning; the rest are counted (the report lists every bone)


# --------------------------------------------------------------------------- what a clip needs (no Maya)

def _amount(x):
    return ("%.1f" % x) if abs(x) >= 0.995 else ("%.2f" % x)


def describe(bone, rest, values):
    """(text, largest offset, length change) for one bone: rest is its rest translation, values its offsets."""
    largest = max(qm.v_len(v) for v in values)
    first = values[0]
    moving = max(qm.v_len(qm.v_sub(v, first)) for v in values) > SIGNIFICANT
    rest_len = qm.v_len(rest)
    worst = max(values, key=qm.v_len)
    change = qm.v_len(qm.v_add(rest, worst)) - rest_len
    if moving:
        return "%s moves, up to %s from its rest place" % (bone, _amount(largest)), largest, change
    if rest_len > 1e-6 and abs(change) >= 0.8 * largest:
        return "%s %s %s" % (bone, _amount(abs(change)), "shorter" if change < 0 else "longer"), largest, change
    return "%s %s off its rest place" % (bone, _amount(largest)), largest, change


def analyse(clip, skel, carried):
    """Which bones of a clip need an offset. carried: bone indices the rig cannot translate from a clip.

    Returns {bone index: {"bone", "mode": "constant" or "keys", "values": [(x, y, z)] one per clip frame, "constant":
    (x, y, z) or None, "largest", "change", "text"}}. The offset is the clip's local translation minus the reference
    pose of the clip's skeleton, the value the exporter writes for such a bone. A bone that stays within SIGNIFICANT of
    the reference pose on every frame is left out. "constant": the offset changes by no more than SIGNIFICANT during the
    clip; the value is the middle of its range on each axis, so no frame is more than half the range away."""
    out = {}
    for t, b in enumerate(clip["bone_indices"]):
        if b not in carried or b >= len(skel):
            continue
        rest = skel.reference_pose[b][0]
        values = [qm.v_sub(row[t][0], rest) for row in clip["frames"]]
        if max(qm.v_len(v) for v in values) <= SIGNIFICANT:
            continue
        text, largest, change = describe(skel.bones[b], rest, values)
        first = values[0]
        moving = max(qm.v_len(qm.v_sub(v, first)) for v in values) > SIGNIFICANT
        constant = None
        if not moving:
            constant = tuple(0.5 * (min(v[a] for v in values) + max(v[a] for v in values)) for a in range(3))
        out[b] = {"bone": skel.bones[b], "mode": "keys" if moving else "constant", "values": [tuple(v) for v in values],
                  "constant": constant, "largest": largest, "change": change, "text": text}
    return out


def offset_at(decision, frame):
    """The offset a decision gives on a clip frame."""
    return decision["constant"] if decision["mode"] == "constant" else decision["values"][frame]


def warning_lines(decisions, skipped=None, other_proportions=False, follows=False):
    """(one line for the log and the panel, one line per bone). Empty when the clip needs no offset.
    other_proportions: the clip's skeleton has other bone lengths than the rig (power armor first person), so the
    viewport cannot stand where the game stands; the line says what it shows instead.
    follows: the rig's controls follow the offsets (rig_follows), so the line says that and not that they sit off."""
    rows = sorted(decisions.values(), key=lambda d: -d["largest"])
    if not rows and not skipped:
        return "", []
    per = [d["text"] + (" (keyed on every frame)" if d["mode"] == "keys" else "") for d in rows]
    line = ""
    if rows:
        named = ", ".join(d["text"] for d in rows[:LISTED])
        if len(rows) > LISTED:
            named += ", and %d more" % (len(rows) - LISTED)
        shows = ("the rig's own length plus the offset shows in the viewport (this rig has other proportions than the clip's "
                 "skeleton, so it never stands exactly where the game does)" if other_proportions
                 else "the mesh stands where the game puts it")
        line = ("This clip holds %d bone%s at other lengths than the rig's rest pose: %s. The rig now shows that: the game "
                "joints carry it as Bone Offset (keyed where the clip moves a bone), so %s, and an export writes the rest pose "
                "plus the offset. %s See or reset the offsets in the HKX importer under Bone lengths."
                % (len(rows), "" if len(rows) == 1 else "s", named, shows,
                   "The controls follow: FK controls sit on their bones and IK solves at these lengths."
                   if follows else "The controls keep the rig's own lengths, so a control can sit a little off its bone."))
    if skipped:
        line += ("%sNot written, these keep what they had: %s."
                 % (" " if line else "", "; ".join("%s (%s)" % (b, why) for b, why in skipped)))
    return line, per


def cleared_line(cleared):
    """One line for bones whose offset from an earlier clip an import put back to zero, or ""."""
    if not cleared:
        return ""
    return ("Bone lengths of the clip before went back to the rig's own on %d bone%s: %s%s."
            % (len(cleared), "" if len(cleared) == 1 else "s", ", ".join(cleared[:LISTED]),
               ", and %d more" % (len(cleared) - LISTED) if len(cleared) > LISTED else ""))


def version_follows(version):
    """True when a rig of this version string ("2.2.7", "2.2.4-pa") has controls that follow the offsets, False when it
    does not, None when the string is not a version."""
    import re
    text = str(version or "")
    nums = re.findall(r"\d+", text.split("-")[0])
    if not nums:
        return None
    v = tuple(int(n) for n in nums[:3])
    return v >= FOLLOWS_SINCE["pa" if text.lower().endswith("-pa") else "human"]


def old_rig_ik_line(rows, rig_now):
    """The warning for limbs imported in IK, with bone lengths, on a rig whose controls did not follow them, in a scene
    that now has a rig whose controls do. rows: old_rig_ik(). "" when there are none."""
    if not rows:
        return ""
    limbs = []
    for r in rows:
        if r["label"] not in limbs:
            limbs.append(r["label"])
    bones = []
    for r in rows:
        for b in r["bones"]:
            if b not in bones:
                bones.append(b)
    made = sorted(set(str(r["made_on"]) for r in rows if r.get("made_on")))
    clips = sorted(set(r["clip"] for r in rows if r.get("clip")))
    largest = max(r.get("largest", 0.0) for r in rows)
    return ("Bone lengths, pose changed by the rig update: %s %s imported in IK on rig %s, where the controls kept the rig's own "
            "lengths, with a bone length offset on %s%s (up to %s units). This scene now has rig %s, whose IK solves at the clip's "
            "lengths, so the IK control%s still sit%s where the old chain ended and the limb%s no longer stand%s as imported: by "
            "about the size of the offset. Limbs in FK are not affected. What to do: import %s again (HKX importer), which keys "
            "the IK controls on the clip's own hands and feet. If you edited the animation, first switch the limb to FK on the "
            "old rig with keys, or fix the IK control by hand. When the scene is right, press \"I have checked this scene\" in "
            "Rig utilities and this warning stops. No automatic repair is offered: the import record keeps the game pose on "
            "five frames only, not on every frame."
            % (", ".join(limbs), "was" if len(limbs) == 1 else "were", " and ".join(made) or "an older version",
               ", ".join(bones[:LISTED]), ", and %d more" % (len(bones) - LISTED) if len(bones) > LISTED else "", _amount(largest),
               rig_now or "the newer", "" if len(limbs) == 1 else "s", "s" if len(limbs) == 1 else "", "" if len(limbs) == 1 else "s",
               "s" if len(limbs) == 1 else "", ("%s" % ", ".join(clips[:3])) if clips else "the clip"))


def rig_change_line(made_on, now):
    """A line for a clip whose import record names another rig version than the scene has, when the two differ in
    whether the controls follow bone lengths; "" when they do not differ in that or a version is unknown."""
    a, b = version_follows(made_on), version_follows(now)
    if a is None or b is None or a == b:
        return ""
    if b:
        return ("This clip was imported on rig %s and the scene now has rig %s, whose controls follow bone lengths (FK controls "
                "sit on their bones, IK solves at the clip's lengths). Limbs in FK and clips without bone length offsets play "
                "and export as before. A limb imported in IK with an offset on it does not: see the bone length warning."
                % (made_on, now))
    return ("This clip was imported on rig %s, whose controls follow bone lengths, and the scene now has rig %s, whose controls "
            "do not. A limb in IK with a bone length offset on it does not stand as imported. Import the clip again on this rig."
            % (made_on, now))


def export_warning(written, broken=None):
    """The exporter's warning for offsets it wrote ({bone: largest size}) and offsets it left out because they are not
    connected to their joint ([(bone, why)]), or ""."""
    parts = []
    if written:
        rows = sorted(written.items(), key=lambda kv: -kv[1])
        parts.append("Bone lengths: %d bone%s written off the rest pose, because the rig carries a Bone Offset there: %s%s. "
                     "Right for the imported clip they came from. For any other animation, reset them first (HKX importer, "
                     "Bone lengths, or Rig utilities, Reset to rig defaults)."
                     % (len(rows), " is" if len(rows) == 1 else "s are", ", ".join("%s %s" % (b, _amount(v)) for b, v in rows[:LISTED]),
                        ", and %d more" % (len(rows) - LISTED) if len(rows) > LISTED else ""))
    if broken:
        parts.append("Bone lengths: the Bone Offset of %s is not connected to its joint, so the viewport does not show it and it "
                     "was not written (%s). Press Read from the rig in the HKX importer to reconnect it, or reset it."
                     % (", ".join(b for b, _w in broken[:LISTED]), broken[0][1]))
    return " ".join(parts)


def rig_model_rows(rows, parents, carried, rig_t):
    """The rig's own chain for rows of what the game joints do (every bone, local to the HKX parent).

    A carried bone hangs at the rig's own local translation (rig_t[bone]) below its parent; every other bone stands
    where the rows put it in the world, because its control is baked in the world. Rotations are the same. This is where
    the rig's joints are while the game joints carry offsets, and what an IK control and its pole are matched to."""
    out = []
    n = len(parents)
    for row in rows:
        w = qm.world_transforms(row, parents)
        pos = [None] * n
        new = []
        for i in range(n):
            p = parents[i]
            if p < 0:
                pos[i] = w[i][0]
                new.append(row[i])
                continue
            if i in carried and i in rig_t:
                t = tuple(rig_t[i])
                pos[i] = qm.v_add(pos[p], qm.q_rotate(w[p][1], t))
            else:
                pos[i] = w[i][0]
                t = qm.q_rotate(qm.q_conj(w[p][1]), qm.v_sub(pos[i], pos[p]))
            new.append((tuple(t), row[i][1], row[i][2]))
        out.append(new)
    return out


# --------------------------------------------------------------------------- the attribute and its nodes

HKX_NAME_ATTR = "fo4HkxBoneName"
LAST_SKIPPED = []       # [(bone, why)] the last reset() could not write


def rig_record(namespace=None):
    """fo4RigInfo.boneOffsets of the rig in a namespace as a dict, or {} on a rig that has none (before human 2.2.7
    and power armor 2.2.5-pa)."""
    import json
    if not namespace and not cmds.objExists("fo4RigInfo"):
        # No namespace given and no rig in the root namespace: the one character the scene has, as the other
        # functions here resolve it. With several rigs the caller has to say which.
        try:
            from . import scene as scenemod
            namespace = scenemod.find_game_skeleton(namespace=None).namespace
        except Exception:
            namespace = None
    prefix = (namespace.strip(":") + ":") if namespace else ""
    node = prefix + "fo4RigInfo"
    try:
        if cmds.objExists(node) and cmds.attributeQuery("boneOffsets", node=node, exists=True):
            return json.loads(cmds.getAttr(node + ".boneOffsets") or "{}")
    except Exception:
        pass
    return {}


def rig_follows(namespace=None):
    """True when the rig's controls follow the offsets: FK groups, IK chains and the leg solve take them, so an IK
    control is matched to the clip's own hand or foot, not to where the rig's own chain would end."""
    return bool(rig_record(namespace).get("controlsFollow"))


def _referenced(node):
    try:
        return bool(cmds.referenceQuery(node, isNodeReferenced=True))
    except Exception:
        return False


def _rig_node(joint):
    """The composeMatrix the rig file itself holds for a joint (rigs with the offsets built in), or None."""
    for name in (joint.split("|")[-1] + RIG_NODE_SUFFIX, joint.split("|")[-1] + NODE_TAG + "CM"):
        if cmds.objExists(name) and cmds.nodeType(name) == "composeMatrix":
            if not _referenced(joint) or _referenced(name):
                return name
    return None


_ADOPT = {"checked": set(), "callbacks": False, "last_query_seconds": 0.0}


def _adopt_reset(*_args):
    _ADOPT["checked"].clear()


def _expected_only(node, joint):
    """Connections of a scene composeMatrix that the importer did not make: [] when the node has exactly what the importer
    gave it (the joint's attribute in, the joint's offsetParentMatrix out). Anything else is somebody's own wiring."""
    short = joint.split("|")[-1]
    odd = []
    pairs = cmds.listConnections(node, source=True, destination=False, plugs=True, connections=True) or []
    for i in range(0, len(pairs), 2):
        dst, src = pairs[i], pairs[i + 1]
        if not (dst.split(".", 1)[1].startswith("inputTranslate") and src.split(".")[0].split("|")[-1] == short and ATTR in src):
            odd.append("%s <- %s" % (dst, src))
    pairs = cmds.listConnections(node, source=False, destination=True, plugs=True, connections=True) or []
    for i in range(0, len(pairs), 2):
        src, dst = pairs[i], pairs[i + 1]
        if src.endswith(".message"):
            continue
        if not (src.endswith(".outputMatrix") and dst.split(".")[0].split("|")[-1] == short and dst.endswith(".offsetParentMatrix")):
            odd.append("%s -> %s" % (src, dst))
    return odd


def _failed_edits(ref):
    """Every failed reference edit of a reference, as strings."""
    import time
    t0 = time.time()
    try:
        edits = cmds.referenceQuery(ref, editStrings=True, failedEdits=True, successfulEdits=False) or []
    except Exception:
        edits = []
    _ADOPT["last_query_seconds"] = time.time() - t0
    return edits


def _edit_node(edit):
    """The node a failed addAttr edit is on: the last word of the edit string."""
    words = edit.replace('"', " ").split()
    return words[-1] if words else ""


def adopt(namespace=None, log=None):
    """One-time clean-up of a scene whose offsets were made at import time on an older rig, now that the rig it
    references has them built in. Returns {"joints": bones handed back to the rig's node, "nodes": scene nodes deleted,
    "edits": failed reference edits removed, "left": [(what, why)]}. Nothing to do, and nothing changed, in any other
    scene. log: a callable that gets one line per thing done or left.

    What such a scene holds per joint: four addAttr edits (the compound and its three children), its own composeMatrix
    in the root namespace, and the two connections through it. Against the newer rig the addAttr edits fail (the
    attribute exists; Maya says nothing, referenceQuery -failedEdits lists them) and the scene's node, not the rig's,
    drives the joint. Values and keys are untouched by all of this: they sit on the joint's own attribute.
    Here the rig's node gets the joint back, the scene's node is deleted, and those failed edits are removed.

    What it never touches: a failed edit that does not name fo4BoneOffset (another attribute somebody added to the same
    joint keeps its edit); a scene node with any connection the importer did not make (it is left driving the joint,
    and named); an offset wired in another bone's frame (the armor's hand under a first person clip). The failed edits
    of a reference are read once per opened scene and reference, because the query walks the whole edit list.
    Not undoable (reference edits are not), and it changes nothing the viewport shows."""
    say = log or (lambda line: None)
    out = {"joints": [], "nodes": [], "edits": 0, "left": []}
    if not _ADOPT["callbacks"]:
        try:
            import maya.api.OpenMaya as _om
            for msg in (_om.MSceneMessage.kAfterOpen, _om.MSceneMessage.kAfterNew, _om.MSceneMessage.kAfterLoadReference):
                _om.MSceneMessage.addCallback(msg, _adopt_reset)
            _ADOPT["callbacks"] = True
        except Exception:
            pass
    by_ref = {}
    for joint in offset_joints(namespace):
        if not _referenced(joint):
            continue
        rig = _rig_node(joint)
        if rig is None:
            continue
        try:
            ref = cmds.referenceQuery(joint, referenceNode=True)
        except Exception:
            continue
        by_ref.setdefault(ref, {"joints": [], "adopted": False})["joints"].append(joint)
        src = cmds.listConnections(joint + ".offsetParentMatrix", source=True, destination=False) or []
        if src and src[0] == rig:
            continue
        mine = [n for n in _own_nodes(joint) if not _referenced(n)]
        if src and not mine:
            out["left"].append((bone_name(joint), "its offsetParentMatrix is driven by %s" % src[0]))
            continue
        if not mine:
            continue        # nothing of the scene's own on the joint: a lost connection is repair()'s, which says so
        if any(cmds.nodeType(n) != "composeMatrix" for n in mine):
            continue        # wired through another bone's frame: the scene's own wiring stays
        odd = [c for n in mine for c in _expected_only(n, joint)]
        if odd:
            why = ("the scene's node %s has connections the importer did not make (%s); it was left driving the joint"
                   % (mine[0], "; ".join(odd[:3])))
            out["left"].append((bone_name(joint), why))
            say("Bone lengths: %s: %s." % (bone_name(joint), why))
            continue
        try:
            cmds.delete(mine)
            if not cmds.isConnected(rig + ".outputMatrix", joint + ".offsetParentMatrix"):
                cmds.connectAttr(rig + ".outputMatrix", joint + ".offsetParentMatrix", force=True)
            if not cmds.isConnected(joint + "." + ATTR, rig + ".inputTranslate"):
                cmds.connectAttr(joint + "." + ATTR, rig + ".inputTranslate", force=True)
            out["joints"].append(bone_name(joint))
            out["nodes"] += mine
            by_ref[ref]["adopted"] = True
        except Exception as e:
            out["left"].append((bone_name(joint), str(e).strip()))
    scene = cmds.file(query=True, sceneName=True) or ""
    for ref, info in sorted(by_ref.items()):
        key = (scene, ref)
        if not info["adopted"] and key in _ADOPT["checked"]:
            continue
        _ADOPT["checked"].add(key)
        before = _failed_edits(ref)
        if not any(ATTR in e for e in before):
            continue
        # Maya removes failed addAttr edits per node, not per attribute (a plug as the target removes the node's all).
        # So a joint is cleaned only when every failed addAttr edit on it names this attribute. A joint that also
        # carries somebody else's failed addAttr keeps all of them, ours included, and is named. Never the whole
        # reference, never another command.
        for joint in info["joints"]:
            short = joint.split("|")[-1]
            on_joint = [e for e in before if e.lstrip().startswith("addAttr") and _edit_node(e).split("|")[-1] == short]
            if not any(ATTR in e for e in on_joint):
                continue
            foreign = [e for e in on_joint if ATTR not in e]
            if foreign:
                why = ("%d failed addAttr edits of %s stay, because the joint has another failed addAttr edit (%s) and Maya "
                       "removes them per joint, not per attribute" % (len(on_joint) - len(foreign), ATTR, foreign[0].strip()[:60]))
                out["left"].append((bone_name(joint), why))
                say("Bone lengths: %s: %s." % (bone_name(joint), why))
                continue
            try:
                cmds.referenceEdit(joint, failedEdits=True, successfulEdits=False, editCommand="addAttr", removeEdits=True)
            except Exception:
                pass
        after = _failed_edits(ref)
        out["edits"] += len(before) - len(after)
        gone_foreign = [e for e in before if ATTR not in e and e not in after]
        if gone_foreign:        # cannot happen by the rule above; said loudly if Maya ever does it
            out["left"].append((ref, "%d failed edits that do not name %s were removed with them: %s"
                                % (len(gone_foreign), ATTR, gone_foreign[0].strip()[:80])))
    if out["joints"] or out["edits"]:
        say("Bone lengths: this scene's offsets were made on an older rig. %d joint%s now use%s the rig's own offset node (%s), "
            "%d scene node%s deleted, %d failed addAttr edit%s of %s removed. Values and keys are unchanged."
            % (len(out["joints"]), "" if len(out["joints"]) == 1 else "s", "s" if len(out["joints"]) == 1 else "",
               ", ".join(out["joints"][:LISTED]) + (" ..." if len(out["joints"]) > LISTED else ""), len(out["nodes"]),
               "" if len(out["nodes"]) == 1 else "s", out["edits"], "" if out["edits"] == 1 else "s", ATTR))
    return out


# --------------------------------------------------------------------------- scenes made on a rig that did not follow

def _root_joint(namespace):
    from . import scene as scenemod
    try:
        gs = scenemod.find_game_skeleton(namespace=namespace)
        return gs.joints.get(0), gs.namespace
    except Exception:
        return None, namespace


def old_rig_ik(namespace=None):
    """Limbs whose pose changed when this scene's rig was updated to one whose controls follow bone lengths:
    [{"limb", "label", "bones": offset bones that move the limb, "largest", "clip", "range", "made_on"}].

    A row needs all of: the rig in the scene follows (rig_follows); an import record of the character, or failing any
    record the scene's "animated on" stamp, names a rig version that did not; offsets are in use on the limb's own
    bones or on a bone above it (a pelvis or spine offset moves the hips and shoulders of a rig that follows); and the
    limb is in IK inside the record's frames. Empty once the animator marked the scene as checked (mark_old_rig_ik_checked)
    or imported the clip again, which writes a record with the new rig's version."""
    if not rig_follows(namespace):
        return []
    root, ns = _root_joint(namespace)
    if root is None:
        return []
    prefix = (ns.strip(":") + ":") if ns else ""
    try:
        if cmds.attributeQuery(CHECKED_ATTR, node=root, exists=True) and cmds.getAttr(root + "." + CHECKED_ATTR):
            return []
    except Exception:
        pass
    offsets = list_offsets(ns)
    if not offsets:
        return []
    from . import import_record
    try:
        records = [r for r in import_record.load_records(root) if isinstance(r, dict)]
    except Exception:
        records = []
    spans = []
    for r in records:
        if r.get("rigVersion") and version_follows(r["rigVersion"]) is False:
            try:
                s, e = import_record.record_range(r, import_record.scene_fps())
            except Exception:
                continue
            spans.append((os_basename(r.get("sourcePath") or ""), s, e, r["rigVersion"]))
    if not records:
        try:
            from . import rig_axes
            stamp = rig_axes.read_stamp().get((ns or "").rstrip(":"))
        except Exception:
            stamp = None
        if stamp and version_follows(stamp) is False:
            now = cmds.currentTime(query=True)
            spans.append(("", now, now, stamp))
    out = []
    held = dict((_long(r["joint"]), r) for r in offsets)
    for limb, bones in LIMB_BONES.items():
        blend = prefix + LIMB_BLEND[limb] + ".FKIKBlend"
        top = prefix + bones[0]
        if not cmds.objExists(blend) or not cmds.objExists(top):
            continue
        chain = set(_long(prefix + b) for b in bones if cmds.objExists(prefix + b))
        above = set()
        p = (cmds.listRelatives(top, parent=True, fullPath=True) or [None])[0]
        while p:
            above.add(p)
            p = (cmds.listRelatives(p, parent=True, fullPath=True) or [None])[0]
        hit = [r for j, r in held.items() if j in chain or j in above]
        if not hit:
            continue
        for clip, s, e, made in spans:
            try:
                in_ik = any(cmds.getAttr(blend, time=t) > 5.0 for t in (s, 0.5 * (s + e), e))
            except Exception:
                in_ik = False
            if in_ik:
                out.append({"limb": limb, "label": LIMB_LABEL[limb], "bones": [r["bone"] for r in hit],
                            "largest": max(r["largest"] for r in hit), "clip": clip, "range": (s, e), "made_on": made})
                break
    return out


def os_basename(path):
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]


def old_rig_ik_warning(namespace=None):
    """old_rig_ik() as one line for a warnings list or a panel, or ""."""
    try:
        rows = old_rig_ik(namespace)
        if not rows:
            return ""
        return old_rig_ik_line(rows, (rig_record(namespace) and _rig_version(namespace)) or "")
    except Exception:
        return ""


def _rig_version(namespace):
    from . import import_record
    _root, ns = _root_joint(namespace)
    return import_record.rig_version(ns) or ""


def mark_old_rig_ik_checked(namespace=None, checked=True):
    """The animator's own word that the scene is right on this rig (fixed by hand, or meant as it is): the old rig IK
    warning stops, or comes back with checked=False. Stored on the character's game Root joint. Returns True when
    stored."""
    root, ns = _root_joint(namespace)
    if root is None:
        return False
    if not cmds.attributeQuery(CHECKED_ATTR, node=root, exists=True):
        cmds.addAttr(root, longName=CHECKED_ATTR, dataType="string")
    cmds.setAttr(root + "." + CHECKED_ATTR, (_rig_version(ns) or "checked") if checked else "", type="string")
    return True


def _ours(node):
    """True for a node this module or the rig build made for an offset: the importer's (NODE_TAG) or the rig's own."""
    return NODE_TAG in node or node.split("|")[-1].endswith(RIG_NODE_SUFFIX)


def has(joint):
    try:
        return bool(joint) and cmds.attributeQuery(ATTR, node=joint, exists=True)
    except Exception:
        return False


def _ui_scale():
    """Internal units (centimetres, the game's units in these scenes) to the scene's linear unit, as setAttr wants."""
    return om.MDistance(1.0, om.MDistance.kCentimeters).asUnits(om.MDistance.uiUnit())


def _long(node):
    return (cmds.ls(node, long=True) or [node])[0]


def bone_name(joint):
    """HKX bone name of a game joint (fo4HkxBoneName), else its node name without namespace."""
    try:
        if cmds.attributeQuery(HKX_NAME_ATTR, node=joint, exists=True):
            name = cmds.getAttr(joint + "." + HKX_NAME_ATTR)
            if name:
                return name
    except Exception:
        pass
    return joint.split("|")[-1].rsplit(":", 1)[-1]


def offset_joints(namespace=None):
    """Every joint of a namespace ("" or None: the root namespace) that has the offset attribute, whatever skeleton
    kind it belongs to: the armor bones of the power armor rig are not in a first person joint set, and an offset left
    on one of them must still be seen, cleared and reset."""
    prefix = (namespace.strip(":") + ":") if namespace else ""
    found = cmds.ls("%s*.%s" % (prefix, ATTR), objectsOnly=True, long=True) or []
    return sorted(set(j for j in found if cmds.nodeType(j) == "joint"))


def _plugs(joint):
    return ["%s.%s%s" % (joint, ATTR, a) for a in AXES]


def _writable(p):
    """True when a channel can be set and keyed: not locked, and driven by nothing but its own animation curve."""
    try:
        return bool(cmds.getAttr(p, settable=True))
    except Exception:
        return False


def _why_not(joint):
    """Why a joint's offset cannot be written, or None."""
    bad = [p.rsplit(ATTR, 1)[-1] for p in _plugs(joint) if not _writable(p)]
    if not bad:
        return None
    return "Bone Offset %s is locked or driven by something else" % ", ".join(bad)


def _own_nodes(joint):
    """The utility nodes this module made for a joint: found by connection, not by name."""
    out = []
    src = cmds.listConnections(joint + ".offsetParentMatrix", source=True, destination=False) or []
    for n in src:
        if not _ours(n):
            continue
        out.append(n)
        for up in cmds.listConnections(n, source=True, destination=False) or []:
            if _ours(up) and up not in out:
                out.append(up)
                for up2 in cmds.listConnections(up, source=True, destination=False) or []:
                    if _ours(up2) and up2 not in out:
                        out.append(up2)
    return out


def wiring(joint):
    """None when the joint's offset is not wired, else {"compose": node, "space": joint the offset is measured in or None
    (None: the joint's scene parent)}. Wired means: the joint's own attribute reaches its offsetParentMatrix."""
    nodes = _own_nodes(joint)
    if not nodes:
        return None
    feeds = cmds.listConnections(joint + "." + ATTR, source=False, destination=True) or []
    if not any(n in nodes for n in feeds):
        return None
    space = None
    for n in nodes:
        if cmds.nodeType(n) == "multMatrix":
            src = cmds.listConnections(n + ".matrixIn[0]", source=True, destination=False) or []
            space = _long(src[0]) if src else None
    return {"compose": nodes[0], "space": space, "nodes": nodes}


def blocked(joint):
    """Why a joint cannot show an offset, or None: its offsetParentMatrix is already in use by something else."""
    src = cmds.listConnections(joint + ".offsetParentMatrix", source=True, destination=False) or []
    if any(not _ours(n) for n in src):
        return "its offsetParentMatrix is driven by %s" % src[0]
    # A joint that already has the attribute and nothing connected lost its node: the matrix it holds is the last
    # offset, left behind, and ensure() puts it back to rest. Without the attribute a value there is somebody else's.
    if not src and not has(joint) and om.MMatrix(cmds.getAttr(joint + ".offsetParentMatrix")) != om.MMatrix():
        return "its offsetParentMatrix is not at rest"
    if cmds.getAttr(joint + ".offsetParentMatrix", lock=True):
        return "its offsetParentMatrix is locked"
    return None


def _wanted_space(joint, space):
    parent = (cmds.listRelatives(joint, parent=True, fullPath=True) or [None])[0]
    return (_long(space) if space and parent and _long(space) != parent else None), parent


def ensure(joint, space=None):
    """Give a game joint the offset attribute and wire it to the joint's offsetParentMatrix. Returns the joint.

    space: the joint of the bone's HKX parent. When it is not the joint's parent in the scene (the power armor rig keeps
    the hand below ForeArm1, the first person skeleton below ForeArm3), the offset is turned from that joint's frame
    into the scene parent's, so the joint moves as the game moves the bone. Raises when the joint cannot show an offset."""
    joint = _long(joint)
    why = blocked(joint)
    if why:
        raise RuntimeError(why)
    if not has(joint):
        cmds.addAttr(joint, longName=ATTR, niceName="Bone Offset", attributeType="double3", keyable=True)
        for a in AXES:
            cmds.addAttr(joint, longName=ATTR + a, niceName="Bone Offset " + a, attributeType="doubleLinear", parent=ATTR,
                         defaultValue=0.0, keyable=True)
    want, parent = _wanted_space(joint, space)
    now = wiring(joint)
    if now and now["space"] == want:
        return joint
    stale = _own_nodes(joint)
    if stale:
        # A node the rig file holds cannot be deleted from the scene: it is taken off the joint and stays in the rig.
        for n in [n for n in stale if _referenced(n)]:
            for dst in cmds.listConnections(n + ".outputMatrix", source=False, destination=True, plugs=True) or []:
                if dst.split(".")[0] == joint.split("|")[-1] or _long(dst.split(".")[0]) == joint:
                    cmds.disconnectAttr(n + ".outputMatrix", dst)
        local = [n for n in stale if not _referenced(n)]
        if local:
            cmds.delete(local)
    if not cmds.listConnections(joint + ".offsetParentMatrix", source=True, destination=False):
        cmds.setAttr(joint + ".offsetParentMatrix", list(om.MMatrix()), type="matrix")
    base = joint.split("|")[-1].replace(":", "_") + NODE_TAG
    rig = _rig_node(joint) if want is None else None
    if rig is not None:
        # the rig's own node (offsets built into the rig): reconnect it, make nothing new
        if not cmds.isConnected(joint + "." + ATTR, rig + ".inputTranslate"):
            cmds.connectAttr(joint + "." + ATTR, rig + ".inputTranslate", force=True)
        cmds.connectAttr(rig + ".outputMatrix", joint + ".offsetParentMatrix")
        return joint
    compose = cmds.createNode("composeMatrix", name=base + "CM", skipSelect=True)
    if want is None:
        cmds.connectAttr(joint + "." + ATTR, compose + ".inputTranslate")
    else:
        mm = cmds.createNode("multMatrix", name=base + "MM", skipSelect=True)
        cmds.connectAttr(want + ".worldMatrix[0]", mm + ".matrixIn[0]")
        cmds.connectAttr(parent + ".worldInverseMatrix[0]", mm + ".matrixIn[1]")
        pmm = cmds.createNode("pointMatrixMult", name=base + "PMM", skipSelect=True)
        cmds.setAttr(pmm + ".vectorMultiply", True)
        cmds.connectAttr(joint + "." + ATTR, pmm + ".inPoint")
        cmds.connectAttr(mm + ".matrixSum", pmm + ".inMatrix")
        cmds.connectAttr(pmm + ".output", compose + ".inputTranslate")
    cmds.connectAttr(compose + ".outputMatrix", joint + ".offsetParentMatrix")
    return joint


def in_use(joint):
    """True when the joint's offset has a value now or any key."""
    if not has(joint):
        return False
    for p in _plugs(joint):
        try:
            if abs(cmds.getAttr(p)) > 1e-12 or cmds.keyframe(p, query=True, keyframeCount=True):
                return True
        except Exception:
            continue
    return False


def check_wiring(joint, space=None, repair=True, always=False):
    """Make sure an offset that is in use reaches its joint, in the frame of `space` (the joint of the bone's HKX parent
    for the skeleton kind being imported or exported). Returns "ok", "repaired" (it was not connected, or connected in
    another bone's frame, and is now) or ("broken", why) when it cannot be connected or repair is False.

    The connection can be lost when the utility node is deleted or a reference is reloaded or swapped; the frame is
    wrong after a first person armor clip put the hand's offset in ForeArm3's frame and a third person clip follows.
    always: also turn the wiring of an offset that is at zero now (the importer, so a value typed in later is in the
    frame of the clip just imported)."""
    used = in_use(joint)
    now = wiring(joint)
    if not used and not (always and now):
        return "ok"         # at zero with no keys: nothing to show; always=True still turns an existing wiring
    want, _parent = _wanted_space(_long(joint), space)
    if now and now["space"] == want:
        return "ok"
    why = "it is not connected to the joint" if not now else "it is connected in another bone's frame"
    if not repair:
        return ("broken", why)
    try:
        ensure(joint, space)
        return "repaired"
    except Exception as e:
        return ("broken", "%s, and %s" % (why, e))


def plug(joint):
    """MPlug of the joint's offset (three children, internal units), or None when the joint has no offset attribute."""
    if not has(joint):
        return None
    sel = om.MSelectionList()
    sel.add(joint + "." + ATTR)
    return sel.getPlug(0)


def read(plug_):
    """(x, y, z) of an offset plug at the current time, in game units."""
    return (plug_.child(0).asDouble(), plug_.child(1).asDouble(), plug_.child(2).asDouble())


def _cut(p, first=None):
    """Remove a channel's keys: all of them, or from scene frame `first` on."""
    if first is None:
        cmds.cutKey(p, clear=True)
    else:
        cmds.cutKey(p, time=(first - 2e-3, 1e9), clear=True)


def _keys(p):
    """[(time, value in game units)] of one channel, read in one call."""
    flat = cmds.keyframe(p, query=True, timeChange=True, valueChange=True) or []
    scale = _ui_scale()
    return [(flat[i], flat[i + 1] / scale) for i in range(0, len(flat), 2)]


def snapshot(joints):
    """What the offsets of these joints hold, to put back when an import fails: {joint: [(value, keys, tangents)] per axis}."""
    snap = {}
    for joint in joints:
        if not has(joint):
            continue
        rows = []
        for p in _plugs(joint):
            try:
                flat = cmds.keyframe(p, query=True, timeChange=True, valueChange=True) or []
                tangents = cmds.keyTangent(p, query=True, outTangentType=True) or []
                rows.append((cmds.getAttr(p), [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)], tangents))
            except Exception:
                rows.append(None)
        snap[joint] = rows
    return snap


def restore(snap, namespace=None):
    """Put the offsets back as snapshot() found them; a joint of the namespace that got its attribute since goes to zero.
    Channels that cannot be written are left. Returns the joints touched."""
    touched = []
    for joint in sorted(set(list(snap) + offset_joints(namespace))):
        if not has(joint):
            continue
        rows = snap.get(joint) or [(0.0, [], [])] * 3
        for p, row in zip(_plugs(joint), rows):
            if row is None or not _writable(p):
                continue
            try:
                value, keys, tangents = row
                _cut(p)
                cmds.setAttr(p, value)
                for k, (t, v) in enumerate(keys):
                    out = tangents[k] if k < len(tangents) and tangents[k] in ("step", "linear") else "linear"
                    cmds.setKeyframe(p, time=t, value=v, inTangentType="linear", outTangentType=out)
            except Exception:
                continue
        touched.append(joint)
    return touched


def clear_for_import(joints, start, append):
    """Every existing offset at zero on the clip's first frame, before the import measures the rig at rest.
    Returns (bones that held an offset there or had keys, [(bone, why)] that could not be written).

    An ordinary import removes the offsets' keys. In a batch (append) only the keys from the clip's first frame on go,
    and zero is keyed on that frame, because an earlier clip's value would otherwise still hold there. A channel that
    is locked or driven is left alone and named."""
    cleared, skipped = [], []
    for joint in joints:
        if not has(joint):
            continue
        used = in_use(joint)
        if not used:
            continue        # at zero with no keys (every joint of a rig with the offsets built in, most of the time)
        why = _why_not(joint)
        if why:
            if used:
                skipped.append((bone_name(joint), why))
            continue
        try:
            for p in _plugs(joint):
                _cut(p, start if append else None)
                cmds.setAttr(p, 0.0)
                if append:
                    cmds.setKeyframe(p, time=start, value=0.0)
        except Exception as e:
            skipped.append((bone_name(joint), str(e).strip()))
            continue
        if used:
            cleared.append(bone_name(joint))
    return cleared, skipped


def apply(decisions, joints, spaces, start, step, count, append, others=()):
    """Write a clip's offsets onto the game joints. Returns (bones written, [(bone, why)] that could not be written).

    decisions: analyse(). joints: {bone index: joint}. spaces: {bone index: joint of the HKX parent}. others: joints
    with the attribute outside this clip's joint set (another skeleton kind's bones); they are held at zero.
    A constant offset is set (no keys). A moving one gets a key on every clip frame. In a batch (append) every offset
    the rig has is keyed over the clip's range, zero included, so each clip on the timeline keeps its own values, and
    a joint that gets its first key here also gets a zero key just before the clip for the clips before it.
    Nothing here raises for one joint: a joint that cannot show an offset, or whose channel is locked or driven, is
    left as it is and comes back in the second list."""
    scale = _ui_scale()
    end = start + (count - 1) * step
    written, skipped = [], []
    todo = [(b, joint, decisions.get(b)) for b, joint in sorted(joints.items())]
    known = set(_long(j) for j in joints.values() if j)
    todo += [(None, j, None) for j in others if _long(j) not in known]
    for b, joint, d in todo:
        if d is None and not in_use(joint):
            continue        # nothing to write and nothing to hold at zero: no attribute, or one at zero with no keys
        name = d["bone"] if d is not None else bone_name(joint)
        try:
            if d is not None:
                ensure(joint, spaces.get(b))
            why = _why_not(joint)
            if why:
                if d is not None or in_use(joint):
                    skipped.append((name, why))
                continue
            for ax, p in enumerate(_plugs(joint)):
                _cut(p, start if append else None)
                if d is None or d["mode"] == "constant":
                    v = (d["constant"][ax] if d is not None else 0.0) * scale
                    cmds.setAttr(p, v)
                    if append:
                        if v and not cmds.keyframe(p, query=True, keyframeCount=True):
                            cmds.setKeyframe(p, time=start - 1e-3, value=0.0, inTangentType="linear", outTangentType="step")
                        cmds.setKeyframe(p, time=start, value=v, inTangentType="linear", outTangentType="linear")
                        cmds.setKeyframe(p, time=end, value=v, inTangentType="linear", outTangentType="step")
                else:
                    if append and not cmds.keyframe(p, query=True, keyframeCount=True):
                        cmds.setKeyframe(p, time=start - 1e-3, value=0.0, inTangentType="linear", outTangentType="step")
                    for f in range(count):
                        cmds.setKeyframe(p, time=start + f * step, value=d["values"][f][ax] * scale,
                                         inTangentType="linear", outTangentType="linear")
        except Exception as e:
            if d is not None or in_use(joint):
                skipped.append((name, str(e).strip()))
            continue
        if d is not None:
            written.append(d["bone"])
    return written, skipped


# --------------------------------------------------------------------------- for the animator

def _game_joints(namespace=None):
    from . import scene as scenemod
    try:
        gs = scenemod.find_game_skeleton(namespace=namespace)
    except RuntimeError:
        return {}, None
    from . import skeleton_data
    return gs.joints, skeleton_data.get(gs.kind)


def list_offsets(namespace=None):
    """The offsets the rig holds: [{"bone", "joint", "value": (x, y, z) now, "keyed": bool, "largest": over its keys and
    the current value, "wired": the offset reaches the joint (False: the viewport does not show it), "text"}], bones with
    a value or keys only, largest first. Every joint of the namespace that has the attribute is read, whatever skeleton
    kind it belongs to. Keys are read with one query per channel."""
    joints, skel = _game_joints(namespace)
    index = dict((_long(j), b) for b, j in joints.items()) if joints else {}
    out = []
    for joint in offset_joints(namespace):
        p = plug(joint)
        if p is None:
            continue
        now = read(p)
        per_axis = [_keys(q) for q in _plugs(joint)]
        keyed = any(per_axis)
        values = [now]
        if keyed:
            times = sorted(set(t for keys in per_axis for t, _v in keys))
            maps = [dict(keys) for keys in per_axis]
            values += [tuple(maps[a].get(t, now[a]) for a in range(3)) for t in times]
        largest = max(qm.v_len(v) for v in values)
        if largest <= 1e-9:
            continue
        b = index.get(joint)
        name = bone_name(joint)
        rest = skel.reference_pose[b][0] if (skel is not None and b is not None) else (0.0, 0.0, 0.0)
        text = describe(name, rest, values if keyed else [now])[0]
        out.append({"bone": name, "joint": joint, "value": now, "keyed": keyed, "largest": largest,
                    "wired": wiring(joint) is not None, "text": text})
    out.sort(key=lambda r: -r["largest"])
    return out


def summary(namespace=None, rows=None):
    """One line for a panel: what the rig holds now. rows: a list_offsets() result, to avoid reading twice."""
    rows = list_offsets(namespace) if rows is None else rows
    if not rows:
        return "Every bone is at the rig's own length."
    named = ", ".join(r["text"] + (" (keyed)" if r["keyed"] else "") for r in rows[:LISTED])
    if len(rows) > LISTED:
        named += ", and %d more" % (len(rows) - LISTED)
    line = "%d bone%s off the rig's rest length: %s." % (len(rows), "" if len(rows) == 1 else "s", named)
    loose = [r["bone"] for r in rows if not r["wired"]]
    if loose:
        line += (" NOT CONNECTED to the joint, so the viewport does not show it: %s. Read from the rig reconnects it."
                 % ", ".join(loose[:LISTED]))
    return line


def repair(namespace=None):
    """Reconnect every offset in use that no longer reaches its joint. Returns (bones repaired, [(bone, why)] still broken)."""
    try:
        adopt(namespace)
    except Exception:
        pass
    joints, skel = _game_joints(namespace)
    index = dict((_long(j), b) for b, j in joints.items()) if joints else {}
    fixed, broken = [], []
    for joint in offset_joints(namespace):
        b = index.get(joint)
        space = joints.get(skel.parents[b]) if (skel is not None and b is not None and skel.parents[b] >= 0) else None
        state = check_wiring(joint, space)
        if state == "repaired":
            fixed.append(bone_name(joint))
        elif state != "ok":
            broken.append((bone_name(joint), state[1]))
    return fixed, broken


def select(namespace=None):
    """Select the game joints that carry an offset, so the Channel Box shows Bone Offset X, Y, Z. Returns the joints."""
    found = [r["joint"] for r in list_offsets(namespace)]
    if found:
        cmds.select(found, replace=True)
    return found


def reset(namespace=None):
    """Every offset of the rig back to zero, keys removed: the rig's own lengths again. One undo step.
    Returns the bones that were reset. The attributes stay, at zero, where they change nothing. A channel that is
    locked or driven is left and named in LAST_SKIPPED as (bone, why)."""
    del LAST_SKIPPED[:]
    done = []
    cmds.undoInfo(openChunk=True, chunkName="FO4 reset bone lengths")
    try:
        for joint in offset_joints(namespace):
            if not in_use(joint):
                continue
            why = _why_not(joint)
            if why:
                LAST_SKIPPED.append((bone_name(joint), why))
                continue
            try:
                for p in _plugs(joint):
                    cmds.cutKey(p, clear=True)
                    cmds.setAttr(p, 0.0)
                done.append(bone_name(joint))
            except Exception as e:
                LAST_SKIPPED.append((bone_name(joint), str(e).strip()))
    finally:
        cmds.undoInfo(closeChunk=True)
    return done


def clear_for_new_animation(namespace=None, log=None):
    """For tools that start a new animation on the rig (mocap retarget, power armor retarget): the bone lengths of an
    imported clip do not belong to it, so they are reset, and the log says which. Returns the line, or ""."""
    try:
        done = reset(namespace)
    except Exception:
        return ""
    line = ""
    if done:
        line = ("Bone lengths left by an imported clip were reset to the rig's own on %d bone%s (%s%s): they belong to that "
                "clip, not to this new animation." % (len(done), "" if len(done) == 1 else "s", ", ".join(done[:LISTED]),
                                                      ", and %d more" % (len(done) - LISTED) if len(done) > LISTED else ""))
    if LAST_SKIPPED:
        line += ("%sBone Offset channels that are locked or driven were left as they are, and an export writes them: %s."
                 % (" " if line else "", ", ".join(b for b, _w in LAST_SKIPPED[:LISTED])))
    if line and log:
        log(line)
    return line
