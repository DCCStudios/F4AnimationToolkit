"""Commands behind the FO4 buttons of AdvancedSkeleton's Control Panel (rig 1.4.0). Runs inside Maya.

The rig's Panel3D layout (tools/fo4rig_panel.py) gives some buttons a MEL command (the panel's own
panelCommand, which it runs with mel.eval when the button is clicked). Each command runs the Python
bootstrap stored once on <ns>Panel3D.fo4Bootstrap, which finds this folder (FO4RIG_ROOT, else the
folder of the file that holds the Panel3D node) and imports this module, then calls one function here.
The rig the panel is working on is AS's: the namespace in the panel's menu ($gAsPanelNamespace, ":" for
none), the same one its selection buttons use.

    space(control, label)     matched space switch (fo4_rig_tools.switch_space)
    fkik(limb, mode)          exact FK/IK switch with match (fo4_rig_tools.switch_limb_exact)
    set(plug, value)          set an attribute (enum buttons)
    dyn_add()                 AS JointChain dynamics on the selected FK controls through fo4_rig_tools.as_dyn_add,
                              which puts the fit joint stand-ins AS's dynamics needs in place for the call (the
                              panel's own Dynamics > Add Standard stops on this rig: no fit joints in the rig scene)
"""
import os
import sys

import maya.cmds as cmds
import maya.mel as mel


def _fix_as_mirror():
    try:
        _frt().install_as_mirror_fix(quiet=True)
    except Exception:
        pass


def namespace():
    _fix_as_mirror()            # rig 2.0.0: any FO4 panel button installs the AS Mirror fix for the session
    try:
        ns = mel.eval('global string $gAsPanelNamespace; string $t = $gAsPanelNamespace;') or ""
    except Exception:
        ns = ""
    return "" if ns in (":", "None") else ns


def _frt():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import fo4_rig_tools
    return fo4_rig_tools


def space(control, label):
    """A space button. A refused loop (rig 2.2.2: a hand and the weapon, or the two hands, following each other) is a
    warning with switch_space's sentence, not a script error."""
    ns = namespace()
    try:
        r = _frt().switch_space(ns + control, label)
    except RuntimeError as e:
        if "cannot follow" not in str(e):
            raise
        cmds.warning("FO4: " + str(e).replace("switch_space: ", "", 1))
        return None
    cmds.select(ns + control, replace=True)
    return r


def fkik(limb, mode):
    ns = namespace()
    return _frt().switch_limb_exact(limb, mode, namespace=ns.rstrip(":"))


def mirror(side):
    """Mirror the pose (fo4_rig_tools.mirror_pose): AS's Mirror plus the rig's own rules (rig 2.0.0)."""
    ns = namespace()
    st = _frt().as_mirror_fix_state()
    if not st.get("wrapping"):
        cmds.warning("FO4: AS's own Mirror (Pose > Mirror, Selector, Picker, hotkey) is not fixed in this session%s; "
                     "on this rig it is wrong for FK limbs and fingers. These MIRROR buttons are right. Run "
                     "fo4_rig_tools.install_as_mirror_fix() (the F4 Toolkit does it at start)."
                     % (" (" + st["disabled"] + ")" if st.get("disabled") else ""))
    return _frt().mirror_pose(side, namespace=ns.rstrip(":"))


def set(plug, value):
    ns = namespace()
    cmds.setAttr(ns + plug, value)
    return cmds.getAttr(ns + plug)


def dyn_add():
    ns = namespace()
    sel = [s for s in cmds.ls(selection=True) or [] if s.split(":")[-1].startswith("FK")]
    if len(sel) < 2:
        cmds.warning("FO4 dynamics: select two or more FK controls of one chain, then click again.")
        return None
    return _frt().as_dyn_add(sel, namespace=ns)
