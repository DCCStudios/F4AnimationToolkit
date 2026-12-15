"""Small rig helpers behind the F4 Toolkit's rig utilities. Everything is read from the rig.

Names come from fo4RigInfo, from attributes on Main and from the importer's control map.
Rig 1.4.0 puts Master_M above Main: Master_M places the character with its game Root, Main
offsets the body over a fixed Root (master_control, master_placement, master_at_rest).
A function returns None or an empty list when the rig lacks the thing, so a window can
disable its button instead of failing.
"""
import os

import maya.cmds as cmds

from . import importer
from . import scene as scenemod

MAIN = "Main"
CONTROL_SET = "ControlSet"
BODY_MESH_ATTR = "bodyMesh"


def namespaces():
    """Namespaces that hold a rig (a node named Main with rig attributes, or fo4RigInfo). "" is the root."""
    out = set()
    for node in (cmds.ls(MAIN, recursive=True) or []) + (cmds.ls(scenemod.RIG_INFO, recursive=True) or []):
        ns = scenemod.namespace_of(node)
        # Rig 1.3.0 embeds AdvancedSkeleton's picker tabs (namespaces picker_biped, picker_fo4, picker_fo4pa); the biped
        # tab holds an item named Main. Those are picker items, not rigs.
        if ns.split(":")[-1].startswith("picker_"):
            continue
        out.add(ns)
    return sorted(out)


def rigs():
    """The rigs in the scene, one per fo4RigInfo node (or per Main when a rig has no info node):
    [{"namespace", "type", "label", "referenced", "file", "reference_node", and the describe_rigs fields}]. type is
    "human" unless fo4RigInfo.rigType says otherwise (a power armor rig says "powerArmor"); label is the display name."""
    out = []
    for ns in namespaces():
        info = _name(ns, scenemod.RIG_INFO)
        node = info if cmds.objExists(info) else main_node(ns)
        if node is None:
            continue
        kind = "human"
        if cmds.objExists(info):
            for attr in ("rigType", "rigKind"):
                if cmds.attributeQuery(attr, node=info, exists=True):
                    kind = str(cmds.getAttr("%s.%s" % (info, attr)) or kind)
        referenced = cmds.referenceQuery(node, isNodeReferenced=True)
        ref_file = cmds.referenceQuery(node, filename=True) if referenced else ""
        ref_node = cmds.referenceQuery(node, referenceNode=True) if referenced else ""
        out.append({"namespace": ns, "type": kind, "referenced": referenced, "file": ref_file, "reference_node": ref_node})
    # label: the name an animator reads ("Human rig 2.1.0", "Power armor rig 2.1.0-pa, namespace PA"), see describe_rigs.
    described = describe_rigs(out)
    for r in described:
        r["label"] = r["name"]
    return described


KIND_LABELS = {"human": "Human rig", "pa": "Power armor rig"}
FINAL_SCENES = {"human": "FO4_Rig_Final.ma", "pa": "FO4_PA_Rig_Final.ma"}


def rig_kind(rig):
    """"pa" for a power armor rig (fo4RigInfo.rigType or .skeleton says so), else "human"."""
    words = " ".join(str(rig.get(k) or "") for k in ("type", "skeleton")).lower()
    return "pa" if ("power" in words or words.strip() in ("pa",) or "powerarmor" in words) else "human"


def _info_attr(ns, attr):
    info = _name(ns, scenemod.RIG_INFO)
    try:
        if cmds.objExists(info) and cmds.attributeQuery(attr, node=info, exists=True):
            return cmds.getAttr("%s.%s" % (info, attr))
    except Exception:
        pass
    return None


def describe_rigs(rigs_list=None):
    """The rigs with the names an animator reads in the toolkit (audit of the rig picker, 2026-11-15):
    [{..rigs() fields.., "kind": "human"|"pa", "version", "skeleton", "axes", "name", "details"}].

    name: "Human rig 2.1.0" or "Power armor rig 2.1.0-pa" (kind and version from fo4RigInfo). With more than one rig the
    namespace follows when there is one ("Human rig 2.1.0, namespace Raider1"); a rig without one whose kind and
    version another rig shares gets its file ("..., from FO4_AdvancedSkeleton_Rig.ma", or "..., in this scene file" when
    it is imported). details: the precise facts for a tooltip (namespace, referenced or imported, file, version,
    skeleton, control axes)."""
    import json
    out = []
    if rigs_list is None:
        return rigs()
    for rig in rigs_list:
        ns = rig["namespace"]
        r = dict(rig)
        r["skeleton"] = str(_info_attr(ns, "skeleton") or "")
        r["kind"] = rig_kind(r)
        r["version"] = str(_info_attr(ns, "rigVersion") or "")
        axes = ""
        raw = _info_attr(ns, "controlAxes")
        if raw:
            try:
                data = json.loads(raw)
                axes = str(data.get("axesVersion") or data.get("version") or "") if isinstance(data, dict) else ""
            except ValueError:
                axes = ""
        r["axes"] = axes
        r["base"] = ("%s %s" % (KIND_LABELS[r["kind"]], r["version"])).strip()
        out.append(r)
    for r in out:
        if len(out) == 1:
            r["name"] = r["base"]
        elif r["namespace"]:
            r["name"] = "%s, namespace %s" % (r["base"], r["namespace"])
        elif any(o is not r and o["base"] == r["base"] for o in out):
            r["name"] = "%s, %s" % (r["base"], ("from " + os.path.basename(r["file"])) if r["referenced"] and r["file"] else "in this scene file")
        else:
            r["name"] = r["base"]
        lines = ["%s%s" % (KIND_LABELS[r["kind"]], (", version " + r["version"]) if r["version"] else ""),
                 "Namespace: %s" % (r["namespace"] or "none (the rig's names have no prefix)"),
                 ("Referenced from %s" % r["file"]) if r["referenced"] else "Imported into this scene file (not a reference)"]
        if r["skeleton"]:
            lines.append("Skeleton: %s" % r["skeleton"])
        if r["axes"]:
            lines.append("Control axes: rig %s" % r["axes"])
        r["details"] = "\n".join(lines)
    return out


def rig_of_selection():
    """Namespace of the rig the first selected node belongs to, or None."""
    known = set(namespaces())
    for node in cmds.ls(selection=True) or []:
        ns = scenemod.namespace_of(node)
        if ns in known:
            return ns
    return None


def reload_reference(namespace):
    """Reload the file reference a rig comes from. Returns the file, or None when the rig is not referenced."""
    for rig in rigs():
        if rig["namespace"] == namespace and rig["referenced"]:
            cmds.file(loadReference=rig["reference_node"])
            return rig["file"]
    return None


FINAL_SCENE = "FO4_Rig_Final.ma"
_UNITS = {15: "game", 24: "film", 25: "pal", 30: "ntsc", 48: "show", 50: "palf", 60: "ntscf"}


def is_final_scene(path):
    """True for a final scene: a small file that references the rig (FO4_Rig_Final.ma and copies of it)."""
    import os
    if not path or not os.path.isfile(path):
        return False
    if os.path.basename(path).lower() == FINAL_SCENE.lower():
        return True
    return os.path.getsize(path) < 2000000 and path.lower().endswith(".ma") and "_rig_final" in os.path.basename(path).lower()


def new_animation_scene(rig_file, namespace="", fps=None, start=None, end=None, scene_name=None):
    """A new animation scene. The caller has made sure unsaved work may go.

    rig_file is the final scene (FO4_Rig_Final.ma) or the rig file itself.

    From the final scene: the scene opens it, so the rig and the environment come in the way the
    rig lane set them up (rig 1.3.0: "$FO4RIG_ROOT/<file>", which resolves wherever the scene is
    saved while FO4RIG_ROOT names the rig folder; older rigs: bare file names, which resolve
    beside the rig), the rig without a namespace, the environment in ENV, 30 fps, the playback
    range, the camera. The scene is then renamed to scene_name in the same folder (default
    "FO4_Animation.ma", made unique) and not saved. A namespace other than "" puts the rig in that
    namespace instead (the reference is reloaded under it, through $FO4RIG_ROOT when that resolves).
    The textured rig's viewport settings (alpha cut prepass) are applied to the new scene.

    From the rig file: a new empty scene that references it, as before.
    fps, start and end override the scene's values when given.
    """
    import os
    if is_final_scene(rig_file):
        cmds.file(rig_file, open=True, force=True)
        folder = os.path.dirname(rig_file)
        if namespace:
            for rn in cmds.ls(type="reference") or []:
                try:
                    f = cmds.referenceQuery(rn, filename=True)
                except Exception:
                    continue
                if cmds.referenceQuery(rn, namespace=True, shortName=True) in ("", ":") and "environment" not in os.path.basename(f).lower():
                    full = portable_reference_path(rn)
                    cmds.file(f, removeReference=True)
                    cmds.file(full, reference=True, namespace=namespace, mergeNamespacesOnClash=False)
                    break
        base = scene_name or "FO4_Animation.ma"
        if not base.lower().endswith((".ma", ".mb")):
            base += ".ma"
        target = os.path.join(folder, base)
        stem, ext = os.path.splitext(target)
        k = 1
        while os.path.exists(target):
            target = "%s_%02d%s" % (stem, k, ext)
            k += 1
        cmds.file(rename=target)
    else:
        cmds.file(new=True, force=True)
        if namespace:
            cmds.file(rig_file, reference=True, namespace=namespace, mergeNamespacesOnClash=False)
        else:
            cmds.file(rig_file, reference=True, namespace=":", mergeNamespacesOnClash=True)
    if fps:
        cmds.currentUnit(time=_UNITS.get(int(fps), "%gfps" % fps))
    if start is not None and end is not None:
        cmds.playbackOptions(min=start, max=end, animationStartTime=start, animationEndTime=end)
    cmds.currentTime(cmds.playbackOptions(query=True, minTime=True), edit=True)
    apply_viewport_settings()
    return rigs()


def portable_reference_path(reference_node):
    """The path to reference a rig file again with: "$FO4RIG_ROOT/<file>" when the node uses that form and the
    variable resolves to the file now (rig 1.3.0: the scene saves portable), else the resolved full path (Maya
    resolves a bare name only against a saved scene's folder)."""
    import os
    raw = cmds.referenceQuery(reference_node, filename=True, unresolvedName=True, withoutCopyNumber=True)
    full = cmds.referenceQuery(reference_node, filename=True, withoutCopyNumber=True)
    root = os.environ.get("FO4RIG_ROOT", "")
    if "$FO4RIG_ROOT" in raw and root and os.path.isfile(os.path.join(root, os.path.basename(raw.replace("\\", "/")))):
        return raw
    return full


def apply_viewport_settings():
    """The textured rig's Viewport 2.0 settings for the open scene (fo4_rig_tools.viewport_settings, rig 1.3.0: the
    alpha cut prepass for the cut-out hair and eyelashes). Returns what the rig tools returned, or None without them."""
    import os
    import sys
    try:
        from . import importer
        tools = importer.rig_tools_module()
        fn = getattr(tools, "viewport_settings", None) if tools else None
        if fn is None:
            return None
        # It imports its sibling fo4rig_textures, which needs the tools folder on the module path.
        folder = os.path.dirname(os.path.abspath(tools.__file__))
        if folder not in sys.path:
            sys.path.append(folder)
        return fn()
    except Exception as e:
        cmds.warning("[F4 Toolkit] the rig's viewport settings could not be applied: %s" % e)
        return None


def add_rig(namespace, rig_file=None):
    """Reference the rig a second time under a namespace (for paired clips). rig_file defaults to the file the
    scene's first referenced rig comes from, as a full path (Maya resolves a bare name only against a saved
    scene's folder)."""
    if not namespace:
        raise ValueError("A second rig needs a namespace.")
    if cmds.namespace(exists=":" + namespace):
        raise ValueError("The namespace %s is already used in this scene." % namespace)
    if rig_file is None:
        for rig in rigs():
            if rig["referenced"]:
                # $FO4RIG_ROOT/<file> when that resolves (portable), else the resolved path: a bare name resolves
                # against the saved scene's folder, and a new scene from the final scene is not saved yet.
                rig_file = portable_reference_path(rig["reference_node"])
                break
    if not rig_file:
        raise RuntimeError("No referenced rig in this scene to copy. Pick the rig file.")
    cmds.file(rig_file, reference=True, namespace=namespace, mergeNamespacesOnClash=False)
    return rigs()


# --------------------------------------------------------------------------- view, environment, legs

def view_table(namespace=""):
    """fo4RigInfo.view as a dict (control, camera, mesh_modes, fov_first_person ...), or {} before rig revision 4."""
    import json
    info = _name(namespace, scenemod.RIG_INFO)
    if cmds.objExists(info) and cmds.attributeQuery("view", node=info, exists=True):
        try:
            return json.loads(cmds.getAttr(info + ".view") or "{}")
        except Exception:
            return {}
    return {}


def view_control(namespace=""):
    name = _name(namespace, view_table(namespace).get("control") or VIEW_CONTROL)
    return name if cmds.objExists(name) else None


def view_plug(namespace, attr):
    ctrl = view_control(namespace)
    return "%s.%s" % (ctrl, attr) if ctrl and cmds.attributeQuery(attr, node=ctrl, exists=True) else None


def camera_fov(namespace=""):
    """(fov setting, Camera Control translate Z, horizontal FOV the camera shows) in degrees, or None.

    The rig adds the game Camera Control bone's translate Z to View_M.fov, as the engine does."""
    plug = view_plug(namespace, "fov")
    if not plug:
        return None
    fov = float(cmds.getAttr(plug))
    tz = 0.0
    try:
        gs = scenemod.find_game_skeleton(namespace=namespace or "")
        for i, name in gs.names.items():
            if name == "Camera Control":
                tz = float(cmds.getAttr(gs.joints[i] + ".translateZ"))
    except Exception:
        pass
    return fov, tz, fov + tz


def environment_nodes():
    """Environment roots in the scene (ENV:Environment from the final scene, or any node named Environment)."""
    out = []
    for n in cmds.ls("Environment", recursive=True, type="transform", long=True) or []:
        out.append(n)
    return out


def foot_lock_plugs(namespace=""):
    """[(label, plug)] for FKIKLeg_L/R.footLock when the rig has them."""
    out = []
    for side, label in (("L", "Left foot lock"), ("R", "Right foot lock")):
        p = plug(namespace, "FKIKLeg_%s.footLock" % side)
        if p:
            out.append((label, p))
    return out


def _name(namespace, name):
    return "%s:%s" % (namespace, name) if namespace else name


def manifest_path(namespace=""):
    """The rig's interface manifest file (fo4RigInfo.manifestFile), resolved next to the rig file. None when not found."""
    import os
    info = _name(namespace, scenemod.RIG_INFO)
    has_info = cmds.objExists(info)
    stored = ""
    if has_info and cmds.attributeQuery("manifestFile", node=info, exists=True):
        stored = cmds.getAttr(info + ".manifestFile") or ""
    if stored and os.path.isabs(stored) and os.path.isfile(stored):
        return stored
    folders, names = [], [os.path.basename(stored)] if stored else []
    if has_info and cmds.referenceQuery(info, isNodeReferenced=True):
        rig_file = cmds.referenceQuery(info, filename=True, withoutCopyNumber=True)
        folders.append(os.path.dirname(rig_file))
        names.append(os.path.splitext(os.path.basename(rig_file))[0] + ".manifest.json")
    scene = cmds.file(query=True, sceneName=True) or ""
    if scene:
        folders.append(os.path.dirname(scene))
        names.append(os.path.splitext(os.path.basename(scene))[0] + ".manifest.json")
    for folder in folders:
        for name in names:
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
    return None


_manifest_cache = {}


def load_manifest(namespace=""):
    """{control: {"attributes": {attr: {"default", "type", ["enum"]}}, "rotateOrder"}} from the rig's manifest, or None."""
    import json
    import os
    path = manifest_path(namespace)
    if not path:
        return None
    stamp = (path, os.path.getmtime(path))
    if stamp not in _manifest_cache:
        with open(path, "r") as fh:
            data = json.load(fh).get("controls") or {}
        _manifest_cache.clear()
        _manifest_cache[stamp] = data
    return _manifest_cache[stamp]


def manifest_check(namespace=""):
    """Compare the scene's rig with its manifest: {"manifest", "controls", "missing_controls", "missing_attributes",
    "rotate_order"}. Lists hold bare names. Empty lists mean the scene matches."""
    data = load_manifest(namespace)
    out = {"manifest": manifest_path(namespace), "controls": len(data or {}), "missing_controls": [],
           "missing_attributes": [], "rotate_order": []}
    for ctrl, spec in sorted((data or {}).items()):
        node = _name(namespace, ctrl)
        if not cmds.objExists(node):
            out["missing_controls"].append(ctrl)
            continue
        for attr in spec.get("attributes", {}):
            if not cmds.attributeQuery(attr, node=node, exists=True):
                out["missing_attributes"].append("%s.%s" % (ctrl, attr))
        if "rotateOrder" in spec and cmds.attributeQuery("rotateOrder", node=node, exists=True):
            if int(cmds.getAttr(node + ".rotateOrder")) != int(spec["rotateOrder"]):
                out["rotate_order"].append(ctrl)
    return out


POSE_RESET_SKIP = ("space", "FKIKBlend", "meshMode", "fov", "nearClip")


def reset_pose_from_manifest(namespace="", nodes=None, skip=POSE_RESET_SKIP):
    """Reset pose: every keyable attribute the manifest lists back to its manifest default. One undo step.

    nodes limits it to those controls (names with or without namespace); None means every
    control in the manifest except the master control (rig 1.4.0 Master_M: where the character
    stands is placement, not pose; select it to reset it). Space and FK/IK switches and the view
    settings are skipped, because changing them moves a control or the view under an animator
    mid-shot: the limbs stay in the FK or IK mode they are in. reset_to_rig_defaults restores
    those too. Returns the number of channels changed, or None when the rig has no manifest.
    """
    return _reset_from_manifest(namespace, nodes, skip, keyable_only=True, chunk="FO4 reset pose",
                                keep_master=nodes is None)


def reset_to_rig_defaults(namespace="", nodes=None):
    """Reset to rig defaults: every attribute the manifest lists, keyable or a channel box setting, back to its
    manifest default, the FK/IK blends (rig 1.4.0: arms and legs IK, spine FK), the space switches, the view
    and mesh settings and the master control included: the rig as the rig file opens. One undo step. nodes
    limits it to those controls. Returns the number of channels changed, or None when the rig has no manifest."""
    del LAST_BONE_LENGTHS[:]
    del LAST_ZERO_POSE[:]
    cmds.undoInfo(openChunk=True, chunkName="FO4 reset to rig defaults")
    try:
        changed = _reset_from_manifest(namespace, nodes, (), keyable_only=False, chunk="FO4 reset to rig defaults",
                                       keep_master=False)
        # The rig as the rig file opens has no bone length offsets (bone_offsets): a full reset, not one limited to
        # some controls, puts them back to zero too. They are on game joints, which the manifest does not list.
        if changed is not None and nodes is None:
            try:
                from . import bone_offsets
                LAST_BONE_LENGTHS.extend(bone_offsets.reset(namespace))
                changed += 3 * len(LAST_BONE_LENGTHS)
            except Exception:
                pass
            # Nor has it a pose in a zero pose group (zero_pose): those go back to zero too, so a control at zero is at
            # the rig's own rest again. A group with keys gets its value back from its curve on the next frame change,
            # like any keyed channel; it is named with the other animated channels.
            try:
                from . import zero_pose
                groups, animated = zero_pose.reset(namespace)
                LAST_ZERO_POSE.extend(groups)
                changed += len(groups)
                LAST_ANIMATED.extend((g + ".rotate", 0.0, 0.0) for g in animated)
            except Exception:
                pass
        return changed
    finally:
        cmds.undoInfo(closeChunk=True)


# Bones whose bone length offset the last reset_to_rig_defaults put back to zero.
LAST_BONE_LENGTHS = []
# Zero pose groups (zero_pose) the last reset_to_rig_defaults put back to zero.
LAST_ZERO_POSE = []


# Channels the last reset could not put back (locked, connected or otherwise not settable) although they were off their
# default: [(plug, value, default)]. The reset never unlocks anything; it names them instead of skipping them silently
# (audit A11, item 7).
LAST_SKIPPED = []
# Channels the last reset set although an animation curve drives them: the curve puts its value back on the next frame
# change, so the reset holds only until then (key the channel to keep it). Named too (audit A12, N8).
LAST_ANIMATED = []


def _curve_driven(plug):
    try:
        return bool(cmds.listConnections(plug, source=True, destination=False, type="animCurve"))
    except Exception:
        return False


def reset_pose(namespace=""):
    """Reset pose on the whole character: from the manifest (reset_pose_from_manifest), or, on a rig without one, every
    keyable channel of the controls except the master control's: the master is placement, not pose, on either route
    (audit A11, item 7: the fallback reset Master_M too). Returns the number of channels changed."""
    n = reset_pose_from_manifest(namespace)
    if n is not None:
        return n
    master = master_control(namespace)
    master = (cmds.ls(master, long=True) or [master])[0] if master else None
    nodes = [c for c in all_controls(namespace) if not master or (cmds.ls(c, long=True) or [c])[0] != master]
    return reset_controls(nodes)


def skipped_message():
    """Lines naming the channels the last reset left alone because they are locked or connected, and those it set although
    an animation curve drives them, or "". Both reset routes (manifest and fallback) fill them."""
    def names(lst):
        out = ", ".join(p.rsplit("|", 1)[-1] for p, _v, _d in lst[:8])
        return out + (" and %d more" % (len(lst) - 8) if len(lst) > 8 else "")
    parts = []
    if LAST_SKIPPED:
        parts.append("%d channel(s) are off their default but locked or connected, so they were left as they are: %s."
                     % (len(LAST_SKIPPED), names(LAST_SKIPPED)))
    if LAST_ANIMATED:
        parts.append("%d channel(s) are driven by animation curves: they were set to the default, and the curve brings its value "
                     "back on the next frame change (key them to keep the reset): %s." % (len(LAST_ANIMATED), names(LAST_ANIMATED)))
    return " ".join(parts)


def _reset_from_manifest(namespace, nodes, skip, keyable_only, chunk, keep_master):
    del LAST_SKIPPED[:]
    del LAST_ANIMATED[:]
    data = load_manifest(namespace)
    if data is None:
        return None
    wanted = None if nodes is None else set(n.split("|")[-1].rsplit(":", 1)[-1] for n in nodes)
    master = master_control(namespace) if keep_master else None
    master = master.split("|")[-1].rsplit(":", 1)[-1] if master else None
    changed = 0
    cmds.undoInfo(openChunk=True, chunkName=chunk)
    try:
        for ctrl, spec in data.items():
            if wanted is not None and ctrl not in wanted:
                continue
            if ctrl == master:
                continue
            node = _name(namespace, ctrl)
            if not cmds.objExists(node):
                continue
            for attr, a in spec.get("attributes", {}).items():
                # Rig 1.2.0 lists channel box settings too (View_M.pipboy, Main.weaponRest), marked keyable false.
                # A pose reset leaves those settings alone; a reset to rig defaults restores them.
                if attr in skip or attr == "visibility" or a.get("default") is None:
                    continue
                if keyable_only and a.get("keyable") is False:
                    continue
                p = "%s.%s" % (node, attr)
                try:
                    value = float(cmds.getAttr(p))
                    if abs(value - float(a["default"])) <= 1e-12:
                        continue
                    if not cmds.getAttr(p, settable=True):
                        LAST_SKIPPED.append((p, value, a["default"]))
                        continue
                    cmds.setAttr(p, a["default"])
                    if _curve_driven(p):
                        LAST_ANIMATED.append((p, value, a["default"]))
                    changed += 1
                except Exception:
                    continue
    finally:
        cmds.undoInfo(closeChunk=True)
    return changed


# --------------------------------------------------------------------------- master control (rig 1.4.0)

def master_control(namespace=""):
    """The rig's master control (rig 1.4.0: Master_M, above Main; it moves everything, the game Root
    included), from fo4RigInfo.master, else a node named Master_M. None on older rigs."""
    import json
    info = _name(namespace, scenemod.RIG_INFO)
    name = None
    if cmds.objExists(info) and cmds.attributeQuery("master", node=info, exists=True):
        try:
            name = (json.loads(cmds.getAttr(info + ".master") or "{}") or {}).get("control")
        except Exception:
            name = None
    node = _name(namespace, name or "Master_M")
    return node if cmds.objExists(node) else None


def master_placement(namespace="", time=None):
    """Where the master control puts the character: the world transform P (an om.MMatrix) with
    world = rest world * P for every node under it, at `time` (default the current time). The
    identity when the master is at rest or the rig has none. Game space (fo4_game_space) does not
    follow it, so tools that build or measure in game space place their result with P."""
    import maya.api.OpenMaya as om
    node = master_control(namespace)
    if node is None:
        return om.MMatrix()
    kw = {} if time is None else {"time": time}
    w = om.MMatrix(cmds.getAttr(node + ".worldMatrix[0]", **kw))
    parent = cmds.listRelatives(node, parent=True, fullPath=True)
    pw = om.MMatrix(cmds.getAttr(parent[0] + ".worldMatrix[0]", **kw)) if parent else om.MMatrix()
    opm = om.MMatrix(cmds.getAttr(node + ".offsetParentMatrix", **kw))
    return (rest_local_matrix(node) * opm * pw).inverse() * w


def rest_local_matrix(node):
    """The node's local matrix with its translate and rotate channels at 0 and scale at 1, everything else (rotate axis,
    pivots, shear) as it is: what the node's frame is at rest, whatever axis convention the rig builds its controls with."""
    import maya.api.OpenMaya as om
    sel = om.MSelectionList()
    sel.add(node)
    tm = om.MFnTransform(sel.getDagPath(0)).transformation()
    tm.setTranslation(om.MVector(0.0, 0.0, 0.0), om.MSpace.kTransform)
    tm.setRotation(om.MEulerRotation(0.0, 0.0, 0.0, tm.rotationOrder()))
    tm.setScale([1.0, 1.0, 1.0], om.MSpace.kTransform)
    return tm.asMatrix()


SCALE_TOL = 1e-4


def world_scale(node):
    """(sx, sy, sz, determinant sign) of a node's world matrix, offset parent matrix included."""
    import maya.api.OpenMaya as om
    m = om.MMatrix(cmds.getAttr(node + ".worldMatrix[0]"))
    s = om.MTransformationMatrix(m).scale(om.MSpace.kWorld)
    det = m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8]) + m[2] * (m[4] * m[9] - m[5] * m[8])
    return s[0], s[1], s[2], (1.0 if det >= 0 else -1.0)


def _scaled(s):
    return max(abs(v - 1.0) for v in s[:3]) > SCALE_TOL or s[3] < 0


def master_problem(namespace=""):
    """A message when a scale reaches the character, which no clip can hold (the import and mocap would put the
    character wrong, the export would lose root motion and write tracks off by the scale), else None.

    Checked: the local scale of the master control (Master_M) and the sub control (Main) (audit A11, item 7), and the
    world scale (offset parent matrices included, negative and non-uniform scale too) of every node above Master_M,
    Main and the game Root, and of fo4_game_space (audit A12, N2: a rig group scaled 2 above Master_M exported tracks 132
    units off with no message). The message names the highest scaled node."""
    for node in (master_control(namespace), main_node(namespace)):
        if not node:
            continue
        s = cmds.getAttr(node + ".scale")[0]
        if max(abs(v - 1.0) for v in s) > SCALE_TOL:
            return ("The rig's %s has a scale of %.4f, %.4f, %.4f. A clip cannot hold a scaled character: set its scale back to 1 "
                    "(nothing was changed)." % (node.split("|")[-1], s[0], s[1], s[2]))
    starts = [master_control(namespace), main_node(namespace)]
    try:
        gs = scenemod.find_game_skeleton(namespace=namespace or "")
        starts += [gs.joints.get(0), gs.game_space]
    except Exception:
        try:
            starts.append(scenemod.find_game_space(namespace or ""))
        except Exception:
            pass
    chains = []
    for node in starts:
        if not node or not cmds.objExists(node):
            continue
        chain, cur = [], (cmds.ls(node, long=True) or [node])[0]
        if cur.split("|")[-1].rsplit(":", 1)[-1] == "fo4_game_space" or cur.endswith("fo4_game_space"):
            chain.append(cur)
        parent = cmds.listRelatives(cur, parent=True, fullPath=True)
        while parent:
            chain.append(parent[0])
            parent = cmds.listRelatives(parent[0], parent=True, fullPath=True)
        chains.append(list(reversed(chain)))       # top first
    for chain in chains:
        for node in chain:
            s = world_scale(node)
            if _scaled(s):
                return ("%s above the character has a world scale of %.4f, %.4f, %.4f%s. A clip cannot hold a scaled character: "
                        "set the scale of %s (and of every group above the rig) back to 1 (nothing was changed)."
                        % (node.split("|")[-1], s[0], s[1], s[2], " (mirrored)" if s[3] < 0 else "", node.split("|")[-1]))
    return None


def master_animated(namespace=""):
    """The master control's channels that have animation curves (a placement that changes during the clip), or []."""
    node = master_control(namespace)
    if not node:
        return []
    out = []
    for a in ("tx", "ty", "tz", "rx", "ry", "rz"):
        if cmds.listConnections("%s.%s" % (node, a), source=True, destination=False, type="animCurve"):
            out.append("%s.%s" % (node.split("|")[-1], a))
    return out


def is_identity(m, tol=1e-9):
    return all(abs(m[i] - (1.0 if i % 5 == 0 else 0.0)) <= tol for i in range(16))


class master_at_rest(object):
    """Context manager: the master control's channels at their rest values (translate and rotate 0,
    scale 1) for the duration, with any animation curve or other input disconnected, then the values
    and connections put back exactly. For tools that work at the origin in world space (the MoCap
    Matcher bake, AS's Go to Build Pose, which zeroes Master_M); the result, keyed on controls under
    the master, then moves with it to where the character was placed. No-op without a master."""

    CHANNELS = ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ", "scaleX", "scaleY", "scaleZ")

    def __init__(self, namespace=""):
        self.node = master_control(namespace)
        self.saved = []

    def __enter__(self):
        if self.node is None:
            return self
        for a in self.CHANNELS:
            plug = "%s.%s" % (self.node, a)
            if not cmds.attributeQuery(a, node=self.node, exists=True):
                continue
            if cmds.getAttr(plug, lock=True):
                continue          # a locked channel (the rig locks the master's scale) is not placement anyone set
            src = cmds.listConnections(plug, source=True, destination=False, plugs=True, skipConversionNodes=False) or []
            self.saved.append((plug, src[0] if src else None, cmds.getAttr(plug), False))
        for plug, src, _v, locked in self.saved:
            if src:
                cmds.disconnectAttr(src, plug)
            cmds.setAttr(plug, 1.0 if plug.rsplit(".", 1)[1].startswith("scale") else 0.0)
        return self

    def __exit__(self, *exc):
        for plug, src, value, locked in self.saved:
            try:
                if src:
                    if not cmds.isConnected(src, plug):
                        cmds.connectAttr(src, plug, force=True)
                else:
                    cmds.setAttr(plug, value)
                if locked:
                    cmds.setAttr(plug, lock=True)
            except Exception as e:
                cmds.warning("[FO4] %s could not be put back to %s: %s" % (plug, src or value, e))
        return False

    def moved(self):
        """True when the master was away from rest on entry."""
        return any(src is not None or abs(v - (1.0 if p.rsplit(".", 1)[1].startswith("scale") else 0.0)) > 1e-9
                   for p, src, v, _l in self.saved)


# --------------------------------------------------------------------------- outfit, hair colour, AnimObject controls (rig 1.4.0)

def outfit_plug(namespace=""):
    """View_M.outfit (rig 1.4.0), from fo4RigInfo.meshVisibility, or None."""
    return mesh_plug(namespace, "outfit")


def hair_color_plug(namespace=""):
    """View_M.hairColor (rig 1.4.0), from fo4RigInfo.meshVisibility, or None."""
    return mesh_plug(namespace, "hairColor")


def anim_object_controls_plug(namespace=""):
    """View_M.animObjectControls (rig 1.4.0, power armor 1.3.0-pa): Hidden or Shown curves of the AnimObject
    controls, from fo4RigInfo.view, or None."""
    rec = view_table(namespace).get("anim_object_controls") or {}
    name = rec.get("attr") if isinstance(rec, dict) else None
    if not name:
        p = view_plug(namespace, "animObjectControls")
        return p
    return plug(namespace, name)


def show_anim_object_controls(namespace=""):
    """Set the AnimObject control curves to Shown. Returns the plug when it changed (it was Hidden), else None."""
    p = anim_object_controls_plug(namespace)
    if not p or int(cmds.getAttr(p)) == 1 or not cmds.getAttr(p, settable=True):
        return None
    cmds.setAttr(p, 1)
    return p


def cam_target_plug(namespace=""):
    """View_M.camTargetControl (rig 2.2.0): Hidden or Shown curve of the Cam Target control, from fo4RigInfo.view
    ("cam_target_control") when the rig names it there, else View_M.camTargetControl, or None on rigs without it."""
    rec = view_table(namespace).get("cam_target_control") or {}
    name = rec.get("attr") if isinstance(rec, dict) else None
    if not name:
        return view_plug(namespace, "camTargetControl")
    return plug(namespace, name)


def show_cam_target_control(namespace=""):
    """Set the Cam Target control to its "Shown" entry (by name, else 1). Returns the plug when it changed, else None."""
    p = cam_target_plug(namespace)
    if not p or not cmds.getAttr(p, settable=True):
        return None
    names = enum_names(p)
    want = names.index("Shown") if "Shown" in names else 1
    if int(cmds.getAttr(p)) == want:
        return None
    cmds.setAttr(p, want)
    return p


def set_enum_by_name(plug_name, name):
    """Set an enum plug to the entry called `name` (names read from the attribute). Returns the name."""
    names = enum_names(plug_name)
    if name not in names:
        raise ValueError("%r is not one of %s" % (name, ", ".join(names)))
    cmds.setAttr(plug_name, names.index(name))
    return name


def main_node(namespace=""):
    node = _name(namespace, MAIN)
    return node if cmds.objExists(node) else None


def plug(namespace, name):
    """'Main.bodyMesh' style name -> the plug in this namespace, or None when it does not exist."""
    full = _name(namespace, name)
    return full if "." in full and cmds.objExists(full) else None


def mesh_visibility(namespace=""):
    """The rig's mesh switches (fo4RigInfo.meshVisibility, rig 1.2.0): {"control", "meshMode", "meshModeNames",
    "bodyMesh", "bodyMeshNames", "pipboy", "pipboyNames", ...} with plugs without namespace. An older rig gives
    {"bodyMesh": "Main.bodyMesh"} and no Pip-Boy switch."""
    import json
    info = _name(namespace, scenemod.RIG_INFO)
    if cmds.objExists(info) and cmds.attributeQuery("meshVisibility", node=info, exists=True):
        try:
            data = json.loads(cmds.getAttr(info + ".meshVisibility") or "{}")
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"bodyMesh": "Main." + BODY_MESH_ATTR}


def mesh_plug(namespace, key):
    """The plug of one mesh switch ("bodyMesh", "pipboy", "meshMode") in this namespace, or None."""
    name = mesh_visibility(namespace).get(key)
    if not name and key == "bodyMesh":
        name = "Main." + BODY_MESH_ATTR
    return plug(namespace, name) if name else None


def visibility_attrs(namespace=""):
    """Visibility switches on Main: [(attribute, plug)] for every user attribute that ends in Vis."""
    main = main_node(namespace)
    if not main:
        return []
    return [(a, "%s.%s" % (main, a)) for a in cmds.listAttr(main, userDefined=True) or []
            if a.endswith("Vis") and cmds.getAttr("%s.%s" % (main, a), settable=True)]


def enum_names(plug_name):
    node, attr = plug_name.rsplit(".", 1)
    if not cmds.attributeQuery(attr, node=node, enum=True):
        return []
    return (cmds.attributeQuery(attr, node=node, listEnum=True) or [""])[0].split(":")


def autotwist_plugs(namespace=""):
    """The automatic twist switches, from the control map: [(label, plug)]."""
    out = []
    seen = set()
    mapping = importer.augment_mapping_from_scene(importer.load_mapping(), namespace)
    for e in mapping.get("twist", []):
        attr = e.get("autotwist_attr")
        if not attr or attr in seen:
            continue
        seen.add(attr)
        p = plug(namespace, attr)
        if p:
            out.append((attr, p))
    return out


def all_controls(namespace=""):
    """Every control of the rig: the members of AdvancedSkeleton's ControlSet."""
    name = _name(namespace, CONTROL_SET)
    if not cmds.objExists(name) or cmds.nodeType(name) != "objectSet":
        return []
    return cmds.ls(cmds.sets(name, query=True) or [], long=True, type="transform") or []


def export_joints(namespace=None):
    try:
        gs = scenemod.find_game_skeleton(namespace=namespace)
    except RuntimeError:
        return []
    return [gs.joints[i] for i in sorted(gs.joints)]


def reset_controls(nodes):
    """Put every keyable, settable channel of the nodes back to its default value. One undo step.

    Space switches and FK/IK switches are left alone: resetting them would move the control. A locked or connected
    channel off its default is left alone and named (LAST_SKIPPED), a channel driven by an animation curve is set and
    named (LAST_ANIMATED), as on the manifest route (audit A12, N8: this route named nothing).
    Returns the number of channels changed.
    """
    changed = 0
    del LAST_SKIPPED[:]
    del LAST_ANIMATED[:]
    cmds.undoInfo(openChunk=True, chunkName="FO4 reset controls")
    try:
        for node in nodes:
            for attr in cmds.listAttr(node, keyable=True, scalar=True) or []:
                if attr in ("space", "FKIKBlend"):
                    continue
                p = "%s.%s" % (node, attr)
                try:
                    default = (cmds.attributeQuery(attr.split(".")[-1], node=node, listDefault=True) or [None])[0]
                    if default is None:
                        continue
                    value = cmds.getAttr(p)
                    if abs(value - default) <= 1e-12:
                        continue
                    if not cmds.getAttr(p, settable=True):
                        LAST_SKIPPED.append((p, value, default))
                        continue
                    if abs(value - default) > 1e-12:
                        cmds.setAttr(p, default)
                        if _curve_driven(p):
                            LAST_ANIMATED.append((p, value, default))
                        changed += 1
                except Exception:
                    continue
    finally:
        cmds.undoInfo(closeChunk=True)
    return changed


VIEW_CONTROL = "View_M"
MESH_MODE_ATTR = "meshMode"
FIRST_PERSON_CAMERA = "FirstPersonCam"
THIRD_PERSON_CAMERA = "ThirdPersonCam"


def camera(namespace, first_person=True):
    """The rig's first or third person camera transform, or None when the rig has none (before revision 4).
    The names come from fo4RigInfo.view when the rig has it."""
    v = view_table(namespace)
    name = _name(namespace, (v.get("camera") or FIRST_PERSON_CAMERA) if first_person else (v.get("third_person_camera") or THIRD_PERSON_CAMERA))
    found = cmds.ls(name, long=True) or []
    return found[0] if len(found) == 1 else None


def look_through(camera_node=None):
    """Point the active model panel at a camera. None goes back to the perspective camera. Returns the panel or None."""
    panel = cmds.getPanel(withFocus=True)
    if not panel or cmds.getPanel(typeOf=panel) != "modelPanel":
        panels = cmds.getPanel(type="modelPanel") or []
        visible = [p for p in panels if p in (cmds.getPanel(visiblePanels=True) or [])]
        panel = (visible or panels or [None])[0]
    if not panel:
        return None
    cmds.lookThru(panel, camera_node or "persp")
    return panel


def cycle_enum(plug_name):
    """Step an enum plug to its next value. Returns the new label."""
    names = enum_names(plug_name)
    value = (int(cmds.getAttr(plug_name)) + 1) % max(len(names), 1)
    cmds.setAttr(plug_name, value)
    return names[value] if names else str(value)
