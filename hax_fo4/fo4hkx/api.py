"""High-level entry points: load a clip, save a clip, compare clips, check a file.

The Maya side needs only ``export_clip`` (in ``presets``), ``load`` and ``save``.
"""
import math
import numbers
import os

from . import interleaved, lossless, spline
from .errors import CorruptFileError, EncodeError, HkxError
from .mathutil import qangle_degrees
from .model import Animation, Annotation, Clip, RootMotion
from .objects import (AnimationBinding, AnimationContainer, AnnotationTrack, HkxFile, InterleavedAnimation,
                      LosslessAnimation, MemoryResourceContainer, NamedVariant, OpaqueObject, ReferenceFrame,
                      RootLevelContainer, SimpleLocalFrame, SkeletonObject, SplineAnimation, load_file, read_file,
                      write_file)

ENCODINGS = ("spline", "lossless", "interleaved")
CLASS_OF_ENCODING = {"spline": "hkaSplineCompressedAnimation", "lossless": "hkaLosslessCompressedAnimation",
                     "interleaved": "hkaInterleavedUncompressedAnimation"}


def decode_animation_object(an):
    """(frames, float_frames) of any of the three animation classes."""
    if isinstance(an, SplineAnimation):
        return spline.decode(an)
    if isinstance(an, LosslessAnimation):
        return lossless.decode(an)
    if isinstance(an, InterleavedAnimation):
        return interleaved.decode(an)
    raise HkxError("cannot decode animation class %s" % an.class_name)


def clip_from_file(hkx):
    """Decode a parsed packfile into a Clip. The file must hold exactly one animation."""
    cont = hkx.container
    where = (hkx.path + ": ") if hkx.path else ""
    if cont is None:
        raise HkxError("%sthe file has no hkaAnimationContainer" % where)
    if len(cont.animations) != 1:
        kind = "a skeleton file" if cont.skeletons else "an empty container"
        raise HkxError("%sthe file holds %d animations (%s); a clip needs exactly one" % (where, len(cont.animations), kind))
    an = cont.animations[0]
    if isinstance(an, OpaqueObject) or an is None:
        raise HkxError("%sanimation class %s is not supported (Fallout 4 uses spline, lossless and interleaved)"
                       % (where, getattr(an, "class_name", None)))
    binding = next((b for b in cont.bindings if isinstance(b, AnimationBinding) and b.animation is an), None)
    frames, floats = decode_animation_object(an)
    nt = an.num_transform_tracks
    nfr = len(frames)
    if nfr and any(len(r) != nt for r in frames):
        raise CorruptFileError("%sdecoded track count differs from the header" % where)
    fps = (nfr - 1) / an.duration if an.duration > 0 and nfr > 1 else 30.0
    tracks = an.annotation_tracks
    annotations = [[Annotation(t, x or "") for t, x in tr.annotations] for tr in tracks]
    names = [tr.name for tr in tracks]
    if len(tracks) != nt:
        annotations = (annotations + [[] for _ in range(nt)])[:nt]
        names = (names + [""] * nt)[:nt]
    rm = None
    em = an.extracted_motion
    if isinstance(em, ReferenceFrame):
        rm = RootMotion([tuple(s) for s in em.samples], tuple(em.up), tuple(em.forward), em.duration, em.frame_type)
    pruned = False
    track_to_bone = list(range(nt))
    hint, skel_name, float_to_slot, parts = 0, "Root", None, []
    if binding is not None:
        if binding.track_to_bone:
            if len(binding.track_to_bone) != nt:
                raise CorruptFileError("%sbinding has %d track indices for %d tracks" % (where, len(binding.track_to_bone), nt))
            track_to_bone = list(binding.track_to_bone)
        else:
            pruned = True
        hint, skel_name = binding.blend_hint, binding.skeleton_name
        float_to_slot = list(binding.float_to_slot) or None
        parts = list(binding.partition_indices)
    anim = Animation(frames=frames, fps=fps, track_to_bone=track_to_bone, float_frames=floats if an.num_float_tracks else None,
                     float_to_slot=float_to_slot, annotations=annotations, track_names=names, blend_hint=hint,
                     root_motion=rm, skeleton_name=skel_name, partition_indices=parts, duration=an.duration,
                     source_class=an.class_name)
    # A file is written back as it was read: its annotation times and order are kept.
    clip = Clip(animation=anim, resource_data=False, prune_identity_binding=pruned,
                annotation_times="keep", keep_annotation_order=True)
    for v in hkx.root.variants:
        if v.obj is cont:
            clip.container_name = v.name
        elif isinstance(v.obj, MemoryResourceContainer):
            clip.resource_data, clip.resource_data_name = True, v.name
        elif isinstance(v.obj, SimpleLocalFrame):
            clip.sync_offset, clip.sync_offset_name = tuple(v.obj.transform), v.name
        else:
            clip.extra_variants.append((v.name, v.class_name, v.obj))
    return clip


def load(path_or_bytes):
    """Read an animation .hkx (a path or bytes) into a Clip with decoded frames."""
    if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
        return clip_from_file(read_file(bytes(path_or_bytes)))
    return clip_from_file(load_file(os.fspath(path_or_bytes)))


ANNOTATION_TIME_MODES = ("clamp", "keep", "error")


def _text(value, what, allow_none=False):
    """A string the file can hold: Latin-1, no NUL. Raises EncodeError otherwise."""
    if value is None:
        if allow_none:
            return None
        raise EncodeError("%s is None; it must be a string" % what)
    if not isinstance(value, str):
        raise EncodeError("%s must be a string, got %s" % (what, type(value).__name__))
    if "\0" in value:
        raise EncodeError("%s holds a NUL character, which would cut the text short: %r" % (what, value))
    try:
        value.encode("latin1")
    except UnicodeEncodeError:
        raise EncodeError("%s has characters outside Latin-1, which the file cannot store: %r" % (what, value)) from None
    return value


def _finite(value, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 3.4028234663852886e38:
        raise EncodeError("%s must be a finite float32 value, got %r" % (what, value))
    return float(value)


def _annotation_tracks(clip, mode):
    """Validated annotation tracks for a clip. One per transform track."""
    anim = clip.animation
    nt = anim.num_tracks
    raw = anim.annotations
    if raw is not None and not isinstance(raw, (list, tuple)):
        raise EncodeError("annotations must be a list with one list per track, got %s" % type(raw).__name__)
    lists = list(raw or [])
    for t, lst in enumerate(lists):
        if not isinstance(lst, (list, tuple)):
            raise EncodeError("annotations must be a list with one list per track; entry %d is %s. Write "
                              "[[Annotation(...)], [], ...] with the outer list indexed by track" % (t, type(lst).__name__))
    for t in range(nt, len(lists)):
        if lists[t]:
            raise EncodeError("annotations hold a list for track %d, but the clip has %d tracks" % (t, nt))
    names = list(anim.track_names or [])
    if len(names) > nt and any(n for n in names[nt:]):
        raise EncodeError("track_names holds %d names for %d tracks" % (len(names), nt))
    tracks = []
    dur = anim.duration
    for t in range(nt):
        items = []
        for i, a in enumerate(lists[t] if t < len(lists) else []):
            what = "annotation %d on track %d" % (i, t)
            try:
                time, text = a.time, a.text
            except AttributeError:
                try:
                    time, text = a
                except (TypeError, ValueError):
                    raise EncodeError("%s is not an Annotation or a (time, text) pair" % what) from None
            text = _text(text, what + " text")
            time = _finite(time, what + " (%r) time" % text)
            if time < 0.0 or time > dur:
                if mode == "error" and (time < -1e-6 or time > dur + 1e-6):
                    raise EncodeError("%s (%r) is at %.6f s, outside the clip (0 to %.6f s)" % (what, text, time, dur))
                if mode != "keep":
                    time = min(max(time, 0.0), dur)
            items.append((time, text))
        if not clip.keep_annotation_order:
            items.sort(key=lambda x: x[0])
        name = names[t] if t < len(names) else ""
        tracks.append(AnnotationTrack(_text(name, "track name %d" % t, allow_none=True), items))
    return tracks


def sync_offset_from_matrix(matrix, tolerance=1e-4):
    """The 16 stored floats of a paired clip's "SyncAnimOffset" from a rigid transform.

    matrix is either
    - four rows of four numbers in the column-vector convention (point' = M * point), with the
      translation in column 3: ``[[r00, r01, r02, tx], [r10, r11, r12, ty], [r20, r21, r22, tz], [0, 0, 0, 1]]``
      (three rows are enough), or
    - a flat list of 16 numbers in Maya's row-vector order, as ``MMatrix`` or
      ``cmds.xform(q=True, matrix=True, worldSpace=True)`` give it, with the translation in
      elements 12 to 14. Row i of that list is column i of the matrix above.

    Stored layout (hkTransform): rotation column 0, column 1, column 2, then the translation,
    four floats each, every fourth float 0.0 as in vanilla. Scale, shear and mirroring raise
    EncodeError: the transform must be rigid within ``tolerance``.

    The convention is checked, so a matrix in the other convention cannot lose its translation
    silently: in the flat form elements 3, 7 and 11 must be 0 and element 15 must be 1, and a
    fourth row must be (0, 0, 0, 1), each within 1e-6. Otherwise EncodeError names the form
    expected. The 16 stored floats themselves (element 15 is 0) go to ``Clip.sync_offset``."""
    try:
        if len(matrix) == 16 and not hasattr(matrix[0], "__len__"):
            flat = [float(v) for v in matrix]
            cols = [flat[0:3], flat[4:7], flat[8:11]]
            trans = flat[12:15]
            w = [flat[3], flat[7], flat[11], flat[15]]
            where = "elements 3, 7, 11 and 15 of the flat list"
        else:
            rows = [[float(v) for v in r] for r in matrix]
            if len(rows) not in (3, 4) or any(len(r) != 4 for r in rows):
                raise ValueError
            cols = [[rows[0][c], rows[1][c], rows[2][c]] for c in range(3)]
            trans = [rows[0][3], rows[1][3], rows[2][3]]
            w = rows[3] if len(rows) == 4 else [0.0, 0.0, 0.0, 1.0]
            where = "the fourth row"
    except (TypeError, ValueError, IndexError):
        raise EncodeError("sync offset must be a 4x4 (rows, translation in column 3) or a flat list of 16 "
                          "numbers in Maya row-vector order") from None
    for v in cols[0] + cols[1] + cols[2] + trans + list(w):
        _finite(v, "sync offset matrix element")
    if any(abs(v) > 1e-6 for v in w[:3]) or abs(w[3] - 1.0) > 1e-6:
        if where.startswith("elements"):
            raise EncodeError(
                "sync offset: %s are %r, expected 0, 0, 0, 1. A flat list must be in Maya's row-vector order "
                "(MMatrix, cmds.xform(q=True, matrix=True)) with the translation in elements 12 to 14; a "
                "row-major list with the translation in elements 3, 7 and 11 is the other convention, so pass it "
                "as four rows instead. The 16 stored floats go to Clip.sync_offset directly." % (where, w))
        raise EncodeError("sync offset: the fourth row is %r, expected (0, 0, 0, 1). Rows are in the column-vector "
                          "convention with the translation in column 3; a row-vector matrix (translation in "
                          "the fourth row) must be transposed or passed as Maya's flat list." % (w,))
    for i in range(3):
        n = math.sqrt(sum(c * c for c in cols[i]))
        if abs(n - 1.0) > tolerance:
            raise EncodeError("sync offset is not rigid: axis %d has length %.6f (scale is not allowed)" % (i, n))
        for j in range(i + 1, 3):
            d = sum(a * b for a, b in zip(cols[i], cols[j]))
            if abs(d) > tolerance:
                raise EncodeError("sync offset is not rigid: axes %d and %d are not at right angles (shear)" % (i, j))
    cx = (cols[0][1] * cols[1][2] - cols[0][2] * cols[1][1], cols[0][2] * cols[1][0] - cols[0][0] * cols[1][2],
          cols[0][0] * cols[1][1] - cols[0][1] * cols[1][0])
    if sum(a * b for a, b in zip(cx, cols[2])) < 0.0:
        raise EncodeError("sync offset is not rigid: the axes are mirrored")
    out = []
    for c in cols:
        out += [c[0], c[1], c[2], 0.0]
    return tuple(out + [trans[0], trans[1], trans[2], 0.0])


def matrix_from_sync_offset(stored):
    """Four rows (column-vector convention, translation in column 3) from the 16 stored floats."""
    return [[stored[4 * c + r] for c in range(4)] for r in range(3)] + [[0.0, 0.0, 0.0, 1.0]]


def _reference_frame(rm, duration):
    """Validated hkaDefaultAnimatedReferenceFrame. Samples and axes may have 3 components."""
    if not rm.samples:
        raise EncodeError("root motion needs at least one sample")

    def vec4(v, what):
        try:
            v = tuple(v)
        except TypeError:
            raise EncodeError("%s must be 3 or 4 numbers, got %r" % (what, v)) from None
        if len(v) not in (3, 4):
            raise EncodeError("%s must have 3 or 4 numbers, got %d" % (what, len(v)))
        return tuple(_finite(c, what) for c in v) + ((0.0,) if len(v) == 3 else ())

    samples = [vec4(s, "root motion sample %d" % i) for i, s in enumerate(rm.samples)]
    dur = duration if rm.duration is None else _finite(rm.duration, "root motion duration")
    if dur < 0.0:
        raise EncodeError("root motion duration must not be negative, got %r" % (dur,))
    ft = rm.frame_type
    if isinstance(ft, bool) or not isinstance(ft, numbers.Integral) or ft not in REFERENCE_FRAME_TYPES:
        raise EncodeError("root motion frame_type must be 0 (unknown), 1 (default) or 2 (parametric), got %r; "
                          "every vanilla file stores 0" % (ft,))
    return ReferenceFrame(vec4(rm.up, "root motion up"), vec4(rm.forward, "root motion forward"), dur,
                          samples, int(ft))


# hkaAnimatedReferenceFrame::hkaReferenceFrameTypeEnum: UNKNOWN, DEFAULT, PARAMETRIC.
REFERENCE_FRAME_TYPES = (0, 1, 2)


def build_file(clip, encoding="spline", spline_options=None, user_tag=0, annotation_times=None):
    """Clip to an HkxFile ready for write_file. Returns (HkxFile, EncodeReport or None).

    encoding is "spline", "lossless" or "interleaved". Objects are laid out in the vanilla
    order: root, container, animation, reference frame, binding, resource data, sync offset.

    annotation_times overrides ``clip.annotation_times``: "clamp" (HCT: move times into
    [0, duration]), "keep" (write as given) or "error" (refuse a time outside the clip).

    Everything the file cannot hold raises EncodeError: text outside Latin-1 or with a NUL,
    NaN or infinite numbers, annotation lists for tracks that do not exist, a blend hint other
    than 0, 1 or 2, malformed root motion samples."""
    a = clip.animation
    if encoding not in ENCODINGS:
        raise EncodeError("encoding must be one of %s" % ", ".join(ENCODINGS))
    mode = annotation_times or clip.annotation_times
    if mode not in ANNOTATION_TIME_MODES:
        raise EncodeError("annotation_times must be one of %s" % ", ".join(ANNOTATION_TIME_MODES))
    if a.num_frames < 1 or a.num_tracks < 1:
        raise EncodeError("the clip has no frames or no tracks")
    if len(a.track_to_bone) != a.num_tracks:
        raise EncodeError("track_to_bone needs one bone index per track")
    if any(isinstance(b, bool) or not isinstance(b, int) or not -32768 <= b <= 32767 for b in a.track_to_bone):
        raise EncodeError("bone indices must be whole numbers that fit int16")
    if isinstance(a.blend_hint, bool) or not isinstance(a.blend_hint, numbers.Integral) or a.blend_hint not in (0, 1, 2):
        raise EncodeError("blend_hint must be 0 (NORMAL), 1 (ADDITIVE_DEPRECATED) or 2 (ADDITIVE), got %r" % (a.blend_hint,))
    _finite(a.duration, "duration")
    if a.duration < 0.0:
        raise EncodeError("duration must not be negative")
    skeleton_name = _text(a.skeleton_name, "skeleton_name", allow_none=True)
    container_name = _text(clip.container_name, "container_name")
    tracks = _annotation_tracks(clip, mode)
    frame = _reference_frame(a.root_motion, a.duration) if a.root_motion is not None else None
    slots = list(a.float_to_slot or [])
    if a.num_float_tracks and len(slots) not in (0, a.num_float_tracks):
        raise EncodeError("float_to_slot needs one slot index per float track")
    if any(isinstance(b, bool) or not isinstance(b, int) or not -32768 <= b <= 32767
           for b in slots + list(a.partition_indices or [])):
        raise EncodeError("float slot and partition indices must be whole numbers that fit int16")
    sync = None
    if clip.sync_offset is not None:
        try:
            sync = tuple(_finite(v, "sync_offset element") for v in clip.sync_offset)
        except TypeError:
            sync = ()
        if len(sync) != 16:
            raise EncodeError("sync_offset must be the 16 stored floats; build it with sync_offset_from_matrix")
    for name, cls, obj in clip.extra_variants:
        _text(name, "extra variant name")
        _text(cls, "extra variant class name")
        if obj is not None and not (isinstance(obj, (MemoryResourceContainer, SimpleLocalFrame))
                                    or (isinstance(obj, OpaqueObject) and not obj.glob)):
            raise EncodeError("extra variant %r (%s) points at other objects and cannot be carried in a Clip; "
                              "edit the file with read_file and write_file instead" % (name, cls))
    report = None
    floats = a.float_frames if a.num_float_tracks else None
    if encoding == "spline":
        an, report = spline.encode(a.frames, a.duration, floats, spline_options)
    elif encoding == "lossless":
        an = lossless.encode(a.frames, a.duration, floats)
    else:
        an = interleaved.encode(a.frames, a.duration, floats)
    an.annotation_tracks = tracks
    objs = []
    cont = AnimationContainer()
    root = RootLevelContainer([NamedVariant(container_name, "hkaAnimationContainer", cont)])
    objs += [root, cont, an]
    if frame is not None:
        an.extracted_motion = frame
        objs.append(frame)
    b = AnimationBinding()
    b.skeleton_name = skeleton_name
    b.animation = an
    hide = (clip.prune_identity_binding and a.is_identity_binding) or bool(a.partition_indices)
    b.track_to_bone = [] if hide else list(a.track_to_bone)
    if a.num_float_tracks:
        b.float_to_slot = [] if clip.prune_identity_binding and slots == list(range(len(slots))) else slots
    b.partition_indices = list(a.partition_indices or [])
    b.blend_hint = a.blend_hint
    cont.animations, cont.bindings = [an], [b]
    objs.append(b)
    if clip.resource_data:
        rc = MemoryResourceContainer("")
        root.variants.append(NamedVariant(_text(clip.resource_data_name, "resource_data_name"), rc.class_name, rc))
        objs.append(rc)
    if sync is not None:
        lf = SimpleLocalFrame(sync)
        root.variants.append(NamedVariant(_text(clip.sync_offset_name, "sync_offset_name"), lf.class_name, lf))
        objs.append(lf)
    hkx = HkxFile()
    for name, cls, obj in clip.extra_variants:
        root.variants.append(NamedVariant(name, cls, obj))
        if obj is not None:
            objs.append(obj)
            if isinstance(obj, OpaqueObject):
                hkx.signatures[obj.class_name] = obj.signature
    hkx.objects = objs
    hkx.header = {"user_tag": user_tag}
    return hkx, report


def save_bytes(clip, encoding="spline", spline_options=None, user_tag=0, annotation_times=None):
    """Clip to packfile bytes."""
    return write_file(build_file(clip, encoding, spline_options, user_tag, annotation_times)[0])


def save(clip, path, encoding="spline", spline_options=None, user_tag=0, annotation_times=None):
    """Write a clip to a file. Returns the EncodeReport for spline output, else None."""
    hkx, report = build_file(clip, encoding, spline_options, user_tag, annotation_times)
    data = write_file(hkx)
    with open(path, "wb") as fh:
        fh.write(data)
    return report


def convert(clip, encoding=None, fps=None, spline_options=None, retime_only=False):
    """Re-encode a clip: another class, another frame rate, other compression options.
    Returns packfile bytes. fps resamples unless retime_only is set."""
    from dataclasses import replace
    from . import ops
    if fps is not None and abs(fps - clip.animation.fps) > 1e-9:
        anim = ops.retime(clip.animation, fps) if retime_only else ops.resample(clip.animation, fps)
        clip = replace(clip, animation=anim)
    enc = encoding or {v: k for k, v in CLASS_OF_ENCODING.items()}.get(clip.animation.source_class, "spline")
    return save_bytes(clip, enc, spline_options)


# --------------------------------------------------------------------------- compare and check

def diff(a, b, skeleton=None):
    """Compare two clips frame by frame. Returns a dict with the worst and mean translation
    error (units), rotation error (degrees) and scale error, plus one row per track. Clips with
    the same duration and different frame counts are compared after resampling b."""
    A = a.animation if isinstance(a, Clip) else a
    B = b.animation if isinstance(b, Clip) else b
    if A.num_tracks != B.num_tracks:
        raise HkxError("clips have %d and %d tracks" % (A.num_tracks, B.num_tracks))
    if A.num_frames != B.num_frames:
        if abs(A.duration - B.duration) > 1e-4 * max(1.0, A.duration):
            raise HkxError("clips have %d and %d frames and different durations" % (A.num_frames, B.num_frames))
        from . import ops
        B = ops.resample(B, A.fps)
        if A.num_frames != B.num_frames:
            raise HkxError("clips cannot be aligned frame for frame")
    rows = []
    wt = wr = ws = st = sr = 0.0
    count = 0
    for t in range(A.num_tracks):
        et = er = es = 0.0
        for fa, fb in zip(A.frames, B.frames):
            (ta, qa, sa), (tb, qb, sb) = fa[t], fb[t]
            dt = math.sqrt(sum((x - y) ** 2 for x, y in zip(ta, tb)))
            dr = qangle_degrees(qa, qb)
            et, er = max(et, dt), max(er, dr)
            es = max(es, max(abs(x - y) for x, y in zip(sa, sb)))
            st += dt
            sr += dr
            count += 1
        bone = A.track_to_bone[t]
        name = skeleton.bones[bone] if skeleton is not None and 0 <= bone < len(skeleton.bones) else "bone %d" % bone
        rows.append({"track": t, "bone": bone, "name": name, "translation": et, "rotation_degrees": er, "scale": es})
        wt, wr, ws = max(wt, et), max(wr, er), max(ws, es)
    return {"max_translation": wt, "max_rotation_degrees": wr, "max_scale": ws,
            "mean_translation": st / count if count else 0.0, "mean_rotation_degrees": sr / count if count else 0.0,
            "tracks": rows, "frames": A.num_frames,
            "same_binding": list(A.track_to_bone) == list(B.track_to_bone),
            "same_blend_hint": A.blend_hint == B.blend_hint}


def verify(path_or_bytes, notes=None):
    """Structural self check of an animation file. Returns a list of problems, empty when the
    file follows every layout rule this package knows and decodes to finite values.

    Things that real files do and the game plays are not problems. Pass a list as ``notes`` to
    collect them: annotations stored out of time order (16 vanilla clips in a sample of 1,500)
    and annotation times outside [0, duration]."""
    if notes is None:
        notes = []
    try:
        if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
            data = bytes(path_or_bytes)
            hkx = read_file(data)
        else:
            with open(path_or_bytes, "rb") as fh:
                data = fh.read()
            hkx = read_file(data, os.fspath(path_or_bytes))
    except HkxError as exc:
        return ["%s: %s" % (type(exc).__name__, exc)]
    problems = list(hkx.notes)
    if hkx.unexplained_fixups:
        problems.append("%d fixups are not explained by the object layouts" % hkx.unexplained_fixups)
    if write_file(hkx) != data:
        problems.append("the file does not rewrite byte for byte")
    cont = hkx.container
    if cont is None:
        return problems + ["no hkaAnimationContainer"]
    for sk in cont.skeletons:
        if isinstance(sk, SkeletonObject) and not (len(sk.bones) == len(sk.parents) == len(sk.reference_pose)):
            problems.append("skeleton arrays have different lengths")
    for an in cont.animations:
        if isinstance(an, OpaqueObject):
            problems.append("unsupported animation class %s" % an.class_name)
            continue
        nt = an.num_transform_tracks
        if len(an.annotation_tracks) != nt:
            problems.append("%d annotation tracks for %d transform tracks" % (len(an.annotation_tracks), nt))
        for tr in an.annotation_tracks:
            times = [t for t, _ in tr.annotations]
            if any(not math.isfinite(t) for t in times):
                problems.append("an annotation time is not a finite number")
                break
            if any(x is None for _, x in tr.annotations):
                problems.append("an annotation has no text")
                break
            if times != sorted(times):
                notes.append("annotations are not sorted by time")
            if any(t < -1e-6 or t > an.duration + 1e-3 for t in times):
                notes.append("an annotation lies outside the clip duration")
        b = next((x for x in cont.bindings if isinstance(x, AnimationBinding) and x.animation is an), None)
        if b is None:
            problems.append("animation has no binding")
        else:
            if len(b.track_to_bone) not in (0, nt):
                problems.append("binding has %d track indices for %d tracks" % (len(b.track_to_bone), nt))
            if len(b.float_to_slot) not in (0, an.num_float_tracks):
                problems.append("binding float index count differs from the float track count")
            if b.blend_hint not in (0, 1, 2):
                problems.append("blend hint %d" % b.blend_hint)
        try:
            if isinstance(an, SplineAnimation):
                if an.type != 3:
                    problems.append("spline animation with type %d" % an.type)
                blocks = spline.parse_blocks(an)
                offs = list(an.block_offsets) + [len(an.data)]
                for i, blk in enumerate(blocks):
                    end = blk.float_end if blk.float_end is not None else blk.transform_end
                    gap = offs[i + 1] - ((end + 15) & ~15)
                    if gap != 0 and not (gap == 16 and i == len(blocks) - 1):
                        problems.append("block %d ends %d bytes before the next block" % (i, gap))
                    if any(an.data[end:offs[i + 1]]):
                        problems.append("block %d has non-zero padding" % i)
                fd = an.frame_duration
                if abs(an.duration - (an.num_frames - 1) * fd) > 1e-4 * max(1.0, an.duration):
                    problems.append("duration %.6f is not (frames - 1) * frameDuration %.6f" % (an.duration, (an.num_frames - 1) * fd))
                if abs(an.block_inverse_duration * an.block_duration - 1.0) > 1e-4:
                    problems.append("block duration fields are inconsistent")
                frames, _ = spline.decode(an, blocks)
            else:
                frames, _ = decode_animation_object(an)
                if isinstance(an, LosslessAnimation) and an.type != 0:
                    problems.append("lossless animation with type %d" % an.type)
        except HkxError as exc:
            problems.append("decode failed: %s" % exc)
            continue
        bad = worst = 0
        for row in frames:
            for T, R, S in row:
                if not all(math.isfinite(x) for x in T + R + S):
                    bad += 1
                else:
                    worst = max(worst, abs(1.0 - math.sqrt(sum(c * c for c in R))))
        if bad:
            problems.append("%d decoded transforms hold a non-finite value" % bad)
        if worst > 0.02:
            problems.append("a quaternion is %.4f off unit length" % worst)
        em = an.extracted_motion
        if isinstance(em, ReferenceFrame):
            if abs(em.duration - an.duration) > 1e-5 * max(1.0, an.duration):
                problems.append("reference frame duration differs from the animation")
            if not em.samples:
                problems.append("reference frame has no samples")
    return problems
