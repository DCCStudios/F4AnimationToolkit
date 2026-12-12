"""Clip entries of the Hax Game Exporter, written from outside the exporter (the HKX importer adds one per import).

The exporter keeps its clip list as JSON in the string attribute clipData of the locked script node
haxGameExporterData, and in the module global clip_data while its window is open. add_clip() updates whichever is
live: the open window (list, UI and node, through the exporter's own functions), else the node alone, which the
exporter reads when it opens. An entry is {"name", "start", "end", "exportMesh", "fps", "enabled"}, as the exporter's
own "add clip" makes it.
"""
import json
import sys

import maya.cmds as cmds

DATA_NODE = "haxGameExporterData"      # HaxGameExporter.CUSTOM_DATA_NODE
WINDOW = "HaxGameExporter"


def _entry(name, start, end, fps):
    return {"name": str(name), "start": int(round(float(start))), "end": int(round(float(end))), "exportMesh": True,
            "fps": int(round(float(fps or 30))), "enabled": True}


def _same(a, b):
    return (a.get("name") or "").lower() == b["name"].lower()


def _merge(clips, entry):
    """Put entry into the list: a clip of the same name gets the new range (an import done again), else it is added.
    Returns "added", "updated" or "unchanged"."""
    for c in clips:
        if isinstance(c, dict) and _same(c, entry):
            if int(c.get("start", 0)) == entry["start"] and int(c.get("end", 0)) == entry["end"] and int(c.get("fps", 30)) == entry["fps"]:
                return "unchanged"
            c.update(start=entry["start"], end=entry["end"], fps=entry["fps"])
            return "updated"
    clips.append(entry)
    return "added"


def read_clips():
    """The scene's clip entries as a list (empty without the exporter's node)."""
    if not cmds.objExists(DATA_NODE) or not cmds.attributeQuery("clipData", node=DATA_NODE, exists=True):
        return []
    try:
        data = json.loads(cmds.getAttr(DATA_NODE + ".clipData") or "[]")
        return data if isinstance(data, list) else []
    except ValueError:
        return []


def add_clip(name, start, end, fps=30):
    """Add (or update) the exporter's clip entry for an imported clip. Returns "added", "updated" or "unchanged"."""
    entry = _entry(name, start, end, fps)
    module = sys.modules.get("HaxGameExporter")
    if module is not None and hasattr(module, "clip_data") and cmds.window(WINDOW, exists=True):
        how = _merge(module.clip_data, entry)
        if how != "unchanged":
            module.refresh_ui()
            module.save_scene_data()
        return how
    clips = read_clips()
    how = _merge(clips, entry)
    if how == "unchanged":
        return how
    if not cmds.objExists(DATA_NODE):
        cmds.createNode("script", name=DATA_NODE, skipSelect=True)
    for attr, kind in (("clipData", "string"), ("exportSettings", "string"), ("currentPreset", "string")):
        if not cmds.attributeQuery(attr, node=DATA_NODE, exists=True):
            cmds.addAttr(DATA_NODE, longName=attr, dataType=kind)
            if attr == "currentPreset":
                cmds.setAttr(DATA_NODE + ".currentPreset", "<None>", type="string")   # the exporter reads it as a name
    if not cmds.attributeQuery("dataVersion", node=DATA_NODE, exists=True):
        cmds.addAttr(DATA_NODE, longName="dataVersion", attributeType="short")
    locked = cmds.lockNode(DATA_NODE, query=True, lock=True)[0]
    cmds.lockNode(DATA_NODE, lock=False)
    try:
        cmds.setAttr(DATA_NODE + ".clipData", json.dumps(clips), type="string")
        cmds.setAttr(DATA_NODE + ".dataVersion", 1)
    finally:
        cmds.lockNode(DATA_NODE, lock=locked)
    return how
