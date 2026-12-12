"""Retarget human Fallout 4 animation onto the power armor skeleton.

Scriptable API (no Maya needed for the core). The folder that holds maya_fo4_pa and fo4hkx (the
installed hax_exporter_data\\fo4, or hax_fo4 of the project) must be importable; inside Maya the
toolkit's pa_retarget tool puts it on the path. The skeletons come from the package's data folder,
so no game file is needed:

    from maya_fo4_pa import retarget as rt
    res = rt.retarget_file(r"<animations>\\character\\animations\\mt\\neutral\\walkforward.hkx",
                           rt.Options(hand_mode="body"))
    rt.export_hkx(res, r"<output folder>\\walk_pa.hkx")    # PA skeleton, vanilla third person preset
    print(res.report)

In Maya (functions import maya inside):

    src = rt.source_from_human_rig(namespace="", start=0, end=40)  # baked human rig scene
    res = rt.retarget(src, rt.Options())
    rt.apply_to_pa_rig(res, namespace="PA:", mode="mixed")         # FK, IK or mixed bake
    rt.apply_to_pa_skeleton(res, namespace="")                     # keys the game joints

What the retarget does, per frame:

    1. Source: local tracks of the human clip with the reference frame (root motion) put back
       into the Root track, so every world transform includes the travel.
    2. Bone mapping by role (ROLE_MAP). Rotations are rest-relative, never copied:
       "world" bones take the source bone's world rotation change from its rest,
       d = q_src_world * conj(q_src_rest_world), and apply it to the PA bone's rest world
       rotation (q_pa_world = d * q_pa_rest_world), then convert to a local rotation under the
       PA parent. That compensates for the different rest orientations of the two skeletons
       (PA thighs sit 72 degrees differently in their local frames, PA hands are children of
       ForeArm1, and so on). "local" bones (fingers, toes) apply the change in the bone's own
       frame: q_pa_local = q_pa_rest_local * conj(q_src_rest_local) * q_src_local, which keeps
       finger curl about the finger's own axis.
    3. Translation: Root (with root motion) and COM move by the source's change from rest times
       the leg length ratio (PA 86.84 / human 63.54 = 1.367 by default), so stride, crouch depth
       and travel match leg length. Camera and CamTarget move by the same ratio. Every other
       bone keeps its PA rest translation (vanilla PA clips never translate them).
    4. Feet: the source feet, expressed relative to the source Root, move from their rest by the
       leg ratio and are put on the PA feet's rest positions, then carried by the scaled Root.
       Planted spans are detected on the source (foot speed and height), and in each span the
       target foot is locked to one position, with smooth blends in and out. A two bone solve
       with the PA leg lengths reaches the target; the knee stays in the plane of the rotated
       leg, the foot keeps its transferred orientation.
    5. Hands, by mode:
          "body"         arms follow the transferred rotations (hands follow body proportions)
          "weapon"       the weapon is placed relative to the shoulders scaled by the arm ratio,
                         keeps its world aim, and both hands are solved onto it: the right hand by
                         the clip's own Weapon local, the left hand at its offset in weapon space
          "left_follows" right arm as "body", the left hand keeps its offset to the right hand
       arm_margin_deg pushes both upper arms outward about the chest's forward axis before the
       solve, for the wider PA torso.
    6. Upper arm twist bones are redistributed with the PA weights measured from vanilla PA
       clips, or copied ("twist_mode"). The PA forearm twist bones stay at rest, as in vanilla.
    7. Weapon, weapon part, IK target and hand anim object bones keep the clip's absolute local
       tracks (they are weapon space data). Armor helper bones stay at rest. Annotations are
       copied. First person clips map one to one: the PA first person skeleton is the human
       first person skeleton.
"""
import math
import os

import fo4hkx
from fo4hkx import mathutil as mu
from fo4hkx import ops

from . import skeletons as S
from .skeletons import tmul, tinv

# --------------------------------------------------------------------------- role table

FINGERS = [(d, k) for d in range(1, 6) for k in (1, 2, 3)]
# (role, human bone, PA bone, method). Methods: world, local, copy.
ROLE_MAP = [
    ("root", "Root", "Root", "root"),
    ("com", "COM", "COM", "com"),
    ("pelvis", "Pelvis", "Pelvis", "world"),
    ("spine1", "Spine1", "Spine1", "world"),
    ("spine2", "Spine2", "Spine2", "world"),
    ("chest", "Chest", "Chest", "world"),
    ("neck", "Neck", "Neck", "world"),
    ("head", "Head", "Head", "world"),
]
for _s in "LR":
    ROLE_MAP += [
        ("%s.thigh" % _s, _s + "Leg_Thigh", _s + "Leg_Thigh", "world"),
        ("%s.calf" % _s, _s + "Leg_Calf", _s + "Leg_Calf", "world"),
        ("%s.foot" % _s, _s + "Leg_Foot", _s + "Leg_Foot", "world"),
        ("%s.toe" % _s, _s + "Leg_Toe1", _s + "Leg_Toe1", "local"),
        ("%s.clavicle" % _s, _s + "Arm_Collarbone", _s + "Arm_Collarbone", "world"),
        ("%s.upperarm" % _s, _s + "Arm_UpperArm", _s + "Arm_UpperArm", "world"),
        ("%s.forearm" % _s, _s + "Arm_ForeArm1", _s + "Arm_ForeArm1", "world"),
        ("%s.hand" % _s, _s + "Arm_Hand", _s + "Arm_Hand", "world"),
        ("%s.uppertwist1" % _s, _s + "Arm_UpperTwist1", _s + "Arm_UpperTwist1", "twist"),
        ("%s.uppertwist2" % _s, _s + "Arm_UpperTwist2", _s + "Arm_UpperTwist2", "twist"),
    ]
    for _d, _k in FINGERS:
        ROLE_MAP.append(("%s.finger%d%d" % (_s, _d, _k), "%sArm_Finger%d%d" % (_s, _d, _k),
                         "%sArm_Finger%d%d" % (_s, _d, _k), "local"))
for _b in ("Weapon", "WeaponLeft", "WeaponBolt", "WeaponExtra1", "WeaponExtra2", "WeaponExtra3", "WeaponMagazine",
           "WeaponMagazineChild1", "WeaponMagazineChild2", "WeaponMagazineChild3", "WeaponMagazineChild4",
           "WeaponMagazineChild5", "WeaponOptics1", "WeaponOptics2", "WeaponTrigger", "WeaponIKTargetL",
           "WeaponIKTargetR", "WeaponIKTargetLMirror", "WeaponIKTargetRMirror",
           "AnimObjectL1", "AnimObjectL2", "AnimObjectL3", "AnimObjectR1", "AnimObjectR2", "AnimObjectR3",
           "AnimObjectA", "AnimObjectB", "Camera Control"):
    ROLE_MAP.append((_b.lower(), _b, _b, "copy"))
for _b in ("Camera", "CamTarget"):
    ROLE_MAP.append((_b.lower(), _b, _b, "scaled_translate"))
# PA bones with no human source: kept at their PA rest local transform.
PA_REST_ONLY = ("LArm_ForeArm2", "LArm_ForeArm3", "RArm_ForeArm2", "RArm_ForeArm3", "PipboyBone",
                "Back_Armor", "Tank_Armor", "Pauldron_Armor", "R_Pauldron", "L_Pauldron", "LArm_UpperArm_Armor",
                "RArm_UpperArm_Armor", "RArm_ForeArm_Armor", "LArm_ForeArm_Armor", "LLeg_Calf_Armor1",
                "LLeg_Calf_Armor2", "LLeg_Thigh_Armor", "RLeg_Calf_Armor1", "RLeg_Calf_Armor2", "RLeg_Thigh_Armor",
                "Helmet_Armor", "Pelvis_Armor")
HUMAN_DROPPED = ("L_RibHelper", "R_RibHelper", "LArm_ForeArm2", "LArm_ForeArm3", "RArm_ForeArm2", "RArm_ForeArm3",
                 "PipboyBone")

# Limb bones and the child that defines the bone direction, for rest_alignment "direction".
ALIGN_CHILD = {}
for _s in "LR":
    ALIGN_CHILD.update({_s + "Leg_Thigh": _s + "Leg_Calf", _s + "Leg_Calf": _s + "Leg_Foot",
                        _s + "Arm_Collarbone": _s + "Arm_UpperArm", _s + "Arm_UpperArm": _s + "Arm_ForeArm1",
                        _s + "Arm_ForeArm1": _s + "Arm_Hand"})

# Upper arm twist weights measured on 1585 vanilla PA third person clips (work/pa/pa_vanilla_stats.json):
# the share of the upper arm twist the twist bone keeps.
PA_TWIST_WEIGHTS = {"L": (0.229, 0.597), "R": (0.959, 0.962)}


class Options(object):
    """Retarget options. Every field has a default; pass keywords to change them."""

    def __init__(self, **kw):
        self.hand_mode = "body"             # body, weapon, left_follows
        self.leg_ratio = None               # None: PA leg length / human leg length (1.367)
        self.arm_ratio = None               # None: PA arm length / human arm length (1.277)
        self.feet = "ik"                    # ik (solve with contact lock) or fk (rotations only)
        self.lock_contacts = True
        self.contact_speed = 12.0           # source foot speed below this (units per second) ...
        self.contact_height = 3.0           # ... and height within this of its lowest value: planted
        self.contact_min_frames = 3
        self.contact_blend_frames = 3
        self.pelvis_drop = True             # lower COM where a foot target is out of the PA leg's reach
        self.arm_margin_deg = 0.0           # push upper arms outward (self-collision margin)
        self.twist_mode = "pa_weights"      # pa_weights or copy
        self.rest_alignment = "direction"   # direction: limbs point where the source limbs point; delta: pure rest delta
        self.finger_method = "local"        # local or world
        self.elbow_hinge = False            # elbows as hinges too: exact IK arm bakes, forearm twist goes to the wrist
        self.naive = False                  # baseline for validation: copy local rotations as they are
        for k, v in kw.items():
            if not hasattr(self, k):
                raise TypeError("unknown option %r" % k)
            setattr(self, k, v)

    def as_dict(self):
        return dict(self.__dict__)


class Source(object):
    """A source animation on the human skeleton: frames[f][bone] = (t, q) locals in skeleton
    order with root motion already inside the Root track, fps, annotations [(time, text)]."""

    def __init__(self, frames, fps, annotations, skel, name="", float_frames=None):
        self.frames = frames
        self.fps = fps
        self.annotations = annotations
        self.skel = skel
        self.name = name

    @property
    def duration(self):
        return (len(self.frames) - 1) / float(self.fps) if len(self.frames) > 1 else 0.0


class Result(object):
    def __init__(self):
        self.frames = []            # frames[f][bone] = (t, q) on the PA skeleton, root motion in Root
        self.fps = 30.0
        self.annotations = []
        self.skel = None
        self.source = None
        self.options = None
        self.report = {}
        self.contacts = {}          # side -> list of (start, end) frame spans
        self.foot_targets = {}      # side -> per frame world position the solve aimed at


# --------------------------------------------------------------------------- loading

def clip_to_frames(clip, skel):
    """Decode a Clip into full-skeleton locals with the root motion restored into track 0.
    Bones the clip does not animate keep their reference pose."""
    an = clip.animation
    if an.blend_hint != 0:
        raise ValueError("additive clips are not retargeted (blend hint %d)" % an.blend_hint)
    full = ops.restore_motion(an)
    t2b = list(an.track_to_bone) if an.track_to_bone else list(range(len(an.frames[0])))
    frames = []
    for row in full.frames:
        loc = list(skel.rest_local)
        for tr, b in enumerate(t2b):
            if 0 <= b < len(skel):
                t, q, _s = row[tr]
                loc[b] = (tuple(t), mu.qnormalize(tuple(q)))
        frames.append(loc)
    ann = []
    for track in an.annotations or []:
        for a in track:
            ann.append((a.time, a.text))
    ann.sort()
    return frames, ann


def load_source(path, first_person=None):
    clip = fo4hkx.load(path)
    n = len(clip.animation.frames[0]) if clip.animation.frames else 0
    t2b = clip.animation.track_to_bone
    if first_person is None:
        p = path.lower().replace("/", "\\")
        first_person = "\\_1stperson\\" in p
    skel = S.load("human", first_person)
    frames, ann = clip_to_frames(clip, skel)
    return Source(frames, clip.animation.fps, ann, skel, name=os.path.basename(path))


# --------------------------------------------------------------------------- math helpers

def _q_from_to(a, b):
    """Shortest rotation taking unit-ish vector a onto b."""
    a = _unit(a)
    b = _unit(b)
    c = mu.vcross(a, b)
    d = mu.vdot(a, b)
    if d < -0.999999:
        axis = mu.vcross(a, (1.0, 0.0, 0.0))
        if mu.vdot(axis, axis) < 1e-8:
            axis = mu.vcross(a, (0.0, 1.0, 0.0))
        return mu.qfrom_axis_angle(_unit(axis), math.pi)
    return mu.qnormalize((c[0], c[1], c[2], 1.0 + d))


def _unit(v):
    n = math.sqrt(mu.vdot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-12 else (0.0, 0.0, 0.0)


def _dist(a, b):
    d = mu.vsub(a, b)
    return math.sqrt(mu.vdot(d, d))


def _two_bone(hip, knee, foot, target, l1, l2, bend=None):
    """Knee position for a two bone chain hip-knee-foot reaching target. The bend side comes
    from `bend` (a direction) or, without it, from the current knee. Returns (knee, reached
    target, reachable)."""
    ht = mu.vsub(target, hip)
    d = math.sqrt(mu.vdot(ht, ht))
    reachable = abs(l1 - l2) + 1e-4 <= d <= l1 + l2 - 1e-6
    d = min(max(d, abs(l1 - l2) + 1e-4), l1 + l2 - 1e-6)
    u = _unit(ht)
    kv = bend if bend is not None else mu.vsub(knee, hip)
    v = mu.vsub(kv, mu.vscale(u, mu.vdot(kv, u)))
    if mu.vdot(v, v) < 1e-10:
        v = _unit(mu.vcross(u, (1.0, 0.0, 0.0)))
    v = _unit(v)
    a = (l1 * l1 - l2 * l2 + d * d) / (2.0 * d)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    k = mu.vadd(hip, mu.vadd(mu.vscale(u, a), mu.vscale(v, h)))
    reached = mu.vadd(hip, mu.vscale(u, d))
    return k, reached, reachable


def _smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)


# --------------------------------------------------------------------------- core

def retarget(source, options=None, target_first_person=None):
    o = options or Options()
    res = Result()
    res.source = source
    res.options = o
    res.fps = source.fps
    res.annotations = list(source.annotations)
    src = source.skel
    # First person: the PA first person skeleton is the human one, so the clip maps one to one.
    if src.first_person:
        if not S.first_person_identical():
            raise RuntimeError("PA first person skeleton differs from the human one; one to one copy refused")
        res.skel = S.load("pa", True)
        res.frames = [list(f) for f in source.frames]
        res.report = {"mode": "first person identity: the PA first person skeleton equals the human one",
                      "frames": len(res.frames)}
        return res
    pa = S.load("pa", False)
    res.skel = pa
    legs_h = S.chain_length(src, ["RLeg_Thigh", "RLeg_Calf", "RLeg_Foot"])
    legs_p = S.chain_length(pa, ["RLeg_Thigh", "RLeg_Calf", "RLeg_Foot"])
    arms_h = S.chain_length(src, ["RArm_UpperArm", "RArm_ForeArm1", "RArm_Hand"])
    arms_p = S.chain_length(pa, ["RArm_UpperArm", "RArm_ForeArm1", "RArm_Hand"])
    L = o.leg_ratio or legs_p / legs_h
    A = o.arm_ratio or arms_p / arms_h
    res.report.update({"leg_ratio": L, "arm_ratio": A, "options": o.as_dict(), "source": source.name,
                       "frames": len(source.frames)})

    map_pa = {}                    # PA index -> (method, source index)
    for role, hb, pb, method in ROLE_MAP:
        if pa.has(pb) and src.has(hb):
            map_pa[pa.index(pb)] = (method, src.index(hb), role)
    rest_ws, rest_wp = src.rest_world, pa.rest_world
    rest_ls, rest_lp = src.rest_local, pa.rest_local
    nb = len(pa)
    # Rest alignment: the PA rest world rotation of each limb bone, turned so that the bone
    # points along the source bone's rest direction. Rest deltas are then applied to that.
    rest_wp_aligned = list(rest_wp)
    align_deg = {}
    if o.rest_alignment == "direction":
        for b, c in ALIGN_CHILD.items():
            i, ic = pa.index(b), pa.index(c)
            si, sc = src.index(b), src.index(c)
            dt = mu.vsub(rest_wp[ic][0], rest_wp[i][0])
            ds = mu.vsub(rest_ws[sc][0], rest_ws[si][0])
            qa = _q_from_to(dt, ds)
            rest_wp_aligned[i] = (rest_wp[i][0], mu.qnormalize(mu.qmul(qa, rest_wp[i][1])))
            align_deg[b] = math.degrees(math.acos(max(-1.0, min(1.0, mu.vdot(_unit(dt), _unit(ds))))))
    res.report["rest_alignment_deg"] = align_deg

    # Pass 1: rotation transfer and translation scaling (FK result).
    src_world = [S.fk(src, f) for f in source.frames]
    fk_frames, fk_world = [], []
    for f, sloc in enumerate(source.frames):
        sw = src_world[f]
        loc = [None] * nb
        wor = [None] * nb
        for i in range(nb):
            p = pa.parents[i]
            parent_w = wor[p] if p >= 0 else S.IDENTITY
            m = map_pa.get(i)
            if m is None:
                l = rest_lp[i]
            else:
                method, si, role = m
                if o.naive and method in ("world", "local", "twist"):
                    method = "naive"
                if method == "root":
                    t = mu.vscale(sloc[si][0], L)
                    l = (t, sloc[si][1])
                elif method == "com":
                    d = mu.vsub(sloc[si][0], rest_ls[si][0])
                    t = mu.vadd(rest_lp[i][0], mu.vscale(d, 1.0 if o.naive else L))
                    q = _world_delta_rot(sw[si][1], rest_ws[si][1], rest_wp[i][1], parent_w[1]) if not o.naive \
                        else sloc[si][1]
                    l = (t, q)
                elif method == "naive":
                    l = (rest_lp[i][0], sloc[si][1])
                elif method == "world" or (method == "local" and o.finger_method == "world" and "finger" in role):
                    l = (rest_lp[i][0], _world_delta_rot(sw[si][1], rest_ws[si][1], rest_wp_aligned[i][1], parent_w[1]))
                elif method in ("local",):
                    q = mu.qmul(mu.qmul(rest_lp[i][1], mu.qconj(rest_ls[si][1])), sloc[si][1])
                    l = (rest_lp[i][0], mu.qnormalize(q))
                elif method == "twist":
                    l = rest_lp[i] if o.twist_mode == "pa_weights" else \
                        (rest_lp[i][0], _world_delta_rot(sw[si][1], rest_ws[si][1], rest_wp[i][1], parent_w[1]))
                elif method == "copy":
                    l = sloc[si]
                elif method == "scaled_translate":
                    d = mu.vsub(sloc[si][0], rest_ls[si][0])
                    l = (mu.vadd(rest_lp[i][0], mu.vscale(d, L)), sloc[si][1])
                else:
                    raise ValueError(method)
            loc[i] = l
            wor[i] = l if p < 0 else tmul(parent_w, l)
        fk_frames.append(loc)
        fk_world.append(wor)

    frames = [list(f) for f in fk_frames]
    worlds = [list(w) for w in fk_world]
    if o.naive:
        res.frames = frames
        res.report["mode"] = "naive copy of local rotations (baseline)"
        _report_feet(res, src_world)
        return res

    # Arm margin: rotate upper arms outward about the chest's forward axis.
    if o.arm_margin_deg:
        for f in range(len(frames)):
            chest = worlds[f][pa.index("Chest")]
            fwd = mu.qrotate(chest[1], _pa_forward_in_chest(pa))
            for s, sign in (("L", 1.0), ("R", -1.0)):
                ui = pa.index(s + "Arm_UpperArm")
                q = mu.qfrom_axis_angle(_unit(fwd), math.radians(sign * o.arm_margin_deg))
                _set_world_rot(pa, frames[f], worlds[f], ui, mu.qmul(q, worlds[f][ui][1]))

    # Feet: targets from the source feet, contact lock, two bone solve.
    if o.feet == "ik":
        _solve_feet(res, src, pa, source, src_world, frames, worlds, L, o)

    # Hands by mode.
    if o.hand_mode == "weapon":
        _solve_weapon_hands(res, src, pa, src_world, frames, worlds, A, o)
    elif o.hand_mode == "left_follows":
        _solve_left_follows(res, src, pa, src_world, frames, worlds, o)
    elif o.hand_mode != "body":
        raise ValueError("hand_mode %r" % o.hand_mode)
    elif o.elbow_hinge:
        for f in range(len(frames)):
            for side in "LR":
                h = worlds[f][pa.index(side + "Arm_Hand")]
                _solve_chain(pa, frames[f], worlds[f], side + "Arm_UpperArm", side + "Arm_ForeArm1", side + "Arm_Hand",
                             h[0], h[1], hinge=True)

    # Upper arm twist with the PA weights.
    if o.twist_mode == "pa_weights":
        for f in range(len(frames)):
            _pa_twist(pa, frames[f], worlds[f])
    res.frames = frames
    _report_feet(res, src_world)
    return res


def _world_delta_rot(q_src_world, q_src_rest_world, q_pa_rest_world, q_pa_parent_world):
    d = mu.qmul(q_src_world, mu.qconj(q_src_rest_world))
    qw = mu.qmul(d, q_pa_rest_world)
    return mu.qnormalize(mu.qmul(mu.qconj(q_pa_parent_world), qw))


def _pa_forward_in_chest(pa):
    """The actor's forward axis (+Y game) expressed in the PA chest's rest frame."""
    q = pa.rest_world[pa.index("Chest")][1]
    return mu.qrotate(mu.qconj(q), (0.0, 1.0, 0.0))


def _update_world(pa, loc, wor, start):
    """Recompute world transforms of `start` and every bone after it in skeleton order."""
    for i in range(start, len(loc)):
        p = pa.parents[i]
        wor[i] = loc[i] if p < 0 else tmul(wor[p], loc[i])


def _set_world_rot(pa, loc, wor, i, q_world):
    p = pa.parents[i]
    pq = wor[p][1] if p >= 0 else (0.0, 0.0, 0.0, 1.0)
    loc[i] = (loc[i][0], mu.qnormalize(mu.qmul(mu.qconj(pq), q_world)))
    _update_world(pa, loc, wor, i)


def _set_world(pa, loc, wor, i, tw):
    p = pa.parents[i]
    pw = wor[p] if p >= 0 else S.IDENTITY
    loc[i] = tmul(tinv(pw), tw)
    _update_world(pa, loc, wor, i)


def _solve_chain(pa, loc, wor, upper, lower, end, target_pos, target_rot=None, hinge=False):
    """Two bone solve on the PA chain upper-lower-end. Keeps the bend plane, writes rotations
    only, then restores the end bone's world rotation (target_rot, or its pre-solve rotation)."""
    iu, il, ie = pa.index(upper), pa.index(lower), pa.index(end)
    keep_rot = target_rot or wor[ie][1]
    hip, knee, foot = wor[iu][0], wor[il][0], wor[ie][0]
    l1, l2 = _dist(knee, hip), _dist(foot, knee)
    # Bend side: the rest bend direction (knee forward, elbow back) carried by the upper bone's
    # current rotation. Nearly straight limbs (the PA rest legs are 99.9 percent extended) give
    # no usable bend side from the knee position itself.
    bend = mu.qrotate(wor[iu][1], _rest_bend(pa, upper, lower, end))
    k_new, reached, ok = _two_bone(hip, knee, foot, target_pos, l1, l2, bend)
    q1 = _q_from_to(mu.vsub(knee, hip), mu.vsub(k_new, hip))
    _set_world_rot(pa, loc, wor, iu, mu.qmul(q1, wor[iu][1]))
    if "Leg" in upper or hinge:
        # Knee (and elbow with Options.elbow_hinge) as a hinge: start the calf from its rest orientation relative to the thigh, then
        # aim it. The calf then has no twist of its own against the thigh, as in the AS IK leg.
        loc[il] = (loc[il][0], pa.rest_local[il][1])
        _update_world(pa, loc, wor, il)
    knee2, foot2 = wor[il][0], wor[ie][0]
    q2 = _q_from_to(mu.vsub(foot2, knee2), mu.vsub(reached, knee2))
    _set_world_rot(pa, loc, wor, il, mu.qmul(q2, wor[il][1]))
    _set_world_rot(pa, loc, wor, ie, keep_rot)
    return ok, _dist(wor[ie][0], target_pos)


_BEND = {}


def _rest_bend(pa, upper, lower, end):
    """Unit bend direction of a chain at rest, in the upper bone's rest frame."""
    key = (id(pa), upper)
    if key not in _BEND:
        w = pa.rest_world
        h, k, e = w[pa.index(upper)][0], w[pa.index(lower)][0], w[pa.index(end)][0]
        u = _unit(mu.vsub(e, h))
        v = mu.vsub(k, h)
        off = mu.vsub(v, mu.vscale(u, mu.vdot(v, u)))
        if math.sqrt(mu.vdot(off, off)) < 0.2:          # fall back to anatomy: knees forward, elbows back
            off = (0.0, 1.0, 0.0) if "Leg" in upper else (0.0, -1.0, 0.0)
            off = mu.vsub(off, mu.vscale(u, mu.vdot(off, u)))
        _BEND[key] = mu.qrotate(mu.qconj(w[pa.index(upper)][1]), _unit(off))
    return _BEND[key]


def detect_contacts(positions, fps, speed, height, min_frames):
    """Planted spans from a foot path: speed below `speed` units/s and height within `height` of
    the path's lowest point. Returns [(start, end)] inclusive."""
    n = len(positions)
    if n < 2:
        return []
    zmin = min(p[2] for p in positions)
    flags = []
    for f in range(n):
        a, b = positions[max(0, f - 1)], positions[min(n - 1, f + 1)]
        dt = (min(n - 1, f + 1) - max(0, f - 1)) / float(fps)
        v = _dist(a, b) / dt if dt > 0 else 0.0
        flags.append(v < speed and positions[f][2] - zmin < height)
    spans, f = [], 0
    while f < n:
        if flags[f]:
            g = f
            while g + 1 < n and flags[g + 1]:
                g += 1
            if g - f + 1 >= min_frames:
                spans.append((f, g))
            f = g + 1
        else:
            f += 1
    return spans


def _solve_feet(res, src, pa, source, src_world, frames, worlds, L, o):
    nf = len(frames)
    root_s, root_p = src.index("Root"), pa.index("Root")
    res.report["contacts"] = {}
    finals = {}
    for s in "LR":
        fs, fp = src.index(s + "Leg_Foot"), pa.index(s + "Leg_Foot")
        rest_rel_s = src.rest_world[fs][0]          # rest Root is identity in both skeletons
        rest_rel_p = pa.rest_world[fp][0]
        targets, src_path = [], []
        for f in range(nf):
            sw = src_world[f]
            rel = mu.qrotate(mu.qconj(sw[root_s][1]), mu.vsub(sw[fs][0], sw[root_s][0]))
            prel = mu.vadd(rest_rel_p, mu.vscale(mu.vsub(rel, rest_rel_s), L))
            rp = worlds[f][root_p]
            targets.append(mu.vadd(rp[0], mu.qrotate(rp[1], prel)))
            src_path.append(sw[fs][0])
        spans = detect_contacts(src_path, source.fps, o.contact_speed, o.contact_height, o.contact_min_frames)             if o.lock_contacts else []
        res.contacts[s] = spans
        locked = list(targets)
        weight = [0.0] * nf
        for a, b in spans:
            n = b - a + 1
            mean = tuple(sum(targets[f][k] for f in range(a, b + 1)) / n for k in range(3))
            for f in range(a, b + 1):
                locked[f] = mean
                weight[f] = 1.0
            B = o.contact_blend_frames
            for k in range(1, B + 1):
                for f, w in ((a - k, 1.0 - k / float(B + 1)), (b + k, 1.0 - k / float(B + 1))):
                    if 0 <= f < nf and weight[f] < w:
                        weight[f] = _smooth(w)
                        locked[f] = mean
        finals[s] = [tuple(targets[f][k] + (locked[f][k] - targets[f][k]) * weight[f] for k in range(3))
                     for f in range(nf)]
        res.foot_targets[s] = finals[s]
    # Pelvis drop: where a target is out of the PA leg's reach, lower COM just enough, smoothed.
    drops = [0.0] * nf
    if o.pelvis_drop:
        com = pa.index("COM")
        for f in range(nf):
            need = 0.0
            for s in "LR":
                ih, ik, ie = pa.index(s + "Leg_Thigh"), pa.index(s + "Leg_Calf"), pa.index(s + "Leg_Foot")
                w = worlds[f]
                reach = 0.998 * (_dist(w[ik][0], w[ih][0]) + _dist(w[ie][0], w[ik][0]))
                v = mu.vsub(w[ih][0], finals[s][f])
                hz = reach * reach - v[0] * v[0] - v[1] * v[1]
                dz = v[2] - math.sqrt(hz) if hz > 0 else v[2]
                need = max(need, dz)
            drops[f] = need
        r = 2
        dil = [max(drops[max(0, f - r):f + r + 1]) for f in range(nf)]
        drops = [sum(dil[max(0, f - r):f + r + 1]) / float(len(dil[max(0, f - r):f + r + 1])) for f in range(nf)]
        for f in range(nf):
            if drops[f] > 0.0:
                cw = worlds[f][com]
                _set_world(pa, frames[f], worlds[f], com, ((cw[0][0], cw[0][1], cw[0][2] - drops[f]), cw[1]))
    res.report["pelvis_drop"] = {"max": max(drops) if drops else 0.0, "frames": sum(1 for d in drops if d > 1e-6)}
    for s in "LR":
        unreachable, worst = 0, 0.0
        for f in range(nf):
            ok, err = _solve_chain(pa, frames[f], worlds[f], s + "Leg_Thigh", s + "Leg_Calf", s + "Leg_Foot",
                                   finals[s][f])
            unreachable += 0 if ok else 1
            worst = max(worst, err)
        res.report["contacts"][s] = {"spans": res.contacts[s], "unreachable_frames": unreachable,
                                     "max_target_miss": worst}


def _solve_weapon_hands(res, src, pa, src_world, frames, worlds, A, o):
    ws, wp = src.index("Weapon"), pa.index("Weapon")
    rh_s, lh_s = src.index("RArm_Hand"), src.index("LArm_Hand")
    ch_s, ch_p = src.index("Chest"), pa.index("Chest")
    us = (src.index("LArm_UpperArm"), src.index("RArm_UpperArm"))
    up = (pa.index("LArm_UpperArm"), pa.index("RArm_UpperArm"))
    misses = {"R": 0.0, "L": 0.0}
    unreachable = {"R": 0, "L": 0}
    for f in range(len(frames)):
        sw, w = src_world[f], worlds[f]
        weapon_s = sw[ws]
        mid_s = mu.vscale(mu.vadd(sw[us[0]][0], sw[us[1]][0]), 0.5)
        mid_p = mu.vscale(mu.vadd(w[up[0]][0], w[up[1]][0]), 0.5)
        rel = mu.qrotate(mu.qconj(sw[ch_s][1]), mu.vsub(weapon_s[0], mid_s))
        pos = mu.vadd(mid_p, mu.qrotate(w[ch_p][1], mu.vscale(rel, A)))
        weapon_t = (pos, weapon_s[1])
        # right hand from the clip's own weapon local, left hand at its offset in weapon space
        rh_t = tmul(weapon_t, tinv(_local_of(src, sw, ws)))
        lh_t = tmul(weapon_t, tmul(tinv(weapon_s), sw[lh_s]))
        for side, target in (("R", rh_t), ("L", lh_t)):
            ok, err = _solve_chain(pa, frames[f], w, side + "Arm_UpperArm", side + "Arm_ForeArm1", side + "Arm_Hand",
                                   target[0], target[1], hinge=o.elbow_hinge)
            misses[side] = max(misses[side], err)
            unreachable[side] += 0 if ok else 1
    res.report["hands"] = {"mode": "weapon", "max_target_miss": misses, "unreachable_frames": unreachable}


def _local_of(skel, world, i):
    p = skel.parents[i]
    return tmul(tinv(world[p]), world[i]) if p >= 0 else world[i]


def _solve_left_follows(res, src, pa, src_world, frames, worlds, o):
    rh_s, lh_s, rh_p = src.index("RArm_Hand"), src.index("LArm_Hand"), pa.index("RArm_Hand")
    miss, unreachable = 0.0, 0
    for f in range(len(frames)):
        sw, w = src_world[f], worlds[f]
        target = tmul(w[rh_p], tmul(tinv(sw[rh_s]), sw[lh_s]))
        ok, err = _solve_chain(pa, frames[f], w, "LArm_UpperArm", "LArm_ForeArm1", "LArm_Hand", target[0], target[1],
                               hinge=o.elbow_hinge)
        miss = max(miss, err)
        unreachable += 0 if ok else 1
    res.report["hands"] = {"mode": "left_follows", "max_target_miss": {"L": miss}, "unreachable_frames": {"L": unreachable}}


def _pa_twist(pa, loc, wor):
    """Counter-rotate the PA upper arm twist bones with the measured PA weights."""
    for s in "LR":
        iu, ic = pa.index(s + "Arm_UpperArm"), pa.index(s + "Arm_Collarbone")
        axis = _unit(pa.rest_local[pa.index(s + "Arm_ForeArm1")][0])
        rel = mu.qmul(mu.qconj(pa.rest_local[iu][1]), loc[iu][1])     # upper arm local change from rest
        u = _twist_rad(rel, axis)
        w1, w2 = PA_TWIST_WEIGHTS[s]
        i1, i2 = pa.index(s + "Arm_UpperTwist1"), pa.index(s + "Arm_UpperTwist2")
        loc[i1] = (loc[i1][0], mu.qnormalize(mu.qmul(pa.rest_local[i1][1], mu.qfrom_axis_angle(axis, (w1 - 1.0) * u))))
        loc[i2] = (loc[i2][0], mu.qnormalize(mu.qmul(pa.rest_local[i2][1], mu.qfrom_axis_angle(axis, (w2 - w1) * u))))
    _update_world(pa, loc, wor, 0)


def _twist_rad(q, axis):
    p = q[0] * axis[0] + q[1] * axis[1] + q[2] * axis[2]
    a = 2.0 * math.atan2(p, q[3])
    while a > math.pi:
        a -= 2.0 * math.pi
    while a <= -math.pi:
        a += 2.0 * math.pi
    return a


def foot_paths(skel, frames):
    out = {}
    for s in "LR":
        i = skel.index(s + "Leg_Foot")
        out[s] = [S.fk(skel, f)[i][0] for f in frames]
    return out


def foot_slide(path, spans):
    """Largest distance of the foot from its span mean, and the largest frame to frame motion,
    over the planted spans (units)."""
    worst_dev, worst_step = 0.0, 0.0
    for a, b in spans:
        n = b - a + 1
        mean = tuple(sum(path[f][k] for f in range(a, b + 1)) / n for k in range(3))
        for f in range(a, b + 1):
            worst_dev = max(worst_dev, _dist(path[f], mean))
            if f > a:
                worst_step = max(worst_step, _dist(path[f], path[f - 1]))
    return worst_dev, worst_step


def _report_feet(res, src_world):
    src = res.source.skel
    paths = foot_paths(res.skel, res.frames)
    rep = {}
    for s in "LR":
        fs = src.index(s + "Leg_Foot")
        spath = [w[fs][0] for w in src_world]
        spans = res.contacts.get(s) or detect_contacts(spath, res.fps, res.options.contact_speed,
                                                       res.options.contact_height, res.options.contact_min_frames)
        dev_s, step_s = foot_slide(spath, spans)
        dev_t, step_t = foot_slide(paths[s], spans)
        rep[s] = {"planted_spans": spans, "source_slide": dev_s, "source_max_step": step_s,
                  "target_slide": dev_t, "target_max_step": step_t}
    res.report["foot_slide"] = rep
    first, last = res.frames[0][res.skel.index("Root")][0], res.frames[-1][res.skel.index("Root")][0]
    sfirst, slast = res.source.frames[0][src.index("Root")][0], res.source.frames[-1][src.index("Root")][0]
    res.report["travel"] = {"target": _dist(first, last), "source": _dist(sfirst, slast)}


# --------------------------------------------------------------------------- files

def retarget_file(path, options=None):
    return retarget(load_source(path), options)


def to_export_frames(res):
    return [[(t, q, (1.0, 1.0, 1.0)) for (t, q) in f] for f in res.frames]


def export_hkx(res, path=None, preset=None, encoding=None):
    """Write the result as a PA clip through the HKX library. Third person uses the vanilla
    third person preset (Extract Motion from the Root track, spline THREECOMP40)."""
    sk = res.skel.hkx if res.skel.kind == "pa" else S.hkx_skeleton("pa", res.skel.first_person)
    preset = preset or ("Vanilla1stPerson" if res.skel.first_person else "Vanilla3rdPerson")
    data = fo4hkx.export_clip(to_export_frames(res), sk, preset, annotations=res.annotations, fps=res.fps,
                              encoding=encoding)
    if path:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    return data


# --------------------------------------------------------------------------- Maya side

def _maya():
    import maya.cmds as cmds
    import maya.api.OpenMaya as om
    return cmds, om


def source_from_human_rig(namespace="", start=None, end=None, first_person=False):
    """Sample a human rig scene's game joints (its baked or live controls drive them) into a Source.

    Reads fo4RigInfo.exportJoints of the rig in `namespace`, evaluates every frame and reads each
    joint's local matrix relative to its HKX parent. Bones of the rig are in game space under
    fo4_game_space, so the matrices are game locals with no conversion."""
    cmds, om = _maya()
    ns = namespace if not namespace or namespace.endswith(":") else namespace + ":"
    info = ns + "fo4RigInfo"
    attr = info + (".exportJointsFirstPerson" if first_person else ".exportJoints")
    joints = [ns + cmds.getAttr("%s[%d]" % (attr, i)) for i in range(cmds.getAttr(attr, size=True))]
    skel = S.load("human", first_person)
    if len(joints) != len(skel):
        raise RuntimeError("rig lists %d joints, skeleton has %d" % (len(joints), len(skel)))
    start = cmds.playbackOptions(q=True, minTime=True) if start is None else start
    end = cmds.playbackOptions(q=True, maxTime=True) if end is None else end
    gs = om.MMatrix(cmds.getAttr(ns + "fo4_game_space.worldMatrix[0]"))
    frames = []
    now = cmds.currentTime(q=True)
    for fr in range(int(start), int(end) + 1):
        cmds.currentTime(fr)
        world = [om.MMatrix(cmds.getAttr(j + ".worldMatrix[0]")) * gs.inverse() for j in joints]
        row = []
        for i, m in enumerate(world):
            p = skel.parents[i]
            loc = m * world[p].inverse() if p >= 0 else m
            tm = om.MTransformationMatrix(loc)
            t = tm.translation(om.MSpace.kTransform)
            q = tm.rotation(asQuaternion=True)
            row.append(((t.x, t.y, t.z), (q.x, q.y, q.z, q.w)))
        frames.append(row)
    cmds.currentTime(now)
    ann = []
    for bm in cmds.ls(type="timeSliderBookmark") or []:
        t0 = cmds.getAttr(bm + ".timeRangeStart")
        ann.append(((t0 - start) / 30.0, cmds.getAttr(bm + ".name")))
    return Source(frames, 30.0, sorted(ann), skel, name="human rig %s" % (namespace or "(no namespace)"))


def _game_matrix(om, t, q):
    tm = om.MTransformationMatrix()
    tm.setRotation(om.MQuaternion(q[0], q[1], q[2], q[3]))
    tm.setTranslation(om.MVector(*t), om.MSpace.kTransform)
    return tm.asMatrix()


def apply_to_pa_skeleton(res, namespace="", start=0):
    """Key the PA game joints directly (a scene whose joints have no drivers, such as
    FO4_PA_BaseScene.ma). Sets translate and rotate from the local transforms, Euler filtered."""
    cmds, om = _maya()
    ns = namespace if not namespace or namespace.endswith(":") else namespace + ":"
    from .skeletons import maya_safe_name
    joints = [ns + maya_safe_name(n if n not in ("Spine1", "Spine2", "Head", "Weapon") else n.upper())
              for n in res.skel.names]
    prev = {}
    for f, row in enumerate(res.frames):
        for j, (t, q), i in zip(joints, row, range(len(row))):
            p = res.skel.parents[i]
            loc = (t, q)
            if res.skel.names[i] == "CamTarget":
                pass                                  # CamTargetParent is identity: Root-relative local
            m = om.MTransformationMatrix(_game_matrix(om, *loc))
            e = m.rotation()
            if j in prev:
                e = e.closestSolution(prev[j])
            prev[j] = e
            for a, v in zip(("tx", "ty", "tz"), t):
                if not cmds.getAttr(j + "." + a, lock=True):
                    cmds.setKeyframe(j, attribute=a, time=start + f, value=v)
            for a, v in zip(("rx", "ry", "rz"), (e.x, e.y, e.z)):
                cmds.setKeyframe(j, attribute=a, time=start + f, value=math.degrees(v))
    _add_bookmarks(res, start)


def _add_bookmarks(res, start):
    cmds, _om = _maya()
    for t, text in res.annotations:
        try:
            bm = cmds.createNode("timeSliderBookmark", skipSelect=True)
            fr = start + round(t * res.fps)
            cmds.setAttr(bm + ".name", text, type="string")
            cmds.setAttr(bm + ".timeRangeStart", fr)
            cmds.setAttr(bm + ".timeRangeStop", fr + 1)
        except Exception:
            pass


def apply_to_pa_rig(res, namespace="", mode="mixed", start=0):
    """Bake the result onto the PA rig controls. Delegates to rig_apply.apply()."""
    from . import rig_apply
    return rig_apply.apply(res, namespace=namespace, mode=mode, start=start)
