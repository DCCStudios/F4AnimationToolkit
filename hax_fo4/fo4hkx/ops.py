"""Havok Content Tools 2014 filter equivalents as pure functions.

Each function names the filter it replaces and takes the same options with the same defaults.
Scene filters work on a ``model.Scene`` (what the modeler exporter hands to the pipeline);
animation filters work on a ``model.Animation``. Nothing edits its input.

Sources: docs/research/02_havok_tools_2014_pipeline.md section 4 and the Havok 2018 filter
code it cites. Transforms are composed with hkQsTransform rules, so skew is not representable.
"""
import math
import numbers
import warnings

from . import limits, mathutil as mu
from .errors import EncodeError, HkxError
from .model import ADDITIVE, ADDITIVE_DEPRECATED, NORMAL, Animation, Annotation, Clip, RootMotion, Scene, SceneNode, Skeleton

AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}
SCENE_TRANSFORM_PRESETS = {
    "IDENTITY": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "MIRROR_X": ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "MIRROR_Y": ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "MIRROR_Z": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
    "SCALE_FEET_TO_METERS": tuple(tuple(0.3048 if i == j else 0.0 for j in range(3)) for i in range(3)),
    "SCALE_INCHES_TO_METERS": tuple(tuple(0.0254 if i == j else 0.0 for j in range(3)) for i in range(3)),
    "SCALE_CMS_TO_METERS": tuple(tuple(0.01 if i == j else 0.0 for j in range(3)) for i in range(3)),
}


def axis_vector(axis):
    """'X', 'AXIS_X' or a 3-vector to a 3-tuple."""
    if isinstance(axis, str):
        return AXES[axis.upper().replace("AXIS_", "")]
    return tuple(float(c) for c in axis[:3])


# --------------------------------------------------------------------------- scene helpers

def _world(scene, node, frame, cache):
    key = (node.name, frame)
    if key not in cache:
        local = scene.key(node, frame)
        cache[key] = local if node.parent is None else mu.tmul_scaled(_world(scene, scene.node(node.parent), frame, cache), local)
    return cache[key]


def node_world_transform(scene, name, frame=0):
    """World transform of a scene node at a frame."""
    return _world(scene, scene.node(name), frame, {})


def _depth_first(scene):
    kids = {}
    for n in scene.nodes:
        kids.setdefault(n.parent, []).append(n)
    out = []

    def walk(parent):
        for n in kids.get(parent, []):
            out.append(n)
            walk(n.name)

    walk(None)
    return out


# --------------------------------------------------------------------------- scene filters

def transform_scene(scene, matrix=None, preset="IDENTITY"):
    """Transform Scene. matrix is a 3x3 as three rows (point' = M * point). Without a matrix
    the named preset is used. Every local key K becomes M K M^-1 with translation M t."""
    m = tuple(tuple(float(c) for c in r[:3]) for r in matrix[:3]) if matrix is not None else SCENE_TRANSFORM_PRESETS[preset]
    inv = mu.mat3_inverse(m)
    out = scene.copy()
    skewed = False
    for node in out.nodes:
        keys = []
        for T, R, S in node.keyframes:
            k3 = mu.mat3_mul(mu.mat3_from_quat(mu.qnormalize(R)), ((S[0], 0.0, 0.0), (0.0, S[1], 0.0), (0.0, 0.0, S[2])))
            q, s, skew = mu.decompose_mat3(mu.mat3_mul(mu.mat3_mul(m, k3), inv))
            skewed = skewed or skew
            keys.append((mu.mat3_vec(m, T), q, s))
        node.keyframes = keys
    if skewed:
        warnings.warn("transform_scene: the matrix skews scaled nodes; skew is dropped")
    return out


def align_scene_to_node(scene, node="", keyframe=0, invert=True, position=(True, True, True),
                        rotation=True, scale=True):
    """Align Scene To Node. Moves the whole scene so the node sits at the origin at the given
    keyframe. position holds transformPositionX/Y/Z. Skew does not exist in this model."""
    if not node:
        return scene.copy()
    T, R, S = node_world_transform(scene, node, keyframe)
    T = tuple(T[i] if position[i] else 0.0 for i in range(3))
    R = mu.qnormalize(R) if rotation else mu.IDENTITY_Q
    S = tuple(S) if scale else (1.0, 1.0, 1.0)
    a = (T, R, S)
    if invert:
        a = mu.tinverse_scaled(a)
    out = scene.copy()
    for n in out.nodes:
        if n.parent is None:
            n.keyframes = [mu.tmul_scaled(a, k) for k in n.keyframes]
    return out


def add_root_to_skeleton(scene, root_name="Root", current_root="", bones_to_average=(), up_axis="Z",
                         include_rotation_about_up=False):
    """Add Root To Skeleton. Inserts a new root node above current_root. Its translation is the
    average world position of bones_to_average with the up component zeroed; its rotation is
    current_root's turn about up relative to frame 0, if requested. Up axis retargeting is not
    implemented."""
    if not root_name or not bones_to_average:
        return scene.copy()
    out = scene.copy()
    child = out.node(current_root)
    up = axis_vector(up_axis)
    major = max(range(3), key=lambda i: abs(up[i]))
    cache = {}
    keys = []
    first_angle = 0.0
    count = len(child.keyframes)
    for f in range(count):
        acc = [0.0, 0.0, 0.0]
        for name in bones_to_average:
            t = _world(out, out.node(name), f, cache)[0]
            for i in range(3):
                acc[i] += t[i] / len(bones_to_average)
        acc[major] = 0.0
        rot = mu.IDENTITY_Q
        if include_rotation_about_up:
            angle = mu.twist_angle(mu.qnormalize(_world(out, child, f, cache)[1]), up)
            if f == 0:
                first_angle = angle
            rot = mu.qfrom_axis_angle(up, angle - first_angle)
        keys.append((tuple(acc), rot, (1.0, 1.0, 1.0)))
    child.keyframes = [mu.tmul_inverse_mul(keys[f], _world(out, child, f, cache)) for f in range(count)]
    child.parent = root_name
    out.nodes.insert(0, SceneNode(root_name, None, keys))
    return out


def parse_rig_file(text):
    """Read a Havok skeleton definition file. Returns {"bones", "floats", "partitions"}.
    The older format, a bare list of names, is accepted too."""
    bones, floats, parts = [], [], []
    section = None
    lines = [ln.strip() for ln in text.splitlines()]
    sectioned = any(ln.upper().startswith("[BONES START]") for ln in lines)
    cur = []
    for ln in lines:
        up = ln.upper()
        if not ln:
            continue
        if up.startswith("[BONES START]"):
            section = "bones"
        elif up.startswith("[FLOATS START]"):
            section = "floats"
        elif up.startswith("[PARTITION START]"):
            section, cur = "partition", []
        elif up.startswith("[END]"):
            if section == "partition" and len(cur) >= 3:
                parts.append((cur[0], cur[1], cur[2]))
            section = None
        elif up.startswith("[HAVOK SKELETON DEFINITION FILE]"):
            continue
        elif section == "bones" or (not sectioned and not ln.startswith("[")):
            bones.append(ln)
        elif section == "floats":
            floats.append(ln)
        elif section == "partition":
            cur.append(ln)
    return {"bones": bones, "floats": floats, "partitions": parts}


def create_skeleton(scene, bone_names, skeleton_name="Root", use_order_in_file=True, substring_match=False,
                    float_slots=(), move_to_origin=False, partitions=(), use_root_bone_name=False):
    """Create Skeletons in file or manual mode. Returns (Skeleton, warnings).

    Names match case sensitively. A name with no node is skipped with a warning, which shifts
    every later bone index, exactly as HCT does. The reference pose is each node's first key
    relative to its parent bone. lockTranslation is false on every bone."""
    notes = []
    order = _depth_first(scene)
    chosen = []
    for name in bone_names:
        hit = next((n for n in order if (name in n.name if substring_match else n.name == name)), None)
        if hit is None:
            notes.append("Could not find node for bone: %s" % name)
        elif hit not in chosen:
            chosen.append(hit)
    if not use_order_in_file:
        chosen = [n for n in order if n in chosen]
    names = [n.name for n in chosen]
    parents = []
    for i, n in enumerate(chosen):
        p = n.parent
        while p is not None and p not in names:
            p = scene.node(p).parent
        pi = names.index(p) if p is not None else -1
        if pi > i:
            raise EncodeError("Bones are not topologically sorted - cannot make animation. %s comes before its parent %s"
                              % (n.name, p))
        parents.append(pi)
    cache = {}
    pose = []
    for i, n in enumerate(chosen):
        w = _world(scene, n, 0, cache)
        local = w if parents[i] < 0 else mu.tmul_inverse_mul(_world(scene, chosen[parents[i]], 0, cache), w)
        pose.append(mu.tnormalized(local))
    if move_to_origin and pose:
        pose[0] = ((0.0, 0.0, 0.0), pose[0][1], pose[0][2])
    parts = []
    for pname, start, end in partitions:
        if start in names and end in names:
            a, b = names.index(start), names.index(end)
            parts.append((pname, a, b - a + 1))
        else:
            notes.append("Partition %s names a bone that is not in the skeleton" % pname)
    sk = Skeleton(name=(names[0] if use_root_bone_name and names else skeleton_name), bones=names, parents=parents,
                  reference_pose=pose, lock_translation=[False] * len(names), float_slots=list(float_slots),
                  reference_floats=[0.0] * len(float_slots), partitions=parts)
    for n in notes:
        warnings.warn("create_skeleton: " + n)
    return sk, notes


def create_animation(scene, skeleton, bones=None, move_to_origin=(False, False, False), name_tracks=True,
                     sub_range=None, float_tracks=()):
    """Create Animations. One track per skeleton bone, in bone order (or in the order of
    ``bones`` for a partial animation). The Fallout 4 presets set move_to_origin to all true
    and name_tracks to false.

    sub_range is (start frame, end frame), both included. Returns an Animation with blend hint
    NORMAL and no root motion."""
    total = max((len(scene.node(b).keyframes) for b in skeleton.bones if scene.has(b)), default=0)
    if total <= 1 and not float_tracks:
        raise EncodeError("the scene has %d frame(s); Create Animations needs at least 2" % total)
    start, end = (0, total - 1) if sub_range is None else (max(0, sub_range[0]), min(total - 1, sub_range[1]))
    if end <= start:
        raise EncodeError("sub range %r holds fewer than 2 frames" % (sub_range,))
    for b in skeleton.bones:
        if not scene.has(b):
            raise EncodeError("skeleton bone %r has no node in the scene" % b)
    wanted = None if bones is None else [skeleton.index(b) for b in bones]
    track_bones = [i for i, b in enumerate(skeleton.bones)
                   if len(scene.node(b).keyframes) >= 2 and (wanted is None or i in wanted)]
    if wanted is not None:
        track_bones.sort(key=wanted.index)
    frames = []
    for f in range(start, end + 1):
        cache = {}
        row = []
        for bi in track_bones:
            w = _world(scene, scene.node(skeleton.bones[bi]), f, cache)
            p = skeleton.parents[bi]
            if p >= 0:
                pw = _world(scene, scene.node(skeleton.bones[p]), f, cache)
                w = mu.tmul_inverse_mul((pw[0], mu.qnormalize(pw[1]), pw[2]), w)
            row.append((tuple(w[0]), mu.qnormalize(w[1]), tuple(w[2])))
        frames.append(row)
    if any(move_to_origin) and frames and frames[0]:
        o = tuple(frames[0][0][0][i] if move_to_origin[i] else 0.0 for i in range(3))
        for row in frames:
            T, R, S = row[0]
            row[0] = (mu.vsub(T, o), R, S)
    from .spline import make_continuous
    frames = make_continuous(frames)
    fps = scene.fps
    duration = (end - start) / fps
    t0 = start / fps
    annotations = []
    for bi in track_bones:
        lst = []
        for a in scene.node(skeleton.bones[bi]).annotations:
            if t0 - 1e-9 <= a.time <= t0 + duration + 1e-9:
                lst.append(Annotation(min(max(a.time - t0, 0.0), duration), a.text))
        annotations.append(lst)
    ff, slots = None, []
    if float_tracks:
        for name in float_tracks:
            if name not in scene.float_channels:
                raise EncodeError("the scene has no float channel named %r" % name)
            slots.append(skeleton.float_slots.index(name) if name in skeleton.float_slots else len(slots))
        ff = [[scene.float_channels[n][min(f, len(scene.float_channels[n]) - 1)] for n in float_tracks]
              for f in range(start, end + 1)]
    return Animation(frames=frames, fps=fps, track_to_bone=track_bones, float_frames=ff, float_to_slot=slots,
                     annotations=annotations,
                     track_names=[skeleton.bones[bi] if name_tracks else "" for bi in track_bones],
                     blend_hint=NORMAL, skeleton_name=skeleton.name, duration=duration)


# --------------------------------------------------------------------------- motion extraction

def _project(t, up, forward, allow, previous_w):
    T, R, _ = t
    side = mu.vcross(up, forward)
    out = [0.0, 0.0, 0.0]
    for on, axis in ((allow[0], forward), (allow[1], up), (allow[2], side)):
        if on:
            d = mu.vdot(T, axis)
            for i in range(3):
                out[i] += d * axis[i]
    w = 0.0
    if allow[3]:
        w = mu.twist_angle(mu.qnormalize(R), up)
        if math.isfinite(w):
            while w - previous_w > math.pi:
                w -= 2.0 * math.pi
            while w - previous_w < -math.pi:
                w += 2.0 * math.pi
    return (out[0], out[1], out[2], w)


def _sample_track(track, time, duration):
    last = len(track) - 1
    ff = time / duration * last if duration > 0.0 else 0.0
    i = int(ff)
    if i > last - 1:
        return track[last]
    return mu.tlerp(track[i], track[i + 1], ff - i)


def build_reference_frame(track, duration, up, forward, allow, num_samples=-1):
    """hkaDefaultAnimatedReferenceFrame constructor: project a root track onto the allowed
    motion. allow = (front_back, up_down, right_left, turning). Returns the sample list."""
    n = len(track) if num_samples == -1 else num_samples
    if n < 2:
        raise EncodeError("motion extraction needs at least 2 samples")
    r0 = track[0]
    r0_inv = mu.qconj(mu.qnormalize(r0[1]))
    prev = (0.0, 0.0, 0.0, 0.0)
    samples = []
    for i in range(n):
        pose = track[i] if n == len(track) else _sample_track(track, i * duration / (n - 1), duration)
        diff = (mu.vsub(pose[0], r0[0]), mu.qmul(mu.qnormalize(pose[1]), r0_inv), (1.0, 1.0, 1.0))
        prev = _project(diff, up, forward, allow, prev[3])
        samples.append(prev)
    return samples


def sample_root_motion(motion, time, duration=None):
    """hkaDefaultAnimatedReferenceFrame::getReferenceFrame: the motion at a time as a transform."""
    s = motion.samples
    dur = motion.duration if duration is None else duration
    n = len(s)
    if dur is None:
        raise EncodeError("sample_root_motion needs a duration: the motion object has none")
    if n == 1 or dur <= 0.0:
        v = s[0]
    elif time >= dur:
        v = s[-1]
    elif time < 0.0:
        v = s[0]
    else:
        ff = time / (dur / (n - 1))
        i = min(int(ff), n - 2)
        v = mu.vlerp(s[i], s[i + 1], ff - i)
    return (tuple(v[:3]), mu.qfrom_axis_angle(motion.up[:3], v[3]), (1.0, 1.0, 1.0))


def extract_motion(anim, allow_front_back=True, allow_right_left=False, allow_up_down=False, allow_turning=False,
                   ignore_front_back=False, ignore_right_left=False, ignore_up_down=False, num_samples=-1,
                   up_axis="Z", forward_axis="X", reference_track=None):
    """Extract Motion, type MET_DEFAULT, with HCT's defaults.

    The motion comes from track 0 (whatever bone that is) or from ``reference_track``, a list
    of one world transform per frame (HCT's alternate reference node). num_samples -1 stores
    one sample per frame. Samples are (x, y, z, yaw) relative to frame 0.

    What it removes: track 0 becomes ``motion^-1 * track0`` on every frame, where motion is
    the extracted translation plus the rotation about up. The "ignore" flags remove a
    component from the track without storing it. Other tracks are untouched.

    Fallout 4 values: up Z and forward Y in vanilla files. The kit preset says forward X."""
    if anim.root_motion is not None:
        warnings.warn("extract_motion: motion was already extracted from the animation; skipped")
        return anim.copy()
    if anim.num_tracks == 0:
        raise EncodeError("motion cannot be extracted: the animation has no tracks")
    if not (allow_front_back or allow_right_left or allow_up_down or allow_turning):
        warnings.warn("extract_motion: all options for extracting motion are disabled; nothing done")
        return anim.copy()
    up, forward = axis_vector(up_axis), axis_vector(forward_axis)
    track = list(reference_track) if reference_track is not None else [row[0] for row in anim.frames]
    if len(track) != anim.num_frames:
        raise EncodeError("reference_track needs one transform per animation frame")
    removal = (allow_front_back, allow_up_down, allow_right_left, allow_turning)
    stored = (allow_front_back and not ignore_front_back, allow_up_down and not ignore_up_down,
              allow_right_left and not ignore_right_left, allow_turning)
    dur = anim.duration
    remove = RootMotion(build_reference_frame(track, dur, up, forward, removal, num_samples), up + (0.0,), forward + (0.0,), dur)
    keep = remove if stored == removal else RootMotion(
        build_reference_frame(track, dur, up, forward, stored, num_samples), up + (0.0,), forward + (0.0,), dur)
    out = anim.copy()
    step = dur / (anim.num_frames - 1) if anim.num_frames > 1 else 0.0
    for f, row in enumerate(out.frames):
        m = sample_root_motion(remove, f * step, dur)
        T, R, S = mu.tmul_inverse_mul(m, row[0])
        row[0] = (T, mu.qnormalize(R), S)
    from .spline import make_continuous
    out.frames = make_continuous(out.frames)
    out.root_motion = keep
    return out


def restore_motion(anim):
    """Inverse of extract_motion for the stored components: put the motion back into track 0."""
    if anim.root_motion is None:
        return anim.copy()
    out = anim.copy()
    step = anim.duration / (anim.num_frames - 1) if anim.num_frames > 1 else 0.0
    for f, row in enumerate(out.frames):
        row[0] = mu.tmul(sample_root_motion(anim.root_motion, f * step, anim.duration), row[0])
    out.root_motion = None
    return out


def rotate_animation(anim, world_up="Z", root_forward="Y", alignment_axis="X", forward_method="ROOT_FORWARD",
                     first_frame=0, second_frame=1):
    """Rotate Animation. Turns track 0 about world up so the character faces alignment_axis on
    frame 0. forward_method is "ROOT_FORWARD" or "DIRECTION_OF_MOTION". Run it before
    extract_motion, as in HCT."""
    if anim.root_motion is not None:
        warnings.warn("rotate_animation: motion has been extracted; skipped")
        return anim.copy()
    up, align = axis_vector(world_up), axis_vector(alignment_axis)
    if forward_method.upper().endswith("DIRECTION_OF_MOTION"):
        a = max(0, first_frame)
        b = min(second_frame, anim.num_frames - 1)
        if b <= a:
            raise EncodeError("Second Frame must be greater than First Frame")
        d = mu.vsub(anim.frames[a][0][0], anim.frames[b][0][0])
        ln = math.sqrt(mu.vdot(d, d)) or 1.0
        fwd_local = mu.vscale(d, 1.0 / ln)
    else:
        fwd_local = axis_vector(root_forward)
    fwd = mu.qrotate(mu.qnormalize(anim.frames[0][0][1]), fwd_local)
    fwd = mu.vsub(fwd, mu.vscale(up, mu.vdot(up, fwd)))
    ln = math.sqrt(mu.vdot(fwd, fwd))
    out = anim.copy()
    if ln == 0.0:
        return out
    fwd = mu.vscale(fwd, 1.0 / ln)
    dot = mu.vdot(fwd, align)
    if abs(dot - 1.0) <= 0.0001:
        return out
    if abs(dot + 1.0) <= 0.0001:
        angle, axis = math.pi, up
    else:
        angle = math.acos(max(-1.0, min(1.0, dot)))
        axis = mu.vcross(fwd, align)
        axis = mu.vscale(axis, 1.0 / math.sqrt(mu.vdot(axis, axis)))
    delta = mu.qfrom_axis_angle(axis, angle)
    for row in out.frames:
        T, R, S = row[0]
        row[0] = (mu.qrotate(delta, T), mu.qmul(delta, R), S)
    return out


# --------------------------------------------------------------------------- additive, loop, partial

def create_additive(anim, base_pose="FIRST_FRAME", skeleton=None, blend_hint=ADDITIVE, base_frames=None):
    """Create Additive Animations. base_pose is "FIRST_FRAME" (default) or "REFERENCE_POSE".

    HCT 2014 writes blend hint 2 (ADDITIVE), where each stored frame is ``base^-1 * frame``
    and playback applies ``pose * delta``. Hint 1 (ADDITIVE_DEPRECATED) stores
    ``frame * base^-1``. base_frames (one row of transforms per track) overrides the base."""
    if blend_hint not in (ADDITIVE, ADDITIVE_DEPRECATED):
        raise EncodeError("blend_hint must be ADDITIVE (2) or ADDITIVE_DEPRECATED (1)")
    if base_frames is not None:
        base = list(base_frames)
    elif base_pose.upper() == "FIRST_FRAME":
        base = list(anim.frames[0])
    elif base_pose.upper() == "REFERENCE_POSE":
        if skeleton is None:
            raise EncodeError("No skeleton found to use as reference pose")
        base = [skeleton.reference_pose[b] for b in anim.track_to_bone]
    else:
        raise EncodeError("base_pose must be FIRST_FRAME or REFERENCE_POSE")
    out = anim.copy()
    for row in out.frames:
        for t in range(len(row)):
            d = mu.tmul_inverse_mul(base[t], row[t]) if blend_hint == ADDITIVE else mu.tmul_mul_inverse(row[t], base[t])
            row[t] = (d[0], mu.qnormalize(d[1]), d[2])
    out.blend_hint = blend_hint
    return out


def apply_additive(pose, delta, blend_hint=ADDITIVE):
    """hkaAdditiveAnimationUtility::applyAdditiveTransform for one transform."""
    return mu.tmul(pose, delta) if blend_hint == ADDITIVE else mu.tmul(delta, pose)


def loop_animation(anim, num_frames=1):
    """Loop Animations: cross-fade num_frames frames at the start with those at the end, so
    the first and last frame become the same pose."""
    if isinstance(num_frames, bool) or not isinstance(num_frames, int) or num_frames < 1:
        raise EncodeError("loop_animation: num_frames must be a whole number of 1 or more")
    if num_frames * 2 >= anim.num_frames:
        # Havok asserts numFrames < frames / 2: the two fades must not meet.
        raise EncodeError("loop_animation: %d fade frame(s) need a clip of more than %d frames, this one has %d"
                          % (num_frames, 2 * num_frames, anim.num_frames))
    out = anim.copy()
    last = anim.num_frames - 1
    for f in range(num_frames):
        w = f / (2.0 * num_frames) + 0.5
        start, end = list(out.frames[f]), list(out.frames[last - f])
        out.frames[f] = [mu.tlerp(e, s, w) for s, e in zip(start, end)]
        out.frames[last - f] = [mu.tlerp(s, e, w) for s, e in zip(start, end)]
    return out


def select_tracks(anim, bones, skeleton=None, dropped_annotations="move"):
    """Partial-track animation: keep only the tracks of the given bones (names need a skeleton),
    in the given order. The binding then maps tracks to bones explicitly, as vanilla offset
    and additive clips with 1, 2 or 13 tracks do.

    dropped_annotations says what happens to annotations on tracks that are removed: "move"
    puts them on the new track 0 (and warns), "drop" discards them, "error" raises.

    An empty bone list raises EncodeError. Annotation and track name lists shorter than the
    track count are allowed, as everywhere else in the library: a missing entry is an empty
    list or an empty name."""
    if not bones:
        raise EncodeError("select_tracks needs at least one bone to keep")
    idx = [skeleton.index(b) if skeleton is not None else int(b) for b in bones]
    tracks = []
    for b in idx:
        t = anim.track_of_bone(b)
        if t is None:
            raise EncodeError("the animation has no track for bone %r" % (b,))
        tracks.append(t)
    out = anim.copy()
    out.frames = [[row[t] for t in tracks] for row in anim.frames]
    out.track_to_bone = idx
    lost = [a for t, lst in enumerate(anim.annotations) if t not in tracks for a in lst]
    out.annotations = [list(out.annotations[t]) if t < len(out.annotations) else [] for t in tracks]
    out.track_names = [out.track_names[t] if t < len(out.track_names) else "" for t in tracks]
    if lost:
        if dropped_annotations == "error":
            raise EncodeError("%d annotation(s) sit on tracks that select_tracks removes" % len(lost))
        if dropped_annotations == "move":
            out.annotations[0] = sorted(out.annotations[0] + [Annotation(a.time, a.text) for a in lost], key=lambda a: a.time)
            warnings.warn("select_tracks: moved %d annotation(s) from removed tracks to track 0" % len(lost))
        elif dropped_annotations != "drop":
            raise EncodeError("dropped_annotations must be 'move', 'drop' or 'error'")
    return out


def create_partitioned_animation(anim, skeleton, partition_names):
    """Create Partitioned Animations. Keeps the tracks of the bones inside the named skeleton
    partitions and records the partition indices in the binding. Needs an identity binding.

    Fallout 4 skeletons define no partitions, so vanilla-style partial clips use
    select_tracks instead."""
    if not partition_names:
        return anim.copy()
    if not anim.is_identity_binding:
        raise EncodeError("create_partitioned_animation needs an identity binding")
    names = [p[0] for p in skeleton.partitions]
    for n in partition_names:
        if n not in names:
            raise EncodeError("skeleton has no partition named %r" % n)
    indices = sorted(names.index(n) for n in partition_names)
    keep = [t for t in range(anim.num_tracks)
            if any(skeleton.partitions[i][1] <= t < skeleton.partitions[i][1] + skeleton.partitions[i][2] for i in indices)]
    out = select_tracks(anim, keep)
    out.partition_indices = indices
    return out


# --------------------------------------------------------------------------- timing

def resample(anim, fps):
    """Resample to another frame rate over the same duration. Frames are interpolated
    (linear translation and scale, spherical rotation). Per-frame root motion is resampled.

    The duration never changes, so annotations keep their place. When duration * fps is not a
    whole number the frame count is rounded and the resulting rate is the nearest that fits:
    0.37 s at 30 fps gives 12 frames at 29.73 fps, not a clip of 0.3667 s.

    fps must be a finite positive number, and the result must fit the caps of limits.py
    (frames, and frames times tracks); otherwise EncodeError."""
    if isinstance(fps, bool) or not isinstance(fps, numbers.Real) or not math.isfinite(fps) or fps <= 0:
        raise EncodeError("fps must be a finite positive number, got %r" % (fps,))
    n = anim.num_frames
    span = anim.duration * fps
    width = max(1, anim.num_tracks + anim.num_float_tracks)
    if not math.isfinite(span) or span + 1 > limits.MAX_FRAMES or (span + 1) * width > limits.MAX_FRAME_TRANSFORMS:
        raise EncodeError("resampling %r s to %r fps gives %.6g frames of %d tracks; the caps are %d frames and %d "
                          "frames times tracks" % (anim.duration, fps, span + 1, width, limits.MAX_FRAMES,
                                                   limits.MAX_FRAME_TRANSFORMS))
    count = int(round(span)) + 1
    if count < 2 or n < 2:
        raise EncodeError("resampling needs at least 2 frames on both sides")
    out = anim.copy()
    frames, floats = [], []
    for i in range(count):
        pos = min(i / (count - 1) * (n - 1), float(n - 1))
        a = min(int(pos), n - 2)
        d = pos - a
        if d < 1e-9:
            frames.append(list(anim.frames[a]))
        elif d > 1.0 - 1e-9:
            frames.append(list(anim.frames[a + 1]))
        else:
            frames.append([(mu.vlerp(x[0], y[0], d), mu.qslerp(x[1], y[1], d), mu.vlerp(x[2], y[2], d))
                           for x, y in zip(anim.frames[a], anim.frames[a + 1])])
        if anim.float_frames:
            floats.append([u + (v - u) * d for u, v in zip(anim.float_frames[a], anim.float_frames[a + 1])])
    out.frames = frames
    out.float_frames = floats or None
    out.duration = anim.duration
    exact = abs(anim.duration * fps - (count - 1)) < 1e-6 * count
    out.fps = float(fps) if exact else (count - 1) / anim.duration
    rm = anim.root_motion
    if rm is not None and len(rm.samples) == n:
        samples = []
        for i in range(count):
            ff = min(i / (count - 1) * (n - 1), float(n - 1))
            a = min(int(ff), n - 2)
            samples.append(tuple(mu.vlerp(rm.samples[a], rm.samples[a + 1], ff - a)))
        out.root_motion = RootMotion(samples, rm.up, rm.forward, out.duration, rm.frame_type)
    elif rm is not None:
        out.root_motion = RootMotion(list(rm.samples), rm.up, rm.forward, out.duration, rm.frame_type)
    return out


def retime(anim, fps):
    """Keep the frames and play them at another rate (the Blender addon's way to make 60 fps
    clips). Duration, annotation times and the motion duration scale with it.

    fps must be a finite positive number (as for resample), and the new duration must be
    finite; otherwise EncodeError."""
    if isinstance(fps, bool) or not isinstance(fps, numbers.Real) or not math.isfinite(fps) or fps <= 0:
        raise EncodeError("fps must be a finite positive number, got %r" % (fps,))
    duration = (anim.num_frames - 1) / float(fps)
    if not math.isfinite(duration):
        raise EncodeError("retiming %d frames to %r fps gives a duration of %r s" % (anim.num_frames, fps, duration))
    out = anim.copy()
    old = anim.duration
    out.fps = float(fps)
    out.duration = duration
    k = out.duration / old if old > 0.0 else 1.0
    for lst in out.annotations:
        for a in lst:
            a.time *= k
    if out.root_motion is not None:
        out.root_motion.duration = out.duration
    return out


# --------------------------------------------------------------------------- footstep analysis

def model_space_positions(anim, skeleton):
    """positions[f][bone]: model space position of every skeleton bone. Bones without a track
    use the reference pose. Extracted motion is put back first."""
    src = restore_motion(anim)
    track_of = {b: t for t, b in enumerate(src.track_to_bone)}
    out = []
    for row in src.frames:
        world = []
        for b in range(len(skeleton.bones)):
            local = row[track_of[b]] if b in track_of else skeleton.reference_pose[b]
            p = skeleton.parents[b]
            world.append(local if p < 0 else mu.tmul(world[p], local))
        out.append([w[0] for w in world])
    return out


FOOTSTEP_EVENTS = ("Strike", "MidStrikeLift", "Lift", "MidLiftStrike", "Lock", "MidLockUnlock", "Unlock", "MidUnlockLock")


def _midpoint(first, last, duration, cyclic):
    mid = (first + last) * 0.5
    if first <= last or not cyclic:
        r = mid
    else:
        r = mid + duration * 0.5 if mid < duration * 0.5 else mid - duration * 0.5
    return r - duration if r > duration else r


def footstep_analysis(anim, skeleton, feet, position_tolerance=0.01, velocity_tolerance=1.0, up_axis="Z",
                      event_active=(True,) * 8, event_names=FOOTSTEP_EVENTS, is_cyclic=True, clear_annotations=False):
    """Footstep Analysis. feet maps a set name to its bone names, for example
    {"Left": ["LLeg_Foot", "LLeg_Toe1"]}. A bone is down on a frame when its height above its
    lowest point is within position_tolerance and its planar speed within velocity_tolerance
    (None switches a test off). Annotations named <set><event> go on the track of the set's
    first bone. Defaults are HCT's; its tolerances assume metres, so Fallout 4 scenes in game
    units need larger values. Returns a new Animation."""
    up = axis_vector(up_axis)
    out = anim.copy()
    if clear_annotations:
        out.annotations = [[] for _ in out.annotations]
    n = anim.num_frames
    if n < 2:
        return out
    pos = model_space_positions(anim, skeleton)
    dt = anim.duration / (n - 1)
    ptol = float("inf") if position_tolerance is None else position_tolerance
    vtol = float("inf") if velocity_tolerance is None else velocity_tolerance

    def planar(v):
        d = mu.vsub(v, mu.vscale(up, mu.vdot(up, v)))
        return mu.vdot(d, d)

    def transitions(values, val):
        return [i for i in range(n) if values[i] == val and values[(i + n - 1) % n] != val]

    for set_name, bone_names in feet.items():
        bones = [skeleton.index(b) for b in bone_names]
        if not bones:
            continue
        any_down = [False] * n
        all_down = [True] * n
        for b in bones:
            heights = [mu.vdot(pos[f][b], up) for f in range(n)]
            low = min(heights)
            for f in range(n):
                fb = n - 1 if f == 0 else f
                ff = 0 if f == n - 1 else f
                back = mu.vsub(pos[fb][b], pos[fb - 1][b])
                forw = mu.vsub(pos[ff + 1][b], pos[ff][b])
                vel = math.sqrt(min(planar(back), planar(forw))) / dt
                down = abs(heights[f] - low) <= ptol and vel <= vtol
                any_down[f] = any_down[f] or down
                all_down[f] = all_down[f] and down
        ev = [[] for _ in range(8)]
        ev[0] = [f * dt for f in transitions(any_down, True)]
        ev[2] = [((f + n - 1) % n) * dt for f in transitions(any_down, False)]
        ev[4] = [f * dt for f in transitions(all_down, True)]
        ev[6] = [((f + n - 1) % n) * dt for f in transitions(all_down, False)]
        if len(ev[0]) >= 2 and ev[2] and ev[0][0] > ev[2][0] and is_cyclic:
            ev[2] = [ev[2][-1]] + ev[2][:-1]
        if len(ev[4]) >= 2 and ev[6] and ev[4][0] > ev[6][0] and is_cyclic:
            ev[6] = ev[6][1:] + [anim.duration + ev[6][0]]
        for a, b, mid_ab, mid_ba in ((0, 2, 1, 3), (4, 6, 5, 7)):
            m = min(len(ev[a]), len(ev[b]))
            for i in range(m):
                ev[mid_ab].append(_midpoint(ev[a][i], ev[b][i], anim.duration, is_cyclic))
                ev[mid_ba].append(_midpoint(ev[b][i], ev[a][(i + 1) % m], anim.duration, is_cyclic))
        track = anim.track_of_bone(bones[0])
        if track is None:
            raise EncodeError("bone %r has no track to annotate" % bone_names[0])
        for k in range(8):
            if event_active[k]:
                out.annotations[track] += [Annotation(t, set_name + event_names[k]) for t in ev[k]]
        out.annotations[track].sort(key=lambda a: a.time)
    return out


# --------------------------------------------------------------------------- prune and write

def prune_types(clip, prune_identity_binding_indices=False, prune_animation_tracks=False, prune_annotations=False,
                prune_resource_data=False, custom_classes=(), **ignored):
    """Prune Types, for what an animation clip can hold.

    prune_identity_binding_indices: store an empty track-to-bone array when it is the identity.
    prune_animation_tracks ("Track Names"): set every annotation track name to "".
    prune_annotations: remove every annotation.
    prune_resource_data: drop the "Resource Data" container.
    custom_classes: drop extra variants of these class names.

    The scene, mesh, environment, skeleton, attachment, skin, ragdoll and mapper options are
    accepted and do nothing: a Clip never holds those objects, so they are pruned by
    construction. HCT clears the annotation track array when both track names and annotations
    are pruned; this function keeps the empty tracks, as every vanilla file has them."""
    a = clip.animation.copy()
    if prune_animation_tracks:
        a.track_names = [""] * a.num_tracks
    if prune_annotations:
        a.annotations = [[] for _ in range(a.num_tracks)]
    from dataclasses import replace
    return replace(clip, animation=a, resource_data=clip.resource_data and not prune_resource_data,
                   prune_identity_binding=clip.prune_identity_binding or prune_identity_binding_indices,
                   extra_variants=[v for v in clip.extra_variants if v[1] not in custom_classes])


PLATFORM_TARGETS = {
    "MSVC_AMD64": (8, 1, 0, 1), "MSVC_WIN32": (4, 1, 0, 1), "MSVC_XBOX": (4, 0, 0, 1), "GCC_AMD64": (8, 1, 0, 1),
    "XBOXONE": (8, 1, 0, 1),
}


def write_to_platform(clip, preset="MSVC_AMD64", tagfile=False, xml_format=False, user_tag=0, **encode_options):
    """Write to Platform. Only the target Fallout 4 loads is written: a binary packfile with the
    MSVC_AMD64 layout (8-byte pointers, little endian, no reused padding, empty base class
    optimisation) and no type metadata.

    Out of scope: every other layout preset (the 64-bit game cannot load them, and a 32-bit
    writer would need a second set of struct layouts), binary tagfiles, and Havok XML. For a
    readable dump use xmldump. Returns the file bytes."""
    if tagfile or xml_format:
        raise HkxError("tagfile and Havok XML output are out of scope; use fo4hkx.xmldump for a readable dump")
    if preset != "MSVC_AMD64":
        raise HkxError("layout preset %s is out of scope: Fallout 4 loads only MSVC_AMD64 packfiles (08 01 00 01)" % preset)
    from .api import save_bytes
    return save_bytes(clip, user_tag=user_tag, **encode_options)
