"""Object graph of an animation packfile: one Python class per Havok class, with the
byte layout of each (read and write).

This layer keeps every stored field as it is on disk, so ``write_file(read_file(x)) == x``
for vanilla files. Meaning (decoded frames, clips) lives in the codec modules and ``model``.
Objects of classes this package does not model (physics, ragdoll, cloth) are carried as
opaque byte spans with their fixups, so files that mix them with a skeleton still round trip.
"""
import bisect
import struct

from .errors import CorruptFileError, HkxError, TruncatedFileError
from .packfile import DataWriter, PackfileReader, assemble

ANIMATION_TYPE_NAMES = {0: "UNKNOWN", 1: "INTERLEAVED", 2: "MIRRORED", 3: "SPLINE",
                        4: "QUANTIZED", 5: "PREDICTIVE", 6: "REFERENCE_POSE"}
BLEND_HINT_NAMES = {0: "NORMAL", 1: "ADDITIVE_DEPRECATED", 2: "ADDITIVE"}


class HkObject:
    class_name = ""


class NamedVariant:
    __slots__ = ("name", "class_name", "obj")

    def __init__(self, name, class_name, obj):
        self.name, self.class_name, self.obj = name, class_name, obj


class RootLevelContainer(HkObject):
    class_name = "hkRootLevelContainer"

    def __init__(self, variants=None):
        self.variants = variants or []


class AnimationContainer(HkObject):
    class_name = "hkaAnimationContainer"
    ARRAYS = (("skeletons", 0x10), ("animations", 0x20), ("bindings", 0x30),
              ("attachments", 0x40), ("skins", 0x50))

    def __init__(self):
        self.skeletons, self.animations, self.bindings = [], [], []
        self.attachments, self.skins = [], []


class MemoryResourceContainer(HkObject):
    """The empty "Resource Data" container most vanilla clips carry."""
    class_name = "hkMemoryResourceContainer"

    def __init__(self, name=""):
        self.name = name


class SimpleLocalFrame(HkObject):
    """hkSimpleLocalFrame without children: the "SyncAnimOffset" of paired clips.

    transform is the hkTransform as stored: rotation column 0, column 1, column 2, then the
    translation, four floats each. The fourth float of each group is 0 in vanilla (222 of 240
    paired files; 17 have a -0.0 and one has 1.0 on the translation)."""
    class_name = "hkSimpleLocalFrame"

    def __init__(self, transform=None, name=None):
        self.transform = tuple(transform) if transform else (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self.name = name


class ReferenceFrame(HkObject):
    class_name = "hkaDefaultAnimatedReferenceFrame"

    def __init__(self, up=(0.0, 0.0, 1.0, 0.0), forward=(0.0, 1.0, 0.0, 0.0), duration=0.0, samples=None, frame_type=0):
        self.frame_type = frame_type
        self.up, self.forward = tuple(up), tuple(forward)
        self.duration = duration
        self.samples = samples or []


class AnimationBinding(HkObject):
    class_name = "hkaAnimationBinding"

    def __init__(self):
        self.skeleton_name = "Root"
        self.animation = None
        self.track_to_bone = []
        self.float_to_slot = []
        self.partition_indices = []
        self.blend_hint = 0


class AnnotationTrack:
    __slots__ = ("name", "annotations")

    def __init__(self, name="", annotations=None):
        self.name = name
        self.annotations = annotations or []      # (time seconds, text)


class AnimationObject(HkObject):
    """hkaAnimation base fields shared by the three animation classes."""
    body_size = 0x38

    def __init__(self):
        self.type = 0
        self.duration = 0.0
        self.num_transform_tracks = 0
        self.num_float_tracks = 0
        self.extracted_motion = None
        self.annotation_tracks = []


class SplineAnimation(AnimationObject):
    class_name = "hkaSplineCompressedAnimation"
    body_size = 0xB0

    def __init__(self):
        super().__init__()
        self.type = 3
        self.num_frames = 0
        self.num_blocks = 0
        self.max_frames_per_block = 256
        self.mask_and_quantization_size = 0
        self.block_duration = 0.0
        self.block_inverse_duration = 0.0
        self.frame_duration = 0.0
        self.block_offsets = []
        self.float_block_offsets = []
        self.transform_offsets = []
        self.float_offsets = []
        self.data = b""
        self.endian = 0


class LosslessAnimation(AnimationObject):
    class_name = "hkaLosslessCompressedAnimation"
    body_size = 0xE0
    # name, body offset, struct code, values per element
    ARRAYS = (("dynamic_translations", 0x38, "f", 1), ("static_translations", 0x48, "f", 1),
              ("translation_types", 0x58, "H", 4), ("dynamic_rotations", 0x68, "f", 4),
              ("static_rotations", 0x78, "f", 4), ("rotation_types", 0x88, "H", 1),
              ("dynamic_scales", 0x98, "f", 1), ("static_scales", 0xA8, "f", 1),
              ("scale_types", 0xB8, "H", 4), ("floats", 0xC8, "f", 1))

    def __init__(self):
        super().__init__()
        self.type = 0
        for name, _, _, _ in self.ARRAYS:
            setattr(self, name, ())
        self.num_frames = 0


class InterleavedAnimation(AnimationObject):
    class_name = "hkaInterleavedUncompressedAnimation"
    body_size = 0x58

    def __init__(self):
        super().__init__()
        self.type = 1
        self.transforms = ()     # 12 floats per transform, frame major
        self.floats = ()


class SkeletonObject(HkObject):
    class_name = "hkaSkeleton"

    def __init__(self):
        self.name = "Root"
        self.parents = []
        self.bones = []
        self.lock_translation = []
        self.reference_pose = []          # 12 floats per bone
        self.reference_floats = []
        self.float_slots = []
        self.local_frames = []            # (object, bone index)
        self.partitions = []              # (name, start bone, bone count)


class OpaqueObject(HkObject):
    """An object of a class this package does not model, kept as bytes plus fixups."""

    def __init__(self, class_name, data, local, glob):
        self.class_name = class_name
        self.signature = 0
        self.data = data
        self.local = local       # (source, target), relative to the object start
        self.glob = glob         # (source relative, target object, offset inside target)


class HkxFile:
    """A parsed packfile: objects in file order. objects[0] is the root container."""

    def __init__(self):
        self.objects = []
        self.signatures = {}
        self.header = {}
        self.notes = []
        self.unexplained_fixups = 0
        self.path = ""
        self.global_order = []       # (object, offset in object) of each global fixup as read

    @property
    def root(self):
        return self.objects[0]

    def find(self, cls):
        return [o for o in self.objects if isinstance(o, cls)]

    def variant(self, class_name):
        for v in self.root.variants:
            if v.class_name == class_name:
                return v.obj
        return None

    @property
    def container(self):
        c = self.find(AnimationContainer)
        return c[0] if c else None


# --------------------------------------------------------------------------- reading

def _read_annotation_tracks(pf, o):
    t, n = pf.array(o + 0x28, 0x18)
    tracks = []
    for i in range(n):
        e = t + 0x18 * i
        at, cnt = pf.array(e + 8, 0x10)
        tracks.append(AnnotationTrack(pf.cstr(e), [(pf.f32(at + 0x10 * j), pf.cstr(at + 0x10 * j + 8)) for j in range(cnt)]))
    return tracks


def _read_animation_base(pf, o, an, resolve):
    an.type, an.duration, an.num_transform_tracks, an.num_float_tracks = pf.unpack(o + 0x10, "<ifii")
    an.extracted_motion = resolve(pf.ptr(o + 0x20))
    an.annotation_tracks = _read_annotation_tracks(pf, o)
    if an.num_transform_tracks < 0 or an.num_float_tracks < 0:
        raise CorruptFileError("%snegative track count" % pf.where())


def _read_spline(pf, o, an, resolve):
    _read_animation_base(pf, o, an, resolve)
    (an.num_frames, an.num_blocks, an.max_frames_per_block, an.mask_and_quantization_size,
     an.block_duration, an.block_inverse_duration, an.frame_duration) = pf.unpack(o + 0x38, "<4i3f")
    for name, off in (("block_offsets", 0x58), ("float_block_offsets", 0x68), ("transform_offsets", 0x78), ("float_offsets", 0x88)):
        t, n = pf.array(o + off, 4)
        setattr(an, name, list(pf.unpack(t, "<%dI" % n)) if n else [])
    t, n = pf.array(o + 0x98, 1)
    an.data = pf.raw(t, n) if n else b""
    an.endian = pf.i32(o + 0xA8)
    if pf.u32(o + 0x54) or pf.u32(o + 0xAC):
        pf.notes.append("spline animation padding is not zero")


def _read_lossless(pf, o, an, resolve):
    _read_animation_base(pf, o, an, resolve)
    for name, off, code, mult in LosslessAnimation.ARRAYS:
        t, n = pf.array(o + off, mult * struct.calcsize(code))
        setattr(an, name, pf.unpack(t, "<%d%s" % (n * mult, code)) if n else ())
    an.num_frames = pf.i32(o + 0xD8)
    if pf.u32(o + 0xDC):
        pf.notes.append("lossless animation padding is not zero")


def _read_interleaved(pf, o, an, resolve):
    _read_animation_base(pf, o, an, resolve)
    t, n = pf.array(o + 0x38, 0x30)
    an.transforms = pf.unpack(t, "<%df" % (12 * n)) if n else ()
    t, n = pf.array(o + 0x48, 4)
    an.floats = pf.unpack(t, "<%df" % n) if n else ()


def _read_root(pf, o, obj, resolve):
    t, n = pf.array(o, 0x18)
    for i in range(n):
        e = t + 0x18 * i
        obj.variants.append(NamedVariant(pf.cstr(e), pf.cstr(e + 8), resolve(pf.ptr(e + 0x10))))


def _read_container(pf, o, obj, resolve):
    for name, off in AnimationContainer.ARRAYS:
        t, n = pf.array(o + off, 8)
        setattr(obj, name, [resolve(pf.ptr(t + 8 * i)) for i in range(n)])


def _read_binding(pf, o, obj, resolve):
    obj.skeleton_name = pf.cstr(o + 0x10)
    obj.animation = resolve(pf.ptr(o + 0x18))
    for name, off in (("track_to_bone", 0x20), ("float_to_slot", 0x30), ("partition_indices", 0x40)):
        t, n = pf.array(o + off, 2)
        setattr(obj, name, list(pf.unpack(t, "<%dh" % n)) if n else [])
    obj.blend_hint = pf.i8(o + 0x50)


def _read_reference_frame(pf, o, obj, resolve):
    obj.frame_type = pf.i8(o + 0x10)
    obj.up = pf.unpack(o + 0x20, "<4f")
    obj.forward = pf.unpack(o + 0x30, "<4f")
    obj.duration = pf.f32(o + 0x40)
    t, n = pf.array(o + 0x48, 16)
    obj.samples = [pf.unpack(t + 16 * i, "<4f") for i in range(n)]


def _read_skeleton(pf, o, obj, resolve):
    obj.name = pf.cstr(o + 0x10)
    t, n = pf.array(o + 0x18, 2)
    obj.parents = list(pf.unpack(t, "<%dh" % n)) if n else []
    t, n = pf.array(o + 0x28, 0x10)
    obj.bones = [pf.cstr(t + 0x10 * i) for i in range(n)]
    obj.lock_translation = [pf.u8(t + 0x10 * i + 8) for i in range(n)]
    t, n = pf.array(o + 0x38, 0x30)
    obj.reference_pose = [pf.unpack(t + 0x30 * i, "<12f") for i in range(n)]
    t, n = pf.array(o + 0x48, 4)
    obj.reference_floats = list(pf.unpack(t, "<%df" % n)) if n else []
    t, n = pf.array(o + 0x58, 8)
    obj.float_slots = [pf.cstr(t + 8 * i) for i in range(n)]
    t, n = pf.array(o + 0x68, 0x10)
    obj.local_frames = [(resolve(pf.ptr(t + 0x10 * i)), pf.i16(t + 0x10 * i + 8)) for i in range(n)]
    t, n = pf.array(o + 0x78, 0x10)
    obj.partitions = [(pf.cstr(t + 0x10 * i), pf.i16(t + 0x10 * i + 8), pf.i16(t + 0x10 * i + 10)) for i in range(n)]


class _NotPlain(Exception):
    """A modelled class used in a way the typed form does not cover; keep it opaque."""


def _read_resource_container(pf, o, obj, resolve):
    obj.name = pf.cstr(o + 0x10)
    if o + 0x18 in pf.local or o + 0x18 in pf.glob or pf.i32(o + 0x28) or pf.i32(o + 0x38):
        raise _NotPlain()
    pf.array(o + 0x20, 8)
    pf.array(o + 0x30, 8)


def _read_local_frame(pf, o, obj, resolve):
    if pf.i32(o + 0x58) or any((o + k) in pf.local or (o + k) in pf.glob for k in (0x60, 0x68)):
        raise _NotPlain()
    obj.transform = pf.unpack(o + 0x10, "<16f")
    pf.array(o + 0x50, 8)
    obj.name = pf.cstr(o + 0x70)


_TYPED = {
    "hkRootLevelContainer": (RootLevelContainer, _read_root, 0x10),
    "hkaAnimationContainer": (AnimationContainer, _read_container, 0x60),
    "hkaAnimationBinding": (AnimationBinding, _read_binding, 0x58),
    "hkaDefaultAnimatedReferenceFrame": (ReferenceFrame, _read_reference_frame, 0x60),
    "hkaSplineCompressedAnimation": (SplineAnimation, _read_spline, 0xB0),
    "hkaLosslessCompressedAnimation": (LosslessAnimation, _read_lossless, 0xE0),
    "hkaInterleavedUncompressedAnimation": (InterleavedAnimation, _read_interleaved, 0x58),
    "hkaSkeleton": (SkeletonObject, _read_skeleton, 0x88),
    "hkMemoryResourceContainer": (MemoryResourceContainer, _read_resource_container, 0x40),
    "hkSimpleLocalFrame": (SimpleLocalFrame, _read_local_frame, 0x80),
}


def read_file(data, path=""):
    """Parse packfile bytes into an HkxFile. Raises an HkxError subclass on bad input."""
    pf = PackfileReader(data, path)
    try:
        return _read_objects(pf, path)
    except HkxError:
        raise
    except (struct.error, IndexError, ValueError, KeyError, OverflowError, MemoryError) as exc:
        raise TruncatedFileError("%sobject data is truncated or damaged (%s: %s)"
                                 % (pf.where(), type(exc).__name__, exc)) from None


def _read_objects(pf, path):
    out = HkxFile()
    out.path = path
    out.signatures = {name: sig for name, sig in pf.class_order}
    out.header = {"user_tag": pf.user_tag, "flags": pf.flags, "max_predicate": pf.max_predicate,
                  "header_extra": pf.header_extra, "version_tail": pf.version_tail,
                  "class_order": [name for name, _ in pf.class_order]}
    starts = [off for off, _, _ in pf.virtual]
    if starts != sorted(starts) or len(set(starts)) != len(starts) or not starts or starts[0] != pf.contents_offset:
        raise CorruptFileError("%svirtual fixups are not in object order starting at the root" % pf.where())
    ends = starts[1:] + [pf.data_size]
    shells = {}
    for off, name, _ in pf.virtual:
        shells[off] = _TYPED[name][0]() if name in _TYPED else None

    def resolve(target):
        if target is None:
            return None
        if target not in shells:
            raise CorruptFileError("%spointer to data offset 0x%X, which is not an object start" % (pf.where(), target))
        if shells[target] is None:
            shells[target] = OpaqueObject(pf.objects[target], b"", [], [])
        return shells[target]

    opaque = []
    for (off, name, _), end in zip(pf.virtual, ends):
        obj = shells[off]
        if obj is not None and not isinstance(obj, OpaqueObject):
            if end - off < _TYPED[name][2]:
                raise TruncatedFileError("%s%s at data offset 0x%X is cut off" % (pf.where(), name, off))
            used_before = set(pf.used)
            try:
                _TYPED[name][1](pf, off, obj, resolve)
                continue
            except _NotPlain:
                # Other objects may already point at this instance, so turn it opaque in place.
                pf.used = used_before
                obj.__dict__.clear()
                obj.__class__ = OpaqueObject
                obj.local, obj.glob = [], []
        opaque.append((off, end, resolve(off)))
    for off, end, obj in opaque:
        obj.class_name = pf.objects[off]
        obj.signature = out.signatures.get(obj.class_name, 0)
        obj.data = pf.raw(off, end - off)
        obj.local = [(s - off, d - off) for s, d in pf.local_order if off <= s < end]
        if any(not (0 <= d <= end - off) for _, d in obj.local):
            raise CorruptFileError("%slocal fixup leaves its object at 0x%X" % (pf.where(), off))
        for s in sorted(k for k in pf.glob if off <= k < end):
            d = pf.glob[s]
            i = bisect.bisect_right(starts, d) - 1
            obj.glob.append((s - off, resolve(starts[i]), d - starts[i]))
    out.objects = [shells[off] for off in starts]
    spare = 0
    for src in list(pf.local) + list(pf.glob):
        if src not in pf.used:
            i = bisect.bisect_right(starts, src) - 1
            if i >= 0 and not isinstance(out.objects[i], OpaqueObject):
                spare += 1
    out.unexplained_fixups = spare
    if pf.glob_order != sorted(pf.glob_order):
        for src in pf.glob_order:
            i = bisect.bisect_right(starts, src) - 1
            out.global_order.append((out.objects[i], src - starts[i]))
    out.notes = list(pf.notes)
    return out


def load_file(path):
    with open(path, "rb") as fh:
        return read_file(fh.read(), str(path))


# --------------------------------------------------------------------------- writing

def _write_annotation_tracks(w, o, tracks):
    t = w.array(o + 0x28, b"\0" * (0x18 * len(tracks)), len(tracks))
    for i, tr in enumerate(tracks):
        e = t + 0x18 * i
        w.string(e, tr.name)
        a = w.array(e + 8, b"\0" * (0x10 * len(tr.annotations)), len(tr.annotations))
        for j, (time, _) in enumerate(tr.annotations):
            w.put(a + 0x10 * j, "<f", time)
        for j, (_, text) in enumerate(tr.annotations):
            w.string(a + 0x10 * j + 8, text)


def _write_animation(w, an):
    o = w.obj(id(an), an.class_name, an.body_size)
    w.put(o + 0x10, "<ifii", an.type, an.duration, an.num_transform_tracks, an.num_float_tracks)
    if an.extracted_motion is not None:
        w.pointer(o + 0x20, id(an.extracted_motion))
    _write_annotation_tracks(w, o, an.annotation_tracks)
    if isinstance(an, SplineAnimation):
        w.put(o + 0x38, "<4i3f", an.num_frames, an.num_blocks, an.max_frames_per_block, an.mask_and_quantization_size,
              an.block_duration, an.block_inverse_duration, an.frame_duration)
        for name, off in (("block_offsets", 0x58), ("float_block_offsets", 0x68), ("transform_offsets", 0x78), ("float_offsets", 0x88)):
            v = getattr(an, name)
            w.array(o + off, struct.pack("<%dI" % len(v), *v), len(v))
        w.array(o + 0x98, an.data, len(an.data))
        w.put(o + 0xA8, "<i", an.endian)
    elif isinstance(an, LosslessAnimation):
        for name, off, code, mult in LosslessAnimation.ARRAYS:
            v = getattr(an, name)
            w.array(o + off, struct.pack("<%d%s" % (len(v), code), *v), len(v) // mult)
        w.put(o + 0xD8, "<i", an.num_frames)
    else:
        w.array(o + 0x38, struct.pack("<%df" % len(an.transforms), *an.transforms), len(an.transforms) // 12)
        w.array(o + 0x48, struct.pack("<%df" % len(an.floats), *an.floats), len(an.floats))


def _write_object(w, obj):
    if isinstance(obj, OpaqueObject):
        w.pad(16)
        o = len(w.buf)
        w.placed[id(obj)] = o
        w.virtual.append((o, obj.class_name))
        w.buf += obj.data
        w.local += [(o + s, o + d) for s, d in obj.local]
        for s, target, delta in obj.glob:
            w.pointer(o + s, id(target), delta)
    elif isinstance(obj, RootLevelContainer):
        o = w.obj(id(obj), obj.class_name, 0x10)
        t = w.array(o, b"\0" * (0x18 * len(obj.variants)), len(obj.variants))
        for i, v in enumerate(obj.variants):
            w.string(t + 0x18 * i, v.name)
            w.string(t + 0x18 * i + 8, v.class_name)
            w.pointer(t + 0x18 * i + 0x10, id(v.obj) if v.obj is not None else None)
    elif isinstance(obj, AnimationContainer):
        o = w.obj(id(obj), obj.class_name, 0x60)
        for name, off in AnimationContainer.ARRAYS:
            items = getattr(obj, name)
            t = w.array(o + off, b"\0" * (8 * len(items)), len(items))
            for i, it in enumerate(items):
                w.pointer(t + 8 * i, id(it) if it is not None else None)
    elif isinstance(obj, AnimationObject):
        _write_animation(w, obj)
    elif isinstance(obj, ReferenceFrame):
        o = w.obj(id(obj), obj.class_name, 0x60)
        w.put(o + 0x10, "<b", obj.frame_type)
        w.put(o + 0x20, "<9f", *(tuple(obj.up) + tuple(obj.forward) + (obj.duration,)))
        flat = [c for s in obj.samples for c in s]
        w.array(o + 0x48, struct.pack("<%df" % len(flat), *flat), len(obj.samples))
    elif isinstance(obj, AnimationBinding):
        o = w.obj(id(obj), obj.class_name, 0x58)
        w.string(o + 0x10, obj.skeleton_name)
        w.pointer(o + 0x18, id(obj.animation) if obj.animation is not None else None)
        for name, off in (("track_to_bone", 0x20), ("float_to_slot", 0x30), ("partition_indices", 0x40)):
            v = getattr(obj, name)
            w.array(o + off, struct.pack("<%dh" % len(v), *v), len(v))
        w.put(o + 0x50, "<b", obj.blend_hint)
    elif isinstance(obj, MemoryResourceContainer):
        o = w.obj(id(obj), obj.class_name, 0x40)
        w.put(o + 0x28, "<iI", 0, 0x80000000)
        w.put(o + 0x38, "<iI", 0, 0x80000000)
        w.string(o + 0x10, obj.name)
    elif isinstance(obj, SimpleLocalFrame):
        o = w.obj(id(obj), obj.class_name, 0x80)
        w.put(o + 0x10, "<16f", *obj.transform)
        w.put(o + 0x58, "<iI", 0, 0x80000000)
        w.string(o + 0x70, obj.name)
    elif isinstance(obj, SkeletonObject):
        o = w.obj(id(obj), obj.class_name, 0x88)
        w.string(o + 0x10, obj.name)
        w.array(o + 0x18, struct.pack("<%dh" % len(obj.parents), *obj.parents), len(obj.parents))
        t = w.array(o + 0x28, b"\0" * (0x10 * len(obj.bones)), len(obj.bones))
        for i, lock in enumerate(obj.lock_translation):
            w.put(t + 0x10 * i + 8, "<B", lock)
        for i, name in enumerate(obj.bones):
            w.string(t + 0x10 * i, name)
        flat = [c for tr in obj.reference_pose for c in tr]
        w.array(o + 0x38, struct.pack("<%df" % len(flat), *flat), len(obj.reference_pose))
        w.array(o + 0x48, struct.pack("<%df" % len(obj.reference_floats), *obj.reference_floats), len(obj.reference_floats))
        t = w.array(o + 0x58, b"\0" * (8 * len(obj.float_slots)), len(obj.float_slots))
        for i, name in enumerate(obj.float_slots):
            w.string(t + 8 * i, name)
        t = w.array(o + 0x68, b"\0" * (0x10 * len(obj.local_frames)), len(obj.local_frames))
        for i, (frame, bone) in enumerate(obj.local_frames):
            w.pointer(t + 0x10 * i, id(frame) if frame is not None else None)
            w.put(t + 0x10 * i + 8, "<h", bone)
        t = w.array(o + 0x78, b"\0" * (0x10 * len(obj.partitions)), len(obj.partitions))
        for i, (_, start, count) in enumerate(obj.partitions):
            w.put(t + 0x10 * i + 8, "<hh", start, count)
        for i, (name, _, _) in enumerate(obj.partitions):
            w.string(t + 0x10 * i, name)
    else:
        raise CorruptFileError("cannot write object of type %s" % type(obj).__name__)


def write_file(hkx):
    """Serialise an HkxFile. Objects are written in list order; objects[0] must be the root."""
    if not hkx.objects or not isinstance(hkx.objects[0], RootLevelContainer):
        raise CorruptFileError("the first object must be the hkRootLevelContainer")
    w = DataWriter()
    for obj in hkx.objects:
        _write_object(w, obj)
    try:
        rank = {w.placed[id(o)] + rel: i for i, (o, rel) in enumerate(hkx.global_order) if id(o) in w.placed}
        return assemble(w, hkx.signatures, hkx.header, rank)
    except KeyError:
        raise CorruptFileError("a pointer refers to an object that is not in HkxFile.objects") from None
