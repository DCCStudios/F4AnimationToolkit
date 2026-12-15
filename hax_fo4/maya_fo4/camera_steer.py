"""Steer the rig's first person camera with Maya's own viewport navigation. Maya only.

Looking through FirstPersonCam you cannot really manipulate it: the camera rides the camera bone, which follows the
camera control Camera_M, so the rotate manipulator sits at the eye, inside the camera, and turning it swings the view
under the mouse. Steering puts a free camera (fo4SteerCam, in the scene, not in the rig) where the first person camera
is and looks through it. Alt + left drag turns the view about the eye, Alt + middle drag moves it sideways, Alt + right
drag moves it forward, as in any Maya view. After each move the camera control is set so the first person camera lands
exactly on the free camera, and keyed where Maya's Auto Key would key it. When the time changes the free camera jumps
to where the (animated) first person camera is. Maya API callbacks drive it (the free camera's attribute changes, the
time change, a new or opened scene stops steering); each change schedules one update on the next idle.

    start(namespace)  -> {"camera": steer camera, "panel": panel, "control": camera control}
    stop(namespace)   -> the panel looks through FirstPersonCam again, the free camera is deleted
    active()          -> True while steering
    key(namespace)    -> key the camera control's translate and rotate on this frame

Steering in place (rig 2.2.11 and 2.2.9-pa, enable_auto, on while the toolkit is open unless turned off in Rig
utilities): the rig camera's own channels are free, Maya's Alt navigation moves FirstPersonCam itself, and on mouse
release the move goes onto Camera_M (see the section at the end). start() and stop(), the free camera fo4SteerCam, are
the earlier way and are kept for the toolkit's clean-up of a free camera left in a session.

    enable_auto(), disable_auto(), auto_enabled(), set_auto(on)

The control lands on the free camera through the rig's own chain: at the start and at every time change the step
from the control to the first person camera is measured (camera world times the control's world inverse), and a move
sets the control's world position and rotation from that step's inverse times the free camera's world matrix, with
xform -ws, which respects the control's parents and its offsetParentMatrix. Only position and rotation are set, on the
free camera and on the control: scale stays out, so a scaled master control neither scales the free camera nor writes
scale onto the camera control.
"""
import math

import maya.cmds as cmds
import maya.utils
import maya.api.OpenMaya as om

from . import jobs

try:
    import maya.api.OpenMayaUI as omui
except Exception:                         # mayapy without the UI module
    omui = None

STEER = "fo4SteerCam"
JOB_PREFIX = "fo4_camera_steer"
AUTO_JOB = "fo4_camera_auto"              # not under JOB_PREFIX: stop() must not remove the automatic watcher
AUTO_VAR = "fo4CameraSteerAuto"           # optionVar, 1 (default) or 0
CONTROL = "Camera_M"
FIRST_PERSON = "FirstPersonCam"
CHANNELS = ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ")
SHAPE_LINKS = ("focalLength", "horizontalFilmAperture", "verticalFilmAperture", "filmFit", "nearClipPlane",
               "farClipPlane", "displayGateMask", "displayGateMaskOpacity", "displayGateMaskColor", "displayResolution")
_state = {}


def _m(node):
    return om.MMatrix(cmds.getAttr(node + ".worldMatrix[0]"))


def active():
    """Steering is on: the free camera exists, the flag is set and the callbacks are registered (a toolkit Reload
    removes the callbacks, so a stale flag alone does not count)."""
    return bool(cmds.objExists(STEER) and jobs.flag(JOB_PREFIX) and jobs._callbacks().get(JOB_PREFIX))


def _schedule(task):
    """Run task once on the next idle, however many changes ask for it before then (a drag sets six channels per
    step). Maya API callbacks, not script jobs: they report every change as it happens. _cancel(task) drops a
    pending run."""
    pending = _state.setdefault("pending", set())
    if task in pending:
        return
    pending.add(task)
    def run():
        if task not in pending:
            return                       # cancelled
        pending.discard(task)
        if active():
            task()
    maya.utils.executeDeferred(run)


def _cancel(task):
    _state.get("pending", set()).discard(task)


def _on_attr(msg, plug, _other, _data):
    if _state.get("busy") or not msg & om.MNodeMessage.kAttributeSet:
        return
    if plug.partialName(useLongNames=True).rstrip("XYZ") in ("translate", "rotate"):
        _schedule(_apply)


def _on_rig_change(msg, _plug, _other, _data):
    """The camera control or the view control changed by hand (move tool, channel box, sighted settings): the free
    camera goes to where the first person camera now is, and a pending steer move is dropped."""
    if _state.get("busy") or not msg & om.MNodeMessage.kAttributeSet:
        return
    _cancel(_apply)
    _schedule(_follow_camera)


def _on_time(*_args):
    # a steer move still pending belongs to the old frame: drop it so it cannot write (and Auto Key) the old pose here
    _cancel(_apply)
    _schedule(_follow_camera)


def _before_save(*_args):
    """The free camera is never saved, so a scene saved with a viewport on it would reopen on persp. For the save the
    viewport looks through the first person camera; _after_save points it back."""
    camera = _state.get("camera")
    if not camera or not cmds.objExists(camera):
        return
    _state["saving"] = []
    maya.utils.executeDeferred(_after_save)   # also when the save fails and kAfterSave never comes
    for p in cmds.getPanel(type="modelPanel") or []:
        try:
            if _is_steer(_panel_camera(p)):
                cmds.lookThru(p, camera)
                _state["saving"].append(p)
        except RuntimeError:
            pass


def _after_save(*_args):
    for p in _state.pop("saving", None) or []:
        try:
            if cmds.objExists(STEER) and cmds.modelPanel(p, exists=True):
                cmds.lookThru(p, STEER)
        except RuntimeError:
            pass


def _on_scene(*_args):
    # not stop() here: that removes this very callback while Maya runs it. Mark steering off now, clean up on idle.
    jobs.flag(JOB_PREFIX, None)
    _state.get("pending", set()).clear()
    maya.utils.executeDeferred(stop)


def _set_world(node, m):
    """World position and rotation of node from matrix m; its scale is left alone. The rotation is the Euler solution
    closest to the node's current one, so keyed rotation does not flip by 180 degrees between keys."""
    tm = om.MTransformationMatrix(m)
    t = tm.translation(om.MSpace.kWorld)
    order = cmds.getAttr(node + ".rotateOrder")
    cmds.xform(node, worldSpace=True, translation=(t.x, t.y, t.z))
    e = tm.rotation().reorder(order)
    cmds.xform(node, worldSpace=True, rotation=[math.degrees(a) for a in (e.x, e.y, e.z)])
    # xform -ws -ro picks its own solution; bring the local channels to the one closest to the previous value
    before = _state.get("rot_before", {}).get(node)
    if before is not None:
        now = om.MEulerRotation([math.radians(v) for v in cmds.getAttr(node + ".rotate")[0]], order)
        near = now.closestSolution(om.MEulerRotation([math.radians(v) for v in before], order))
        cmds.setAttr(node + ".rotate", *[math.degrees(a) for a in (near.x, near.y, near.z)])


def _measure():
    """The step from the control to the first person camera: camera world = step x control world."""
    _state["step"] = _m(_state["camera"]) * _m(_state["control"]).inverse()


def _rig_there():
    return cmds.objExists(_state.get("camera", "")) and cmds.objExists(_state.get("control", ""))


def _follow_camera():
    """Free camera onto the first person camera (start, time change, a hand edit of the rig)."""
    if not cmds.objExists(STEER) or not _rig_there():
        return
    _state["busy"] = True
    try:
        _measure()
        _set_world(STEER, _m(_state["camera"]))
    finally:
        _state["busy"] = False


def _keyed_channels(ctrl):
    return [a for a in CHANNELS if cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="animCurve")]


def _apply(*_args):
    """Control onto the free camera (after a navigation move). The step is measured again first: the control and the
    first person camera have not moved since the free camera did, so it is current even after sighted or pose edits."""
    if _state.get("busy") or not cmds.objExists(STEER) or not _rig_there():
        return
    _state["busy"] = True
    try:
        ctrl = _state["control"]
        _measure()
        want = _state["step"].inverse() * _m(STEER)
        _state["rot_before"] = {ctrl: cmds.getAttr(ctrl + ".rotate")[0]}
        _set_world(ctrl, want)
        if cmds.autoKeyframe(query=True, state=True):
            # Auto Key keys the channels that already have keys, as Maya's own Auto Key does
            keyed = _keyed_channels(ctrl)
            if keyed:
                cmds.setKeyframe(ctrl, attribute=keyed)
    finally:
        _state.pop("rot_before", None)
        _state["busy"] = False


def _panel():
    panel = cmds.getPanel(withFocus=True)
    if panel and cmds.getPanel(typeOf=panel) == "modelPanel":
        return panel
    visible = cmds.getPanel(visiblePanels=True) or []
    for p in cmds.getPanel(type="modelPanel") or []:
        if p in visible and cmds.modelPanel(p, query=True, camera=True).split("|")[-1].split(":")[-1].startswith(FIRST_PERSON):
            return p
    panels = [p for p in cmds.getPanel(type="modelPanel") or [] if p in visible]
    return panels[0] if panels else None


def _steer_nodes():
    """Every free camera this module made (found by its marker attribute, so a name clash cannot hide one)."""
    return cmds.ls("*.fo4SteerCamera", "*:*.fo4SteerCamera", objectsOnly=True, long=True) or []


def _add_callbacks(objs):
    """The callbacks, all or none: if one cannot be added, the ones already added are removed."""
    ids = []
    try:
        for obj in objs:
            ids.append(om.MNodeMessage.addAttributeChangedCallback(obj[0], obj[1]))
        ids.append(om.MEventMessage.addEventCallback("timeChanged", _on_time))
        for msg in (om.MSceneMessage.kBeforeNew, om.MSceneMessage.kBeforeOpen,
                    om.MSceneMessage.kBeforeRemoveReference, om.MSceneMessage.kBeforeUnloadReference):
            ids.append(om.MSceneMessage.addCallback(msg, _on_scene))
        ids.append(om.MSceneMessage.addCallback(om.MSceneMessage.kBeforeSave, _before_save))
        ids.append(om.MSceneMessage.addCallback(om.MSceneMessage.kAfterSave, _after_save))
    except Exception:
        for cb in ids:
            try:
                om.MMessage.removeCallback(cb)
            except Exception:
                pass
        raise
    return ids


def _restore_selection(selection):
    kept = [n for n in selection if cmds.objExists(n)]
    if kept:
        cmds.select(kept, replace=True)
    else:
        cmds.select(clear=True)


def start(namespace="", panel=None, select=True):
    """Steer the rig's first person camera in panel (default: the focused viewport, else one looking through the first
    person camera). select=False leaves the selection alone (automatic steering)."""
    ns = namespace + ":" if namespace and not namespace.endswith(":") else (namespace or "")
    camera, ctrl = ns + FIRST_PERSON, ns + CONTROL
    for node in (camera, ctrl):
        if not cmds.objExists(node):
            raise RuntimeError("%s does not exist: this rig has no first person camera control" % node)
    locked = [a for a in CHANNELS if cmds.getAttr("%s.%s" % (ctrl, a), lock=True)
              or cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="constraint")]
    if locked:
        raise RuntimeError("%s cannot be steered: %s locked or constrained" % (ctrl, ", ".join(locked)))
    stop()
    if cmds.objExists(":" + STEER):
        raise RuntimeError("another node is already called %s: rename it to steer the first person camera" % STEER)
    selection = cmds.ls(selection=True, long=True) or []
    current_ns = cmds.namespaceInfo(currentNamespace=True, absoluteName=True)
    made = None
    try:
        shape = cmds.listRelatives(camera, shapes=True, type="camera", fullPath=True)[0]
        cmds.namespace(setNamespace=":")      # the free camera always lives in the root namespace
        try:
            xf, sh = cmds.camera(name=STEER)
        finally:
            cmds.namespace(setNamespace=current_ns)
        made = xf
        # marked at once, so stop() finds and deletes it whatever fails after this
        cmds.addAttr(xf, longName="fo4SteerCamera", dataType="string")
        cmds.setAttr(xf + ".fo4SteerCamera", ctrl, type="string")
        xf = cmds.rename(xf, ":" + STEER)
        made = xf
        if xf.split("|")[-1] != STEER:
            raise RuntimeError("another node is already called %s" % STEER)
        sh = cmds.listRelatives(xf, shapes=True, fullPath=True)[0]
        # never saved with the scene: a save while steering writes neither the free camera nor its connections
        for node in (xf, sh):
            om.MFnDependencyNode(om.MSelectionList().add(node).getDependNode(0)).setDoNotWrite(True)
        for a in SHAPE_LINKS:
            if cmds.attributeQuery(a, node=shape, exists=True):
                try:
                    cmds.connectAttr("%s.%s" % (shape, a), "%s.%s" % (sh, a), force=True)
                except RuntimeError:
                    pass
        # a small centre of interest: Alt + left drag turns the view about the eye, not about a point far ahead
        cmds.setAttr(sh + ".centerOfInterest", 1.0)
        _state.clear()
        _state.update({"camera": cmds.ls(camera, long=True)[0], "control": cmds.ls(ctrl, long=True)[0], "busy": False})
        _follow_camera()
        watch = [(om.MSelectionList().add(xf).getDependNode(0), _on_attr),
                 (om.MSelectionList().add(ctrl).getDependNode(0), _on_rig_change)]
        view = ns + "View_M"
        if cmds.objExists(view):
            watch.append((om.MSelectionList().add(view).getDependNode(0), _on_rig_change))
        jobs.register_callback(JOB_PREFIX, lambda: _add_callbacks(watch))
        jobs.flag(JOB_PREFIX, ctrl)
        panel = panel or _panel()
        if panel:
            cmds.lookThru(panel, STEER)
        _state["panel"] = panel
    except Exception:
        try:
            stop()
        finally:
            if made and cmds.objExists(made):
                try:
                    cmds.delete(made)
                except Exception:
                    pass
            _restore_selection(selection)
        raise
    if select:
        cmds.select(ctrl, replace=True)      # S keys the camera control, the channel box shows it
    else:
        _restore_selection(selection)    # cmds.camera selects the camera it makes
    return {"camera": STEER, "panel": panel, "control": ctrl}


def stop(namespace=""):
    """Steering off. The panel goes back to the first person camera of the rig that was steered (namespace is only
    used when that is unknown, after a toolkit Reload)."""
    jobs.remove_callback(JOB_PREFIX)
    jobs.kill_prefix(JOB_PREFIX)          # script jobs of the first version, if a session still has them
    jobs.flag(JOB_PREFIX, None)
    _state.get("pending", set()).clear()
    camera = _state.get("camera")
    if not camera:
        for node in _steer_nodes():
            ctrl = cmds.getAttr(node + ".fo4SteerCamera") or ""
            guess = ctrl[:-len(CONTROL)] + FIRST_PERSON if ctrl.endswith(CONTROL) else ""
            if guess and cmds.objExists(guess):
                camera = guess
                break
    if not camera:
        ns = namespace + ":" if namespace and not namespace.endswith(":") else (namespace or "")
        camera = ns + FIRST_PERSON
    steer = set(n.split("|")[-1] for n in _steer_nodes()) | {STEER}
    panel = None
    try:
        for p in cmds.getPanel(type="modelPanel") or []:
            try:
                cam = (cmds.modelPanel(p, query=True, camera=True) or "").split("|")[-1]
                if cam in steer or cam.endswith("Shape") and cam[:-5] in steer:
                    cmds.lookThru(p, camera if cmds.objExists(camera) else "persp")
                    panel = p
            except RuntimeError as e:
                cmds.warning("[F4 Toolkit] %s was not pointed back at the first person camera: %s" % (p, e))
        for node in _steer_nodes():
            try:
                cmds.delete(node)
            except RuntimeError as e:
                cmds.warning("[F4 Toolkit] the free camera %s could not be deleted: %s" % (node, e))
    finally:
        _state.clear()
    return panel


def key(namespace=""):
    ns = namespace + ":" if namespace and not namespace.endswith(":") else (namespace or "")
    ctrl = ns + CONTROL
    cmds.setKeyframe(ctrl, attribute=list(CHANNELS))
    return ctrl


# ---- steering in place (human rig 2.2.11, power armor 2.2.9-pa; held unless selected from 2.2.12 and 2.2.10-pa)
#
# Alt navigation moves the camera only while its Camera_M is selected. The rig holds the camera's channels at 0 with
# transform limits (min = max = 0, enabled), which stop all three Alt drags (measured: 0.0 move). A lock would not do:
# a lock set in the rig cannot be lifted from a scene that references it. The toolkit lifts the limits while Camera_M is
# selected and puts them back when it is deselected, when the scene is saved, when the switch in Rig utilities is
# turned off and when the toolkit closes. It also sets them on an older rig, whose limits were off.
#
# The rig's FirstPersonCam has its own translate and rotate free and at zero (tools/fo4rig_viewaids.py free_camera,
# marked fo4Navigable), so Maya's Alt navigation moves the rig camera itself. When the mouse is released, the offset the
# navigation put on those channels is moved onto Camera_M and the channels go back to zero: the camera stays where it
# was steered, and Camera_M (keyed by Auto Key on the channels that already have keys) holds the move. One undo step per
# drag; undo puts the camera back where it was before the drag. Nothing is created: no free camera, no panel change.

INPLACE_JOB = "fo4_camera_inplace"
QUIET_S = 0.25                            # a move is taken this long after the last change (mouse wheel dolly comes in notches)
CENTRE_OF_INTEREST = 20.0                 # the rig's value (tools/fo4rig_viewaids.py): Alt + right drag shrinks it, absorb puts it back
_pending_cams = set()
_last_change = [0.0]


def auto_enabled():
    if not cmds.optionVar(exists=AUTO_VAR):
        return True
    return bool(cmds.optionVar(query=AUTO_VAR))


def navigable_cameras():
    """{camera transform: camera control} for every rig camera whose own channels Maya's navigation can move."""
    out = {}
    for cam in cmds.ls("*.fo4Navigable", recursive=True, objectsOnly=True) or []:
        short = cam.split("|")[-1]
        ns = short.rsplit(":", 1)[0] + ":" if ":" in short else ""
        if short.split(":")[-1] == FIRST_PERSON and cmds.objExists(ns + CONTROL):
            out[cmds.ls(cam, long=True)[0]] = cmds.ls(ns + CONTROL, long=True)[0]
    return out


def _offset(cam):
    return max(abs(cmds.getAttr("%s.%s" % (cam, a))) for a in CHANNELS)


def absorb(cam, ctrl):
    """Move the offset on the camera's own channels onto the camera control; the channels go back to zero and the
    camera stays where it is. One undo step, which puts the camera back where it was before the offset. Returns True
    when there was an offset to move.

    Runs in DG evaluation (maya_fo4.evalguard): with Camera_M keyed, a read in parallel evaluation handed back the
    camera's parent from before the previous move, so the move after it landed off by exactly that move (measured in a
    GUI Maya 2025: 2.2 units and 15.8 degrees after a tumble, dolly and track; getAttr -time was off by 1.3 units).
    The mode switch leaves Maya's undo queue alone (measured)."""
    if not cmds.objExists(cam) or not cmds.objExists(ctrl) or _offset(cam) < 1e-9:
        return False
    if not _keyed_channels(ctrl):
        return _absorb(cam, ctrl)         # nothing animated: the reads are current without the switch
    from .evalguard import dg_evaluation
    with dg_evaluation():
        return _absorb(cam, ctrl)


history = []                              # the last moves: what undo recorded (for tests and support)


def _absorb(cam, ctrl):
    if not cmds.objExists(cam) or not cmds.objExists(ctrl) or _offset(cam) < 1e-9:
        return False
    locked = [a for a in CHANNELS if cmds.getAttr("%s.%s" % (ctrl, a), lock=True) or not cmds.getAttr("%s.%s" % (ctrl, a), settable=True)]
    if locked:
        if _state.get("inplace_warned") != ctrl:
            cmds.warning("[F4 Toolkit] %s can't follow the first person camera: %s locked or driven. The camera keeps "
                         "the offset on its own channels." % (ctrl.split("|")[-1], ", ".join(locked)))
        _state["inplace_warned"] = ctrl
        return False
    want_cam = om.MMatrix(cmds.getAttr(cam + ".worldMatrix[0]"))
    offset = dict((a, cmds.getAttr("%s.%s" % (cam, a))) for a in CHANNELS)
    _state["busy"] = True
    try:
        # The navigation itself is not on Maya's undo queue (camera moves never are). Put the camera back at zero
        # unrecorded, then record zero -> offset -> Camera_M -> zero in one chunk, so its undo ends at zero with the old
        # Camera_M: the camera where it was before the drag.
        recording = cmds.undoInfo(query=True, state=True)
        if recording:
            cmds.undoInfo(stateWithoutFlush=False)
        try:
            for a in CHANNELS:
                cmds.setAttr("%s.%s" % (cam, a), 0.0)
            # Alt + right drag (dolly) shrinks the centre of interest, and with it the speed of the next drag
            shape = (cmds.listRelatives(cam, shapes=True, type="camera", fullPath=True) or [None])[0]
            if shape and abs(cmds.getAttr(shape + ".centerOfInterest") - CENTRE_OF_INTEREST) > 1e-6:
                try:
                    cmds.setAttr(shape + ".centerOfInterest", CENTRE_OF_INTEREST)
                except RuntimeError:
                    pass
        finally:
            if recording:
                cmds.undoInfo(stateWithoutFlush=True)
        ctrl_before = dict((a, cmds.getAttr("%s.%s" % (ctrl, a))) for a in CHANNELS)
        cmds.undoInfo(openChunk=True, chunkName="fo4 first person camera")
        try:
            for a in CHANNELS:
                cmds.setAttr("%s.%s" % (cam, a), offset[a])
            parent = om.MMatrix(cmds.getAttr(cam + ".parentMatrix[0]"))
            step = parent * _m(ctrl).inverse()             # camera parent world = step x control world
            _state["rot_before"] = {ctrl: cmds.getAttr(ctrl + ".rotate")[0]}
            try:
                _set_world(ctrl, step.inverse() * want_cam)
            except Exception:
                # half a move is worse than none: the control back, the offset stays on the camera
                for a in CHANNELS:
                    try:
                        cmds.setAttr("%s.%s" % (ctrl, a), ctrl_before[a])
                    except RuntimeError:
                        pass
                raise
            for a in CHANNELS:
                cmds.setAttr("%s.%s" % (cam, a), 0.0)
            if cmds.autoKeyframe(query=True, state=True):
                keyed = _keyed_channels(ctrl)
                if keyed:
                    cmds.setKeyframe(ctrl, attribute=keyed)
        finally:
            cmds.undoInfo(closeChunk=True)
        history.append({"camera": cam, "recording": recording, "undo name": cmds.undoInfo(query=True, undoName=True)})
        del history[:-5]
    finally:
        _state.pop("rot_before", None)
        _state["busy"] = False
    return True


def _mouse_down():
    try:
        try:
            from PySide6 import QtWidgets, QtCore
        except ImportError:
            from PySide2 import QtWidgets, QtCore
        return QtWidgets.QApplication.mouseButtons() != QtCore.Qt.NoButton
    except Exception:
        return False


def _later(fn, ms):
    try:
        try:
            from PySide6 import QtCore
        except ImportError:
            from PySide2 import QtCore
        QtCore.QTimer.singleShot(ms, fn)
    except Exception:
        maya.utils.executeDeferred(fn)


LIMIT_ATTRS = [("%s%s%sLimit" % (end, kind, ax), "%s%s%sLimitEnable" % (end, kind, ax))
               for kind in ("Trans", "Rot") for ax in "XYZ" for end in ("min", "max")]


def held(cam):
    """True when the camera's channels are held at 0 (all twelve limits enabled at 0)."""
    return all(cmds.getAttr("%s.%s" % (cam, e)) and abs(cmds.getAttr("%s.%s" % (cam, v))) < 1e-9 for v, e in LIMIT_ATTRS)


def set_held(cam, on, record=False):
    """Hold (on) or release the camera's channels. record=False keeps the change off the undo queue: only the camera
    moves are steps there."""
    on = bool(on)
    todo = [(v, e) for v, e in LIMIT_ATTRS
            if bool(cmds.getAttr("%s.%s" % (cam, e))) != on or abs(cmds.getAttr("%s.%s" % (cam, v))) > 1e-9]
    if not todo:
        return False
    recording = cmds.undoInfo(query=True, state=True) and not record
    clean = not cmds.file(query=True, modified=True)
    if recording:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        for v, e in todo:
            cmds.setAttr("%s.%s" % (cam, v), 0.0)
            cmds.setAttr("%s.%s" % (cam, e), on)
    finally:
        if recording:
            cmds.undoInfo(stateWithoutFlush=True)
        if clean:
            cmds.file(modified=False)     # selecting Camera_M is not a change to save
    return True


def hold_all():
    """Every rig camera held, whatever is selected (scene save, switch off, toolkit closed). Never raises."""
    try:
        cams = navigable_cameras()
    except Exception:
        return
    for cam in cams:
        try:
            set_held(cam, True)
        except Exception as e:
            cmds.warning("[F4 Toolkit] %s could not be held: %s" % (cam.split("|")[-1], e))


def _cameras():
    """navigable_cameras(), kept between selection changes; looked up again when a cached path is gone (a rename)."""
    cams = _state.get("cams")
    if cams is None or any(not cmds.objExists(c) or not cmds.objExists(k) for c, k in cams.items()):
        cams = _state["cams"] = navigable_cameras()
    return cams


def _on_selection(*_args):
    """Maya's API SelectionChanged event (also during undo and redo). Measured in a GUI Maya 2025: a scriptJob on
    SelectionChanged with a Python function never ran and the undo queue was empty after the next deselect; with
    compressUndo it ran at idle; the API event ran at once and left the undo queue alone. The work runs from a 0 ms
    timer: a tool that selects inside its own open undo chunk (space switch, FK/IK) gets its chunk closed first."""
    if _state.get("sel_queued") or not jobs.flag(INPLACE_JOB):
        return
    _state["sel_queued"] = True
    _later(_apply_selection, 0)


def _apply_selection():
    """Camera_M selected: its camera is free for Alt navigation. Deselected: the camera is held again; a move still
    waiting goes onto Camera_M first."""
    _state["sel_queued"] = False
    if not jobs.flag(INPLACE_JOB):
        return
    try:
        cams = _cameras()
    except Exception:
        return
    if not cams:
        return
    sel = set(cmds.ls(list(cams.values()), selection=True, long=True) or [])
    for cam, ctrl in cams.items():
        free = ctrl in sel
        try:
            if not free and _offset(cam) > 1e-9:
                _pending_cams.discard(cam)
                absorb(cam, ctrl)
                if _offset(cam) > 1e-9:
                    continue              # the move could not go onto Camera_M (warned): holding would snap it back
            set_held(cam, not free)
        except Exception as e:
            cmds.warning("[F4 Toolkit] first person camera: %s" % e)


def _absorb_pending():
    """After the drag: while a mouse button is held, or within QUIET_S of the last change (wheel notches), the
    navigation goes on, so look again shortly."""
    if not _pending_cams:
        return
    import time
    if _mouse_down() or time.time() - _last_change[0] < QUIET_S:
        _later(_absorb_pending, 60)
        return
    pending = list(_pending_cams)
    _pending_cams.clear()
    if not jobs.flag(INPLACE_JOB):
        return
    try:
        cams = navigable_cameras()
    except Exception as e:
        cmds.warning("[F4 Toolkit] first person camera: %s" % e)
        return
    for cam in pending:
        if cam in cams and not om.MGlobal.isUndoing() and not om.MGlobal.isRedoing():
            try:
                absorb(cam, cams[cam])
            except Exception as e:
                cmds.warning("[F4 Toolkit] the first person camera move did not reach %s: %s" % (cams[cam].split("|")[-1], e))


def _on_camera_attr(msg, plug, _other, _data):
    if _state.get("busy") or not msg & om.MNodeMessage.kAttributeSet:
        return
    if om.MGlobal.isUndoing() or om.MGlobal.isRedoing():
        return                            # an undo puts the offset back on purpose (see absorb)
    if plug.partialName(useLongNames=True).rstrip("XYZ") not in ("translate", "rotate"):
        return
    import time
    _last_change[0] = time.time()
    try:
        cam = om.MDagPath.getAPathTo(plug.node()).fullPathName()      # the path now: the rig may have been renamed
    except Exception:
        return
    first = not _pending_cams
    _pending_cams.add(cam)
    if first:
        _later(_absorb_pending, 30)


def _add_camera_callbacks():
    ids = []
    for cam in navigable_cameras():
        try:
            obj = om.MSelectionList().add(cam).getDependNode(0)
            ids.append(om.MNodeMessage.addAttributeChangedCallback(obj, _on_camera_attr))
        except Exception as e:
            cmds.warning("[F4 Toolkit] %s will not follow Alt navigation: %s" % (cam.split("|")[-1], e))
    return ids


def _rescan(*_args):
    """Watch the rig cameras of the scene as it is now, and hold every camera whose Camera_M is not selected. A camera
    saved with an offset on its own channels keeps it until its Camera_M is next deselected: then the whole offset goes
    onto Camera_M."""
    if not jobs.flag(INPLACE_JOB):
        return
    jobs.register_callback(INPLACE_JOB, _add_camera_callbacks)
    _state.pop("cams", None)
    _state["sel_queued"] = False
    _apply_selection()


def _rescan_later(*_args):
    maya.utils.executeDeferred(_rescan)


def enable_auto():
    """Start following the rig cameras (the toolkit calls this when it opens). Does nothing in batch or when the user
    turned it off in Rig utilities."""
    if cmds.about(batch=True) or not auto_enabled():
        return False
    if _steer_nodes():
        stop()                            # a free camera of the earlier way of steering
    jobs.flag(INPLACE_JOB, True)
    jobs.register_callback(INPLACE_JOB, _add_camera_callbacks)

    def add_scene():
        ids = []
        for msg in (om.MSceneMessage.kAfterOpen, om.MSceneMessage.kAfterNew,
                    om.MSceneMessage.kAfterCreateReference, om.MSceneMessage.kAfterLoadReference,
                    om.MSceneMessage.kAfterUnloadReference, om.MSceneMessage.kAfterRemoveReference,
                    om.MSceneMessage.kAfterImport):
            ids.append(om.MSceneMessage.addCallback(msg, _rescan_later))
        # the file is saved with the cameras held, so it opens locked without the toolkit too
        # after the save, or a save that failed or was cancelled, the timer frees Camera_M's camera again
        ids.append(om.MSceneMessage.addCallback(om.MSceneMessage.kBeforeSave, lambda *_a: (hold_all(), _on_selection())))
        return ids
    jobs.register_callback(INPLACE_JOB + "_scene", add_scene)
    jobs.register_callback(INPLACE_JOB + "_selection",
                           lambda: om.MEventMessage.addEventCallback("SelectionChanged", _on_selection))
    _rescan()
    return True


def disable_auto():
    jobs.flag(INPLACE_JOB, None)
    jobs.remove_callback(INPLACE_JOB)
    jobs.remove_callback(INPLACE_JOB + "_scene")
    jobs.remove_callback(INPLACE_JOB + "_selection")
    jobs.kill_prefix(INPLACE_JOB + "_")
    _pending_cams.clear()
    _state.pop("cams", None)
    hold_all()                            # nothing would take a move onto Camera_M now


def set_auto(on):
    """The Rig utilities switch, remembered across sessions."""
    cmds.optionVar(intValue=(AUTO_VAR, 1 if on else 0))
    if on:
        enable_auto()
    else:
        disable_auto()
