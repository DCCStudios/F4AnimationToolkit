"""Animator, importer and toolkit helpers for a rig built by build_fo4_rig.py.

    import sys; sys.path.insert(0, r"<rig folder>\\tools")
    import fo4_rig_tools as frt
    frt.find_rigs()                                    # namespaces of the rigs in the scene
    frt.switch_space("Weapon_R", "LeftHand")           # keeps the weapon where it is
    frt.switch_space("B:WeaponMagazine_R", "World", frames=range(10, 21))
    frt.select_export_joints(namespace="B:")
    frt.bone_twist("TwistForeArm3_L")                  # (twist, swing) of LArm_ForeArm3 in degrees
    frt.look_through(first_person=True)

The rig may be referenced with or without a namespace, and several rigs may share a scene.
No function uses a bare global node name. A function that takes a control or ring reads the
namespace from that name ("B:Weapon_R" belongs to the rig in namespace "B:"). The others
take namespace="" (the rig without a namespace) or a namespace such as "B:" or "B".
Names stored inside the rig (fo4RigInfo tables) carry no namespace and are resolved here.

Limit: a rig brought in with Import and no namespace next to another rig gets renamed nodes
(fo4RigInfo1, Weapon_R1). Nothing here supports that. Use a reference or a namespace.
"""
import json
import math

import maya.cmds as cmds
import maya.api.OpenMaya as om

RIG_INFO = "fo4RigInfo"


def _sibling(name):
    """A module of this tools folder, imported relative to this file (rig 1.3.0). The F4 Toolkit loads
    fo4_rig_tools by file path (maya_fo4.user_paths.find_rig_tools) without this folder on sys.path,
    so a plain "import fo4rig_root" would fail there. A module already imported under its name is used."""
    import importlib.util
    import os
    import sys
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return mod

# Twist rings of rigs built before fo4RigInfo.twist existed (human rig, revision 4 and older):
# ring -> (twist bone, base bone the twist is measured against, bone whose rest position in
# the base bone's space gives the twist axis). Names without the side letter. A current rig
# stores this per ring in fo4RigInfo.twist, which twist_table() reads.
_LEGACY_TWIST = {
    "TwistForeArm2": ("Arm_ForeArm2", "Arm_ForeArm1", "Arm_ForeArm2"),
    "TwistForeArm3": ("Arm_ForeArm3", "Arm_ForeArm1", "Arm_ForeArm2"),
    "TwistUpperArm1": ("Arm_UpperTwist1", "Arm_UpperArm", "Arm_ForeArm1"),
    "TwistUpperArm2": ("Arm_UpperTwist2", "Arm_UpperArm", "Arm_ForeArm1"),
}


# --------------------------------------------------------------------------- namespaces

def ns_of(node):
    """Namespace prefix of a node name, with the trailing colon: "B:Weapon_R" -> "B:", "Weapon_R" -> ""."""
    short = node.split("|")[-1]
    return short.rsplit(":", 1)[0] + ":" if ":" in short else ""


def _ns(namespace):
    if not namespace:
        return ""
    return namespace if namespace.endswith(":") else namespace + ":"


def bare(node):
    """Node name without path and namespace."""
    return node.split("|")[-1].rsplit(":", 1)[-1]


def find_rigs():
    """Namespace prefixes ("" or "name:") of every rig in the scene."""
    return sorted(ns_of(n) for n in cmds.ls(RIG_INFO, "*:" + RIG_INFO, recursive=True) or [])


def rig_info(namespace=""):
    return _ns(namespace) + RIG_INFO


def _table(attr, namespace):
    return json.loads(cmds.getAttr("%s.%s" % (rig_info(namespace), attr)))


def _zero_pose_groups(namespace=""):
    """{control: group}, both with the namespace, from fo4RigInfo.zeroPose (rig 2.2.8 and 2.2.6-pa: a group whose
    matrix feeds the control's offsetParentMatrix, holding the control's natural pose). {} on older rigs."""
    ns = _ns(namespace)
    info = rig_info(namespace)
    try:
        if not cmds.attributeQuery("zeroPose", node=info, exists=True):
            return {}
        rec = json.loads(cmds.getAttr(info + ".zeroPose") or "{}")
    except Exception:
        return {}
    out = {}
    for c, e in (rec.get("controls") or {}).items():
        if cmds.objExists(ns + c) and cmds.objExists(ns + e.get("holder", "")):
            out[ns + c] = ns + e["holder"]
    return out


def _channels_matrix(values, order):
    """Local matrix of a plain transform (no pivots, rotate axis or scale) from its tx..rz values in degrees."""
    m = om.MEulerRotation(math.radians(values["rx"]), math.radians(values["ry"]), math.radians(values["rz"]), order).asMatrix()
    m[12], m[13], m[14] = values["tx"], values["ty"], values["tz"]
    return m


def _optional_table(attr, namespace):
    """A fo4RigInfo JSON record that older rigs do not have: {} when it is missing."""
    info = rig_info(namespace)
    if not cmds.objExists(info) or not cmds.attributeQuery(attr, node=info, exists=True):
        return {}
    return json.loads(cmds.getAttr("%s.%s" % (info, attr)) or "{}")


# --------------------------------------------------------------------------- space switching

def space_table(namespace=""):
    """fo4RigInfo.spaceSwitch as a dict keyed by bare control name: plug, spaces, targets, default, bone.

    Plugs and node names in the table carry no namespace. Prefix them with the rig's namespace.
    """
    return _table("spaceSwitch", namespace)


def _closest_euler(ctrl, previous):
    """Rewrite ctrl.rotate as the Euler solution of the same rotation closest to `previous` (degrees)."""
    order = cmds.getAttr(ctrl + ".rotateOrder")
    cur = om.MEulerRotation(*[math.radians(v) for v in cmds.getAttr(ctrl + ".rotate")[0]], order)
    prev = om.MEulerRotation(*[math.radians(v) for v in previous], order)
    best = cur.closestSolution(prev)
    vals = [math.degrees(best.x), math.degrees(best.y), math.degrees(best.z)]
    cmds.setAttr(ctrl + ".rotate", *vals)
    return vals


def switch_space(control, space, frames=None):
    """Change a control's space and keep its world transform (the match step).

    `control` may carry a namespace. `space` is an enum label or its index.

    frames=None: the switch happens on the current frame and nothing is keyed.

    frames=[...] (a contiguous range): the animation before the frame ahead of the range and
    after the frame past it stays exactly as it was, at whole and fractional frames.
      1. The world matrix is recorded on every frame of the range.
      2. On the frame before and the frame after the range the translate and rotate curves
         get hold keys inserted without changing their shape (a plain key where a channel has
         no curve), and the tangents of every key outside the range are frozen (fixed), so
         the keys written next cannot reshape the curves out there. The old space is keyed
         on those two frames, stepped.
      3. Keys of the control strictly between those two frames are removed. On each frame of
         the range the space is keyed (stepped), the world matrix is restored, the rotation
         is replaced by the Euler solution closest to the previous frame's, and translate and
         rotate are keyed.
    Between the hold key and the first frame of the range, and between the last frame and
    the hold key after it, the control blends from one space's values to the other's: those
    two one-frame spans are the transition.
    The whole operation is one undo step. The time slider returns to where it was.
    Returns the label of the new space.
    """
    ns = ns_of(control)
    check_space_proxy(ns + bare(control))
    table = space_table(ns)
    entry = table[bare(control)]
    index = entry["spaces"].index(space) if isinstance(space, str) else int(space)
    plug = ns + entry["plug"]
    ctrl = ns + bare(control)
    # Rig 2.2.0 / 2.2.2: a space that would close a loop of controls following each other (the two hands, a hand and the
    # weapon, or all three) is refused; the table's cycleGuard says which control each space follows.
    if (entry.get("cycleGuard") or {}).get(entry["spaces"][index]):
        times = [None] if frames is None else [float(f) for f in frames]
        for t in times:
            loop = space_loop(ns, {bare(control): entry["spaces"][index]}, t, table)
            if loop:
                raise RuntimeError("switch_space: " + describe_space_loop(loop, bare(control), t))
    channels = ("tx", "ty", "tz", "rx", "ry", "rz")
    cmds.undoInfo(openChunk=True, chunkName="fo4 switch space")
    try:
        if frames is None:
            world = cmds.xform(ctrl, query=True, worldSpace=True, matrix=True)
            previous = cmds.getAttr(ctrl + ".rotate")[0]
            cmds.setAttr(plug, index)
            cmds.xform(ctrl, worldSpace=True, matrix=world)
            _closest_euler(ctrl, previous)
            return entry["spaces"][index]
        frames = sorted(float(f) for f in frames)
        now = cmds.currentTime(query=True)
        before, after = frames[0] - 1.0, frames[-1] + 1.0
        world, old_space = {}, {}
        for f in [before] + frames + [after]:
            cmds.currentTime(f)
            world[f] = cmds.xform(ctrl, query=True, worldSpace=True, matrix=True)
            old_space[f] = cmds.getAttr(plug)
        # Hold keys on the transform channels, shape preserved, then freeze every tangent.
        for f in (before, after):
            cmds.currentTime(f)
            for a in channels:
                if cmds.keyframe(ctrl, attribute=a, query=True, keyframeCount=True):
                    cmds.setKeyframe(ctrl, attribute=a, time=f, insert=True)
                else:
                    cmds.setKeyframe(ctrl, attribute=a, time=f)
        for a in channels:
            for t, itt, ott in zip(cmds.keyframe(ctrl, attribute=a, query=True, timeChange=True) or [],
                                   cmds.keyTangent(ctrl, attribute=a, query=True, inTangentType=True) or [],
                                   cmds.keyTangent(ctrl, attribute=a, query=True, outTangentType=True) or []):
                if itt not in ("step", "stepnext", "fixed"):
                    cmds.keyTangent(ctrl, attribute=a, edit=True, time=(t, t), inTangentType="fixed")
                if ott not in ("step", "stepnext", "fixed"):
                    cmds.keyTangent(ctrl, attribute=a, edit=True, time=(t, t), outTangentType="fixed")
            cmds.cutKey(ctrl, attribute=a, time=(before + 1e-4, after - 1e-4), clear=True)
        # Space: old value held on the two outer frames, stepped; nothing else inside.
        if cmds.keyframe(plug, query=True, keyframeCount=True):
            cmds.cutKey(plug, time=(before - 1e-4, after + 1e-4), clear=True)
        for f in (before, after):
            cmds.setKeyframe(plug, time=f, value=old_space[f])
            cmds.keyTangent(plug, time=(f, f), outTangentType="step")
        cmds.currentTime(before)
        previous = cmds.getAttr(ctrl + ".rotate")[0]
        for f in frames:
            cmds.setKeyframe(plug, time=f, value=index)
            cmds.keyTangent(plug, time=(f, f), outTangentType="step")
            cmds.currentTime(f)
            cmds.setAttr(plug, index)
            cmds.xform(ctrl, worldSpace=True, matrix=world[f])
            previous = _closest_euler(ctrl, previous)
            cmds.setKeyframe(ctrl, time=f, attribute=channels)
        cmds.currentTime(now)
        return entry["spaces"][index]
    finally:
        cmds.undoInfo(closeChunk=True)


def check_space_proxy(control):
    """Raise when a control's space proxy does not drive its own storage attribute.

    cmds.duplicate on a switchable control copies the proxy attribute `space`, and the copy
    then drives the original control's stored space. A duplicate is not part of the rig's
    space table; switching it would silently move the original. find_space_proxy_problems
    lists such controls in a scene.
    """
    problems = find_space_proxy_problems(controls=[control])
    if problems:
        raise RuntimeError(problems[0])


def find_space_proxy_problems(namespace=None, controls=None):
    """Controls whose `space` proxy attribute points at storage that is not theirs.

    With no arguments every node with a `space` attribute in the scene is checked against
    the space tables of all rigs. Returns a list of text lines, empty when all is well, and
    prints a warning for each problem.
    """
    import maya.api.OpenMaya as om2
    if controls is None:
        controls = [n.split(".")[0] for n in (cmds.ls("*.space", "*:*.space", recursive=True) or [])]
    problems = []
    for c in sorted(set(controls)):
        if not cmds.attributeQuery("space", node=c, exists=True):
            continue
        ns = ns_of(c)
        try:
            table = space_table(ns)
        except Exception:
            table = {}
        entry = table.get(bare(c))
        sel = om2.MSelectionList().add(c + ".space")
        p = sel.getPlug(0)
        fn = om2.MFnAttribute(p.attribute())
        target = None
        if fn.isProxyAttribute:
            src = p.source()
            target = src.name() if not src.isNull else None
            if target is None:
                # A proxy's master plug is the connection into it.
                srcs = cmds.listConnections(c + ".space", source=True, destination=False, plugs=True) or []
                target = srcs[0] if srcs else None
        # Where the control's space is stored. The rig builds (human and power armor) write
        # "storage": the attribute on fo4SpaceSwitch that the proxy drives. Tables without it
        # (rigs from before revision 3, the toolkit's synthetic test rig) keep the enum on the
        # control itself, so "plug" is its storage and the attribute is not a proxy.
        if entry is None:
            ok = False
        elif entry.get("storage"):
            ok = target is None or target == ns + entry["storage"]
        else:
            # No storage key: a proxy may still drive an attribute named after its own control (the
            # build's fo4SpaceSwitch.<control>); a duplicate's proxy drives the original's.
            ok = target is None or target == ns + entry.get("plug", "") or target.split(".")[-1] == bare(c)
        if not ok:
            msg = ("%s: space attribute drives %s, which belongs to %s; this node is not in the rig's space table "
                   "(a duplicated control?). Delete its space attribute or the node." %
                   (c, target, target.split(".")[-1] if target else "nothing"))
            problems.append(msg)
            cmds.warning(msg)
    return problems


def weapon_control(namespace=""):
    """Bare name of the rig's weapon control (fo4RigInfo.weaponControl, Weapon_R on the human rig)."""
    plug = rig_info(namespace) + ".weaponControl"
    return cmds.getAttr(plug) if cmds.objExists(plug) else "Weapon_R"


def weapon_spaces(namespace=""):
    return space_table(namespace)[weapon_control(namespace)]["spaces"]


def switch_weapon_space(space, key=False, namespace=""):
    """Space switch with match for the weapon control. key=True keys the switch on the current frame."""
    return switch_space(_ns(namespace) + weapon_control(namespace), space,
                        frames=[cmds.currentTime(query=True)] if key else None)


# --------------------------------------------------------------------------- export lists

def export_joints(first_person=False, namespace=""):
    """The game joints in HKX bone order: 95 for third person, 94 for first person."""
    attr = "%s.%s" % (rig_info(namespace), "exportJointsFirstPerson" if first_person else "exportJoints")
    ns = _ns(namespace)
    return [ns + cmds.getAttr("%s[%d]" % (attr, i)) for i in range(cmds.getAttr(attr, size=True))]


def select_export_joints(first_person=False, namespace=""):
    cmds.select(export_joints(first_person, namespace), replace=True)


def translate_bones(namespace=""):
    """Game joints that may carry translation animation. Every other bone is rotation only."""
    attr = rig_info(namespace) + ".translateBones"
    ns = _ns(namespace)
    return [ns + cmds.getAttr("%s[%d]" % (attr, i)) for i in range(cmds.getAttr(attr, size=True))]


def weapon_rest(namespace=""):
    """Active weapon rest of a rig: "ThirdPerson" or "FirstPerson"."""
    info = rig_info(namespace)
    names = cmds.getAttr(info + ".weaponRestNames").split(":")
    return names[cmds.getAttr(_ns(namespace) + cmds.getAttr(info + ".weaponRestAttr"))]


# --------------------------------------------------------------------------- view

def view_table(namespace=""):
    """fo4RigInfo.view: view control, camera, mesh mode names."""
    return _table("view", namespace)


def set_mesh_mode(mode, namespace=""):
    """Set the view control's meshMode by label or index. Human: ThirdPerson, FirstPerson, HeadHidden, Hidden. Power
    armor: FullArmor, FrameOnly, FullArmorJetpack, FirstPerson, Hidden, HelmetHidden (2.2.1-pa, appended as index 5).
    The names come from the rig (fo4RigInfo.view), so a rig with more modes needs no change here."""
    v = view_table(namespace)
    index = v["mesh_modes"].index(mode) if isinstance(mode, str) else int(mode)
    cmds.setAttr("%s%s.meshMode" % (_ns(namespace), v["control"]), index)
    return v["mesh_modes"][index]


def mesh_visibility(namespace=""):
    """fo4RigInfo.meshVisibility (rig 1.2.0): plugs of every mesh switch, without namespace.

    Keys: control, meshMode, meshModeNames, bodyMesh (View_M proxy), bodyMeshSource (Main),
    bodyMeshNames, pipboy, pipboyNames, pipboyDefault, pipboyMeshes, pipboyBone. Older rigs
    have no table; the fallback gives meshMode and Main.bodyMesh only.
    """
    try:
        return _table("meshVisibility", namespace)
    except Exception:
        v = view_table(namespace)
        return {"control": v["control"], "meshMode": v["control"] + ".meshMode", "meshModeNames": v["mesh_modes"],
                "bodyMesh": "Main.bodyMesh", "bodyMeshSource": "Main.bodyMesh"}


def set_hair(shown=True, namespace=""):
    """Show or hide the default hair (View_M.hair, rig 1.3.0). meshMode and bodyMesh still apply."""
    plug = mesh_visibility(namespace).get("hair")
    if not plug:
        raise RuntimeError("this rig has no hair switch (rig older than 1.3.0, or the power armor rig)")
    cmds.setAttr(_ns(namespace) + plug, 1 if shown else 0)
    return _ns(namespace) + plug


def _enum_switch(plug, names, value):
    if isinstance(value, str):
        if value not in names:
            raise ValueError("%r is not one of %s" % (value, ", ".join(names)))
        value = names.index(value)
    if not 0 <= int(value) < len(names):
        raise ValueError("%r is out of range 0..%d" % (value, len(names) - 1))
    cmds.setAttr(plug, int(value))
    return names[int(value)]


def set_outfit(outfit="Vault111", namespace=""):
    """Pick the outfit (View_M.outfit, rig 1.4.0): a name ("None", "Vault111") or its index. The outfit
    replaces the body meshes of the slots it covers, as in game; bodyMesh, meshMode, hair and pipboy still
    apply. Returns the outfit name now shown."""
    t = mesh_visibility(namespace)
    if not t.get("outfit"):
        raise RuntimeError("this rig has no outfit switch (rig older than 1.4.0, or the power armor rig)")
    return _enum_switch(_ns(namespace) + t["outfit"], t["outfitNames"], outfit)


def set_hair_color(colour="JetBlack", namespace=""):
    """Pick the hair colour (View_M.hairColor, rig 1.4.0): a vanilla hair colour name (HairColor13JetBlack is
    "JetBlack") or its index; the game's palette row of that colour form. Returns the name now shown."""
    t = mesh_visibility(namespace)
    if not t.get("hairColor"):
        raise RuntimeError("this rig has no hair colour switch (rig older than 1.4.0, or the power armor rig)")
    return _enum_switch(_ns(namespace) + t["hairColor"], t["hairColorNames"], colour)


def set_anim_object_controls(shown=True, namespace=""):
    """Show or hide the AnimObject control curves (View_M.animObjectControls, rig 1.4.0 and 1.3.0-pa). The
    controls stay selectable and keyed; props and the game joints are not affected. Returns the plug."""
    v = view_table(namespace)
    rec = v.get("anim_object_controls")
    if not rec:
        raise RuntimeError("this rig has no AnimObject control switch (rig older than 1.4.0 / 1.3.0-pa)")
    cmds.setAttr(_ns(namespace) + rec["attr"], 1 if shown else 0)
    return _ns(namespace) + rec["attr"]


def set_cam_target_control(shown=False, namespace=""):
    """Show or hide the CamTarget control's curve (View_M.camTargetControl, rig 2.2.0 and 2.2.0-pa; hidden by default).
    The control stays selectable and keyed, and the CamTarget game joint still follows it. Returns the plug."""
    v = view_table(namespace)
    rec = v.get("cam_target_control")
    if not rec:
        raise RuntimeError("this rig has no CamTarget control switch (rig older than 2.2.0 / 2.2.0-pa)")
    cmds.setAttr(_ns(namespace) + rec["attr"], 1 if shown else 0)
    return _ns(namespace) + rec["attr"]


def mesh_sources(namespace=""):
    """fo4RigInfo.meshSources (rig 1.3.0, power armor 1.2.0-pa): per display mesh (name without
    namespace) its source NIF ("nif" data path, "nifSource" the build's file), "shapes" in face
    order, "faceOrder" rows {shape, first_face, faces, material, textures}, "parent", "meshGroup"
    and, for head parts, "headPart" (HDPT EditorID). Texture paths are relative to the rig folder.
    Empty on rigs built before the table existed."""
    return _optional_table("meshSources", namespace)


def as_picker_info(namespace=""):
    """fo4RigInfo.asPicker (rig 1.3.0): the embedded AdvancedSkeleton picker tabs, the FO4 controls
    on the rig's own tab, and the Selector page file (relative to the rig folder). Empty on rigs built
    before it existed."""
    return _optional_table("asPicker", namespace)


def set_rig_root(folder=None):
    """Set FO4RIG_ROOT for this Maya session (rig 1.3.0; see tools/fo4rig_root.py). Returns the folder."""
    return _sibling("fo4rig_root").set_for_session(folder)


def repair_rig_references(folder=None):
    """Load FO4 rig references that did not resolve, keeping their edits (tools/fo4rig_root.py)."""
    return _sibling("fo4rig_root").repair_rig_references(folder)


def viewport_settings():
    """Viewport 2.0 settings the textured rig needs in the open scene (alpha cut prepass for the
    cut-out hair and eyelashes). The rig and final scenes carry them already."""
    return _sibling("fo4rig_textures").viewport_settings()


def set_pipboy(shown=True, namespace=""):
    """Show or hide the Pip-Boy meshes (View_M.pipboy). meshMode still picks which model shows."""
    plug = mesh_visibility(namespace).get("pipboy")
    if not plug:
        raise RuntimeError("this rig has no Pip-Boy switch (rig older than 1.2.0, or the power armor rig)")
    cmds.setAttr(_ns(namespace) + plug, 1 if shown else 0)
    return _ns(namespace) + plug


# --------------------------------------------------------------------------- AdvancedSkeleton wrappers

def _as_source():
    import maya.mel as mel
    if not mel.eval('exists "asMirror"'):
        mel.eval('source "%s";' % _sibling("fo4rig_aspath").as_mel())      # wherever this computer has it
    return mel


def install_as_mirror_fix(quiet=False):
    """Make AdvancedSkeleton's own Mirror (every AS entry point) right on FO4 rigs with game control axes, without
    touching AS's files (tools/fo4rig_as_mirror.py): wraps AS's asMirror for the session and re-wraps it whenever
    AS defines it again. Other AS rigs get AS's exact result. Call once per Maya session (the F4 Toolkit does at
    start). Returns the state dict."""
    import importlib
    import os
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.append(here)
    m = importlib.import_module("fo4rig_as_mirror")
    return m.install(quiet=quiet)


def install_as_fixes(quiet=False):
    """Every runtime fix the FO4 rigs need in AdvancedSkeleton (rig 2.1.0: only the Mirror wrapper; the joint-based IK
    controls need none, AS's FK/IK switch aligns them unchanged). Same as install_as_mirror_fix()."""
    return install_as_mirror_fix(quiet=quiet)


def as_mirror_fix_state():
    """State of the AS Mirror wrapper: installed, wrapping, as_file, disabled (reason), last_corrected."""
    import sys
    m = sys.modules.get("fo4rig_as_mirror")
    return m.state() if m else {"installed": False, "wrapping": False, "as_file": None, "disabled": None,
                                "last_corrected": 0}


def control_axes(namespace=""):
    """fo4RigInfo.controlAxes (rig 2.0.0, 2.0.0-pa): per control the game joint, class, rest offset, rotate
    orders and mirror rule, plus "left" ("game" or "as_mirror"). None on older rigs."""
    info = rig_info(namespace)
    if not cmds.objExists(info) or not cmds.attributeQuery("controlAxes", node=info, exists=True):
        return None
    return json.loads(cmds.getAttr(info + ".controlAxes"))


def axes_mirror_rules(namespace=""):
    """{control (with namespace): rotate signs} for the controls whose mirror is not AS's channel rule
    (rig 2.0.0 with control_axes_left "game": FK limb and finger pairs, (-1, -1, 1)). Empty otherwise."""
    rec = control_axes(namespace)
    if not rec:
        return {}
    ns = _ns(namespace)
    return {ns + c: r["mirror"]["rotate"] for c, r in rec["controls"].items()
            if isinstance(r.get("mirror"), dict) and cmds.objExists(ns + c)}


def _plug_curves(plug):
    """[(layer or None, animCurve, weight, mode)] driving plug: the base curve first, then each animation layer's
    curve in layer order. mode is "add" or "override"."""
    node, attr = plug.split(".", 1)
    long_plug = "%s.%s" % (node, cmds.attributeQuery(attr, node=node, longName=True))

    def member(layer):
        attrs = cmds.animLayer(layer, q=True, attribute=True) or []
        return long_plug in attrs or plug in attrs
    layers = [l for l in (cmds.ls(type="animLayer") or []) if l != "BaseAnimation" and member(l)]
    out = []
    if layers or cmds.objExists("BaseAnimation"):
        base = cmds.animLayer("BaseAnimation", q=True, findCurveForPlug=plug) if cmds.objExists("BaseAnimation") else None
        if base:
            out.append((None, base[0], 1.0, "add"))
        for l in layers:
            c = cmds.animLayer(l, q=True, findCurveForPlug=plug)
            if c:
                mode = "override" if cmds.animLayer(l, q=True, override=True) else "add"
                out.append((l, c[0], cmds.animLayer(l, q=True, weight=True), mode))
        if out:
            return out
    c = cmds.listConnections(plug, source=True, destination=False, type="animCurve") or []
    return [(None, c[0], 1.0, "add")] if c else []


def _eval_curve(curve, t):
    return cmds.keyframe(curve, q=True, eval=True, time=(t, t))[0]


AXES_SOURCES = ("1.3.0", "1.4.0", "2.0.0")


def _rows_matrix(o):
    return om.MMatrix([o[0][0], o[0][1], o[0][2], 0, o[1][0], o[1][1], o[1][2], 0, o[2][0], o[2][1], o[2][2], 0, 0, 0, 0, 1])


def _is_identity(m, tol=1e-9):
    ident = om.MMatrix()
    return all(abs(m.getElement(i, k) - ident.getElement(i, k)) < tol for i in range(4) for k in range(4))


def _version_tuple(v):
    """(major, minor, patch) of "1.4.0" or "2.0.0-pa", or None."""
    import re
    nums = re.findall(r"\d+", str(v or "").split("-")[0])
    return tuple(int(n) for n in (nums + ["0", "0"])[:3]) if nums else None


def _axes_source(record, source, current=None):
    """The frame set animation made on rig `source` has: "as" (AdvancedSkeleton's, every rig before 2.0.0), "2.0.0",
    or "same" (this rig's own: nothing to convert). source None means a rig before 2.0.0 (the 2.0.0 default)."""
    if source is None:
        return "as"
    v = _version_tuple(source)
    if v is None:
        raise RuntimeError("convert_scene_axes: source must be a rig version such as %s, got %r"
                           % (", ".join(AXES_SOURCES), source))
    cur = _version_tuple(record.get("axesVersion") or current)
    if cur is not None and v >= cur:
        return "same"
    if v < (2, 0, 0):
        return "as"
    if v[:2] == (2, 0):
        return "2.0.0"
    raise RuntimeError("convert_scene_axes: no frames recorded for rig %r (this rig: %s)" % (source, current))


def axes_conversion(record, source=None, current=None):
    """Per control (rotation matrix M, translation matrix T) that turn channel values made on rig version `source`
    into this rig's: L_new = M * L_old * inverse(M), t_new = t_old * T (row vectors). source None or any version
    before 2.0.0 ("1.3.0", "1.4.0", "1.4.0-pa"): AdvancedSkeleton's frames; "2.0.0" ("2.0.0-pa"): the frames rig
    2.0.0 had (per control "frames"["2.0.0"] where they differ from this rig's, else this rig's own); this rig's
    version or later: nothing. current: this rig's version when the record has no "axesVersion". Controls with
    nothing to convert (both identity) and twist rings (their offset is a roll about X, rx keeps its meaning) are
    left out."""
    src = _axes_source(record, source, current)
    if src == "same":
        return {}
    src = "1.4.0" if src == "as" else src
    out = {}
    for c, r in record["controls"].items():
        if r["class"] == "twist ring":
            continue
        o_r = _rows_matrix(r["offset"])
        o_t = _rows_matrix(r.get("translateOffset", r["offset"]))
        if src == "1.4.0":
            s_r = s_t = om.MMatrix()
        else:
            fr = (r.get("frames") or {}).get("2.0.0")
            s_r = _rows_matrix(fr["rotate"]) if fr else o_r
            s_t = _rows_matrix(fr["translate"]) if fr else o_t
        m = o_r * s_r.inverse()
        t = s_t * o_t.inverse()
        if _is_identity(m) and _is_identity(t):
            continue
        out[c] = (m, t)
    return out


def _rig_version(namespace=""):
    info = rig_info(namespace)
    if cmds.objExists(info) and cmds.attributeQuery("rigVersion", node=info, exists=True):
        return cmds.getAttr(info + ".rigVersion")
    return None


def needs_axes_conversion(old_version, namespace="", details=False):
    """Whether animation keyed on rig `old_version` needs fo4_rig_tools.convert_scene_axes for this rig (the F4
    Toolkit asks this before it offers "Convert scene to rig axes"). Returns a bool; with details=True returns
    (bool, {"classes": [...], "controls": [...]}) naming what changes (from 2.0.0 on rig 2.1.0: class "IK", the IK
    hand and foot controls and their IKExtra controls). False on a rig without fo4RigInfo.controlAxes."""
    rec = control_axes(namespace)
    table = axes_conversion(rec, old_version, _rig_version(namespace)) if rec else {}
    needed = bool(table)
    if details:
        return needed, {"classes": sorted(set(rec["controls"][c]["class"] for c in table)) if table else [],
                        "controls": sorted(table)}
    return needed


axes_conversion_needed = needs_axes_conversion


def scene_animated_version(namespace=""):
    """The rig version the F4 Toolkit recorded for this character's animation (node fo4ToolkitScene, attribute
    animatedRigVersions: JSON {namespace: version}), or None."""
    node, attr = "fo4ToolkitScene", "animatedRigVersions"
    if not (cmds.objExists(node) and cmds.attributeQuery(attr, node=node, exists=True)):
        return None
    try:
        data = json.loads(cmds.getAttr(node + "." + attr) or "{}")
    except Exception:
        return None
    return data.get(_ns(namespace).rstrip(":")) if isinstance(data, dict) else None


def convert_scene_axes(namespace="", controls=None, log=None, tangents=True, source=None, force=False):
    """Re-key animation made on an older rig for this rig's control axes (fo4RigInfo.controlAxes): the game joints
    keep their pose. Run it once, after the scene's rig reference points at the new rig.

    source: the rig version the animation was made on: any version before 2.0.0 ("1.3.0", "1.4.0", "1.4.0-pa":
    AdvancedSkeleton's axes) or "2.0.0" / "2.0.0-pa" (game axes; on rig 2.1.0 only the IK hand and foot controls and
    their IKExtra controls change: their translate channels became world X, Y, Z); this rig's version converts
    nothing. Default: the version the F4 Toolkit stamped on node fo4ToolkitScene (animatedRigVersions) for this
    namespace, else a rig before 2.0.0 (the 2.0.0 behaviour). The scene records the conversion in its fileInfo
    (fo4ConvertAxes); converting the same namespace again for the same rig version raises unless force.

    Per control (fo4_rig_tools.axes_conversion): the rotation channels become L_new = M * L_old * inverse(M) in the
    control's rotate order (the same turn of the joint), translation channels t_new = t_old * T, where M and T
    come from the control's rotate and translate frames on both rigs. Twist rings are left alone (their offset is
    a roll about X).
    Keys are written at every key time of any of the control's rotate (and translate) curves; missing keys on the
    other channels are inserted first (shape kept). Tangents follow the converted curve: in and out slopes from
    one-sided differences of the converted motion (stepped tangents stay stepped). Animation layers: the base
    layer is converted from its own values; each layer above it gets conv(old total through it) minus
    conv(old total below it) at its own keys (additive, component rotation), override layers are converted from
    their own values. Space switch attributes and every other channel are left alone.
    Returns {"controls": n, "curves": n, "keys": n}."""
    log = log or (lambda m: None)
    rec = control_axes(namespace)
    if not rec:
        raise RuntimeError("this rig has no fo4RigInfo.controlAxes (rig older than 2.0.0)")
    ns = _ns(namespace)
    info = rig_info(namespace)
    version = cmds.getAttr(info + ".rigVersion") if cmds.attributeQuery("rigVersion", node=info, exists=True) else "?"
    mark_key = "fo4ConvertAxes" + (("_" + ns.rstrip(":").replace(":", "_")) if ns else "")
    done = cmds.fileInfo(mark_key, query=True) or []
    source_from = "argument"
    if source is None:
        source = scene_animated_version(namespace)
        source_from = "fo4ToolkitScene.animatedRigVersions" if source else "default (a rig before 2.0.0)"
    conv_table = axes_conversion(rec, source, version)
    if conv_table and done and done[0].endswith("->" + str(version)) and not force:
        raise RuntimeError("convert_scene_axes: this scene's namespace %r was already converted for rig %s (%s); "
                           "pass force=True to convert again" % (namespace, version, done[0]))
    order_names = ("xyz", "yzx", "zxy", "xzy", "yxz", "zyx")
    stats = {"controls": 0, "curves": 0, "keys": 0, "source": source or "1.4.0", "source_from": source_from,
             "rig": version}
    h = 1.0 / 16.0
    for c, r in sorted(rec["controls"].items()):
        if controls and c not in controls:
            continue
        node = ns + c
        if not cmds.objExists(node) or c not in conv_table:
            continue
        om_o, tmat = conv_table[c]
        oinv = om_o.inverse()
        order = cmds.getAttr(node + ".rotateOrder")
        rot_plugs = [node + ".r" + a for a in "xyz"]
        tr_plugs = [node + ".t" + a for a in "xyz"]
        groups = ([("r", rot_plugs)] if not _is_identity(om_o) else []) + \
            ([("t", tr_plugs)] if not _is_identity(tmat) else [])
        touched = False
        for kind, plugs in groups:
            curves = {p: _plug_curves(p) for p in plugs}
            if not any(curves.values()):
                continue
            touched = True
            # Layer stack per channel: index 0 base. Every channel gets the same stack entries (insert keys).
            stack_ids = sorted(set((l or "") for p in plugs for (l, _c, _w, _m) in curves[p]), key=lambda x: (x != "", x))
            t0 = min(t for p in plugs for (_l, cv, _w, _m) in curves[p] for t in (cmds.keyframe(cv, q=True, timeChange=True) or [0.0]))
            for p in plugs:
                have = {(l or "") for (l, _c, _w, _m) in curves[p]}
                for lid in stack_ids:
                    if lid not in have:
                        if lid:
                            cmds.animLayer(lid, edit=True, attribute=p)
                            cmds.setKeyframe(p, animLayer=lid, time=t0, value=0.0)
                        elif cmds.objExists("BaseAnimation"):
                            cmds.setKeyframe(p, animLayer="BaseAnimation", time=t0, value=cmds.getAttr(p, time=t0))
                        else:
                            cmds.setKeyframe(p, time=t0, value=cmds.getAttr(p, time=t0))
                curves[p] = _plug_curves(p)

            def entry(p, lid):
                found = [e for e in curves[p] if (e[0] or "") == lid]
                if not found:
                    raise RuntimeError("convert_scene_axes: %s has no curve on layer %r (curves %r)" % (p, lid or "base", curves[p]))
                return found[0]

            def own(t, lid):
                return [_eval_curve(entry(p, lid)[1], t) for p in plugs]

            def total(t, upto):
                """Old channel values with the layers 0..upto composed."""
                vals = []
                for p in plugs:
                    v = 0.0
                    for k, lid in enumerate(stack_ids[:upto + 1]):
                        _l, cv, w, mode = entry(p, lid)
                        x = _eval_curve(cv, t)
                        v = x if (k == 0 or mode == "override") else v + w * x
                    vals.append(v)
                return vals

            def conv(vals, prev=None):
                if kind == "r":
                    e = om.MEulerRotation([math.radians(v) for v in vals], order)
                    m = om_o * e.asMatrix() * oinv
                    ne = om.MTransformationMatrix(m).rotation().reorder(order)
                    if prev is not None:
                        ne.setToClosestSolution(om.MEulerRotation([math.radians(v) for v in prev], order))
                    return [math.degrees(x) for x in (ne.x, ne.y, ne.z)]
                v = om.MVector(*vals) * tmat
                return [v.x, v.y, v.z]

            import maya.api.OpenMayaAnim as oma
            # Key times per layer (missing keys inserted, shape kept), then every old value needed, read before
            # anything is written: the layers above the base are converted against the new curves below them.
            layer_times = {}
            for k, lid in enumerate(stack_ids):
                times = sorted(set(t for p in plugs for t in (cmds.keyframe(entry(p, lid)[1], q=True, timeChange=True) or [])))
                for p in plugs:
                    fn = oma.MFnAnimCurve(om.MSelectionList().add(entry(p, lid)[1]).getDependNode(0))
                    for t in times:
                        mt = om.MTime(t, om.MTime.uiUnit())
                        if fn.find(mt) is None:
                            fn.insertKey(mt)
                layer_times[lid] = times
            old_cache = {}
            for k, lid in enumerate(stack_ids):
                mode = entry(plugs[0], lid)[3]
                lt = layer_times[lid]
                frames = set(lt) | (set(float(f) for f in range(int(math.ceil(lt[0])), int(math.floor(lt[-1])) + 1)) if lt else set())
                for t in frames:
                    for tt in (t - h, t, t + h):
                        old_cache[(k, tt)] = own(tt, lid) if (k == 0 or mode == "override") else total(tt, k)

            def new_below(tt, k):
                """New channel values of the layers under k, composed (curves already rewritten)."""
                return total(tt, k - 1)

            for k, lid in enumerate(stack_ids):
                _l, _cv, w, mode = entry(plugs[0], lid)
                plain = k == 0 or mode == "override"
                times = layer_times[lid]

                def at(tt, hint):
                    top = conv(old_cache[(k, tt)], hint)
                    if plain:
                        return top, top
                    below = new_below(tt, k)
                    if kind == "r":                 # keep the layer value near zero (Euler branch of the sum)
                        top_e = om.MEulerRotation([math.radians(v) for v in top], order)
                        top_e.setToClosestSolution(om.MEulerRotation([math.radians(v) for v in below], order))
                        top = [math.degrees(x) for x in (top_e.x, top_e.y, top_e.z)]
                    return [(a_ - b_) / (w or 1.0) for a_, b_ in zip(top, below)], top

                rows, hint = {}, None
                for t in times:
                    centre, top = at(t, hint)
                    rows[t] = centre
                    rows[t - h] = at(t - h, top)[0]
                    rows[t + h] = at(t + h, top)[0]
                    hint = top
                # A stepped key on any channel steps all three (the converted channels mix the old ones).
                stepped = set(t for p in plugs for t in times
                              if (cmds.keyTangent(entry(p, lid)[1], q=True, time=(t, t), outTangentType=True) or [""])[0] == "step")
                for p in plugs:
                    for t in stepped:
                        cmds.keyTangent(entry(p, lid)[1], edit=True, time=(t, t), outTangentType="step")
                for i, p in enumerate(plugs):
                    cv = entry(p, lid)[1]
                    for t in times:
                        cmds.keyframe(cv, edit=True, time=(t, t), valueChange=rows[t][i], absolute=True)
                        stats["keys"] += 1
                    for t in (times if tangents else []):
                        out_type = cmds.keyTangent(cv, q=True, time=(t, t), outTangentType=True)[0]
                        if out_type == "step":
                            continue
                        # Tangent angles are atan of the slope in UI units per frame (Maya's graph editor angle).
                        sin = (rows[t][i] - rows[t - h][i]) / h
                        sout = (rows[t + h][i] - rows[t][i]) / h
                        cmds.keyTangent(cv, edit=True, time=(t, t), lock=False)
                        cmds.keyTangent(cv, edit=True, time=(t, t), inAngle=math.degrees(math.atan(sin)),
                                        outAngle=math.degrees(math.atan(sout)))
                    stats["curves"] += 1
                # Euler curves between keys do not follow the converted motion when the offset is large: where a
                # whole frame between keys is off by more than the tolerance, a key goes there (adaptive, once).
                tol = 0.05 if kind == "r" else 0.01
                fns = [oma.MFnAnimCurve(om.MSelectionList().add(entry(p, lid)[1]).getDependNode(0)) for p in plugs]
                added = []
                prev_t = None
                for f in sorted(t for (kk, t) in old_cache if kk == k and float(t).is_integer()):
                    if f in times or (prev_t is not None and prev_t in stepped):
                        prev_t = f if f in times else prev_t
                        continue
                    cur = [_eval_curve(entry(p, lid)[1], f) for p in plugs]
                    want = at(f, cur)[0]
                    if max(abs(a_ - b_) for a_, b_ in zip(cur, want)) > tol:
                        added.append((f, want))
                for f, want in added:
                    for i, p in enumerate(plugs):
                        fn = fns[i]
                        val = math.radians(want[i]) if kind == "r" else want[i]
                        fn.addKey(om.MTime(f, om.MTime.uiUnit()), val, oma.MFnAnimCurve.kTangentAuto, oma.MFnAnimCurve.kTangentAuto)
                for f, want in added:
                    lo = at(f - h, want)[0]
                    hi = at(f + h, want)[0]
                    for i, p in enumerate(plugs):
                        cv = entry(p, lid)[1]
                        cmds.keyTangent(cv, edit=True, time=(f, f), inAngle=math.degrees(math.atan((want[i] - lo[i]) / h)),
                                        outAngle=math.degrees(math.atan((hi[i] - want[i]) / h)))
                stats["keys"] += len(added) * len(plugs)
                stats.setdefault("keys_added", 0)
                stats["keys_added"] += len(added) * len(plugs)
        if touched:
            stats["controls"] += 1
            log("converted %s" % c)
    if not controls:
        if conv_table:
            cmds.fileInfo(mark_key, "%s->%s" % (source or "1.4.0", version))
    return stats


# --------------------------------------------------------------------------- IK control spaces (rig 2.2.0)

_LOOP_NAMES = {"Weapon_R": "the weapon", "IKArm_R": "the right hand", "IKArm_L": "the left hand"}


def space_loop(namespace="", overrides=None, time=None, table=None):
    """Rig 2.2.2: the loop of controls that follow each other with the current spaces (at `time`, else now), with
    `overrides` ({bare control: space label}) applied, as a list [control, followed control, ...] closing on the
    first; None when there is none. Edges come from the table's cycleGuard ({space label: control it follows})."""
    ns = _ns(namespace) if namespace and not namespace.endswith(":") else (namespace or "")
    table = table if table is not None else space_table(ns)
    overrides = overrides or {}
    follows = {}
    for c, e in table.items():
        guard = e.get("cycleGuard") or {}
        if not guard:
            continue
        if c in overrides:
            lab = overrides[c]
        else:
            v = cmds.getAttr(ns + e["plug"]) if time is None else cmds.getAttr(ns + e["plug"], time=time)
            lab = e["spaces"][int(round(v))]
        if guard.get(lab):
            follows[c] = guard[lab]
    for start in sorted(overrides) + sorted(follows):
        path, c = [start], follows.get(start)
        while c is not None and c not in path:
            path.append(c)
            c = follows.get(c)
        if c is not None and c == start:
            return path
    return None


def describe_space_loop(loop, changed=None, time=None):
    """A sentence for a refused loop: "the weapon follows the right hand, so the right hand cannot follow the weapon:
    switch the weapon to COG or World first, or use weapon_drives_hands / hands_drive_weapon"."""
    name = lambda c: _LOOP_NAMES.get(c, c)
    changed = changed or loop[0]
    i = loop.index(changed)
    order = loop[i:] + loop[:i]                     # changed -> ... -> back to changed
    rest = order[1:]
    chain = ", ".join("%s follows %s" % (name(a), name(b)) for a, b in zip(rest, rest[1:] + [changed]))
    first = rest[0]
    hint = "switch %s to COG or World first" % name(rest[-1])
    if "Weapon_R" in loop:
        hint += ", or use weapon_drives_hands / hands_drive_weapon, which switch both in the right order"
    return "%s%s, so %s cannot follow %s: %s." % ("at frame %g " % time if time is not None else "", chain,
                                                   name(changed), name(first), hint)


def ik_space_entries(namespace=""):
    """The space table entries of the IK hand and foot controls (kind "ik"), keyed by bare control name."""
    return {k: v for k, v in space_table(namespace).items() if v.get("kind") == "ik"}


def _ik_sub(ns, c):
    subs = [k for k in cmds.listRelatives(ns + c, children=True, type="transform") or [] if bare(k).startswith("IKSub")]
    return subs[0] if len(subs) == 1 else None


def ik_space_snapshot(namespace=""):
    """Mirror fix for 2.2.2 rigs (tools only): what the mirror's post step needs from before the mirror: the world matrices and space values of every
    IK hand and foot control, their IKSub controls, the poles, and the weapon control with its parts:
    {control: matrix, "sub:" + control: matrix, "space:" + control: index}."""
    ns = _ns(namespace)
    out = {}
    table = space_table(namespace)
    for c, e in ik_space_entries(namespace).items():
        out[c] = list(cmds.getAttr(ns + c + ".worldMatrix[0]"))
        out["space:" + c] = int(round(cmds.getAttr(ns + e["plug"])))
        s = _ik_sub(ns, c)
        if s:
            out["sub:" + c] = list(cmds.getAttr(ns + bare(s) + ".worldMatrix[0]"))
    for p in ("PoleArm_L", "PoleArm_R", "PoleLeg_L", "PoleLeg_R"):
        if cmds.objExists(ns + p):
            out[p] = list(cmds.getAttr(ns + p + ".worldMatrix[0]"))
    for c in _weapon_and_parts(table):
        if cmds.objExists(ns + c):
            out[c] = list(cmds.getAttr(ns + c + ".worldMatrix[0]"))
            out["space:" + c] = int(round(cmds.getAttr(ns + table[c]["plug"])))
    return out


def _weapon_and_parts(table):
    """Weapon_R, then the weapon part controls (those whose default space is Weapon)."""
    out = ["Weapon_R"] if "Weapon_R" in table else []
    out += sorted(c for c, e in table.items() if e.get("defaultName") == "Weapon" and e.get("kind") != "ik")
    return out


def _as_mirror_world(world, namespace="", axis=0):
    """What AS's Mirror (Main space, X axis) gives an IK control: the source's world inside a flip group at Main with
    scale X -1, the locator's own scale X -1 (row vectors: Sx * W * inverse(F) * Mx * F). `axis` picks the local axis
    whose sign flips (0 = X, AS's choice; the weapon parts use the axis that lies along the weapon's lateral axis), so
    the result is a proper rotation: the reflection of the source's position, the mirror image of its orientation."""
    f = om.MMatrix(cmds.getAttr(_ns(namespace) + "Main.worldMatrix[0]"))
    sx = om.MMatrix([-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])
    s = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
    s[axis * 5] = -1.0
    return om.MMatrix(s) * om.MMatrix(world) * f.inverse() * sx * f


# The weapon control's local X is its lateral axis (local Y the barrel, local Z up): Weapon_R in the vanilla rifle idle
# gripriflestraight\wpnidleready.hkx at frame 5 has Y along world +Z (forward) and Z along world +Y, on both rigs.
WEAPON_LATERAL_AXIS = 0


def resolve_space_cycles(namespace="", snapshot=None, side="R2L", key=True, only=None):
    """The mirror's post step for IK controls, poles and the weapon (mirror fix for 2.2.2 rigs; called by mirror_pose and by the AS
    Mirror wrapper after AS has run).

    AS's Mirror moves IK controls through a world-space flip group that assumes AS's follow setup, and it copies the
    space index. With the rig's space network that misplaces hands and feet whose space is not symmetric about the
    mirror plane (Weapon, the other hand, and COG once the COG turns). This step puts every control it handles at the
    world matrix the rule asks for, after AS, whatever AS did. Rules:
    - Single side (R2L, L2R): the destination limb takes the world mirror image of the source limb across Main's
      plane, in the destination's own space as it was before the mirror. The source limb keeps its world matrix (it
      can follow the destination, through the other hand's space). The weapon and its parts keep their world
      matrices, so a destination hand in Weapon space lands at the mirror image of the source hand, which is on the
      weapon only when the weapon itself lies symmetric to the plane.
    - Swap: the whole pose is mirrored. Each limb takes the mirror image of the other limb, with the other limb's
      space (RightHand and LeftHand exchanged). The weapon and its parts take their own mirror images (the weapon's
      lateral axis flips, WEAPON_LATERAL_AXIS), WeaponIKTargetL/R exchange, and a weapon held in a hand space goes to
      the other hand's space. A two handed hold stays on the weapon, held with the other hand.
    - A destination space that would close a loop goes to the destination's default space; the returned list says so.
      Neither rule normally produces one (single side keeps a loop free set of spaces, swap mirrors one).
    - Poles and IKSub controls follow the same rule as their limb. The handedness of a mirrored IK control is AS's
      (Sx * W * inverse(F) * Mx * F), which for these controls is the rest pose correspondence of the two sides.
    - key=True: each placed control's animated channels are keyed at the current frame where the value now differs
      from the curve, so the mirror stays when the time changes.
    - only: bare control names (AS's "selected only"): single side handles a destination whose source is listed,
      swap a pair when either side is listed, and the weapon when any weapon control is listed.
    `snapshot`: ik_space_snapshot before the mirror. Returns the changes."""
    ns = _ns(namespace)
    if not snapshot:
        return []
    table = space_table(namespace)
    ik = ik_space_entries(namespace)
    swap = side not in ("R2L", "L2R")
    dest_sfx = {"R2L": ("_L",), "L2R": ("_R",)}.get(side, ("_L", "_R"))
    sel = None if only is None else {bare(n) for n in only}

    def partner(c):
        return c[:-2] + ("_R" if c.endswith("_L") else "_L")

    def handled(c, group=()):
        """c (a destination) is handled: its source, or (swap) either side, or a member of its group is listed."""
        if sel is None:
            return True
        names = {partner(c)} | set(group) | ({c} if swap else set())
        return bool(names & sel)

    def is_dest(c):
        return c[-2:] in dest_sfx

    hand_swap = {"RightHand": "LeftHand", "LeftHand": "RightHand"}
    weapon = _weapon_and_parts(table)
    weapon = [c for c in weapon if c in snapshot]
    do_weapon = swap and bool(weapon) and (sel is None or bool(set(weapon) & sel))
    pole_of = {"PoleArm_L": "IKArm_L", "PoleArm_R": "IKArm_R", "PoleLeg_L": "IKLeg_L", "PoleLeg_R": "IKLeg_R"}
    ik_pole = {v: k for k, v in pole_of.items()}

    def ik_group(c):
        """Controls whose listing also hands c over: the source limb's pole (swap: c's own pole too)."""
        return (ik_pole.get(partner(c), ""),) + ((ik_pole.get(c, ""),) if swap else ())
    changed = []
    # 1. Spaces. Single side: every IK control gets its own pre-mirror space back (AS copied the source's index onto
    # the destination). Swap: each handled IK control takes its partner's pre-mirror space, the hands exchanged; a
    # weapon in a hand space goes to the other hand.
    for c, e in sorted(ik.items()):
        k, kp = "space:" + c, "space:" + partner(c)
        if k not in snapshot:
            continue
        if not swap or not handled(c, ik_group(c)) or kp not in snapshot:
            want_i = snapshot[k]
        else:
            lab = table[partner(c)]["spaces"][snapshot[kp]]
            lab = hand_swap.get(lab, lab)
            want_i = e["spaces"].index(lab) if lab in e["spaces"] else e["default"]
        if int(round(cmds.getAttr(ns + e["plug"]))) != want_i:
            cmds.setAttr(ns + e["plug"], want_i)
    for c in weapon:
        e, k = table[c], "space:" + c
        if k not in snapshot:
            continue
        lab = e["spaces"][snapshot[k]]
        new = hand_swap.get(lab, lab) if do_weapon else lab
        if int(round(cmds.getAttr(ns + e["plug"]))) != e["spaces"].index(new):
            cmds.setAttr(ns + e["plug"], e["spaces"].index(new))
        if new != lab:
            changed.append("%s.space %s -> %s" % (c, lab, new))
    # 2. Loops: the destination control in the loop goes to its default space.
    for _guard in range(4):
        loop = space_loop(namespace, table=table)
        if not loop:
            break
        d = [c for c in loop if c in ik and is_dest(c)] or [c for c in loop if c in ik]
        cmds.setAttr(ns + ik[d[0]]["plug"], ik[d[0]]["default"])
        changed.append("%s.space -> default %s (the mirrored spaces formed a loop)" % (d[0], ik[d[0]]["defaultName"]))
    # 3. Intended world matrices: the weapon first (the hands can follow it), then the IK controls, poles, IKSubs.
    want, order = {}, []
    if do_weapon:
        w0 = om.MMatrix(snapshot[weapon[0]])
        for c in weapon:
            src = c
            for a_, b_ in (("IKTargetL", "IKTargetR"), ("IKTargetR", "IKTargetL")):
                if a_ in c and c.replace(a_, b_) in snapshot:
                    src = c.replace(a_, b_)
                    break
            m = om.MMatrix(snapshot[src])
            if src == weapon[0]:
                axis = WEAPON_LATERAL_AXIS
            else:
                q = m * w0.inverse()            # the part in the weapon's frame: the local axis along the lateral one
                axis = max(range(3), key=lambda i: abs(q[i * 4 + WEAPON_LATERAL_AXIS]))
            want[c] = _as_mirror_world(m, namespace, axis)
            order.append(c)
    else:
        for c in weapon:                       # the weapon stays (AS may have touched a part)
            want[c] = om.MMatrix(snapshot[c])
            order.append(c)
    for c in sorted(ik):
        if c in snapshot and partner(c) in snapshot:
            mirrored = is_dest(c) and handled(c, ik_group(c))
            want[c] = _as_mirror_world(snapshot[partner(c)], namespace) if mirrored else om.MMatrix(snapshot[c])
            order.append(c)
    for p in sorted(pole_of):
        if p in snapshot and partner(p) in snapshot:
            mirrored = is_dest(p) and handled(p, (partner(pole_of[p]), pole_of[p]) if swap else (partner(pole_of[p]),))
            want[p] = _as_mirror_world(snapshot[partner(p)], namespace) if mirrored else om.MMatrix(snapshot[p])
            order.append(p)
    for c in sorted(ik):
        s = _ik_sub(ns, c)
        if s and "sub:" + c in snapshot and "sub:" + partner(c) in snapshot:
            mirrored = is_dest(c) and handled(c, ik_group(c))
            want[bare(s)] = _as_mirror_world(snapshot["sub:" + partner(c)], namespace) if mirrored \
                else om.MMatrix(snapshot["sub:" + c])
            order.append(bare(s))
    # 4. Place. Three passes: a control placed before the one it follows (a part before the weapon's hand, the weapon
    # before the hand holding it, a source hand before the destination it follows) is placed again once that one stands.
    for _pass in range(3):
        for n in order:
            cmds.xform(ns + n, worldSpace=True, matrix=list(want[n]))
    changed += order
    # 5. Keyed channels: key the mirrored values at the current frame.
    if key:
        changed += _key_changed([ns + n for n in order])
    return changed


MIRROR_KEY_CHANNELS = ("tx", "ty", "tz", "rx", "ry", "rz", "twistOffset", "space")


def keyed_controls(namespace=""):
    """ControlSet members with at least one keyed channel among MIRROR_KEY_CHANNELS (for key_changed_channels)."""
    ns = _ns(namespace)
    out = set()
    if not cmds.objExists(ns + "ControlSet"):
        return out
    for c in cmds.sets(ns + "ControlSet", q=True) or []:
        for a in MIRROR_KEY_CHANNELS:
            if cmds.attributeQuery(a, node=c, exists=True) and cmds.keyframe("%s.%s" % (c, a), query=True, keyframeCount=True):
                out.add(c)
                break
    return out


def key_changed_channels(controls):
    """Key, at the current frame, every keyed MIRROR_KEY_CHANNELS channel of `controls` whose value differs from its
    curve there (a space key gets a stepped out tangent). Returns the plugs keyed."""
    t = cmds.currentTime(query=True)
    out = []
    for c in sorted(controls):
        if not cmds.objExists(c):
            continue
        for a in MIRROR_KEY_CHANNELS:
            plug = "%s.%s" % (c, a)
            if not cmds.attributeQuery(a, node=c, exists=True) or not cmds.keyframe(plug, query=True, keyframeCount=True):
                continue
            v = cmds.getAttr(plug)
            cv = (cmds.keyframe(plug, query=True, eval=True, time=(t, t)) or [v])[0]
            if abs(v - cv) > 1e-6:
                cmds.setKeyframe(plug, time=t, value=v)
                if a == "space":
                    cmds.keyTangent(plug, time=(t, t), outTangentType="step")
                out.append(plug)
    return out


def _key_changed(nodes):
    """Key every animated transform channel (and space proxy) of `nodes` whose value differs from its curve at the
    current frame. Returns the plugs keyed."""
    t = cmds.currentTime(query=True)
    out = []
    for n in sorted(set(nodes)):
        for a in ("tx", "ty", "tz", "rx", "ry", "rz", "space"):
            plug = "%s.%s" % (n, a)
            if not cmds.attributeQuery(a, node=n, exists=True) or not cmds.keyframe(plug, query=True, keyframeCount=True):
                continue
            v = cmds.getAttr(plug)
            cv = (cmds.keyframe(plug, query=True, eval=True, time=(t, t)) or [v])[0]
            if abs(v - cv) > 1e-6:
                cmds.setKeyframe(plug, time=t, value=v)
                if a == "space":
                    cmds.keyTangent(plug, time=(t, t), outTangentType="step")
                out.append(plug)
    return out


def weapon_drives_hands(namespace="", hands=("L", "R"), weapon_space="COG", frames=None):
    """Rig 2.2.2: the two-handed gun workflow in one step: animate the weapon, the hands ride it. Switches the weapon
    control (Weapon_R) out of hand space into `weapon_space` ("COG" or "World"), then the chosen IK hands ("L", "R")
    into "Weapon" space, each with the world transform kept (switch_space's match) on the current frame (frames=None)
    or on every frame of `frames`. The weapon goes first, so no step forms a loop. One undo chunk. Returns
    {control: new space}. The arms must be in IK for the hands to follow (in FK the IK spaces do nothing)."""
    if weapon_space not in ("COG", "World"):
        raise RuntimeError("weapon_drives_hands: weapon_space must be COG or World (the hands follow the weapon)")
    ns = _ns(namespace)
    out = {}
    cmds.undoInfo(openChunk=True, chunkName="fo4 weapon drives hands")
    try:
        out["Weapon_R"] = switch_space(ns + "Weapon_R", weapon_space, frames)
        for h in hands:
            c = "IKArm_" + h.upper()[0]
            out[c] = switch_space(ns + c, "Weapon", frames)
    finally:
        cmds.undoInfo(closeChunk=True)
    return out


def hands_drive_weapon(namespace="", weapon_space="RightHand", hands_space="COG", frames=None):
    """Rig 2.2.2: the inverse of weapon_drives_hands. Switches every IK hand that is in Weapon space to `hands_space`
    ("COG" or "World"), then the weapon to `weapon_space` ("RightHand" or "LeftHand"), world transforms kept, current
    frame or `frames`. Hands first, so no step forms a loop. One undo chunk. Returns {control: new space}."""
    if hands_space not in ("COG", "World"):
        raise RuntimeError("hands_drive_weapon: hands_space must be COG or World")
    ns = _ns(namespace)
    table = space_table(ns)
    out = {}
    cmds.undoInfo(openChunk=True, chunkName="fo4 hands drive weapon")
    try:
        for c in ("IKArm_L", "IKArm_R"):
            e = table.get(c)
            if e and "Weapon" in e["spaces"]:
                vals = [cmds.getAttr(ns + e["plug"], time=float(t)) for t in frames] if frames else \
                    [cmds.getAttr(ns + e["plug"])]
                if any(e["spaces"][int(round(v))] == "Weapon" for v in vals):
                    out[c] = switch_space(ns + c, hands_space, frames)
        out["Weapon_R"] = switch_space(ns + "Weapon_R", weapon_space, frames)
    finally:
        cmds.undoInfo(closeChunk=True)
    return out


def needs_space_conversion(old_version, namespace="", details=False):
    """Whether animation made on rig `old_version` needs convert_scene_spaces on this rig: rig 2.2.0 replaced AS's
    follow attributes of the IK hand and foot controls with spaces, and the IK hands' default changed from World (AS
    followMain 10) to COG. True for versions before 2.2.0 on a rig with IK spaces. details=True: (bool, controls).
    Scenes made on 2.2.x need nothing: rig 2.2.2 only appended the hands' Weapon space, so every stored index keeps
    its meaning."""
    ik = ik_space_entries(namespace)
    v = _version_tuple(old_version)
    needed = bool(ik) and v is not None and v < (2, 2, 0)
    return (needed, sorted(ik) if needed else []) if details else needed


def convert_scene_spaces(namespace="", log=None, source=None, frames=None, force=False):
    """Convert IK hand and foot animation made on a rig before 2.2.0 (AS follow attributes) for the space switches
    of rig 2.2.0, keeping the controls' world motion.

    Per IK control: with its follow attributes unkeyed at AS's default (followMain 10, others 0) the old behaviour is
    exactly the World space, so the space is set to World (static, no keys). Otherwise (follow attributes keyed or
    not at the default) the control's old world transform is read on every frame from AS's follow blendMatrix (still
    in the rig, now driving nothing), the space is keyed World on the first frame, and translate and rotate are keyed
    to that world transform on every frame of the range (frames, else the control's and the follow attributes' key
    range). Returns {"controls": {control: action}, "max_error": world matrix element error after keying}."""
    log = log or (lambda m: None)
    ns = _ns(namespace)
    ik = ik_space_entries(namespace)
    if not ik:
        raise RuntimeError("this rig has no IK control spaces (rig older than 2.2.0)")
    if source and _version_tuple(source) is not None and _version_tuple(source) >= (2, 2, 0):
        log("no conversion needed: the scene was made on rig %s, which already had the IK spaces (2.2.2 only appended "
            "the hands' Weapon space, so every stored index keeps its meaning)" % source)
        return {"controls": {}, "max_error": 0.0, "note": "no conversion needed for scenes made on 2.2.x"}
    mark = "fo4ConvertSpaces" + (("_" + ns.rstrip(":").replace(":", "_")) if ns else "")
    if (cmds.fileInfo(mark, query=True) or []) and not force:
        raise RuntimeError("convert_scene_spaces: namespace %r was converted already; pass force=True" % namespace)
    out, worst = {}, 0.0
    for c, e in sorted(ik.items()):
        node = ns + c
        follow = e.get("replacesFollow") or []
        keyed = {a: cmds.listConnections("%s.%s" % (node, a), source=True, destination=False, type="animCurve")
                 for a in follow}
        vals = {a: cmds.getAttr("%s.%s" % (node, a)) for a in follow}
        world_idx = e["spaces"].index("World")
        default_like = not any(keyed.values()) and abs(vals.get("followMain", 10.0) - 10.0) < 1e-9 and \
            all(abs(v) < 1e-9 for a, v in vals.items() if a != "followMain")
        if default_like:
            if cmds.keyframe(ns + e["plug"], query=True, keyframeCount=True):
                cmds.cutKey(ns + e["plug"], clear=True)
            cmds.setAttr(ns + e["plug"], world_idx)
            out[c] = "space World (AS default follow, exact)"
            continue
        blend = ns + e["asFollowBlend"] if e.get("asFollowBlend") else None
        off = ns + e["offset"]
        if not blend or not cmds.objExists(blend):
            out[c] = "skipped: AS follow blendMatrix not found"
            continue
        times = set()
        for a in ("tx", "ty", "tz", "rx", "ry", "rz") + tuple(follow):
            times.update(cmds.keyframe(node, attribute=a, query=True, timeChange=True) or [])
        rng = sorted(float(f) for f in frames) if frames else (
            [float(t) for t in range(int(math.floor(min(times))), int(math.ceil(max(times))) + 1)] if times else
            [cmds.currentTime(query=True)])
        parent = cmds.listRelatives(off, parent=True, fullPath=True)[0]
        old_world = {}
        for t in rng:
            cmds.currentTime(t)
            p = om.MMatrix(cmds.getAttr(parent + ".worldMatrix[0]"))
            loc = om.MMatrix(cmds.getAttr(off + ".matrix"))
            new_off = loc * om.MMatrix(cmds.getAttr(off + ".offsetParentMatrix")) * p
            old_off = loc * om.MMatrix(cmds.getAttr(blend + ".outputMatrix")) * p
            old_world[t] = om.MMatrix(cmds.getAttr(node + ".worldMatrix[0]")) * new_off.inverse() * old_off
        if cmds.keyframe(ns + e["plug"], query=True, keyframeCount=True):
            cmds.cutKey(ns + e["plug"], clear=True)
        cmds.setKeyframe(ns + e["plug"], time=rng[0], value=world_idx)
        cmds.keyTangent(ns + e["plug"], time=(rng[0], rng[0]), outTangentType="step")
        previous = cmds.getAttr(node + ".rotate")[0]
        for t in rng:
            cmds.currentTime(t)
            cmds.xform(node, worldSpace=True, matrix=list(old_world[t]))
            previous = _closest_euler(node, previous)
            cmds.setKeyframe(node, time=t, attribute=["tx", "ty", "tz", "rx", "ry", "rz"])
        for t in rng:
            cmds.currentTime(t)
            got = om.MMatrix(cmds.getAttr(node + ".worldMatrix[0]"))
            worst = max(worst, max(abs(got[i] - old_world[t][i]) for i in range(16)))
        out[c] = "baked to World over %d frames" % len(rng)
        log("%s: %s" % (c, out[c]))
    cmds.fileInfo(mark, "converted to rig spaces")
    return {"controls": out, "max_error": worst}


def _mirror_pose(side="R2L", namespace="", space="Main", selected_only=False):
    """AdvancedSkeleton's Mirror pose, plus the one fix the FO4 twist rings need.

    side: "R2L", "L2R" or "swap"; space: "Main", "World" or "RootX_M". Runs AS's asMirror with
    those options (the optionVars AS reads are put back afterwards), then corrects the twist
    rings' twistOffset: both arms' rings measure twist about the axis toward the hand, so a
    mirrored twist has the opposite sign, and AS copies custom attributes unchanged. AS
    already flips ring rotateX correctly. Everything else is AS's own result.
    """
    mel = _as_source()
    ns = _ns(namespace)
    opts = {"asMOSide": {"R2L": "asMOSideR2L", "L2R": "asMOSideL2R", "swap": "asMOSideFlip"}[side],
            "asMOSpace": {"Main": "asMOSpaceMain", "World": "asMOSpaceWorld", "RootX_M": "asMOSpaceCenter"}[space],
            "asMOAxis": "asMOAxisX", "asMOSelOnly": "asMOSelOnlySel" if selected_only else "asMOSelOnlyAll"}
    old = {k: (cmds.optionVar(q=k) if cmds.optionVar(exists=k) else None) for k in opts}
    sel = cmds.ls(selection=True)
    rings = [r for r in twist_rings(namespace)] if cmds.objExists(rig_info(namespace)) else []
    before = {r: cmds.getAttr(r + ".twistOffset") for r in rings if cmds.objExists(r + ".twistOffset")}
    # FO4 centre controls (RootMotion_M, AnimObjectA_M, CamTarget_M, ...): in swap mode AS
    # mirrors a _M control onto itself with its axis rule for AS controls (negate tz, rx, ry),
    # which is not the mirror for these controls, whose axes follow their game bones. Their
    # local matrices are kept here and, after AS, replaced by the reflection across the world
    # X plane expressed in each control's rest frame: L' = R L R with R = F Mx F^-1 (rotation
    # parts, row vectors), F the frame the control sits in with the centre controls at zero.
    centre = {}
    if side == "swap" and cmds.objExists(rig_info(namespace)):
        try:
            names = json.loads(cmds.getAttr(rig_info(namespace) + ".controlBoneMap"))
        except Exception:
            names = {}
        cands = [ns + c for c in sorted(names) if c.endswith("_M") and cmds.objExists(ns + c)
                 and (not selected_only or ns + c in sel)]
        chans = ("tx", "ty", "tz", "rx", "ry", "rz")
        vals = {n: {a: cmds.getAttr("%s.%s" % (n, a)) for a in chans} for n in cands}
        local = {n: om.MMatrix(cmds.getAttr(n + ".matrix")) for n in cands}
        free = {n: all(cmds.getAttr("%s.%s" % (n, a), settable=True) for a in chans) for n in cands}
        # Rig 2.2.8 / 2.2.6-pa: a centre control with a zero pose group (AnimObjectA_M, AnimObjectB_M, PelvisArmor_M)
        # holds part of its pose in that group. The reflection is taken in the frame the control has with its channels
        # AND its group at zero (the rig's rest, as before), applied to the whole pose (control x group), and the control
        # gets that pose less what its group holds; the group is left as it is. Without a group nothing below changes.
        groups = {n: g for n, g in _zero_pose_groups(namespace).items() if n in vals}
        gvals = {g: {a: cmds.getAttr("%s.%s" % (g, a)) for a in chans} for g in groups.values()}
        gmat = {n: _channels_matrix(gvals[g], cmds.getAttr(g + ".rotateOrder")) for n, g in groups.items()}
        for n, v in vals.items():
            for a in v:
                if cmds.getAttr("%s.%s" % (n, a), settable=True):
                    cmds.setAttr("%s.%s" % (n, a), 0.0)
        for g, v in gvals.items():
            for a in v:
                if cmds.getAttr("%s.%s" % (g, a), settable=True):
                    cmds.setAttr("%s.%s" % (g, a), 0.0)
        if gvals:
            cmds.dgdirty(list(gvals) + list(groups))
        mx = om.MMatrix([-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])
        for n in cands:
            if not free[n]:
                continue
            frame = om.MMatrix(cmds.getAttr(n + ".offsetParentMatrix")) * om.MMatrix(cmds.getAttr(n + ".parentMatrix[0]"))
            rot = om.MTransformationMatrix(frame).asRotateMatrix()
            refl = rot * mx * rot.inverse()
            if n in gmat:
                centre[n] = refl * (local[n] * gmat[n]) * refl * gmat[n].inverse()
            else:
                centre[n] = refl * local[n] * refl
        for g, v in gvals.items():
            for a, x in v.items():
                if cmds.getAttr("%s.%s" % (g, a), settable=True):
                    cmds.setAttr("%s.%s" % (g, a), x)
        if gvals:
            cmds.dgdirty(list(gvals) + list(groups))
        for n, v in vals.items():
            for a, x in v.items():
                if cmds.getAttr("%s.%s" % (n, a), settable=True):
                    cmds.setAttr("%s.%s" % (n, a), x)
    # Rig 2.0.0 with control_axes_left "game": FK limb and finger controls carry the game axes on both sides, so
    # the mirror of a right pose is (-rx, -ry, +rz) on the left (fo4RigInfo.controlAxes, "mirror" per control),
    # which AS's channel copy does not give. Source channels are kept here and the destination set after AS.
    rules = axes_mirror_rules(namespace)
    axes_src = {}
    for c, signs in rules.items():
        short = bare(c)
        other = c[:-2] + ("_L" if short.endswith("_R") else "_R")
        if other not in rules or (selected_only and c not in sel):
            continue
        if side == "swap" or (side == "R2L" and short.endswith("_R")) or (side == "L2R" and short.endswith("_L")):
            axes_src[other] = (c, [cmds.getAttr(c + ".r" + a) for a in "xyz"], signs)
    snap = ik_space_snapshot(namespace) if cmds.objExists(rig_info(namespace)) else {}
    try:
        for k, v in opts.items():
            cmds.optionVar(sv=(k, v))
        if not selected_only:
            cmds.select(ns + "Main", replace=True)
        mel.eval('asMirror "";')
    finally:
        for k, v in old.items():
            cmds.optionVar(remove=k) if v is None else cmds.optionVar(sv=(k, v))
        cmds.select(sel, replace=True) if sel else cmds.select(clear=True)
    # Rig 2.2.0: hand spaces that now follow each other (a cycle) are resolved on the destination side.
    if snap:
        resolve_space_cycles(namespace, snap, side, only=sel if selected_only else None)
    fixed = []
    for dest, (src, vals, signs) in axes_src.items():
        for a, v, sg in zip("xyz", vals, signs):
            plug = "%s.r%s" % (dest, a)
            if cmds.getAttr(plug, settable=True):
                cmds.setAttr(plug, v * sg)
        fixed.append(dest + ".rotate")
    for node, m in centre.items():
        tm = om.MTransformationMatrix(m)
        t = tm.translation(om.MSpace.kTransform)
        e = tm.rotation().reorder(cmds.getAttr(node + ".rotateOrder"))
        cmds.setAttr(node + ".translate", t.x, t.y, t.z)
        cmds.setAttr(node + ".rotate", math.degrees(e.x), math.degrees(e.y), math.degrees(e.z))
        fixed.append(node)
    for r, v0 in before.items():
        short = bare(r)
        if not (short.endswith("_R") or short.endswith("_L")):
            continue
        src = r[:-2] + ("_L" if short.endswith("_R") else "_R")
        if src not in before:
            continue
        is_dest = (side == "swap") or (side == "R2L" and short.endswith("_L")) or (side == "L2R" and short.endswith("_R"))
        if not is_dest:
            continue
        plug = r + ".twistOffset"
        if cmds.getAttr(plug, settable=True):
            cmds.setAttr(plug, -before[src])
            fixed.append(plug)
    return fixed


def mirror_pose(side="R2L", namespace="", space="Main", selected_only=False):
    """AdvancedSkeleton's Mirror pose with the rig's fixes (see _mirror_pose), as one undo step (mirror fix for 2.2.2 rigs). On a keyed
    rig every animated channel the mirror changed is keyed at the current frame, so the mirror stays when the time
    changes (AS alone sets the values and leaves the curves, which put them back on the next frame change).

    Rules for IK controls (resolve_space_cycles): R2L and L2R give the destination limb the world mirror image of the
    source limb across Main's plane, in the destination's own space; the weapon stays. "swap" mirrors the whole pose,
    the weapon control and its parts included, so a two handed hold stays on the weapon, held with the other hand."""
    keyed_before = keyed_controls(namespace)
    cmds.undoInfo(openChunk=True, chunkName="fo4 mirror pose")
    try:
        fixed = _mirror_pose(side, namespace, space, selected_only)
        if keyed_before:
            fixed += key_changed_channels(keyed_before)
    finally:
        cmds.undoInfo(closeChunk=True)
    return fixed


def as_dyn_add(controls=None, hair_system=False, namespace=None):
    """AdvancedSkeleton's Add JointChain-Dynamics on these rigs.

    AS (offset parent matrix rigs) sorts the selected FK controls by the depth of their fit
    joints. The FO4 rig scene holds no fit joints (three share game joint names), so AS stops
    with "Unable to find FitJoint". This puts temporary depth markers with the fit joint names
    in place for the call, at the depth of the game bone each AS joint drives (Root, Chest and
    Neck resolve to the game joints of those names, which have that depth already), runs AS's
    asDynAdd or asDynAddHairSystem on the selection, and deletes the markers. AS's own result
    follows; on a referenced rig with a namespace AS itself fails, as on a stock AS rig.
    """
    mel = _as_source()
    sel = list(controls or cmds.ls(selection=True))
    if not sel:
        raise RuntimeError("select the FK controls of a chain")
    ns = ns_of(sel[0]) if namespace is None else _ns(namespace)
    drive = {}
    try:
        drive = {v: k for k, v in json.loads(cmds.getAttr(rig_info(ns) + ".boneDriverMap")).items()}
    except Exception:
        pass
    made = []
    grp = cmds.createNode("transform", name="fo4DynDepthMarkers", skipSelect=True)
    try:
        for c in sel:
            short = bare(c)
            if not short.startswith("FK"):
                continue
            joint = short[2:]
            fit = joint.rsplit("_", 1)[0]
            if cmds.objExists(ns + fit):
                continue
            game = drive.get(joint)
            depth = len(cmds.ls(ns + game, long=True)[0].split("|")) - 1 if game and cmds.objExists(ns + game) else 3
            parent = grp
            for k in range(max(0, depth - 2)):
                parent = cmds.createNode("transform", name="fo4DynDepth%d" % k, parent=parent, skipSelect=True)
            marker = cmds.createNode("transform", name=ns + fit if ns else fit, parent=parent, skipSelect=True)
            made.append(marker)
        cmds.select(sel, replace=True)
        mel.eval("asDynAddHairSystem \"\";" if hair_system else "asDynAdd \"\";")
    finally:
        if cmds.objExists(grp):
            cmds.delete(grp)
    return made


# --------------------------------------------------------------------------- fit scene and rebuild

_RIG_FILES = {
    # rig key: (fit scene, rig scene, build command relative to the rig folder, config argument)
    "human": ("FO4_Rig_Fit.ma", "FO4_AdvancedSkeleton_Rig.ma", ("tools", "build_fo4_rig.py"), None),
    "pa": ("FO4_PA_Rig_Fit.ma", "FO4_PA_AdvancedSkeleton_Rig.ma", ("pa", "tools", "build_fo4_pa_rig.py"), None),
}


def _rig_root():
    import os
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _rig_key(rig):
    if rig in _RIG_FILES:
        return rig
    import os
    name = os.path.basename(cmds.file(q=True, sceneName=True) or "")
    for key, (fit, scene, _b, _c) in _RIG_FILES.items():
        if name in (fit, scene) or (key == "pa" and "_PA_" in name):
            return key
    return "human"


def open_fit_scene(rig=None, force=False):
    """Open the rig's editable fit scene (FO4_Rig_Fit.ma or FO4_PA_Rig_Fit.ma), where every
    AdvancedSkeleton Fit tool works. Asks Maya to save the current scene unless force."""
    import os
    key = _rig_key(rig)
    path = os.path.join(_rig_root(), _RIG_FILES[key][0])
    if not os.path.exists(path):
        raise RuntimeError("%s does not exist yet; build the rig once (build_fo4_rig.py) to write it" % path)
    if not force and cmds.file(q=True, modified=True):
        raise RuntimeError("the open scene has unsaved changes; save it, or call open_fit_scene(force=True)")
    cmds.file(path, open=True, force=True)
    return path


def rebuild_rig_from_fit(rig=None, fit=None, promote=False, save_fit=True):
    """Rebuild the FO4 rig from the fit scene: the one-click "edit fit and rebuild".

    Runs the scripted build in a separate, minimized Maya (staged in work/rebuild/<time>, with
    every check), so this Maya stays free. With promote=True the staged build replaces the live
    rig files only when every check passed (the build's guarded --promote, backups in
    work/rebuild/backup). Returns (process, log file). Animation scenes that reference the rig
    pick up the new rig on their next open; the interface manifest check stops a build that
    would remove or change a control or keyable attribute.
    """
    import os
    import subprocess
    import time
    key = _rig_key(rig)
    root = _rig_root()
    fit = fit or os.path.join(root, _RIG_FILES[key][0])
    scene = cmds.file(q=True, sceneName=True) or ""
    if save_fit and scene and os.path.normcase(os.path.abspath(scene)) == os.path.normcase(os.path.abspath(fit)) \
            and cmds.file(q=True, modified=True):
        cmds.file(save=True, force=True)
    if not os.path.exists(fit):
        raise RuntimeError("fit scene %s not found" % fit)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    stage = os.path.join(root, "work", "rebuild", "%s_%s" % (key, stamp))
    os.makedirs(stage, exist_ok=True)
    log = os.path.join(stage, "rebuild.log")
    mayapy = r"C:\Program Files\Autodesk\Maya2025\bin\mayapy.exe"
    build = os.path.join(root, *_RIG_FILES[key][2])
    args = [mayapy, build, "--fit", fit, "--output-dir", stage]
    live_manifest = os.path.join(root, _RIG_FILES[key][1].replace(".ma", ".manifest.json"))
    if os.path.exists(live_manifest):
        import shutil
        shutil.copy2(live_manifest, os.path.join(stage, os.path.basename(live_manifest)))
    env = dict(os.environ)
    env["MAYA_DISABLE_CER"] = "1"
    for k in ("PYTHONPATH", "PYTHONHOME", "MAYA_SCRIPT_PATH"):
        env.pop(k, None)
    script = [args]
    if promote:
        script.append([mayapy, build, "--promote", stage, "--backup-dir", os.path.join(root, "work", "rebuild", "backup")])
    runner = os.path.join(stage, "run_rebuild.py")
    with open(runner, "w") as f:
        f.write("import subprocess, sys\n")
        f.write("steps = %r\n" % script)
        f.write("for s in steps:\n    r = subprocess.call(s)\n    print('step', s[1:3], 'exit', r, flush=True)\n"
                "    if r:\n        sys.exit(r)\n")
    out = open(log, "w")
    proc = subprocess.Popen([mayapy, runner], stdout=out, stderr=subprocess.STDOUT, env=env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    print("// FO4 rig rebuild started (pid %d), log: %s" % (proc.pid, log))
    return proc, log


def look_through(first_person=True, namespace="", panel=None, perspective_camera="persp"):
    """Look through the rig's first person camera, or back through the perspective camera.

    Maya has no attribute for what a viewport looks through, so this is a command. It needs
    a GUI session. `panel` defaults to the model panel with focus, or the first visible one.
    Returns (panel, camera).
    """
    cam = _ns(namespace) + view_table(namespace)["camera"] if first_person else perspective_camera
    if panel is None:
        focus = cmds.getPanel(withFocus=True)
        panels = [p for p in ([focus] + (cmds.getPanel(visiblePanels=True) or []))
                  if p and cmds.getPanel(typeOf=p) == "modelPanel"]
        if not panels:
            raise RuntimeError("no model panel to look through")
        panel = panels[0]
    cmds.lookThru(panel, cam)
    return panel, cam


def set_environment_visible(visible, namespace="ENV"):
    """Show or hide the environment (floor and markers) of a final scene."""
    cmds.setAttr(_ns(namespace) + "Environment.visibility", bool(visible))


# --------------------------------------------------------------------------- twist rings

def twist_table(namespace=""):
    """fo4RigInfo.twist as a dict keyed by bare ring name.

    Each entry: bone (game twist bone), base (bone the twist is measured against), axis_bone
    (its rest position in the base bone's space is the twist axis), segment ("up", "fore"),
    fkik (control with the toggles), toggle, angle_plug (raw automatic twist angle in degrees),
    factor_plug (toggle x weight, or toggle x (weight - 1) on the upper arm), sign (+1 or -1,
    the ring frame's axis sign against the AS axis). Names carry no namespace. A rig built
    before the table existed gets the bone names from the legacy human table.
    """
    plug = rig_info(namespace) + ".twist"
    if cmds.objExists(plug):
        return json.loads(cmds.getAttr(plug))
    out = {}
    for s in ("_L", "_R"):
        for ring, (bone, base, axis_bone) in _LEGACY_TWIST.items():
            out[ring + s] = {"bone": s[1] + bone, "base": s[1] + base, "axis_bone": s[1] + axis_bone}
    return out


def twist_rings(namespace=""):
    """All twist ring names of a rig (eight on the human rig), left side first."""
    return [_ns(namespace) + r for r in sorted(twist_table(namespace), key=lambda n: (n[-2:] != "_L", n))]


def _rest(joint):
    return om.MMatrix(cmds.getAttr(joint + ".fo4RestLocalMatrix"))


def _rot(m):
    return om.MTransformationMatrix(m).asRotateMatrix()


def _rest_world(joint):
    """Rest world matrix of a game joint: its fo4RestLocalMatrix times its parents' up the game skeleton."""
    m = om.MMatrix()
    j = joint
    while j and cmds.attributeQuery("fo4RestLocalMatrix", node=j, exists=True):
        m = m * _rest(j)
        p = cmds.listRelatives(j, parent=True, fullPath=True)
        j = p[0] if p else None
    return m


def twist_ring_info(ring):
    """(twist bone, base bone, unit twist axis in the base bone's space, rest rotation of the
    twist bone relative to the base bone) for a ring such as "TwistForeArm3_L" or "B:TwistForeArm3_L".
    The bone names carry the ring's namespace.

    The axis is the rest direction between the two joints of the ring's `axis` pair
    (fo4RigInfo.twist), expressed in the base bone's space. Older rigs without the pair use the
    rest offset of `axis_bone` from its parent. A zero-length axis raises: it would make every
    twist read 0.
    """
    ns, name = ns_of(ring), bare(ring)
    e = twist_table(ns)[name]
    bone, base = ns + e["bone"], ns + e["base"]
    if e.get("axis"):
        a, b = (ns + n for n in e["axis"])
        base_inv = _rest_world(base).inverse()
        pa = om.MTransformationMatrix(_rest_world(a) * base_inv).translation(om.MSpace.kTransform)
        pb = om.MTransformationMatrix(_rest_world(b) * base_inv).translation(om.MSpace.kTransform)
        t = om.MVector(pb - pa)
        what = "%s to %s" % (a, b)
    else:
        t = om.MVector(om.MTransformationMatrix(_rest(ns + e["axis_bone"])).translation(om.MSpace.kTransform))
        what = "rest offset of " + ns + e["axis_bone"]
    if t.length() < 0.01:
        raise RuntimeError("twist axis of %s is zero length (%s): give the ring an axis pair of joints that are "
                           "apart at rest" % (ring, what))
    rel = om.MMatrix()
    j = bone
    while bare(j) != bare(base):          # rest locals from the twist bone up to the base bone
        rel = rel * _rest(j)
        j = cmds.listRelatives(j, parent=True, fullPath=True)[0]
    return bone, base, t.normal(), _rot(rel)


def twist_swing(delta, axis):
    """Swing-twist split of a rotation matrix: (twist about `axis`, swing) in degrees."""
    q = om.MTransformationMatrix(delta).rotation(asQuaternion=True)
    p = q.x * axis.x + q.y * axis.y + q.z * axis.z
    tw = 2.0 * math.atan2(p, q.w)
    half = tw / 2.0
    tq = om.MQuaternion(axis.x * math.sin(half), axis.y * math.sin(half), axis.z * math.sin(half), math.cos(half))
    sw = q * tq.inverse()
    deg = math.degrees(tw)
    deg = deg - 360.0 if deg > 180.0 else deg + 360.0 if deg <= -180.0 else deg
    return deg, math.degrees(2.0 * math.acos(min(1.0, abs(sw.w))))


def bone_twist(ring, bone_world=None, base_world=None):
    """Twist of a ring's game bone against its base bone, about the bone axis, from rest.

    Returns (twist, swing) in degrees. The twist is the value that reproduces the bone when
    written to the ring's twistOffset with the automatic twist switched off and the ring's
    rotateX at 0. Positive is a positive rotation about the axis that points down the bone
    toward the hand, on both sides. The swing is what a ring cannot reproduce.

    With no matrices given the function reads the rig's own game joints. An importer passes
    the world matrices (16 floats or MMatrix) of the same two bones of its source skeleton.
    """
    bone, base, axis, rest_rel = twist_ring_info(ring)
    bw = om.MMatrix(bone_world) if bone_world is not None else om.MMatrix(cmds.getAttr(bone + ".worldMatrix[0]"))
    aw = om.MMatrix(base_world) if base_world is not None else om.MMatrix(cmds.getAttr(base + ".worldMatrix[0]"))
    return twist_swing(rest_rel.inverse() * _rot(bw * aw.inverse()), axis)


def unwrap(angles):
    """Remove 360 degree jumps from a list of angles sampled over time."""
    out = []
    for a in angles:
        if out:
            while a - out[-1] > 180.0:
                a -= 360.0
            while a - out[-1] < -180.0:
                a += 360.0
        out.append(a)
    return out


# --------------------------------------------------------------------------- twist wrap fix

WRAP_FIX_NODE = "fo4TwistWrapFix"
_WRAP_EPS = 1e-3          # frames: the key that holds the old value sits this far before a crossing
_TIME_TOL = 1e-5          # frames: Maya stores key times on a tick grid, so times are compared with this


def _trange(t):
    return (t - _TIME_TOL, t + _TIME_TOL)


def _arm_side(arm):
    """Side suffix ("_L", "_R") and namespace of an arm given as "L", "_R", "FKIKArm_L" or "B:TwistForeArm3_R"."""
    name = bare(arm)
    if name in ("L", "R"):
        return "_" + name, ns_of(arm)
    if name in ("_L", "_R"):
        return name, ns_of(arm)
    if name[-2:] in ("_L", "_R"):
        return name[-2:], ns_of(arm)
    raise ValueError("cannot tell the arm side from %r" % arm)


def _frame_bounds(frame_range):
    fr = list(frame_range)
    return float(min(fr)), float(max(fr))


def _record_node():
    if not cmds.objExists(WRAP_FIX_NODE):
        cmds.createNode("network", name=WRAP_FIX_NODE, skipSelect=True)
    return WRAP_FIX_NODE


def _record_attr(ns, ring):
    return "fix_" + (ns.replace(":", "_") if ns else "") + bare(ring)


def find_twist_wraps(arm, frame_range, namespace=None, step=0.25, persist=None):
    """Times where the automatic twist of an arm wraps by 360 degrees inside a frame range.

    Returns {segment: [(time, turns), ...]} with segment "up" or "fore", the crossing time
    found to 1e-4 frames, and turns +1 when the raw angle jumps from +180 to -180 (the
    twist keeps growing past 180) or -1 the other way. Nothing is changed.

    persist (frames, or None): keep a crossing only when the angle is still on the far side
    that many frames later. A jump that snaps back (the angle within 180 degrees of its value
    before the jump again) is a one frame snap, not a turn past 180, and is left out.
    """
    side, ns = _arm_side(arm)
    ns = _ns(namespace) if namespace is not None else ns
    start, end = _frame_bounds(frame_range)
    plugs = {}
    for ring, e in twist_table(ns).items():
        if ring.endswith(side) and "angle_plug" in e:
            plugs[e["segment"]] = ns + e["angle_plug"]
    out = {}
    n = max(1, int(round((end - start) / step)))
    now = cmds.currentTime(query=True)
    for seg, plug in sorted(plugs.items()):
        # Evaluated by moving the time slider: a time-context getAttr does not run the AS IK
        # solve, so in IK it reads a stale angle.
        def a(t, plug=plug):
            cmds.currentTime(t, update=True)
            return cmds.getAttr(plug)
        hits = []
        t0, a0 = start, a(start)
        i = 1
        while i <= n:
            t1 = start + (end - start) * i / n
            a1 = a(t1)
            if abs(a1 - a0) > 180.0:
                lo, hi, alo = t0, t1, a0
                while hi - lo > 1e-4:
                    mid = 0.5 * (lo + hi)
                    am = a(mid)
                    if abs(am - alo) > 180.0:
                        hi = mid
                    else:
                        lo, alo = mid, am
                back = None
                if persist:
                    for j in range(1, 5):
                        tj = hi + persist * j / 4.0
                        if tj > end + 1e-9:
                            break
                        aj = a(tj)
                        if abs(aj - alo) <= 180.0:
                            back = (tj, aj)
                            break
                if back is not None:
                    # A snap that comes back is not a turn past 180: skip it and its return jump, and scan on from
                    # where the angle is back (counting the return alone would leave a whole turn wrong).
                    t0, a0 = back
                    i = int(math.floor((back[0] - start) / (end - start) * n + 1e-9)) + 1
                    continue
                hits.append((hi, 1 if a1 < a0 else -1))
            t0, a0 = t1, a1
            i += 1
        if hits:
            out[seg] = hits
    cmds.currentTime(now, update=True)
    return out


def _curve_of(plug):
    src = cmds.listConnections(plug, source=True, destination=False, plugs=False) or []
    curves = [c for c in src if cmds.nodeType(c).startswith("animCurveT")]
    if src and not curves:
        raise RuntimeError("%s is driven by %s, not by keys; the wrap fix only edits keyed or free plugs" % (plug, src))
    return curves[0] if curves else None


def _key_table(curve):
    times = cmds.keyframe(curve, q=True, timeChange=True) or []
    vals = cmds.keyframe(curve, q=True, valueChange=True) or []
    itt = cmds.keyTangent(curve, q=True, inTangentType=True) or []
    ott = cmds.keyTangent(curve, q=True, outTangentType=True) or []
    ia = cmds.keyTangent(curve, q=True, inAngle=True) or []
    oa = cmds.keyTangent(curve, q=True, outAngle=True) or []
    return [{"t": t, "v": v, "itt": i, "ott": o, "ia": a, "oa": b}
            for t, v, i, o, a, b in zip(times, vals, itt, ott, ia, oa)]


def fix_twist_wrap(arm, frame_range, namespace=None, step=0.25, wraps=None, persist=1.0, log=None):
    """Keep an arm's twist bones continuous where the automatic twist wraps over a frame range.

    The automatic twist is measured from the pose, so a hand that turns past 180 degrees
    against the forearm (or an upper arm past 180 against the collarbone) reads as -180 on
    the next frame, and each ring's bone jumps by 360 x its share. This finds every
    crossing inside frame_range (find_twist_wraps) and keys each ring's twistOffset with
    360 x turns x share from that crossing on, so the twist bones carry on as if the angle
    had kept growing. Works in FK, IK and while FKIKBlend is animated.

    Keys: each ring's twistOffset curve gets a key 1e-3 frames before each crossing that
    holds the old value with a stepped tangent, and a key on the crossing. Existing keys
    after a crossing are shifted by the compensation, and the curve's tangents are set to
    fixed first so their shape stays. With no keys on twistOffset the curve is created. If
    a ring's share (twistWeight or the toggle) is animated across a span with a
    compensation, that span also gets a key on every frame; the bones are then exact on
    frames and close between them.

    `arm` is "L", "R", or any rig node name of that side with its namespace
    ("B:FKIKArm_L"); `namespace` overrides. A fix applied earlier to the same arm is removed
    first. One undo step. Nothing is written when there is no wrap.
    Returns {ring: [(crossing time, compensation in degrees), ...]}.

    Which crossings: `wraps` ({segment: [(time, turns), ...]}, as find_twist_wraps returns)
    names them, for a caller that has decided which are the rig's own wraps (the HKX importer
    compares each with the source clip). Without it, every crossing find_twist_wraps reports
    whose angle stays on the far side `persist` frames later; a one frame snap that comes back
    is left alone. A hand that snaps across and stays cannot be told from a turn past 180 here,
    which is why the importer decides with the source. `log` (default print) gets one line per
    unwind made.
    """
    side, ns = _arm_side(arm)
    ns = _ns(namespace) if namespace is not None else ns
    start, end = _frame_bounds(frame_range)
    log = log if log is not None else (lambda m: print(m))
    cmds.undoInfo(openChunk=True, chunkName="fo4 fix twist wrap")
    try:
        remove_twist_wrap_fix(side, namespace=ns)
        if wraps is None:
            wraps = find_twist_wraps(side, (start, end), namespace=ns, step=step, persist=persist)
        wraps = {seg: sorted((float(t), int(k)) for t, k in hits) for seg, hits in (wraps or {}).items() if hits}
        report = {}
        if not wraps:
            return report
        node = _record_node()
        for ring, e in sorted(twist_table(ns).items()):
            if not ring.endswith(side) or e.get("segment") not in wraps:
                continue
            hits = wraps[e["segment"]]
            plug = ns + ring + ".twistOffset"
            factor_plug, sign = ns + e["factor_plug"], float(e["sign"])
            curve = _curve_of(plug)
            created = curve is None
            static = cmds.getAttr(plug)
            if created:
                cmds.setKeyframe(plug, time=start, value=static)
                curve = _curve_of(plug)
            record = {"ring": ring, "ns": ns, "plug": plug, "created_curve": created, "original": _key_table(curve),
                      "static_value": static, "crossings": [], "inserted": [], "spans": []}
            # Spans [crossing i, crossing i+1) with the cumulative turns.
            turns, spans = 0, []
            for i, (t, k) in enumerate(hits):
                turns += k
                spans.append((t, hits[i + 1][0] if i + 1 < len(hits) else None, turns))
            # Keys to insert: before and on each crossing, and on whole frames of spans whose share moves.
            inserts = []
            for t, t_next, turns in spans:
                inserts += [t - _WRAP_EPS, t]
                hi = t_next if t_next is not None else end
                share = [cmds.getAttr(factor_plug, time=t + (hi - t) * j / 8.0) for j in range(9)]
                if turns and max(share) - min(share) > 1e-9:
                    inserts += [float(f) for f in range(int(math.ceil(t)), int(math.floor(hi)) + 1) if f > t]
            existing = cmds.keyframe(curve, q=True, timeChange=True) or []
            for t in sorted(set(inserts)):
                if all(abs(t - x) > _TIME_TOL for x in existing):
                    cmds.setKeyframe(curve, time=t, insert=True)
                    record["inserted"].append(t)
            # Freeze tangent shapes, then shift every key at or after a crossing by its compensation.
            keys = _key_table(curve)
            for k in keys:
                if k["itt"] not in ("step", "stepnext", "fixed"):
                    cmds.keyTangent(curve, edit=True, time=_trange(k["t"]), inTangentType="fixed")
                if k["ott"] not in ("step", "stepnext", "fixed"):
                    cmds.keyTangent(curve, edit=True, time=_trange(k["t"]), outTangentType="fixed")
            for k in keys:
                for t, t_next, turns in spans:
                    if k["t"] >= t - _TIME_TOL and (t_next is None or k["t"] < t_next - _TIME_TOL):
                        comp = sign * cmds.getAttr(factor_plug, time=k["t"]) * 360.0 * turns
                        if comp:
                            cmds.keyframe(curve, edit=True, time=_trange(k["t"]), relative=True, valueChange=comp)
                            record["spans"].append((k["t"], comp))
                        break
            out = []
            for t, _t_next, turns in spans:
                cmds.keyTangent(curve, edit=True, time=_trange(t - _WRAP_EPS), outTangentType="step")
                out.append((t, sign * cmds.getAttr(factor_plug, time=t) * 360.0 * turns))
                record["crossings"].append((t, turns))
            attr = _record_attr(ns, ring)
            if not cmds.attributeQuery(attr, node=node, exists=True):
                cmds.addAttr(node, longName=attr, dataType="string")
            cmds.setAttr("%s.%s" % (node, attr), json.dumps(record), type="string")
            report[ns + ring] = out
            for t, comp in out:
                log("fo4 twist wrap fix: %s%s unwound at frame %.3f, %+.1f degrees on its twistOffset from there on" % (ns, ring, t, comp))
        return report
    finally:
        cmds.undoInfo(closeChunk=True)


def remove_twist_wrap_fix(arm, namespace=None):
    """Take back what fix_twist_wrap wrote on an arm's rings. One undo step.

    Keys the fix inserted are deleted, the compensation is subtracted from the keys it
    shifted (edits made to their values since are kept), and the tangent types of the
    original keys are restored. A twistOffset curve the fix created is deleted and the
    plug gets its old value back. Returns the rings it restored.
    """
    side, ns = _arm_side(arm)
    ns = _ns(namespace) if namespace is not None else ns
    restored = []
    if not cmds.objExists(WRAP_FIX_NODE):
        return restored
    cmds.undoInfo(openChunk=True, chunkName="fo4 remove twist wrap fix")
    try:
        for ring in sorted(twist_table(ns)):
            if not ring.endswith(side):
                continue
            attr = _record_attr(ns, ring)
            if not cmds.attributeQuery(attr, node=WRAP_FIX_NODE, exists=True):
                continue
            rec = json.loads(cmds.getAttr("%s.%s" % (WRAP_FIX_NODE, attr)) or "{}")
            cmds.deleteAttr("%s.%s" % (WRAP_FIX_NODE, attr))
            curve = _curve_of(rec["plug"]) if rec else None
            if curve is None:
                continue
            if rec["created_curve"]:
                cmds.delete(curve)
                cmds.setAttr(rec["plug"], rec["static_value"])
                restored.append(ns + ring)
                continue
            for t, comp in rec["spans"]:
                cmds.keyframe(curve, edit=True, time=_trange(t), relative=True, valueChange=-comp)
            for t in rec["inserted"]:
                cmds.cutKey(curve, time=_trange(t), clear=True)
            for k in rec["original"]:
                cmds.keyTangent(curve, edit=True, time=_trange(k["t"]), inTangentType=k["itt"],
                                outTangentType=k["ott"])
                if k["itt"] == "fixed":
                    cmds.keyTangent(curve, edit=True, time=_trange(k["t"]), inAngle=k["ia"])
                if k["ott"] == "fixed":
                    cmds.keyTangent(curve, edit=True, time=_trange(k["t"]), outAngle=k["oa"])
            restored.append(ns + ring)
        if not cmds.listAttr(WRAP_FIX_NODE, userDefined=True):
            cmds.delete(WRAP_FIX_NODE)
    finally:
        cmds.undoInfo(closeChunk=True)
    return restored


# --------------------------------------------------------------------------- FK/IK switch

def switch_limb_exact(limb, mode, key=False, namespace=""):
    """FK/IK switch matched on the game bones, through the F4 Toolkit (maya_fo4.fkik).

    AdvancedSkeleton's own switch with align (asSwitchFK2IK, asSwitchIK2FK) matches the AS
    joints. On the left leg the game leg follows the AS leg in FK and is solved by the foot
    lock in IK, and the vanilla left leg is not the mirror of the right, so the AS switch
    moves the game foot by about 0.15 to 0.25 units. The toolkit's match works on the game
    bones and is exact (3e-14 units to FK, 1.9e-6 to IK in that lane's tests).
    limb: "arm_L", "arm_R", "leg_L", "leg_R"; mode: "fk" or "ik".
    """
    import os
    import sys
    try:
        from maya_fo4 import fkik
    except ImportError:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hax_fo4"))
        from maya_fo4 import fkik
    # The toolkit names a namespace without the colon ("B"); _ns() adds one ("B:"), which it would
    # turn into "B::FKIKArm_R" (found by tools/test_fo4_rig_tools.py on a namespaced reference).
    return fkik.switch_limb(limb, mode, key=key, namespace=_ns(namespace).rstrip(":"))
