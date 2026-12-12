"""Batch import: a folder of .hkx clips laid end to end on one timeline, each made an exporter clip.

    from maya_fo4 import batch_import
    batch_import.import_folder(r"D:\\anims\\reloads", target="rig", gap=10, options={"preset": "exact"})

Each clip starts `gap` frames after the previous one ends. The import runs in append mode:
keys outside the clip's own range are kept, so earlier clips stay. Every clip becomes an
entry of the Hax Game Exporter's clip list (scene script node haxGameExporterData,
attribute clipData, JSON), named after the file, with its range and the scene rate.
The exporter reads that node when it opens, so close and reopen its window (or reload
the scene) after a batch import: an open exporter window keeps its own copy of the list
and writes it back on its next save.
"""
import glob
import json
import os

import maya.cmds as cmds

from . import importer

EXPORTER_DATA_NODE = "haxGameExporterData"


def exporter_clip_list():
    """The exporter's clip list from the scene node, or []."""
    if not cmds.objExists(EXPORTER_DATA_NODE) or not cmds.attributeQuery("clipData", node=EXPORTER_DATA_NODE, exists=True):
        return []
    try:
        data = json.loads(cmds.getAttr(EXPORTER_DATA_NODE + ".clipData") or "[]")
        return data if isinstance(data, list) else []
    except Exception:
        return []


def write_exporter_clips(clips, replace=False):
    """Add clips ({"name", "start", "end", "fps"}) to the exporter's clip list in the scene node.

    The node and its attributes are created the way HaxGameExporter.get_or_create_data_node
    creates them (script node, string clipData and exportSettings, short dataVersion, string
    currentPreset). A clip with the name of an existing entry replaces that entry. replace=True
    drops every existing entry first. The node is locked again afterwards, as the exporter
    leaves it. Returns the full list written.
    """
    node = EXPORTER_DATA_NODE
    if not cmds.objExists(node):
        node = cmds.createNode("script", name=EXPORTER_DATA_NODE, skipSelect=True)
    cmds.lockNode(node, lock=False)
    for attr, kind in (("clipData", "string"), ("exportSettings", "string"), ("currentPreset", "string")):
        if not cmds.attributeQuery(attr, node=node, exists=True):
            cmds.addAttr(node, longName=attr, dataType=kind)
    if not cmds.attributeQuery("dataVersion", node=node, exists=True):
        cmds.addAttr(node, longName="dataVersion", attributeType="short")
    existing = [] if replace else exporter_clip_list()
    names = [c["name"] for c in clips]
    out = [c for c in existing if c.get("name") not in names]
    for c in clips:
        out.append({"name": c["name"], "start": int(round(c["start"])), "end": int(round(c["end"])), "fps": int(round(c.get("fps", 30))),
                    "enabled": bool(c.get("enabled", True)), "exportMesh": bool(c.get("exportMesh", False))})
    cmds.setAttr(node + ".clipData", json.dumps(out), type="string")
    if not cmds.getAttr(node + ".exportSettings"):
        cmds.setAttr(node + ".exportSettings", "{}", type="string")
    cmds.setAttr(node + ".dataVersion", 1)
    cmds.lockNode(node, lock=True)
    return out


def list_clips(folder, recursive=False):
    pattern = os.path.join(folder, "**", "*.hkx") if recursive else os.path.join(folder, "*.hkx")
    return sorted(glob.glob(pattern, recursive=recursive), key=lambda p: p.lower())


def import_folder(folder_or_paths, target="rig", start=0, gap=10, options=None, write_clips=True, recursive=False, log=None, progress=None):
    """The batch, marked busy for its whole length (an installer started meanwhile waits; maya_fo4.session). See
    _import_folder."""
    from . import session
    with session.busy("import"):
        return _import_folder(folder_or_paths, target, start, gap, options, write_clips, recursive, log, progress)


def _import_folder(folder_or_paths, target="rig", start=0, gap=10, options=None, write_clips=True, recursive=False, log=None, progress=None):
    """Import every .hkx of a folder (or a list of paths) end to end. One undo step for the whole batch.

    target   "rig" (import_to_rig) or "skeleton" (import_to_skeleton)
    start    scene frame of the first clip; gap: empty frames between two clips
    options  importer options for every clip (start_frame is set here). The frame rate options are
             honoured as for a single import, on one shared timeline: "set" sets the scene to the
             first clip's rate when it is a common rate and keys every later clip whose rate differs
             at its own times (the scene rate never changes mid batch); "keep_timing" keys every
             clip at its own times; "resample" resamples every clip to target_fps or the scene rate
    Exporter clip names are unique: a second file with the same name gets _2, _3 and so on, and an
    existing exporter clip of that name with another range is kept (the new one gets a suffix).
    progress callable(done, total, name) -> False to stop after the current clip

    Returns {"clips": [{"name", "path", "start", "end", "fps", "report" or "error"}], "exporter_clips": [...]}.
    A clip that fails is reported and skipped; the others are imported.
    """
    log = log or (lambda m: None)
    paths = list_clips(folder_or_paths, recursive) if isinstance(folder_or_paths, str) else list(folder_or_paths)
    if not paths:
        raise RuntimeError("No .hkx files in %s" % folder_or_paths)
    opts = dict(options or {})
    mode = opts.get("fps_mode", "set")
    opts["set_playback_range"] = False
    opts["replace_bookmarks"] = False
    if target == "skeleton":
        opts["translation"] = "always"
        opts["scale"] = "always"
        opts["missing_tracks"] = "leave"
    # The twist wrap fix decides each crossing against the clip it belongs to while that clip's source skeleton
    # exists (importer._twist_wrap_against_source); the decisions of earlier clips are carried in this state so each
    # import keeps them (audit 21, D1: one blind fix over the whole batch unwound the clips' own twist flips).
    wrap_state = {"prior": {}, "range_start": float(start)}
    if opts.get("fix_twist_wrap", True) and target == "rig":
        opts["_twist_wrap_batch"] = wrap_state
    out = {"clips": [], "exporter_clips": []}
    frame = float(start)
    fps = importer._scene_fps()
    cmds.undoInfo(openChunk=True, chunkName="FO4 batch import")
    try:
        for k, path in enumerate(paths):
            name = os.path.splitext(os.path.basename(path))[0]
            entry = {"name": name, "path": path, "start": frame}
            importer._APPEND["range"] = (frame, 1e9)
            try:
                o = dict(opts, start_frame=frame)
                if mode == "set":
                    # The first clip may set a common scene rate; later clips never change it.
                    o["fps_mode"] = "set" if k == 0 else "keep_timing"
                if target == "rig":
                    rep = importer.import_to_rig(path, None, o, log=log)
                else:
                    rep = importer.import_to_skeleton(path, o, log=log)
                entry.update({"end": rep["end_frame"], "fps": fps, "report": rep})
                frame = float(rep["end_frame"]) + gap + 1
                log("Batch: %s on frames %g to %g" % (name, entry["start"], entry["end"]))
            except Exception as e:
                entry["error"] = str(e)
                log("Batch: %s failed: %s" % (name, e))
            finally:
                importer._APPEND["range"] = None
            out["clips"].append(entry)
            if progress is not None and progress(k + 1, len(paths), name) is False:
                break
        done = [c for c in out["clips"] if "error" not in c]
        kinds = sorted(set(c["report"].get("skeleton") for c in done if c["report"].get("skeleton")))
        out["warnings"] = []
        if target == "rig" and len(kinds) > 1:
            # Main.weaponRest is a setting of the whole scene (not keyable on the rig), so the weapon part
            # bones of the clips of the other view are measured against the wrong rest pose.
            text = ("This batch mixes first and third person clips. Main.weaponRest is a setting for the whole scene and is now "
                    "%s, so the weapon part bones of the clips of the other view export wrong (the export warns about it). "
                    "Import first and third person clips into separate scenes." % (done[-1]["report"].get("skeleton") in ("1st", "pa1st") and "FirstPerson" or "ThirdPerson"))
            out["warnings"].append(text)
            log("WARNING: " + text)
        if done and target == "rig" and "_twist_wrap_batch" in opts:
            out["twist_wrap"] = {"kept": wrap_state.get("prior", {}),
                                 "per_clip": [(c["name"], (c["report"].get("twist_wrap") or {}).get("decisions"))
                                              for c in done]}
        if done:
            cmds.playbackOptions(min=done[0]["start"], max=done[-1]["end"], animationStartTime=done[0]["start"], animationEndTime=done[-1]["end"])
        fps = importer._scene_fps()
        if write_clips and done:
            existing = {c.get("name"): (c.get("start"), c.get("end")) for c in exporter_clip_list()}
            used = set()
            for c in done:
                base, n = c["name"], 1
                name = base
                while name in used or (name in existing and existing[name] != (int(round(c["start"])), int(round(c["end"])))):
                    n += 1
                    name = "%s_%d" % (base, n)
                if name != base:
                    log("Batch: exporter clip %s is named %s, because the name was already taken" % (base, name))
                used.add(name)
                c["export_name"] = name
            out["exporter_clips"] = write_exporter_clips([{"name": c["export_name"], "start": c["start"], "end": c["end"], "fps": fps}
                                                          for c in done])
    finally:
        importer._APPEND["range"] = None
        cmds.undoInfo(closeChunk=True)
    return out
