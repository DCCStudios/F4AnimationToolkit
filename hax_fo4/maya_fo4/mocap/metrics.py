"""Compare a retargeted clip on the FO4 rig with its mocap source, in a skeleton-independent way.

    from maya_fo4.mocap import metrics
    m = metrics.measure(info, preset, rig_namespace="", first=0, last=120)
    metrics.verdict(m)            # (passed, [reasons])

Sampling is done in Maya (DG context evaluation of world matrices at whole and half frames, the
scene time does not move); the numbers are pure Python. Rotations of different skeletons are
not comparable, so everything is measured on positions of matching joints:

    bone direction error   angle between a source segment and the matching FO4 segment
                           (upper arm = shoulder to elbow, and so on), per segment over time
    end effectors          hand and foot position relative to the hips, divided by the limb's own
                           length on each skeleton, and the distance between those two vectors
    hips                   height and horizontal travel of the hip centre (the source is already
                           scaled to the rig's leg length by the group)
    foot slide             planted spans are found on the source foot (speed and height), the FO4
                           foot's largest distance from its own span mean is reported in units
    floor                  how far the FO4 foot and toe joints go below their build pose height,
                           next to the same number for the source (its own rest heights)
    joint limits           knee and elbow hinge angle about the joint's build pose bend axis:
                           negative means bent backwards past straight
    flips                  largest world rotation change of any game bone between two half frame
                           samples (a twist wrap or a 180 degree flip shows as a large step)
"""
import math

import maya.api.OpenMaya as om
import maya.cmds as cmds

from . import presets as presetmod

FINGER_DIGIT = {"Thumb": 1, "Index": 2, "Middle": 3, "Ring": 4, "Pinky": 5}

# AS role -> FO4 bone (side letter inserted)
SIDE_BONES = {"Scapula": "Arm_Collarbone", "Shoulder": "Arm_UpperArm", "Elbow": "Arm_ForeArm1",
              "Wrist": "Arm_Hand", "Hip": "Leg_Thigh", "Knee": "Leg_Calf", "Ankle": "Leg_Foot", "Toes": "Leg_Toe1"}
for _f, _d in FINGER_DIGIT.items():
    for _k in (1, 2, 3):
        SIDE_BONES["%sFinger%d" % (_f, _k)] = "Arm_Finger%d%d" % (_d, _k)
MID_BONES = {"Neck_M": "Neck", "Head_M": "HEAD", "Chest_M": "Chest"}

SEGMENTS = [("neck", "Neck_M", "Head_M")]
for _s in ("L", "R"):
    SEGMENTS += [("clavicle_" + _s, "Scapula_" + _s, "Shoulder_" + _s),
                 ("upperarm_" + _s, "Shoulder_" + _s, "Elbow_" + _s),
                 ("forearm_" + _s, "Elbow_" + _s, "Wrist_" + _s),
                 ("hand_" + _s, "Wrist_" + _s, "MiddleFinger1_" + _s),
                 ("thigh_" + _s, "Hip_" + _s, "Knee_" + _s),
                 ("calf_" + _s, "Knee_" + _s, "Ankle_" + _s),
                 ("foot_" + _s, "Ankle_" + _s, "Toes_" + _s)]
FINGER_SEGMENTS = []
for _s in ("L", "R"):
    for _f in FINGER_DIGIT:
        FINGER_SEGMENTS += [("%s1_%s" % (_f.lower(), _s), "%sFinger1_%s" % (_f, _s), "%sFinger2_%s" % (_f, _s)),
                            ("%s2_%s" % (_f.lower(), _s), "%sFinger2_%s" % (_f, _s), "%sFinger3_%s" % (_f, _s))]

THRESHOLDS = {
    "limb_dir_mean_deg": 12.0,      # mean over time of each body segment's direction error
    "limb_dir_max_deg": 30.0,       # largest single-sample error of any body segment
    "effector_mean": 0.15,          # end effector error, in limb lengths, mean over effectors and time
    "effector_max": 0.35,
    "foot_slide": 2.0,              # units (1 unit = 1.43 cm), largest drift over a planted span ...
    "foot_slide_added": 0.5,        # ... and more than this above the source's own drift
    "floor_excess": 1.5,            # units below the build pose height, beyond what the source does
    "hyperextension_excess_deg": 10.0,  # knee or elbow past straight, beyond what the source does
    "flip_step_deg": 60.0,          # largest game bone rotation step between half frames
    "finger_dir_mean_deg": 20.0,    # only reported, not part of the pass
    "hip_height_mean": 3.0,         # units, mean |hip height difference|
}


def _ns(n):
    return (n.rstrip(":") + ":") if n else ""


class Sampler(object):
    def __init__(self, nodes):
        self.plugs = []
        for n in nodes:
            sel = om.MSelectionList()
            sel.add(n)
            fn = om.MFnDependencyNode(sel.getDependNode(0))
            self.plugs.append(fn.findPlug("worldMatrix", False).elementByLogicalIndex(0))

    def at(self, t):
        ctx = om.MDGContext(om.MTime(t, om.MTime.uiUnit()))
        return [om.MFnMatrixData(p.asMObject(ctx)).matrix() for p in self.plugs]


def _pos(m):
    return om.MVector(m[12], m[13], m[14])


def _quat(m):
    return om.MTransformationMatrix(m).rotation(asQuaternion=True)


def game_joints(rig_namespace="", export_only=False):
    """{FO4 bone name lower case: maya joint} under the rig's fo4_game_space. export_only keeps the
    joints fo4RigInfo.exportJoints lists (the bones an export writes)."""
    ns = _ns(rig_namespace)
    out = {}
    from .. import scene as scenemod
    for j in scenemod.skeleton_joints(cmds.listRelatives(ns + "fo4_game_space", allDescendents=True, type="joint", fullPath=True) or []):
        out[j.split("|")[-1].split(":")[-1].lower()] = j
    if export_only and cmds.objExists(ns + "fo4RigInfo.exportJoints"):
        attr = ns + "fo4RigInfo.exportJoints"
        keep = set(cmds.getAttr("%s[%d]" % (attr, i)).split(":")[-1].lower() for i in range(cmds.getAttr(attr, size=True)))
        out = {k: v for k, v in out.items() if k in keep}
    return out


def correspondence(info, preset, rig_namespace=""):
    """{AS role: (source joint, FO4 joint)} for every role both sides have."""
    gj = game_joints(rig_namespace)
    ns = info["namespace"]
    out = {}
    roles = list(MID_BONES.items())
    for base, bone in SIDE_BONES.items():
        for s in ("L", "R"):
            roles.append(("%s_%s" % (base, s), s + bone))
    for role, bone in roles:
        src = presetmod.source_name(preset, role, ns)
        if not src:
            continue
        hit = info["short"].get(src.split(":")[-1])
        tgt = gj.get(bone.lower())
        if hit and tgt:
            out[role] = (hit, tgt)
    return out


def _times(first, last, step):
    out = []
    t = first
    while t <= last + 1e-6:
        out.append(round(t, 4))
        t += step
    return out


def sample(info, preset, rig_namespace, first, last, step=0.5, all_game=True):
    corr = correspondence(info, preset, rig_namespace)
    roles = sorted(corr)
    gj = game_joints(rig_namespace, export_only=True)
    game_names = sorted(gj) if all_game else []
    src_nodes = [corr[r][0] for r in roles]
    tgt_nodes = [corr[r][1] for r in roles]
    game_nodes = [gj[n] for n in game_names]
    s = Sampler(src_nodes + tgt_nodes + game_nodes)
    times = _times(first, last, step)
    n1, n2 = len(src_nodes), len(src_nodes) + len(tgt_nodes)
    data = {"times": times, "roles": roles, "src": [], "tgt": [], "game_names": game_names, "game": []}
    for t in times:
        m = s.at(t)
        data["src"].append([_pos(x) for x in m[:n1]])
        data["tgt"].append([_pos(x) for x in m[n1:n2]])
        data.setdefault("src_q", []).append([_quat(x) for x in m[:n1]])
        data.setdefault("tgt_q", []).append([_quat(x) for x in m[n1:n2]])
        data["game"].append([_quat(x) for x in m[n2:]])
    # build pose (frame -1) of the rig and the reference pose of the source, for rest heights and hinge axes
    m = s.at(-1.0)
    data["src_ref"] = [_pos(x) for x in m[:n1]]
    data["tgt_ref"] = [_pos(x) for x in m[n1:n2]]
    data["src_ref_q"] = [_quat(x) for x in m[:n1]]
    data["tgt_ref_q"] = [_quat(x) for x in m[n1:n2]]
    from .fbxsource import scene_fps
    data["fps"] = scene_fps()
    return data


def _angle(a, b):
    if a.length() < 1e-9 or b.length() < 1e-9:
        return 0.0
    return math.degrees(a.angle(b))


def _qangle(a, b):
    d = abs(a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w)
    return math.degrees(2.0 * math.acos(min(1.0, d)))


def _spans(path, times, fps, speed, height, min_len):
    n = len(path)
    if n < 3:
        return []
    ymin = min(p.y for p in path)
    flags = []
    for i in range(n):
        a, b = path[max(0, i - 1)], path[min(n - 1, i + 1)]
        dt = times[min(n - 1, i + 1)] - times[max(0, i - 1)]
        v = (b - a).length() / (dt / fps) if dt > 0 else 0.0
        flags.append(v < speed and path[i].y - ymin < height)
    spans, i = [], 0
    while i < n:
        if flags[i]:
            j = i
            while j + 1 < n and flags[j + 1]:
                j += 1
            if times[j] - times[i] >= min_len:
                spans.append((i, j))
            i = j + 1
        else:
            i += 1
    return spans


def _drift(path, spans):
    worst = 0.0
    for a, b in spans:
        n = b - a + 1
        mean = om.MVector(sum((path[i] for i in range(a, b + 1)), om.MVector()) / n)
        for i in range(a, b + 1):
            worst = max(worst, (path[i] - mean).length())
    return worst


def compute(data):
    roles = data["roles"]
    idx = {r: i for i, r in enumerate(roles)}
    src, tgt = data["src"], data["tgt"]
    nt = len(data["times"])
    out = {"samples": nt, "segments": {}, "fingers": {}}

    def hips(frame, side_src):
        p = side_src[frame]
        if "Hip_L" in idx and "Hip_R" in idx:
            return (p[idx["Hip_L"]] + p[idx["Hip_R"]]) * 0.5
        return None

    def segstats(segs, store):
        for name, a, b in segs:
            if a not in idx or b not in idx:
                continue
            errs = [_angle(src[f][idx[b]] - src[f][idx[a]], tgt[f][idx[b]] - tgt[f][idx[a]]) for f in range(nt)]
            store[name] = {"mean": sum(errs) / nt, "max": max(errs), "at": data["times"][errs.index(max(errs))]}
    segs = list(SEGMENTS)
    # torso: hip centre to neck
    segstats(segs, out["segments"])
    if "Neck_M" in idx and "Hip_L" in idx:
        errs = [_angle(src[f][idx["Neck_M"]] - hips(f, src), tgt[f][idx["Neck_M"]] - hips(f, tgt)) for f in range(nt)]
        out["segments"]["torso"] = {"mean": sum(errs) / nt, "max": max(errs), "at": data["times"][errs.index(max(errs))]}
    segstats(FINGER_SEGMENTS, out["fingers"])
    # end effectors
    eff = {}
    for name, end, chain in (("hand_L", "Wrist_L", ("Shoulder_L", "Elbow_L", "Wrist_L")),
                             ("hand_R", "Wrist_R", ("Shoulder_R", "Elbow_R", "Wrist_R")),
                             ("foot_L", "Ankle_L", ("Hip_L", "Knee_L", "Ankle_L")),
                             ("foot_R", "Ankle_R", ("Hip_R", "Knee_R", "Ankle_R"))):
        if not all(c in idx for c in chain) or "Hip_L" not in idx:
            continue
        ls = sum((data["src_ref"][idx[b]] - data["src_ref"][idx[a]]).length() for a, b in zip(chain[:-1], chain[1:]))
        lt = sum((data["tgt_ref"][idx[b]] - data["tgt_ref"][idx[a]]).length() for a, b in zip(chain[:-1], chain[1:]))
        errs, errs_root = [], []
        for f in range(nt):
            vs = (src[f][idx[end]] - hips(f, src)) / ls
            vt = (tgt[f][idx[end]] - hips(f, tgt)) / lt
            errs.append((vs - vt).length())
            # relative to the limb's own root joint (shoulder, hip): free of body width differences
            rs = (src[f][idx[end]] - src[f][idx[chain[0]]]) / ls
            rt = (tgt[f][idx[end]] - tgt[f][idx[chain[0]]]) / lt
            errs_root.append((rs - rt).length())
        eff[name] = {"mean": sum(errs) / nt, "max": max(errs), "src_len": ls, "tgt_len": lt,
                     "root_mean": sum(errs_root) / nt, "root_max": max(errs_root)}
    out["effectors"] = eff
    # hips
    if "Hip_L" in idx:
        hs = [hips(f, src) for f in range(nt)]
        ht = [hips(f, tgt) for f in range(nt)]
        # heights relative to each skeleton's own reference pose (standing), so a different ankle
        # height at rest does not count as hips too high or too low
        hs0 = (data["src_ref"][idx["Hip_L"]] + data["src_ref"][idx["Hip_R"]]) * 0.5
        ht0 = (data["tgt_ref"][idx["Hip_L"]] + data["tgt_ref"][idx["Hip_R"]]) * 0.5
        dh = [abs((a.y - hs0.y) - (b.y - ht0.y)) for a, b in zip(hs, ht)]
        out["hips"] = {"height_diff_mean": sum(dh) / nt, "height_diff_max": max(dh),
                       "src_height_range": [min(h.y for h in hs), max(h.y for h in hs)],
                       "tgt_height_range": [min(h.y for h in ht), max(h.y for h in ht)],
                       "src_travel": math.hypot(hs[-1].x - hs[0].x, hs[-1].z - hs[0].z),
                       "tgt_travel": math.hypot(ht[-1].x - ht[0].x, ht[-1].z - ht[0].z)}
    # feet: planted spans on the source, drift of the FO4 foot; floor
    fps = data.get("fps") or 30.0
    feet = {}
    for s in ("L", "R"):
        a = "Ankle_" + s
        if a not in idx:
            continue
        sp = [src[f][idx[a]] for f in range(nt)]
        tp = [tgt[f][idx[a]] for f in range(nt)]
        spans = _spans(sp, data["times"], fps, 15.0, 3.0, 3.0)
        rec = {"planted_spans": [(data["times"][i], data["times"][j]) for i, j in spans],
               "src_slide": _drift(sp, spans), "tgt_slide": _drift(tp, spans)}
        pen_t, pen_s = 0.0, 0.0
        for role in (a, "Toes_" + s):
            if role not in idx:
                continue
            rt = data["tgt_ref"][idx[role]].y
            rs = data["src_ref"][idx[role]].y
            pen_t = max(pen_t, max(rt - tgt[f][idx[role]].y for f in range(nt)))
            pen_s = max(pen_s, max(rs - src[f][idx[role]].y for f in range(nt)))
        rec["tgt_below_rest"] = max(0.0, pen_t)
        rec["src_below_rest"] = max(0.0, pen_s)
        feet[s] = rec
    out["feet"] = feet
    # joint limits: hinge angle about the bend axis, carried by the upper bone's own rotation
    # (twist included). Knees: the body's left axis at the reference pose. Elbows: the bend
    # plane of the reference pose (the rig's build pose, which has a bent elbow).
    limits = {}
    for name, a, b, c in (("knee_L", "Hip_L", "Knee_L", "Ankle_L"), ("knee_R", "Hip_R", "Knee_R", "Ankle_R"),
                          ("elbow_L", "Shoulder_L", "Elbow_L", "Wrist_L"), ("elbow_R", "Shoulder_R", "Elbow_R", "Wrist_R")):
        if not all(r in idx for r in (a, b, c, "Hip_L", "Hip_R")):
            continue
        res = {}
        for P, pts, qs, ref, refq in (("s", src, data["src_q"], data["src_ref"], data["src_ref_q"]),
                                      ("t", tgt, data["tgt_q"], data["tgt_ref"], data["tgt_ref_q"])):
            u0, v0 = ref[idx[b]] - ref[idx[a]], ref[idx[c]] - ref[idx[b]]
            if name.startswith("knee"):
                ax0 = (ref[idx["Hip_L"]] - ref[idx["Hip_R"]]).normal()
            else:
                ax0 = u0 ^ v0
                if ax0.length() < 1e-6 * max(1.0, u0.length() * v0.length()):
                    ax0 = om.MVector(0, -1, 0) ^ u0
                ax0 = ax0.normal()
            q0inv = refq[idx[a]].inverse()
            vals = []
            for f in range(nt):
                u, v = pts[f][idx[b]] - pts[f][idx[a]], pts[f][idx[c]] - pts[f][idx[b]]
                ax = ax0.rotateBy(q0inv * qs[f][idx[a]])
                cr = u ^ v
                ang = _angle(u, v)
                vals.append(ang if (cr * ax) >= 0 else -ang)
            res[P] = vals
        limits[name] = {"src_min": min(res["s"]), "tgt_min": min(res["t"]),
                        "tgt_backwards_samples": sum(1 for x in res["t"] if x < -10.0),
                        "src_backwards_samples": sum(1 for x in res["s"] if x < -10.0)}
    out["limits"] = limits
    # flips: largest half-frame rotation step of any game bone
    worst, who, when = 0.0, "", 0.0
    g = data["game"]
    for f in range(1, nt):
        for i, name in enumerate(data["game_names"]):
            d = _qangle(g[f][i], g[f - 1][i])
            if d > worst:
                worst, who, when = d, name, data["times"][f]
    out["flips"] = {"max_step_deg": worst, "bone": who, "at": when}
    return out


def measure(info, preset, rig_namespace, first, last, step=0.5):
    data = sample(info, preset, rig_namespace, first, last, step)
    m = compute(data)
    m["range"] = [first, last]
    m["step"] = step
    return m


def verdict(m, th=None):
    th = dict(THRESHOLDS, **(th or {}))
    reasons = []
    body = {k: v for k, v in m["segments"].items()}
    if body:
        worst_mean = max(body.items(), key=lambda kv: kv[1]["mean"])
        worst_max = max(body.items(), key=lambda kv: kv[1]["max"])
        if worst_mean[1]["mean"] > th["limb_dir_mean_deg"]:
            reasons.append("bone direction %s mean %.1f deg > %g" % (worst_mean[0], worst_mean[1]["mean"], th["limb_dir_mean_deg"]))
        if worst_max[1]["max"] > th["limb_dir_max_deg"]:
            reasons.append("bone direction %s max %.1f deg at %g > %g" % (worst_max[0], worst_max[1]["max"], worst_max[1]["at"],
                                                                          th["limb_dir_max_deg"]))
    eff = m.get("effectors") or {}
    if eff:
        # judged relative to each limb's own root joint (hands from the shoulder, feet from the hip),
        # so a wider torso (power armor) does not count as a hand placement error
        mean = sum(v["root_mean"] for v in eff.values()) / len(eff)
        mx = max(eff.items(), key=lambda kv: kv[1]["root_max"])
        if mean > th["effector_mean"]:
            reasons.append("end effector mean %.3f limb lengths > %g" % (mean, th["effector_mean"]))
        if mx[1]["root_max"] > th["effector_max"]:
            reasons.append("end effector %s max %.3f limb lengths > %g" % (mx[0], mx[1]["root_max"], th["effector_max"]))
    for s, f in (m.get("feet") or {}).items():
        # the source's own slide is mocap quality, not retarget error: fail only on slide the transfer adds
        if f["tgt_slide"] > th["foot_slide"] and f["tgt_slide"] > f["src_slide"] + th["foot_slide_added"]:
            reasons.append("foot %s slides %.2f units over planted spans > %g (source %.2f)" % (s, f["tgt_slide"], th["foot_slide"], f["src_slide"]))
        if f["tgt_below_rest"] - f["src_below_rest"] > th["floor_excess"]:
            reasons.append("foot %s %.2f units below its rest height (source %.2f)" % (s, f["tgt_below_rest"], f["src_below_rest"]))
    for n, l in (m.get("limits") or {}).items():
        if l["tgt_min"] < -th["hyperextension_excess_deg"] and l["tgt_min"] < l["src_min"] - th["hyperextension_excess_deg"]:
            reasons.append("%s bends backwards to %.1f deg (source %.1f)" % (n, l["tgt_min"], l["src_min"]))
    fl = m.get("flips") or {}
    if fl.get("max_step_deg", 0) > th["flip_step_deg"]:
        reasons.append("flip: %s turns %.1f deg in half a frame at %g" % (fl["bone"], fl["max_step_deg"], fl["at"]))
    h = m.get("hips") or {}
    if h and h["height_diff_mean"] > th["hip_height_mean"]:
        reasons.append("hip height differs by %.2f units on average" % h["height_diff_mean"])
    return (not reasons), reasons


def summary(m):
    """A few headline numbers for tables."""
    seg = m.get("segments") or {}
    eff = m.get("effectors") or {}
    feet = m.get("feet") or {}
    fing = m.get("fingers") or {}
    return {
        "dir_mean_worst": max([v["mean"] for v in seg.values()] or [0]),
        "dir_mean_avg": sum(v["mean"] for v in seg.values()) / max(1, len(seg)),
        "dir_max": max([v["max"] for v in seg.values()] or [0]),
        "dir_worst_segment": max(seg.items(), key=lambda kv: kv[1]["mean"])[0] if seg else "",
        "eff_mean": sum(v["root_mean"] for v in eff.values()) / max(1, len(eff)),
        "eff_max": max([v["root_max"] for v in eff.values()] or [0]),
        "eff_hips_mean": sum(v["mean"] for v in eff.values()) / max(1, len(eff)),
        "eff_hips_max": max([v["max"] for v in eff.values()] or [0]),
        "slide_max": max([v["tgt_slide"] for v in feet.values()] or [0]),
        "src_slide_max": max([v["src_slide"] for v in feet.values()] or [0]),
        "below_rest_max": max([v["tgt_below_rest"] for v in feet.values()] or [0]),
        "src_below_rest_max": max([v["src_below_rest"] for v in feet.values()] or [0]),
        "flip_max": (m.get("flips") or {}).get("max_step_deg", 0),
        "flip_bone": (m.get("flips") or {}).get("bone", ""),
        "finger_mean": sum(v["mean"] for v in fing.values()) / max(1, len(fing)) if fing else None,
        "knee_elbow_min": min([v["tgt_min"] for v in (m.get("limits") or {}).values()] or [0]),
        "hip_height_diff": (m.get("hips") or {}).get("height_diff_mean"),
        "hip_travel": [(m.get("hips") or {}).get("src_travel"), (m.get("hips") or {}).get("tgt_travel")],
    }
