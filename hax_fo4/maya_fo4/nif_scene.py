"""NIF animation in Maya: import a NIF with its sequences as keys, edit, export the sequences back into a NIF.

    from maya_fo4 import nif_scene as ns
    rep = ns.import_nif(r"...\\crowbarpickup_animobj.nif")       # a group fo4Nif_<file> with the node tree and meshes
    ns.sequences(rep["group"])                                    # the sequences and where they sit on the timeline
    ns.show_sequence(rep["group"], "Open")                        # playback range = that sequence
    ns.export_nif(rep["group"], r"...\\out.nif")                  # the source file with the scene's sequences

The file is read twice: nif_reader gives the node tree and meshes (the code the weapon and prop tools use), nif_anim
gives the animation and writes the file. Nothing here touches a rig; a NIF skinned to the character's bones is shown
with prop_attach, and nif_anim.NifDoc.rebind_bones changes which bones it names.

Sequences on the timeline
  Every sequence gets its own stretch of frames on the one scene timeline, in file order, with a gap between them.
  layout={"Open": 100} (or {1: 100}, by position in the file) puts one where the caller wants it; the others are laid
  out around it, never on top of it. Stretches never overlap or touch: the functions here refuse that.
  A sequence's time t in seconds sits at frame start_frame + (t - start_time) * fps, at the scene's frame rate; a
  time within a thousandth of a frame of a whole frame goes on the whole frame (the files' float32 times sit a hair
  off the 30 fps grid). A node that any sequence moves has keys in every sequence's stretch: its own keys there, or
  two holding keys where that sequence does not move it. So scrubbing a stretch shows that sequence alone.
  The list of sequences is kept on the group as text (attribute fo4NifData), not as timeline bookmarks: bookmarks are
  the HKX exporter's annotations and would be written into the clip. Each record has a number ("id") and remembers
  which sequence of the file it came from by position, since a file can hold two sequences of one name. A sequence
  is addressed by its id, or by its name when only one has that name.

How keys come in
  translation   linear keys: linear tangents. Quadratic keys: the stored tangents (see nif_anim.KeyGroup.at).
                Constant keys: stepped. TBC keys: linear between keys (their curve shape is not reproduced).
  rotation      XYZ rotation keys: straight onto rotateX, rotateY, rotateZ (Maya rotate order xyz composes the three
                angles the way the files do: verified against the rest poses of the vanilla files).
                Quaternion keys: the game turns along the arc between two keys, three Euler curves do not. So the
                channel comes in with a key on every key time AND on every whole frame between them, each read
                from the arc; Maya then shows the game's motion to within what one frame of Euler interpolation
                differs. These extra keys are Maya's picture only: an untouched channel exports its source keys.
  scale         the one NIF scale on scaleX, scaleY and scaleZ.
  A part a channel leaves to the interpolator's own value is held at that value; a part it does not drive at all
  is held at the node's rest value.
  Key values are written in Maya's internal units (centimetres, radians), which are the file's numbers, so the
  scene's linear and angular units do not matter.
  Channels that are not node transforms (visibility, shader and particle floats, colours) are not shown in Maya.
  They stay in the file: export carries them unchanged.

How keys go out
  Per sequence and node, export decides between "as the source had it" and "read from the scene". Nothing is stored
  for this: the scene is compared with the file itself.
    as the source  the node's keys in the stretch are what import writes for that file (keys_match: same keys, each
                   on its frame, each value within one float32 step of the file's, same tangent kinds, same slopes on
                   the file's curved keys, no weighted tangents), nothing but its own keys drives it (no animation
                   layer, constraint, expression or connected offset parent matrix), and its rotate order, rotate
                   axis, pivots, shear, joint orientation and offset parent matrix are as import left them.
    from the scene everything else. The node's local matrix (with its offset parent matrix) is read on every whole
                   frame of the stretch and on every key time the node has between frames (baked files key off the
                   grid), and written as linear keys (translation, quaternion rotation, scale); a part that stays
                   still gets no keys and its value in the interpolator instead. resample=True reads every source
                   channel this way.
                   Stepped stretches stay steps: where every attribute of a part that changes between two frames
                   is governed by a key with a step out tangent, the part jumps. Translation and scale whose every
                   change is such a jump are written with constant keys; rotation, and parts where steps and
                   moving stretches mix, with two linear keys one float32 step apart at the jump. Import turns such
                   a pair back into a step (see _place), so steps survive any number of exports and imports.
  A node the file did not animate becomes a channel only in the sequences in whose stretch it has keys (or, when a
  constraint or layer drives it, in every sequence). In the other sequences nothing is written for it: the game
  then leaves the node where the last sequence put it, which is what a vanilla sequence without that node does.
  Keys that lie in no sequence's frames are not written; export names them (stray_keys).
  Times are seconds: (frame - start_frame) / fps. A sequence whose length in frames still matches its source keeps
  the source's start and stop time to the last bit.

Safety
  The frame rate at import is remembered; export, and every function that turns frames into seconds, refuses when
  the scene's rate has changed since (frames would mean other times).
  A hash of the source file is kept on the group (attribute fo4NifSourceHash), written outside the undo queue: the
  file on disk cannot be undone, so the note of what it is must not be either. When the file on disk is not the one
  the note describes (a later export was undone, or made after the scene was last saved, or the file was replaced),
  export stops with NifSourceChanged and three ways on: build on the .bak that is the recorded file, take the file on
  disk as the source (accept_source), or name another base. Because the decision above compares the scene with the
  base file itself, each of these gives a correct file: what the scene holds differently from the base is written
  from the scene.
  Files are written beside the target and swapped in (write_file); a file that was there is copied to <name>.bak
  (.bak1, .bak2, ...) first. Backups are never deleted by the tool.
  A group whose import did not finish cannot be exported, and a list with no sequences is never written over a
  file that has sequences unless the caller says allow_empty=True.
  A group in a namespace or from a referenced scene works like any other: export reads it; changes to its sequence
  list are reference edits kept in the scene that references it.
"""
import hashlib
import json
import math
import os
import shutil
import stat

from . import nif_anim as na
from . import nif_reader as nr
from . import weapon_assembly as wa

SCENE_ATTR = "fo4NifScene"
DATA_ATTR = "fo4NifData"
SOURCE_ATTR = "fo4NifSource"
BLOCK_ATTR = "fo4NifBlock"
NODES_ATTR = "fo4NifNodeIds"        # on the group: the UUIDs of the nodes the import made (JSON list)
HASH_ATTR = "fo4NifSourceHash"      # sha1 of the source file the record describes; written outside the undo queue
JUMP_GAP = 5e-5        # seconds: two keys of a channel closer than this are a jump
JUMP_FRAMES = 1e-3     # frames: where the first key of a ramp-then-jump pair sits before the jump in Maya
TRS = ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ", "scaleX", "scaleY", "scaleZ")
DEFAULT_GAP = 10
PROPS = ("text_keys", "cycle_type", "frequency", "weight", "accum_root")       # of a sequence, besides its keys and times
PROP_WORDS = {"text_keys": "text keys", "cycle_type": "way of playing", "frequency": "frequency", "weight": "weight",
              "accum_root": "accum root"}
SNAP = 1e-3            # frames: a key this near a whole frame goes on it


class NifSceneError(Exception):
    pass


def scene_fps():
    import maya.mel as mel
    return float(mel.eval("currentTimeUnitToFPS"))


def snap_frame(f):
    r = round(f)
    return float(r) if abs(f - r) < SNAP else float(f)


# --------------------------------------------------------------------------- the scene's record

def find_scenes():
    """The NIF groups in the scene: [{"group", "source", "name"}]. Found by their marker attribute, so a group that
    was renamed, sits in a namespace (also a nested one) or comes from a referenced scene is found too."""
    cmds = wa._cmds()
    out = []
    for g in sorted(set(cmds.ls("*." + SCENE_ATTR, objectsOnly=True, recursive=True, long=True) or [])):
        if cmds.nodeType(g) == "transform" and cmds.attributeQuery(DATA_ATTR, node=g, exists=True):
            out.append({"group": g, "source": cmds.getAttr("%s.%s" % (g, SOURCE_ATTR)) or "", "name": g.split("|")[-1]})
    return out


def scene_data(group):
    cmds = wa._cmds()
    if not group or not cmds.objExists(group) or not cmds.attributeQuery(DATA_ATTR, node=group, exists=True):
        raise NifSceneError("%s is not an imported NIF (no %s attribute)." % (group, DATA_ATTR))
    data = json.loads(cmds.getAttr("%s.%s" % (group, DATA_ATTR)) or "{}")
    if not data.get("complete"):
        raise NifSceneError("%s was not imported completely (the import failed or was interrupted). Remove it and import the NIF "
                            "again." % group.split("|")[-1])
    return data


def set_scene_data(group, data):
    cmds = wa._cmds()
    cmds.setAttr("%s.%s" % (group, DATA_ATTR), json.dumps(data), type="string")


def sequences(group):
    """The sequences of an imported NIF, in file order: dicts with id, name, start_frame, end_frame, cycle_type,
    frequency, start_time, stop_time, text_keys [[seconds, text]], channels (nodes it moved in the source)."""
    return scene_data(group).get("sequences", [])


def label(data, rec):
    """The name to show for a sequence: its name, with its place among the sequences of that name when there are more."""
    same = [r for r in data.get("sequences", []) if r["name"] == rec["name"]]
    if len(same) < 2:
        return rec["name"]
    return "%s (%d of %d)" % (rec["name"], [r["id"] for r in same].index(rec["id"]) + 1, len(same))


def _find(data, seq):
    """A sequence record by id (a number) or by name (when only one has it)."""
    recs = data.get("sequences", [])
    if isinstance(seq, bool) or seq is None:
        raise NifSceneError("No such sequence.")
    if isinstance(seq, (int, float)):
        for rec in recs:
            if rec["id"] == int(seq):
                return rec
        raise NifSceneError("No sequence with the number %d." % int(seq))
    hits = [rec for rec in recs if rec["name"] == seq]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise NifSceneError("No sequence named %s." % seq)
    raise NifSceneError("%d sequences are named %s; say which by its number (id): %s." % (len(hits), seq, ", ".join(str(r["id"]) for r in hits)))


def _check_fps(data):
    now, then = scene_fps(), float(data.get("fps") or 0.0)
    if then and abs(now - then) > 1e-6:
        raise NifSceneError("The scene was at %g frames a second when this NIF was imported and is at %g now, so its frames no longer "
                            "mean the same times. Set the scene back to %g (Maya may have moved the keys when the rate changed: check "
                            "them), or remove the NIF and import it again at the new rate." % (then, now, then))
    return now


def _check_overlap(data, start, end, ignore_id=None, what="The sequence"):
    for r in data.get("sequences", []):
        if r["id"] == ignore_id:
            continue
        if start <= r["end_frame"] and end >= r["start_frame"]:
            raise NifSceneError("%s would cover frames %g to %g, which meet those of %s (%g to %g). Each sequence needs its own "
                                "frames, with at least one free frame between two of them." % (what, start, end, label(data, r),
                                                                                              r["start_frame"], r["end_frame"]))


def _check_name(text, what="A name"):
    try:
        na.check_text(text)
    except na.NifFormatError as e:
        raise NifSceneError("%s: %s." % (what, e))


def nodes_of(group):
    """{NIF node name: Maya transform} of a NIF group (the first of a name wins, as the game looks names up).
    The nodes are the ones the import made: the group keeps their UUIDs (attribute fo4NifNodeIds), so a copy made
    with Edit > Duplicate, which carries the same attributes but gets a UUID of its own, is never taken for the node.
    When none of the UUIDs is found below the group (a group made by an earlier version, a duplicate of a whole group,
    or a scene whose import gave the nodes new UUIDs), every transform below it that carries a block number counts."""
    cmds = wa._cmds()
    below = set([cmds.ls(group, long=True)[0]] + (cmds.listRelatives(group, allDescendents=True, type="transform", fullPath=True) or []))
    found = []
    if cmds.attributeQuery(NODES_ATTR, node=group, exists=True):
        try:
            ids = json.loads(cmds.getAttr("%s.%s" % (group, NODES_ATTR)) or "[]")
        except ValueError:
            ids = []
        for uid in ids:
            found += [n for n in (cmds.ls(uid, long=True) or []) if n in below]
    if not found:
        found = sorted(below)
    rows = []
    for n in found:
        if cmds.attributeQuery(BLOCK_ATTR, node=n, exists=True):
            rows.append((cmds.getAttr("%s.%s" % (n, BLOCK_ATTR)), n))
    out = {}
    for _i, n in sorted(rows):
        name = cmds.getAttr(n + ".fo4NifName") or ""
        if name and name not in out:
            out[name] = n
    return out


# --------------------------------------------------------------------------- keys in

def closest_euler(e, prev):
    """The same rotation as the xyz angles e (radians), written with the angles nearest to prev: whole turns added
    per axis, or the other solution (x + pi, pi - y, z + pi). Exact, also at 90 degrees of Y, where Maya's own
    closestSolution returns a rotation up to 1.4 degrees off (measured on InsSynthProduction.nif)."""
    if prev is None:
        return tuple(e)
    two_pi = 2.0 * math.pi
    best, best_d = None, None
    for cand in (e, (e[0] + math.pi, math.pi - e[1], e[2] + math.pi)):
        c = tuple(v + two_pi * round((p - v) / two_pi) for v, p in zip(cand, prev))
        d = sum(abs(a - b) for a, b in zip(c, prev))
        if best is None or d < best_d:
            best, best_d = c, d
    return best


def _quat_euler(q):
    import maya.api.OpenMaya as om
    e = om.MQuaternion(q[1], q[2], q[3], q[0]).asEulerRotation()
    return (e.x, e.y, e.z)


def rest_of(block):
    """{"t", "r", "s"} of a NIF node's own transform as Maya holds it (internal units, xyz angles in radians), computed
    from the file's numbers alone, so import and export get the same values."""
    import maya.api.OpenMaya as om
    r, s, t = block.rotation, block.scale, block.translation
    m = om.MMatrix([s * r[0], s * r[3], s * r[6], 0.0, s * r[1], s * r[4], s * r[7], 0.0, s * r[2], s * r[5], s * r[8], 0.0,
                    t[0], t[1], t[2], 1.0])
    tm = om.MTransformationMatrix(m)
    e = tm.rotation()
    return {"t": tuple(tm.translation(om.MSpace.kTransform)), "r": (e.x, e.y, e.z), "s": tuple(tm.scale(om.MSpace.kTransform))}


def _place(keys, f0, start_time, fps, value_of):
    """[[frame, key, step]] for a key list. A key goes on the whole frame it is within SNAP of.
    Two keys less than JUMP_GAP seconds apart are a jump. Maya cannot hold two keys that close (its time has ticks of
    1/141,120,000 s, and a float32 step at frame 1 is smaller), so: the one of the two that is nearer a whole frame
    stays where it is, and the other sits JUMP_FRAMES away from it (a jump that takes a thousandth of a frame instead
    of no time). When the first of the two repeats the value of the key before it (held, then the jump), it is left
    out and that key before gets a step instead, which Maya holds exactly."""
    out = []
    n = len(keys)
    forced = {}
    for i, k in enumerate(keys):
        exact = f0 + (k[0] - start_time) * fps
        f = forced.get(i, snap_frame(exact))
        if i + 1 < n and 0 <= keys[i + 1][0] - k[0] < JUMP_GAP and i not in forced:
            exact2 = f0 + (keys[i + 1][0] - start_time) * fps
            if abs(exact - round(exact)) <= abs(exact2 - round(exact2)):
                p1 = snap_frame(exact)
                p2 = p1 + JUMP_FRAMES
            else:
                p2 = snap_frame(exact2)
                p1 = p2 - JUMP_FRAMES
            forced[i + 1] = p2
            if out and max(abs(a - b) for a, b in zip(value_of(out[-1][1]), value_of(k))) <= 1e-7:
                out[-1][2] = True
                continue
            f = p1
        out.append([f, k, False])
    seen = {}
    for row in out:                      # two keys that still share a frame keep their own times
        seen[row[0]] = seen.get(row[0], 0) + 1
    for row in out:
        if seen[row[0]] > 1:
            row[0] = f0 + (row[1][0] - start_time) * fps
    return out


def _channel_keys(doc, seq, cb, rest, fps, f0, f1):
    """{attr: [(frame, value, kind, in tangent, out tangent)]} for one node in one sequence. kind: "linear", "hold",
    "step" or "curve". Tangents are per key interval (as the file stores them), None when not "curve".
    Values in Maya's internal units (the file's numbers; angles in radians). cb None: the sequence does not move the
    node, everything holds the rest value. This is what import writes and what export compares the scene with."""
    out = {}

    def hold(attrs, values):
        for a, v in zip(attrs, values):
            out[a] = [(f0, v, "hold", None, None)] if f1 - f0 < 1e-6 else [(f0, v, "hold", None, None), (f1, v, "hold", None, None)]

    def group(attrs, g, same=False):
        kind = {na.KEY_LINEAR: "linear", na.KEY_QUADRATIC: "curve", na.KEY_CONST: "step", na.KEY_TBC: "linear"}[g.interp]
        w = g.width
        placed = _place(g.keys, f0, seq.start_time, fps, lambda k: k[1:1 + w])
        for i, a in enumerate(attrs):
            c = 0 if same else i
            rows = []
            for fk, k, step in placed:
                if step and kind == "curve":
                    # held, then a jump: the curve still arrives at this key by the file's tangent
                    rows.append((fk, k[1 + c], "curve_step", k[1 + 2 * w + c], None))
                elif step:
                    rows.append((fk, k[1 + c], "step", None, None))
                elif kind == "curve":
                    rows.append((fk, k[1 + c], kind, k[1 + 2 * w + c], k[1 + w + c]))
                else:
                    rows.append((fk, k[1 + c], kind, None, None))
            out[a] = _pad(rows, f0, f1)

    ch = doc.transform_channel(cb) if cb is not None else None
    t_attrs, r_attrs, s_attrs = TRS[0:3], TRS[3:6], TRS[6:9]
    if ch is None:
        hold(t_attrs, rest["t"])
        hold(r_attrs, rest["r"])
        hold(s_attrs, rest["s"])
        return out
    ib, data = ch
    # translation
    if data is not None and data.translations.keys:
        group(t_attrs, data.translations)
    elif not any(na.is_unset(v) for v in ib.translation):
        hold(t_attrs, ib.translation)
    else:
        hold(t_attrs, rest["t"])
    # rotation
    if data is not None and data.rot_type == na.KEY_XYZ and data.xyz:
        for a, g in zip(r_attrs, data.xyz):
            if g.keys:
                group((a,), g)
            else:
                hold((a,), (0.0,))
    elif data is not None and data.quat_keys:
        constant = data.rot_type == na.KEY_CONST
        rows = {a: [] for a in r_attrs}
        state = {"prev": None}

        def put(f, q, kind):
            e = closest_euler(_quat_euler(q), state["prev"])
            state["prev"] = e
            for a, v in zip(r_attrs, e):
                rows[a].append((f, v, kind, None, None))
        placed = _place(data.quat_keys, f0, seq.start_time, fps, lambda k: k[1:5])
        for i, (fk, k, step) in enumerate(placed):
            put(fk, k[1:5], "step" if (constant or step) else "linear")
            if constant or step or i == len(placed) - 1:
                continue
            # the arc between this key and the next, on every whole frame between them
            fn_, kn = placed[i + 1][0], placed[i + 1][1]
            f = math.floor(fk + SNAP) + 1.0
            while f < fn_ - SNAP:
                put(f, na.quat_slerp(k[1:5], kn[1:5], (f - fk) / (fn_ - fk)), "linear")
                f += 1.0
        for a in r_attrs:
            out[a] = _pad(rows[a], f0, f1)
    elif not any(na.is_unset(v) for v in ib.rotation):
        hold(r_attrs, _quat_euler(ib.rotation))
    else:
        hold(r_attrs, rest["r"])
    # scale
    if data is not None and data.scales.keys:
        group(s_attrs, data.scales, same=True)
    elif not na.is_unset(ib.scale):
        hold(s_attrs, (ib.scale,) * 3)
    else:
        hold(s_attrs, rest["s"])
    return out


def _pad(rows, f0, f1):
    """Keys that do not reach the ends of the sequence's stretch get a holding key there, so the neighbour
    sequences do not bleed in. Keys the file holds outside the sequence's own times are left out of the picture."""
    rows = sorted(rows, key=lambda r: r[0])
    if not rows:
        return rows
    inside = [r for r in rows if f0 - SNAP <= r[0] <= f1 + SNAP]
    if not inside:
        near = rows[0] if rows[0][0] > f1 else rows[-1]
        inside = [(f0, near[1], "hold", None, None)]
    rows = inside
    # Outside its keys a channel holds its first and last value (the file's tangents there lead nowhere): the end
    # keys go flat towards the holding keys.
    if rows[0][0] > f0 + 1e-6:
        if rows[0][2] in ("curve", "curve_step"):
            rows[0] = rows[0][:3] + (0.0, rows[0][4])
        rows.insert(0, (f0, rows[0][1], "hold", None, None))
    if rows[-1][0] < f1 - 1e-6:
        if rows[-1][2] == "curve":
            rows[-1] = rows[-1][:4] + (0.0,)
        rows.append((f1, rows[-1][1], "hold", None, None))
    return rows


def _curve_fn(cmds, node, attr, first_frame):
    """The MFnAnimCurve of an attribute; the curve is created (by a command, so undo removes it) when there is none."""
    import maya.api.OpenMaya as om
    import maya.api.OpenMayaAnim as oma
    plug = "%s.%s" % (node, attr)
    curves = cmds.listConnections(plug, source=True, destination=False, type="animCurve") or []
    if not curves:
        cmds.setKeyframe(node, attribute=attr, time=first_frame)
        curves = cmds.listConnections(plug, source=True, destination=False, type="animCurve") or []
        cmds.keyTangent(curves[0], edit=True, weightedTangents=False)
    sel = om.MSelectionList()
    sel.add(curves[0])
    return oma.MFnAnimCurve(sel.getDependNode(0))


def _write_attr_keys(cmds, node, attr, rows, fps):
    """Set the keys of one attribute for one sequence's stretch (values in internal units), replacing what was there
    in that stretch."""
    import maya.api.OpenMaya as om
    import maya.api.OpenMayaAnim as oma
    if not rows:
        return 0
    A = oma.MFnAnimCurve
    unit = om.MTime.uiUnit()
    if cmds.listConnections("%s.%s" % (node, attr), source=True, destination=False, type="animCurve"):
        cmds.cutKey(node, attribute=attr, time=(rows[0][0], rows[-1][0]), clear=True)
    fn = _curve_fn(cmds, node, attr, rows[0][0])
    for frame, value, kind, _tin, _tout in rows:
        ott = A.kTangentStep if kind in ("step", "curve_step") else (A.kTangentFixed if kind == "curve" else A.kTangentLinear)
        itt = A.kTangentFixed if kind in ("curve", "curve_step") else A.kTangentLinear
        t = om.MTime(frame, unit)
        i = fn.find(t)
        if i is None:
            fn.addKey(t, value, itt, ott)
        else:
            fn.setValue(i, value)
            fn.setInTangentType(i, itt)
            fn.setOutTangentType(i, ott)
    for n, (frame, value, kind, tin, tout) in enumerate(rows):
        if kind not in ("curve", "curve_step"):
            continue
        i = fn.find(om.MTime(frame, unit))
        if i is None:
            continue
        fn.setTangentsLocked(i, False)
        # The file's tangents are value per key interval; a Maya tangent is a direction (seconds, value).
        if n > 0 and tin is not None:
            span = (frame - rows[n - 1][0]) / fps
            if span > 0:
                fn.setTangent(i, span, tin, True, convertUnits=False)
        if n < len(rows) - 1 and tout is not None:
            span = (rows[n + 1][0] - frame) / fps
            if span > 0:
                fn.setTangent(i, span, tout, False, convertUnits=False)
    return len(rows)


def read_keys(node, attr, lo, hi):
    """([(frame, value, in type, out type, in slope, out slope)], weighted) of an attribute's keys with lo <= frame <=
    hi, read from the animation curve itself: values in internal units (centimetres, radians), slopes in value per
    second. Works for a locked attribute and does not depend on the scene's linear or angular unit."""
    import maya.api.OpenMaya as om
    import maya.api.OpenMayaAnim as oma
    cmds = wa._cmds()
    curves = cmds.listConnections("%s.%s" % (node, attr), source=True, destination=False, type="animCurve") or []
    if not curves:
        return [], False
    sel = om.MSelectionList()
    sel.add(curves[0])
    fn = oma.MFnAnimCurve(sel.getDependNode(0))
    unit = om.MTime.uiUnit()
    n = fn.numKeys
    if not n:
        return [], bool(fn.isWeighted)
    i = fn.findClosest(om.MTime(lo, unit))
    while i > 0 and fn.input(i - 1).asUnits(unit) >= lo:
        i -= 1
    out = []
    names = {oma.MFnAnimCurve.kTangentLinear: "linear", oma.MFnAnimCurve.kTangentStep: "step", oma.MFnAnimCurve.kTangentFixed: "fixed"}
    while i < n:
        f = fn.input(i).asUnits(unit)
        if f > hi:
            break
        if f >= lo:
            slopes = []
            for is_in in (True, False):
                x, y = fn.getTangentXY(i, is_in)
                slopes.append(y / x if abs(x) > 1e-12 else float("inf"))
            out.append((f, fn.value(i), names.get(fn.inTangentType(i), "other"), names.get(fn.outTangentType(i), "other"),
                        slopes[0], slopes[1]))
        i += 1
    return out, bool(fn.isWeighted)


def value_tolerance(v):
    """How far a key value may be from the file's and still count as the file's: one float32 step of the value (a
    NIF stores float32, so less cannot change what is written), and never less than 1e-9."""
    return max(1e-9, 1.2e-7 * abs(v))


def keys_match(node, rows_by_attr, fps, f0, f1):
    """True when the node's keys in a stretch are what import wrote for it (rows_by_attr from _channel_keys): the same
    number of keys per attribute, each on its frame (within a hundred-thousandth of a frame), with its value (within
    value_tolerance), the same tangent kinds, and for the file's curved (quadratic) keys the same slopes (within a
    millionth). Tangent angles of linear and stepped keys are not looked at (they follow from the values, and a scene
    file gives them back with rounding noise). A weighted curve never matches: import makes none, and a weight moves
    the curve between keys. The in tangent of the first key and the out tangent of the last belong to the neighbour
    stretches and are left out. Returns (True, "") or (False, what differs)."""
    for attr in TRS:
        rows = rows_by_attr.get(attr) or []
        got, weighted = read_keys(node, attr, f0 - 1e-4, f1 + SNAP)
        if weighted:
            return False, "%s has weighted tangents" % attr
        if len(got) != len(rows):
            return False, "%s has %d keys, the file gives %d" % (attr, len(got), len(rows))
        last = len(rows) - 1
        for n, (g, r) in enumerate(zip(got, rows)):
            frame, value, kind, tin, tout = r
            if abs(g[0] - frame) > 1e-5:
                return False, "%s: a key at frame %g, the file's is at %g" % (attr, g[0], frame)
            if abs(g[1] - value) > value_tolerance(value):
                return False, "%s at frame %g is %.9g, the file's is %.9g" % (attr, frame, g[1], value)
            want_in = "fixed" if kind in ("curve", "curve_step") else "linear"
            want_out = "step" if kind in ("step", "curve_step") else ("fixed" if kind == "curve" else "linear")
            if n > 0 and g[2] != want_in:
                return False, "%s at frame %g: in tangent %s" % (attr, frame, g[2])
            if n < last and g[3] != want_out:
                return False, "%s at frame %g: out tangent %s" % (attr, frame, g[3])
            if kind in ("curve", "curve_step"):
                if n > 0 and tin is not None and frame > rows[n - 1][0]:
                    want = tin / ((frame - rows[n - 1][0]) / fps)
                    if abs(g[4] - want) > 1e-6 * max(1.0, abs(want)):
                        return False, "%s at frame %g: in tangent slope" % (attr, frame)
                if n < last and tout is not None and rows[n + 1][0] > frame:
                    want = tout / ((rows[n + 1][0] - frame) / fps)
                    if abs(g[5] - want) > 1e-6 * max(1.0, abs(want)):
                        return False, "%s at frame %g: out tangent slope" % (attr, frame)
    return True, ""


def driven_by_other(node):
    """What drives the node besides its own keys: a list of words for the log (empty: nothing). An animation layer,
    a constraint, an expression, any connection into translate, rotate or scale that is not a plain animation
    curve, or a connected offset parent matrix."""
    cmds = wa._cmds()
    out = []
    for attr in TRS + ("translate", "rotate", "scale"):
        for src in cmds.listConnections("%s.%s" % (node, attr), source=True, destination=False) or []:
            kind = cmds.nodeType(src)
            if not kind.startswith("animCurveT") and kind not in out:
                out.append(kind)
    if cmds.listConnections(node + ".offsetParentMatrix", source=True, destination=False):
        out.append("offset parent matrix")
    return out


def static_changes(node):
    """What about the node, apart from keys, is not as import left it and changes where it stands: a list of words
    (empty: nothing). Rotate order, rotate axis, an offset parent matrix that is not identity, shear, pivots, and a
    joint's orientation. Export reads such a node from the scene (its local matrix holds all of these)."""
    import maya.api.OpenMaya as om
    cmds = wa._cmds()
    out = []
    if cmds.getAttr(node + ".rotateOrder") != 0:
        out.append("rotate order")
    for attr, word in (("rotateAxis", "rotate axis"), ("shear", "shear"), ("rotatePivot", "rotate pivot"), ("scalePivot", "scale pivot"),
                       ("rotatePivotTranslate", "rotate pivot translate"), ("scalePivotTranslate", "scale pivot translate")):
        # shear: a NIF's float32 rotation matrix is not exactly orthogonal, and Maya puts the rest into shear (about 1e-7)
        if any(abs(v) > (1e-4 if attr == "shear" else 1e-9) for v in cmds.getAttr("%s.%s" % (node, attr))[0]):
            out.append(word)
    if not cmds.listConnections(node + ".offsetParentMatrix", source=True, destination=False) and \
            om.MMatrix(cmds.getAttr(node + ".offsetParentMatrix")) != om.MMatrix():
        out.append("offset parent matrix")
    if cmds.nodeType(node) == "joint" and any(abs(v) > 1e-9 for v in cmds.getAttr(node + ".jointOrient")[0]):
        out.append("joint orient")
    return out


class NifNoKeys(NifSceneError):
    """Every node the file animates is without keys in the scene (what Edit > Duplicate leaves)."""


NO_KEYS_TEXT = ("None of the %d nodes this NIF's file animates has any keys in this group (%s). That is what Edit > Duplicate leaves: it "
                "copies the nodes without their keys (Duplicate Special with 'Duplicate input graph' keeps them). Exporting would write "
                "every sequence as a still pose over the file's animation.")


def keyless_nodes(group):
    """(nodes without any translate, rotate or scale curve, nodes the record says the file animates), by NIF name."""
    cmds = wa._cmds()
    node_map = nodes_of(group)
    driven = [n for n in scene_data(group).get("driven", []) if n in node_map]
    return [n for n in driven if not _has_keys(cmds, node_map[n])], driven


def stray_keys(group):
    """{NIF node name: [frames]} of translate, rotate and scale keys of the group's nodes that lie in no sequence's
    frames. Such keys are never exported."""
    cmds = wa._cmds()
    spans = [(r["start_frame"] - 1e-4, r["end_frame"] + SNAP) for r in scene_data(group).get("sequences", [])]
    out = {}
    for name, node in nodes_of(group).items():
        frames = set()
        for attr in TRS:
            if not cmds.listConnections("%s.%s" % (node, attr), source=True, destination=False, type="animCurve"):
                continue
            for t in cmds.keyframe(node, attribute=attr, query=True, timeChange=True) or []:
                if not any(a <= t <= b for a, b in spans):
                    frames.add(round(t, 3))
        if frames:
            out[name] = sorted(frames)
    return out


def keys_inside(node, start, end):
    cmds = wa._cmds()
    return any(cmds.keyframe(node, attribute=a, query=True, time=(start - 1e-4, end + SNAP), keyframeCount=True) for a in TRS)


# --------------------------------------------------------------------------- import

def _layout(seqs, fps, layout, start_frame, gap):
    """[(start, end)] per sequence: the ones the caller placed first, the others in order around them."""
    layout = dict(layout or {})
    lengths = [snap_frame((s.stop_time - s.start_time) * fps) for s in seqs]
    placed = [None] * len(seqs)
    names = [str(s.name) for s in seqs]
    for key, f0 in layout.items():
        if isinstance(key, int) and not isinstance(key, bool):
            if not 0 <= key < len(seqs):
                raise NifSceneError("layout names sequence number %d; the file has %d." % (key, len(seqs)))
            i = key
        else:
            free = [i for i, n in enumerate(names) if n == key and placed[i] is None]
            if not free:
                raise NifSceneError("layout names the sequence %s, which the file does not have (it has %s)." % (key, ", ".join(names)))
            i = free[0]
        placed[i] = (float(f0), float(f0) + lengths[i])
    fixed = [p for p in placed if p is not None]
    for a in range(len(fixed)):
        for b in range(a + 1, len(fixed)):
            if fixed[a][0] <= fixed[b][1] and fixed[a][1] >= fixed[b][0]:
                raise NifSceneError("layout puts two sequences on the same frames (%g to %g and %g to %g)." % (fixed[a] + fixed[b]))
    cursor = float(start_frame)
    for i in range(len(seqs)):
        if placed[i] is not None:
            continue
        f0 = cursor
        moved = True
        while moved:
            moved = False
            for a, b in [p for p in placed if p is not None]:
                if f0 < b + gap - 1e-9 and f0 + lengths[i] > a - gap + 1e-9:
                    f0 = float(math.ceil(b + gap))
                    moved = True
        placed[i] = (f0, f0 + lengths[i])
        cursor = float(math.ceil(f0 + lengths[i])) + gap
    return placed


def import_nif(path, name=None, textured=None, log=None, start_frame=0, gap=DEFAULT_GAP, layout=None, set_range=True,
               mod_roots=None, geometry=True):
    """Bring a NIF into the scene: node tree, meshes, and every sequence as keys (see the module text).
    layout: {sequence name or position in the file: start frame} for the sequences the caller places.
    geometry=False leaves the meshes out (nodes and keys only). One undo step; a failed import leaves nothing behind.
    Returns {"group", "source", "nodes", "meshes", "sequences": [...], "not_shown": {...}, "fps", "raw_blocks"}."""
    cmds = wa._cmds()
    import maya.api.OpenMaya as om
    log = log or (lambda m: None)
    path = os.path.normpath(path)
    with open(path, "rb") as fh:
        raw = fh.read()
    nif = nr.NifFile(path=path, data=raw, geometry=geometry)
    doc = na.NifDoc.from_bytes(raw)
    stem = os.path.splitext(os.path.basename(path))[0]
    fps = scene_fps()
    seqs = doc.sequences()
    spans = _layout(seqs, fps, layout, start_frame, gap)       # before anything is made: a bad layout changes nothing
    grp = None
    cmds.undoInfo(openChunk=True, chunkName="FO4 import NIF")
    try:
        grp = cmds.createNode("transform", name=wa._unique(cmds, "fo4Nif_" + (name or stem)), skipSelect=True)
        cmds.addAttr(grp, longName=SCENE_ATTR, attributeType="bool", defaultValue=True)
        for attr, value in ((SOURCE_ATTR, path), (DATA_ATTR, "{}")):
            cmds.addAttr(grp, longName=attr, dataType="string")
            cmds.setAttr("%s.%s" % (grp, attr), value, type="string")
        cmds.addAttr(grp, longName="fo4WeaponUtility", attributeType="message", multi=True)
        cmds.addAttr(grp, longName=NODES_ATTR, dataType="string")
        cmds.addAttr(grp, longName=HASH_ATTR, dataType="string")
        cmds.setAttr("%s.%s" % (grp, HASH_ATTR), hashlib.sha1(raw).hexdigest(), type="string")
        shading = None
        sg, sg_glass = wa._material(cmds), wa._material(cmds, glass=True)
        if geometry:
            from . import weapon_builder
            roots = list(mod_roots or [])
            own = weapon_builder.mod_root_of(os.path.dirname(path))
            if own and own not in roots:
                roots.append(own)
            shading = wa.shading_context({"mod_folders": roots}, textured, log)
        tag = "fo4n_%s_" % stem
        top = wa._subtree(nif, nif.root(), None, path, "node")
        made = {}
        wa.make_tree(cmds, om, top, grp, tag, shading, sg, sg_glass, made)
        meshes = 0
        for anode in top.walk():
            xf = made[id(anode)]
            cmds.addAttr(xf, longName=BLOCK_ATTR, attributeType="long", defaultValue=anode.block.index)
            for child in cmds.listRelatives(xf, children=True, type="transform", fullPath=True) or []:
                if child in made.values() or cmds.attributeQuery(BLOCK_ATTR, node=child, exists=True):
                    continue
                if cmds.attributeQuery("fo4NifName", node=child, exists=True):
                    shape_name = cmds.getAttr(child + ".fo4NifName")
                    for _n, sh in anode.shapes:
                        if sh.name == shape_name:
                            cmds.addAttr(child, longName=BLOCK_ATTR, attributeType="long", defaultValue=sh.index)
                            meshes += 1
                            break
        grp = cmds.ls(grp, long=True)[0]
        mine = [made[id(a_)] for a_ in top.walk()] + [c_ for c_ in (cmds.listRelatives(grp, allDescendents=True, type="transform",
                                                                                        fullPath=True) or [])
                                                       if c_ not in made.values() and cmds.attributeQuery(BLOCK_ATTR, node=c_, exists=True)]
        cmds.setAttr("%s.%s" % (grp, NODES_ATTR), json.dumps([cmds.ls(n_, uuid=True)[0] for n_ in mine]), type="string")
        node_map = nodes_of(grp)
        records, not_shown = [], {}
        driven = []
        for s in seqs:
            for cb in s.blocks:
                ch = doc.transform_channel(cb)
                if ch is not None:
                    nm = str(cb.node_name)
                    if nm in node_map and nm not in driven:
                        driven.append(nm)
                else:
                    ib = doc.block(cb.interpolator)
                    key = str(cb.controller_type) if str(cb.controller_type) != "NiTransformController" else \
                        "NiTransformController through %s" % (ib.type if ib is not None else "nothing")
                    not_shown[key] = not_shown.get(key, 0) + 1
        rest = {nm: rest_of(doc.find_node(nm)) for nm in driven}
        off_grid = {}
        for i, s in enumerate(seqs):
            f0, f1 = spans[i]
            by_node = {}
            for cb in s.blocks:
                if doc.transform_channel(cb) is not None and str(cb.node_name) not in by_node:
                    by_node[str(cb.node_name)] = cb
            keys = 0
            quat_nodes = []
            for nm in driven:
                cb = by_node.get(nm)
                rows = _channel_keys(doc, s, cb, rest[nm], fps, f0, f1)
                for attr, r in rows.items():
                    keys += _write_attr_keys(cmds, node_map[nm], attr, r, fps)
                ch = doc.transform_channel(cb) if cb is not None else None
                if ch is not None and ch[1] is not None:
                    if ch[1].quat_keys:
                        quat_nodes.append(nm)
                    off = sum(1 for t in ch[1].key_times() if s.start_time <= t <= s.stop_time
                              and abs((t - s.start_time) * fps - round((t - s.start_time) * fps)) > SNAP)
                    if off:
                        off_grid["%s in %s" % (nm, s.name)] = off
            records.append({"id": i + 1, "name": str(s.name), "source_index": i, "source_name": str(s.name),
                            "start_frame": f0, "end_frame": f1,
                            "start_time": s.start_time, "stop_time": s.stop_time, "cycle_type": s.cycle_type, "frequency": s.frequency,
                            "weight": s.weight, "accum_root": None if s.accum_root is None else str(s.accum_root),
                            "text_keys": [[t, "" if x is None else str(x)] for t, x in doc.text_keys(s)],
                            "channels": [nm for nm in by_node if nm in node_map], "outside": [nm for nm in by_node if nm not in node_map],
                            "quat_nodes": quat_nodes,
                            "other": sum(1 for cb in s.blocks if doc.transform_channel(cb) is None), "keys": keys})
            records[-1]["imported"] = {p_: json.loads(json.dumps(records[-1][p_])) for p_ in PROPS}
        raw_types = doc.unknown_types()
        set_scene_data(grp, {"version": 3, "complete": True, "fps": fps, "sequences": records, "driven": driven,
                             "next_id": len(records) + 1})
        if set_range and records:
            lo = min(r["start_frame"] for r in records)
            hi = max(r["end_frame"] for r in records)
            cmds.playbackOptions(minTime=min(lo, cmds.playbackOptions(query=True, minTime=True)),
                                 maxTime=max(hi, cmds.playbackOptions(query=True, maxTime=True)))
        data = {"sequences": records}
        log("NIF %s: %d nodes, %d meshes, %d sequences%s." % (os.path.basename(path), len(made), meshes, len(records),
                                                               (" (%s)" % ", ".join("%s %g to %g" % (label(data, r), r["start_frame"], r["end_frame"])
                                                                                    for r in records)) if records else ""))
        if off_grid:
            total = sum(off_grid.values())
            worst = sorted(off_grid.items(), key=lambda kv: -kv[1])[:4]
            log("NOTE: %d keys sit between whole frames at this scene's %g frames a second (%s%s). They are kept where they are. "
                "Untouched channels export exactly; a channel you edit is read on whole frames and on its own keys between them.%s"
                % (total, fps, ", ".join("%s: %d" % kv for kv in worst), ", ..." if len(off_grid) > 4 else "",
                   "" if abs(fps - 30.0) < 1e-6 else " The game's files are made at 30 frames a second: set the scene to 30 before importing."))
        if not_shown:
            log("Not shown in Maya, kept in the file on export: %s." % ", ".join("%d %s" % (v, k) for k, v in sorted(not_shown.items())))
        if doc.fallbacks or raw_types:
            log("NOTE: this file has blocks the tool carries as bytes without knowing what they point at (%s). They are written back "
                "unchanged, but blocks cannot be renumbered: an export that needs fewer blocks than the file has fills the freed "
                "places with empty key blocks." % ", ".join(raw_types))
        return {"group": grp, "source": path, "nodes": len(made), "meshes": meshes, "sequences": records, "not_shown": not_shown,
                "fps": fps, "driven": driven, "off_frame_keys": sum(off_grid.values()), "off_grid": off_grid,
                "raw_blocks": raw_types, "renumberable": doc.renumberable}
    except Exception:
        # nothing half-built stays behind
        try:
            if grp and cmds.objExists(grp):
                wa.remove(grp)
        except Exception:
            pass
        raise
    finally:
        cmds.select(clear=True)
        cmds.undoInfo(closeChunk=True)


def follow_game_space(group, namespace=""):
    """Put an imported NIF into a rig's game space: the rig's game space node (Z up, as the game files are) drives
    the group's offset parent matrix, so the object stands in the character's world and follows it when the rig is
    moved as a whole. The group's own translate and rotate stay free for placing the object against the character.
    Returns the game space node."""
    cmds = wa._cmds()
    from . import scene as scenemod
    gs = scenemod.find_game_space(namespace or "")
    if not gs:
        raise NifSceneError("No FO4 rig with a game space node in namespace %r." % (namespace or ""))
    for src in cmds.listConnections(group + ".offsetParentMatrix", source=True, destination=False, plugs=True) or []:
        cmds.disconnectAttr(src, group + ".offsetParentMatrix")
    cmds.connectAttr(gs + ".worldMatrix[0]", group + ".offsetParentMatrix")
    return gs


def remove_scene(group):
    """Remove an imported NIF from the scene (its group, meshes, keys and materials nothing else uses)."""
    cmds = wa._cmds()
    if cmds.referenceQuery(group, isNodeReferenced=True):
        raise NifSceneError("%s comes from a referenced scene; it cannot be removed here. Remove or unload the reference instead."
                            % group.split("|")[-1])
    cmds.undoInfo(openChunk=True, chunkName="FO4 remove NIF")
    try:
        return wa.remove(group)
    finally:
        cmds.undoInfo(closeChunk=True)


# --------------------------------------------------------------------------- sequences in the scene

def show_sequence(group, seq=None):
    """Set the playback range to one sequence (seq None: to all of them) and go to its first frame."""
    cmds = wa._cmds()
    data = scene_data(group)
    recs = [_find(data, seq)] if seq is not None else data.get("sequences", [])
    if not recs:
        return None
    lo, hi = min(r["start_frame"] for r in recs), max(r["end_frame"] for r in recs)
    hi = max(hi, lo + 1)
    cmds.playbackOptions(minTime=lo, maxTime=hi, animationStartTime=min(lo, cmds.playbackOptions(query=True, animationStartTime=True)),
                         animationEndTime=max(hi, cmds.playbackOptions(query=True, animationEndTime=True)))
    cmds.currentTime(lo, edit=True)
    return lo, hi


def add_sequence(group, name, start_frame, end_frame, cycle_type=na.CYCLE_CLAMP):
    """A new sequence over a stretch of frames that no other sequence uses, at least one frame long. On export it
    moves the nodes that have keys inside the stretch. It gets the text keys start and end. A name another sequence
    has is refused (the game finds sequences by name)."""
    data = scene_data(group)
    fps = _check_fps(data)
    name = (name or "").strip()
    if not name:
        raise NifSceneError("A sequence needs a name.")
    _check_name(name, "The sequence name")
    if any(r["name"] == name for r in data.get("sequences", [])):
        raise NifSceneError("There is already a sequence named %s." % name)
    start_frame, end_frame = float(start_frame), float(end_frame)
    if end_frame - start_frame < 1.0 - 1e-6:
        raise NifSceneError("A sequence needs at least one frame between its first and its last frame (the shortest vanilla sequences "
                            "are one frame long).")
    _check_overlap(data, start_frame, end_frame, what="The new sequence")
    stop = (end_frame - start_frame) / fps
    rec = {"id": int(data.get("next_id") or (max([r["id"] for r in data.get("sequences", [])] or [0]) + 1)),
           "name": name, "source_index": None, "source_name": None, "start_frame": start_frame, "end_frame": end_frame,
           "start_time": 0.0, "stop_time": stop, "cycle_type": int(cycle_type), "frequency": 1.0, "weight": 1.0, "accum_root": None,
           "text_keys": [[0.0, "start"], [stop, "end"]], "channels": [], "outside": [], "quat_nodes": [], "other": 0, "keys": 0}
    data["next_id"] = rec["id"] + 1
    data.setdefault("sequences", []).append(rec)
    set_scene_data(group, data)
    return rec


def remove_sequence(group, seq, delete_keys=False):
    """Take a sequence off the list (it is then not exported). delete_keys also removes the nodes' keys in its stretch."""
    cmds = wa._cmds()
    data = scene_data(group)
    rec = _find(data, seq)
    data["sequences"].remove(rec)
    set_scene_data(group, data)
    if delete_keys:
        for node in nodes_of(group).values():
            for attr in TRS:
                cmds.cutKey(node, attribute=attr, time=(rec["start_frame"], rec["end_frame"]), clear=True)
    return rec


def update_sequence(group, seq, new_name=None, start_frame=None, end_frame=None, cycle_type=None, frequency=None):
    """Change a sequence's name, stretch of frames, cycle type or frequency. A changed stretch moves no keys; the
    sequence's length follows it and its text keys named start and end move to the new ends. The stretch must stay
    clear of the other sequences and at least one frame long."""
    data = scene_data(group)
    rec = _find(data, seq)
    if new_name is not None and new_name != rec["name"]:
        new_name = new_name.strip()
        if not new_name:
            raise NifSceneError("A sequence needs a name.")
        _check_name(new_name, "The sequence name")
        if any(r["name"] == new_name for r in data["sequences"] if r is not rec):
            raise NifSceneError("There is already a sequence named %s." % new_name)
        rec["name"] = new_name
    if cycle_type is not None:
        rec["cycle_type"] = int(cycle_type)
    if frequency is not None:
        rec["frequency"] = float(frequency)
    if start_frame is not None or end_frame is not None:
        fps = _check_fps(data)
        s = float(rec["start_frame"] if start_frame is None else start_frame)
        e = float(rec["end_frame"] if end_frame is None else end_frame)
        if e - s < 1.0 - 1e-6:
            raise NifSceneError("A sequence needs at least one frame between its first and its last frame.")
        _check_overlap(data, s, e, ignore_id=rec["id"], what=label(data, rec))
        old_stop = rec["stop_time"]
        rec["start_frame"], rec["end_frame"] = s, e
        new_stop = _stop_time(rec, fps)
        if abs(new_stop - old_stop) > 1e-6:
            for k in rec["text_keys"]:
                if k[1].lower() == "end" and abs(k[0] - old_stop) < 1e-4:
                    k[0] = new_stop
            rec["stop_time"] = new_stop
    set_scene_data(group, data)
    return rec


def set_text_keys(group, seq, keys):
    """Replace a sequence's text keys: [[seconds from the sequence's start time, text]], sorted by time."""
    data = scene_data(group)
    rec = _find(data, seq)
    for _t, x in keys:
        _check_name(x, "A text key")
    rec["text_keys"] = sorted([[float(t), str(x)] for t, x in keys], key=lambda k: k[0])
    set_scene_data(group, data)
    return rec["text_keys"]


def text_key_frame(rec, seconds, fps=None):
    return snap_frame(rec["start_frame"] + (seconds - rec["start_time"]) * (fps or scene_fps()))


def text_key_seconds(rec, frame, fps=None):
    return rec["start_time"] + (frame - rec["start_frame"]) / (fps or scene_fps())


def _stop_time(rec, fps):
    """Stop time of a sequence from its frames; the source's own value when the length has not changed."""
    length = (rec["end_frame"] - rec["start_frame"]) / fps
    if abs(length - (rec["stop_time"] - rec["start_time"])) < 1.5 * SNAP / fps:      # the last frame may have been snapped
        return rec["stop_time"]
    return rec["start_time"] + length


# --------------------------------------------------------------------------- export

def sample_frames(node, start_frame, end_frame):
    """The frames an edited node is read at: every whole frame step of the stretch from its first frame, the last
    frame, and every key time the node has between them (baked files key between frames)."""
    cmds = wa._cmds()
    steps = int(math.floor(end_frame - start_frame + 1e-6))
    frames = [start_frame + i for i in range(steps + 1)]
    if end_frame - frames[-1] > 1e-6:
        frames.append(end_frame)
    extra = set()
    for attr in TRS:
        # up to a hair past the last frame: a file can end on two keys a few microseconds apart (a last jump)
        for t in cmds.keyframe(node, attribute=attr, query=True, time=(start_frame, end_frame + SNAP), timeChange=True) or []:
            off = (t - start_frame) - round(t - start_frame)
            if abs(off) > 1e-6 and start_frame < t <= end_frame + SNAP:      # import puts near-grid keys exactly on the grid
                extra.add(round(t, 6))
    return sorted(frames + sorted(extra))


def _sample_at(node, frame, opm=None):
    """((x, y, z), (w, x, y, z), scale, (sx, sy, sz)) of a node's local matrix (with its offset parent matrix) at a frame."""
    cmds = wa._cmds()
    import maya.api.OpenMaya as om
    if opm is None:
        opm = bool(cmds.listConnections(node + ".offsetParentMatrix", source=True, destination=False)) or \
            om.MMatrix(cmds.getAttr(node + ".offsetParentMatrix")) != om.MMatrix()
    m = cmds.getAttr(node + ".matrix", time=frame)
    if opm:
        m = list(om.MMatrix(m) * om.MMatrix(cmds.getAttr(node + ".offsetParentMatrix", time=frame)))
    sx = math.sqrt(m[0] ** 2 + m[1] ** 2 + m[2] ** 2)
    sy = math.sqrt(m[4] ** 2 + m[5] ** 2 + m[6] ** 2)
    sz = math.sqrt(m[8] ** 2 + m[9] ** 2 + m[10] ** 2)
    s = (sx + sy + sz) / 3.0
    if min(sx, sy, sz) < 1e-9:
        rot = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    else:
        # Maya rows are the axes (row vectors); the NIF matrix is the transpose, on column vectors
        rot = [[m[0] / sx, m[4] / sy, m[8] / sz], [m[1] / sx, m[5] / sy, m[9] / sz], [m[2] / sx, m[6] / sy, m[10] / sz]]
        det = (rot[0][0] * (rot[1][1] * rot[2][2] - rot[1][2] * rot[2][1]) - rot[0][1] * (rot[1][0] * rot[2][2] - rot[1][2] * rot[2][0])
               + rot[0][2] * (rot[1][0] * rot[2][1] - rot[1][1] * rot[2][0]))
        if det < 0:
            # a mirrored matrix: the NIF's one scale is negative (vanilla effect files scale through zero)
            rot = [[-v for v in row] for row in rot]
            s = -s
    return (m[12], m[13], m[14]), na.rot_to_quat(rot), s, (sx, sy, sz)


def sample_skips(node, frames, start_frame):
    """{"t": indices, "r": indices, "s": indices}: the frames a hair beside a whole frame (within two JUMP_FRAMES: one
    side of a jump) at which a part has no key of its own. A node is read at every key time it has between frames,
    but the reading beside a jump is a key only for the part that jumps: the other parts would get a needless second
    key next to the frame's."""
    cmds = wa._cmds()
    out = {}
    last = len(frames) - 1
    for part, attrs in (("t", TRS[0:3]), ("r", TRS[3:6]), ("s", TRS[6:9])):
        mine = set()
        for a in attrs:
            for t in cmds.keyframe(node, attribute=a, query=True, time=(frames[0], frames[-1]), timeChange=True) or []:
                mine.add(round(t, 6))
        skip = set()
        for i, f in enumerate(frames):
            off = abs((f - start_frame) - round(f - start_frame))
            # only the keys a hair beside a whole frame (one side of a jump): readings further between frames are worth
            # keeping for every part, since they follow the curve more closely (a scene at another rate than the file's)
            if 0 < i < last and 1e-6 < off <= 2.0 * JUMP_FRAMES and round(f, 6) not in mine:
                skip.add(i)
        if skip:
            out[part] = skip
    return out


def sample_node(node, start_frame, end_frame, fps, start_time, stop_time):
    """[(seconds, (x, y, z), (w, x, y, z), scale, (sx, sy, sz))] of a node's local matrix (with its offset parent
    matrix) at sample_frames, the last sample at stop_time exactly."""
    cmds = wa._cmds()
    import maya.api.OpenMaya as om
    frames = sample_frames(node, start_frame, end_frame)
    opm = bool(cmds.listConnections(node + ".offsetParentMatrix", source=True, destination=False)) or \
        om.MMatrix(cmds.getAttr(node + ".offsetParentMatrix")) != om.MMatrix()
    out = []
    for i, f in enumerate(frames):
        tr, q, s, axes = _sample_at(node, f, opm)
        t = start_time + (f - start_frame) / fps
        if i == len(frames) - 1:
            t = stop_time
        out.append((t, tr, q, s, axes))
    return out


def step_flags(node, frames):
    """{"t": flags, "r": flags, "s": flags} for the frames a node is read at: flags[i] is True when the part jumps at
    frames[i], that is: one of its attributes changes between frames[i - 1] and frames[i] on a stepped stretch (the key
    that governs the stretch has a step out tangent). Attributes that do not change there do not count, whatever
    their tangents (the holding keys of other stretches are linear); attributes that move smoothly meanwhile do not
    stop the jump (the value just before it is read from the scene, see step_values). None for a part without a jump."""
    import bisect
    cmds = wa._cmds()
    out = {}
    for part, attrs in (("t", TRS[0:3]), ("r", TRS[3:6]), ("s", TRS[6:9])):
        curves = []
        for a in attrs:
            times = cmds.keyframe(node, attribute=a, query=True, timeChange=True) or []
            if times:
                kinds = cmds.keyTangent(node, attribute=a, query=True, outTangentType=True) or []
                if "step" in kinds:
                    curves.append((times, kinds, [cmds.getAttr("%s.%s" % (node, a), time=f) for f in frames]))
        if not curves:
            out[part] = None
            continue
        flags = [False]
        for i in range(1, len(frames)):
            jump = False
            for times, kinds, values in curves:
                if abs(values[i] - values[i - 1]) <= 1e-12:
                    continue
                k = bisect.bisect_left(times, frames[i] - 1e-7) - 1          # the last key before this frame
                if 0 <= k < len(kinds) and kinds[k] == "step":
                    jump = True
                    break
            flags.append(jump)
        out[part] = flags if any(flags) else None
    return out


def step_values(node, frames, flags):
    """For build_transform_channel: {"t": {i: (x, y, z)}, "r": {i: (w, x, y, z)}, "s": {i: (scale,)}} with the node's
    value a ten-thousandth of a frame before each frame a part jumps at (what it holds until the jump)."""
    out = {}
    cache = {}
    for part in ("t", "r", "s"):
        fl = flags.get(part)
        if not fl:
            continue
        pre = {}
        for i, jump in enumerate(fl):
            if not jump:
                continue
            if i not in cache:
                cache[i] = _sample_at(node, frames[i] - 1e-4)
            tr, q, s, _axes = cache[i]
            pre[i] = tr if part == "t" else (q if part == "r" else (s,))
        out[part] = pre
    return out or None


def _has_keys(cmds, node):
    return any(cmds.listConnections("%s.%s" % (node, a), source=True, destination=False, type="animCurve") for a in TRS)


def backup_path(path):
    """The first free name of <path>.bak, .bak1, .bak2, ..."""
    cand, i = path + ".bak", 0
    while os.path.exists(cand):
        i += 1
        cand = "%s.bak%d" % (path, i)
    return cand


def _same_file(a, b):
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class NifSourceChanged(NifSceneError):
    """The source file is not the one the scene's record describes. backup: a .bak beside it that is, or None."""

    def __init__(self, message, backup=None):
        NifSceneError.__init__(self, message)
        self.backup = backup


def stored_hash(group, data=None):
    cmds = wa._cmds()
    if cmds.attributeQuery(HASH_ATTR, node=group, exists=True):
        v = cmds.getAttr("%s.%s" % (group, HASH_ATTR))
        if v:
            return v
    return (data if data is not None else scene_data(group)).get("source_sha1") or ""


def _outside_undo(fn):
    """Run fn with the undo queue switched off (and back as it was): for the scene's note of what is on disk, which
    Ctrl+Z must not take back, since it cannot take the file back."""
    cmds = wa._cmds()
    was = cmds.undoInfo(query=True, state=True)
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        return fn()
    finally:
        cmds.undoInfo(stateWithoutFlush=was)


def _set_hash(group, sha1):
    cmds = wa._cmds()

    def go():
        if not cmds.attributeQuery(HASH_ATTR, node=group, exists=True):
            cmds.addAttr(group, longName=HASH_ATTR, dataType="string")
        cmds.setAttr("%s.%s" % (group, HASH_ATTR), sha1, type="string")
    _outside_undo(go)


def source_state(group):
    """{"source", "exists", "matches", "backup"}: whether the group's source file is there, whether it is the file the
    scene's record describes (by hash), and the newest .bak beside it that is (or None)."""
    cmds = wa._cmds()
    source = cmds.getAttr("%s.%s" % (group, SOURCE_ATTR)) or ""
    want = stored_hash(group)
    exists = bool(source) and os.path.isfile(source)
    matches = exists and (not want or file_hash(source) == want)
    return {"source": source, "exists": exists, "matches": matches, "backup": None if matches else find_backup(source, want)}


def file_hash(path):
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest()


def find_backup(source, sha1):
    """The newest <source>.bak, .bak1, ... whose bytes have this hash, or None."""
    if not source or not sha1:
        return None
    folder, base = os.path.dirname(source), os.path.basename(source)
    try:
        names = [n for n in os.listdir(folder) if n.startswith(base + ".bak")]
    except OSError:
        return None
    paths = sorted((os.path.join(folder, n) for n in names), key=lambda p: -os.path.getmtime(p))
    for p in paths:
        try:
            if file_hash(p) == sha1:
                return p
        except OSError:
            pass
    return None


def relink(group, path):
    """Point the group at its source file under another path (the scene was opened on another computer, or the file
    was moved or renamed). Returns source_state: "matches" says whether it is the same file by its bytes."""
    cmds = wa._cmds()
    path = os.path.normpath(path)
    if not os.path.isfile(path):
        raise NifSceneError("No such file: %s" % path)
    na.NifDoc.load(path)                         # must be a NIF this tool reads
    cmds.setAttr("%s.%s" % (group, SOURCE_ATTR), path, type="string")
    return source_state(group)


def accept_source(group):
    """Take the file on disk as the scene's source from now on, whatever it holds. Export then compares the scene
    with that file: every channel whose keys in the scene are not the file's is written from the scene. Not undoable
    (it describes the disk). Returns the names of the sequences the file has."""
    cmds = wa._cmds()
    source = cmds.getAttr("%s.%s" % (group, SOURCE_ATTR)) or ""
    if not os.path.isfile(source):
        raise NifSceneError("The source file is not there: %s" % source)
    with open(source, "rb") as fh:
        raw = fh.read()
    doc = na.NifDoc.from_bytes(raw)
    data = scene_data(group)
    notes, warnings = merge_from_base(data, doc)
    _outside_undo(lambda: set_scene_data(group, data))
    _set_hash(group, hashlib.sha1(raw).hexdigest())
    return {"sequences": [str(s.name) for s in doc.sequences()], "taken": notes, "overwrites": warnings}


def base_props(doc, seq):
    return {"text_keys": [[t, "" if x is None else str(x)] for t, x in doc.text_keys(seq)], "cycle_type": seq.cycle_type,
            "frequency": seq.frequency, "weight": seq.weight, "accum_root": None if seq.accum_root is None else str(seq.accum_root)}


def merge_from_base(data, doc):
    """Bring a scene's sequence list together with a base file that is not the one it was imported from. Per sequence
    (matched as export matches them) and per property (text keys, way of playing, frequency, weight, accum root):
    what the scene did not change since import is taken from the base file; what the scene changed stays and will
    replace the file's. Changes data. Returns (what was taken, what will be overwritten) as lines of text."""
    matched = _match_sequences(data.get("sequences", []), doc.sequences())
    taken, over = [], []
    for rec in data.get("sequences", []):
        src = matched.get(rec["id"])
        if src is None:
            continue
        base = base_props(doc, src)
        snap = rec.setdefault("imported", {})
        for p in PROPS:
            mine = json.loads(json.dumps(rec.get(p)))
            if mine == base[p]:
                snap[p] = base[p]
                continue
            if p in snap and mine == snap[p]:
                rec[p] = base[p]
                snap[p] = json.loads(json.dumps(base[p]))
                taken.append("%s: the %s are the file's now (%s)" % (rec["name"], PROP_WORDS[p], _show(p, base[p])))
            else:
                over.append("%s: the %s edited in this scene (%s) replace the file's (%s)" % (rec["name"], PROP_WORDS[p], _show(p, mine),
                                                                                           _show(p, base[p])))
    return taken, over


def _show(prop, value):
    if prop == "text_keys":
        return ", ".join("%s at %.3f s" % (x, t) for t, x in value) or "none"
    if prop == "cycle_type":
        return na.CYCLE_NAMES.get(value, str(value))
    return str(value)


def _match_sequences(recs, base_seqs):
    """{record id: sequence of the base file or None}. By position and name as recorded; else by name when exactly
    one unclaimed sequence of the base has it; else none (the record is then written from the scene)."""
    names = [str(s.name) for s in base_seqs]
    out, used = {}, set()
    for rec in recs:
        i = rec.get("source_index")
        if i is not None and 0 <= i < len(base_seqs) and names[i] == rec.get("source_name") and i not in used:
            out[rec["id"]] = base_seqs[i]
            used.add(i)
    for rec in recs:
        if rec["id"] in out or rec.get("source_name") is None:
            continue
        free = [i for i, n in enumerate(names) if n == rec["source_name"] and i not in used]
        if len(free) == 1:
            out[rec["id"]] = base_seqs[free[0]]
            used.add(free[0])
    return out


def write_file(path, data):
    """Write bytes to path safely: into a temporary file beside it first, then swapped in at once (os.replace), so a
    failed write leaves what was there. A file that was there is copied to a .bak beside it just before the swap, when
    the new bytes are already safely on disk; if the swap then fails, that backup is taken away again. Backups are
    never cleaned up otherwise: they add up, one per replaced file. Returns the backup's path or None."""
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        os.makedirs(folder)
    tmp = "%s.tmp%d" % (path, os.getpid())
    backup = None
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if os.path.isfile(path):
            if not os.access(path, os.W_OK):
                raise NifSceneError("%s is read-only, so it cannot be replaced. Nothing was written." % path)
            backup = backup_path(path)
            shutil.copy2(path, backup)
        os.replace(tmp, path)
    except Exception:
        for stray in (tmp, backup):              # nothing was replaced: no temporary file and no backup stay behind
            try:
                if stray and os.path.isfile(stray):
                    os.chmod(stray, stat.S_IWRITE | stat.S_IREAD)       # a copy of a read-only file is read-only too
                    os.remove(stray)
            except OSError:
                pass
        raise
    return backup


def export_nif(group, out_path, base=None, resample=False, log=None, allow_empty=False, changed_source="refuse", allow_static=False):
    """Write the scene's sequences into a NIF: the base file (default: the file the group was imported from) with its
    sequences replaced by the group's list. Works on a base with no animation too (the controller manager, transform
    controller, object palette and text keys are created; with no sequences in the list such a file is written back
    unchanged). See the module text for what is kept and what is read from the scene.

    changed_source says what to do when the source file is not the one the scene's record describes (it was written
    by a later export that was undone or not saved with the scene, or replaced by hand):
      "refuse"  raise NifSourceChanged, which explains and carries the matching backup's path when there is one
      "backup"  use the newest .bak beside the source that is the recorded file as the base
      "disk"    take the file on disk as the source from now on (accept_source)
    The new file is written beside the target and swapped in; a file that was there is kept as .bak first.
    allow_static: write even when none of the nodes the file animates has keys in the scene (NifNoKeys otherwise).
    Returns a report dict. The scene's keys do not change."""
    cmds = wa._cmds()
    log = log or (lambda m: None)
    data = scene_data(group)
    fps = _check_fps(data)
    source = cmds.getAttr("%s.%s" % (group, SOURCE_ATTR)) or ""
    own_base = base is None or _same_file(base, source)
    base = base or source
    report = {"path": out_path, "base": base, "sequences": [], "warnings": [], "fps": fps, "backup": None}
    if not base or not os.path.isfile(base):
        raise NifSceneError("The NIF to write into was not found: %s. If it was moved or renamed, or the scene comes from another "
                            "computer, point the scene at it again (relink)." % base)
    with open(base, "rb") as fh:
        raw = fh.read()
    want = stored_hash(group, data)
    if own_base and want and hashlib.sha1(raw).hexdigest() != want:
        backup = find_backup(source, want)
        if changed_source == "backup" and backup:
            base = backup
            with open(base, "rb") as fh:
                raw = fh.read()
            report["base"] = base
            report["warnings"].append("The source file is not the one this scene was made from, so the export was built on its "
                                      "backup %s, which is." % os.path.basename(backup))
        elif changed_source == "disk":
            got = accept_source(group)
            data = scene_data(group)
            report["warnings"].append("The source file on disk was taken as it is now. Every channel whose keys in the scene are "
                                      "not that file's was written from the scene.")
            report["warnings"] += ["Taken from the file: %s." % x for x in got["taken"]] + ["Overwritten in the file: %s." % x for x in got["overwrites"]]
        else:
            raise NifSourceChanged(
                "%s is not the file this scene's record describes. Either a later export of this scene wrote it and that was undone "
                "or not saved with the scene, or the file was replaced. Three ways on: build on the backup that is the recorded file "
                "(%s); or take the file on disk as the source from now on, in which case every channel whose keys in the scene are "
                "not that file's is written from the scene; or name another base file."
                % (base, os.path.basename(backup) if backup else "none was found beside it"), backup)
    doc = na.NifDoc.from_bytes(raw)
    if not own_base:
        # another base file: its text keys and sequence settings count where this scene did not change its own (not kept)
        data = json.loads(json.dumps(data))
        taken, over = merge_from_base(data, doc)
        report["warnings"] += ["Taken from the base file: %s." % x for x in taken] + ["Overwritten in the base file: %s." % x for x in over]
    recs = data.get("sequences", [])
    if not recs and doc.sequences() and not allow_empty:
        raise NifSceneError("This scene lists no sequences for %s, and the file has %d. Writing would remove them all; that is only "
                            "done on request (allow_empty)." % (os.path.basename(base), len(doc.sequences())))
    node_map = nodes_of(group)
    root = doc.root()
    base_seqs = doc.sequences()
    base_names = [str(s.name) for s in base_seqs]
    matched = _match_sequences(recs, base_seqs)
    # nodes the base file animates in any sequence: import gave these keys in every sequence's frames
    file_driven = set()
    for s in base_seqs:
        for cb in s.blocks:
            if doc.transform_channel(cb) is not None:
                file_driven.add(str(cb.node_name))
    present = sorted(n for n in file_driven if n in node_map)
    bare = [n for n in present if not _has_keys(cmds, node_map[n])]
    if bare and len(bare) == len(present) and base_seqs:
        if not allow_static:
            raise NifNoKeys(NO_KEYS_TEXT % (len(bare), ", ".join(bare[:6]) + (", ..." if len(bare) > 6 else "")))
        report["warnings"].append((NO_KEYS_TEXT % (len(bare), ", ".join(bare[:6]) + (", ..." if len(bare) > 6 else "")))
                                  + " It was written so on request.")
    elif bare:
        report["warnings"].append("%s: no keys at all in the scene, where the file animates %s. Written as a still pose in every "
                                  "sequence." % (", ".join(bare[:8]) + (", ..." if len(bare) > 8 else ""), "it" if len(bare) == 1 else "them"))
    rests, others, statics = {}, {}, {}
    for nm, mnode in node_map.items():
        others[nm] = driven_by_other(mnode)
        statics[nm] = static_changes(mnode)
    stray = stray_keys(group)
    for nm in sorted(stray):
        fr = stray[nm]
        report["warnings"].append("%s has keys outside every sequence's frames (%s%s). They are not written. Move them into a sequence's "
                                  "frames, or make a sequence over them." % (nm, ", ".join("%g" % f for f in fr[:8]),
                                                                            ", ..." if len(fr) > 8 else ""))
    report["stray_keys"] = stray
    defs = []
    for rec in recs:
        _check_name(rec["name"], "The sequence name")
        src = matched.get(rec["id"])
        start_time = rec["start_time"]
        stop_time = _stop_time(rec, fps)
        f0, f1 = rec["start_frame"], rec["end_frame"]
        by_node = {}
        if src is not None:
            for cb in src.blocks:
                if doc.transform_channel(cb) is not None and str(cb.node_name) not in by_node:
                    by_node[str(cb.node_name)] = cb
        row = {"id": rec["id"], "name": rec["name"], "kept": [], "sampled": [], "why": {}, "start_time": start_time, "stop_time": stop_time}
        channels = []
        for nm, cb in by_node.items():
            if nm not in node_map:
                channels.append({"node": nm, "keep": cb})
                row["kept"].append(nm)
                if doc.find_node(nm) is not None and nm not in rec.get("outside", []):
                    # the file has this node and the scene had it: it was deleted in Maya
                    report["warnings"].append("%s: the node %s is no longer in the scene (deleted?). The file keeps its channel as it "
                                              "was." % (rec["name"], nm))
        for nm, mnode in node_map.items():
            cb = by_node.get(nm)
            other, static = others[nm], statics[nm]
            same, why = False, ""
            if src is not None and nm in file_driven:
                target0 = doc.find_node(nm)
                if target0 is not None:
                    if nm not in rests:
                        rests[nm] = rest_of(target0)
                    if other:
                        why = "driven by %s" % ", ".join(other)
                    elif static:
                        why = "its %s changed" % ", ".join(static)
                    else:
                        # compared over the frames the file's sequence had; a longer or shorter stretch does not touch a channel
                        # whose keys are unchanged and all lie inside the new length (a channel holds its last key after it)
                        f1_file = snap_frame(f0 + (src.stop_time - src.start_time) * fps)
                        same, why = keys_match(mnode, _channel_keys(doc, src, cb, rests[nm], fps, f0, f1_file), fps, f0, max(f1, f1_file))
                        if same and cb is not None and stop_time != src.stop_time:
                            kept_data = doc.transform_channel(cb)[1]
                            if kept_data is not None and [t for t in kept_data.key_times() if t > stop_time + 1e-6]:
                                same, why = False, "it has keys after the sequence's new end"
                if same and (cb is None or not resample):
                    if cb is not None:
                        channels.append({"node": nm, "keep": cb})
                        row["kept"].append(nm)
                    continue                                    # as the file has it (or the file does not move it here)
                if same and resample:
                    why = "every channel is read from the scene"
            if src is not None and nm in file_driven:
                pass                                            # read from the scene, for the reason in why
            else:
                # not a node the file animates (or a sequence the file does not have): a channel only when it has keys here
                if not other and not keys_inside(mnode, f0, f1):
                    continue
                why = ("driven by %s" % ", ".join(other)) if other else "keys in this sequence's frames"
            target = doc.find_node(nm)
            if target is None:
                report["warnings"].append("%s: the file has no node named %s; its keys were not written." % (rec["name"], nm))
                continue
            samples = sample_node(mnode, f0, f1, fps, start_time, stop_time)
            if cb is None and src is not None and nm in file_driven and not other and not static:
                # the file does not move this node in this sequence; if it still only stands at rest, it gets no channel
                q0 = na.rot_to_quat(target.rotation)
                if all(max(abs(a - b) for a, b in zip(x[1], target.translation)) <= 1e-5 and abs(x[3] - target.scale) <= 1e-6
                       and abs(abs(sum(a * b for a, b in zip(x[2], q0))) - 1.0) <= 1e-9 for x in samples):
                    continue
            # stepped stretches stay steps (not for a node something else drives: its keys do not say how it moves)
            steps = None
            if not other:
                frames_read = sample_frames(mnode, f0, f1)
                steps = step_values(mnode, frames_read, step_flags(mnode, frames_read))
            was = doc.transform_channel(cb) if cb is not None else None
            if was is not None and was[1] is not None and stop_time == src.stop_time:
                # a sample taken on a frame where the file has a key keeps that key's own time
                times = na.snap_times([x[0] for x in samples], [t for t in was[1].key_times() if start_time <= t <= stop_time],
                                      1.5 * SNAP / fps)
                samples = [(t,) + tuple(x[1:]) for t, x in zip(times, samples)]
                samples[-1] = (stop_time,) + tuple(samples[-1][1:])
            if any(max(s[4]) - min(s[4]) > 1e-4 * max(1.0, max(s[4])) for s in samples):
                report["warnings"].append("%s: %s is scaled differently on its three axes; a NIF node has one scale, the average was "
                                          "written." % (rec["name"], nm))
            if other:
                report["warnings"].append("%s: %s is driven by more than its own keys (%s), so it was read from the scene on every "
                                          "frame." % (rec["name"], nm, ", ".join(other)))
            if cb is not None and nm in rec.get("quat_nodes", []) and not resample:
                report["warnings"].append("%s: %s had quaternion rotation keys in the file. Its whole channel was read from the scene, "
                                          "so its rotation is now what Maya shows on every frame, not the file's own keys." % (rec["name"], nm))
            if target.type in na.SHAPE_TYPES:
                report["warnings"].append("%s: %s is a mesh (BSTriShape), not a node. That plays in game (seen on 1.10.163: a static "
                                          "with a looping SpecialIdle keyed on its mesh moved), but no vanilla file does it (0 of "
                                          "13,969 channels)." % (rec["name"], nm))
            elif cb is None and doc.collision_under(target):
                # only for a node the file itself did not animate here: a channel the file came with is built to work
                held = doc.collision_under(target)
                where = "carries a collision object" if held == [nm] else "has a collision object on or below it (%s)" % ", ".join(held)
                report["warnings"].append("%s: %s %s. Seen in game (1.10.163, crowbar_misc.nif used as a static, looping SpecialIdle): "
                                          "a keyed node with that loose item's collision on it, or on a node below it, did not move. "
                                          "Two things worked there: keying the mesh instead, and taking the collision off "
                                          "(nif_anim.NifDoc.remove_collision). Vanilla doors whose keyed nodes carry collision do move; "
                                          "the difference is in the physics data and is not understood." % (rec["name"], nm, where))
            channels.append({"node": nm, "samples": [s[:4] for s in samples], "steps": steps,
                             "skip": sample_skips(mnode, sample_frames(mnode, f0, f1), f0)})
            row["sampled"].append(nm)
            row["why"][nm] = why
        keys = [[float(t), x] for t, x in rec.get("text_keys", [])]
        as_source = src is not None and [(t, x) for t, x in keys] == [(t, "" if x is None else str(x)) for t, x in doc.text_keys(src)] \
            and stop_time == src.stop_time
        if not as_source:                # text keys the file itself has are written back as they are, whatever they say
            for k in keys:
                if k[1].lower() == "end" and k is keys[-1] and abs(k[0] - stop_time) > 1e-6:
                    report["warnings"].append("%s: the text key 'end' was at %.4f s and the sequence stops at %.4f s; it was moved to "
                                              "the stop time." % (rec["name"], k[0], stop_time))
                    k[0] = stop_time
            if not keys or keys[0][1].lower() != "start" or keys[-1][1].lower() != "end":
                report["warnings"].append("%s: the text keys do not begin with 'start' and finish with 'end', as every vanilla sequence "
                                          "does." % rec["name"])
        defs.append({"name": rec["name"], "start_time": start_time, "stop_time": stop_time, "cycle_type": rec["cycle_type"],
                     "frequency": rec.get("frequency", 1.0), "weight": rec.get("weight", 1.0),
                     "accum_root": rec.get("accum_root") or (str(root.name) if root is not None and root.name is not None else None),
                     "text_keys": keys, "channels": channels, "keep_other": src})
        report["sequences"].append(row)
    names = [d["name"] for d in defs]
    new_dups = sorted(set(n for n in names if names.count(n) > 1 and base_names.count(n) < names.count(n)))
    if new_dups:
        raise NifSceneError("Two sequences are named %s. The game finds a sequence by its name; rename one." % ", ".join(new_dups))
    try:
        rep = doc.set_sequences(defs, log=log)
    except na.NifFormatError as e:
        raise NifSceneError(str(e))
    report["library"] = rep
    if rep.get("fillers"):
        report["warnings"].append("%d empty key blocks were written to fill the places of removed blocks, because this file has blocks "
                                  "the tool cannot renumber (%s)." % (rep["fillers"], ", ".join(doc.unknown_types())))
    out_bytes = doc.to_bytes()
    report["backup"] = write_file(out_path, out_bytes)
    report["bytes"] = len(out_bytes)
    if _same_file(out_path, source):
        _rebaseline(group, na.NifDoc.from_bytes(out_bytes), hashlib.sha1(out_bytes).hexdigest(),
                    {row["id"]: row["sampled"] for row in report["sequences"]})
        report["rebaselined"] = True
    for w in report["warnings"]:
        log("NOTE: " + w)
    if report["backup"]:
        log("The file that was there is kept as %s." % report["backup"])
    log("Wrote %s: %d sequences (%s)." % (out_path, len(defs), "; ".join(
        "%s: %d channels as in the source, %d from the scene's keys" % (label(data, r), len(r["kept"]), len(r["sampled"]))
        for r in report["sequences"])))
    return report


def _rebaseline(group, doc, sha1, sampled=None):
    """After the source file itself was written: the scene's record describes that file. Each sequence points at its
    place in the new file and holds the times and text keys that were written, and the stored hash is the new file's.
    Done outside the undo queue: the file cannot be taken back by Ctrl+Z, so its description must not be either."""
    def go():
        data = scene_data(group)
        seqs = doc.sequences()
        node_map = nodes_of(group)
        for i, rec in enumerate(data.get("sequences", [])):
            if i >= len(seqs):
                break
            s = seqs[i]
            rec["source_index"], rec["source_name"] = i, str(s.name)
            rec["start_time"], rec["stop_time"] = s.start_time, s.stop_time
            rec["text_keys"] = [[t, "" if x is None else str(x)] for t, x in doc.text_keys(s)]
            chans = [(str(cb.node_name), doc.transform_channel(cb)) for cb in s.blocks if doc.transform_channel(cb) is not None]
            rec["channels"] = [n for n, _c in chans if n in node_map]
            # a channel just written from the scene is the scene's own now, not a file's quaternion channel to warn about
            rec["quat_nodes"] = [n for n in rec.get("quat_nodes", []) if n not in (sampled or {}).get(rec["id"], [])]
            rec.pop("nodes", None)
            rec["imported"] = {p_: json.loads(json.dumps(rec.get(p_))) for p_ in PROPS}
        data.pop("source_sha1", None)
        set_scene_data(group, data)
    _outside_undo(go)
    _set_hash(group, sha1)
