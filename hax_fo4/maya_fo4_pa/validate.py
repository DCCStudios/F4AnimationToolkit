"""Compare retargeted human clips with vanilla power armor clips of the same action. No Maya.

    python -m maya_fo4_pa.validate out_dir [animation folder]       (from hax_fo4)

The clips come from an extracted copy of the game's animations: the folder that holds
meshes\\actors (the user setting animation_folder of maya_fo4.user_paths, or FO4_ANIMATION_DATA,
or the second argument).

For each pair (human clip, PA clip) the human clip is retargeted with the library and with a
naive baseline (local rotations copied as they are, rest translations, COM copied unscaled).
Both results and the vanilla PA clip are resampled at the same normalised phase and compared:

    joint angle    angle between the retargeted and the vanilla PA local rotation per body bone,
                   and the same for the rotation in character space (relative to Root)
    end effectors  feet and hands relative to Root, RMS and max distance in units
    foot slide     largest distance of a foot from its mean position over the planted spans
    travel         Root travel over the clip (stride for walk and run cycles)

Cyclic clips are phase aligned on their FootLeft annotation. Writes retarget_validation.json and
retarget_validation.md.
"""
import json
import math
import os
import sys

import fo4hkx
from fo4hkx import mathutil as mu

from . import retarget as rt
from . import skeletons as S

# name, human clip, PA clip (under meshes\actors\character\animations and ...\powerarmor\animations), cyclic, hand mode
PAIR_FILES = [
    ("walk", r"mt\neutral\walkforward.hkx", r"mt\walkforward.hkx", True, "body"),
    ("run", r"mt\neutral\runforward.hkx", r"mt\runforward.hkx", True, "body"),
    ("rifle idle", "wpnidleready.hkx", r"grips\rifle\wpnidleready.hkx", False, "weapon"),
    ("rifle walk", "wpnwalkforwardready.hkx", r"grips\rifle\wpnwalkforwardready.hkx", True, "weapon"),
    ("hunting rifle reload", r"weapon\huntingrifle\player\wpnreload.hkx", r"weapons\huntingrifle\wpnreload.hkx", False, "weapon"),
]


def pairs(animation_folder=None):
    """[(name, human clip, PA clip, cyclic, hand mode)] with full paths under the animation folder."""
    if not animation_folder:
        from maya_fo4 import user_paths
        animation_folder = user_paths.location("animation_folder")
    actors = os.path.join(animation_folder or "", "meshes", "actors")
    h, pa = os.path.join(actors, "character", "animations"), os.path.join(actors, "powerarmor", "animations")
    return [(n, os.path.join(h, a), os.path.join(pa, b), c, m) for n, a, b, c, m in PAIR_FILES]
BODY = (["Pelvis", "Spine1", "Spine2", "Chest", "Neck", "Head"] +
        ["%s%s" % (s, b) for s in "LR" for b in ("Leg_Thigh", "Leg_Calf", "Leg_Foot", "Arm_Collarbone",
                                                 "Arm_UpperArm", "Arm_ForeArm1", "Arm_Hand")])
EFFECTORS = ("LLeg_Foot", "RLeg_Foot", "LArm_Hand", "RArm_Hand", "Weapon")
N = 60


def _sample(frames, skel, u):
    n = len(frames)
    x = u * (n - 1)
    i = min(int(x), n - 2) if n > 1 else 0
    a = x - i
    if n == 1:
        return list(frames[0])
    row = []
    for (ta, qa), (tb, qb) in zip(frames[i], frames[i + 1]):
        row.append((mu.vlerp(ta, tb, a), mu.qnlerp(qa, qb, a)))
    return row


def _phase_of(ann, duration, name="FootLeft"):
    for t, text in ann:
        if text == name:
            return t / duration if duration else 0.0
    return None


def _character_space(skel, row):
    w = S.fk(skel, row)
    root = w[skel.index("Root")]
    inv = S.tinv(root)
    return [S.tmul(inv, x) for x in w]


def compare(res, pa_path, cyclic):
    pa_clip = fo4hkx.load(pa_path)
    pa = res.skel
    vframes, vann = rt.clip_to_frames(pa_clip, pa)
    rdur = res.source.duration
    vdur = (len(vframes) - 1) / float(pa_clip.animation.fps)
    shift = 0.0
    if cyclic:
        pr, pv = _phase_of(res.annotations, rdur), _phase_of(vann, vdur)
        if pr is not None and pv is not None:
            shift = pr - pv
    loc_err, cs_err, eff = [], [], {e: [] for e in EFFECTORS}
    per_bone = {b: [] for b in BODY}
    for k in range(N):
        u = k / float(N - 1) if not cyclic else k / float(N)
        ur = (u + shift) % 1.0 if cyclic else u
        r = _sample(res.frames, pa, ur)
        v = _sample(vframes, pa, u)
        rc, vc = _character_space(pa, r), _character_space(pa, v)
        for b in BODY:
            i = pa.index(b)
            a = mu.qangle_degrees(r[i][1], v[i][1])
            loc_err.append(a)
            per_bone[b].append(a)
            cs_err.append(mu.qangle_degrees(rc[i][1], vc[i][1]))
        for e in EFFECTORS:
            i = pa.index(e)
            eff[e].append(rt._dist(rc[i][0], vc[i][0]))
    vpaths = rt.foot_paths(pa, vframes)
    vslide = {}
    for s in "LR":
        spans = rt.detect_contacts(vpaths[s], pa_clip.animation.fps, res.options.contact_speed,
                                   res.options.contact_height, res.options.contact_min_frames)
        vslide[s] = rt.foot_slide(vpaths[s], spans)[0]
    root = pa.index("Root")
    vtravel = rt._dist(vframes[0][root][0], vframes[-1][root][0])

    def stats(xs):
        xs = sorted(xs)
        return {"mean": sum(xs) / len(xs), "median": xs[len(xs) // 2], "max": xs[-1],
                "rms": math.sqrt(sum(x * x for x in xs) / len(xs))}
    return {
        "local_angle_deg": stats(loc_err), "character_space_angle_deg": stats(cs_err),
        "per_bone_local_mean_deg": {b: sum(v) / len(v) for b, v in per_bone.items()},
        "effector_distance": {e: stats(v) for e, v in eff.items()},
        "foot_slide": {s: res.report["foot_slide"][s]["target_slide"] for s in "LR"},
        "vanilla_pa_foot_slide": vslide,
        "travel": res.report["travel"]["target"], "vanilla_pa_travel": vtravel,
        "human_travel": res.report["travel"]["source"],
        "duration": rdur, "vanilla_pa_duration": vdur, "phase_shift": shift,
        "speed": res.report["travel"]["target"] / rdur if rdur else 0.0,
        "vanilla_pa_speed": vtravel / vdur if vdur else 0.0,
    }


def run(out_dir, animation_folder=None):
    rows, out = [], {}
    os.makedirs(out_dir, exist_ok=True)
    for name, hp, pp, cyclic, mode in pairs(animation_folder):
        if not (os.path.exists(hp) and os.path.exists(pp)):
            out[name] = {"error": "missing file"}
            continue
        src = rt.load_source(hp)
        full = rt.retarget(src, rt.Options(hand_mode=mode))
        naive = rt.retarget(src, rt.Options(naive=True))
        fkonly = rt.retarget(src, rt.Options(feet="fk", hand_mode="body"))
        out[name] = {"human": hp, "pa": pp, "hand_mode": mode, "report": full.report,
                     "retarget": compare(full, pp, cyclic), "fk_only": compare(fkonly, pp, cyclic),
                     "naive": compare(naive, pp, cyclic)}
    with open(os.path.join(out_dir, "retarget_validation.json"), "w") as f:
        json.dump(out, f, indent=1, default=str)
    lines = ["| Pair | Method | Local angle mean / max (deg) | Character space angle mean (deg) | Feet RMS (units) | "
             "Hands RMS (units) | Weapon RMS (units) | Foot slide L / R (units) | Travel (units) | Vanilla PA travel |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for name, d in out.items():
        if "error" in d:
            continue
        for key in ("retarget", "fk_only", "naive"):
            c = d[key]
            e = c["effector_distance"]
            lines.append("| %s | %s | %.1f / %.1f | %.1f | %.2f | %.2f | %.2f | %.3f / %.3f | %.1f | %.1f |" % (
                name, key, c["local_angle_deg"]["mean"], c["local_angle_deg"]["max"],
                c["character_space_angle_deg"]["mean"],
                (e["LLeg_Foot"]["rms"] + e["RLeg_Foot"]["rms"]) / 2, (e["LArm_Hand"]["rms"] + e["RArm_Hand"]["rms"]) / 2,
                e["Weapon"]["rms"], c["foot_slide"]["L"], c["foot_slide"]["R"], c["travel"], c["vanilla_pa_travel"]))
    with open(os.path.join(out_dir, "retarget_validation.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
