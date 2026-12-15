"""Read and write whole Fallout 4 NIF files (20.2.0.7, user 12, bsver 130), with the animation blocks as objects.

    from maya_fo4 import nif_anim as na
    doc = na.NifDoc.load(path)            # every block; doc.to_bytes() gives the same bytes back when nothing changed
    for seq in doc.sequences():           # NiControllerSequence blocks
        info = doc.sequence_info(seq)     # name, times, cycle type, text keys, controlled blocks
    doc.set_sequences([...])              # replace the sequences (creates the manager, palette, text keys when missing)
    doc.save(path)

Plain Python, no Maya, no third-party imports. It sits beside nif_reader (which the weapon and prop tools use for
geometry) and does not change it. Block numbers are the same in both, since both read the same file.

How a file is held
  NifDoc owns the header (strings, block type list, groups), the block list and the footer, and writes all of it:
  block sizes, type indices, the string table and its longest length are computed at write time, not patched.
  A block is one of:
    * a typed block (a class with fields; references to other blocks are in known fields), or
    * RawBlock: the block's bytes as they are. A raw block of a type listed in NO_REF_TYPES holds no block
      references. Any other raw block may hold references this module cannot see, so a file that has one cannot be
      renumbered (NifDoc.renumberable is False); edits then reuse block numbers instead of moving blocks.
  Strings: a string field holds a Python str (S, which remembers the table index it was read from, so an unchanged
  file writes the same index back) or None for the file's "no string" (0xFFFFFFFF). The table only grows.
  Floats are kept as the four bytes' value; reading and writing a float32 through Python is exact except for NaN
  payloads, so the float arrays are kept as tuples unpacked and packed with struct (verified by the byte-identical
  round trip over the vanilla files).

Layouts were written from public format knowledge (the nif.xml descriptions) and each is checked against real
files: a typed block must consume its block to the last byte, or the block is kept raw and counted in
NifDoc.fallbacks.

Conventions
  Quaternions are (w, x, y, z), as the file stores them. Rotation matrices in NiAVObject are 9 floats, row-major,
  used on column vectors (as in nif_reader). Key times are seconds.
"""
import math
import struct

VERSION = 0x14020007
NO_STRING = 0xFFFFFFFF
FLT_MAX = 3.4028234663852886e+38

KEY_LINEAR, KEY_QUADRATIC, KEY_TBC, KEY_XYZ, KEY_CONST = 1, 2, 3, 4, 5
KEY_TYPE_NAMES = {0: "none", 1: "linear", 2: "quadratic", 3: "TBC", 4: "XYZ rotation", 5: "constant"}
CYCLE_LOOP, CYCLE_REVERSE, CYCLE_CLAMP = 0, 1, 2
CYCLE_NAMES = {0: "loop", 1: "reverse", 2: "clamp"}
STEP_TOLERANCE = 1e-4          # seconds: see KeyGroup.at


class NifFormatError(Exception):
    pass


class S(str):
    """A string read from the file's string table; idx is where it was."""

    def __new__(cls, value, idx):
        o = str.__new__(cls, value)
        o.idx = idx
        return o


# --------------------------------------------------------------------------- byte reader and writer

class R(object):
    def __init__(self, data, pos=0, end=None):
        self.d = data
        self.p = pos
        self.end = len(data) if end is None else end

    def _take(self, fmt, n):
        if self.p + n > self.end:
            raise NifFormatError("read past the end of the block")
        v = struct.unpack_from(fmt, self.d, self.p)
        self.p += n
        return v

    def u8(self):
        return self._take("<B", 1)[0]

    def u16(self):
        return self._take("<H", 2)[0]

    def u32(self):
        return self._take("<I", 4)[0]

    def i32(self):
        return self._take("<i", 4)[0]

    def u64(self):
        return self._take("<Q", 8)[0]

    def f32(self):
        return self._take("<f", 4)[0]

    def floats(self, n):
        return self._take("<%df" % n, 4 * n)

    def raw(self, n):
        if n < 0 or self.p + n > self.end:
            raise NifFormatError("read past the end of the block")
        v = bytes(self.d[self.p:self.p + n])
        self.p += n
        return v

    def left(self):
        return self.end - self.p


class W(object):
    def __init__(self):
        self.b = bytearray()

    def u8(self, v):
        self.b += struct.pack("<B", v)

    def u16(self, v):
        self.b += struct.pack("<H", v)

    def u32(self, v):
        self.b += struct.pack("<I", v)

    def i32(self, v):
        self.b += struct.pack("<i", v)

    def u64(self, v):
        self.b += struct.pack("<Q", v)

    def f32(self, v):
        self.b += struct.pack("<f", v)

    def floats(self, v):
        self.b += struct.pack("<%df" % len(v), *v)

    def raw(self, v):
        self.b += v


# --------------------------------------------------------------------------- blocks

class Block(object):
    """Base of every block. type: the type name; type_flag: the high bit of the header's type index (kept)."""
    refs_known = True

    def __init__(self, type_name):
        self.type = type_name
        self.type_flag = 0
        self.index = -1

    def read(self, doc, r):
        raise NotImplementedError

    def write(self, doc, w):
        raise NotImplementedError

    def map_refs(self, fn):
        """Replace every block reference by fn(reference). -1 stays -1 (fn is not called for it)."""

    def refs(self):
        out = []

        def see(v):
            out.append(v)
            return v
        self.map_refs(see)
        return out

    def __repr__(self):
        return "<%s #%d%s>" % (self.type, self.index, (" %r" % self.name) if getattr(self, "name", None) is not None else "")


def _m(fn, v):
    return v if v < 0 else fn(v)


class RawBlock(Block):
    """A block kept as bytes."""

    def __init__(self, type_name, known=False):
        Block.__init__(self, type_name)
        self.data = b""
        self.refs_known = known

    def read(self, doc, r):
        self.data = r.raw(r.left())

    def write(self, doc, w):
        w.raw(self.data)


# Field kinds of the spec blocks. "tail": the rest of the block as bytes (holds no references).
_REF_KINDS = ("ref", "refs", "refs16")


def _read_kind(doc, r, kind):
    if kind == "u8":
        return r.u8()
    if kind == "u16":
        return r.u16()
    if kind == "u32":
        return r.u32()
    if kind == "i32" or kind == "ref":
        return r.i32()
    if kind == "f32":
        return r.f32()
    if kind == "u64":
        return r.u64()
    if kind == "str":
        return doc._str(r.u32())
    if kind == "refs":
        n = r.u32()
        if 4 * n > r.left():
            raise NifFormatError("reference list of %d past the end of the block" % n)
        return list(r._take("<%di" % n, 4 * n))
    if kind == "refs16":
        n = r.u16()
        return list(r._take("<%di" % n, 4 * n))
    if kind == "sized":
        n = r.u32()
        return r.raw(n).decode("latin-1")
    if kind == "bytes":
        return r.raw(r.u32())
    if kind == "tail":
        return r.raw(r.left())
    if kind.endswith("f"):
        return r.floats(int(kind[:-1]))
    raise NifFormatError("unknown field kind %r" % kind)


def _write_kind(doc, w, kind, v):
    if kind == "u8":
        w.u8(v)
    elif kind == "u16":
        w.u16(v)
    elif kind == "u32":
        w.u32(v)
    elif kind == "i32" or kind == "ref":
        w.i32(v)
    elif kind == "f32":
        w.f32(v)
    elif kind == "u64":
        w.u64(v)
    elif kind == "str":
        w.u32(doc._str_index(v))
    elif kind == "refs":
        w.u32(len(v))
        w.b += struct.pack("<%di" % len(v), *v)
    elif kind == "refs16":
        w.u16(len(v))
        w.b += struct.pack("<%di" % len(v), *v)
    elif kind == "sized":
        b = v.encode("latin-1")
        w.u32(len(b))
        w.raw(b)
    elif kind == "bytes":
        w.u32(len(v))
        w.raw(v)
    elif kind == "tail":
        w.raw(v)
    elif kind.endswith("f"):
        w.floats(v)
    else:
        raise NifFormatError("unknown field kind %r" % kind)


_DEFAULTS = {"u8": 0, "u16": 0, "u32": 0, "i32": 0, "ref": -1, "f32": 0.0, "u64": 0, "str": None, "refs": None, "refs16": None,
             "sized": "", "bytes": b"", "tail": b""}


class SpecBlock(Block):
    """A block described by a list of (field name, kind)."""
    SPEC = ()

    def __init__(self, type_name, spec=None):
        Block.__init__(self, type_name)
        if spec is not None:
            self.SPEC = spec
        for name, kind in self.SPEC:
            if kind in ("refs", "refs16"):
                setattr(self, name, [])
            elif kind in _DEFAULTS:
                setattr(self, name, _DEFAULTS[kind])
            else:
                setattr(self, name, tuple([0.0] * int(kind[:-1])))

    def read(self, doc, r):
        for name, kind in self.SPEC:
            setattr(self, name, _read_kind(doc, r, kind))

    def write(self, doc, w):
        for name, kind in self.SPEC:
            _write_kind(doc, w, kind, getattr(self, name))

    def map_refs(self, fn):
        for name, kind in self.SPEC:
            if kind == "ref":
                setattr(self, name, _m(fn, getattr(self, name)))
            elif kind in ("refs", "refs16"):
                setattr(self, name, [_m(fn, v) for v in getattr(self, name)])


NET = (("name", "str"), ("extra", "refs"), ("controller", "ref"))
AV = NET + (("flags", "u32"), ("translation", "3f"), ("rotation", "9f"), ("scale", "f32"), ("collision", "ref"))
NODE = AV + (("children", "refs"),)
TC = (("next_controller", "ref"), ("flags", "u16"), ("frequency", "f32"), ("phase", "f32"), ("start_time", "f32"),
      ("stop_time", "f32"), ("target", "ref"))
SIC = TC + (("interpolator", "ref"),)
SHAPE = AV + (("bound", "4f"), ("skin", "ref"), ("shader", "ref"), ("alpha", "ref"), ("tail", "tail"))
XFORM = (("translation", "3f"), ("rotation", "4f"), ("scale", "f32"))

SPECS = {}


def _spec(names, spec):
    for n in names.split():
        SPECS[n] = tuple(spec)


# Nodes. What follows the child list was checked per type against the vanilla files by the exact-size rule.
_spec("NiNode BSFadeNode BSLeafAnimNode NiBone BSFaceGenNiNode", NODE)
_spec("NiSwitchNode", NODE + (("switch_flags", "u16"), ("switch_index", "u32")))
_spec("NiBillboardNode", NODE + (("billboard_mode", "u16"),))
_spec("BSValueNode", NODE + (("value", "u32"), ("value_flags", "u8")))
_spec("BSOrderedNode", NODE + (("alpha_sort_bound", "4f"), ("static_bound", "u8")))
_spec("BSRangeNode BSDamageStage BSBlastNode BSDebrisNode", NODE + (("range_min", "u8"), ("range_max", "u8"), ("range_current", "u8")))
_spec("BSMultiBoundNode", NODE + (("multi_bound", "ref"), ("culling_mode", "u32")))
_spec("BSTreeNode", NODE + (("bones1", "refs"), ("bones2", "refs")))
_spec("BSMasterParticleSystem", NODE + (("max_emitter_objects", "u16"), ("particle_systems", "refs")))
_spec("NiLODNode", NODE + (("switch_flags", "u16"), ("switch_index", "u32"), ("lod_data", "ref")))
# Shapes: the references sit before the vertex data; the rest is carried.
_spec("BSTriShape BSSubIndexTriShape BSMeshLODTriShape BSDynamicTriShape", SHAPE)
# Properties
_spec("BSLightingShaderProperty", (("shader_type", "u32"),) + NET + (("flags1", "u32"), ("flags2", "u32"), ("uv_offset", "2f"),
                                                                      ("uv_scale", "2f"), ("texture_set", "ref"), ("tail", "tail")))
_spec("BSEffectShaderProperty BSWaterShaderProperty BSSkyShaderProperty", NET + (("tail", "tail"),))
_spec("NiAlphaProperty", NET + (("alpha_flags", "u16"), ("threshold", "u8")))
# Skin
_spec("BSSkin::Instance", (("skeleton_root", "ref"), ("data", "ref"), ("bones", "refs"), ("tail", "tail")))
# Collision
_spec("bhkNPCollisionObject", (("target", "ref"), ("flags", "u16"), ("data", "ref"), ("body_id", "u32")))
_spec("NiCollisionObject", (("target", "ref"),))
# Controllers
_spec("NiControllerManager", TC + (("cumulative", "u8"), ("sequences", "refs"), ("palette", "ref")))
_spec("NiMultiTargetTransformController", TC + (("targets", "refs16"),))
_spec("NiTransformController NiVisController NiAlphaController BSNiAlphaPropertyTestRefController BSFrustumFOVController "
      "NiLightDimmerController NiLightRadiusController BSRefractionFirePeriodController NiKeyframeController "
      "NiFloatInterpController NiPoint3InterpController", SIC)
_spec("BSLightingShaderPropertyFloatController BSLightingShaderPropertyColorController BSLightingShaderPropertyUShortController "
      "BSEffectShaderPropertyFloatController BSEffectShaderPropertyColorController", SIC + (("variable", "u32"),))
_spec("NiLightColorController", SIC + (("target_color", "u16"),))
_spec("NiFloatExtraDataController", SIC + (("extra_data_name", "str"),))
_spec("NiPSysUpdateCtlr NiPSysResetOnLoopCtlr", TC)
_spec("NiPSysModifierActiveCtlr NiPSysEmitterInitialRadiusCtlr NiPSysEmitterLifeSpanCtlr NiPSysEmitterSpeedCtlr "
      "NiPSysGravityStrengthCtlr NiPSysEmitterDeclinationCtlr NiPSysEmitterDeclinationVarCtlr NiPSysEmitterPlanarAngleCtlr "
      "NiPSysEmitterPlanarAngleVarCtlr NiPSysInitialRotSpeedCtlr NiPSysInitialRotSpeedVarCtlr NiPSysInitialRotAngleCtlr "
      "NiPSysInitialRotAngleVarCtlr NiPSysFieldMagnitudeCtlr NiPSysFieldAttenuationCtlr NiPSysFieldMaxDistanceCtlr "
      "NiPSysAirFieldAirFrictionCtlr NiPSysAirFieldInheritVelocityCtlr NiPSysAirFieldSpreadCtlr", SIC + (("modifier_name", "str"),))
_spec("NiPSysEmitterCtlr", SIC + (("modifier_name", "str"), ("visibility_interpolator", "ref")))
_spec("BSPSysMultiTargetEmitterCtlr", SIC + (("modifier_name", "str"), ("visibility_interpolator", "ref"), ("max_emitters", "u16"),
                                             ("master_particle_system", "ref")))
_spec("NiTextureTransformController", SIC + (("shader_map", "u8"), ("texture_slot", "u32"), ("operation", "u32")))
_spec("BSLagBoneController", TC + (("linear_velocity", "f32"), ("linear_rotation", "f32"), ("maximum_distance", "f32")))
# Lights and cameras
_spec("NiPointLight NiSpotLight NiAmbientLight NiDirectionalLight", AV + (("tail", "tail"),))
_spec("NiCamera", AV + (("camera_flags", "u16"), ("frustum", "6f"), ("orthographic", "u8"), ("viewport", "4f"), ("lod_adjust", "f32"),
                        ("scene", "ref"), ("screen_polygons", "u32"), ("screen_textures", "u32")))
_spec("BSMultiBound", (("data", "ref"),))
_spec("BSProceduralLightningController", TC + tuple(("interpolator%d" % i, "ref") for i in range(1, 10))
      + (("subdivisions", "u16"), ("num_branches", "u16"), ("num_branches_variation", "u16"), ("length", "f32"),
         ("length_variation", "f32"), ("width", "f32"), ("child_width_mult", "f32"), ("arc_offset", "f32"),
         ("fade_main_bolt", "u8"), ("fade_child_bolts", "u8"), ("animate_arc_offset", "u8"), ("shader_property", "ref")))
# Particle systems: the references are named, the numbers between them are carried.
MOD = (("name", "str"), ("order", "u32"), ("target", "ref"), ("active", "u8"))
_spec("NiParticleSystem", AV + (("bound", "4f"), ("skin", "ref"), ("shader", "ref"), ("alpha", "ref"), ("vertex_desc", "u64"),
                                ("far_begin", "u16"), ("far_end", "u16"), ("near_begin", "u16"), ("near_end", "u16"),
                                ("data", "ref"), ("world_space", "u8"), ("modifiers", "refs")))
_spec("NiPSysPositionModifier NiPSysSpawnModifier BSPSysLODModifier BSPSysSimpleColorModifier BSPSysScaleModifier "
      "NiPSysRotationModifier BSPSysSubTexModifier BSWindModifier BSParentVelocityModifier NiPSysBoundUpdateModifier",
      MOD + (("tail", "tail"),))
_spec("NiPSysAgeDeathModifier", MOD + (("spawn_on_death", "u8"), ("spawn_modifier", "ref")))
_spec("NiPSysGravityModifier NiPSysDragModifier NiPSysBombModifier", MOD + (("object", "ref"), ("tail", "tail")))
_spec("BSPSysInheritVelocityModifier", MOD + (("object", "ref"), ("chance_to_inherit", "f32"), ("velocity_multiplier", "f32"),
                                              ("velocity_variation", "f32")))
_spec("BSPSysRecycleBoundModifier", MOD + (("bound_offset", "3f"), ("bound_extent", "3f"), ("object", "ref")))
_spec("NiPSysColliderManager", MOD + (("collider", "ref"),))
_spec("NiPSysBoxEmitter NiPSysSphereEmitter NiPSysCylinderEmitter", MOD + (("emitter", "14f"), ("emitter_object", "ref"), ("tail", "tail")))
_spec("NiPSysMeshEmitter", MOD + (("emitter", "14f"), ("emitter_meshes", "refs"), ("tail", "tail")))
_spec("NiPSysPlanarCollider NiPSysSphericalCollider", (("bounce", "f32"), ("spawn_on_collide", "u8"), ("die_on_collide", "u8"),
                                                        ("spawn_modifier", "ref"), ("parent", "ref"), ("next_collider", "ref"),
                                                        ("collider_object", "ref"), ("tail", "tail")))
# Interpolators
_spec("NiTransformInterpolator BSRotAccumTransfInterpolator", XFORM + (("data", "ref"),))
_spec("NiFloatInterpolator", (("value", "f32"), ("data", "ref")))
_spec("NiBoolInterpolator NiBoolTimelineInterpolator", (("value", "u8"), ("data", "ref")))
_spec("NiPoint3Interpolator", (("value", "3f"), ("data", "ref")))
_spec("NiColorInterpolator", (("value", "4f"), ("data", "ref")))
_spec("NiBSplineCompTransformInterpolator", (("start_time", "f32"), ("stop_time", "f32"), ("spline_data", "ref"), ("basis_data", "ref"))
      + XFORM + (("translation_handle", "u32"), ("rotation_handle", "u32"), ("scale_handle", "u32"),
                 ("translation_offset", "f32"), ("translation_half_range", "f32"), ("rotation_offset", "f32"),
                 ("rotation_half_range", "f32"), ("scale_offset", "f32"), ("scale_half_range", "f32")))
_spec("NiBSplineBasisData", (("num_control_points", "u32"),))
_spec("NiPathInterpolator", (("path_flags", "u16"), ("bank_dir", "i32"), ("max_bank_angle", "f32"), ("smoothing", "f32"),
                             ("follow_axis", "u16"), ("path_data", "ref"), ("percent_data", "ref")))
_spec("NiLookAtInterpolator", (("look_flags", "u16"), ("look_at", "ref"), ("look_at_name", "str")) + XFORM
      + (("interp_translation", "ref"), ("interp_roll", "ref"), ("interp_scale", "ref")))
# Extra data that names things by string
_spec("BSXFlags NiIntegerExtraData", (("name", "str"), ("value", "u32")))
_spec("NiStringExtraData", (("name", "str"), ("value", "str")))
_spec("NiFloatExtraData", (("name", "str"), ("value", "f32")))
_spec("NiBooleanExtraData", (("name", "str"), ("value", "u8")))
_spec("BSBehaviorGraphExtraData", (("name", "str"), ("behavior_file", "str"), ("controls_base_skeleton", "u8")))

# Types kept as bytes that hold no block references (extra data, geometry and physics payloads, key data).
NO_REF_TYPES = set("""
BSShaderTextureSet BSSkin::BoneData bhkPhysicsSystem bhkRagdollSystem BSBound BSFurnitureMarkerNode BSInvMarker
NiIntegersExtraData NiStringsExtraData NiFloatsExtraData NiBinaryExtraData NiExtraData BSConnectPoint::Parents
BSConnectPoint::Children BSClothExtraData BSEyeCenterExtraData BSPositionData BSDecalPlacementVectorExtraData
BSDistantObjectLargeRefExtraData BSPackedCombinedSharedGeomDataExtra BSPackedCombinedGeomDataExtra NiPSysData NiMorphData
NiBSplineData NiColorData BSMultiBoundAABB BSMultiBoundOBB BSMultiBoundSphere NiColorExtraData NiVectorExtraData
BSBoneLODExtraData BSWArray BSDistantObjectExtraData NiUVData NiVisData
""".split())


# --------------------------------------------------------------------------- key data

class KeyGroup(object):
    """Keys of one channel. interp: the key type (KEY_*), 0 when there are no keys.
    Each key is a tuple: (time, value..., then for quadratic keys forward... and backward..., for TBC keys t, b, c)."""

    def __init__(self, width=1, interp=0, keys=None, byte=False):
        self.width = width
        self.interp = interp
        self.keys = list(keys or [])
        self.byte = byte

    def _fmt(self):
        if self.interp in (KEY_LINEAR, KEY_CONST):
            n, extra = 1, 0
        elif self.interp == KEY_QUADRATIC:
            n, extra = 3, 0
        elif self.interp == KEY_TBC:
            n, extra = 1, 3
        else:
            raise NifFormatError("key type %d in a key group" % self.interp)
        if self.byte:
            return "<f" + "B" * (self.width * n) + "f" * extra
        return "<f" + "f" * (self.width * n + extra)

    def read(self, r):
        n = r.u32()
        self.keys = []
        self.interp = 0
        if n:
            self.interp = r.u32()
            fmt = self._fmt()
            size = struct.calcsize(fmt)
            if n * size > r.left():
                raise NifFormatError("key group of %d keys past the end of the block" % n)
            self.keys = [r._take(fmt, size) for _ in range(n)]
        return self

    def write(self, w):
        w.u32(len(self.keys))
        if self.keys:
            w.u32(self.interp)
            fmt = self._fmt()
            for k in self.keys:
                w.b += struct.pack(fmt, *k)

    def value(self, i):
        k = self.keys[i]
        return k[1:1 + self.width]

    def times(self):
        return [k[0] for k in self.keys]

    def at(self, t):
        """Value at time t: clamped outside the keys, linear between keys for linear keys, a cubic through the stored
        tangents for quadratic keys (tangents taken per key interval; Assumed, the files do not say), the key before t
        for constant keys. TBC keys are treated as linear between keys.
        A constant key counts as reached STEP_TOLERANCE seconds early: key times are float32 and sit a hair above
        the frame grid (0.0333334 s for frame 1), so a reading taken on the frame would else still see the old value."""
        ks = self.keys
        if not ks:
            return None
        w = self.width
        if self.interp == KEY_CONST or self.byte:
            t = t + STEP_TOLERANCE
        if t <= ks[0][0] or len(ks) == 1:
            return tuple(ks[0][1:1 + w])
        if t >= ks[-1][0]:
            return tuple(ks[-1][1:1 + w])
        lo, hi = 0, len(ks) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if ks[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        a, b = ks[lo], ks[hi]
        if self.interp == KEY_CONST or self.byte:
            return tuple(a[1:1 + w])
        span = b[0] - a[0]
        u = (t - a[0]) / span if span > 0 else 0.0
        if self.interp == KEY_QUADRATIC:
            u2, u3 = u * u, u * u * u
            h00, h10, h01, h11 = 2 * u3 - 3 * u2 + 1, u3 - 2 * u2 + u, -2 * u3 + 3 * u2, u3 - u2
            # key: time, value, forward tangent, backward tangent
            return tuple(h00 * a[1 + i] + h10 * a[1 + w + i] + h01 * b[1 + i] + h11 * b[1 + 2 * w + i] for i in range(w))
        return tuple(a[1 + i] + (b[1 + i] - a[1 + i]) * u for i in range(w))


class NiTransformData(Block):
    """Rotation, translation and scale keys of one node (NiTransformData, NiKeyframeData).

    rot_count: the stored rotation key count (0: no rotation keys). rot_type: KEY_* of the rotation keys.
    quat_keys: (time, w, x, y, z) or with three more floats (tension, bias, continuity) for TBC keys.
    xyz: three KeyGroup (X, Y, Z angles in radians) when rot_type is KEY_XYZ.
    translations: KeyGroup of width 3. scales: KeyGroup of width 1."""

    def __init__(self, type_name="NiTransformData"):
        Block.__init__(self, type_name)
        self.rot_count = 0
        self.rot_type = 0
        self.quat_keys = []
        self.xyz = None
        self.translations = KeyGroup(3)
        self.scales = KeyGroup(1)

    def read(self, doc, r):
        self.rot_count = r.u32()
        self.rot_type = 0
        self.quat_keys = []
        self.xyz = None
        if self.rot_count:
            self.rot_type = r.u32()
            if self.rot_type == KEY_XYZ:
                self.xyz = [KeyGroup(1).read(r) for _ in range(3)]
            elif self.rot_type in (KEY_LINEAR, KEY_QUADRATIC, KEY_TBC, KEY_CONST):
                n = 8 if self.rot_type == KEY_TBC else 5
                fmt = "<%df" % n
                if self.rot_count * 4 * n > r.left():
                    raise NifFormatError("rotation keys past the end of the block")
                self.quat_keys = [r._take(fmt, 4 * n) for _ in range(self.rot_count)]
            else:
                raise NifFormatError("rotation key type %d" % self.rot_type)
        self.translations = KeyGroup(3).read(r)
        self.scales = KeyGroup(1).read(r)

    def write(self, doc, w):
        if self.rot_type == KEY_XYZ:
            w.u32(self.rot_count or 1)
            w.u32(KEY_XYZ)
            for g in self.xyz:
                g.write(w)
        elif self.quat_keys:
            w.u32(len(self.quat_keys))
            w.u32(self.rot_type)
            for k in self.quat_keys:
                w.floats(k)
        else:
            w.u32(0)
        self.translations.write(w)
        self.scales.write(w)

    def key_types(self):
        """(rotation, translation, scale) key type names, for the census."""
        return (KEY_TYPE_NAMES.get(self.rot_type, str(self.rot_type)) if (self.quat_keys or self.xyz) else "none",
                KEY_TYPE_NAMES.get(self.translations.interp, "?"), KEY_TYPE_NAMES.get(self.scales.interp, "?"))

    def key_times(self):
        out = set(k[0] for k in self.quat_keys)
        for g in (self.xyz or []) + [self.translations, self.scales]:
            out.update(g.times())
        return sorted(out)

    def rotation_at(self, t):
        """Quaternion (w, x, y, z) at time t or None when there are no rotation keys. Between quaternion keys:
        spherical interpolation along the shorter arc (for every quaternion key type). XYZ keys: the three angles
        composed as Rz * Ry * Rx on column vectors (X applied first)."""
        if self.rot_type == KEY_XYZ and self.xyz:
            ang = []
            for g in self.xyz:
                v = g.at(t)
                ang.append(v[0] if v else 0.0)
            return euler_xyz_to_quat(ang)
        ks = self.quat_keys
        if not ks:
            return None
        if self.rot_type == KEY_CONST:
            t = t + STEP_TOLERANCE
        if t <= ks[0][0] or len(ks) == 1:
            return tuple(ks[0][1:5])
        if t >= ks[-1][0]:
            return tuple(ks[-1][1:5])
        lo, hi = 0, len(ks) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if ks[mid][0] <= t:
                lo = mid
            else:
                hi = mid
        a, b = ks[lo], ks[hi]
        if self.rot_type == KEY_CONST:
            return tuple(a[1:5])
        span = b[0] - a[0]
        return quat_slerp(a[1:5], b[1:5], (t - a[0]) / span if span > 0 else 0.0)


class KeyDataBlock(Block):
    """NiFloatData, NiPosData, NiBoolData: one key group."""
    WIDTHS = {"NiFloatData": (1, False), "NiPosData": (3, False), "NiBoolData": (1, True)}

    def __init__(self, type_name):
        Block.__init__(self, type_name)
        w, byte = self.WIDTHS[type_name]
        self.keys = KeyGroup(w, byte=byte)

    def read(self, doc, r):
        self.keys.read(r)

    def write(self, doc, w):
        self.keys.write(w)


class NiTextKeyExtraData(Block):
    """Text keys: keys is a list of [time in seconds, text]."""

    def __init__(self, type_name="NiTextKeyExtraData"):
        Block.__init__(self, type_name)
        self.name = None
        self.keys = []

    def read(self, doc, r):
        self.name = doc._str(r.u32())
        n = r.u32()
        if n * 8 > r.left():
            raise NifFormatError("text keys past the end of the block")
        self.keys = [[r.f32(), doc._str(r.u32())] for _ in range(n)]

    def write(self, doc, w):
        w.u32(doc._str_index(self.name))
        w.u32(len(self.keys))
        for t, text in self.keys:
            w.f32(t)
            w.u32(doc._str_index(text))


class ControlledBlock(object):
    """One line of a sequence: which interpolator drives which node through which controller type."""
    __slots__ = ("interpolator", "controller", "priority", "node_name", "property_type", "controller_type", "controller_id",
                 "interpolator_id")

    def __init__(self, interpolator=-1, controller=-1, priority=0, node_name=None, property_type=None, controller_type=None,
                 controller_id=None, interpolator_id=None):
        self.interpolator = interpolator
        self.controller = controller
        self.priority = priority
        self.node_name = node_name
        self.property_type = property_type
        self.controller_type = controller_type
        self.controller_id = controller_id
        self.interpolator_id = interpolator_id

    def strings(self):
        return (self.node_name, self.property_type, self.controller_type, self.controller_id, self.interpolator_id)


class NiControllerSequence(Block):
    def __init__(self, type_name="NiControllerSequence"):
        Block.__init__(self, type_name)
        self.name = None
        self.array_grow_by = 1
        self.blocks = []
        self.weight = 1.0
        self.text_keys = -1
        self.cycle_type = CYCLE_CLAMP
        self.frequency = 1.0
        self.start_time = 0.0
        self.stop_time = 0.0
        self.manager = -1
        self.accum_root = None
        self.anim_notes = []

    def read(self, doc, r):
        self.name = doc._str(r.u32())
        n = r.u32()
        self.array_grow_by = r.u32()
        if n * 29 > r.left():
            raise NifFormatError("controlled blocks past the end of the block")
        self.blocks = []
        for _ in range(n):
            cb = ControlledBlock(r.i32(), r.i32(), r.u8())
            cb.node_name = doc._str(r.u32())
            cb.property_type = doc._str(r.u32())
            cb.controller_type = doc._str(r.u32())
            cb.controller_id = doc._str(r.u32())
            cb.interpolator_id = doc._str(r.u32())
            self.blocks.append(cb)
        self.weight = r.f32()
        self.text_keys = r.i32()
        self.cycle_type = r.u32()
        self.frequency = r.f32()
        self.start_time = r.f32()
        self.stop_time = r.f32()
        self.manager = r.i32()
        self.accum_root = doc._str(r.u32())
        n = r.u16()
        self.anim_notes = [r.i32() for _ in range(n)]

    def write(self, doc, w):
        w.u32(doc._str_index(self.name))
        w.u32(len(self.blocks))
        w.u32(self.array_grow_by)
        for cb in self.blocks:
            w.i32(cb.interpolator)
            w.i32(cb.controller)
            w.u8(cb.priority)
            for s in cb.strings():
                w.u32(doc._str_index(s))
        w.f32(self.weight)
        w.i32(self.text_keys)
        w.u32(self.cycle_type)
        w.f32(self.frequency)
        w.f32(self.start_time)
        w.f32(self.stop_time)
        w.i32(self.manager)
        w.u32(doc._str_index(self.accum_root))
        w.u16(len(self.anim_notes))
        for v in self.anim_notes:
            w.i32(v)

    def map_refs(self, fn):
        for cb in self.blocks:
            cb.interpolator = _m(fn, cb.interpolator)
            cb.controller = _m(fn, cb.controller)
        self.text_keys = _m(fn, self.text_keys)
        self.manager = _m(fn, self.manager)
        self.anim_notes = [_m(fn, v) for v in self.anim_notes]


class NiDefaultAVObjectPalette(Block):
    """The manager's list of the scene's objects by name: objects is a list of [name, block reference]."""

    def __init__(self, type_name="NiDefaultAVObjectPalette"):
        Block.__init__(self, type_name)
        self.scene = -1
        self.objects = []

    def read(self, doc, r):
        self.scene = r.i32()
        n = r.u32()
        self.objects = []
        for _ in range(n):
            ln = r.u32()
            name = r.raw(ln).decode("latin-1")
            self.objects.append([name, r.i32()])

    def write(self, doc, w):
        w.i32(self.scene)
        w.u32(len(self.objects))
        for name, ref in self.objects:
            b = name.encode("latin-1")
            w.u32(len(b))
            w.raw(b)
            w.i32(ref)

    def map_refs(self, fn):
        self.scene = _m(fn, self.scene)
        for o in self.objects:
            o[1] = _m(fn, o[1])


class BSSkinBoneData(Block):
    """Per bone: bounding sphere (4 floats) and the skin-to-bone transform (rotation 9 floats, translation, scale)."""

    def __init__(self, type_name="BSSkin::BoneData"):
        Block.__init__(self, type_name)
        self.bones = []      # [bound(4), rotation(9), translation(3), scale]

    def read(self, doc, r):
        n = r.u32()
        if n * 68 != r.left():
            raise NifFormatError("BSSkin::BoneData size")
        self.bones = [[r.floats(4), r.floats(9), r.floats(3), r.f32()] for _ in range(n)]

    def write(self, doc, w):
        w.u32(len(self.bones))
        for bound, rot, t, s in self.bones:
            w.floats(bound)
            w.floats(rot)
            w.floats(t)
            w.f32(s)


class NiBlendInterpolator(Block):
    """NiBlendFloatInterpolator, NiBlendBoolInterpolator, NiBlendPoint3Interpolator, NiBlendTransformInterpolator.
    The manager-controlled form (flag bit 0) holds no references; the other form holds its interpolator list."""
    VALUE = {"NiBlendFloatInterpolator": "<f", "NiBlendBoolInterpolator": "<B", "NiBlendPoint3Interpolator": "<3f",
             "NiBlendTransformInterpolator": None}

    def __init__(self, type_name):
        Block.__init__(self, type_name)
        self.blend_flags = 1
        self.array_size = 0
        self.weight_threshold = 0.0
        self.head = b""
        self.items = []
        self.value = b""

    def read(self, doc, r):
        self.blend_flags = r.u8()
        self.array_size = r.u8()
        self.weight_threshold = r.f32()
        self.head, self.items = b"", []
        if not self.blend_flags & 1:
            self.head = r.raw(20)        # interp count, single index, priorities, single time, weight sums, ease spinner
            self.items = [[r.i32(), r.raw(13)] for _ in range(self.array_size)]
        self.value = r.raw(r.left())
        fmt = self.VALUE[self.type]
        if len(self.value) != (struct.calcsize(fmt) if fmt else 0):
            raise NifFormatError("blend interpolator size")

    def write(self, doc, w):
        w.u8(self.blend_flags)
        w.u8(self.array_size)
        w.f32(self.weight_threshold)
        w.raw(self.head)
        for ref, rest in self.items:
            w.i32(ref)
            w.raw(rest)
        w.raw(self.value)

    def map_refs(self, fn):
        for it in self.items:
            it[0] = _m(fn, it[0])


CLASSES = {
    "NiTransformData": NiTransformData, "NiKeyframeData": NiTransformData,
    "NiFloatData": KeyDataBlock, "NiPosData": KeyDataBlock, "NiBoolData": KeyDataBlock,
    "NiTextKeyExtraData": NiTextKeyExtraData, "NiControllerSequence": NiControllerSequence,
    "NiDefaultAVObjectPalette": NiDefaultAVObjectPalette, "BSSkin::BoneData": BSSkinBoneData,
    "NiBlendFloatInterpolator": NiBlendInterpolator, "NiBlendBoolInterpolator": NiBlendInterpolator,
    "NiBlendPoint3Interpolator": NiBlendInterpolator, "NiBlendTransformInterpolator": NiBlendInterpolator,
}
NODE_TYPES = set(n for n, s in SPECS.items() if s[:len(NODE)] == NODE)
SHAPE_TYPES = set(n for n, s in SPECS.items() if s[:len(SHAPE) - 1] == SHAPE[:-1])
INTERPOLATOR_TYPES = set(n for n in list(SPECS) + list(CLASSES) if "Interpolator" in n)

# What set_sequences can build from scratch, and what it carries from an existing sequence unchanged.
WRITES_NEW = ("NiControllerManager", "NiMultiTargetTransformController", "NiControllerSequence", "NiTextKeyExtraData",
              "NiDefaultAVObjectPalette", "NiTransformInterpolator", "NiTransformData")


def make_block(type_name):
    if type_name in CLASSES:
        return CLASSES[type_name](type_name)
    if type_name in SPECS:
        return SpecBlock(type_name, SPECS[type_name])
    return RawBlock(type_name, known=type_name in NO_REF_TYPES)


# --------------------------------------------------------------------------- math

def quat_normalize(q):
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return tuple(c / n for c in q)


def quat_slerp(a, b, u):
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0.0:
        b = tuple(-c for c in b)
        dot = -dot
    if dot > 0.9995:
        return quat_normalize(tuple(x + (y - x) * u for x, y in zip(a, b)))
    th = math.acos(min(1.0, dot))
    s = math.sin(th)
    wa, wb = math.sin((1.0 - u) * th) / s, math.sin(u * th) / s
    return tuple(wa * x + wb * y for x, y in zip(a, b))


def quat_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def euler_xyz_to_quat(ang):
    """(w, x, y, z) of Rz * Ry * Rx on column vectors (X applied first), angles in radians."""
    qx = (math.cos(ang[0] / 2), math.sin(ang[0] / 2), 0.0, 0.0)
    qy = (math.cos(ang[1] / 2), 0.0, math.sin(ang[1] / 2), 0.0)
    qz = (math.cos(ang[2] / 2), 0.0, 0.0, math.sin(ang[2] / 2))
    return quat_mul(qz, quat_mul(qy, qx))


def quat_to_rot(q):
    """3x3 row-major rotation (column vectors) of a quaternion (w, x, y, z)."""
    w, x, y, z = quat_normalize(q)
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def rot_to_quat(r):
    """(w, x, y, z), w >= 0, of a 3x3 row-major rotation or of 9 floats."""
    if len(r) == 9:
        r = [r[0:3], r[3:6], r[6:9]]
    m00, m01, m02 = r[0]
    m10, m11, m12 = r[1]
    m20, m21, m22 = r[2]
    tr = m00 + m11 + m22
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = (0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s)
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2
        q = ((m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s)
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2
        q = ((m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s)
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2
        q = ((m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s)
    return tuple(-c for c in q) if q[0] < 0 else q


def is_unset(v):
    """True for the "no value" floats an interpolator holds for a channel it does not drive (-FLT_MAX)."""
    return v <= -3.0e38 or v >= 3.0e38 or v != v


# --------------------------------------------------------------------------- the document

class NifDoc(object):
    def __init__(self):
        self.path = None
        self.header_string = "Gamebryo File Format, Version 20.2.0.7"
        self.version = VERSION
        self.endian = 1
        self.user_version = 12
        self.bsver = 130
        self.short_strings = [b"\0", b"\0", b"\0", b"\0"]      # author, process script, export script, max file path (raw)
        self.block_types = []
        self.strings = []
        self.max_string_length = 0
        self.groups = []
        self.blocks = []
        self.roots = []
        self.trailing = b""
        self.fallbacks = []          # (block index, type, reason): typed layouts that did not fit, kept raw
        self._loaded_strings = None

    # ------------------------------------------------------------ reading
    @classmethod
    def load(cls, path):
        with open(path, "rb") as fh:
            doc = cls.from_bytes(fh.read())
        doc.path = path
        return doc

    @classmethod
    def from_bytes(cls, data):
        doc = cls()
        doc._read(data)
        return doc

    def _read(self, d):
        eol = d.index(b"\n")
        self.header_string = d[:eol].decode("latin-1")
        if not self.header_string.startswith("Gamebryo File Format"):
            raise NifFormatError("not a Gamebryo NIF: %r" % self.header_string[:40])
        r = R(d, eol + 1)
        self.version = r.u32()
        self.endian = r.u8()
        self.user_version = r.u32()
        num_blocks = r.u32()
        self.bsver = r.u32()
        if self.version != VERSION or self.user_version != 12 or self.bsver != 130 or self.endian != 1:
            raise NifFormatError("unsupported NIF version %08X user %d bsver %d (need 20.2.0.7 / 12 / 130)"
                                 % (self.version, self.user_version, self.bsver))
        self.short_strings = [r.raw(r.u8()) for _ in range(4)]
        num_types = r.u16()
        self.block_types = [r.raw(r.u32()).decode("latin-1") for _ in range(num_types)]
        type_idx = r._take("<%dH" % num_blocks, 2 * num_blocks)
        sizes = r._take("<%dI" % num_blocks, 4 * num_blocks)
        num_strings = r.u32()
        self.max_string_length = r.u32()
        self.strings = [r.raw(r.u32()).decode("latin-1") for _ in range(num_strings)]
        self._loaded_strings = list(self.strings)
        n_groups = r.u32()
        self.groups = list(r._take("<%dI" % n_groups, 4 * n_groups))
        off = r.p
        self.blocks = []
        self.fallbacks = []
        for i in range(num_blocks):
            tname = self.block_types[type_idx[i] & 0x7FFF]
            size = sizes[i]
            if off + size > len(d):
                raise NifFormatError("block %d (%s) runs past the end of the file" % (i, tname))
            b = make_block(tname)
            if not isinstance(b, RawBlock):
                try:
                    br = R(d, off, off + size)
                    b.read(self, br)
                    if br.left():
                        raise NifFormatError("%d bytes left over" % br.left())
                except (NifFormatError, struct.error, IndexError, ValueError) as e:
                    self.fallbacks.append((i, tname, str(e)))
                    b = RawBlock(tname, known=False)
            if isinstance(b, RawBlock):
                b.read(self, R(d, off, off + size))
            b.type_flag = type_idx[i] & 0x8000
            b.index = i
            self.blocks.append(b)
            off += size
        r = R(d, off)
        n_roots = r.u32()
        self.roots = list(r._take("<%di" % n_roots, 4 * n_roots))
        self.trailing = bytes(d[r.p:])

    def _str(self, idx):
        if idx == NO_STRING:
            return None
        if idx >= len(self.strings):
            raise NifFormatError("string index %d of %d" % (idx, len(self.strings)))
        return S(self.strings[idx], idx)

    def _str_index(self, s):
        if s is None:
            return NO_STRING
        idx = getattr(s, "idx", None)
        if idx is not None and idx < len(self.strings) and self.strings[idx] == s:
            return idx
        return self.intern(s)

    def intern(self, text):
        """Index of a string in the table, added when it is not there."""
        text = str(text)
        try:
            return self.strings.index(text)
        except ValueError:
            self.strings.append(text)
            return len(self.strings) - 1

    # ------------------------------------------------------------ writing
    def to_bytes(self):
        bodies = []
        for i, b in enumerate(self.blocks):
            b.index = i
        for b in self.blocks:               # bodies first: writing may add strings
            w = W()
            b.write(self, w)
            bodies.append(bytes(w.b))
        used = []
        for b in self.blocks:
            if b.type not in used:
                used.append(b.type)
        types = [t for t in self.block_types if t in used] + [t for t in used if t not in self.block_types]
        if self.strings == self._loaded_strings and self.max_string_length:
            longest = self.max_string_length
        else:
            longest = max([len(s.encode("latin-1")) for s in self.strings] or [0])
        w = W()
        w.raw(self.header_string.encode("latin-1") + b"\n")
        w.u32(self.version)
        w.u8(self.endian)
        w.u32(self.user_version)
        w.u32(len(self.blocks))
        w.u32(self.bsver)
        for s in self.short_strings:
            w.u8(len(s))
            w.raw(s)
        w.u16(len(types))
        for t in types:
            tb = t.encode("latin-1")
            w.u32(len(tb))
            w.raw(tb)
        for b in self.blocks:
            w.u16(types.index(b.type) | b.type_flag)
        for body in bodies:
            w.u32(len(body))
        w.u32(len(self.strings))
        w.u32(longest)
        for s in self.strings:
            sb = s.encode("latin-1")
            w.u32(len(sb))
            w.raw(sb)
        w.u32(len(self.groups))
        for g in self.groups:
            w.u32(g)
        for body in bodies:
            w.raw(body)
        w.u32(len(self.roots))
        for v in self.roots:
            w.i32(v)
        w.raw(self.trailing)
        return bytes(w.b)

    def save(self, path):
        data = self.to_bytes()
        with open(path, "wb") as fh:
            fh.write(data)
        return len(data)

    # ------------------------------------------------------------ structure
    @property
    def renumberable(self):
        """True when every block's references are known, so blocks can be removed and inserted anywhere."""
        return all(b.refs_known for b in self.blocks)

    def unknown_types(self):
        return sorted(set(b.type for b in self.blocks if not b.refs_known))

    def by_type(self, *names):
        return [b for b in self.blocks if b.type in names]

    def block(self, ref):
        return self.blocks[ref] if 0 <= ref < len(self.blocks) else None

    def root(self):
        return self.block(self.roots[0]) if self.roots else None

    def nodes(self):
        return [b for b in self.blocks if b.type in NODE_TYPES and isinstance(b, SpecBlock)]

    def av_objects(self):
        return [b for b in self.blocks if isinstance(b, SpecBlock) and (b.type in NODE_TYPES or b.type in SHAPE_TYPES)]

    def find_node(self, name):
        for b in self.av_objects():
            if b.name == name:
                return b
        low = (name or "").lower()
        for b in self.av_objects():
            if (b.name or "").lower() == low:
                return b
        return None

    def parent_of(self, block):
        for b in self.nodes():
            if block.index in b.children:
                return b
        return None

    def _reindex(self):
        for i, b in enumerate(self.blocks):
            b.index = i

    def referrers(self):
        """{block index: set of the indices of blocks that reference it}, from the blocks whose references are known."""
        out = {}
        for b in self.blocks:
            for v in b.refs():
                if v >= 0:
                    out.setdefault(v, set()).add(b.index)
        return out

    # ------------------------------------------------------------ animation, reading
    def manager(self):
        ms = self.by_type("NiControllerManager")
        return ms[0] if ms else None

    def sequences(self):
        m = self.manager()
        if m is not None:
            return [self.blocks[i] for i in m.sequences if 0 <= i < len(self.blocks) and isinstance(self.blocks[i], NiControllerSequence)]
        return [b for b in self.blocks if isinstance(b, NiControllerSequence)]

    def sequence(self, name):
        for s in self.sequences():
            if s.name == name:
                return s
        return None

    def text_keys(self, seq):
        """[(time, text)] of a sequence, or of any block that has text keys."""
        b = self.block(seq.text_keys) if isinstance(seq, NiControllerSequence) else seq
        return [(t, text) for t, text in b.keys] if isinstance(b, NiTextKeyExtraData) else []

    def sequence_info(self, seq):
        """A plain description of a sequence (strings and numbers only), for comparing and for reports."""
        rows = []
        for cb in seq.blocks:
            ib = self.block(cb.interpolator)
            data = self.block(getattr(ib, "data", -1)) if ib is not None else None
            rows.append({"node": cb.node_name, "property_type": cb.property_type, "controller_type": cb.controller_type,
                         "controller_id": cb.controller_id, "interpolator_id": cb.interpolator_id, "priority": cb.priority,
                         "interpolator": ib.type if ib is not None else None,
                         "controller": self.block(cb.controller).type if self.block(cb.controller) is not None else None,
                         "data": data.type if data is not None else None})
        return {"name": seq.name, "start_time": seq.start_time, "stop_time": seq.stop_time, "cycle_type": seq.cycle_type,
                "frequency": seq.frequency, "weight": seq.weight, "accum_root": seq.accum_root,
                "text_keys": self.text_keys(seq), "blocks": rows}

    def transform_channel(self, cb):
        """(interpolator, data or None) when a controlled block is a plain transform channel, else None."""
        ib = self.block(cb.interpolator)
        if ib is None or ib.type != "NiTransformInterpolator":
            return None
        data = self.block(ib.data)
        return ib, (data if isinstance(data, NiTransformData) else None)

    def sample_channel(self, cb, t):
        """(translation or None, quaternion or None, scale or None) of a transform channel at time t: None where the
        channel does not drive that part (no keys and an unset pose value)."""
        ch = self.transform_channel(cb)
        if ch is None:
            return None
        ib, data = ch
        tr = rot = sc = None
        if data is not None:
            tr = data.translations.at(t)
            rot = data.rotation_at(t)
            s = data.scales.at(t)
            sc = s[0] if s else None
        if tr is None and not any(is_unset(v) for v in ib.translation):
            tr = tuple(ib.translation)
        if rot is None and not any(is_unset(v) for v in ib.rotation):
            rot = tuple(ib.rotation)
        if sc is None and not is_unset(ib.scale):
            sc = ib.scale
        return tr, rot, sc

    # ------------------------------------------------------------ animation, writing
    def _new(self, type_name):
        b = make_block(type_name)
        b.index = -1
        return b

    def ensure_manager(self):
        """The controller manager, its multi target transform controller and its object palette, created on the root
        node when the file has none. Returns (manager, transform controller, palette, created: bool)."""
        mgr = self.manager()
        created = False
        root = self.root()
        if root is None or root.type not in NODE_TYPES:
            raise NifFormatError("the file has no root node to carry a controller manager")
        if mgr is None:
            if root.controller >= 0:
                raise NifFormatError("the root node already has a controller (%s) that is not a controller manager; "
                                     "adding a manager in front of it is not done" % self.blocks[root.controller].type)
            mgr = self._new("NiControllerManager")
            mgr.flags, mgr.frequency, mgr.phase, mgr.start_time, mgr.stop_time = 76, 1.0, 0.0, FLT_MAX, -FLT_MAX
            mgr.target = root.index
            self._append(mgr)
            root.controller = mgr.index
            created = True
        mtt = None
        nxt = self.block(mgr.next_controller)
        while nxt is not None:
            if nxt.type == "NiMultiTargetTransformController":
                mtt = nxt
                break
            nxt = self.block(nxt.next_controller)
        if mtt is None:
            mtts = self.by_type("NiMultiTargetTransformController")
            mtt = mtts[0] if mtts else None
        if mtt is None:
            mtt = self._new("NiMultiTargetTransformController")
            mtt.flags, mtt.frequency, mtt.phase, mtt.start_time, mtt.stop_time = 108, 1.0, 0.0, FLT_MAX, -FLT_MAX
            mtt.target = root.index
            self._append(mtt)
            last = mgr
            while self.block(last.next_controller) is not None:
                last = self.block(last.next_controller)
            last.next_controller = mtt.index
        pal = self.block(mgr.palette)
        if not isinstance(pal, NiDefaultAVObjectPalette):
            pal = self._new("NiDefaultAVObjectPalette")
            pal.scene = root.index
            self._append(pal)
            mgr.palette = pal.index
            for b in self.av_objects():
                if b.name and b is not root:          # vanilla leaves the root out (1,114 of 1,125 files)
                    pal.objects.append([str(b.name), b.index])
        if created:
            # The "animated" bit of the root's BSXFlags, which 1,073 of 1,099 vanilla animated files with BSXFlags have
            # (the 26 without are actor body and robot part meshes). No BSXFlags on the root: one is made, named BSX,
            # first in the root's extra data and right behind the root, where 859 vanilla files have it.
            bsx = [self.block(i) for i in root.extra if self.block(i) is not None and self.block(i).type == "BSXFlags"]
            if bsx:
                bsx[0].value |= 1
            else:
                flags = self._new("BSXFlags")
                flags.name, flags.value = "BSX", 1
                self._append(flags)
                root.extra.insert(0, flags.index)
                if self.renumberable:
                    rest = [b for b in self.blocks if b is not flags]
                    self._place(rest[:root.index + 1] + [flags] + rest[root.index + 1:])
        if created and self.renumberable:
            # where the vanilla files have them: behind the root node and its extra data, the palette behind them
            # (the sequences go between the controller and the palette)
            head = max([root.index] + [i for i in root.extra if 0 <= i < len(self.blocks)]) + 1
            fresh = [b for b in (mgr, mtt, pal) if b.index >= head]
            rest = [b for b in self.blocks if b not in fresh]
            self._place(rest[:head] + fresh + rest[head:])
        return mgr, mtt, pal, created

    def _append(self, block):
        block.index = len(self.blocks)
        self.blocks.append(block)
        return block

    def set_sequences(self, defs, log=None):
        """Replace the file's sequences by defs, in that order. Each def is a dict:
            name, start_time, stop_time, cycle_type (CYCLE_*), frequency (default 1.0), weight (default 1.0),
            accum_root (default: the root node's name), text_keys [(time, text)],
            channels: [{"node": name, "keep": ControlledBlock}                     an existing transform channel, kept
                       {"node": name, "samples": [(time, (x, y, z), (w, x, y, z), scale)], "priority": int,
                        "steps": see build_transform_channel}],
            keep_other: the NiControllerSequence this def continues. Its controlled blocks that are not plain transform
                        channels are carried into the new sequence unchanged (floats, visibility, shader and particle
                        controllers), and its text key block is used again (rewritten only when the keys differ).
        Creates the controller manager, the transform controller and the palette when the file has none.
        Old sequences, their text keys and the transform interpolators and data nothing else uses are removed.
        Returns a report dict."""
        log = log or (lambda m: None)
        if not defs and self.manager() is None:
            # nothing to put in a manager: the file stays as it is
            return {"created_manager": False, "sequences": [], "kept_channels": 0, "new_channels": 0, "carried_other": 0,
                    "added_targets": [], "added_palette": [], "fillers": 0}
        for d in defs:
            for text in [d.get("name"), d.get("accum_root")] + [x for _t, x in d.get("text_keys") or []] + \
                    [ch.get("node") for ch in d.get("channels") or []]:
                check_text(text)
            if not d.get("name"):
                raise NifFormatError("a sequence needs a name")
        mgr, mtt, pal, created = self.ensure_manager()
        root = self.root()
        old_seqs = [b for b in self.blocks if isinstance(b, NiControllerSequence)]
        # blocks owned by the old sequences
        owned = set(s.index for s in old_seqs)
        for s in old_seqs:
            if isinstance(self.block(s.text_keys), NiTextKeyExtraData):
                owned.add(s.text_keys)
            for cb in s.blocks:
                ch = self.transform_channel(cb)
                if ch:
                    owned.add(ch[0].index)
                    if ch[1] is not None:
                        owned.add(ch[1].index)
        keep = set()
        chan_slot = {}
        new_seq_blocks = []
        made = []
        report = {"created_manager": created, "sequences": [], "kept_channels": 0, "new_channels": 0, "carried_other": 0,
                  "added_targets": [], "added_palette": [], "fillers": 0}
        for d in defs:
            seq = self._new("NiControllerSequence")
            seq.name = d["name"]
            seq.weight = float(d.get("weight", 1.0))
            seq.cycle_type = int(d.get("cycle_type", CYCLE_CLAMP))
            seq.frequency = float(d.get("frequency", 1.0))
            seq.start_time = float(d["start_time"])
            seq.stop_time = float(d["stop_time"])
            seq.accum_root = d.get("accum_root") or root.name
            seq.manager = mgr.index
            other = d.get("keep_other")
            want = [[float(t), text] for t, text in d.get("text_keys") or []]
            tk = self.block(other.text_keys) if other is not None else None
            if isinstance(tk, NiTextKeyExtraData) and tk.index not in keep:
                keep.add(tk.index)              # the source sequence's own text key block, changed only when the keys differ
                if [[t, str(x)] for t, x in tk.keys] != [[t, str(x)] for t, x in want]:
                    tk.keys = want
            else:
                tk = self._new("NiTextKeyExtraData")
                tk.name = d.get("text_keys_name", "")
                tk.keys = want
            group = [seq, tk]
            def add_channel(ch):
                node = self.find_node(ch["node"])
                if ch.get("keep") is not None:
                    src = ch["keep"]
                    cb = ControlledBlock(src.interpolator, src.controller, src.priority, *src.strings())
                    kept = self.transform_channel(src)
                    keep.add(kept[0].index)
                    if kept[1] is not None:
                        keep.add(kept[1].index)
                    group.extend(b for b in kept if b is not None and b not in group)
                    report["kept_channels"] += 1
                else:
                    if node is None:
                        raise NifFormatError("sequence %s: the file has no node named %s" % (d["name"], ch["node"]))
                    ib, data = build_transform_channel(self, ch["samples"], steps=ch.get("steps"), skip=ch.get("skip"))
                    group.extend(b for b in (ib, data) if b is not None)
                    was = self.transform_channel(ch["replaces"]) if ch.get("replaces") is not None else None
                    if was is not None:
                        # the new blocks take the places of the channel they replace
                        if was[1] is not None and data is not None:
                            chan_slot[id(was[0])], chan_slot[id(was[1])] = [ib], [data]
                        else:
                            chan_slot[id(was[0])] = [b for b in (ib, data) if b is not None]
                    cb = ControlledBlock(ib, mtt.index, int(ch.get("priority", 0)), node.name, None, "NiTransformController", None, None)
                    report["new_channels"] += 1
                seq.blocks.append(cb)
                if node is None or ch.get("keep") is not None:
                    return                  # a kept channel is registered as the file had it (or not: robot part files
                                            # animate nodes of other files)
                if node.index not in mtt.targets and node.index != mtt.target:
                    if -1 in mtt.targets:
                        mtt.targets[mtt.targets.index(-1)] = node.index
                    else:
                        mtt.targets.append(node.index)
                    report["added_targets"].append(str(node.name))
                if not any(ref == node.index for _n, ref in pal.objects):
                    pal.objects.append([str(node.name), node.index])
                    report["added_palette"].append(str(node.name))

            todo = list(d.get("channels") or [])
            if other is not None:
                # the source sequence's order: its other channels are carried in place, its transform channels are
                # replaced by the def's channel for that node, or dropped when the def has none
                for cb in other.blocks:
                    if self.transform_channel(cb) is None:
                        seq.blocks.append(ControlledBlock(cb.interpolator, cb.controller, cb.priority, *cb.strings()))
                        report["carried_other"] += 1
                        continue
                    hit = None
                    for ch in todo:
                        if ch.get("keep") is cb or (ch.get("keep") is None and str(ch["node"]).lower() == str(cb.node_name or "").lower()):
                            hit = ch
                            break
                    if hit is not None:
                        todo.remove(hit)
                        if hit.get("keep") is None:
                            hit = dict(hit, replaces=cb)
                        add_channel(hit)
            for ch in todo:
                add_channel(ch)
            seq.array_grow_by = max(1, int(d.get("array_grow_by", other.array_grow_by if other is not None else 1)))
            if other is not None:
                seq.anim_notes = list(other.anim_notes)
            if all(b.index >= 0 for b in group[1:]):
                # nothing new below the sequence: the blocks keep the order they had in the file
                group = [seq] + sorted(group[1:], key=lambda b: b.index)
            seq._text = tk
            new_seq_blocks.append(group)
            made.append(seq)
            report["sequences"].append(str(seq.name))
        # which old blocks go: owned, not kept, and referenced by nothing outside the old sequences
        refs = self.referrers()
        remove = set()
        for i in sorted(owned - keep):
            users = refs.get(i, set()) - owned - {mgr.index}
            if not users:
                remove.add(i)
        # place the new blocks
        new_flat = []
        for group in new_seq_blocks:
            for b in group:
                if b not in new_flat:
                    new_flat.append(b)
        fresh = [b for b in new_flat if b.index < 0]
        if self.renumberable:
            # Every block stays where it is. A new sequence takes the place of the sequence it continues, with its
            # new blocks right behind it; a sequence that continues none goes behind the last sequence block.
            slot, loose = {}, []
            slotted = set(id(b) for bs in chan_slot.values() for b in bs)
            for group, d in zip(new_seq_blocks, defs):
                mine = [b for b in group if b.index < 0 and id(b) not in slotted]
                src = d.get("keep_other")
                if src is not None and id(src) not in slot:
                    slot[id(src)] = mine
                else:
                    loose.append(mine)
            seqish = set(id(b) for b in new_flat)
            order, last = [], None
            for b in self.blocks:
                if id(b) in slot:
                    order += slot[id(b)]
                    last = len(order)
                elif id(b) in chan_slot:
                    if b.index not in remove:
                        order.append(b)
                    order += chan_slot[id(b)]
                    last = len(order)
                elif b.index in remove:
                    continue
                else:
                    order.append(b)
                    if id(b) in seqish:
                        last = len(order)
            if last is None:
                last = max(order.index(mgr), order.index(mtt)) + 1
            for mine in loose:
                order[last:last] = mine
                last += len(mine)
            self._place(order, made, mgr)
        else:
            free = sorted(remove)
            order = list(self.blocks)
            for b in fresh:
                if free:
                    order[free.pop(0)] = b
                else:
                    order.append(b)
            for i in free:                  # more old blocks than new ones: an empty key block keeps the numbering
                filler = self._new("NiTransformData")
                order[i] = filler
                report["fillers"] += 1
            self._place(order, made, mgr, in_place=True)
            if report["fillers"]:
                log("NOTE: %d empty NiTransformData blocks fill the places of removed blocks, because this file has block types "
                    "whose references are not known (%s) and so cannot be renumbered." % (report["fillers"], ", ".join(self.unknown_types())))
        return report

    def _place(self, order, made=None, mgr=None, in_place=False):
        """Install a new block order that contains new blocks: number them, resolve the object references the
        builders left (interpolator and data objects), then fix the old references."""
        self._reindex()
        old_index = {id(b): b.index for b in self.blocks}
        new_index = {id(b): i for i, b in enumerate(order)}
        mapping = {old_index[id(b)]: new_index[id(b)] for b in order if id(b) in old_index}
        gone = set(old_index.values()) - set(mapping)

        def fn(v):
            if v in gone:
                return -1
            return mapping[v]
        for b in order:
            if id(b) in old_index:
                b.map_refs(fn)
        self.roots = [_m(fn, v) for v in self.roots]
        self.blocks = list(order)
        self._reindex()
        if made is None:
            return
        mgr_new = mgr.index
        for seq in made:
            seq.manager = mgr_new
            seq.text_keys = seq._text.index
            del seq._text
            for cb in seq.blocks:
                if isinstance(cb.interpolator, Block):
                    cb.interpolator = cb.interpolator.index
                else:
                    cb.interpolator = _m(fn, cb.interpolator)
                cb.controller = _m(fn, cb.controller)
        for b in self.blocks:
            if getattr(b, "_data_obj", None) is not None:
                b.data = b._data_obj.index
                del b._data_obj
        mgr.sequences = [s.index for s in made]

    # ------------------------------------------------------------ nodes
    def insert_node_above(self, child, name):
        """A new NiNode between a node (or shape) and its parent: identity transform, the child's flags, no collision.
        For animating something whose own node carries a collision object the game will not move. The new block
        sits right before the child; the palette gets it when the file has one. Returns the new node."""
        check_text(name)
        if not name or self.find_node(name) is not None:
            raise NifFormatError("the new node needs a name no other node of the file has (%s)" % name)
        parent = self.parent_of(child)
        if parent is None:
            raise NifFormatError("%s has no parent node to put a node under" % child.name)
        node = self._new("NiNode")
        node.name, node.flags = name, child.flags
        node.translation, node.scale = (0.0, 0.0, 0.0), 1.0
        node.rotation = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
        self._append(node)
        parent.children[parent.children.index(child.index)] = node.index
        node.children = [child.index]
        mgr = self.manager()
        pal = self.block(mgr.palette) if mgr is not None else None
        if isinstance(pal, NiDefaultAVObjectPalette):
            pal.objects.append([name, node.index])
        if self.renumberable:
            rest = [b for b in self.blocks if b is not node]
            at = rest.index(child)
            self._place(rest[:at] + [node] + rest[at:])
        return node

    def collision_under(self, node):
        """Names of the node itself and of the nodes and meshes below it that carry a collision object."""
        out, stack = [], [node]
        while stack:
            n = stack.pop(0)
            if getattr(n, "collision", -1) >= 0:
                out.append(str(n.name))
            for i in getattr(n, "children", []) or []:
                c = self.block(i)
                if c is not None and isinstance(c, SpecBlock) and (c.type in NODE_TYPES or c.type in SHAPE_TYPES):
                    stack.append(c)
        return out

    def remove_collision(self, node):
        """Take the collision object off a node. Its block goes, and its physics system when nothing else uses it
        (needs a file whose blocks can be renumbered). Returns the number of blocks removed."""
        co = self.block(node.collision)
        if co is None:
            return 0
        node.collision = -1
        gone = [co]
        phys = self.block(getattr(co, "data", -1))
        if phys is not None and not [u for u in self.referrers().get(phys.index, ()) if u != co.index]:
            gone.append(phys)
        if not self.renumberable:
            raise NifFormatError("this file has blocks whose references are not known, so blocks cannot be removed")
        self._place([b for b in self.blocks if b not in gone])
        return len(gone)

    # ------------------------------------------------------------ skin
    def skins(self):
        """[{"shape": block, "instance": block, "data": block, "bones": [node blocks]}] of the skinned shapes."""
        out = []
        for sh in self.blocks:
            if sh.type in SHAPE_TYPES and isinstance(sh, SpecBlock) and sh.skin >= 0:
                inst = self.block(sh.skin)
                if inst is not None and inst.type == "BSSkin::Instance" and isinstance(inst, SpecBlock):
                    out.append({"shape": sh, "instance": inst, "data": self.block(inst.data),
                                "bones": [self.block(i) for i in inst.bones]})
        return out

    def rebind_bones(self, mapping):
        """Bind skinned meshes to other bones: {old bone name: new bone name}. A bone here is a node block the skin
        instances point at; the engine finds the actor's bone by that node's name, so the node is renamed, and with
        it every place the file refers to it by name (sequences' controlled blocks and accum roots, the object
        palette). When the new name is already one of the file's bone nodes, the skin instances are pointed at that
        node instead. A new name that any other node or shape of the file has is refused. The skin-to-bone matrices
        stay, so the mesh keeps its place relative to the bone it rides. Returns the number of skin instance
        entries changed."""
        low = {k.lower(): v for k, v in mapping.items()}
        for v in mapping.values():
            check_text(v)
            if not v:
                raise NifFormatError("a bone needs a name")
        changed = 0
        bone_nodes = {}
        for sk in self.skins():
            for b in sk["bones"]:
                if b is not None:
                    bone_nodes[b.index] = b
        by_name = {(b.name or "").lower(): b for b in bone_nodes.values()}
        for new in mapping.values():
            other = self.find_node(new)
            if other is not None and other.index not in bone_nodes:
                raise NifFormatError("the file already has a %s named %s that is not a bone of its skin; a second one would be "
                                     "ambiguous" % (other.type, new))
        for sk in self.skins():
            inst = sk["instance"]
            for k, ref in enumerate(list(inst.bones)):
                b = self.block(ref)
                if b is None or (b.name or "").lower() not in low:
                    continue
                old = str(b.name)
                new = low[old.lower()]
                target = by_name.get(new.lower())
                if target is not None and target is not b:
                    inst.bones[k] = target.index
                else:
                    b.name = new
                    by_name[new.lower()] = b
                    for seq in self.by_type("NiControllerSequence"):
                        if isinstance(seq, NiControllerSequence):
                            for cb in seq.blocks:
                                if cb.node_name == old:
                                    cb.node_name = new
                            if seq.accum_root == old:
                                seq.accum_root = new
                    for pal in self.by_type("NiDefaultAVObjectPalette"):
                        if isinstance(pal, NiDefaultAVObjectPalette):
                            for o in pal.objects:
                                if o[0] == old and o[1] == b.index:
                                    o[0] = new
                changed += 1
        return changed


def check_text(text):
    """Refuse text a NIF cannot hold (its strings are single byte, latin-1)."""
    if text is None:
        return
    try:
        str(text).encode("latin-1")
    except UnicodeEncodeError:
        raise NifFormatError("%s has characters a NIF cannot hold (only Latin-1 letters and signs)" % ascii(str(text)))


def resample_times(doc, seq, cb, fps=30.0):
    """The times an edited channel is read at: every whole frame of the sequence, and the source channel's own key
    times. A source key within a thousandth of a frame of a whole frame stands in for that frame, at its own float32
    time (60 s into a sequence that is up to 4 microseconds off the grid, which a fast node shows); keys between
    frames are added (baked files have them); two keys a hair apart on one frame both stay (a jump the file means).
    The last time is the stop time."""
    n = int(math.floor((seq.stop_time - seq.start_time) * fps + 1e-6))
    near = {}
    extra = []
    ch = doc.transform_channel(cb) if cb is not None else None
    if ch is not None and ch[1] is not None:
        for t in ch[1].key_times():
            if seq.start_time <= t <= seq.stop_time:
                f = (t - seq.start_time) * fps
                if abs(f - round(f)) <= 1e-3:
                    near.setdefault(int(round(f)), []).append(t)
                else:
                    extra.append(t)
    times = list(extra)
    for i in range(n + 1):
        times += near.get(i) or [seq.start_time + i / fps]
    times = sorted(set(times))
    if seq.stop_time - times[-1] > 1e-6:
        times.append(seq.stop_time)
    else:
        times[-1] = seq.stop_time
    return times


def snap_times(times, key_times, tol):
    """times with each one replaced by the source key time within tol of it, when there is one (and no earlier time
    took it): a channel read from the scene then keeps the file's own float32 key times instead of grid times a few
    microseconds beside them."""
    keys = sorted(key_times)
    out, used = [], set()
    j = 0
    for t in times:
        while j < len(keys) and keys[j] < t - tol:
            j += 1
        best = None
        k = j
        while k < len(keys) and keys[k] <= t + tol:
            if k not in used and (best is None or abs(keys[k] - t) < abs(keys[best] - t)):
                best = k
            k += 1
        if best is not None and (not out or keys[best] > out[-1]):
            used.add(best)
            out.append(keys[best])
        else:
            out.append(t)
    return out


def float32_before(t):
    """The largest float32 below the float32 nearest to t (t > 0): the last instant before a key time."""
    bits = struct.unpack("<I", struct.pack("<f", t))[0]
    return struct.unpack("<f", struct.pack("<I", bits - 1))[0]


def _encode_part(times, values, pre, tol, allow_constant):
    """(key type, [(time, value tuple)]) for one part of a channel that moves. pre: {sample index: the part's value
    just before that sample}, for the samples the part jumps at (a stepped stretch ends there), or None.
    Every change a pure step (the value just before the jump is the sample before), and constant keys allowed:
    constant keys, one per change (and the first and last sample). Otherwise linear keys, one per sample; at a jump the
    value just before it gets a second key one float32 step before the jump, so the jump takes no time instead of
    sliding over a frame."""
    n = len(times)
    pre = pre or {}

    def differ(a, b):
        return max(abs(x - y) for x, y in zip(a, b)) > tol
    changed = [i for i in range(1, n) if differ(values[i], values[i - 1])]
    if allow_constant and pre and changed and all(i in pre and not differ(pre[i], values[i - 1]) for i in changed):
        keep = sorted(set([0] + changed + [n - 1]))
        return KEY_CONST, [(times[i], values[i]) for i in keep]
    keys = []
    for i in range(n):
        if i in pre and i > 0 and times[i] > 0 and differ(pre[i], values[i]):
            before = float32_before(times[i])
            if before > times[i - 1]:
                keys.append((before, tuple(pre[i])))
        keys.append((times[i], values[i]))
    return KEY_LINEAR, keys


def build_transform_channel(doc, samples, tol=1e-6, steps=None, skip=None):
    """A NiTransformInterpolator and its NiTransformData from samples [(time, (x, y, z), (w, x, y, z), scale)].
    Returns (interpolator, data or None). A part that moves gets keys and leaves the interpolator's own value unset; a
    part that stays still over the samples gets no keys and its value in the interpolator, as the vanilla files hold a
    still part. All three still: no data block. The data block's index is resolved when the blocks are placed.

    Keys are linear, one per sample, unless steps says where a part jumps: steps = {"t": pre, "r": pre, "s": pre}
    with pre = {sample index: the part's value just before that sample} ((x, y, z), (w, x, y, z), (scale,)).
    Translation and scale whose every change is a pure step are written as constant keys (vanilla has constant
    translation and scale groups); with steps and moving stretches mixed, and always for rotation (no vanilla file has
    constant quaternion keys), the jump is two linear keys one float32 step apart (vanilla baked files hold such pairs
    too). A key group has one key type, so the two cannot be mixed inside it."""
    if not samples:
        raise NifFormatError("a channel needs at least one sample")
    steps = steps or {}
    skip = skip or {}

    def part(name, times_, values_, pre_):
        """skip = {"t": indices, "r": indices, "s": indices}: samples that are no key for that part (readings taken
        between frames for another part's sake) are left out of its keys."""
        drop = skip.get(name) or ()
        if not drop:
            return times_, values_, pre_
        keep = [i for i in range(len(times_)) if i not in drop]
        new = {old: n for n, old in enumerate(keep)}
        return [times_[i] for i in keep], [values_[i] for i in keep], {new[i]: v for i, v in (pre_ or {}).items() if i in new}
    ib = doc._new("NiTransformInterpolator")
    t0, tr0, q0, s0 = samples[0]
    # keep the quaternion sign continuous, so linear keys take the short way
    quats = []
    prev = None
    for _t, _tr, q, _s in samples:
        q = quat_normalize(q)
        if prev is None and q[0] < 0:
            q = tuple(-c for c in q)
        if prev is not None and sum(a * b for a, b in zip(prev, q)) < 0:
            q = tuple(-c for c in q)
        quats.append(q)
        prev = q
    still_r = all(max(abs(a - b) for a, b in zip(q, quats[0])) <= tol for q in quats)
    still_t = all(max(abs(a - b) for a, b in zip(s[1], tr0)) <= tol for s in samples)
    still_s = all(abs(s[3] - s0) <= tol for s in samples)
    unset = -FLT_MAX
    ib.translation = tuple(float(v) for v in tr0) if still_t else (unset, unset, unset)
    ib.rotation = tuple(float(v) for v in quats[0]) if still_r else (unset, unset, unset, unset)
    ib.scale = float(s0) if still_s else unset
    ib.data = -1
    if still_r and still_t and still_s:
        return ib, None
    data = doc._new("NiTransformData")
    times = [s[0] for s in samples]
    if not still_r:
        pre = {}
        for i, q in (steps.get("r") or {}).items():
            q = quat_normalize(q)
            if i > 0 and sum(a * b for a, b in zip(quats[i - 1], q)) < 0:
                q = tuple(-c for c in q)
            pre[i] = q
        _kind, keys = _encode_part(*(part("r", times, quats, pre) + (tol, False)))
        data.rot_type = KEY_LINEAR
        data.quat_keys = [(t,) + tuple(v) for t, v in keys]
        data.rot_count = len(data.quat_keys)
    if not still_t:
        pre = {i: tuple(float(x) for x in v) for i, v in (steps.get("t") or {}).items()}
        kind, keys = _encode_part(*(part("t", times, [tuple(float(v) for v in s[1]) for s in samples], pre) + (tol, True)))
        data.translations = KeyGroup(3, kind, [(t,) + tuple(v) for t, v in keys])
    if not still_s:
        pre = {i: (float(v[0]),) for i, v in (steps.get("s") or {}).items()}
        kind, keys = _encode_part(*(part("s", times, [(float(s[3]),) for s in samples], pre) + (tol, True)))
        data.scales = KeyGroup(1, kind, [(t,) + tuple(v) for t, v in keys])
    ib._data_obj = data
    return ib, data


# --------------------------------------------------------------------------- reports

def describe(doc):
    """Lines that list the blocks, for logs and for comparing two files' structure."""
    out = []
    for b in doc.blocks:
        extra = ""
        if getattr(b, "name", None) is not None:
            extra = " %r" % str(b.name)
        if isinstance(b, NiControllerSequence):
            extra += " blocks=%d %.4f..%.4f %s" % (len(b.blocks), b.start_time, b.stop_time, CYCLE_NAMES.get(b.cycle_type, b.cycle_type))
        if isinstance(b, NiTransformData):
            extra += " rot=%s/%d trans=%s/%d scale=%s/%d" % (b.key_types()[0], len(b.quat_keys) or (len(b.xyz[0].keys) if b.xyz else 0),
                                                             b.key_types()[1], len(b.translations.keys), b.key_types()[2], len(b.scales.keys))
        out.append("[%3d] %s%s%s" % (b.index, b.type, extra, "" if b.refs_known else "  (raw, references not known)"))
    return out


def anim_census(doc, counter=None):
    """Counts of what the file's animation holds: {(what, detail): count}."""
    c = counter if counter is not None else {}

    def add(*key):
        c[key] = c.get(key, 0) + 1
    for b in doc.blocks:
        if isinstance(b, NiTransformData):
            r, t, s = b.key_types()
            add("rotation keys", r)
            add("translation keys", t)
            add("scale keys", s)
        elif isinstance(b, KeyDataBlock):
            add(b.type + " keys", KEY_TYPE_NAMES.get(b.keys.interp, "?"))
        elif "Interpolator" in b.type:
            add("interpolator", b.type)
    for s in doc.sequences():
        add("cycle type", CYCLE_NAMES.get(s.cycle_type, str(s.cycle_type)))
        for cb in s.blocks:
            add("controller type", str(cb.controller_type))
            ib = doc.block(cb.interpolator)
            add("controlled interpolator", ib.type if ib is not None else "none")
    return c


def compare_animation(a, b, fps=30.0):
    """Compare the sequences of two documents. Returns {"structure": [differences as text], "sequences": {name:
    {"translation", "rotation_deg", "scale": largest difference, "worst": (node, time)}}, "largest": {...}}.
    Structure: sequence names and order, start and stop time, cycle type, frequency, weight, accum root, text keys,
    and the controlled blocks (node, controller type, property, ids, priority). Values: every transform channel of
    a and b is evaluated at every key time of both and on every frame at fps (not at an instant within 10
    microseconds before another: see below); a part a channel does not drive counts as the node's rest value."""
    out = {"structure": [], "sequences": {}, "largest": {"translation": 0.0, "rotation_deg": 0.0, "scale": 0.0}}
    na_, nb_ = [str(s.name) for s in a.sequences()], [str(s.name) for s in b.sequences()]
    if na_ != nb_:
        out["structure"].append("sequence names: %s against %s" % (na_, nb_))

    def rest(doc, name):
        n = doc.find_node(name)
        if n is None:
            return (0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), 1.0
        return tuple(n.translation), rot_to_quat(n.rotation), n.scale
    by_place = na_ == nb_
    for i_seq, sa in enumerate(a.sequences()):
        sb = b.sequences()[i_seq] if by_place else b.sequence(sa.name)
        if sb is None:
            continue
        ia, ib = a.sequence_info(sa), b.sequence_info(sb)
        for k in ("start_time", "stop_time", "cycle_type", "frequency", "weight", "accum_root", "text_keys"):
            if ia[k] != ib[k]:
                out["structure"].append("%s %s: %r against %r" % (sa.name, k, ia[k], ib[k]))
        ra = [(r["node"], r["controller_type"], r["property_type"], r["controller_id"], r["interpolator_id"], r["priority"]) for r in ia["blocks"]]
        rb = [(r["node"], r["controller_type"], r["property_type"], r["controller_id"], r["interpolator_id"], r["priority"]) for r in ib["blocks"]]
        if ra != rb:
            out["structure"].append("%s controlled blocks: %r against %r" % (sa.name, ra, rb))
        row = {"translation": 0.0, "rotation_deg": 0.0, "scale": 0.0, "worst": None, "channels": 0}
        cbb = {}
        for cb in sb.blocks:
            if b.transform_channel(cb) is not None:
                cbb.setdefault(str(cb.node_name), cb)
        for cb in sa.blocks:
            ch = a.transform_channel(cb)
            other = cbb.get(str(cb.node_name))
            if ch is None or other is None:
                continue
            row["channels"] += 1
            times = set([sa.start_time, sa.stop_time])
            for doc, c in ((a, cb), (b, other)):
                d = doc.transform_channel(c)[1]
                if d is not None:
                    times.update(t for t in d.key_times() if sa.start_time <= t <= sa.stop_time)
            n = int(math.floor((sa.stop_time - sa.start_time) * fps + 1e-6))
            times.update(sa.start_time + i / fps for i in range(n + 1))
            r_a, r_b = rest(a, cb.node_name), rest(b, cb.node_name)
            # an instant within 10 microseconds before another one is left out: a jump sits there (two keys a float32
            # step apart, or a constant key), and which side of it such an instant falls on is not a difference
            ordered = sorted(times)
            ordered = [t for i, t in enumerate(ordered) if i == len(ordered) - 1 or ordered[i + 1] - t > 1e-5]
            for t in ordered:
                va, vb = a.sample_channel(cb, t), b.sample_channel(other, t)
                va = tuple(r_a[i] if va[i] is None else va[i] for i in range(3))
                vb = tuple(r_b[i] if vb[i] is None else vb[i] for i in range(3))
                dt = max(abs(x - y) for x, y in zip(va[0], vb[0]))
                dot = abs(sum(x * y for x, y in zip(quat_normalize(va[1]), quat_normalize(vb[1]))))
                dr = math.degrees(2.0 * math.acos(min(1.0, dot)))
                ds = abs(va[2] - vb[2])
                for key, v in (("translation", dt), ("rotation_deg", dr), ("scale", ds)):
                    if v > row[key]:
                        row[key] = v
                        if v > 1e-4:
                            row["worst"] = (str(cb.node_name), t, key)
        key = str(sa.name)
        if key in out["sequences"]:
            key = "%s #%d" % (key, i_seq)
        out["sequences"][key] = row
        for key in out["largest"]:
            out["largest"][key] = max(out["largest"][key], row[key])
    return out
