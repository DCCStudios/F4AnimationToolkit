"""Opens the Hax Game Exporter from the toolkit button, with no page in between.

The exporter stays its own tool. launch() starts it the way its shelf button does and first
sets the scene to the Fallout 4 export process when it is on another one.
"""
import importlib
import os
import sys

import maya.cmds as cmds

from .. import common

TOOL = {
    "name": "Animation exporter",
    "category": "Export",
    "tooltip": "Open the Hax Game Exporter. A scene that is not set to the Fallout 4 export process yet is set to it first.",
    "order": 10,
}

SETTINGS_NODE = "haxExportProcessSettings"
PROCESS_ID = "fallout4"
PROCESS_FILE = "ExportProcess_Fallout4.py"
HOOK_MARK = "FO4 HOOK"


def exporter_path():
    return os.path.join(common.scripts_folder(), "HaxGameExporter.py")


def install_state():
    """What is installed in the scripts folder: {"exporter", "process", "hook", "package"} -> bool."""
    scripts = common.scripts_folder()
    state = {"exporter": os.path.isfile(exporter_path()),
             "process": os.path.isfile(os.path.join(scripts, "hax_exporter_data", "Process", PROCESS_FILE)),
             "hook": False, "package": common.package_folder() is not None}
    try:
        with open(exporter_path(), "r", encoding="utf-8", errors="replace") as fh:
            state["hook"] = HOOK_MARK in fh.read()
    except Exception:
        pass
    return state


def scene_process():
    """The scene's export process id. "default" when the scene has no settings node. Creates nothing."""
    if cmds.objExists(SETTINGS_NODE) and cmds.attributeQuery("exportProcess", node=SETTINGS_NODE, exists=True):
        return cmds.getAttr(SETTINGS_NODE + ".exportProcess") or "default"
    return "default"


def set_scene_process(process_id=PROCESS_ID):
    """Store the export process in the scene, as the exporter's settings dialog does. One undo step."""
    selection = cmds.ls(selection=True, long=True) or []
    cmds.undoInfo(openChunk=True, chunkName="FO4 set export process")
    try:
        if not cmds.objExists(SETTINGS_NODE):
            cmds.createNode("script", name=SETTINGS_NODE, skipSelect=True)
        if not cmds.attributeQuery("exportProcess", node=SETTINGS_NODE, exists=True):
            cmds.addAttr(SETTINGS_NODE, longName="exportProcess", dataType="string")
        cmds.setAttr(SETTINGS_NODE + ".exportProcess", process_id, type="string")
    finally:
        if selection:
            cmds.select([s for s in selection if cmds.objExists(s)], replace=True)
        cmds.undoInfo(closeChunk=True)
    module = sys.modules.get("HaxGameExporter")
    if module is not None and hasattr(module, "update_export_process_indicator"):
        try:
            module.update_export_process_indicator()
        except Exception:
            pass
    return scene_process()


def open_exporter():
    """Start the exporter as its shelf button does: import, reload, initialize_exporter()."""
    path = exporter_path()
    if not os.path.isfile(path):
        raise RuntimeError("HaxGameExporter.py was not found at %s" % path)
    folder = os.path.dirname(path)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import HaxGameExporter
    importlib.reload(HaxGameExporter)
    HaxGameExporter.initialize_exporter()
    return HaxGameExporter


def launch():
    """The toolkit button: open the exporter straight away. A scene that is not on the Fallout 4 process yet is set to
    it first (one undo step, said in the viewport and the Script Editor), since an export writes no .hkx otherwise.
    Raises with the reason when something is not installed; the toolkit shows it."""
    state = install_state()
    missing = []
    if not state["exporter"]:
        missing.append("HaxGameExporter.py is not in %s" % common.scripts_folder())
    if not state["process"]:
        missing.append("the Fallout 4 process file is not installed")
    if state["exporter"] and not state["hook"]:
        missing.append("the per-clip hook is not in HaxGameExporter.py")
    if not state["package"]:
        missing.append("the maya_fo4 package is missing")
    if missing:
        raise RuntimeError("Not ready: %s.\nRun: python install_fo4_tools.py install --scripts \"%s\"\n(the installer is in the "
                           "hax_fo4 folder of the FO4 rig project)" % ("; ".join(missing), common.scripts_folder().rstrip("/\\")))
    if scene_process() != PROCESS_ID:
        set_scene_process()
        text = "This scene now exports with the Fallout 4 process (undo to revert)."
        print("[F4 Toolkit] " + text)
        try:
            cmds.inViewMessage(amg=text, pos="topCenter", fade=True)
        except Exception:
            pass
    return open_exporter()
