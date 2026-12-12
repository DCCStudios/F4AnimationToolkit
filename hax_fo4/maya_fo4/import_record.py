"""Import records tied to the keys they describe.

The F4 Toolkit importer leaves one record per imported clip on the character's game Root joint
(attribute fo4ImportedClipInfo, a JSON list, newest last). The exporter reads it to write an
untouched clip back as it came in (blend hint, track list, reference frame, variants, binding,
annotation offset, paired offset). A frame range alone does not say whether the keys in that
range are still the imported clip (audit A8, D3 and D4), so each record also carries a
fingerprint of the keys the import wrote:

    "fingerprint": {"sceneFps": 30.0, "nodes": {control or joint name without namespace:
                    [key count, sum of times, sum of squared times, sum of values,
                     sum of absolute values, sum of value times its key number,
                     signed sum (audit A11, see node_summary)]}}

Times are seconds from the clip's first frame, so a change of the scene's time unit with
"update animation" and a shift of all keys keep the fingerprint. At export, match() compares the
keys in the exported range with each record and says which case it is:

    untouched   every fingerprinted control still has the same keys: apply the whole record
    edited      the same clip with changes: at least a quarter of the controls are unchanged.
                Apply the structural facts (blend hint and additive base, track list, skeleton,
                variants, binding, annotation offset); range bound facts (the imported
                reference frame as it was, the stored paired offset) apply only when the range
                and the keys of Root are unchanged
    unrelated   the keys in that range are something else: ignore the record

Keys moved as a block are followed: when the exported range has the record's length and the
keys there match the record shifted, the record applies with that shift. A time unit change
is followed through the record's sceneFps.
"""
import json
import math
import os

import maya.cmds as cmds
import maya.mel as mel

CLIP_INFO_ATTR = "fo4ImportedClipInfo"
EDITED_SHARE = 0.25          # share of unchanged controls for "the same clip, edited"
RANK = {"untouched": 3, "edited": 2, "unrelated": 1}


def scene_fps():
    try:
        fps = float(mel.eval("currentTimeUnitToFPS"))
        return fps if fps > 0 else 30.0
    except Exception:
        return 30.0


def bare(node):
    return node.split("|")[-1].rsplit(":", 1)[-1]


def _resolve(name, namespace):
    for cand in (("%s:%s" % (namespace, name)) if namespace else name, name):
        found = cmds.ls(cand, long=True) or []
        if len(found) == 1:
            return found[0]
    return None


def _curves(node):
    """[(attribute, anim curve)] driving node's attributes directly, sorted by attribute."""
    pairs = cmds.listConnections(node, source=True, destination=False, type="animCurve", connections=True, plugs=False) or []
    out = []
    for i in range(0, len(pairs) - 1, 2):
        out.append((pairs[i].split(".", 1)[-1], pairs[i + 1]))
    out.sort()
    return out


def _round(v):
    if v == 0.0 or not math.isfinite(v):
        return 0.0
    return float("%.9g" % v)


def _sign(attr, i):
    """+1 or -1, fixed for a channel and a key number: the weights of the signed sums below."""
    import zlib
    return 1.0 if zlib.crc32(("%s:%d" % (attr, i)).encode("ascii", "replace")) & 1 else -1.0


def node_summary(node, start, end, fps):
    """The numbers of one node's keys between scene frames start and end (seconds from start): key count, sum of times,
    sum of squared times, sum of values, sum of absolute values, weighted sum, and (since audit A11) a signed sum: each
    value times +1 or -1 fixed by its channel and key number, kept at full precision. One key edited by d moves the
    signed sum by exactly d, whatever the clip's length, while the other sums are compared relative to their size (a
    single key on a long clip needed 5 to 10 degrees to show)."""
    n = 0
    t1 = t2 = v1 = va = vw = sg = 0.0
    for attr, curve in _curves(node):
        times = cmds.keyframe(curve, query=True, time=(start - 1e-3, end + 1e-3), timeChange=True) or []
        values = cmds.keyframe(curve, query=True, time=(start - 1e-3, end + 1e-3), valueChange=True) or []
        for i, (t, v) in enumerate(zip(times, values)):
            s = (float(t) - start) / fps
            n += 1
            t1 += s
            t2 += s * s
            v1 += v
            va += abs(v)
            vw += v * n
            sg += _sign(attr, i) * v
    return [n, _round(t1), _round(t2), _round(v1), _round(va), _round(vw), sg if math.isfinite(sg) else 0.0]


SIGNED_TOL = 1e-9           # signed key sum: relative to the sum of absolute values (float noise of a save and reload)
POSE_SIGNED_TOL = 2e-6      # signed pose sum: per sample in quadrature, internal units (2e-6 radians is about 0.0001 degrees)


def fingerprint(nodes, start, end, fps=None, samples=None):
    """Fingerprint of the keys on nodes (full or short names) between scene frames start and end.

    With samples=(seconds per sample, count) it also holds the pose at those clip times ("pose", see
    pose_summary), so a re-key of the same motion (a bake) still counts as the imported clip."""
    fps = float(fps or scene_fps())
    out = {}
    pose = {}
    static = {}
    for node in nodes:
        if node and cmds.objExists(node):
            out[bare(node)] = node_summary(node, start, end, fps)
            if samples:
                pose[bare(node)] = pose_summary(node, start, samples[0], int(samples[1]), fps)
                values = static_values(node)
                if values:
                    static[bare(node)] = values
    fp = {"sceneFps": fps, "nodes": out}
    if samples:
        fp["pose"] = {"step": float(samples[0]), "count": int(samples[1]), "nodes": pose, "static": static}
    return fp


STATIC_ATTRS = ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ", "scaleX", "scaleY", "scaleZ",
                "visibility")


def static_values(node):
    """{attribute: value} of the transform channels of node that no animation curve drives (their static value at
    import). A later bake keys them with that same value; pose_summary leaves such curves out."""
    import maya.api.OpenMaya as om2
    driven = set(attr for attr, _c in _curves(node))
    out = {}
    for attr in STATIC_ATTRS:
        if attr in driven:
            continue
        try:
            if cmds.attributeQuery(attr, node=node, exists=True):
                sel = om2.MSelectionList()
                sel.add("%s.%s" % (node, attr))
                # Internal units (centimetres, radians): the units MFnAnimCurve.evaluate gives in pose_summary.
                out[attr] = float(sel.getPlug(0).asDouble())
        except Exception:
            continue
    return out


def _constant_at_default(node, attr, values):
    """True for a curve that holds the attribute's default value over the samples (a bake of a channel nobody
    keyed, such as visibility 1 or scale 1): it changes nothing, so the pose summary leaves it out."""
    if not values or max(values) - min(values) > 1e-9:
        return False
    try:
        default = cmds.attributeQuery(attr.split("[")[0], node=node, listDefault=True)
    except Exception:
        return False
    return bool(default) and len(default) == 1 and abs(float(default[0]) - values[0]) <= 1e-9


def pose_summary(node, start, step_seconds, count, fps, static=None):
    """[curves, sum of values, sum of absolute values, weighted sum] of the curves on node, evaluated at the clip's
    sample times start + k * step_seconds * fps (scene frames, k = 0..count-1). Unlike node_summary it does
    not depend on where the keys are: a bake of the same motion gives the same numbers. Curves that hold the
    attribute's default value all along are left out on both sides, and so is a curve on a channel that had no
    curve at import (static, {attribute: value}) when it holds that recorded value all along (a bake keys every
    channel, the static translations of Chest or Camera included)."""
    import maya.api.OpenMaya as om2
    import maya.api.OpenMayaAnim as oma2
    unit = om2.MTime.uiUnit()
    times = [om2.MTime(start + k * step_seconds * fps, unit) for k in range(count)]
    n = 0
    v1 = va = vw = sg = 0.0
    for attr, curve in _curves(node):
        try:
            sel = om2.MSelectionList()
            sel.add(curve)
            fn = oma2.MFnAnimCurve(sel.getDependNode(0))
            values = [fn.evaluate(t) for t in times]
        except Exception:
            continue
        if _constant_at_default(node, attr, values):
            continue
        if static and attr in static and values and max(abs(v - static[attr]) for v in values) <= 1e-6 * max(1.0, abs(static[attr])):
            continue
        n += 1
        weight = float(sum(ord(ch) for ch in attr) % 97 + 1)      # ties each sum to its channel
        for k, v in enumerate(values):
            v1 += v
            va += abs(v)
            vw += v * (k + 1) * weight
            sg += _sign(attr, k) * v
    # The fifth number (audit A11): the signed sum, compared per sample (see _pose_close), so one edited key shows.
    return [n, _round(v1), _round(va), _round(vw), sg if math.isfinite(sg) else 0.0]


def _close(a, b):
    return abs(a - b) <= 1e-4 * max(1.0, abs(a), abs(b))


def _signed_close(have, want):
    """The signed key sums (7th number) agree, when both summaries have one: within float noise of the sum of absolute
    values. A record written before audit A11 has no signed sum and is compared as before."""
    if len(have) < 7 or len(want) < 7:
        return True
    return abs(have[6] - want[6]) <= SIGNED_TOL * max(1.0, abs(have[4]), abs(want[4]))


def _pose_close(have, want, count=None):
    """Pose summaries agree within the tolerance of a bake: sums over many samples carry float noise. The signed sum
    (5th number, when both have it) is held to POSE_SIGNED_TOL per sample in quadrature, so a bake of the same motion
    passes and one edited key does not."""
    if not (int(have[0]) == int(want[0]) and all(abs(a - b) <= 1e-5 * max(1.0, abs(a), abs(b))
                                                  for a, b in zip(have[1:4], want[1:4]))):
        return False
    if len(have) >= 5 and len(want) >= 5:
        samples = max(1, int(have[0]) * int(count or 1))
        return abs(have[4] - want[4]) <= POSE_SIGNED_TOL * math.sqrt(samples) + SIGNED_TOL * max(1.0, abs(have[2]))
    return True


def compare(recorded, namespace, start, end, fps):
    """Compare a recorded fingerprint with the keys now on the same nodes over start..end.

    A control whose keys differ but whose pose at the clip's sample times is the same (a bake of the same
    motion, keys at other times) counts as the same and is listed in "rekeyed".
    Returns {"total", "same", "same_times", "changed": [names], "missing": [names], "rekeyed": [names]}."""
    nodes = (recorded or {}).get("nodes") or {}
    pose = (recorded or {}).get("pose") or {}
    same = same_times = 0
    changed, missing, rekeyed = [], [], []
    for name, want in sorted(nodes.items()):
        node = _resolve(name, namespace)
        if node is None:
            missing.append(name)
            continue
        have = node_summary(node, start, end, fps)
        times_ok = int(have[0]) == int(want[0]) and _close(have[1], want[1]) and _close(have[2], want[2])
        values_ok = all(_close(a, b) for a, b in zip(have[3:6], want[3:6])) and _signed_close(have, want)
        if times_ok:
            same_times += 1
        if times_ok and values_ok:
            same += 1
        elif int(have[0]) > 0 and name in (pose.get("nodes") or {}) and _pose_close(
                # keys in the range now (a bake writes them; keys cut or moved away leave none, and a node whose pose is
                # constant would otherwise match whatever static value it keeps)
                pose_summary(node, start, pose["step"], pose["count"], fps, (pose.get("static") or {}).get(name)),
                pose["nodes"][name], pose["count"]):
            same += 1
            rekeyed.append(name)
        else:
            changed.append(name)
    return {"total": len(nodes), "same": same, "same_times": same_times, "changed": changed, "missing": missing,
            "rekeyed": rekeyed}


# --------------------------------------------------------------------------- game pose (rig independent)
#
# Control channel values mean different poses on another rig build (rig 2.0.0 changes the control axes), so a record
# also carries the rig version it was made on and the pose of the game joints at a few times of the clip. A record
# made on another rig version is compared by that pose; an "untouched" match by channels is confirmed by it too.

POSE_FRACTIONS = (0.0, 0.25, 0.5, 0.75, 1.0)
POSE_TOL = (1e-3, 0.01)          # units, degrees


def rig_version(namespace):
    """fo4RigInfo.rigVersion of the character in this namespace, or None."""
    try:
        from . import scene as scenemod
        info = scenemod.rig_info_for(namespace or "")
        if info and cmds.attributeQuery("rigVersion", node=info, exists=True):
            return str(cmds.getAttr(info + ".rigVersion") or "") or None
    except Exception:
        pass
    return None


def _game_locals(namespace, start, end, fractions):
    """[{HKX bone name: [tx, ty, tz, qx, qy, qz, qw]}] of the character's game joints at the given fractions of the
    scene frames start..end, read the way the exporter reads them (sampling.sample_clip: every frame in order, DG
    evaluation, HKX locals), so the numbers repeat exactly. Root has the rig's master placement taken out."""
    import maya.api.OpenMaya as om2
    from . import sampling
    from . import scene as scenemod
    lo, hi = int(math.floor(start + 1e-6)), int(math.ceil(end - 1e-6))
    clip = sampling.sample_clip(lo, hi, namespace=namespace or "", log=lambda m: None)
    names = clip["bone_names"]
    frames = clip["frames"]
    q = None
    try:
        from . import rig_utils
        p = rig_utils.master_placement(namespace or "", lo)
        if not rig_utils.is_identity(p):
            gs_node = scenemod.find_game_space(namespace or "")
            g = om2.MMatrix(cmds.xform(gs_node, q=True, worldSpace=True, matrix=True)) if gs_node else om2.MMatrix()
            q = g * p.inverse() * g.inverse()
    except Exception:
        q = None
    out = []
    for f in fractions:
        row = frames[min(len(frames) - 1, max(0, int(round(f * (len(frames) - 1)))))]
        d = {}
        for i, name in enumerate(names):
            T, R = row[i][0], row[i][1]
            if i == 0 and q is not None:
                tm = om2.MTransformationMatrix()
                tm.setRotation(om2.MQuaternion(*R))
                tm.setTranslation(om2.MVector(*T), om2.MSpace.kTransform)
                tm = om2.MTransformationMatrix(tm.asMatrix() * q)
                t, r = tm.translation(om2.MSpace.kTransform), tm.rotation(asQuaternion=True)
                T, R = (t.x, t.y, t.z), (r.x, r.y, r.z, r.w)
            d[name] = [round(v, 6) for v in tuple(T) + tuple(R)]
        out.append(d)
    return out


def game_pose(namespace, start, end):
    """The game pose a record carries: {"fractions", "bones": {name: [7 numbers per fraction]}}."""
    bones = {}
    for d in _game_locals(namespace, start, end, POSE_FRACTIONS):
        for name, v in d.items():
            bones.setdefault(name, []).append(v)
    return {"fractions": list(POSE_FRACTIONS), "bones": bones}


def compare_pose(recorded, namespace, start, end):
    """Compare a recorded game pose with the game joints now over start..end. Same shape as compare()."""
    fr = recorded.get("fractions") or []
    now = _game_locals(namespace, start, end, fr)
    same, changed, missing = 0, [], []
    for name, rows in sorted((recorded.get("bones") or {}).items()):
        ok = True
        for k, want in enumerate(rows):
            have = now[k].get(name) if k < len(now) else None
            if have is None:
                missing.append(name)
                ok = None
                break
            dt = math.sqrt(sum((a - b) ** 2 for a, b in zip(have[:3], want[:3])))
            # Normalised: the stored components are rounded, and acos turns a dot of 0.999999 into 0.16 degrees.
            na = math.sqrt(sum(a * a for a in have[3:])) or 1.0
            nb = math.sqrt(sum(b * b for b in want[3:])) or 1.0
            dot = min(1.0, abs(sum(a * b for a, b in zip(have[3:], want[3:]))) / (na * nb))
            if dt > POSE_TOL[0] or math.degrees(2.0 * math.acos(dot)) > POSE_TOL[1]:
                ok = False
                break
        if ok:
            same += 1
        elif ok is False:
            changed.append(name)
    total = len(recorded.get("bones") or {})
    return {"total": total, "same": same, "same_times": same, "changed": changed, "missing": missing, "rekeyed": [], "by": "pose"}


def classify(cmp):
    total = cmp["total"]
    if total <= 0:
        return "unrelated"
    if cmp["same"] == total:
        return "untouched"
    if cmp["same"] >= max(1, int(math.ceil(EDITED_SHARE * total))):
        return "edited"
    return "unrelated"


LAST_WARNINGS = []      # what load_records left out the last time it read a damaged record


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _valid_rows(rows, width):
    return isinstance(rows, list) and all(isinstance(r, list) and len(r) == width and all(_num(x) for x in r) for r in rows)


# Limits of a record's values (audit A12 N3: referenceFrameSamples = 1e99 ran out of memory). A clip longer than these is
# far beyond anything Fallout 4 plays; a value past them is damage, not a clip.
MAX_FRAMES = 1000000
MAX_FRAME_TIME = 1.0e7
MAX_FPS = 1000.0
MAX_SAMPLES = 100000
MAX_TRACKS = 256
MAX_NODES = 20000
MAX_TEXT = 4096
MAX_FRACTIONS = 64


def _int_in(v, lo, hi):
    return _num(v) and float(v) == int(v) and lo <= v <= hi


def _flag(v):
    return isinstance(v, bool) or (_num(v) and v in (0, 1))


def _text(v, limit=MAX_TEXT):
    return isinstance(v, str) and len(v) <= limit


def _vec(v, n):
    return isinstance(v, list) and len(v) == n and all(_num(x) and abs(x) < 1e12 for x in v)


def _trs(v):
    return isinstance(v, list) and len(v) == 3 and _vec(v[0], 3) and _vec(v[1], 4) and _vec(v[2], 3) \
        and sum(x * x for x in v[1]) > 1e-12


def _field_rules(sample_cap=MAX_SAMPLES):
    """{field: (test, reason)} of the plain (non nested) facts of a record."""
    return {
        "sourcePath": (_text, "is not a path"),
        "fps": (lambda v: _num(v) and 0 < v <= MAX_FPS, "is not a frame rate"),
        "sceneFps": (lambda v: _num(v) and 0 < v <= MAX_FPS, "is not a frame rate"),
        "fpsOriginal": (lambda v: _num(v) and 0 < v <= MAX_FPS, "is not a frame rate"),
        "numFrames": (lambda v: _int_in(v, 1, MAX_FRAMES), "is not a frame count"),
        "numFramesOriginal": (lambda v: _int_in(v, 1, MAX_FRAMES), "is not a frame count"),
        "duration": (lambda v: _num(v) and 0 <= v <= MAX_FRAME_TIME, "is not a duration"),
        "keepTiming": (_flag, "is not true or false"),
        "skeleton": (lambda v: v in ("1st", "3rd", "pa1st", "pa3rd"), "is not 1st, 3rd, pa1st or pa3rd"),
        "skeletonReason": (_text, "is not text"),
        "blendHint": (lambda v: _int_in(v, 0, 2), "is not a blend hint (0, 1 or 2)"),
        "trackBones": (lambda v: isinstance(v, list) and 0 < len(v) <= MAX_TRACKS and all(_text(b, 128) for b in v),
                       "is not a list of bone names (at most %d)" % MAX_TRACKS),
        "hasReferenceFrame": (_flag, "is not true or false"),
        "referenceFrameSamples": (lambda v: _int_in(v, 0, sample_cap),
                                  "is not a sample count of at most %d (four times the clip's frames)" % sample_cap),
        "referenceFrameForward": (lambda v: _vec(v, 3) and any(abs(x) > 1e-9 for x in v), "is not an axis"),
        "referenceFrameUp": (lambda v: _vec(v, 3) and any(abs(x) > 1e-9 for x in v), "is not an axis"),
        "referenceFrameComponents": (lambda v: isinstance(v, dict) and all(k in v and _flag(v[k]) for k in ("x", "y", "z", "yaw")),
                                     "is not the four components x, y, z and yaw"),
        "referenceFrameDuration": (lambda v: _num(v) and 0 <= v <= MAX_FRAME_TIME, "is not a duration"),
        "bindingStored": (_flag, "is not true or false"),
        "variants": (lambda v: isinstance(v, list) and len(v) <= 16 and all(_text(x, 256) for x in v), "is not a list of names"),
        "annotationTimeOffset": (lambda v: _num(v) and abs(v) <= MAX_FRAME_TIME, "is not a time"),
        "class": (lambda v: _text(v, 128), "is not a class name"),
        "rotationQuant": (lambda v: _text(v, 64), "is not a quantization name"),
        "syncOffset": (lambda v: _vec(v, 16), "is not 16 numbers"),
        "rootFirstFrame": (_trs, "is not a transform (translation, rotation, scale)"),
        "rootLastFrame": (_trs, "is not a transform (translation, rotation, scale)"),
        "rigVersion": (lambda v: _text(v, 64), "is not a version"),
        "convertedAxes": (lambda v: isinstance(v, dict) and all(_text(x, 64) for x in v.values()), "is not a pair of versions"),
        "emptyAnnotations": (lambda v: isinstance(v, dict) and _int_in(v.get("count", 0), 0, MAX_FRAMES)
                             and isinstance(v.get("frames", []), list) and len(v.get("frames", [])) <= 10000
                             and all(_num(x) for x in v.get("frames", [])), "is not an annotation summary"),
    }


# Every field validate_record checks (the plain facts, the nested ones and the frame range). The fuzz test iterates this
# list, so a field added here is tested, and a field whose check is removed turns the test red (audit A13 item 1).
NESTED_FIELDS = ("additive", "fingerprint", "gamePose", "startFrame", "endFrame")
VALIDATED_FIELDS = tuple(_field_rules().keys()) + NESTED_FIELDS


def _check_fields(rec):
    """[(field, reason)] of the fields of a record that are present and wrong, for the plain (non nested) facts."""
    bad = []
    n_frames = rec.get("numFrames") if _int_in(rec.get("numFrames"), 1, MAX_FRAMES) else None
    n_orig = rec.get("numFramesOriginal") if _int_in(rec.get("numFramesOriginal"), 1, MAX_FRAMES) else None
    sample_cap = min(MAX_SAMPLES, 4 * max(n_frames or 0, n_orig or 0, 2)) if (n_frames or n_orig) else MAX_SAMPLES
    rules = _field_rules(sample_cap)
    for field, (ok, why) in rules.items():
        if field in rec and rec[field] is None:
            # null is "absent": the exporter tests some facts with `in` (blendHint: int(rec["blendHint"])), so a null
            # value is taken out rather than left for it to read (fuzz record 305).
            del rec[field]
            continue
        if field in rec:
            try:
                good = bool(ok(rec[field]))
            except Exception:
                good = False
            if not good:
                bad.append((field, why))
    add = rec.get("additive")
    if add is not None:
        good = isinstance(add, dict) and all(_text(add.get(k, "")) for k in ("mode", "base", "baseClip")) \
            and (add.get("baseFrame") is None or (_num(add.get("baseFrame")) and abs(add["baseFrame"]) <= MAX_FRAME_TIME)) \
            and (add.get("hint") is None or _int_in(add.get("hint"), 0, 2)) \
            and (add.get("basePose") is None or (isinstance(add.get("basePose"), list) and len(add["basePose"]) <= MAX_TRACKS
                                                 and all(_trs(r) for r in add["basePose"])))
        if not good:
            bad.append(("additive", "is not an additive base (mode, base, basePose rows of translation, rotation, scale)"))
    return bad


def _check_fingerprint(fp):
    """(fingerprint or None, pose kept, reason). Node summaries are 6 or 7 numbers; the pose has a positive step, a
    sample count of at most MAX_SAMPLES and summaries of 4 or 5 numbers."""
    if not isinstance(fp, dict) or not isinstance(fp.get("nodes"), dict) or len(fp["nodes"]) > MAX_NODES:
        return None, False, "is not a node table of at most %d nodes" % MAX_NODES
    if "sceneFps" in fp and not (_num(fp["sceneFps"]) and 0 < fp["sceneFps"] <= MAX_FPS):
        return None, False, "has no frame rate"
    for k, v in fp["nodes"].items():
        if not (_text(k, 256) and isinstance(v, list) and len(v) in (6, 7) and all(_num(x) for x in v)):
            return None, False, "has a node summary that is not 6 or 7 numbers"
    pose = fp.get("pose")
    if pose is None:
        return fp, True, ""
    ok = isinstance(pose, dict) and _num(pose.get("step")) and 0 < pose["step"] <= 1000.0 \
        and _int_in(pose.get("count"), 1, MAX_SAMPLES) and isinstance(pose.get("nodes"), dict) \
        and len(pose["nodes"]) <= MAX_NODES \
        and all(_text(k, 256) and isinstance(v, list) and len(v) in (4, 5) and all(_num(x) for x in v) for k, v in pose["nodes"].items()) \
        and isinstance(pose.get("static", {}), dict) and len(pose.get("static", {})) <= MAX_NODES \
        and all(isinstance(d, dict) and len(d) <= 32 and all(_text(a, 64) and _num(x) for a, x in d.items())
                for d in pose.get("static", {}).values())
    if ok:
        return fp, True, ""
    fp = dict(fp)
    fp.pop("pose", None)
    return fp, False, "pose"


def _check_game_pose(gp):
    if not isinstance(gp, dict):
        return False
    fr, bones = gp.get("fractions"), gp.get("bones")
    return isinstance(fr, list) and 0 < len(fr) <= MAX_FRACTIONS and all(_num(x) and 0.0 <= x <= 1.0 for x in fr) \
        and isinstance(bones, dict) and 0 < len(bones) <= 512 \
        and all(_text(k, 128) and _valid_rows(rows, 7) and len(rows) == len(fr) for k, rows in bones.items())


def validate_record(rec, where=""):
    """A record with its damaged parts left out, or None when what is left cannot describe a clip. Returns (record or None,
    [warnings naming the field]). Never raises (audit A11 defect 4, audit A12 N3).

    The record must be a dict whose startFrame and endFrame are finite, within +-MAX_FRAME_TIME and in order, at most
    MAX_FRAMES apart; else it is ignored. Every other field the exporter and importer read is checked for its type, its
    finiteness, its range and its size (frame and sample counts, list lengths against the skeleton's at most
    MAX_TRACKS bones; referenceFrameSamples at most four times the clip's frame count): a field that fails is dropped,
    and the record then works as one written without that fact. fingerprint (key data), its pose, and gamePose are
    checked as a whole the same way."""
    out = []
    try:
        if not isinstance(rec, dict):
            return None, ["%s: an import record is a %s, not a record; it is ignored" % (where, type(rec).__name__)]
        s, e = rec.get("startFrame"), rec.get("endFrame")
        if not (_num(s) and _num(e) and abs(s) <= MAX_FRAME_TIME and abs(e) <= MAX_FRAME_TIME and e >= s and e - s <= MAX_FRAMES):
            src = rec.get("sourcePath")
            return None, ["%s: import record %s has no usable startFrame and endFrame; it is ignored"
                          % (where, repr(src)[:120] if _text(src) else "(no source path)")]
        rec = dict(rec)
        name = os.path.basename(rec["sourcePath"]) if _text(rec.get("sourcePath")) and rec.get("sourcePath") else "an import record"
        for field, why in _check_fields(rec):
            rec.pop(field, None)
            out.append("%s: %s: %s %s and was left out" % (where, name, field, why))
        if rec.get("fingerprint") is not None:
            fp, pose_ok, why = _check_fingerprint(rec["fingerprint"])
            if fp is None:
                rec.pop("fingerprint", None)
                out.append("%s: %s: fingerprint %s and was left out (the record is compared as one without key data)" % (where, name, why))
            else:
                pose = fp.get("pose")
                if pose_ok and pose is not None:
                    # The pose samples must fit the record's range: count x step at most the range in seconds (plus two
                    # samples), so a damaged count cannot make the comparison evaluate the curves a million times.
                    fps = rec.get("sceneFps") or fp.get("sceneFps") or 30.0
                    span = (float(e) - float(s)) / float(fps)
                    if pose["count"] > span / float(pose["step"]) + 2:
                        fp = dict(fp)
                        fp.pop("pose", None)
                        pose_ok = False
                rec["fingerprint"] = fp
                if not pose_ok:
                    out.append("%s: %s: fingerprint.pose is damaged and was left out" % (where, name))
        if rec.get("gamePose") is not None and not _check_game_pose(rec["gamePose"]):
            rec.pop("gamePose", None)
            out.append("%s: %s: gamePose is damaged and was left out" % (where, name))
        return rec, out
    except Exception as exc:          # a shape no rule foresaw: the whole record is left out, still never raised
        return None, out + ["%s: an import record could not be read (%s); it is ignored" % (where, type(exc).__name__)]


def load_records(root_joint):
    """The import records on a Root joint, each checked by validate_record. A damaged record or part is left out with a
    warning (in LAST_WARNINGS and Maya's warning line), never an exception in the export or the import."""
    del LAST_WARNINGS[:]
    try:
        if not (root_joint and cmds.attributeQuery(CLIP_INFO_ATTR, node=root_joint, exists=True)):
            return []
        raw = cmds.getAttr(root_joint + "." + CLIP_INFO_ATTR) or "[]"
    except Exception:
        return []
    try:
        data = json.loads(raw)
    except Exception as e:
        LAST_WARNINGS.append("%s.%s is not readable JSON (%s); its import records are ignored" % (root_joint, CLIP_INFO_ATTR, e))
        data = []
    data = data if isinstance(data, list) else [data]
    out = []
    for rec in data:
        good, warns = validate_record(rec, "%s.%s" % (root_joint.split("|")[-1], CLIP_INFO_ATTR))
        LAST_WARNINGS.extend(warns)
        if good is not None:
            out.append(good)
    for w in LAST_WARNINGS:
        try:
            cmds.warning("[FO4] " + w)
        except Exception:
            pass
    return out


def record_range(rec, fps_now):
    """(start, end) of a record in scene frames at the current rate."""
    k = fps_now / float(rec.get("sceneFps") or fps_now)
    return float(rec["startFrame"]) * k, float(rec["endFrame"]) * k


def _name(rec):
    import os
    return os.path.basename(str(rec.get("sourcePath") or "")) or "an imported clip"


def match(records, namespace, lo, hi, fps_now=None):
    """Which import record, if any, describes the keys in scene frames lo..hi now.

    Returns {"state": "untouched" | "edited" | "unrelated" | "none", "record", "shift" (frames the
    keys moved, 0 when none), "same_range" (the exported range is the record's range, after a
    shift), "compare", "message", "others" (other records whose range overlaps lo..hi),
    "records" (how many exist)}. "none" means no record lies near the range."""
    fps_now = float(fps_now or scene_fps())
    lo, hi = min(lo, hi), max(lo, hi)
    best = None
    others = []
    for idx in range(len(records or []) - 1, -1, -1):
        rec = records[idx]
        try:
            s, e = record_range(rec, fps_now)
        except (KeyError, TypeError, ValueError):
            continue
        overlap = min(e, hi) - max(s, lo)
        same_range = abs(s - lo) < 0.5 and abs(e - hi) < 0.5
        cands = []
        if same_range:
            cands.append((0.0, True))
        else:
            if abs((e - s) - (hi - lo)) < 0.5:
                cands.append((lo - s, True))
            if overlap >= 0 and (overlap + 1.0) >= 0.5 * (e - s + 1.0) and (overlap + 1.0) >= 0.5 * (hi - lo + 1.0):
                cands.append((0.0, False))
        if overlap >= 0 and not cands:
            others.append(rec)
        version_now = rig_version(namespace) if rec.get("rigVersion") else None
        for shift, aligned in cands:
            fp = rec.get("fingerprint")
            gp = rec.get("gamePose")
            other_rig = bool(rec.get("rigVersion") and version_now and version_now != rec.get("rigVersion"))
            if other_rig and gp:
                # Made on another rig build: the channel values mean another pose there, the game joints do not.
                cmp = compare_pose(gp, namespace, s + shift, e + shift)
                cmp["rig_versions"] = (rec.get("rigVersion"), version_now)
                state = classify(cmp)
            elif other_rig:
                cmp = None
                state = "edited" if aligned else "unrelated"
            elif fp:
                cmp = compare(fp, namespace, s + shift, e + shift, fps_now)
                state = classify(cmp)
                if state == "untouched" and gp:
                    # The same keys can drive another pose when the rig file changed under them: the pose decides.
                    pc = compare_pose(gp, namespace, s + shift, e + shift)
                    if pc["same"] != pc["total"]:
                        cmp["pose_changed"] = pc["changed"][:12]
                        state = "edited"
            else:
                cmp = None
                state = "edited" if aligned else "unrelated"    # a record written before fingerprints existed
            if state == "untouched" and not aligned:
                state = "edited"
            cand = {"state": state, "record": rec, "shift": shift, "same_range": aligned, "compare": cmp,
                    "range": (s + shift, e + shift)}
            if best is None or RANK[state] > RANK[best["state"]]:
                if best is not None and best["record"] is not rec:
                    others.append(best["record"])
                best = cand
            elif best["record"] is not rec:
                others.append(rec)
    out = best or {"state": "none", "record": None, "shift": 0.0, "same_range": False, "compare": None, "range": None}
    out["others"] = [r for r in others if r is not out.get("record")]
    out["records"] = len(records or [])
    out["message"] = describe(out, lo, hi)
    return out


def describe(m, lo, hi):
    """One line naming the case and what is applied."""
    rec = m.get("record")
    cmp = m.get("compare") or {}
    if m["state"] == "none":
        if m.get("records"):
            return ("%d import record(s) on this character, none for frames %g to %g: the clip is exported as a new clip"
                    % (m["records"], lo, hi))
        return "no import record on this character: the clip is exported as a new clip"
    where = "%s, imported on frames %g to %g" % (_name(rec), m["range"][0] - m["shift"], m["range"][1] - m["shift"])
    moved = (" (its keys moved by %g frames)" % m["shift"]) if abs(m["shift"]) > 1e-6 else ""
    rekeyed = cmp.get("rekeyed") or []
    again = (" (%d control(s) keyed again with the same pose, as a bake does)" % len(rekeyed)) if rekeyed else ""
    if cmp.get("by") == "pose":
        again += (" (made on rig %s, the scene has rig %s: compared by the game joints' pose, %d of %d bones the same)"
                  % (cmp["rig_versions"][0], cmp["rig_versions"][1], cmp["same"], cmp["total"])) if cmp.get("rig_versions") else ""
    if m["state"] == "untouched":
        return "import record %s%s: untouched%s, everything it records is applied" % (where, moved, again)
    if m["state"] == "edited":
        unit = "bones" if cmp.get("by") == "pose" else "controls"
        detail = ("%d of %d %s changed" % (len(cmp.get("changed") or []), cmp.get("total", 0), unit)) if cmp else "record without key data"
        if cmp.get("pose_changed"):
            detail += "; the keys are as imported but the game joints moved (%s), so the rig under them changed" % ", ".join(cmp["pose_changed"][:4])
        detail += again if cmp.get("by") == "pose" else ""
        rng = "" if m["same_range"] else "; the exported range differs from the imported one"
        return ("import record %s%s: the same clip, edited (%s%s); its blend hint, track list, skeleton, variants, binding and "
                "annotation offset are applied" % (where, moved, detail, rng))
    return ("import record %s: the keys there are no longer that clip (%d of %d controls changed); the record is ignored and "
            "the clip is exported as a new clip" % (where, len(cmp.get("changed") or []), cmp.get("total", 0)))
