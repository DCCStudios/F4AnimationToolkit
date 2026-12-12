"""Space switching that keeps a control where it is in the world.

Plain function API (the F4 Toolkit's space switcher is a window on top of this):

    from maya_fo4 import space_switch as ss
    ss.list_space_controls()                      # what the rig says can switch space
    ss.switch_space(["Weapon_R"], "LeftHand")                           # on the current frame
    ss.switch_space(["Weapon_R"], "World", mode="range", start=10, end=40)
    ss.switch_space(["WeaponMagazine_R"], "LeftHand", mode="all")

Where the data comes from, in this order:

  1. fo4RigInfo.spaceSwitch, a JSON string the rig build writes. One entry per control:
     the plug to set and key (an enum named "space" on the control), the enum names in
     order, the target transform per space and the default space.
  2. EXTRA_TABLE below and data/space_switch_extra.json: entries in the same shape for
     controls a rig does not describe (AdvancedSkeleton follow attributes can go here).
  3. A rig from before that contract: Weapon_R through Main.weaponSpace.

The three modes:

  "current"  Keys the old space and the control on the frame before, the new space and
             the matched control on this frame. World transform is the same before and
             after on both frames, so there is no pop. Later keys keep their values and
             are read in the new space.
  "range"    Re-spaces the control from start to end and keeps its world motion on every
             keyed frame. Keys every frame, or only the times that already had keys.
             The space key sits on the start frame. The old space is keyed on the frame
             before, and again after the end when restore_after is set.
  "all"      The same over the control's whole key range, and the space becomes one
             static value.

Everything goes through maya.cmds inside one undo chunk, so undo and redo both work.
The current time and the selection are put back. Keys go to the animation layer Maya
would key: the selected layer the control is a member of, else BaseAnimation. The report
names it. Select the layer you want before you switch.
"""
import json
import math
import os

import maya.api.OpenMaya as om
import maya.cmds as cmds

RIG_INFO = "fo4RigInfo"
RIG_INFO_ATTR = "spaceSwitch"
DEFAULT_PLUG_ATTR = "space"
EXTRA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "space_switch_extra.json")
CHANNELS = ("tx", "ty", "tz", "rx", "ry", "rz")
WORLD_TOLERANCE = (1e-3, 0.01)      # units, degrees: a larger world change after a switch is reported as not kept
GROUPS = ("ik", "weapon", "weapon_parts", "other")
GROUP_LABELS = {"ik": "IK hands and feet", "weapon": "Weapon", "weapon_parts": "Weapon parts", "other": "Other"}
# Rig 2.2.0: the IK hand and foot controls in the table ("kind": "ik"), named as an animator reads them.
IK_LABELS = {"IKArm_L": "Left hand IK", "IKArm_R": "Right hand IK", "IKLeg_L": "Left foot IK", "IKLeg_R": "Right foot IK"}

# Entries for controls a rig does not list. Same keys as a fo4RigInfo.spaceSwitch entry:
#   {"control": "IKArm_L", "plug": "IKArm_L.follow", "spaces": ["Main", "Chest"],
#    "values": {"Main": 0, "Chest": 10}, "group": "other"}
# "values" is only needed when the plug is not an enum.
EXTRA_TABLE = []

# A rig built before the contract: one control, switched through an attribute on Main.
LEGACY_TABLE = [{"control": "Weapon_R", "plug": "Main.weaponSpace", "group": "weapon", "default": "RightHand"}]


def set_space_static(entry, space, key_time=None):
    """Give the entry's plug one value with no world match: remove its keys, set it, key it once if asked."""
    node, attr = entry["key_plug"].rsplit(".", 1)
    if cmds.keyframe(node, attribute=attr, query=True, keyframeCount=True):
        cmds.cutKey(node, attribute=attr, clear=True)
    cmds.setAttr(entry["key_plug"], entry["values"][space])
    if key_time is not None:
        _key_space(entry, key_time, space)


class SpaceSwitchError(RuntimeError):
    pass


# --------------------------------------------------------------------------- reading the rig

def _short(node):
    return node.split("|")[-1]


def _bare(node):
    return _short(node).split(":")[-1]


def _ns_of(node):
    short = _short(node)
    return short.rsplit(":", 1)[0] if ":" in short else ""


def _ns_name(namespace, name):
    return "%s:%s" % (namespace, name) if namespace else name


def _resolve(namespace, name):
    """Long name of the one node called name in this namespace, or None."""
    if not name:
        return None
    for cand in (_ns_name(namespace, name), name):
        try:
            found = cmds.ls(cand, long=True) or []
        except Exception:
            found = []
        if len(found) == 1:
            return found[0]
    return None


def _guess_group(control):
    name = _bare(control)
    if name.split("_")[0] in ("Weapon", "WeaponLeft"):
        return "weapon"
    if name.startswith("Weapon"):
        return "weapon_parts"
    return "other"


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [v for v in value.split(":") if v]
    return list(value)


def _raw_entries(data):
    """Bring the JSON into a flat list of dicts, whichever of the plausible shapes it has."""
    if isinstance(data, dict):
        for key in ("controls", "entries", "spaceSwitch"):
            if key in data and isinstance(data[key], (list, dict)):
                return _raw_entries(data[key])
        out = []
        for control, entry in data.items():
            if isinstance(entry, dict):
                e = dict(entry)
                e.setdefault("control", control)
                out.append(e)
        return out
    if isinstance(data, list):
        return [dict(e) for e in data if isinstance(e, dict)]
    return []


def _normalise(raw, namespace, source):
    """One table entry -> the dict the rest of this module uses, or None when it does not fit the scene."""
    name = raw.get("control") or raw.get("name") or raw.get("ctrl")
    control = _resolve(namespace, name)
    if control is None:
        return None
    plug = raw.get("plug") or raw.get("attr") or raw.get("attribute") or DEFAULT_PLUG_ATTR
    if "." in plug:
        plug_node, plug_attr = plug.split(".", 1)
        plug_node = _resolve(namespace, plug_node)
    else:
        plug_node, plug_attr = control, plug
    if plug_node is None or not cmds.attributeQuery(plug_attr, node=plug_node, exists=True):
        return None
    spaces_raw = raw.get("spaces") or raw.get("enumNames") or raw.get("names") or raw.get("enum")
    targets = {}
    listed = []
    for item in _as_list(spaces_raw):
        if isinstance(item, dict):
            label = item.get("name") or item.get("space") or item.get("label")
            listed.append(label)
            if item.get("target"):
                targets[label] = item["target"]
        else:
            listed.append(str(item))
    raw_targets = raw.get("targets")
    if isinstance(raw_targets, dict):
        targets.update(raw_targets)
    elif isinstance(raw_targets, list):
        for label, target in zip(listed, raw_targets):
            if isinstance(target, dict):
                target = target.get("target") or target.get("node")
            if target:
                targets[label] = target
    values = dict(raw.get("values") or {})
    is_enum = cmds.attributeQuery(plug_attr, node=plug_node, enum=True)
    if is_enum:
        # The attribute itself is the authority on names and order.
        live = (cmds.attributeQuery(plug_attr, node=plug_node, listEnum=True) or [""])[0].split(":")
        spaces = []
        index = 0
        for label in live:
            if "=" in label:
                label, number = label.split("=", 1)
                index = int(number)
            spaces.append(label)
            values[label] = index
            index += 1
    else:
        spaces = [s for s in listed if s in values]
    if not spaces:
        return None
    # A proxy plug stores its value elsewhere. Keys are read and written there.
    key_plug = "%s.%s" % (plug_node, plug_attr)
    storage = raw.get("storage")
    if storage and "." in storage:
        s_node, s_attr = storage.split(".", 1)
        s_node = _resolve(namespace, s_node)
        if s_node and cmds.attributeQuery(s_attr, node=s_node, exists=True):
            key_plug = "%s.%s" % (s_node, s_attr)
    default = raw.get("defaultName") if raw.get("defaultName") in spaces else raw.get("default")
    if isinstance(default, (int, float)) and not isinstance(default, bool):
        by_value = {v: k for k, v in values.items()}
        default = by_value.get(default, spaces[0])
    if default not in spaces:
        default = spaces[0]
    group = raw.get("group") or raw.get("kind") or raw.get("type") or raw.get("category") or _guess_group(control)
    group = str(group).lower().replace(" ", "_")
    if group in ("weaponpart", "weapon_part", "weaponparts", "part", "parts"):
        group = "weapon_parts"
    if group not in GROUPS:
        group = "other"
    return {
        "control": control,
        "name": _bare(control),
        "namespace": namespace,
        "plug": "%s.%s" % (plug_node, plug_attr),
        "key_plug": key_plug,
        "bone": raw.get("bone"),
        "spaces": spaces,
        "values": values,
        "targets": {k: (_resolve(namespace, v) or v) for k, v in targets.items()},
        "default": default,
        "group": group,
        "source": source,
        "label": IK_LABELS.get(_bare(control), _bare(control)) if group == "ik" else _bare(control),
        # {space: control}: following that space means following that control (rig 2.2.0 IK hands: RightHand -> IKArm_R).
        "cycle_guard": {k: (_resolve(namespace, v) or v) for k, v in (raw.get("cycleGuard") or {}).items()}
        if isinstance(raw.get("cycleGuard"), dict) else {},
    }


def _rig_info_nodes():
    try:
        return cmds.ls(RIG_INFO, recursive=True) or []
    except Exception:
        return [n for n in (cmds.ls(RIG_INFO, "*:" + RIG_INFO) or [])]


def _extra_entries():
    out = list(EXTRA_TABLE)
    try:
        with open(EXTRA_FILE, "r") as fh:
            out += _raw_entries(json.load(fh))
    except Exception:
        pass
    return out


def list_space_controls(namespace=None):
    """Every space-switchable control in the scene, as a list of entry dicts.

    namespace limits the answer to one character (None: all of them). The list is sorted
    by group (weapon, weapon parts, other) and then by name.
    """
    entries = {}
    notes = []

    def add(raw, ns, source):
        entry = _normalise(raw, ns, source)
        if entry is not None and entry["control"] not in entries:
            entries[entry["control"]] = entry

    namespaces = set()
    for info in _rig_info_nodes():
        ns = _ns_of(info)
        namespaces.add(ns)
        if not cmds.attributeQuery(RIG_INFO_ATTR, node=info, exists=True):
            continue
        try:
            data = json.loads(cmds.getAttr("%s.%s" % (info, RIG_INFO_ATTR)) or "[]")
        except Exception as e:
            notes.append("%s.%s is not valid JSON: %s" % (info, RIG_INFO_ATTR, e))
            continue
        for raw in _raw_entries(data):
            add(raw, ns, "rig")
    if not namespaces:
        namespaces.add("")
        for main in cmds.ls("Main", recursive=True, long=False) or []:
            namespaces.add(_ns_of(main))
    for ns in sorted(namespaces):
        for raw in _extra_entries():
            add(raw, ns, "table")
        for raw in LEGACY_TABLE:
            add(raw, ns, "legacy")
    out = [e for e in entries.values() if namespace is None or e["namespace"] == namespace]
    out.sort(key=lambda e: (GROUPS.index(e["group"]), e["namespace"], e["name"]))
    return out


def find_entry(control, entries=None):
    """The entry for a control given by any of its names, or None."""
    found = cmds.ls(control, long=True) or []
    if len(found) != 1:
        return None
    for e in entries if entries is not None else list_space_controls():
        if e["control"] == found[0]:
            return e
    return None


def current_space(entry, time=None):
    """Name of the space the entry's plug has now (or at a time)."""
    value = cmds.getAttr(entry["key_plug"]) if time is None else cmds.getAttr(entry["key_plug"], time=time)
    return _space_of_value(entry, value)


def _space_of_value(entry, value):
    best = None
    for name in entry["spaces"]:
        v = entry["values"][name]
        if best is None or abs(v - value) < abs(entry["values"][best] - value):
            best = name
    return best


# --------------------------------------------------------------------------- transforms

def world_matrix(node):
    return om.MMatrix(cmds.getAttr(node + ".worldMatrix[0]"))


def matrix_error(a, b):
    """(distance, angle in degrees) between two world matrices."""
    ta = om.MTransformationMatrix(a)
    tb = om.MTransformationMatrix(b)
    d = (ta.translation(om.MSpace.kWorld) - tb.translation(om.MSpace.kWorld)).length()
    qa = ta.rotation(asQuaternion=True)
    qb = tb.rotation(asQuaternion=True)
    dot = abs(qa.x * qb.x + qa.y * qb.y + qa.z * qb.z + qa.w * qb.w)
    return d, math.degrees(2.0 * math.acos(min(1.0, dot)))


def _settable_channels(node):
    """Translate and rotate channels that can be set and keyed (rig revision 5 made dead channels non-keyable)."""
    return [a for a in CHANNELS if cmds.getAttr("%s.%s" % (node, a), settable=True) and cmds.getAttr("%s.%s" % (node, a), keyable=True)]


def check_space_proxies(controls):
    """Refuse a duplicated control whose space proxy drives another control's storage (fo4_rig_tools.check_space_proxy,
    rig revision 5). Without the rig tools nothing is checked."""
    try:
        from . import importer
        mod = importer.rig_tools_module()
    except Exception:
        mod = None
    fn = getattr(mod, "check_space_proxy", None) if mod else None
    if fn is None:
        return False
    for c in controls:
        name = c if isinstance(c, str) else c.get("control") or c.get("name")
        # Only a proxy can drive another control's storage. A space enum that lives on the control itself (a rig
        # whose space table has no "storage" entries) has nothing to check.
        try:
            if not cmds.attributeQuery("space", node=name, exists=True) or not cmds.addAttr(name + ".space", query=True,
                                                                                               usedAsProxy=True):
                continue
        except Exception:
            continue
        try:
            fn(name)
        except RuntimeError as e:
            raise SpaceSwitchError("%s: %s Switch the original control, not a copy." % (name, e))
        except Exception as e:
            # A fault inside the rig tools' check is not a reason to refuse the switch: say so and go on unchecked.
            cmds.warning("[Space switch] the rig tools' duplicate check failed on %s (%s: %s); switching without it."
                         % (name, type(e).__name__, e))
    return True


def _has_pivots(node):
    for attr in ("rotatePivot", "scalePivot", "rotatePivotTranslate", "scalePivotTranslate"):
        if max(abs(v) for v in cmds.getAttr("%s.%s" % (node, attr))[0]) > 1e-9:
            return True
    return False


def closest_euler(e, previous):
    """The Euler rotation equal to e that lies closest to previous, per channel.

    MEulerRotation.closestSolution is not safe near gimbal lock: from (0, -90, 0) it turned
    (-64.95, -85.59, 65.03) into (0.04, -85.59, 0.04), a different rotation 4.74 degrees away
    (found on the COM bone of a first person additive clip, whose first frame is the reference
    pose, exactly at Y -90). Here the two Euler solutions of e are unwrapped by whole turns
    toward previous, which never changes the rotation, and the nearer one is taken.

    At gimbal lock (the middle angle of the order at +-90 degrees) the rotation has a whole family of
    solutions: the first and last angles of the order turn about the same axis, so only their sum or
    difference counts. The decomposition picks one split of it (audit A9: (100, -90, 0) when the
    previous value was (30, -90, 70)). There the first and last angles move along the family to the
    point nearest previous. Near lock only part of that move keeps every matrix entry within 1e-7, and
    the largest such part is taken, so the result follows previous continuously as lock nears."""
    two_pi = 2.0 * math.pi
    prev = (previous.x, previous.y, previous.z)

    def unwrap(vals):
        return [c + two_pi * round((p - c) / two_pi) for c, p in zip(vals, prev)]

    def dist(vals):
        return sum((v - p) ** 2 for v, p in zip(vals, prev))

    target = om.MEulerRotation(e.x, e.y, e.z, e.order).asMatrix()

    def same(vals):
        m = om.MEulerRotation(vals[0], vals[1], vals[2], e.order).asMatrix()
        return max(abs(m[i] - target[i]) for i in range(16)) < 1e-7

    def change(vals):
        m = om.MEulerRotation(vals[0], vals[1], vals[2], e.order).asMatrix()
        return max(abs(m[i] - target[i]) for i in range(16))

    cands = [unwrap([c.x, c.y, c.z]) for c in (om.MEulerRotation(e.x, e.y, e.z, e.order), e.alternateSolution())]
    first, middle, last = _ORDER_AXES[e.order]
    for base in list(cands):
        off_lock = abs(abs(math.remainder(base[middle], two_pi)) - math.pi / 2)
        if off_lock > 1e-2:
            continue
        # Which pairing is the family: first + a with last + a, or with last - a. The wrong one turns the rotation by
        # about the probe; the right one only by the probe times the distance from lock.
        errs = {}
        for s in (1.0, -1.0):
            probe = list(base)
            probe[first] += 1e-3
            probe[last] += s * 1e-3
            errs[s] = change(probe)
        s = min(errs, key=errs.get)
        if errs[s] > 0.25 * errs[-s]:
            continue
        # The family is (first + a + whole turns, last + s * a + whole turns). Only d = first - s * last is fixed,
        # up to whole turns, so the point nearest previous splits d's offset from previous evenly over both.
        d = math.remainder((base[first] - prev[first]) - s * (base[last] - prev[last]), two_pi)
        moved = list(base)
        moved[first] = prev[first] + d / 2.0
        moved[last] = prev[last] - s * d / 2.0
        if same(moved):
            cands.append(moved)
            continue
        # Near (not at) lock only part of that move keeps the matrix within the tolerance: take the largest part
        # that does, so the result moves toward previous continuously as the middle angle nears lock.
        a = ((prev[first] - base[first]) + s * (prev[last] - base[last])) / 2.0
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            trial = list(base)
            trial[first] += mid * a
            trial[last] += s * mid * a
            if same(trial):
                lo = mid
            else:
                hi = mid
        if lo > 0.0:
            trial = list(base)
            trial[first] += lo * a
            trial[last] += s * lo * a
            cands.append(trial)
    best = min(cands, key=dist)
    return om.MEulerRotation(best[0], best[1], best[2], e.order)


# Axis indices (x 0, y 1, z 2) of the first, middle and last rotation of each MEulerRotation order.
_ORDER_AXES = {om.MEulerRotation.kXYZ: (0, 1, 2), om.MEulerRotation.kYZX: (1, 2, 0), om.MEulerRotation.kZXY: (2, 0, 1),
               om.MEulerRotation.kXZY: (0, 2, 1), om.MEulerRotation.kYXZ: (1, 0, 2), om.MEulerRotation.kZYX: (2, 1, 0)}


def _current_euler(node):
    r = cmds.getAttr(node + ".rotate")[0]
    return om.MEulerRotation(math.radians(r[0]), math.radians(r[1]), math.radians(r[2]), cmds.getAttr(node + ".rotateOrder"))


def set_world_matrix(node, world, channels=None, previous=None):
    """Put a transform at a world matrix by setting its free translate and rotate channels.

    previous is the Euler rotation of the frame before. The solution closest to it is used,
    which keeps the rotation curves continuous. Returns the Euler rotation that was set.
    """
    channels = _settable_channels(node) if channels is None else channels
    if previous is None:
        previous = _current_euler(node)
    if _has_pivots(node):
        cmds.xform(node, worldSpace=True, matrix=[world[i] for i in range(16)])
        e = closest_euler(_current_euler(node), previous)
        t = cmds.getAttr(node + ".translate")[0]
    else:
        # parentInverseMatrix is inverse(offsetParentMatrix * parent world) in Maya 2020 and later (measured in Maya
        # 2025), so a control whose axes come from an offset parent matrix is handled here as well.
        local = world * om.MMatrix(cmds.getAttr(node + ".parentInverseMatrix[0]"))
        tm = om.MTransformationMatrix(local)
        tv = tm.translation(om.MSpace.kTransform)
        t = (tv.x, tv.y, tv.z)
        rot = tm.rotation(asQuaternion=True).asMatrix()
        ra = cmds.getAttr(node + ".rotateAxis")[0]
        if max(abs(v) for v in ra) > 1e-12:
            rot = om.MEulerRotation([math.radians(v) for v in ra]).asMatrix().inverse() * rot
        if cmds.nodeType(node) == "joint":
            jo = cmds.getAttr(node + ".jointOrient")[0]
            if max(abs(v) for v in jo) > 1e-12:
                rot = rot * om.MEulerRotation([math.radians(v) for v in jo]).asMatrix().inverse()
        e = om.MTransformationMatrix(rot).rotation(asQuaternion=False)
        e = closest_euler(e.reorder(cmds.getAttr(node + ".rotateOrder")), previous)
    values = {"tx": t[0], "ty": t[1], "tz": t[2],
              "rx": math.degrees(e.x), "ry": math.degrees(e.y), "rz": math.degrees(e.z)}
    for a in channels:
        cmds.setAttr("%s.%s" % (node, a), values[a])
    return e


# --------------------------------------------------------------------------- keys and layers

def _key_count(node, attr):
    return cmds.keyframe(node, attribute=attr, query=True, keyframeCount=True) or 0


def _key_times(node, attrs):
    times = set()
    for a in attrs:
        for t in cmds.keyframe(node, attribute=a, query=True, timeChange=True) or []:
            times.add(float(t))
    return sorted(times)


def _hold_keys(jobs, time):
    """Keys at time that do not change any channel: inserted on a curve, plain on a channel
    with no keys. The scene is moved to that time first, so a plain key takes the value the
    channel has there, on whichever animation layer receives it."""
    cmds.currentTime(time, edit=True)
    for job in jobs:
        node = job["entry"]["control"]
        for attr in job["channels"]:
            if _key_count(node, attr):
                cmds.setKeyframe(node, attribute=attr, time=time, insert=True)
            else:
                cmds.setKeyframe(node, attribute=attr, time=time)


def _key_space(entry, time, space):
    node, attr = entry["key_plug"].rsplit(".", 1)
    cmds.setKeyframe(node, attribute=attr, time=time, value=entry["values"][space])
    cmds.keyTangent(node, attribute=attr, time=(time, time), outTangentType="step")


def _layers():
    return cmds.ls(type="animLayer") or []


def _layer_state():
    return [(l, cmds.animLayer(l, q=True, selected=True), cmds.animLayer(l, q=True, preferred=True)) for l in _layers()]


def _select_base_layer():
    root = cmds.animLayer(q=True, root=True)
    for layer in _layers():
        on = layer == root
        cmds.animLayer(layer, e=True, selected=on, preferred=on)
    return root


def _restore_layers(state):
    for layer, selected, preferred in state:
        if cmds.objExists(layer):
            cmds.animLayer(layer, e=True, selected=selected, preferred=preferred)


def _keyed_layer(node, attr, time, base_first=False):
    """Name of the animation layer whose curve holds a key for this channel at this time."""
    plug = "%s.%s" % (node, attr)
    layers = _layers()
    if not layers:
        return "no animation layers"
    root = cmds.animLayer(q=True, root=True)
    affected = cmds.animLayer([plug], q=True, affectedLayers=True) or []
    if base_first and root in affected:
        for curve in cmds.animLayer(root, q=True, findCurveForPlug=plug) or []:
            if cmds.keyframe(curve, q=True, time=(time, time), keyframeCount=True):
                return root
    for layer in affected:
        if layer == root:
            continue
        for curve in cmds.animLayer(layer, q=True, findCurveForPlug=plug) or []:
            if cmds.keyframe(curve, q=True, time=(time, time), keyframeCount=True):
                return layer
    return cmds.animLayer(q=True, root=True) or "BaseAnimation"


# --------------------------------------------------------------------------- the switch

def _key_controls(job, frame):
    cmds.setKeyframe(job["entry"]["control"], attribute=job["channels"], time=frame)


def _order(entries):
    """Weapon controls first, then by depth in the DAG, so parents are placed before children."""
    return sorted(entries, key=lambda e: (GROUPS.index(e["group"]), e["control"].count("|"), e["name"]))


def _place_all(jobs, frame, tolerance=1e-7, passes=4):
    """Match every job's control to its stored world matrix on the current frame.

    A control may follow another control of the same call, through the DAG or through its
    space target. The loop repeats until nothing moves any more.
    """
    for _ in range(passes):
        worst = 0.0
        for job in jobs:
            target = job["world"].get(frame)
            if target is None:
                continue
            job["euler"] = set_world_matrix(job["entry"]["control"], target, job["channels"], job.get("euler"))
        for job in jobs:
            target = job["world"].get(frame)
            if target is None:
                continue
            d, r = matrix_error(world_matrix(job["entry"]["control"]), target)
            job["frame_error"] = (d, r)
            worst = max(worst, d, math.radians(r))
        if worst < tolerance:
            break
    for job in jobs:
        if job["world"].get(frame) is None:
            continue
        d, r = job.get("frame_error", (0.0, 0.0))
        job["max_position_error"] = max(job["max_position_error"], d)
        job["max_rotation_error"] = max(job["max_rotation_error"], r)


def _frame_list(start, end):
    out = []
    f = float(start)
    while f <= float(end) + 1e-9:
        out.append(f)
        f += 1.0
    return out


def refuse_cycles(controls, space, entries=None, time=None):
    """Refuse a switch that would make two controls follow each other (rig 2.2.0: the left IK hand in RightHand while the
    right IK hand is in LeftHand, through the table's cycleGuard). Raises SpaceSwitchError with the sentence to show."""
    known = entries if entries is not None else list_space_controls()
    chosen = []
    for c in controls if isinstance(controls, (list, tuple)) else [controls]:
        e = c if isinstance(c, dict) else find_entry(c, known)
        if e is not None and space in e["spaces"]:
            chosen.append(e)
    switching = {e["control"]: space for e in chosen}
    by_control = {e["control"]: e for e in known}
    for e in chosen:
        other = e.get("cycle_guard", {}).get(space)
        o = by_control.get(other) if other else None
        if o is None:
            continue
        o_space = switching.get(o["control"]) or current_space(o, time)
        if o.get("cycle_guard", {}).get(o_space) == e["control"]:
            raise SpaceSwitchError(
                "%s cannot follow %s while %s follows %s: the two would follow each other. Put %s in another space "
                "(%s) first; nothing was changed." % (e.get("label") or e["name"], space, o.get("label") or o["name"], o_space,
                                                       o.get("label") or o["name"], ", ".join(x for x in o["spaces"] if x != o_space)))


def switch_space(controls, space, mode="current", start=None, end=None, every_frame=True,
                 restore_after=False, layer="active", euler_filter=True, entries=None, log=None):
    """Switch the space of controls and keep their world transforms. Runs in DG evaluation
    (see evalguard.dg_evaluation). Arguments and result as for _switch_space below."""
    from .evalguard import dg_evaluation
    check_space_proxies(controls if isinstance(controls, (list, tuple)) else [controls])
    with dg_evaluation():
        return _switch_space(controls, space, mode, start, end, every_frame, restore_after, layer, euler_filter, entries, log)


def _switch_space(controls, space, mode="current", start=None, end=None, every_frame=True,
                  restore_after=False, layer="active", euler_filter=True, entries=None, log=None):
    """Switch the space of one or more controls and keep their world transforms.

    controls       control names, or entry dicts from list_space_controls()
    space          name of the target space. A control that has no such space is skipped.
    mode           "current", "range" or "all" (see the module text)
    start, end     frame range for "range". Default: the playback range.
    every_frame    "range" and "all": key every frame (True) or only times that had keys
    restore_after  "range": key the old space again on the frame after the end
    layer          kept for callers that pass it. Keys always go where Maya would key.
    euler_filter   "all": run Maya's Euler filter on the rotation curves afterwards. Inside a
                   range the rotations are always chained frame to frame.

    Returns a report: {"mode", "space", "start", "end", "layer", "controls": [per control]}.
    """
    log = log or (lambda m: None)
    if mode not in ("current", "range", "all"):
        raise SpaceSwitchError("Unknown mode %r. Use current, range or all." % mode)
    known = entries if entries is not None else list_space_controls()
    refuse_cycles(controls, space, known, start if mode == "range" else None)
    jobs = []
    report = {"mode": mode, "space": space, "controls": [], "layer": None, "start": None, "end": None}
    for c in controls:
        entry = c if isinstance(c, dict) else find_entry(c, known)
        if entry is None:
            report["controls"].append({"control": str(c), "skipped": "not a space-switchable control"})
            continue
        if space not in entry["spaces"]:
            report["controls"].append({"control": entry["name"], "skipped": "has no space named %s" % space})
            continue
        channels = _settable_channels(entry["control"])
        if not channels:
            report["controls"].append({"control": entry["name"], "skipped": "every channel is locked"})
            continue
        if cmds.getAttr(entry["key_plug"], lock=True):
            report["controls"].append({"control": entry["name"], "skipped": "%s is locked" % entry["plug"]})
            continue
        jobs.append({"entry": entry, "channels": channels, "world": {}, "max_position_error": 0.0,
                     "max_rotation_error": 0.0, "keys": 0})
    jobs = _order(jobs_entries(jobs))
    if not jobs:
        return report

    now = cmds.currentTime(query=True)
    selection = cmds.ls(selection=True, long=True) or []
    autokey = cmds.autoKeyframe(query=True, state=True)
    gui = not cmds.about(batch=True)
    layer_state = None
    cmds.undoInfo(openChunk=True, chunkName="FO4 space switch")
    try:
        cmds.autoKeyframe(state=False)
        if gui:
            cmds.refresh(suspend=True)
        if layer_state is not None:
            _select_base_layer()
        if mode == "current":
            _switch_current(jobs, space, now, report)
        else:
            _switch_range(jobs, space, mode, start, end, every_frame, restore_after, euler_filter, report, now)
        sample = None
        for job in jobs:
            if job.get("skipped"):
                continue
            if sample is None and job.get("key_frame") is not None:
                sample = _keyed_layer(job["entry"]["control"], job["channels"][0], job["key_frame"], layer == "base")
        report["layer"] = sample or "no keys set"
    finally:
        try:
            cmds.currentTime(now, edit=True)
            if layer_state is not None:
                _restore_layers(layer_state)
            cmds.autoKeyframe(state=autokey)
            if selection:
                cmds.select([s for s in selection if cmds.objExists(s)], replace=True)
            else:
                cmds.select(clear=True)
        finally:
            if gui:
                cmds.refresh(suspend=False)
            cmds.undoInfo(closeChunk=True)
    for job in jobs:
        row = {"control": job["entry"]["name"], "from": job.get("from"), "to": space, "keys": job["keys"],
               "max_position_error": job["max_position_error"], "max_rotation_error_deg": job["max_rotation_error"]}
        if job.get("skipped"):
            row["skipped"] = job["skipped"]
        if job.get("note"):
            row["note"] = job["note"]
        row["kept"] = row["max_position_error"] <= WORLD_TOLERANCE[0] and row["max_rotation_error_deg"] <= WORLD_TOLERANCE[1]
        report["controls"].append(row)
        if row.get("skipped"):
            log("%s: %s" % (row["control"], row["skipped"]))
        elif row["kept"]:
            log("%s: %s to %s, %d keyed frames, held in place (largest world change %.2e units, %.2e degrees)"
                % (row["control"], row["from"], space, row["keys"], row["max_position_error"], row["max_rotation_error_deg"]))
        else:
            log("WARNING %s: %s to %s on %d keyed frames, but NOT kept in place: it moved by up to %.4f units and %.3f degrees "
                "(a locked or limited channel cannot follow)" % (row["control"], row["from"], space, row["keys"],
                                                                 row["max_position_error"], row["max_rotation_error_deg"]))
    return report


def jobs_entries(jobs):
    """Give each job the sort keys of its entry (group, control path, name)."""
    for job in jobs:
        job["group"] = job["entry"]["group"]
        job["control"] = job["entry"]["control"]
        job["name"] = job["entry"]["name"]
    return jobs


def _step_across(job, time):
    """Stepped out tangents on the control's keys at time, the last frame before its space changes.

    The space key is stepped, so between this frame and the next the control is still read in the
    old space while its channels would interpolate towards values meant for the new space. That
    swings the control through an arbitrary pose between the two frames (90 degrees on a weapon
    part in the test). With the channels stepped as well, the control holds this frame's pose until
    the next frame, where space and channels change together."""
    ctrl = job["entry"]["control"]
    for a in job["channels"]:
        try:
            if cmds.keyframe(ctrl, attribute=a, time=(time, time), query=True, keyframeCount=True):
                cmds.keyTangent(ctrl, attribute=a, time=(time, time), outTangentType="step")
        except Exception:
            continue


def _switch_current(jobs, space, frame, report):
    before = frame - 1.0
    report["start"] = before
    report["end"] = frame
    cmds.currentTime(before, edit=True)
    for job in jobs:
        job["space_before"] = current_space(job["entry"])
    cmds.currentTime(frame, edit=True)
    live = []
    for job in jobs:
        entry = job["entry"]
        job["from"] = current_space(entry)
        if job["from"] == space:
            job["skipped"] = "already in %s on frame %g" % (space, frame)
            continue
        job["world"][frame] = world_matrix(entry["control"])
        live.append(job)
    # Hold what is there on both frames, then change the space, then match on this frame.
    _hold_keys(live, before)
    _hold_keys(live, frame)
    done = set()
    for job in live:
        entry = job["entry"]
        if entry["key_plug"] in done:
            continue
        done.add(entry["key_plug"])
        _key_space(entry, before, job["space_before"])
        _key_space(entry, frame, space)
    cmds.currentTime(frame, edit=True)
    _place_all(live, frame)
    for job in live:
        _key_controls(job, frame)
        job["keys"] = 2
        job["key_frame"] = frame
        _step_across(job, before)


def _switch_range(jobs, space, mode, start, end, every_frame, restore_after, euler_filter, report, now):
    whole = mode == "all"
    for job in jobs:
        entry = job["entry"]
        times = _key_times(entry["control"], job["channels"])
        if whole:
            if not times:
                job["frames"] = [now]
                job["note"] = "no keys, matched on the current frame only"
                job["static"] = True
            elif every_frame:
                job["frames"] = _frame_list(math.floor(times[0]), math.ceil(times[-1]))
            else:
                job["frames"] = times
        else:
            s = cmds.playbackOptions(q=True, minTime=True) if start is None else float(start)
            e = cmds.playbackOptions(q=True, maxTime=True) if end is None else float(end)
            if e < s:
                raise SpaceSwitchError("The range ends before it starts (%g to %g)." % (s, e))
            job["range"] = (s, e)
            if every_frame:
                job["frames"] = _frame_list(s, e)
            else:
                job["frames"] = sorted(set([s, e] + [t for t in times if s <= t <= e]))
    if not whole:
        report["start"], report["end"] = jobs[0]["range"]
    else:
        report["start"] = min(job["frames"][0] for job in jobs)
        report["end"] = max(job["frames"][-1] for job in jobs)

    # Pass 1: where is everything now.
    frames = sorted(set(f for job in jobs for f in job["frames"]))
    for f in frames:
        cmds.currentTime(f, edit=True)
        for job in jobs:
            if f in job["frames"] or f == job["frames"][0]:
                job["world"][f] = world_matrix(job["entry"]["control"])
    for job in jobs:
        entry = job["entry"]
        first, last = job["frames"][0], job["frames"][-1]
        job["from"] = current_space(entry, first)
        job["space_before"] = current_space(entry, first - 1.0)
        job["space_after"] = current_space(entry, last + 1.0)
        job["world"] = {f: m for f, m in job["world"].items() if f in job["frames"]}

    # The keys around the range keep their values. Inside it the old keys go.
    if not whole:
        edges = {}
        for job in jobs:
            edges.setdefault(job["frames"][0] - 1.0, []).append(job)
            edges.setdefault(job["frames"][-1] + 1.0, []).append(job)
        for t in sorted(edges):
            _hold_keys(edges[t], t)
    for job in jobs:
        ctrl = job["entry"]["control"]
        if job.get("static"):
            continue
        first, last = job["frames"][0], job["frames"][-1]
        if every_frame:
            for a in job["channels"]:
                if _key_count(ctrl, a):
                    cmds.cutKey(ctrl, attribute=a, time=(first, last), clear=True)
    done = set()
    for job in jobs:
        entry = job["entry"]
        if entry["key_plug"] in done:
            continue
        done.add(entry["key_plug"])
        node, attr = entry["key_plug"].rsplit(".", 1)
        if whole:
            if _key_count(node, attr):
                cmds.cutKey(node, attribute=attr, clear=True)
            cmds.setAttr(entry["key_plug"], entry["values"][space])
        else:
            first, last = job["frames"][0], job["frames"][-1]
            if _key_count(node, attr):
                cmds.cutKey(node, attribute=attr, time=(first - 1.0, last + (1.0 if restore_after else 0.0)), clear=True)
            _key_space(entry, first - 1.0, job["space_before"])
            _key_space(entry, first, space)
            if restore_after:
                _key_space(entry, last + 1.0, job["space_after"])

    # Pass 2: put everything back where it was, frame by frame.
    for f in frames:
        cmds.currentTime(f, edit=True)
        _place_all(jobs, f)
        for job in jobs:
            if f not in job["world"]:
                continue
            if not job.get("static"):
                _key_controls(job, f)
                job["keys"] += 1
                job["key_frame"] = f
    if not whole:
        for job in jobs:
            if job.get("static"):
                continue
            first, last = job["frames"][0], job["frames"][-1]
            if job["space_before"] != space:
                _step_across(job, first - 1.0)
            if restore_after and job["space_after"] != space:
                _step_across(job, last)
    if whole and euler_filter:
        curves = []
        for job in jobs:
            if job.get("static"):
                continue
            for a in job["channels"]:
                if a.startswith("r"):
                    curves += cmds.keyframe(job["entry"]["control"], attribute=a, query=True, name=True) or []
        if len(curves) >= 3:
            cmds.filterCurve(curves)


def measure_world(controls, frames):
    """World matrices of controls on frames: {control: {frame: MMatrix}}. Restores the current time."""
    now = cmds.currentTime(query=True)
    out = dict((c, {}) for c in controls)
    undo_on = cmds.undoInfo(query=True, state=True)
    if undo_on:
        cmds.undoInfo(stateWithoutFlush=False)      # looking is not something to undo
    try:
        for f in frames:
            cmds.currentTime(f, edit=True)
            for c in controls:
                out[c][f] = world_matrix(c)
    finally:
        cmds.currentTime(now, edit=True)
        if undo_on:
            cmds.undoInfo(stateWithoutFlush=True)
    return out


# --------------------------------------------------------------------------- the weapon carries the hands (rig 2.2.2)

WEAPON_SPACE = "Weapon"
HAND_CONTROLS = {"L": "IKArm_L", "R": "IKArm_R"}
HAND_NAMES = {"L": "left", "R": "right"}
WEAPON_FREE_SPACES = ("COG", "World")     # spaces of the weapon control that do not follow a hand


def weapon_hand_entries(namespace=None, entries=None):
    """{"L": entry, "R": entry} of the IK hand controls whose space has a Weapon entry (rig 2.2.2), else {}."""
    known = entries if entries is not None else list_space_controls(namespace=namespace)
    out = {}
    for side, name in HAND_CONTROLS.items():
        for e in known:
            if e["name"] == name and (namespace is None or e.get("namespace", "") == (namespace or "")) and WEAPON_SPACE in e["spaces"]:
                out[side] = e
    return out


def weapon_entry(hand_entries, entries=None):
    """The entry of the control the hands' Weapon space follows: the hand's cycleGuard for Weapon (the rig's statement),
    else its Weapon target, else Weapon_R. None when the rig has no such control in its table."""
    known = entries if entries is not None else list_space_controls()
    for e in hand_entries.values():
        name = e.get("cycle_guard", {}).get(WEAPON_SPACE) or e.get("targets", {}).get(WEAPON_SPACE)
        ns = e.get("namespace", "")
        for cand in (name, _resolve(ns, "Weapon_R")):
            if not cand:
                continue
            for w in known:
                if w["control"] == cand or (w["name"] == _bare(cand) and w.get("namespace", "") == ns):
                    return w
    return None


def _tools_function(namespace, name):
    """fo4_rig_tools.<name> of the rig in this namespace, or None (rig tools not found, or a rig without it)."""
    try:
        from . import importer
        tools = importer.rig_tools_module(namespace or None)
    except Exception:
        return None
    return getattr(tools, name, None) if tools is not None else None


def _call_tools(fn, **kwargs):
    import inspect
    try:
        params = inspect.signature(fn).parameters
        if not any(p.kind == p.VAR_KEYWORD for p in params.values()):
            kwargs = {k: v for k, v in kwargs.items() if k in params}
    except (TypeError, ValueError):
        pass
    return fn(**kwargs)


def weapon_drives_hands(namespace="", hands=("L", "R"), weapon_space="COG", mode="current", start=None, end=None, log=None,
                        use_rig=True):
    """The weapon control carries the IK hands: the weapon control goes to weapon_space (COG or World, never a hand) and
    the chosen IK hands to Weapon space, both with their world pose kept (mode "current", "range" or "all" as for
    switch_space). The rig's fo4_rig_tools.weapon_drives_hands does it when the rig has it (its refusals are raised as
    they are); otherwise this module does the same two switches. Returns a report."""
    log = log or (lambda m: None)
    if weapon_space not in WEAPON_FREE_SPACES:
        raise SpaceSwitchError("The weapon control cannot carry the hands while it follows a hand (%s): use COG or World." % weapon_space)
    known = list_space_controls(namespace=namespace)
    hand_entries = weapon_hand_entries(namespace, known)
    chosen = [h for h in hands if h in hand_entries]
    if not chosen:
        raise SpaceSwitchError("This rig's IK hands have no Weapon space (rig 2.2.2 adds it); nothing was changed.")
    fn = _tools_function(namespace, "weapon_drives_hands") if use_rig else None
    if fn is not None:
        frames = _frames_for(mode, start, end, [hand_entries[h] for h in chosen] + [weapon_entry(hand_entries, known)])
        res = _guarded_rig_call(fn, "FO4 weapon drives the hands (rig)", namespace=_ns_prefix(namespace), hands=tuple(chosen),
                                weapon_space=weapon_space, frames=frames)
        log("The rig's weapon_drives_hands: %s" % (res,))
        return {"by": "rig", "hands": chosen, "weapon_space": weapon_space, "result": res}
    weapon = weapon_entry(hand_entries, known)
    if weapon is None:
        raise SpaceSwitchError("The rig names no weapon control for the Weapon space; nothing was changed.")
    report = {"by": "toolkit", "hands": chosen, "weapon_space": weapon_space, "weapon": weapon["name"], "steps": []}
    cmds.undoInfo(openChunk=True, chunkName="FO4 weapon drives the hands")
    try:
        if current_space(weapon, start if mode == "range" else None) != weapon_space:
            report["steps"].append(switch_space([weapon], weapon_space, mode=mode, start=start, end=end, entries=known, log=log))
        report["steps"].append(switch_space([hand_entries[h] for h in chosen], WEAPON_SPACE, mode=mode, start=start, end=end,
                                            entries=list_space_controls(namespace=namespace), log=log))
    finally:
        cmds.undoInfo(closeChunk=True)
    return report


def hands_drive_weapon(namespace="", hands=("L", "R"), hand_space=None, weapon_space=None, mode="current", start=None, end=None,
                       log=None, use_rig=True):
    """The inverse: the IK hands leave Weapon space (to hand_space, default each hand's own default) and the weapon control
    goes back to following a hand (weapon_space, default its own default), pose kept. Through the rig's
    fo4_rig_tools.hands_drive_weapon when it has one. Returns a report."""
    log = log or (lambda m: None)
    known = list_space_controls(namespace=namespace)
    hand_entries = weapon_hand_entries(namespace, known)
    chosen = [h for h in hands if h in hand_entries]
    if not chosen:
        raise SpaceSwitchError("This rig's IK hands have no Weapon space (rig 2.2.2 adds it); nothing was changed.")
    fn = _tools_function(namespace, "hands_drive_weapon") if use_rig else None
    if fn is not None and set(chosen) != set(hand_entries) and not _takes(fn, "hands"):
        fn = None          # rig 2.2.2's function moves every hand that is in Weapon space; one hand only is the toolkit's job
    if fn is not None:
        weapon = weapon_entry(hand_entries, known)
        w_space = weapon_space if weapon is not None and weapon_space in weapon["spaces"] else (weapon["default"] if weapon else "RightHand")
        h_space = hand_space if hand_space in ("COG", "World") else "COG"
        frames = _frames_for(mode, start, end, [hand_entries[h] for h in chosen] + ([weapon] if weapon else []))
        res = _guarded_rig_call(fn, "FO4 hands drive the weapon (rig)", namespace=_ns_prefix(namespace), hands=tuple(chosen),
                                weapon_space=w_space, hands_space=h_space, frames=frames)
        log("The rig's hands_drive_weapon: %s" % (res,))
        return {"by": "rig", "hands": chosen, "result": res}
    weapon = weapon_entry(hand_entries, known)
    report = {"by": "toolkit", "hands": chosen, "steps": []}
    cmds.undoInfo(openChunk=True, chunkName="FO4 hands drive the weapon")
    try:
        by_space = {}
        for h in chosen:
            e = hand_entries[h]
            to = hand_space if hand_space in e["spaces"] else (e["default"] if e["default"] != WEAPON_SPACE else e["spaces"][0])
            by_space.setdefault(to, []).append(e)
        for to, group in by_space.items():
            report["steps"].append(switch_space(group, to, mode=mode, start=start, end=end, entries=list_space_controls(namespace=namespace), log=log))
        if weapon is not None:
            to = weapon_space if weapon_space in weapon["spaces"] else weapon["default"]
            # Only once no hand follows the weapon any more (the refusal would stop it otherwise).
            report["steps"].append(switch_space([weapon], to, mode=mode, start=start, end=end, entries=list_space_controls(namespace=namespace), log=log))
    finally:
        cmds.undoInfo(closeChunk=True)
    return report


def _guarded_rig_call(fn, chunk, **kwargs):
    """Call a rig tools function inside one undo chunk of our own. The rig's functions do one switch after another and do
    not roll back an earlier switch when a later one fails: on any failure the chunk is undone (only when it holds
    something, so an early refusal never undoes the user's last action), and the rig's sentence is raised as it is."""
    error = None
    cmds.undoInfo(openChunk=True, chunkName=chunk)
    try:
        try:
            res = _call_tools(fn, **kwargs)
        except Exception as e:      # RuntimeError for the rig's refusals; anything else is a failure part way too
            error = e
    finally:
        cmds.undoInfo(closeChunk=True)
    if error is not None:
        try:
            if cmds.undoInfo(query=True, undoName=True) == chunk:
                cmds.undo()
        except Exception:
            pass
        raise SpaceSwitchError(str(error))
    return res


def _takes(fn, name):
    import inspect
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind == p.VAR_KEYWORD for p in params.values())


def _frames_for(mode, start, end, entries=()):
    """The frames for the rig's functions, always a list: the rig's frames=None switches the current frame without keys,
    while the toolkit's modes key. "current": this frame; "range": start to end; "all": every whole frame from the
    first to the last key of the controls involved (this frame when none has keys)."""
    if mode == "current":
        return [cmds.currentTime(query=True)]
    if mode == "range":
        s = cmds.playbackOptions(q=True, minTime=True) if start is None else float(start)
        e = cmds.playbackOptions(q=True, maxTime=True) if end is None else float(end)
        return [s + i for i in range(int(round(e - s)) + 1)]
    times = []
    for e in entries:
        if e:
            times += _key_times(e["control"], _settable_channels(e["control"]) or list(CHANNELS))
    if not times:
        return [cmds.currentTime(query=True)]
    return _frame_list(math.floor(min(times)), math.ceil(max(times)))


def _ns_prefix(namespace):
    return (namespace.rstrip(":") + ":") if namespace else ""
