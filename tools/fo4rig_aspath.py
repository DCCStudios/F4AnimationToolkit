"""Where AdvancedSkeleton is on this computer, for the rig's tools (rig tools 2.2.7).

    import fo4rig_aspath
    fo4rig_aspath.as_mel()        # AdvancedSkeleton.mel, forward slashes; raises with what to do when there is none
    fo4rig_aspath.as_folder()     # the folder that holds it (AdvancedSkeletonFiles is beside it)

Looked for in this order:
  1. the environment variable FO4_AS_MEL;
  2. where Maya sourced AdvancedSkeleton from, when it is loaded;
  3. the F4 Toolkit's location "advanced_skeleton_mel" (its Locations dialog; found by the toolkit on the script
     path, in the scripts folders, on the AdvancedSkeleton shelf button, or downloaded by the toolkit itself).
Before 2.2.7 the rig's tools named the folder of the computer the rig was built on.
"""
import os
import re


def _from_maya():
    try:
        import maya.mel as mel
    except Exception:
        return ""
    for what in ('whatIs "AdvancedSkeleton"', 'whatIs "asMirror"', 'whatIs "asSelect"'):
        try:
            text = mel.eval(what) or ""
        except Exception:
            continue
        m = re.search(r"found in:\s*(.+)$", text)
        if not m:
            continue
        p = m.group(1).strip()
        folder = os.path.dirname(p)
        for cand in (p, os.path.join(folder, "AdvancedSkeleton.mel"), os.path.join(os.path.dirname(folder), "AdvancedSkeleton.mel")):
            if os.path.basename(cand).lower() == "advancedskeleton.mel" and os.path.isfile(cand):
                return cand
    return ""


def _from_toolkit():
    try:
        from maya_fo4 import as_install
        return as_install.found() or ""                  # the stored location, a fresh look, then the toolkit's download
    except Exception:
        return ""


def find():
    """AdvancedSkeleton.mel with forward slashes, or "" when it is not found."""
    for cand in (os.environ.get("FO4_AS_MEL", "").strip(), _from_maya(), _from_toolkit()):
        if cand and os.path.isfile(cand):
            return os.path.normpath(cand).replace("\\", "/")
    return ""


def as_mel():
    p = find()
    if not p:
        raise RuntimeError("AdvancedSkeleton was not found. Open the F4 Toolkit, Settings, and press \"Download and set up "
                           "AdvancedSkeleton\", or set AdvancedSkeleton.mel in its Locations dialog (or the environment "
                           "variable FO4_AS_MEL).")
    return p


def as_folder():
    return os.path.dirname(as_mel())
