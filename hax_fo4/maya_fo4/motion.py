"""Clip operations that Havok Content Tools 2014 runs as filters. Pure Python, no Maya.

    align_to_root        Align Scene To Node (node Root, one keyframe)
    move_to_origin       Create Animations, Move To Origin X/Y/Z
    extract_motion       Extract Motion, type MET_DEFAULT
    apply_motion         the inverse of extract_motion, used by the importer
    make_additive        Create Additive Animations (first frame or reference pose)
    compose_additive     the inverse, for viewing an additive clip on a base pose
    select_tracks        partial animation with a non identity binding
    bake_weapon_ik_targets  WeaponIKTargetL from the left hand, LMirror from the right hand
    sequence_root_offsets   the root shift of the exporter's "continuous root" sequences

Every function takes a neutral clip (see clip.py) and returns a new one. The algorithms
follow docs/research/02_havok_tools_2014_pipeline.md sections 4.2, 4.5, 4.6 and 4.8.

REPLACE WHEN READY: if the fo4hkx package grows the same operations, hkx_backend should
expose them and this module should forward to them. Until then this is the implementation.
"""
import math

from . import clip as clipmod
from . import qsmath as qm

AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0),
        "-X": (-1.0, 0.0, 0.0), "-Y": (0.0, -1.0, 0.0), "-Z": (0.0, 0.0, -1.0)}

DEFAULT_MOTION_OPTIONS = {
    "up_axis": "Z",
    "forward_axis": "Y",
    "allow_front_back": True,
    "allow_right_left": True,
    "allow_up_down": True,
    "allow_turning": True,
    "num_samples": -1,        # -1: one sample per frame. 2 or more: that many samples
    "source": "root",         # "root": the Root track. "com": the COM bone's motion under Root
    "remove_from_track": True,
}


def _axis(name):
    try:
        return AXES[str(name).upper()]
    except KeyError:
        raise ValueError("axis must be one of %s, got %r" % (", ".join(sorted(AXES)), name))


def _track_of_bone(clip, bone_index):
    try:
        return clip["bone_indices"].index(bone_index)
    except ValueError:
        return -1


def _track_by_name(clip, name):
    low = name.lower()
    for i, n in enumerate(clip["bone_names"]):
        if n.lower() == low:
            return i
    return -1


# --------------------------------------------------------------------------- align and origin

def align_to_root(clip, frame=0, position_x=True, position_y=True, position_z=False, rotation=True):
    """Move the whole clip rigidly so Root sits at the origin, unrotated, on the given frame.

    The kit preset keeps X, Y and rotation. The Blender presets also keep Z. Only the Root
    track changes, because every other track is local to a bone.
    """
    out = clipmod.copy_clip(clip)
    t = _track_of_bone(out, 0)
    if t < 0 or not out["frames"]:
        return out
    T, R, S = out["frames"][min(max(frame, 0), len(out["frames"]) - 1)][t]
    masked = ((T[0] if position_x else 0.0, T[1] if position_y else 0.0, T[2] if position_z else 0.0),
              R if rotation else qm.IDENTITY_Q, (1.0, 1.0, 1.0))
    inv = qm.qs_inverse(masked)
    for row in out["frames"]:
        nt, nr, ns = qm.qs_mul(inv, row[t])
        row[t] = (nt, qm.q_normalize(nr), ns)
    clipmod.make_quaternions_continuous(out)
    return out


def move_to_origin(clip, x=True, y=True, z=True):
    """Subtract the first frame's Root translation from every frame of the Root track."""
    out = clipmod.copy_clip(clip)
    t = _track_of_bone(out, 0)
    if t < 0 or not out["frames"]:
        return out
    first = out["frames"][0][t][0]
    off = (first[0] if x else 0.0, first[1] if y else 0.0, first[2] if z else 0.0)
    for row in out["frames"]:
        T, R, S = row[t]
        row[t] = (qm.v_sub(T, off), R, S)
    return out


# --------------------------------------------------------------------------- root motion

def _sample_track(seq, x):
    """Linear sample of a list of transforms at the fractional index x."""
    n = len(seq)
    if x <= 0:
        return seq[0]
    if x >= n - 1:
        return seq[-1]
    a = int(x)
    f = x - a
    if f < 1e-9:
        return seq[a]
    return qm.qs_lerp(seq[a], seq[a + 1], f)


def motion_sample_at(samples, fraction):
    """Reference frame sample (x, y, z, yaw) at a clip fraction 0..1, linear between samples."""
    n = len(samples)
    if n == 1:
        return tuple(samples[0])
    x = min(max(fraction, 0.0), 1.0) * (n - 1)
    a = min(int(x), n - 2)
    f = x - a
    return tuple(samples[a][i] + (samples[a + 1][i] - samples[a][i]) * f for i in range(4))


def motion_transform(sample, up):
    """A reference frame sample as a transform: translation xyz, rotation about up by w."""
    return ((sample[0], sample[1], sample[2]), qm.q_from_axis_angle(up, sample[3]), (1.0, 1.0, 1.0))


def extract_motion(clip, options=None):
    """Havok's Extract Motion (MET_DEFAULT). Returns a clip with root_motion set.

    The reference track is Root, or with source "com" the motion of COM in Root's parent
    space. Each sample is the allowed part of the difference to the first frame:
    translation along forward, side (up x forward) and up, and the twist about up.
    With remove_from_track the reference track is replaced by motion^-1 * track.
    """
    o = dict(DEFAULT_MOTION_OPTIONS)
    o.update(options or {})
    out = clipmod.copy_clip(clip)
    frames = out["frames"]
    nfr = len(frames)
    root_t = _track_of_bone(out, 0)
    if root_t < 0:
        raise ValueError("root motion needs the Root track, and this clip has none")
    up = _axis(o["up_axis"])
    fwd = _axis(o["forward_axis"])
    if abs(qm.v_dot(up, fwd)) > 1e-9:
        raise ValueError("up and forward axes must differ")
    side = qm.v_cross(up, fwd)
    com_t = -1
    if o["source"] == "com":
        com_t = _track_by_name(out, "COM")
        if com_t < 0:
            raise ValueError("root motion source COM needs the COM track")
        ref = [qm.qs_mul(row[root_t], row[com_t]) for row in frames]
    else:
        ref = [row[root_t] for row in frames]
    n = int(o["num_samples"])
    if n < 0:
        n = nfr
    if n < 2:
        raise ValueError("root motion needs at least 2 samples")
    r0 = ref[0]
    r0_inv = qm.q_conj(r0[1])
    samples = []
    prev_w = 0.0
    for i in range(n):
        cur = _sample_track(ref, i * (nfr - 1) / float(n - 1))
        d = qm.v_sub(cur[0], r0[0])
        v = (0.0, 0.0, 0.0)
        if o["allow_front_back"]:
            v = qm.v_add(v, qm.v_scale(fwd, qm.v_dot(d, fwd)))
        if o["allow_right_left"]:
            v = qm.v_add(v, qm.v_scale(side, qm.v_dot(d, side)))
        if o["allow_up_down"]:
            v = qm.v_add(v, qm.v_scale(up, qm.v_dot(d, up)))
        w = 0.0
        if o["allow_turning"]:
            w = qm.twist_angle(qm.q_mul(cur[1], r0_inv), up)
            while w - prev_w > math.pi:
                w -= 2.0 * math.pi
            while w - prev_w < -math.pi:
                w += 2.0 * math.pi
            prev_w = w
        samples.append((v[0], v[1], v[2], w))
    out["root_motion"] = {"up": up + (0.0,), "forward": fwd + (0.0,), "duration": out["duration"], "samples": samples}
    if o["remove_from_track"]:
        for f, row in enumerate(frames):
            m = motion_transform(motion_sample_at(samples, f / float(nfr - 1) if nfr > 1 else 0.0), up)
            minv = qm.qs_inverse(m)
            if com_t >= 0:
                # world COM = Root * COM. New COM keeps Root and removes the motion in Root's parent space.
                world = qm.qs_mul(row[root_t], row[com_t])
                T, R, S = qm.qs_mul(qm.qs_inverse(row[root_t]), qm.qs_mul(minv, world))
                row[com_t] = (T, qm.q_normalize(R), S)
            else:
                T, R, S = qm.qs_mul(minv, row[root_t])
                row[root_t] = (T, qm.q_normalize(R), S)
        clipmod.make_quaternions_continuous(out)
    return out


def zero_motion(clip, num_samples=2, up_axis="Z", forward_axis="Y"):
    """Attach an all zero reference frame, as the kit preset writes for clips that do not travel."""
    out = clipmod.copy_clip(clip)
    n = len(out["frames"]) if num_samples < 0 else max(2, int(num_samples))
    out["root_motion"] = {"up": _axis(up_axis) + (0.0,), "forward": _axis(forward_axis) + (0.0,),
                          "duration": out["duration"], "samples": [(0.0, 0.0, 0.0, 0.0)] * n}
    return out


def apply_motion(clip):
    """Bake the reference frame back onto the Root track and drop it. Inverse of extract_motion."""
    out = clipmod.copy_clip(clip)
    rm = out.get("root_motion")
    if not rm or not rm["samples"]:
        return out
    t = _track_of_bone(out, 0)
    if t < 0:
        raise ValueError("cannot bake root motion: the clip has no Root track")
    up = tuple(rm["up"][:3])
    nfr = len(out["frames"])
    for f, row in enumerate(out["frames"]):
        m = motion_transform(motion_sample_at(rm["samples"], f / float(nfr - 1) if nfr > 1 else 0.0), up)
        T, R, S = qm.qs_mul(m, row[t])
        row[t] = (T, qm.q_normalize(R), S)
    out["root_motion"] = None
    clipmod.make_quaternions_continuous(out)
    return out


def motion_summary(clip):
    """(distance travelled, total yaw in degrees) of the reference frame, or None."""
    rm = clip.get("root_motion")
    if not rm or not rm["samples"]:
        return None
    a, b = rm["samples"][0], rm["samples"][-1]
    return (math.sqrt(sum((b[i] - a[i]) ** 2 for i in range(3))), math.degrees(b[3] - a[3]))


# --------------------------------------------------------------------------- additive

def make_additive(clip, base="first_frame", skeleton=None, blend_hint=clipmod.BLEND_ADDITIVE):
    """Create Additive Animations. Each track becomes base^-1 * frame, blend hint 2.

    base "first_frame" uses each track's own first frame. base "reference_pose" uses the
    skeleton reference pose of the bone the track addresses (pass a skeleton_data.Skeleton).
    """
    out = clipmod.copy_clip(clip)
    frames = out["frames"]
    if not frames:
        return out
    if base == "first_frame":
        bases = list(frames[0])
    elif base == "reference_pose":
        if skeleton is None:
            raise ValueError("additive against the reference pose needs the skeleton")
        bases = [skeleton.reference_pose[i] for i in out["bone_indices"]]
    else:
        raise ValueError("additive base must be 'first_frame' or 'reference_pose', got %r" % (base,))
    inv = [qm.qs_inverse(b) for b in bases]
    for row in frames:
        for t in range(len(row)):
            T, R, S = qm.qs_mul(inv[t], row[t])
            row[t] = (T, qm.q_normalize(R), S)
    out["blend_hint"] = blend_hint
    clipmod.make_quaternions_continuous(out)
    return out


def _additive_ops():
    """fo4hkx's additive operations (apply_additive, and the base removal create_additive uses)."""
    from fo4hkx import ops, mathutil
    return ops, mathutil


def compose_additive(clip, base_row, hint=None):
    """Put an additive clip onto a base pose with the library's formula for its blend hint.

    Hint 2 (ADDITIVE): pose = base * delta. Hint 1 (ADDITIVE_DEPRECATED): pose = delta * base
    (fo4hkx.ops.apply_additive). base_row holds one transform per track. The result has blend
    hint 0, a pose the rig can show."""
    ops, _mu = _additive_ops()
    out = clipmod.copy_clip(clip)
    hint = int(out.get("blend_hint", 0) if hint is None else hint)
    if hint not in (clipmod.BLEND_ADDITIVE, clipmod.BLEND_ADDITIVE_DEPRECATED):
        raise ValueError("blend hint %r is not additive" % (hint,))
    for row in out["frames"]:
        for t in range(len(row)):
            T, R, S = ops.apply_additive(tuple(base_row[t]), tuple(row[t]), hint)
            row[t] = (tuple(T), qm.q_normalize(R), tuple(S))
    out["blend_hint"] = clipmod.BLEND_NORMAL
    clipmod.make_quaternions_continuous(out)
    return out


def remove_additive_base(clip, base_row, hint):
    """The inverse of compose_additive: stored deltas from poses, with the formula of the hint
    written (fo4hkx create_additive's: hint 2 base^-1 * pose, hint 1 pose * base^-1)."""
    _ops, mu = _additive_ops()
    out = clipmod.copy_clip(clip)
    hint = int(hint)
    for row in out["frames"]:
        for t in range(len(row)):
            if hint == clipmod.BLEND_ADDITIVE:
                T, R, S = mu.tmul_inverse_mul(tuple(base_row[t]), tuple(row[t]))
            else:
                T, R, S = mu.tmul_mul_inverse(tuple(row[t]), tuple(base_row[t]))
            row[t] = (tuple(T), qm.q_normalize(R), tuple(S))
    out["blend_hint"] = hint
    clipmod.make_quaternions_continuous(out)
    return out


# --------------------------------------------------------------------------- partial clips

def select_tracks(clip, bone_names):
    """Keep only the tracks of the named bones, in the order given, with a matching binding.

    Havok also keeps the user's order for partial animations, and vanilla partial clips
    are not always in skeleton order.
    """
    track_of = {n.lower(): i for i, n in enumerate(clip["bone_names"])}
    missing = [n for n in bone_names if n.lower() not in track_of]
    if missing:
        raise ValueError("bones not in the clip: %s" % ", ".join(missing))
    keep = []
    for n in bone_names:
        if track_of[n.lower()] not in keep:
            keep.append(track_of[n.lower()])
    if not keep:
        raise ValueError("a partial clip needs at least one bone")
    out = clipmod.copy_clip(clip)
    out["bone_names"] = [clip["bone_names"][i] for i in keep]
    out["bone_indices"] = [clip["bone_indices"][i] for i in keep]
    out["frames"] = [[row[i] for i in keep] for row in clip["frames"]]
    # Annotations live on track 0 of the file, whatever bone that is, so they stay.
    out.pop("annotation_tracks", None)
    return out


# --------------------------------------------------------------------------- weapon IK targets

def _world_of(row, track_of, skeleton, bone, cache):
    """World transform (in the skeleton's root space) of one bone on one frame, from local tracks.
    A bone without a track uses its reference pose."""
    if bone in cache:
        return cache[bone]
    t = track_of.get(bone)
    local = row[t] if t is not None else skeleton.reference_pose[bone]
    p = skeleton.parents[bone]
    w = local if p < 0 else qm.qs_mul(_world_of(row, track_of, skeleton, p, cache), local)
    cache[bone] = w
    return w


def mirror_weapon_space(trs):
    """The LMirror convention of vanilla third person clips (docs/research/14, rule 6):
    translation (x, y, z) becomes (-x, y, z), quaternion (a, b, c, d) in xyzw order becomes (c, d, a, b)."""
    T, R, S = trs
    return ((-T[0], T[1], T[2]), (R[2], R[3], R[0], R[1]), S)


def hand_in_weapon_space(row, track_of, skeleton, hand_bone):
    """inverse(Weapon world) * hand world on one frame, rigid (scale 1)."""
    cache = {}
    weapon = _world_of(row, track_of, skeleton, skeleton.index("Weapon"), cache)
    hand = _world_of(row, track_of, skeleton, skeleton.index(hand_bone), cache)
    w_rigid = (weapon[0], weapon[1], (1.0, 1.0, 1.0))
    h_rigid = (hand[0], hand[1], (1.0, 1.0, 1.0))
    T, R, _S = qm.qs_mul(qm.qs_inverse(w_rigid), h_rigid)
    return (T, qm.q_normalize(R), (1.0, 1.0, 1.0))


def bake_weapon_ik_targets(clip, skeleton, bake_l=True, bake_lmirror=True):
    """Return a copy with WeaponIKTargetL and WeaponIKTargetLMirror baked from the hands.

    WeaponIKTargetL = LArm_Hand in Weapon space (vanilla third person clips hold this on every
    frame within 0.5 units and 3 degrees). WeaponIKTargetLMirror = RArm_Hand in Weapon space,
    mirrored as mirror_weapon_space describes. Both IK targets are children of Weapon in the
    skeleton, so the value is the track's local transform. Needs a clip with every track in
    skeleton numbering (before select_tracks).
    """
    out = clipmod.copy_clip(clip)
    track_of = {b: t for t, b in enumerate(out["bone_indices"])}
    targets = []
    if bake_l:
        targets.append(("WeaponIKTargetL", "LArm_Hand", False))
    if bake_lmirror:
        targets.append(("WeaponIKTargetLMirror", "RArm_Hand", True))
    for name, hand, mirror in targets:
        t = track_of.get(skeleton.index(name))
        if t is None:
            continue
        for row in out["frames"]:
            v = hand_in_weapon_space(row, track_of, skeleton, hand)
            row[t] = mirror_weapon_space(v) if mirror else v
    clipmod.make_quaternions_continuous(out)
    return out


def track_is_identity(clip, bone_name, translation_tol=1e-3, angle_tol_deg=0.05):
    """True when the named bone's track is identity on every frame (or the clip lacks it)."""
    low = bone_name.lower()
    for t, n in enumerate(clip["bone_names"]):
        if n.lower() == low:
            for row in clip["frames"]:
                T, R, _S = row[t]
                if qm.v_len(T) > translation_tol or qm.q_angle_deg(R, qm.IDENTITY_Q) > angle_tol_deg:
                    return False
            return True
    return True


def track_moves(clip, bone_name, translation_tol=1e-3, angle_tol_deg=0.05):
    """True when the named bone's track changes over the clip."""
    low = bone_name.lower()
    for t, n in enumerate(clip["bone_names"]):
        if n.lower() == low and clip["frames"]:
            T0, R0, _ = clip["frames"][0][t]
            for row in clip["frames"][1:]:
                T, R, _S = row[t]
                if max(abs(a - b) for a, b in zip(T, T0)) > translation_tol or qm.q_angle_deg(R, R0) > angle_tol_deg:
                    return True
    return False


# --------------------------------------------------------------------------- sequences

def sequence_root_offsets(root_world_translations, segments, continuous=True):
    """Per frame translation (world space) that the exporter's sequence builder adds to the root.

    HaxGameExporter._build_sequence_export bakes each member range onto a world level copy of
    the root and, with continuous root, shifts the translation of every later range so its
    first frame lands where the previous range would have gone next:
        offset_k = (last_{k-1} + offset_{k-1}) + (last_{k-1} - before_{k-1}) - first_k
    with last and before the root's world translation on the previous range's last two frames
    (before = last for a one frame range) and first that of this range's first frame. Rotation
    is never shifted.

    root_world_translations: one (x, y, z) per output frame, ranges concatenated.
    segments: [(start, end), ...] in frames of the clip rate, one per member, in order.
    Returns one offset per output frame.
    """
    lengths = [int(e) - int(s) + 1 for s, e in segments]
    if sum(lengths) != len(root_world_translations):
        raise ValueError("segments cover %d frames, the root has %d" % (sum(lengths), len(root_world_translations)))
    offsets = []
    off = (0.0, 0.0, 0.0)
    pos = 0
    for k, n in enumerate(lengths):
        if k > 0 and continuous:
            prev_n = lengths[k - 1]
            last = root_world_translations[pos - 1]
            before = root_world_translations[pos - 2] if prev_n > 1 else last
            first = root_world_translations[pos]
            last_shifted = qm.v_add(last, off)
            delta = qm.v_sub(qm.v_add(last_shifted, qm.v_sub(last, before)), first)
            off = tuple(d if abs(d) > 1e-6 else 0.0 for d in delta)
        offsets.extend([off] * n)
        pos += n
    return offsets
