"""Bring an FBX mocap clip into the scene the way the AdvancedSkeleton MoCap Matcher needs it. Maya only.

    info = fbxsource.import_fbx(path)                # namespace MOCAP, group MOCAP:AnimImport
    info["joints"], info["first"], info["last"], info["fps"], info["preset"]

The import never touches the rig: everything lands in its own namespace under one group, the
scene keeps its frame rate (Maya's FBX importer converts key times, a 24 fps clip gets keys
every 1.25 frames at 30 fps), and the source's own rotation curves can be switched to
quaternion interpolation so the bake samples between keys without Euler wrap.

Units and axes: Maya's FBX importer converts the file to the scene's up axis and to
centimetres. The FO4 scenes are Y up and in game units with 1 Maya unit = 1 game unit, and the
importer still writes the source in its own centimetres. calibrate.scale_for_rig() works out
the scale from leg lengths, so the unit question never reaches the animator.
"""
import os

import maya.api.OpenMaya as om
import maya.cmds as cmds
import maya.mel as mel

from . import presets as presetmod

DEFAULT_NS = "MOCAP"
GROUP = "AnimImport"
FBX_PLUGIN = "fbxmaya"


def ensure_fbx_plugin():
    """Load Autodesk's FBX plug-in (shipped with Maya) when it is not loaded yet."""
    if not cmds.pluginInfo(FBX_PLUGIN, q=True, loaded=True):
        cmds.loadPlugin(FBX_PLUGIN, quiet=True)


def scene_fps():
    try:
        return float(mel.eval("currentTimeUnitToFPS"))
    except Exception:
        return 30.0


def free_namespace(base=DEFAULT_NS):
    ns = base
    i = 1
    while cmds.namespace(exists=":" + ns):
        i += 1
        ns = "%s%d" % (base, i)
    return ns


def import_fbx(path, namespace=None, quaternion_curves=True, log=None):
    """Import an FBX clip into its own namespace and group. Returns an info dict.

    Raises RuntimeError when the file brings no joints with keys (a camera-only file, for one).
    """
    log = log or (lambda m: None)
    ensure_fbx_plugin()
    if not os.path.isfile(path):
        raise RuntimeError("no such file: %s" % path)
    ns = namespace or free_namespace()
    if not cmds.namespace(exists=":" + ns):
        cmds.namespace(add=ns)
    before = set(cmds.ls(assemblies=True, long=True))
    fps_before = scene_fps()
    unit_before = cmds.currentUnit(q=True, time=True)
    prev_ns = cmds.namespaceInfo(currentNamespace=True, absoluteName=True)
    try:
        cmds.namespace(set=":" + ns)
        mel.eval("FBXResetImport")
        mel.eval("FBXImportMode -v add")
        mel.eval("FBXImportFillTimeline -v false")
        mel.eval("FBXImportSetMayaFrameRate -v false")
        mel.eval('FBXImport -f "%s"' % path.replace("\\", "/"))
    finally:
        cmds.namespace(set=prev_ns)
    if cmds.currentUnit(q=True, time=True) != unit_before:
        cmds.currentUnit(time=unit_before)
    new_top = [n for n in cmds.ls(assemblies=True, long=True) if n not in before]
    group = cmds.createNode("transform", name="%s:%s" % (ns, GROUP), skipSelect=True)
    group = cmds.ls(group, long=True)[0]
    for n in new_top:
        try:
            cmds.parent(n, group)
        except Exception as exc:
            log("could not group %s: %s" % (n, exc))
    group = cmds.ls(group, long=True)[0]
    # A skinned mesh under the scaled and placed group would be transformed twice (by the group and
    # by its joints), so skinned meshes do not inherit the group's transform.
    for shape in cmds.listRelatives(group, allDescendents=True, fullPath=True, type="mesh") or []:
        if cmds.ls(cmds.listHistory(shape) or [], type="skinCluster"):
            xf = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
            try:
                cmds.setAttr(xf + ".inheritsTransform", 0)
            except Exception:
                pass
    joints = cmds.ls(cmds.listRelatives(group, allDescendents=True, fullPath=True, type="joint") or [], long=True)
    curves = set()
    for j in joints:
        for c in cmds.listConnections(j, s=True, d=False, type="animCurve") or []:
            curves.add(c)
    times = sorted(set(t for c in curves for t in (cmds.keyframe(c, q=True, tc=True) or [])))
    info = {"path": path, "name": os.path.splitext(os.path.basename(path))[0], "namespace": ns, "group": group,
            "joints": joints, "short": {j.split("|")[-1].split(":")[-1]: j for j in joints},
            "curves": sorted(curves), "meshes": len(cmds.listRelatives(group, allDescendents=True, type="mesh") or []),
            "cameras": len(cmds.listRelatives(group, allDescendents=True, type="camera") or []),
            "scene_fps": fps_before, "units": cmds.currentUnit(q=True, linear=True), "up": cmds.upAxis(q=True, axis=True)}
    if not joints:
        raise RuntimeError("%s brings no joints (meshes %d, cameras %d): nothing to retarget"
                           % (info["name"], info["meshes"], info["cameras"]))
    if len(times) < 2:
        raise RuntimeError("%s has no animation on its joints" % info["name"])
    info["first"], info["last"] = times[0], times[-1]
    steps = sorted(b - a for a, b in zip(times[:-1], times[1:]) if b - a > 1e-4)
    step = steps[len(steps) // 2] if steps else 1.0
    info["key_step"] = step
    info["fps"] = round(fps_before / step, 3)
    info["frames"] = int(round((info["last"] - info["first"]) / step)) + 1
    info["resampled"] = abs(step - 1.0) > 1e-3
    if quaternion_curves:
        info["quaternion_curves"] = _quaternion_interp(joints)
    name, score, missing = presetmod.detect(info["short"].keys())
    info["preset"], info["preset_score"], info["preset_missing"] = name, score, missing
    log("imported %s: %d joints, frames %g..%g, file rate %.3g fps (scene %.3g), skeleton %s (%.0f%% of mapped joints)"
        % (info["name"], len(joints), info["first"], info["last"], info["fps"], fps_before, name, 100 * score))
    return info


def _quaternion_interp(joints):
    """Switch the joints' rotation curves to quaternion slerp interpolation. Returns the count."""
    n = 0
    for j in joints:
        try:
            cmds.rotationInterpolation(j + ".rotateX", j + ".rotateY", j + ".rotateZ", convert="quaternionSlerp")
            n += 1
        except Exception:
            pass
    return n


def world_matrix(node, time=None):
    """World matrix of a node, at a time when given (DG context evaluation, nothing moves)."""
    sel = om.MSelectionList()
    sel.add(node)
    dep = sel.getDependNode(0)
    fn = om.MFnDependencyNode(dep)
    plug = fn.findPlug("worldMatrix", False).elementByLogicalIndex(0)
    if time is None:
        obj = plug.asMObject()
    else:
        ctx = om.MDGContext(om.MTime(time, om.MTime.uiUnit()))
        obj = plug.asMObject(ctx)
    return om.MFnMatrixData(obj).matrix()


def delete_source(info):
    """Remove the imported group and namespace."""
    if cmds.objExists(info["group"]):
        cmds.delete(info["group"])
    ns = info["namespace"]
    if cmds.namespace(exists=":" + ns):
        try:
            cmds.namespace(removeNamespace=":" + ns, deleteNamespaceContent=True)
        except Exception:
            pass


def keep_source_for_comparison(info, layer="mocapSourceLayer"):
    """Put the source group in a display layer (reference display) so it stays for comparison."""
    lyr = layer if cmds.objExists(layer) else cmds.createDisplayLayer(name=layer, empty=True)
    cmds.editDisplayLayerMembers(lyr, info["group"], noRecurse=True)
    cmds.setAttr(lyr + ".displayType", 2)
    return lyr


def info_from_scene(namespace=DEFAULT_NS):
    """Rebuild the info dict of a source already in the scene (for example after reopening a saved
    scene): joints under <namespace>:AnimImport, key range, detected preset."""
    group = cmds.ls("%s:%s" % (namespace, GROUP), long=True)
    if not group:
        raise RuntimeError("no %s:%s in the scene" % (namespace, GROUP))
    group = group[0]
    joints = cmds.ls(cmds.listRelatives(group, allDescendents=True, fullPath=True, type="joint") or [], long=True)
    times = set()
    for j in joints:
        for c in cmds.listConnections(j, s=True, d=False, type="animCurve") or []:
            times.update(t for t in (cmds.keyframe(c, q=True, tc=True) or []) if t > -0.5)
    times = sorted(times)
    steps = sorted(b - a for a, b in zip(times[:-1], times[1:]) if b - a > 1e-4)
    step = steps[len(steps) // 2] if steps else 1.0
    info = {"name": namespace, "namespace": namespace, "group": group, "joints": joints,
            "short": {j.split("|")[-1].split(":")[-1]: j for j in joints}, "first": times[0], "last": times[-1],
            "key_step": step, "scene_fps": scene_fps(), "fps": round(scene_fps() / step, 3)}
    name, score, missing = presetmod.detect(info["short"].keys())
    info["preset"], info["preset_score"], info["preset_missing"] = name, score, missing
    return info
