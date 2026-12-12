"""The neutral clip structure shared by sampling, the HKX backends and the importer.

A neutral clip is a plain dict, so it survives a module reload and can be dumped as JSON:

    {
      "fps": 30.0,                      sample rate of "frames"
      "skeleton": "3rd" | "1st" | "pa3rd" | "pa1st" | None, which skeleton the tracks address (skeleton_data)
      "skeleton_name": "Root",          hkaAnimationBinding.originalSkeletonName
      "bone_names": [str],              one per track, HKX spelling, track order
      "bone_indices": [int],            track -> bone index in the game skeleton (the binding)
      "frames": [[(T, R, S)]],          frames[f][track], T xyz, R quaternion xyzw, S xyz,
                                        local to the bone's HKX parent, game units
      "annotations": [(seconds, text)], events on track 0, clip relative
      "root_motion": None or {          hkaDefaultAnimatedReferenceFrame
          "up": (x, y, z, 0), "forward": (x, y, z, 0), "duration": seconds,
          "samples": [(x, y, z, yaw_radians)]},
      "blend_hint": 0 | 1 | 2,          0 normal, 1 additive deprecated, 2 additive
      "duration": seconds,              (num frames - 1) / fps unless the source said otherwise
      "source": {...}                   free form notes from whoever produced the clip
    }

Pure Python, no Maya.
"""
from . import qsmath as qm

BLEND_NORMAL = 0
BLEND_ADDITIVE_DEPRECATED = 1
BLEND_ADDITIVE = 2


def new_clip(fps, bone_names, bone_indices, frames, skeleton=None):
    n = len(frames)
    return {
        "fps": float(fps),
        "skeleton": skeleton,
        "skeleton_name": "Root",
        "bone_names": list(bone_names),
        "bone_indices": list(bone_indices),
        "frames": frames,
        "annotations": [],
        "root_motion": None,
        "blend_hint": BLEND_NORMAL,
        "duration": (n - 1) / float(fps) if n > 1 else 0.0,
        "source": {},
    }


def copy_clip(clip):
    out = dict(clip)
    out["bone_names"] = list(clip["bone_names"])
    out["bone_indices"] = list(clip["bone_indices"])
    out["frames"] = [list(row) for row in clip["frames"]]
    out["annotations"] = list(clip.get("annotations") or [])
    rm = clip.get("root_motion")
    if rm:
        rm = dict(rm)
        rm["samples"] = list(rm["samples"])
    out["root_motion"] = rm
    out["source"] = dict(clip.get("source") or {})
    return out


def num_frames(clip):
    return len(clip["frames"])


def validate(clip):
    """Return a list of problems. An empty list means the clip is well formed."""
    problems = []
    nt = len(clip["bone_names"])
    if len(clip["bone_indices"]) != nt:
        problems.append("bone_indices has %d entries for %d tracks" % (len(clip["bone_indices"]), nt))
    if len(set(clip["bone_indices"])) != len(clip["bone_indices"]):
        problems.append("two tracks address the same bone")
    if len(clip["frames"]) < 2:
        problems.append("a clip needs at least 2 frames, this one has %d" % len(clip["frames"]))
    for f, row in enumerate(clip["frames"]):
        if len(row) != nt:
            problems.append("frame %d has %d tracks, expected %d" % (f, len(row), nt))
            break
        for t, (T, R, S) in enumerate(row):
            vals = tuple(T) + tuple(R) + tuple(S)
            if any(v != v or v in (float("inf"), float("-inf")) for v in vals):
                problems.append("non finite value at frame %d track %d (%s)" % (f, t, clip["bone_names"][t]))
                return problems
            if abs(qm.q_dot(R, R) - 1.0) > 1e-3:
                problems.append("rotation is not unit length at frame %d track %d (%s)" % (f, t, clip["bone_names"][t]))
                return problems
    if clip["fps"] <= 0:
        problems.append("fps must be positive")
    dur = clip.get("duration", 0.0)
    for time, text in clip.get("annotations") or []:
        if time < -1e-6 or time > dur + 1e-4:
            problems.append("annotation %r at %.4f s is outside 0..%.4f" % (text, time, dur))
    return problems


def make_quaternions_continuous(clip):
    """Flip quaternion signs in place so no track jumps hemisphere between frames."""
    frames = clip["frames"]
    if not frames:
        return clip
    for t in range(len(frames[0])):
        prev = None
        for row in frames:
            T, R, S = row[t]
            if prev is not None and qm.q_dot(R, prev) < 0.0:
                R = (-R[0], -R[1], -R[2], -R[3])
                row[t] = (T, R, S)
            prev = R
    return clip


def resample(clip, new_fps):
    """Return a copy sampled at new_fps over the same duration. Linear T and S, slerp R."""
    out = copy_clip(clip)
    src = clip["frames"]
    n = len(src)
    if n < 2 or abs(new_fps - clip["fps"]) < 1e-9:
        return out
    dur = (n - 1) / clip["fps"]
    m = int(round(dur * new_fps)) + 1
    m = max(m, 2)
    frames = []
    for i in range(m):
        x = (i / float(m - 1)) * (n - 1)
        a = min(int(x), n - 2)
        t = x - a
        if t < 1e-9:
            frames.append(list(src[a]))
        elif t > 1.0 - 1e-9:
            frames.append(list(src[a + 1]))
        else:
            frames.append([qm.qs_lerp(p, q, t) for p, q in zip(src[a], src[a + 1])])
    out["frames"] = frames
    out["fps"] = float(new_fps)
    out["duration"] = dur
    return out


def compare(a, b):
    """Largest per bone differences between two clips with the same tracks and frame count.

    Returns {"translation": units, "rotation_deg": degrees, "scale": units,
             "worst_translation_bone": name, "worst_rotation_bone": name, "per_bone": {...}}.
    """
    if a["bone_indices"] != b["bone_indices"]:
        raise ValueError("clips address different bones: %r vs %r" % (a["bone_indices"][:8], b["bone_indices"][:8]))
    if len(a["frames"]) != len(b["frames"]):
        raise ValueError("frame counts differ: %d vs %d" % (len(a["frames"]), len(b["frames"])))
    nt = len(a["bone_names"])
    per = [[0.0, 0.0, 0.0] for _ in range(nt)]
    for ra, rb in zip(a["frames"], b["frames"]):
        for t in range(nt):
            ta, qa, sa = ra[t]
            tb, qb, sb = rb[t]
            e = per[t]
            e[0] = max(e[0], abs(ta[0] - tb[0]), abs(ta[1] - tb[1]), abs(ta[2] - tb[2]))
            e[1] = max(e[1], qm.q_angle_deg(qa, qb))
            e[2] = max(e[2], abs(sa[0] - sb[0]), abs(sa[1] - sb[1]), abs(sa[2] - sb[2]))
    wt = max(range(nt), key=lambda i: per[i][0]) if nt else 0
    wr = max(range(nt), key=lambda i: per[i][1]) if nt else 0
    return {
        "translation": per[wt][0] if nt else 0.0,
        "rotation_deg": per[wr][1] if nt else 0.0,
        "scale": max((p[2] for p in per), default=0.0),
        "worst_translation_bone": a["bone_names"][wt] if nt else "",
        "worst_rotation_bone": a["bone_names"][wr] if nt else "",
        "per_bone": {a["bone_names"][i]: tuple(per[i]) for i in range(nt)},
    }


def compare_motion(a, b):
    """Largest difference between the root motion samples of two clips, or None if both lack them."""
    ra, rb = a.get("root_motion"), b.get("root_motion")
    if not ra and not rb:
        return None
    if bool(ra) != bool(rb):
        return {"present": (bool(ra), bool(rb)), "translation": float("inf"), "yaw": float("inf"), "count": (0, 0)}
    sa, sb = ra["samples"], rb["samples"]
    if len(sa) != len(sb):
        return {"present": (True, True), "translation": float("inf"), "yaw": float("inf"), "count": (len(sa), len(sb))}
    et = max((max(abs(x[i] - y[i]) for i in range(3)) for x, y in zip(sa, sb)), default=0.0)
    ey = max((abs(x[3] - y[3]) for x, y in zip(sa, sb)), default=0.0)
    return {"present": (True, True), "translation": et, "yaw": ey, "count": (len(sa), len(sb))}


def compare_annotations(a, b, time_tolerance=1e-4):
    """True when both clips carry the same events at the same times."""
    xa = sorted((round(t, 6), s) for t, s in a.get("annotations") or [])
    xb = sorted((round(t, 6), s) for t, s in b.get("annotations") or [])
    if len(xa) != len(xb):
        return False
    return all(sa == sb and abs(ta - tb) <= time_tolerance for (ta, sa), (tb, sb) in zip(xa, xb))
