"""FO4 controls Selector: the controls AdvancedSkeleton's biped Selector and Picker do not show.

    import sys; sys.path.insert(0, r"<rig folder>\\tools")
    import fo4_selector; fo4_selector.show()

AS's Selector (Selector/biped.mel) and Picker (picker/pickerFiles/scenes/biped.ma) are drawn for
the stock biped. Both work on these rigs and show the 77 body controls, but not the FO4 controls
(weapon and weapon parts, anim objects, Pip-Boy, camera and view, root motion, twist rings, rib
helpers, power armor pieces) or the AS controls a stock biped page leaves out (FKSpine2_M).

This window is built the AS Selector way, so AS's own code treats it as one more Selector:
    window asSelectorfo4, form layout asSelectorfo4FormLayout, option menu asSelectorfo4OptionMenu
    (namespace, filled by AS's asPopulateNameSpaceMenu), text asSelectorfo4ControlSetsText
    buttons are iconTextButtons whose annotation is the control name; they call AS's asSelect,
    asKey and asLinearKey with "fo4", and AS's asSelChange colours them on selection
Menus call AS's own Reset, Mirror, Copy and Paste with the "asSelectorfo4" UI name, plus the FO4
helpers AS does not have: space switching with a match (fo4_rig_tools.switch_space) and the FK/IK
switch matched on the game bones (fo4_rig_tools.switch_limb_exact).

Nothing is written into the AdvancedSkeleton install; the buttons are made from the rig's
ControlSet when the window opens, so the same code serves the human and the power armor rig.
"""
import json

import maya.cmds as cmds
import maya.mel as mel



def _aspath():
    """The rig tools' AdvancedSkeleton lookup (fo4rig_aspath.py beside this file)."""
    import importlib.util
    import os
    import sys
    if "fo4rig_aspath" in sys.modules:
        return sys.modules["fo4rig_aspath"]
    spec = importlib.util.spec_from_file_location("fo4rig_aspath", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                              "fo4rig_aspath.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fo4rig_aspath"] = mod
    spec.loader.exec_module(mod)
    return mod


def as_mel():
    return _aspath().as_mel()


def selector_mel():
    return _aspath().as_folder() + "/AdvancedSkeletonFiles/Selector/biped.mel"


UI = "asSelectorfo4"
NAME = "fo4"

# Group label, name patterns (fnmatch), button colour.
GROUPS = (
    ("Root and view", ("RootMotion_M", "View_M", "Camera_M", "CameraControl_M", "CamTarget_M"), (0.45, 0.45, 0.45)),
    ("Weapon", ("Weapon_R", "WeaponLeft_L"), (0.80, 0.55, 0.20)),
    ("Weapon parts", ("Weapon?*_R",), (0.70, 0.50, 0.25)),
    ("Anim objects", ("AnimObject*",), (0.30, 0.55, 0.75)),
    ("Arms and body", ("PipboyBone_*", "Twist*", "RibHelper_*"), (0.55, 0.70, 0.35)),
    ("Power armor", ("*Armor*", "Pauldron_*"), (0.60, 0.40, 0.60)),
    ("AS controls the biped page leaves out", ("FKSpine2_M", "IKToes_*"), (0.894, 0.675, 0.475)),
)


def _frt():
    """fo4_rig_tools from this folder, registered under its name so the menu commands' python("import
    fo4_rig_tools ...") find it also when this module was loaded by file path (rig 1.3.0)."""
    import importlib.util
    import os
    import sys
    mod = sys.modules.get("fo4_rig_tools")
    if mod is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fo4_rig_tools.py")
        spec = importlib.util.spec_from_file_location("fo4_rig_tools", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["fo4_rig_tools"] = mod
        spec.loader.exec_module(mod)
    return mod


def _ensure_as():
    if not mel.eval('exists "asSelect"'):
        mel.eval('source "%s";' % as_mel())


def _biped_page_names():
    """Control names on AS's biped Selector page."""
    import re
    try:
        text = open(selector_mel(), encoding="latin-1").read()
    except Exception:
        return set()
    return set(re.findall(r'-ann "([A-Za-z0-9_]+)"', text))


def _rig_controls(ns):
    return [c.split(":")[-1] for c in (cmds.sets(ns + "ControlSet", q=True) or [])]


def _groups(ns):
    import fnmatch
    page = _biped_page_names()
    # AS sub controls are left out (the Selector's Extra box reaches them). Rig 1.3.0 fix: the old
    # rule dropped every name with "Extra", which hid the weapon parts WeaponExtra1_R to WeaponExtra3_R.
    sub = ("FKExtra", "IKExtra", "PoleExtra", "RootExtra", "RollExtra", "FKSub", "IKSub", "IKcv", "IKhybrid", "IKLocal")
    rest = [c for c in sorted(_rig_controls(ns)) if c not in page and not c.startswith(sub)]
    out, used = [], set()
    for label, pats, colour in GROUPS:
        names = [c for c in rest if c not in used and any(fnmatch.fnmatchcase(c, p) for p in pats)]
        used.update(names)
        if names:
            out.append((label, names, colour))
    left = [c for c in rest if c not in used and c not in ("Main",)]
    if left:
        out.append(("Other", left, (0.5, 0.5, 0.5)))
    return out


def _spaces(ns):
    try:
        return json.loads(cmds.getAttr(ns + "fo4RigInfo.spaceSwitch"))
    except Exception:
        return {}


def _py(code):
    return 'python("import fo4_rig_tools as frt; %s")' % code.replace('"', '\\"')


def show(namespace=None):
    """Open (or rebuild) the FO4 controls Selector. namespace: rig to start on ("" or "B:")."""
    _ensure_as()
    _frt()
    if cmds.window(UI, exists=True):
        cmds.deleteUI(UI)
    ns = namespace if namespace is not None else ""
    if ns and not ns.endswith(":"):
        ns += ":"
    win = cmds.window(UI, title="FO4 controls", menuBar=True, resizeToFitChildren=True)
    cmds.menu(label="Pose", tearOff=True)
    cmds.menuItem(label="Copy", command=lambda *_: mel.eval("asCopyToClipBoard %s 0;" % UI))
    cmds.menuItem(label="Paste", command=lambda *_: mel.eval("asPasteFromClipBoard %s 0;" % UI))
    cmds.menuItem(divider=True)
    cmds.menuItem(label="Reset (AS Go to Build Pose)", command=lambda *_: mel.eval("asGoToBuildPose %s;" % UI))
    cmds.menuItem(label="Mirror (AS)", command=lambda *_: mel.eval("asMirror %s;" % UI))
    cmds.menuItem(optionBox=True, command=lambda *_: mel.eval("asMirrorOptions %s;" % UI))
    cmds.menu(label="Anim", tearOff=True)
    cmds.menuItem(label="Key FO4 controls", command=lambda *_: _key_listed(False))
    cmds.menuItem(label="Linear key FO4 controls", command=lambda *_: _key_listed(True))
    cmds.menuItem(divider=True)
    for limb in ("arm_R", "arm_L", "leg_R", "leg_L"):
        for mode in ("ik", "fk"):
            cmds.menuItem(label="Switch exact %s to %s (game bones)" % (limb, mode.upper()),
                          command=lambda *_a, l=limb, m=mode: _switch_exact(l, m))
    cmds.columnLayout(adjustableColumn=True)
    # AS reads this text for the control sets of a Selector (asNameControlSetsFromUiName).
    cmds.text(UI + "ControlSetsText", label="ControlSet", manage=False)
    cmds.rowLayout(numberOfColumns=3, adjustableColumn=1)
    cmds.optionMenu(UI + "OptionMenu", changeCommand=lambda *_: _rebuild_buttons())
    cmds.button(label="set", command=lambda *_: mel.eval("asSetNameSpaceFromSelection %s;" % UI))
    cmds.button(label="refresh", command=lambda *_: _rebuild_buttons())
    cmds.setParent("..")
    cmds.formLayout(UI + "FormLayout")
    mel.eval("asPopulateNameSpaceMenu %s;" % UI)
    if ns or namespace == "":
        want = ns or ":"
        items = [cmds.menuItem(i, q=True, label=True) for i in cmds.optionMenu(UI + "OptionMenu", q=True, itemListLong=True) or []]
        if want in items:
            cmds.optionMenu(UI + "OptionMenu", e=True, select=items.index(want) + 1)
    _rebuild_buttons()
    cmds.showWindow(win)
    try:
        mel.eval("asShowSelJob; asSelChange;")
    except Exception:
        pass
    return win


def current_namespace():
    v = cmds.optionMenu(UI + "OptionMenu", q=True, value=True) or ":"
    return "" if v == ":" else v


def _rebuild_buttons():
    form = UI + "FormLayout"
    for c in cmds.formLayout(form, q=True, childArray=True) or []:
        cmds.deleteUI(c)
    ns = current_namespace()
    if not cmds.objExists(ns + "ControlSet"):
        return
    spaces = _spaces(ns)
    cmds.setParent(form)
    attach = []
    y = 4
    width = 132
    for label, names, colour in _groups(ns):
        t = cmds.text(label=label, align="left", font="boldLabelFont")
        attach.append((t, y, 6))
        y += 18
        for i, c in enumerate(names):
            col, row = i % 4, i // 4
            b = cmds.iconTextButton(style="textOnly", label=c.replace("_R", "").replace("_L", " L").replace("_M", ""),
                                    width=width, height=18, backgroundColor=colour, overlayLabelColor=colour,
                                    annotation=c, command='asSelect "%s" {"%s"};' % (NAME, c))
            cmds.popupMenu(parent=b)
            cmds.menuItem(label="Key", command='asKey "%s" {"%s"};' % (NAME, c))
            cmds.menuItem(label="LinearKey", command='asLinearKey "%s" {"%s"};' % (NAME, c))
            if c in spaces:
                cmds.menuItem(divider=True)
                cmds.menuItem(label="Space (keeps the control where it is)", subMenu=True)
                for sp in spaces[c]["spaces"]:
                    cmds.menuItem(label=sp, command=_py("frt.switch_space('%s%s', '%s')" % (ns, c, sp)))
                cmds.setParent("..", menu=True)
            attach.append((b, y + row * 20, 6 + col * (width + 4)))
        y += ((len(names) + 3) // 4) * 20 + 8
    cmds.formLayout(form, e=True, attachForm=[(n, "top", top) for n, top, _l in attach] + [(n, "left", left) for n, _t, left in attach])
    try:
        mel.eval("asSelChange;")
    except Exception:
        pass


def listed_controls():
    form = UI + "FormLayout"
    out = []
    for c in cmds.formLayout(form, q=True, childArray=True) or []:
        if cmds.iconTextButton(c, exists=True):
            out.append(current_namespace() + cmds.iconTextButton(c, q=True, annotation=True))
    return out


def _key_listed(linear):
    ctrls = listed_controls()
    if linear:
        cmds.setKeyframe(ctrls, inTangentType="linear", outTangentType="linear")
    else:
        cmds.setKeyframe(ctrls)


def _switch_exact(limb, mode):
    frt = _frt()
    frt.switch_limb_exact(limb, mode, key=False, namespace=current_namespace())
