"""FO4RIG_ROOT for the toolkit (rig 1.3.0): where Maya finds the rig files animation scenes reference.

Rig 1.3.0's final scenes reference "$FO4RIG_ROOT/FO4_AdvancedSkeleton_Rig.ma" (and the environment and the
power armor rig the same way). The installer writes FO4RIG_ROOT into Maya.env (install_fo4_tools.py); this
module covers the session and the scene:

    set_for_session()        at every toolkit start: FO4RIG_ROOT for this Maya session, from the rig folder
                             setting (maya_fo4.user_paths "rig_folder": FO4RIG_ROOT itself, the settings file,
                             the installer's defaults, the project layout)
    unresolved()             the rig references of the open scene that did not load
    repair()                 load them through $FO4RIG_ROOT/<file> (fo4rig_root.repair_rig_references), keeping
                             every reference edit
    install_scene_check()    a SceneOpened job that offers the repair in a non-modal note (GUI Maya only)

The file work goes through fo4rig_root, the rig's own module: the copy in the rig's tools folder when the
toolkit finds it, else the copy shipped in this package (maya_fo4\\fo4rig_root.py, the same file).
"""
import os

import maya.cmds as cmds

from . import user_paths

_JOB_VAR = "_fo4_rig_reference_job"


def fo4rig_root():
    """The fo4rig_root module: the rig's tools copy when it is there, else the one shipped in this package."""
    import importlib.util
    import sys
    rig = rig_folder()
    for path in ([os.path.join(rig, "tools", "fo4rig_root.py")] if rig else []):
        if os.path.isfile(path):
            mod = sys.modules.get("fo4rig_root")
            if mod is not None and os.path.normcase(getattr(mod, "__file__", "") or "") == os.path.normcase(path):
                return mod
            spec = importlib.util.spec_from_file_location("fo4rig_root", path)
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except Exception:
                break
            sys.modules["fo4rig_root"] = mod
            return mod
    from . import fo4rig_root as shipped
    return shipped


def rig_folder():
    """The FO4 rig folder (user_paths "rig_folder"), or "" when none holds the rig."""
    try:
        folder = user_paths.location("rig_folder")
    except Exception:
        folder = ""
    return folder if folder and os.path.isfile(os.path.join(folder, "FO4_AdvancedSkeleton_Rig.ma")) else ""


def set_for_session(log=None):
    """Set FO4RIG_ROOT in this process and in Maya's MEL environment. Returns the folder, or "" when no rig folder
    is known (then nothing changes and log gets one line saying how to set it)."""
    log = log or (lambda m: None)
    folder = rig_folder()
    if not folder:
        log("FO4RIG_ROOT: no rig folder known. Set '%s' with Locations, or run the installer with --rig." % user_paths.LABELS["rig_folder"])
        return ""
    try:
        return fo4rig_root().set_for_session(folder)
    except ValueError as e:
        if getattr(e, "code_page", None):
            # fo4rig_root.UnrepresentablePath: no form of the folder Maya can read (code page, no 8.3 short name).
            log("FO4RIG_ROOT not set for this session, nothing changed: %s Scenes saved outside the rig folder will not find "
                "the rig until it is in such a folder." % e)
        else:
            log("FO4RIG_ROOT: could not be set (%s)" % e)
        return ""
    except Exception as e:
        log("FO4RIG_ROOT: could not be set (%s)" % e)
        return ""


def unresolved():
    """[(reference node, unresolved path)] of FO4 rig references in the open scene that are not loaded."""
    try:
        return [(rn, raw) for rn, raw, resolved, loaded in fo4rig_root().rig_references() if not loaded or not resolved]
    except Exception:
        return []


def repair(log=None):
    """Load the FO4 rig references that did not resolve, from the rig folder, keeping their edits. Returns
    [(node, before, after, loaded)]. Raises RuntimeError when no rig folder is known."""
    log = log or (lambda m: None)
    folder = rig_folder()
    if not folder:
        raise RuntimeError("No FO4 rig folder is known. Set '%s' with Locations (the folder that holds "
                           "FO4_AdvancedSkeleton_Rig.ma), then repair again." % user_paths.LABELS["rig_folder"])
    try:
        report = fo4rig_root().repair_rig_references(folder)
    except ValueError as e:
        if getattr(e, "code_page", None):
            # fo4rig_root.UnrepresentablePath, raised by its set_for_session before any reference is touched.
            raise RuntimeError("Rig reference not repaired, nothing was changed: %s" % e)
        raise
    for rn, before, after, loaded in report:
        log("%s: %s -> %s (%s)" % (rn, before, after, "loaded" if loaded else "NOT loaded"))
    return report


def _offer_repair():
    """SceneOpened: a non-modal note with a Repair button when a rig reference did not load. Never in batch mode."""
    if cmds.about(batch=True):
        return
    missing = unresolved()
    if not missing:
        return
    text = ("The FO4 rig reference of this scene did not load (%s). Repair loads it from the rig folder (%s) and keeps "
            "your animation." % (", ".join(os.path.basename(raw.replace("\\", "/")) for _rn, raw in missing[:3]),
                                 rig_folder() or "not set: use Locations first"))
    cmds.warning("[F4 Toolkit] " + text)
    try:
        from PySide6 import QtWidgets
        box = QtWidgets.QMessageBox()
        box.setWindowTitle("F4 Toolkit: rig reference")
        box.setText(text)
        repair_button = box.addButton("Repair rig reference", QtWidgets.QMessageBox.AcceptRole)
        box.addButton("Not now", QtWidgets.QMessageBox.RejectRole)
        box.setModal(False)

        def done(*_):
            if box.clickedButton() is repair_button:
                try:
                    report = repair(log=lambda m: cmds.warning("[F4 Toolkit] " + m))
                    ok = all(r[3] for r in report)
                    cmds.inViewMessage(amg="Rig reference %s." % ("repaired" if ok else "NOT repaired, see the Script Editor"),
                                       pos="topCenter", fade=True)
                except Exception as e:
                    cmds.warning("[F4 Toolkit] Repair failed: %s" % e)
        box.finished.connect(done)
        box.show()
        globals()["_note"] = box        # keep it alive while it is open
    except Exception:
        pass


def install_scene_check():
    """Install the SceneOpened job once per session (GUI Maya only). Returns the job id or None."""
    if cmds.about(batch=True):
        return None
    # One job per session, kept in a registry that survives the toolkit's Reload (maya_fo4.jobs).
    from . import jobs
    return jobs.register("rig_reference_scene_check", "SceneOpened", _offer_repair)
