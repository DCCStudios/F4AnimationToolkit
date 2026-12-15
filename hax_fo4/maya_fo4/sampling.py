"""Sample the game skeleton straight from the scene into a neutral clip.

No FBX and no bake. Each frame is evaluated and every export joint's transform is read
through OpenMaya 2 and expressed relative to its HKX parent, using the parent table of
the vanilla skeleton. That matters for CamTarget, whose HKX parent is Root while its
scene parent is CamTargetParent, and for Root itself, which is measured against the
game space node so the group's orientation never leaks into the clip.

    clip = sample_clip(start, end)                     scene frames, scene frame rate
    clip = sample_clip(10, 40, namespace="hero")       one character of several
    clip = sample_clip(times=[0, 1, 2, 10, 11])        explicit scene times

Sampling steps the scene time (the only mode: evaluating in an MDGContext gave rotations
83 degrees off on the rig, audit A4 defect 7) inside scene.dg_evaluation, so the evaluation
manager mode and cached playback never change the result. The scene is left as it was:
current time, evaluation mode and cached playback are restored and nothing enters the undo
queue.
"""
import math
import random
import time

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import maya.cmds as cmds
import maya.mel as mel

from . import bone_offsets
from . import clip as clipmod
from . import scene as scenemod
from . import skeleton_data

SHEAR_WARN = 1e-4
NONUNIFORM_WARN = 1e-3
SPACE_SCALE_WARN = 1e-4
IMPORTED_ROOT_MOTION_ATTR = "fo4ImportedRootMotion"   # importer.ROOT_MOTION_ATTR: a reference frame left in place
IMPORTED_CLIP_INFO_ATTR = "fo4ImportedClipInfo"       # importer.CLIP_INFO_ATTR: JSON list of import records, newest last


def imported_attr(gs, attr):
    """The JSON value of an import attribute on the character's game Root joint, or None."""
    root_joint = gs.joint_for(0)
    try:
        if root_joint and cmds.attributeQuery(attr, node=root_joint, exists=True):
            import json
            return json.loads(cmds.getAttr(root_joint + "." + attr) or "null")
    except Exception:
        pass
    return None


def scene_fps():
    try:
        fps = float(mel.eval("currentTimeUnitToFPS"))
        return fps if fps > 0 else 30.0
    except Exception:
        return 30.0


def _dag(path):
    sel = om.MSelectionList()
    sel.add(path)
    return sel.getDagPath(0)


def _plug(dag, attr, element=None):
    p = om.MFnDependencyNode(dag.node()).findPlug(attr, False)
    if element is not None:
        p = p.elementByLogicalIndex(element)
    return p


def _matrix(plug):
    return om.MFnMatrixData(plug.asMObject()).matrix()


def _rest_matrix(trs):
    T, R, S = trs
    tm = om.MTransformationMatrix()
    tm.setScale(S, om.MSpace.kTransform)
    tm.setRotation(om.MQuaternion(R[0], R[1], R[2], R[3]))
    tm.setTranslation(om.MVector(T[0], T[1], T[2]), om.MSpace.kTransform)
    return tm.asMatrix()


def _det3(m):
    return (m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8])
            + m[2] * (m[4] * m[9] - m[5] * m[8]))


def _decompose(m):
    tm = om.MTransformationMatrix(m)
    t = tm.translation(om.MSpace.kTransform)
    q = tm.rotation(asQuaternion=True)
    s = tm.scale(om.MSpace.kTransform)
    sh = tm.shear(om.MSpace.kTransform)
    return ((t.x, t.y, t.z), (q.x, q.y, q.z, q.w), (s[0], s[1], s[2])), max(abs(sh[0]), abs(sh[1]), abs(sh[2]))


def _flat(m):
    return [m[i] for i in range(16)]


def hkx_locals_from_world(world, space, skeleton):
    """HKX local matrices from world matrices {bone index: MMatrix} and the game space matrix."""
    out = {}
    for i, w in world.items():
        p = skeleton.parents[i]
        pw = world.get(p) if p >= 0 else space
        if pw is None:
            continue
        out[i] = w * pw.inverse()
    return out


class _Plan(object):
    """Per bone: how to get its HKX local matrix on a frame."""

    def __init__(self, game_skeleton, skeleton, missing, lock_translation=True, lock_source="hkx_reference", fix_offsets=False):
        self.skeleton = skeleton
        self.locked = {}                          # bone index -> exact translation
        self.offset_plug = {}                     # bone index -> fo4BoneOffset plug of its joint (bone_offsets)
        self.offset_seen = {}                     # bone index -> largest offset read while sampling
        self.offset_broken = []                   # (bone, why): an offset that does not reach its joint, left out
        self.offset_repaired = []                 # bones whose offset was reconnected before sampling
        self.count = len(skeleton)
        self.local_plug = [None] * self.count     # joint.matrix when the scene parent is the HKX parent
        self.world_plug = [None] * self.count
        self.rest = [None] * self.count           # rest matrix for bones with no joint
        self.missing = []
        self.indirect = []                        # bones resolved through world matrices
        self.has_children = set(p for p in skeleton.parents if p >= 0)
        dags = {}
        for i in range(self.count):
            path = game_skeleton.joint_for(i)
            if path is None:
                self.missing.append(skeleton.bones[i])
                self.rest[i] = _rest_matrix(skeleton.reference_pose[i])
                continue
            dags[i] = _dag(path)
            self.world_plug[i] = _plug(dags[i], "worldMatrix", 0)
            offset = bone_offsets.plug(path)
            if offset is not None:
                # What is written must be what the viewport shows: an offset in use has to reach its joint, in the
                # frame of this skeleton's parent bone. One that does not is reconnected, or left out and named.
                # Only an export changes the scene for this (fix_offsets): any other sampling (the import record's
                # pose, the fidelity check) reads, and leaves out an offset that is not connected.
                p = skeleton.parents[i]
                if fix_offsets:
                    state = bone_offsets.check_wiring(path, game_skeleton.joint_for(p) if p >= 0 else None)
                elif bone_offsets.in_use(path) and bone_offsets.wiring(path) is None:
                    state = ("broken", "it is not connected to the joint")
                else:
                    state = "ok"
                if state == "repaired":
                    self.offset_repaired.append(skeleton.bones[i])
                if state in ("ok", "repaired"):
                    self.offset_plug[i] = offset
                else:
                    self.offset_broken.append((skeleton.bones[i], state[1]))
            if lock_translation:
                rest_t = scenemod.locked_translation(path, skeleton, i, lock_source)
                if rest_t is not None:
                    self.locked[i] = rest_t
        if self.missing and missing == "error":
            raise RuntimeError("These skeleton bones have no joint in the scene: %s" % ", ".join(self.missing))
        space = game_skeleton.game_space
        if not space:
            raise RuntimeError("No game space node for the character in namespace %r. Root is measured against "
                               "%s (or the node fo4RigInfo.gameSpace names); without it the Root track would be "
                               "taken against the Maya world, in the wrong axes. Use the FO4 base scene or rig, "
                               "or restore that node." % (game_skeleton.namespace, scenemod.GAME_SPACE))
        space_dag = _dag(space)
        self.space_plug = _plug(space_dag, "worldMatrix", 0)
        self.root_plug = self.world_plug[0] if self.count else None
        for i, d in dags.items():
            p = skeleton.parents[i]
            parent_dag = om.MDagPath(d)
            parent_dag.pop()
            if p < 0:
                direct = parent_dag == space_dag
            else:
                direct = p in dags and parent_dag == dags[p]
            if direct:
                self.local_plug[i] = _plug(d, "matrix")
            else:
                self.indirect.append(skeleton.bones[i])

    def world(self, i, cache):
        if i in cache:
            return cache[i]
        if self.world_plug[i] is not None:
            m = _matrix(self.world_plug[i])
        else:
            p = self.skeleton.parents[i]
            m = self.rest[i] * (self.world(p, cache) if p >= 0 else self.space(cache))
        cache[i] = m
        return m

    def space(self, cache):
        if "space" not in cache:
            cache["space"] = _matrix(self.space_plug)
        return cache["space"]

    def offset(self, i):
        """The joint's bone length offset on this frame (x, y, z), or None when it has none or it is zero."""
        plug = self.offset_plug.get(i)
        if plug is None:
            return None
        v = bone_offsets.read(plug)
        if v[0] == 0.0 and v[1] == 0.0 and v[2] == 0.0:
            return None
        size = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        if size > self.offset_seen.get(i, 0.0):
            self.offset_seen[i] = size
        return v

    def local(self, i, cache):
        if self.local_plug[i] is not None:
            return _matrix(self.local_plug[i])
        if self.world_plug[i] is None:
            return self.rest[i]
        p = self.skeleton.parents[i]
        parent_world = self.world(p, cache) if p >= 0 else self.space(cache)
        return self.world(i, cache) * parent_world.inverse()


def sample_clip(*args, **kwargs):
    """Sample the game skeleton into a neutral clip, in DG evaluation (see scene.dg_evaluation).
    Arguments as for _sample_clip below."""
    with scenemod.dg_evaluation():
        return _sample_clip(*args, **kwargs)


def _sample_clip(start=None, end=None, fps=None, namespace=None, under=None, skeleton="auto", mode="sweep",
                 missing="rest", game_skeleton=None, log=None, lock_translation=True, times=None, order="forward",
                 lock_source="hkx_reference", exclude=None, strict_namespace=False, fix_offsets=False):
    """Sample frames start..end (scene frames, both ends included) into a neutral clip.

    fps        sample rate of the result. None means the scene rate, one sample per frame.
               Another value samples at start + i * scene_fps / fps.
    times      explicit scene times instead of start, end and fps (fps then only labels the clip)
    namespace  namespace of the character, None to work it out
    under, exclude, strict_namespace   passed to scene.find_game_skeleton
    skeleton   "auto", "3rd" or "1st" (the rig decides human or power armor), or a skeleton_data kind
    mode       "sweep", the only mode (kept as an argument so a wrong value fails loudly)
    order      "forward", "reverse" or "random": the order frames are visited in. The result
               is always in time order; the choice exists to prove it does not matter.
    missing    "rest" fills a bone that has no joint with its reference pose, "error" raises
    lock_translation  a joint with fo4AllowTranslate off gets an exact constant translation
    lock_source       "hkx_reference" (skeleton.hkx reference pose) or "nif_rest" (fo4RestLocalMatrix)
    fix_offsets       the exporter's: a bone length offset (bone_offsets) in use that does not reach its joint, or is
                      wired in the frame of another skeleton kind's parent bone, is reconnected before sampling. Off:
                      nothing in the scene changes, and an offset that is not connected is left out and named

    Raises on a mirrored bone (negative determinant): an HKX track cannot hold it.
    """
    log = log or (lambda m: None)
    if mode != "sweep":
        raise ValueError("sampler mode %r does not exist; the sampler always steps the scene time "
                         "(the MDGContext mode was removed: it read the rig wrong)" % (mode,))
    gs = game_skeleton or scenemod.find_game_skeleton(namespace=namespace, under=under, kind=skeleton,
                                                      exclude=exclude, strict_namespace=strict_namespace)
    skel = skeleton_data.get(gs.kind)
    if fix_offsets:
        # An export of a scene whose offsets were made at import time on an older rig, against a rig that has them
        # built in: the joints go back to the rig's own offset nodes and the scene's failed addAttr edits are removed
        # (bone_offsets.adopt). Nothing happens in any other scene, and no value changes.
        try:
            bone_offsets.adopt(getattr(gs, "namespace", None), log)      # it logs what it did, with its counts
        except Exception:
            pass
    plan = _Plan(gs, skel, missing, lock_translation, lock_source, fix_offsets)
    locked = plan.locked
    worst_lock = 0.0
    sfps = scene_fps()
    if times is not None:
        times = [float(t) for t in times]
        fps = float(fps) if fps else sfps
        count = len(times)
    else:
        fps = float(fps) if fps else sfps
        step = sfps / fps
        count = int(round((float(end) - float(start)) / step)) + 1
        times = [float(start) + i * step for i in range(count)]
        if times and times[-1] > float(end) + 1e-6:
            times = times[:-1]
            count = len(times)
    if count < 2:
        raise ValueError("the range gives %d sample(s); a clip needs at least 2" % count)
    visit = list(range(count))
    if order == "reverse":
        visit.reverse()
    elif order == "random":
        random.Random(1234).shuffle(visit)
    elif order != "forward":
        raise ValueError("order must be forward, reverse or random")
    frames = [None] * count
    root_world = [None] * count
    space_world = [None] * count
    worst_shear = 0.0
    shear_bone = ""
    worst_nonuniform = 0.0
    nonuniform_bone = ""
    mirrored = None
    n = plan.count
    undo_was_on = cmds.undoInfo(q=True, state=True)
    original_time = oma.MAnimControl.currentTime()
    suspended = False
    t0 = time.time()
    try:
        if undo_was_on:
            cmds.undoInfo(stateWithoutFlush=False)
        if not cmds.about(batch=True):
            cmds.refresh(suspend=True)
            suspended = True
        for k in visit:
            cmds.currentTime(times[k], edit=True, update=True)
            cache = {}
            row = []
            for i in range(n):
                m = plan.local(i, cache)
                if mirrored is None and _det3(m) < 0.0:
                    mirrored = (skel.bones[i], times[k])
                trs, shear = _decompose(m)
                if shear > worst_shear:
                    worst_shear, shear_bone = shear, skel.bones[i]
                if i in plan.has_children:
                    s = trs[2]
                    nu = max(s) - min(s)
                    if nu > worst_nonuniform:
                        worst_nonuniform, nonuniform_bone = nu, skel.bones[i]
                # A bone length offset (bone_offsets) is part of what the game gets: rest translation plus offset.
                # The joint shows it through its offsetParentMatrix, which joint.matrix leaves out and the world
                # matrices include, so it is added here for a locked bone and for a bone read from joint.matrix.
                off = plan.offset(i) if plan.offset_plug else None
                if i in locked:
                    rest_t = locked[i]
                    seen = trs[0]
                    if off is not None:
                        rest_t = (rest_t[0] + off[0], rest_t[1] + off[1], rest_t[2] + off[2])
                        if plan.local_plug[i] is not None:
                            seen = (seen[0] + off[0], seen[1] + off[1], seen[2] + off[2])
                    worst_lock = max(worst_lock, abs(seen[0] - rest_t[0]), abs(seen[1] - rest_t[1]), abs(seen[2] - rest_t[2]))
                    trs = (rest_t, trs[1], trs[2])
                elif off is not None and plan.local_plug[i] is not None:
                    trs = ((trs[0][0] + off[0], trs[0][1] + off[1], trs[0][2] + off[2]), trs[1], trs[2])
                row.append(trs)
            frames[k] = row
            space_world[k] = _flat(plan.space(cache))
            root_world[k] = _flat(plan.world(0, cache))
    finally:
        try:
            oma.MAnimControl.setCurrentTime(original_time)
        except Exception:
            pass
        if suspended:
            cmds.refresh(suspend=False)
        if undo_was_on:
            cmds.undoInfo(stateWithoutFlush=True)
    if mirrored:
        raise RuntimeError("Bone %s is mirrored (negative scale) at frame %g. An HKX track holds translation, rotation "
                           "and positive scale only, so the file would be wrong. Remove the negative scale." % mirrored)
    elapsed = time.time() - t0
    imported_rm = imported_attr(gs, IMPORTED_ROOT_MOTION_ATTR)
    imported_info = imported_attr(gs, IMPORTED_CLIP_INFO_ATTR)
    if isinstance(imported_info, dict):
        imported_info = [imported_info]
    out = clipmod.new_clip(fps, skel.bones, list(range(n)), frames, gs.kind)
    clipmod.make_quaternions_continuous(out)
    sm = om.MTransformationMatrix(om.MMatrix(space_world[0])).scale(om.MSpace.kTransform)
    out["scene"] = {"times": list(times), "root_world": root_world, "space_world": space_world}
    out["source"] = {
        "sampler": "sweep", "order": order, "frames": count, "start": times[0], "end": times[-1], "scene_fps": sfps,
        "ms_per_frame": 1000.0 * elapsed / count, "joints_found_by": gs.source, "namespace": gs.namespace,
        "game_space": gs.game_space, "game_space_scale": tuple(sm), "rig_info": gs.rig_info,
        "filled_from_rest": list(plan.missing),
        "resolved_through_world_matrices": list(plan.indirect),
        "max_shear": worst_shear, "max_shear_bone": shear_bone,
        "max_nonuniform_scale": worst_nonuniform, "max_nonuniform_scale_bone": nonuniform_bone,
        "translation_locked_bones": len(locked), "max_locked_translation_drift": worst_lock,
        "lock_source": lock_source, "joints": {i: j for i, j in gs.joints.items()},
        "bone_offsets": {skel.bones[i]: v for i, v in sorted(plan.offset_seen.items())},
        "bone_offsets_broken": list(plan.offset_broken), "bone_offsets_repaired": list(plan.offset_repaired),
        "imported_root_motion": imported_rm, "imported_clip_info": imported_info or [], "unit_fps": sfps,
    }
    log("Sampled %d frames x %d bones in %.1f ms per frame (joints from %s, namespace %r)"
        % (count, n, out["source"]["ms_per_frame"], gs.source, gs.namespace))
    if locked:
        log("%d bones have fo4AllowTranslate off and got their constant translation from the %s (largest drift replaced: %.5f units)"
            % (len(locked), "skeleton.hkx reference pose" if lock_source != "nif_rest" else "NIF rest pose", worst_lock))
    if plan.offset_seen:
        rows = sorted(plan.offset_seen.items(), key=lambda kv: -kv[1])
        log("%d bone(s) carry a bone length offset on the rig and are written at the rest pose plus that offset: %s%s"
            % (len(rows), ", ".join("%s %.2f" % (skel.bones[i], v) for i, v in rows[:6]),
               ", and %d more" % (len(rows) - 6) if len(rows) > 6 else ""))
    if plan.offset_repaired:
        log("Bone Offset reconnected to its joint before sampling: %s" % ", ".join(plan.offset_repaired))
    if plan.offset_broken:
        log("WARNING: " + bone_offsets.export_warning({}, plan.offset_broken))
    if plan.missing:
        log("WARNING: no joint for %d bone(s), wrote their reference pose: %s" % (len(plan.missing), ", ".join(plan.missing)))
    if worst_shear > SHEAR_WARN:
        log("WARNING: shear %.5f on %s is dropped; an HKX track holds translation, rotation and scale only" % (worst_shear, shear_bone))
    return out


def independent_joint_set(gs):
    """Find the character's game joints again, without the lookup the sampler used, and check them.

    Scans every joint in the scene for fo4HkxIndex in the character's namespace (outside the
    exporter's temporary group), then checks: the same joints as the sampler's set; each
    joint's fo4HkxBoneName equals the skeleton.hkx bone of its index; fo4RigInfo, when the
    character has one, names the same joint and bone for every index it lists.
    Returns ({bone index: full path}, problems)."""
    skel = skeleton_data.get(gs.kind)
    found = {}
    problems = []
    for j in scenemod.skeleton_joints(cmds.ls(type="joint", long=True) or []):
        if scenemod.is_temporary(j) or scenemod.namespace_of(j) != gs.namespace:
            continue
        if not cmds.attributeQuery(scenemod.INDEX_ATTR, node=j, exists=True):
            continue
        i = int(cmds.getAttr(j + "." + scenemod.INDEX_ATTR))
        if i < 0 or i >= len(skel) or (gs.kind == "1st" and i == 94):
            continue
        if gs.kind == "pa1st" and i >= skeleton_data.SHARED_BONES:
            continue        # armor bones and CamTarget: not in the first person skeleton
        if i in found:
            problems.append("two joints claim bone %d (%s): %s and %s" % (i, skel.bones[i], found[i], j))
            continue
        found[i] = j
        if cmds.attributeQuery(scenemod.HKX_NAME_ATTR, node=j, exists=True):
            name = cmds.getAttr(j + "." + scenemod.HKX_NAME_ATTR) or ""
            if name and name.lower() != skel.bones[i].lower():
                problems.append("joint %s says bone %r, the skeleton has %r at index %d" % (j, name, skel.bones[i], i))
    if set(found) != set(gs.joints):
        problems.append("%d joints found again, the sampler used %d" % (len(found), len(gs.joints)))
    else:
        for i, j in found.items():
            if gs.joints[i] != j:
                problems.append("bone %s: the sampler read %s, the scene's joint is %s" % (skel.bones[i], gs.joints[i], j))
                break
    info = gs.rig_info
    if info and cmds.attributeQuery("exportJoints", node=info, exists=True):
        ns = scenemod.namespace_of(info)
        names = {}
        if cmds.attributeQuery("exportBoneNames", node=info, exists=True):
            for k in cmds.getAttr(info + ".exportBoneNames", multiIndices=True) or []:
                names[k] = cmds.getAttr("%s.exportBoneNames[%d]" % (info, k)) or ""
        for k in cmds.getAttr(info + ".exportJoints", multiIndices=True) or []:
            if k not in found:
                continue
            value = cmds.getAttr("%s.exportJoints[%d]" % (info, k)) or ""
            target = cmds.ls(("%s:%s" % (ns, value)) if ns else value, long=True) or []
            if len(target) == 1 and target[0] != found[k]:
                problems.append("fo4RigInfo names %s for bone %s, the scene's joint is %s" % (target[0], skel.bones[k], found[k]))
                break
            if names.get(k) and gs.kind in ("3rd", "pa3rd") and names[k].lower() != skel.bones[k].lower():
                problems.append("fo4RigInfo lists bone %r at index %d, the skeleton has %r" % (names[k], k, skel.bones[k]))
                break
    return found, problems


def live_check(gs, clip, frame_index, scene_time, translation_tol=1e-3, angle_tol=0.01):
    """Compare one sampled frame with the character's live joints, read another way.

    The joints are found again by independent_joint_set (and checked against the skeleton and
    fo4RigInfo). Sets the time and reads every joint by full path with cmds.getAttr (not the
    sampler's MPlugs): its local matrix attribute when its scene parent is its HKX parent (the
    game space for Root), else its world matrix against the HKX parent's. Compares
    with clip["frames"][frame_index] (translation is skipped on bones whose translation the
    sampler locks). Returns (worst translation, worst angle in degrees, bone of the worst
    error, list of problems). Runs in DG evaluation and puts the time back.
    """
    import math
    from . import qsmath as qm
    skel = skeleton_data.get(gs.kind)
    problems = []
    joints, set_problems = independent_joint_set(gs)
    if set_problems:
        return 0.0, 0.0, "", ["the joint set does not match the character: " + set_problems[0]]
    space_long = cmds.ls(gs.game_space, long=True)[0]
    with scenemod.dg_evaluation():
        original_time = oma.MAnimControl.currentTime()
        try:
            cmds.currentTime(scene_time, edit=True, update=True)
            space = om.MMatrix(cmds.getAttr(space_long + ".worldMatrix[0]"))
            world = {i: om.MMatrix(cmds.getAttr(j + ".worldMatrix[0]")) for i, j in joints.items()}
            direct = {}
            for i, j in joints.items():
                parent = (cmds.listRelatives(j, parent=True, fullPath=True) or [None])[0]
                p = skel.parents[i]
                want = space_long if p < 0 else joints.get(p)
                # A joint with a bone length offset shows it through its offsetParentMatrix, which .matrix leaves out:
                # such a joint is read from the world matrices, so this check sees the offset the sampler added.
                if parent is not None and parent == want and not bone_offsets.has(j):
                    direct[i] = om.MMatrix(cmds.getAttr(j + ".matrix"))
        finally:
            oma.MAnimControl.setCurrentTime(original_time)
    locals_ = hkx_locals_from_world(world, space, skel)
    locals_.update(direct)
    row = clip["frames"][frame_index]
    wt = wr = worst_score = 0.0
    wbone = ""
    for i, m in locals_.items():
        if i >= len(row):
            continue
        (T, R, _S), _sh = _decompose(m)
        sT, sR, _sS = row[i]
        dt = 0.0 if scenemod.is_translation_locked(gs.joints[i]) else math.sqrt(sum((a - b) ** 2 for a, b in zip(T, sT)))
        dr = qm.q_angle_deg(R, sR)
        score = max(dt / translation_tol, dr / angle_tol)
        if score > worst_score:
            worst_score, wbone = score, skel.bones[i]
        wt, wr = max(wt, dt), max(wr, dr)
    if wt > translation_tol or wr > angle_tol:
        problems.append("the sampled skeleton differs from the live game joints at frame %g by %.4f units and %.3f degrees "
                        "(worst bone %s)" % (scene_time, wt, wr, wbone))
    return wt, wr, wbone, problems


def world_matrices(nodes, scene_time):
    """World matrices (flat lists) of nodes at one scene time, in DG evaluation. Time is restored."""
    with scenemod.dg_evaluation():
        original_time = oma.MAnimControl.currentTime()
        try:
            cmds.currentTime(scene_time, edit=True, update=True)
            return {n: cmds.xform(n, q=True, matrix=True, worldSpace=True) for n in nodes}
        finally:
            oma.MAnimControl.setCurrentTime(original_time)
