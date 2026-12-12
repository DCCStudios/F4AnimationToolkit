"""AdvancedSkeleton's Mirror on FO4 rigs with game control axes (rig 2.0.0, control_axes_left "game"), without
editing or copying any AdvancedSkeleton file.

Why a wrapper: AS's asMirror copies the rotate channels of FK *_L/_R controls unchanged. With the game's axes on
both sides, the mirror of a right FK limb or finger pose is (-rx, -ry, +rz) on the left (fo4RigInfo.controlAxes,
"mirror"), so AS's result is wrong there. IK, pole, roll and RootX controls go through AS's world space flip and
stay right. asMirror has no per-control hook (its flips are keyed on control names), so the fix wraps it:

    asMirror (the global MEL proc every AS entry point calls: the AS window, the Selector and Picker menus and
    buttons, the Control Panel's Pose menu, the asMirror hotkey and shelf buttons)
        -> fo4rig_as_mirror.pre(uiName)   the FO4 controls AS is about to mirror, found with AS's own rules
           (asNameSpaceFromUIName, asNameControlSetsFromUiName, the asMO* options, selection), and their channels
        -> fo4AsMirrorAS uiName           AS's own asMirror, unchanged: its text read at runtime from the file that
                                          defined it (whatIs), evaluated under this name; nothing is stored here
        -> fo4rig_as_mirror.post()        on FO4 rigs only, every destination AS wrote with a plain copy gets the
                                          rig's rule (-rx, -ry, +rz); anything else is AS's result as it came
    in one undo chunk.

AS defines asMirror again whenever one of its files is sourced (AdvancedSkeleton.mel, picker.mel, Selector
biped.mel and face.mel each carry a copy). A scriptJob on Maya's "idle" event (fires once each time Maya goes
idle, not continuously) sees that with `whatIs asMirror` and wraps the new definition. Installing twice is
harmless. If the proc AS defines does not have the expected signature and steps, the wrapper stands down with one
warning and AS's own asMirror stays in place. Rigs without fo4RigInfo.controlAxes "game" (any other AS rig) get
exactly AS's result: pre() finds nothing to correct for them.

Entry points: install() (the F4 Toolkit at start, fo4_rig_tools.install_as_mirror_fix(), the Control Panel's
FO4 buttons), uninstall(), state().
"""
import json
import re

import maya.cmds as cmds
import maya.mel as mel

ORIGINAL = "fo4AsMirrorAS"
SIGNATURE = re.compile(r"global\s+proc\s+asMirror\s*\(\s*string\s+\$uiName\s*\)")
MARKERS = ("asNameSpaceFromUIName", "asNameControlSetsFromUiName", "asMOSide", "asMOSelOnly", "flipGroup",
           "wsScales", "eval ($cmd)")
STATE = {"job": None, "source": None, "disabled": None, "warned": False, "pairs": [], "corrected": 0, "ik": None}
WRAPPER = r'''
global proc asMirror (string $uiName)
{
undoInfo -openChunk -chunkName "AS Mirror (FO4 game axes)";
python("import fo4rig_as_mirror as _fo4m; _fo4m.pre(\"" + encodeString(encodeString($uiName)) + "\")");
int $bad = catch(eval("fo4AsMirrorAS \"" + encodeString($uiName) + "\""));
python("_fo4m.post()");
undoInfo -closeChunk;
if ($bad)
	error "AS Mirror stopped (see the Script Editor)";
}
'''


def _warn(msg):
    if not STATE["warned"]:
        cmds.warning("FO4 AS Mirror fix: " + msg)
        STATE["warned"] = True


def _proc_text(path):
    """The full text of `global proc asMirror (string $uiName) {...}` in an AS file: brace matching that skips
    string literals and comments."""
    with open(path, encoding="latin-1") as f:
        src = f.read()
    m = SIGNATURE.search(src)
    if not m:
        return None
    i = src.index("{", m.end())
    depth, j, n = 0, i, len(src)
    while j < n:
        ch = src[j]
        if ch == '"':
            j += 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
        elif src.startswith("//", j):
            j = src.find("\n", j)
            if j < 0:
                return None
        elif src.startswith("/*", j):
            j = src.find("*/", j) + 1
            if j <= 0:
                return None
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():j + 1]
        j += 1
    return None


def _defined_in():
    """(kind, path): ("file", path) when AS's own asMirror is the current one, ("ours", None) when the wrapper is,
    ("none", None) when AS is not loaded."""
    try:
        w = mel.eval('whatIs "asMirror"')
    except Exception:
        return "none", None
    if w.startswith("Mel procedure found in: "):
        return "file", w[len("Mel procedure found in: "):].strip()
    if w.startswith("Mel procedure entered interactively"):
        return ("ours", None) if STATE["source"] else ("other", None)
    return "none", None


def ensure_wrapped():
    """Wrap the asMirror AS defined last. Returns the state."""
    if STATE["disabled"]:
        return state()
    kind, path = _defined_in()
    if kind != "file":
        return state()
    text = _proc_text(path)
    if not text or not all(mk in text for mk in MARKERS):
        STATE["disabled"] = "asMirror in %s does not have the expected signature or steps (AdvancedSkeleton version " \
                            "not known to this wrapper); AS's own Mirror is left in place" % path
        _warn(STATE["disabled"] + ". On FO4 rigs use the Control Panel's MIRROR buttons or fo4_rig_tools.mirror_pose().")
        return state()
    renamed = SIGNATURE.sub("global proc %s (string $uiName)" % ORIGINAL, text, count=1)
    mel.eval(renamed)
    mel.eval(WRAPPER)
    STATE["source"] = path
    return state()


def install(quiet=False):
    """Wrap AS's asMirror now (if AS is loaded) and keep it wrapped for the session. Idempotent."""
    ensure_wrapped()
    job = STATE.get("job")
    if job is None or not cmds.scriptJob(exists=job):
        STATE["job"] = cmds.scriptJob(event=["idle", "import fo4rig_as_mirror as _m; _m.ensure_wrapped()"],
                                      protected=True)
    if not quiet and STATE["disabled"]:
        _warn(STATE["disabled"])
    return state()


def uninstall():
    """Stop watching and give asMirror back to AS (re-sources the AS file that defined it)."""
    job = STATE.get("job")
    if job is not None and cmds.scriptJob(exists=job):
        cmds.scriptJob(kill=job, force=True)
    STATE["job"] = None
    src, STATE["source"] = STATE["source"], None
    if src:
        mel.eval('source "%s"' % src.replace("\\", "/"))
    return state()


def state():
    kind, path = _defined_in()
    return {"installed": STATE["job"] is not None, "wrapping": kind == "ours", "as_file": STATE["source"] or path,
            "disabled": STATE["disabled"], "last_corrected": STATE["corrected"]}


def _rules(ns):
    info = ns + "fo4RigInfo"
    if not cmds.objExists(info) or not cmds.attributeQuery("controlAxes", node=info, exists=True):
        return {}
    rec = json.loads(cmds.getAttr(info + ".controlAxes"))
    if rec.get("left") != "game":
        return {}
    return {ns + c: r["mirror"]["rotate"] for c, r in rec["controls"].items() if isinstance(r.get("mirror"), dict)}


def _sub_first(s, a, b):
    i = s.find(a)
    return s if i < 0 else s[:i] + b + s[i + len(a):]


def pre(ui_name):
    """The FO4 FK pairs AS will mirror, with the source channels before AS runs. AS's own rules: namespace and
    control sets from the UI name (or the selection), side and selection mode from the options window or the
    asMO* optionVars, the first "_R" / "_L" in the name swapped."""
    STATE["pairs"], STATE["corrected"], STATE["ik"] = [], 0, None
    try:
        ns = mel.eval('asNameSpaceFromUIName "%s"' % ui_name)
        sets = mel.eval('asNameControlSetsFromUiName "%s"' % ui_name) or []
    except Exception:
        return
    _ik_pre(ns)
    rules = _rules(ns)
    if not rules or not sets:
        return
    side, sel_only = "asMOSideR2L", "asMOSelOnlyAll"
    if cmds.window("asMirrorOptions", exists=True):
        try:
            side = cmds.radioCollection("asMOSideRadioCollection", q=True, select=True) or side
            sel_only = cmds.radioCollection("asMOSelOnlyRadioCollection", q=True, select=True) or sel_only
        except Exception:
            pass
    else:
        if cmds.optionVar(exists="asMOSide"):
            side = cmds.optionVar(q="asMOSide")
        if cmds.optionVar(exists="asMOSelOnly"):
            sel_only = cmds.optionVar(q="asMOSelOnly")
    if sel_only == "asMOSelOnlySel":
        controls = cmds.ls(selection=True) or []
    else:
        controls = cmds.sets(sets, q=True) or []
    pairs = []
    for c in controls:
        if c not in rules:
            continue
        if side == "asMOSideR2L":
            if c.endswith("_L") or "_R" not in c:
                continue
            dest = _sub_first(c, "_R", "_L")
        elif side == "asMOSideL2R":
            if c.endswith("_R") or "_L" not in c:
                continue
            dest = _sub_first(c, "_L", "_R")
        else:
            if c.endswith("_L"):
                dest = _sub_first(c, "_L", "_R")
            elif c.endswith("_R"):
                dest = _sub_first(c, "_R", "_L")
            else:
                continue
        if dest in rules and cmds.objExists(dest):
            pairs.append((c, dest, [cmds.getAttr(c + ".r" + a) for a in "xyz"], rules[c]))
    STATE["pairs"] = pairs


def _ik_pre(ns):
    """Rig 2.2.0, mirror fix for 2.2.2 rigs: on FO4 rigs with IK spaces, what post() needs from before AS mirrors: the IK, pole and weapon
    snapshot (fo4_rig_tools.ik_space_snapshot), the side and selection mode AS reads, and the controls with keys."""
    info = ns + "fo4RigInfo"
    if not cmds.objExists(info) or not cmds.attributeQuery("spaceSwitch", node=info, exists=True):
        return
    try:
        table = json.loads(cmds.getAttr(info + ".spaceSwitch"))
    except Exception:
        return
    if not any(e.get("kind") == "ik" and e.get("cycleGuard") for e in table.values()):
        return
    side, sel_only = "asMOSideR2L", "asMOSelOnlyAll"
    if cmds.window("asMirrorOptions", exists=True):
        try:
            side = cmds.radioCollection("asMOSideRadioCollection", q=True, select=True) or side
            sel_only = cmds.radioCollection("asMOSelOnlyRadioCollection", q=True, select=True) or sel_only
        except Exception:
            pass
    else:
        if cmds.optionVar(exists="asMOSide"):
            side = cmds.optionVar(q="asMOSide")
        if cmds.optionVar(exists="asMOSelOnly"):
            sel_only = cmds.optionVar(q="asMOSelOnly")
    import fo4_rig_tools
    bare_ns = ns.rstrip(":")
    only = (cmds.ls(selection=True) or []) if sel_only == "asMOSelOnlySel" else None
    STATE["ik"] = (bare_ns, fo4_rig_tools.ik_space_snapshot(bare_ns),
                   {"asMOSideR2L": "R2L", "asMOSideL2R": "L2R"}.get(side, "swap"), only,
                   fo4_rig_tools.keyed_controls(bare_ns))


def post():
    """Destinations AS wrote with a plain channel copy get the rig's mirror rule. On rigs with IK spaces, IK controls,
    poles and the weapon get the world-space mirror rule (fo4_rig_tools.resolve_space_cycles), and on a keyed rig the
    changed channels are keyed at the current frame."""
    keyed = None
    if STATE.get("ik"):
        import fo4_rig_tools
        ns, snap, side, only, keyed = STATE["ik"]
        fo4_rig_tools.resolve_space_cycles(ns, snap, side, only=only)
        STATE["ik"] = None
    n = 0
    for src, dest, vals, signs in STATE["pairs"]:
        now = [cmds.getAttr(dest + ".r" + a) for a in "xyz"]
        if any(abs(a - b) > 1e-9 for a, b in zip(now, vals)):
            continue                     # AS did not copy this one (locked, skipped, or not part of the run)
        for a, v, s in zip("xyz", vals, signs):
            plug = dest + ".r" + a
            if s != 1 and cmds.getAttr(plug, settable=True):
                cmds.setAttr(plug, v * s)
        n += 1
    STATE["corrected"], STATE["pairs"] = n, []
    if keyed:
        # Mirror fix for 2.2.2 rigs: on a keyed FO4 rig the mirrored values are keyed at the current frame (as mirror_pose does), so
        # the next frame change does not put the curves' values back.
        import fo4_rig_tools
        fo4_rig_tools.key_changed_channels(keyed)
    return n
