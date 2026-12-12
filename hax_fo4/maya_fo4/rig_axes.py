"""Rig 2.0.0 control axes: which rig version a scene was animated on, the conversion of older animation, and AS's Mirror.

Rig 2.0.0 (and 2.0.0-pa) gives every control its game joint's axes (fo4RigInfo.controlAxes). Animation keyed on an older
rig turns the controls about AdvancedSkeleton's axes, so after the rig reference points at 2.0.0 the same keys give
another pose until fo4_rig_tools.convert_scene_axes re-keys them.

    stamp_scene()              record, on a node in the scene, the rig version each character was animated on
    animated_version(ns)       that version (the stamp, else the scene's import records), or None when unknown
    conversion_needed(ns)      (animated version, rig version) when a 2.0.0 rig holds animation made on an older rig
    convert(ns, log)           convert_scene_axes, carrying the import records through it; one undo step
    install_as_mirror_fix(log) the rig tools' fix that makes AdvancedSkeleton's own Mirror right on FO4 rigs
    session_start(log)         what the toolkit runs when it opens and when a scene is opened (GUI Maya)

Nothing here edits AdvancedSkeleton or the rig files.
"""
import json
import re

import maya.cmds as cmds
import maya.mel as mel

from . import import_record
from . import scene as scenemod

STAMP_NODE = "fo4ToolkitScene"
STAMP_ATTR = "animatedRigVersions"
AXES_VERSION = (2, 0, 0)
_JOB_VAR = "_fo4_axes_scene_job"
_state = {"mirror_fix": None}


def parse_version(v):
    """(major, minor, patch) of "1.4.0" or "2.0.0-pa", or None."""
    nums = re.findall(r"\d+", str(v or "").split("-")[0])
    return tuple(int(n) for n in nums[:3]) if nums else None


def _ns(namespace):
    return (namespace or "").rstrip(":")


def has_control_axes(namespace=""):
    """True for a rig whose controls carry their game joint's axes (fo4RigInfo.controlAxes, rig 2.0.0)."""
    info = scenemod.rig_info_for(_ns(namespace))
    return bool(info) and cmds.attributeQuery("controlAxes", node=info, exists=True)


def rig_version(namespace=""):
    return import_record.rig_version(_ns(namespace))


# --------------------------------------------------------------------------- the scene's stamp

def read_stamp():
    if cmds.objExists(STAMP_NODE) and cmds.attributeQuery(STAMP_ATTR, node=STAMP_NODE, exists=True):
        try:
            data = json.loads(cmds.getAttr(STAMP_NODE + "." + STAMP_ATTR) or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def write_stamp(data):
    """Write the stamp outside the undo queue (it is bookkeeping, not an edit to take back). A scene without unsaved
    changes stays that way: opening a scene must not ask to save it on close just because the stamp was added (audit
    A11, item 7). A conversion marks the scene modified by its own key edits, so its stamp is saved with them."""
    undo_on = cmds.undoInfo(query=True, state=True)
    try:
        was_modified = bool(cmds.file(query=True, modified=True))
    except Exception:
        was_modified = True
    if undo_on:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        if not cmds.objExists(STAMP_NODE):
            cmds.createNode("network", name=STAMP_NODE, skipSelect=True)
        if not cmds.attributeQuery(STAMP_ATTR, node=STAMP_NODE, exists=True):
            cmds.addAttr(STAMP_NODE, longName=STAMP_ATTR, dataType="string")
        cmds.setAttr(STAMP_NODE + "." + STAMP_ATTR, json.dumps(data, sort_keys=True), type="string")
    finally:
        if undo_on:
            cmds.undoInfo(stateWithoutFlush=True)
        if not was_modified:
            cmds.file(modified=False)


def _rigs():
    from . import rig_utils
    return [r["namespace"] for r in rig_utils.rigs()]


def keyed_controls(namespace=""):
    """How many of the rig's controls have translate or rotate keys (animation curves of time)."""
    from . import rig_utils
    n = 0
    for ctrl in rig_utils.all_controls(_ns(namespace)):
        for a in ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ"):
            if cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="animCurveTA") or \
                    cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="animCurveTL"):
                n += 1
                break
    return n


def record_versions(namespace=""):
    """Rig versions named by the character's import records."""
    try:
        gs = scenemod.find_game_skeleton(namespace=_ns(namespace))
        root = gs.joints.get(0)
    except Exception:
        return []
    return [r["rigVersion"] for r in import_record.load_records(root) if r.get("rigVersion")]


def stamp_scene():
    """Record the rig version each character in the scene was animated on, the first time the toolkit sees it. Only what
    is certain is written: a rig without keys yet (a new scene), a rig older than 2.0.0 (its keys were made on its own
    axes), or the import records' versions. A 2.0.0 rig that already holds keys of unknown origin stays unstamped.
    Returns the stamp."""
    stamp = read_stamp()
    changed = False
    for ns in _rigs():
        if ns in stamp:
            continue
        v = rig_version(ns)
        if not v:
            continue
        recs = sorted((r for r in record_versions(ns) if parse_version(r)), key=parse_version)
        if recs:
            stamp[ns] = recs[0]
        elif not has_control_axes(ns) or not keyed_controls(ns):
            stamp[ns] = v
        else:
            continue
        changed = True
    if changed:
        write_stamp(stamp)
    return stamp


def animated_version(namespace=""):
    """The rig version the character's animation was made on: the stamp, else the oldest import record, else None."""
    ns = _ns(namespace)
    v = read_stamp().get(ns)
    if v:
        return v
    recs = sorted((r for r in record_versions(ns) if parse_version(r)), key=parse_version)
    return recs[0] if recs else None


def _control_axes_table(namespace=""):
    info = scenemod.rig_info_for(_ns(namespace))
    if not info or not cmds.attributeQuery("controlAxes", node=info, exists=True):
        return None
    try:
        return json.loads(cmds.getAttr(info + ".controlAxes") or "{}")
    except Exception:
        return None


def rig_says_conversion(namespace, old):
    """Whether animation made on rig `old` needs converting for this rig, as the rig itself states it: True or False, or
    None when the rig says nothing. Asked in this order: a rig tools function (needs_axes_conversion or
    axes_conversion_needed, called with the old version), then fo4RigInfo.controlAxes: "convertFrom" (a list of versions,
    or a version below which animation needs converting) or "axesVersion" (the rig version whose control axes this rig
    has; animation made on an older rig needs converting)."""
    ns = _ns(namespace)
    try:
        tools = _tools(ns)
    except Exception:
        tools = None
    for name in ("needs_axes_conversion", "axes_conversion_needed"):
        fn = getattr(tools, name, None) if tools is not None else None
        if fn is not None:
            try:
                return bool(fn(old, namespace=ns))
            except TypeError:
                return bool(fn(old))
            except Exception:
                break
    table = _control_axes_table(ns) or {}
    conv = table.get("convertFrom")
    if isinstance(conv, list):
        return any(parse_version(v) == parse_version(old) for v in conv)
    if isinstance(conv, str) and parse_version(conv):
        return parse_version(old) < parse_version(conv)
    for key in ("axesVersion", "version"):
        if isinstance(table.get(key), str) and parse_version(table[key]):
            return parse_version(old) < parse_version(table[key])
    return None


def conversion_needed(namespace=""):
    """(animated version, rig version) when the rig has control axes and the animation was made on a rig whose control
    axes differ, and keys exist; None otherwise (also when the animated version is unknown). The rig decides
    (rig_says_conversion); when it says nothing, the rule of rig 2.0.0 applies: animation made below 2.0.0. A scene
    stamped with the rig's own version never needs it."""
    ns = _ns(namespace)
    if not has_control_axes(ns):
        return None
    old = animated_version(ns)
    now = rig_version(ns)
    if not old or not parse_version(old) or (now and parse_version(old) == parse_version(now)):
        return None
    said = rig_says_conversion(ns, old)
    needed = said if said is not None else parse_version(old) < AXES_VERSION
    if not needed or not keyed_controls(ns):
        return None
    return old, now


# --------------------------------------------------------------------------- conversion

def _tools(namespace):
    from . import user_paths
    tools = user_paths.find_rig_tools(_ns(namespace) or None)
    if tools is None:
        raise RuntimeError(user_paths.rig_tools_missing_message(_ns(namespace) or None))
    return tools


class NothingToConvert(RuntimeError):
    """The conversion was refused before anything changed: unknown, current or not-needing source version."""


def convert_from_choices(namespace=""):
    """The rig versions the rig can convert animation from (fo4RigInfo.controlAxes "convertFrom"), for asking the user when
    the scene's stamp is unknown. Falls back to the rule of rig 2.0.0 (anything older)."""
    table = _control_axes_table(namespace) or {}
    conv = table.get("convertFrom")
    if isinstance(conv, list) and conv:
        return [str(v) for v in conv]
    return ["1.4.0"]


def _records_before(ns):
    """(root, records, fps, before) of a character's import records: per record (start, end, the controls the record
    counts as unchanged now, its state), or None for a record without a fingerprint. Taken before a conversion that keeps
    the game pose, so the records can be carried through it (_refingerprint)."""
    gs = scenemod.find_game_skeleton(namespace=ns)
    root = gs.joints.get(0)
    records = import_record.load_records(root)
    fps = import_record.scene_fps()
    before = []
    for rec in records:
        fp = rec.get("fingerprint")
        if not fp:
            before.append(None)
            continue
        s, e = import_record.record_range(rec, fps)
        cmp = import_record.compare(fp, ns, s, e, fps)
        same = [n for n in (fp.get("nodes") or {}) if n not in cmp["changed"] and n not in cmp["missing"]]
        before.append((s, e, same, import_record.classify(cmp)))
    return root, records, fps, before


def _refingerprint(ns, records, before, fps, mark, source, new):
    """After a conversion that keeps the game pose: the fingerprint of every control a record counted as unchanged is
    taken again, and the record notes the conversion under `mark` and names the new rig version."""
    for rec, b in zip(records, before):
        if b is None:
            continue
        s, e, same, _state_before = b
        fp = rec["fingerprint"]
        pose = fp.get("pose") or {}
        for name in same:
            node = import_record._resolve(name, ns)
            if node is None:
                continue
            fp["nodes"][name] = import_record.node_summary(node, s, e, fps)
            if pose.get("nodes") is not None and name in pose["nodes"]:
                pose["nodes"][name] = import_record.pose_summary(node, s, pose["step"], pose["count"], fps)
                values = import_record.static_values(node)
                if values:
                    pose.setdefault("static", {})[name] = values
        rec[mark] = {"from": source, "to": new}
        if new:
            rec["rigVersion"] = new


def _store_records(root, records):
    if root and records and cmds.attributeQuery(import_record.CLIP_INFO_ATTR, node=root, exists=True):
        cmds.setAttr(root + "." + import_record.CLIP_INFO_ATTR, json.dumps(records), type="string")


def _refresh_game_poses(ns, root, records, before, log):
    """Outside the undo queue (the sampler steps the time): the game pose of the records that were untouched."""
    undo_on = cmds.undoInfo(query=True, state=True)
    if undo_on:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        dirty = False
        for rec, b in zip(records, before):
            if b is not None and b[3] == "untouched":
                rec["gamePose"] = import_record.game_pose(ns, b[0], b[1])
                dirty = True
        if dirty:
            cmds.setAttr(root + "." + import_record.CLIP_INFO_ATTR, json.dumps(records), type="string")
    except Exception as e:
        log("The import records keep their keys' fingerprint but no game pose (%s)." % e)
    finally:
        if undo_on:
            cmds.undoInfo(stateWithoutFlush=True)


def convert(namespace="", log=None, source=None, stamp=True):
    """fo4_rig_tools.convert_scene_axes on one character, as one undo step, carrying its import records through: every
    control a record counted as unchanged before the conversion has its fingerprint taken again after it (the conversion
    keeps the game pose, so the clip is still the imported clip), a record that was untouched gets the game pose again,
    and every record and the scene's stamp then name the new rig version. Returns the rig tools' report.

    source: the rig version the animation was made on; default the scene's stamp. Refused (NothingToConvert, nothing
    changed) when it is unknown, when it is this rig's own version, or when the rig says it needs no conversion: a
    conversion of animation already on this rig's axes would move the pose (audit A11, defect 5)."""
    log = log or (lambda m: None)
    ns = _ns(namespace)
    tools = _tools(ns)
    fn = getattr(tools, "convert_scene_axes", None)
    if fn is None:
        raise RuntimeError("The rig's tools have no convert_scene_axes (rig 2.0.0 adds it).")
    new = rig_version(ns)
    source = source or animated_version(ns)
    if not source or not parse_version(source):
        raise NothingToConvert("The rig version this scene was animated on is not recorded, so nothing was converted. Say which "
                               "rig it was made on (Rig utilities asks when you press the button).")
    if new and parse_version(source) == parse_version(new):
        raise NothingToConvert("This scene's animation is on rig %s, this rig's own control axes; nothing to convert." % source)
    said = rig_says_conversion(ns, source)
    if said is False or (said is None and parse_version(source) >= AXES_VERSION):
        raise NothingToConvert("The rig says animation made on rig %s needs no conversion for rig %s; nothing was changed." % (source, new))
    root, records, fps, before = _records_before(ns)
    # The rig version the animation was made on goes to the rig as `source` (rig 2.1.0 converts from 2.0.0 too); a rig
    # whose convert_scene_axes takes no source reads it as "older than 2.0.0".
    import inspect
    try:
        takes_source = "source" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        takes_source = False
    kwargs = {"namespace": ns, "log": log}
    if takes_source:
        kwargs["source"] = source
    cmds.undoInfo(openChunk=True, chunkName="FO4 convert scene to rig 2.0 axes")
    try:
        try:
            report = fn(**kwargs)
        except RuntimeError as e:
            if "already converted" in str(e):
                raise RuntimeError("This scene's animation was already converted for rig %s; nothing was changed and the scene "
                                   "keeps its stamp. (%s)" % (new, e))
            raise
        _refingerprint(ns, records, before, fps, "convertedAxes", source, new)
        _store_records(root, records)
    finally:
        cmds.undoInfo(closeChunk=True)
    _refresh_game_poses(ns, root, records, before, log)
    if stamp:
        data = read_stamp()
        if new:
            data[ns] = new
            write_stamp(data)
    log("Converted %s to rig %s axes: %s; %d import record(s) carried through." % (ns or "the rig", new, report,
                                                                                 sum(1 for b in before if b)))
    return report


# --------------------------------------------------------------------------- the whole conversion (rig 2.2.0: axes, then spaces)

def space_conversion_needed(namespace="", old=None):
    """(animated version, rig version) when the rig's tools say animation made on that version needs convert_scene_spaces
    (rig 2.2.0 replaced the IK hand and foot follow attributes with spaces) and keys exist; None otherwise, also on rigs
    or tools without it, or when the animated version is unknown."""
    ns = _ns(namespace)
    old = old or animated_version(ns)
    now = rig_version(ns)
    if not old or not parse_version(old) or (now and parse_version(old) == parse_version(now)):
        return None
    try:
        tools = _tools(ns)
    except Exception:
        return None
    fn = getattr(tools, "needs_space_conversion", None)
    if fn is None:
        return None
    try:
        needed = bool(fn(old, namespace=ns))
    except Exception:
        return None
    if not needed or not keyed_controls(ns):
        return None
    return old, now


def scene_conversions(namespace=""):
    """(animated version, rig version, steps) for a character whose animation was made on an older rig and needs
    converting, steps in the order they run: "axes" (control axes, convert) then "spaces" (IK spaces,
    convert_scene_spaces); None when nothing is needed or the animated version is unknown."""
    ns = _ns(namespace)
    axes = conversion_needed(ns)
    spaces = space_conversion_needed(ns)
    steps = (["axes"] if axes else []) + (["spaces"] if spaces else [])
    if not steps:
        return None
    old, new = (axes or spaces)
    return old, new, steps


STEP_LABELS = {"axes": "control axes", "spaces": "IK hand and foot spaces"}


def convert_scene(namespace="", log=None, source=None):
    """Every conversion the rig says this character's animation needs, in order: control axes, then IK spaces. Each step
    is the rig's own (convert_scene_axes, convert_scene_spaces), which refuses a second run on the same namespace; a step
    the scene already went through is reported and the next runs. The scene's stamp names the new rig only when every
    step succeeded. Returns {"from", "to", "steps": {step: report}}. Refused (NothingToConvert) when nothing is needed."""
    log = log or (lambda m: None)
    ns = _ns(namespace)
    source = source or animated_version(ns)
    if not source or not parse_version(source):
        raise NothingToConvert("The rig version this scene was animated on is not recorded, so nothing was converted. Say which "
                               "rig it was made on (Rig utilities asks when you press the button).")
    new = rig_version(ns)
    if new and parse_version(source) == parse_version(new):
        raise NothingToConvert("This scene's animation is on rig %s, this rig's own version; nothing to convert." % source)
    said_axes = rig_says_conversion(ns, source) if has_control_axes(ns) else False
    need_axes = bool(said_axes) or (said_axes is None and parse_version(source) < AXES_VERSION)
    need_spaces = bool(space_conversion_needed(ns, source))
    if not need_axes and not need_spaces:
        raise NothingToConvert("The rig says animation made on rig %s needs no conversion for rig %s; nothing was changed." % (source, new))
    out = {"from": source, "to": new, "steps": {}}
    if need_axes:
        try:
            out["steps"]["axes"] = convert(ns, log=log, source=source, stamp=False)
        except RuntimeError as e:
            if "already converted" not in str(e):
                raise
            out["steps"]["axes"] = "already converted"
            log("Control axes: already converted for rig %s; the next step runs." % new)
    if need_spaces:
        tools = _tools(ns)
        fn = getattr(tools, "convert_scene_spaces")
        # The spaces step keeps the IK controls' world motion, so the clip is still the imported clip: the import
        # records are carried through as for the axes (the IK controls' new keys get their fingerprint taken again).
        try:
            root, records, fps, before = _records_before(ns)
        except Exception:
            root, records, fps, before = None, [], None, []
        try:
            out["steps"]["spaces"] = fn(namespace=ns, log=log, source=source)
        except RuntimeError as e:
            if "converted already" not in str(e) and "already converted" not in str(e):
                raise
            out["steps"]["spaces"] = "already converted"
            log("IK spaces: already converted for rig %s." % new)
        else:
            if records:
                _refingerprint(ns, records, before, fps, "convertedSpaces", source, new)
                _store_records(root, records)
                _refresh_game_poses(ns, root, records, before, log)
    data = read_stamp()
    if new:
        data[ns] = new
        write_stamp(data)
    log("Converted %s from rig %s to rig %s: %s." % (ns or "the rig", source, new, ", ".join(STEP_LABELS[k] for k in out["steps"])))
    return out


# --------------------------------------------------------------------------- AdvancedSkeleton's Mirror

def as_loaded():
    try:
        return bool(mel.eval('exists "asMirror"')) or bool(mel.eval('exists "asGoToBuildPose"'))
    except Exception:
        return False


def install_as_mirror_fix(log=None, force=False):
    """When AdvancedSkeleton is loaded and a rig with control axes is in the scene, run the rig tools' fix that makes AS's
    own Mirror right on FO4 rigs (fo4_rig_tools.install_as_mirror_fix). Defensive: a missing function or a failure is a
    note in the log, never an error. Returns "installed", "missing", "failed" or None (nothing to do)."""
    log = log or (lambda m: None)
    if not as_loaded():
        return None
    rigs = [ns for ns in _rigs() if has_control_axes(ns)]
    if not rigs:
        return None
    if _state["mirror_fix"] == "installed" and not force:
        return "installed"
    try:
        tools = _tools(rigs[0])
    except Exception as e:
        log("AS Mirror fix not installed: %s" % e)
        _state["mirror_fix"] = "failed"
        return "failed"
    fn = getattr(tools, "install_as_mirror_fix", None)
    if fn is None:
        if _state["mirror_fix"] != "missing":
            log("Note: the rig's tools have no install_as_mirror_fix yet, so AdvancedSkeleton's own Mirror is not corrected for "
                "rig 2.0.0 axes. Use Mirror pose in Rig utilities (fo4_rig_tools.mirror_pose).")
        _state["mirror_fix"] = "missing"
        return "missing"
    try:
        from . import jobs
        before = getattr(tools, "as_mirror_fix_state", lambda: {})() or {}
        # The rig's call takes no namespace (install_as_mirror_fix(quiet=False)) and returns its state dict.
        state = fn()
        if not before.get("installed") and isinstance(state, dict) and state.get("installed"):
            jobs.flag("as_mirror_fix_by_toolkit", True)      # the toolkit started the rig's watcher, so it may stop it
        # "wrapping": AS's asMirror is wrapped now (the fix itself); "installed": the session watcher that re-wraps it
        # (an idle job, GUI Maya only); "disabled": why the wrapper stood down.
        ok = (bool(state.get("wrapping") or state.get("installed")) and not state.get("disabled")) if isinstance(state, dict) else True
        _state["mirror_fix"] = "installed" if ok else "failed"
        _state["mirror_fix_state"] = state
        if ok:
            log("AdvancedSkeleton's Mirror is corrected for the FO4 rig's control axes (fo4_rig_tools.install_as_mirror_fix: %s)."
                % ({k: state.get(k) for k in ("installed", "wrapping", "disabled")} if isinstance(state, dict) else state))
        else:
            log("AS Mirror fix not active: %s" % (state,))
        return _state["mirror_fix"]
    except Exception as e:
        _state["mirror_fix"] = "failed"
        log("AS Mirror fix failed: %s: %s" % (type(e).__name__, e))
        return "failed"


# --------------------------------------------------------------------------- session and scene hooks

def offer_conversion(log=None):
    """A non-modal note per character whose animation was made on an older rig (GUI Maya only). Returns the namespaces."""
    log = log or (lambda m: None)
    found = [(ns, scene_conversions(ns)) for ns in _rigs()]
    found = [(ns, v) for ns, v in found if v]
    if not found or cmds.about(batch=True):
        return [ns for ns, _v in found]
    for ns, (old, new, steps) in found:
        text = ("%s was animated on rig %s; the scene's rig is now %s, and the rig says that animation needs converting: %s. "
                "\"Convert scene to this rig\" runs %s so the game joints keep the pose and motion the animation had."
                % (ns or "The rig", old, new, " and ".join(STEP_LABELS[k] for k in steps),
                   "both, axes first" if len(steps) > 1 else "it"))
        cmds.warning("[F4 Toolkit] " + text)
        try:
            from PySide6 import QtWidgets
            box = QtWidgets.QMessageBox()
            box.setWindowTitle("F4 Toolkit: convert the scene to this rig")
            box.setText(text)
            go = box.addButton("Convert scene to this rig", QtWidgets.QMessageBox.AcceptRole)
            box.addButton("Not now", QtWidgets.QMessageBox.RejectRole)
            box.setModal(False)

            def done(*_a, b=box, g=go, n=ns, src=old):
                if b.clickedButton() is g:
                    try:
                        convert_scene(n, log=lambda m: cmds.warning("[F4 Toolkit] " + m), source=src)
                        cmds.inViewMessage(amg="Converted the scene to this rig.", pos="topCenter", fade=True)
                    except Exception as e:
                        cmds.warning("[F4 Toolkit] Conversion failed: %s" % e)
            box.finished.connect(done)
            box.show()
            globals().setdefault("_notes", []).append(box)
        except Exception:
            pass
    return [ns for ns, _v in found]


def scene_check(log=None):
    """Stamp the scene, install the AS Mirror fix when it applies, and offer the conversion. Never raises."""
    log = log or (lambda m: cmds.warning("[F4 Toolkit] " + m))
    try:
        stamp_scene()
        install_as_mirror_fix(log)
        offer_conversion(log)
    except Exception as e:
        log("rig 2.0 axes check failed: %s" % e)


def session_start(log=None):
    """At toolkit start: the check for the open scene, and a SceneOpened job for later scenes (GUI Maya only)."""
    scene_check(log)
    if cmds.about(batch=True):
        return None
    # One job per session, kept in a registry that survives the toolkit's Reload (maya_fo4.jobs).
    from . import jobs
    return jobs.register("rig_axes_scene_check", "SceneOpened", lambda: scene_check())


def release_as_mirror_fix(log=None):
    """At toolkit close: give AS's Mirror back (the rig tools' fo4rig_as_mirror.uninstall) only when this toolkit session
    installed the fix and no FO4 rig is left in the scene. Returns True when it was released."""
    import sys
    from . import jobs
    if not jobs.flag("as_mirror_fix_by_toolkit"):
        return False
    if _rigs():
        return False
    mod = sys.modules.get("fo4rig_as_mirror")
    if mod is None or not hasattr(mod, "uninstall"):
        return False
    try:
        mod.uninstall()
        jobs.flag("as_mirror_fix_by_toolkit", None)
        _state["mirror_fix"] = None
        (log or (lambda m: None))("AdvancedSkeleton's Mirror given back (no FO4 rig left in the scene).")
        return True
    except Exception as e:
        (log or (lambda m: None))("AS Mirror fix not released: %s" % e)
        return False


def as_mirror_fix_state(namespace=""):
    """The rig tools' report of the AS Mirror wrapper (fo4_rig_tools.as_mirror_fix_state()), or None without it."""
    try:
        fn = getattr(_tools(namespace), "as_mirror_fix_state", None)
        return fn() if fn else None
    except Exception:
        return None
