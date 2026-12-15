"""Weapon assembly poses: put the weapon and weapon part controls where a clip has them.

In vanilla weapon clips the part bones (bolt, magazine, trigger, optics, extras, IK targets)
hold constant values per weapon that are not the skeleton's reference pose. The rig starts
them at the third person reference pose, so a new animation should begin from the pose a
clip of that weapon holds.

    from maya_fo4 import weapon_pose as wp
    pose = wp.pose_from_clip(r"...\\huntingrifle\\wpnreload.hkx", frame=0)
    wp.apply_pose(pose)                 # held pose, no keys
    wp.apply_pose(pose, key=True)       # keyed on the current frame
    wp.save_preset("Hunting rifle 1st", pose)
    wp.apply_pose(wp.load_preset("Hunting rifle 1st"))

A pose is {"name", "skeleton", "source", "bones": {HKX bone name: [T, R, S]}} with the
bone's local transform as the clip stores it (R as x, y, z, w). It does not depend on a rig
build. apply_pose goes through the importer: a temporary skeleton carries the pose, the
weapon controls follow it in their default spaces, and their values are read back.

set_bone_locals is the direct way the weapon browser uses: it moves each named control,
in whatever space it is in, until its game bone has the wanted local transform, and leaves
every other control alone:

    wp.set_bone_locals(wp.seat_pose(entry, "1st")["bones"], namespace="hero")
"""
import json
import os
import re

import maya.cmds as cmds

from . import clip as clipmod
from . import hkx_backend
from . import importer
from . import skeleton_data

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "weapon_poses")


def is_weapon_bone(name):
    return name.lower().startswith("weapon")


def user_folder():
    return os.path.join(cmds.internalVar(userAppDir=True), "fo4_weapon_poses")


def pose_from_clip(clip_or_path, frame=0, name=None):
    """Weapon bone locals on one frame of a clip (frame counts from 0 at the clip's own rate)."""
    clip = hkx_backend.read_clip(clip_or_path) if isinstance(clip_or_path, str) else clip_or_path
    frame = max(0, min(int(frame), len(clip["frames"]) - 1))
    row = clip["frames"][frame]
    bones = {}
    for t, bone in enumerate(clip["bone_names"]):
        if is_weapon_bone(bone):
            T, R, S = row[t]
            bones[bone] = [list(T), list(R), list(S)]
    if not bones:
        raise RuntimeError("This clip has no weapon bone tracks.")
    source = clip_or_path if isinstance(clip_or_path, str) else ""
    return {"name": name or (os.path.splitext(os.path.basename(source))[0] if source else "pose"),
            "skeleton": clip.get("skeleton") or "3rd", "source": "%s, frame %d" % (source, frame), "bones": bones}


def pose_from_scene(namespace=None, name="scene pose"):
    """Weapon bone locals of the game skeleton on the current frame."""
    from . import sampling
    now = cmds.currentTime(query=True)
    clip = sampling.sample_clip(now, now + 1, namespace=namespace)
    cmds.currentTime(now, edit=True)
    pose = pose_from_clip(clip, 0, name)
    pose["source"] = "scene, frame %g" % now
    return pose


def weapon_mapping(namespace=""):
    """The importer's control map cut down to the weapon controls, with nothing else the import would touch."""
    full = importer.augment_mapping_from_scene(importer.load_mapping(), namespace)
    controls = [e for e in full.get("controls", []) if is_weapon_bone(e.get("bone") or "")]
    return {"name": "weapon controls", "limbs": {}, "twist": [], "controls": controls,
            "fixed_blends": [], "ik_zero_controls": {}}


def apply_pose(pose, key=False, namespace=None, log=None):
    """Set the weapon controls to a pose, in DG evaluation (see evalguard.dg_evaluation). See _apply_pose."""
    from .evalguard import dg_evaluation
    with dg_evaluation():
        return _apply_pose(pose, key, namespace, log)


def _apply_pose(pose, key=False, namespace=None, log=None):
    """Set the weapon controls to a pose, in their default spaces. One undo step.

    key=False leaves a held pose with no keys. key=True keys the controls on the current frame.
    Returns {"controls": [names], "missing_bones": [...], "missing_controls": [...]}.
    """
    log = log or (lambda m: None)
    # The first person skeleton is the third person one without its last bone, so third
    # person indices fit both.
    kind = "3rd"
    skel = skeleton_data.get(kind)
    names, indices, row = [], [], []
    missing = []
    for bone, trs in pose["bones"].items():
        i = skel.index(bone)
        if i < 0:
            missing.append(bone)
            continue
        names.append(skel.bones[i])
        indices.append(i)
        row.append((tuple(trs[0]), tuple(trs[1]), tuple(trs[2])))
    order = sorted(range(len(indices)), key=lambda k: indices[k])
    names = [names[k] for k in order]
    indices = [indices[k] for k in order]
    row = [row[k] for k in order]
    if not names:
        raise RuntimeError("None of the pose's bones are in the %s person skeleton." % kind)
    fps = importer._scene_fps()
    clip = clipmod.new_clip(fps, names, indices, [list(row), list(row)], skeleton=kind)
    now = cmds.currentTime(query=True)
    selection = cmds.ls(selection=True, long=True) or []
    cmds.undoInfo(openChunk=True, chunkName="FO4 weapon pose")
    try:
        ns = namespace or ""
        rep = importer.import_to_rig(clip, weapon_mapping(ns), {
            "namespace": namespace, "skeleton": "3rd", "start_frame": now, "fps_mode": "resample", "root_motion": "in_place",
            "annotations": False, "set_playback_range": False, "use_rig_info": False,
            "weapon_space": "default", "weapon_rest": "keep", "twist": "zero_autotwist"}, log=lambda m: None)
        controls = [line.split(" <- ")[0] for line in rep["constrained"]]
        nodes = [importer._find_control(ns, c) for c in controls]
        nodes = [n for n in nodes if n]
        cmds.currentTime(now, edit=True)
        for node in nodes:
            if key:
                cmds.cutKey(node, attribute=("tx", "ty", "tz", "rx", "ry", "rz"), time=(now + 0.5, now + 1.5), clear=True)
            else:
                # Read the baked values, remove the keys, then set the values as a held pose.
                for a in ("tx", "ty", "tz", "rx", "ry", "rz"):
                    plug = "%s.%s" % (node, a)
                    if not cmds.keyframe(node, attribute=a, query=True, keyframeCount=True):
                        continue
                    value = cmds.getAttr(plug, time=now)
                    cmds.cutKey(plug, clear=True)
                    cmds.setAttr(plug, value)
        if not key:
            from . import space_switch
            from . import zero_pose
            zero_pose.zero_static(nodes, log)      # already there when the import zeroed them; a rig option may be off
            for entry in space_switch.list_space_controls(namespace=ns):
                node, attr = entry["key_plug"].rsplit(".", 1)
                if cmds.keyframe(node, attribute=attr, query=True, keyframeCount=True):
                    cmds.cutKey(node, attribute=attr, clear=True)
        log("Weapon pose '%s' set on %d controls%s." % (pose.get("name", ""), len(nodes), ", keyed on frame %g" % now if key else ""))
        return {"controls": controls, "missing_bones": missing, "missing_controls": rep["missing_controls"]}
    finally:
        cmds.currentTime(now, edit=True)
        if selection:
            cmds.select([s for s in selection if cmds.objExists(s)], replace=True)
        cmds.undoInfo(closeChunk=True)


def _file_name(name):
    return re.sub(r"[^A-Za-z0-9 _.-]+", "_", name).strip() + ".json"


def save_preset(name, pose, folder=None):
    folder = folder or user_folder()
    os.makedirs(folder, exist_ok=True)
    data = dict(pose)
    data["name"] = name
    path = os.path.join(folder, _file_name(name))
    with open(path, "w") as fh:
        json.dump(data, fh, indent=1)
    return path


def list_presets(folders=None):
    """{preset name: path}. The user's presets win over the shipped ones of the same name."""
    out = {}
    for folder in folders or (DATA_DIR, user_folder()):
        if not os.path.isdir(folder):
            continue
        for f in sorted(os.listdir(folder)):
            if f.lower().endswith(".json"):
                out[os.path.splitext(f)[0]] = os.path.join(folder, f)
    return out


def load_preset(name_or_path):
    path = name_or_path if os.path.isfile(name_or_path) else list_presets().get(name_or_path)
    if not path:
        raise RuntimeError("No weapon pose preset named %s." % name_or_path)
    with open(path, "r") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------- seated poses of catalogue weapons

def _identity():
    return [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0], [1.0, 1.0, 1.0]]


def _from_nif_local(local):
    """A catalogue bone node local ({"t", "q_wxyz", "s"}) or a nif_reader Transform as [T, R xyzw, S]."""
    if isinstance(local, dict):
        t, (w, x, y, z), s = local["t"], local["q_wxyz"], local.get("s", 1.0)
    else:
        t, (w, x, y, z), s = local.t, local.quat_wxyz(), local.s
    return [list(t), [x, y, z, w], [s, s, s]]


def seat_pose(entry, view="3rd", source="clip", grip=False, assembly=None):
    """The seated pose of a catalogue weapon: {"bones": {bone: [T, R, S]}, "source": text}.

    source "clip": the study's clip seat for this view when the weapon has one (part bones
    without a track fall back to the NIF), else the NIF. "nif": each part bone takes its
    node's local in the assembled weapon (assembly, or the catalogue's default assembly);
    a bone with no node gets identity, as the study's algorithm says. None: no part bones.
    grip adds Weapon from the clip preset (the per-family grip). WeaponLeft is never set.
    """
    from .weapon_assembly import PART_BONES
    preset = (entry.get("presets") or {}).get(view) or {}
    nodes = {}
    if assembly is not None:
        nodes = {b: n.local for b, n in assembly.driven().items() if b != "Weapon"}
    else:
        nodes = {b: v["local"] for b, v in (entry.get("bone_nodes") or {}).get(view, {}).items()}
    bones, notes = {}, []
    if source:
        use_clip = source == "clip" and preset.get("bones") and not preset.get("generic")
        for b in PART_BONES:
            if use_clip and preset["bones"].get(b):
                bones[b] = preset["bones"][b]
            elif b in nodes:
                bones[b] = _from_nif_local(nodes[b])
            else:
                bones[b] = _identity()
        notes.append(("clip seat of %s" % preset.get("source")) if use_clip else "NIF node locals")
    if grip:
        if preset.get("bones", {}).get("Weapon"):
            bones["Weapon"] = preset["bones"]["Weapon"]
            notes.append("grip from %s" % preset.get("source"))
        else:
            notes.append("no grip preset for this weapon, Weapon_R left alone")
    return {"bones": bones, "source": "; ".join(notes), "view": view, "weapon": entry.get("name")}


def _rig_maps(namespace):
    info = ("%s:fo4RigInfo" % namespace) if namespace else "fo4RigInfo"
    if not cmds.objExists(info):
        raise RuntimeError("No FO4 rig in namespace %r." % (namespace or ""))
    pre = namespace + ":" if namespace else ""
    joints = {}
    for i in range(cmds.getAttr(info + ".exportJoints", size=True)):
        joints[cmds.getAttr("%s.exportBoneNames[%d]" % (info, i)).lower()] = pre + cmds.getAttr("%s.exportJoints[%d]" % (info, i))
    control_of = {}
    for control, joint in json.loads(cmds.getAttr(info + ".controlBoneMap")).items():
        control_of[joint] = pre + control
    return joints, control_of


def set_bone_locals(bones, namespace=None, key=False, log=None):
    """Move the controls of the named bones until each game bone has the given local transform.

    In DG evaluation (see evalguard.dg_evaluation). One undo step. Controls keep their space;
    controls of bones not named are not touched. key=False sets a held pose, except that a
    channel that already has keys gets a key on the current frame (its keys are never
    removed). key=True keys every set channel on the current frame.
    Returns {"controls", "missing", "keyed", "residual": {bone: [units, degrees]}}.
    """
    from .evalguard import dg_evaluation
    with dg_evaluation():
        return _set_bone_locals(bones, namespace, key, log)


def _set_bone_locals(bones, namespace=None, key=False, log=None):
    import maya.api.OpenMaya as om
    from . import space_switch
    from . import zero_pose
    log = log or (lambda m: None)
    ns = namespace or ""
    joints, control_of = _rig_maps(ns)
    skel = skeleton_data.get("3rd")
    items = sorted(((b, v) for b, v in bones.items() if skel.index(b) >= 0), key=lambda kv: skel.index(kv[0]))
    report = {"controls": [], "missing": [b for b in bones if skel.index(b) < 0], "keyed": [], "residual": {}, "zeroed": []}
    now = cmds.currentTime(query=True)
    channels_all = ("tx", "ty", "tz", "rx", "ry", "rz")

    def world(node):
        return om.MMatrix(cmds.getAttr(node + ".worldMatrix[0]"))

    cmds.undoInfo(openChunk=True, chunkName="FO4 weapon seated pose")
    try:
        for bone, (t, r, _s) in items:
            i = skel.index(bone)
            joint = joints.get(bone.lower())
            parent = joints.get(skel.bones[skel.parents[i]].lower()) if skel.parents[i] >= 0 else None
            bare = joint.split(":")[-1] if joint else None
            ctrl = control_of.get(bare)
            if not joint or not parent or not ctrl or not cmds.objExists(ctrl):
                report["missing"].append(bone)
                continue
            channels = [a for a in channels_all if cmds.getAttr("%s.%s" % (ctrl, a), settable=True)]
            if not channels:
                report["missing"].append(bone)
                continue
            tm = om.MTransformationMatrix()
            tm.setTranslation(om.MVector(*t), om.MSpace.kTransform)
            tm.setRotation(om.MQuaternion(r[0], r[1], r[2], r[3]))
            target = tm.asMatrix()
            had_keys = any(cmds.keyframe(ctrl, attribute=a, query=True, keyframeCount=True) for a in channels)
            err = (0.0, 0.0)
            for _ in range(4):
                J, C, P = world(joint), world(ctrl), world(parent)
                offset = J * C.inverse()
                desired = offset.inverse() * (target * P)
                space_switch.set_world_matrix(ctrl, desired, channels)
                err = space_switch.matrix_error(world(joint) * world(parent).inverse(), target)
                if err[0] < 1e-6 and err[1] < 1e-4:
                    break
            if key or had_keys:
                cmds.setKeyframe(ctrl, attribute=channels, time=now)
                report["keyed"].append(ctrl.split(":")[-1])
            else:
                # A held pose goes into the control's zero pose group (rigs that have them), so the control reads zero
                # in it: the bone stays where it was just put. A keyed control keeps its group as it is.
                report["zeroed"] += zero_pose.zero_static([ctrl], log)
            report["controls"].append(ctrl.split(":")[-1])
            report["residual"][bone] = [float(err[0]), float(err[1])]
        worst = max(report["residual"].values(), key=lambda e: e[0] + e[1]) if report["residual"] else [0.0, 0.0]
        log("Seated pose set on %d controls (largest residual %.2g units, %.2g degrees)%s%s."
            % (len(report["controls"]), worst[0], worst[1], ", keyed on frame %g" % now if report["keyed"] else "",
               "; %d of them read zero in it, the pose is in their zero pose groups" % len(report["zeroed"]) if report["zeroed"] else ""))
        return report
    finally:
        cmds.undoInfo(closeChunk=True)
