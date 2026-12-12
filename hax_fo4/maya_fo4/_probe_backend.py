"""_probe_backend.py: vendored copy of tools/research/hkx_probe.py (2026-11-14).

Fallback HKX reader and writer for maya_fo4.hkx_backend. Standard library only.
Do not import this module directly from tool code, go through hkx_backend, which
prefers the fo4hkx package when it is installed.

Changes against the research script:
  - pack_threecomp48 added.
  - encode_spline takes the rotation quantization (THREECOMP40 or THREECOMP48)
    and separate static tolerances for translation, rotation and scale.
The command line of the research script still works for debugging.
"""
import collections
import json
import math
import os
import struct
import sys

MAGIC = bytes.fromhex("57e0e05710c0c010")
ROT_NAMES = ["POLAR32", "THREECOMP40", "THREECOMP48", "THREECOMP24", "STRAIGHT16", "UNCOMPRESSED"]
ROT_SIZE = [4, 5, 6, 3, 2, 16]
ROT_ALIGN = [4, 1, 2, 1, 2, 4]
ANIM_TYPE = {0: "UNKNOWN", 1: "INTERLEAVED", 2: "MIRRORED", 3: "SPLINE", 4: "QUANTIZED", 5: "PREDICTIVE", 6: "REFERENCE_POSE"}
BLEND_HINT = {0: "NORMAL", 1: "ADDITIVE_DEPRECATED", 2: "ADDITIVE"}


class HkxError(Exception):
    pass


def align(x, a):
    return (x + a - 1) & ~(a - 1)


# --------------------------------------------------------------------------- packfile container

class Section:
    __slots__ = ("name", "start", "local_off", "global_off", "virtual_off", "exports_off", "imports_off", "end_off", "hdr_at", "pad")


class Packfile:
    """Container level: header, three sections, classnames, fixup tables."""

    def __init__(self, data, path=""):
        self.b = data
        self.path = path
        self.notes = []          # layout rule violations seen in this file
        b = data
        if len(b) < 0x40 or b[:8] != MAGIC:
            raise HkxError("not a packfile (magic %s)" % b[:8].hex())
        (self.user_tag, self.file_version) = struct.unpack_from("<ii", b, 8)
        self.layout = b[0x10:0x14]
        self.ptr_size = b[0x10]
        (self.num_sections, self.contents_section, self.contents_offset,
         self.contents_cn_section, self.contents_cn_offset) = struct.unpack_from("<5i", b, 0x14)
        self.version = b[0x28:0x38].split(b"\0")[0].decode("latin1")
        self.version_raw = b[0x28:0x38]
        self.flags, self.max_predicate, self.section_offset = struct.unpack_from("<ihh", b, 0x38)
        self.header_extra = b[0x40:0x40 + max(self.section_offset, 0)]
        if self.file_version != 11:
            raise HkxError("file version %d, expected 11" % self.file_version)
        if b[0x11] != 1:
            raise HkxError("big endian packfile")
        if self.ptr_size != 8:
            raise HkxError("pointer size %d layout (%s): not the 64-bit FO4 layout" % (self.ptr_size, self.layout.hex()))
        self.sections = []
        at = 0x40 + self.section_offset
        for i in range(self.num_sections):
            s = Section()
            s.hdr_at = at
            s.name = b[at:at + 19].split(b"\0")[0].decode("latin1")
            if b[at + 19] != 0xFF:
                self.notes.append("section tag byte 19 is not 0xFF")
            (s.start, s.local_off, s.global_off, s.virtual_off, s.exports_off, s.imports_off, s.end_off) = struct.unpack_from("<7I", b, at + 20)
            s.pad = b[at + 48:at + 64]
            if s.pad != b"\xff" * 16:
                self.notes.append("section header pad is not 16 x 0xFF")
            self.sections.append(s)
            at += 64
        self.sections_end = at
        names = [s.name for s in self.sections]
        if names != ["__classnames__", "__types__", "__data__"]:
            raise HkxError("unexpected sections %r" % names)
        self.cn, self.ty, self.data = self.sections
        if self.cn.start != at:
            self.notes.append("classnames do not start right after the section headers")
        self._read_classnames()
        self._read_fixups()

    def _read_classnames(self):
        b, s = self.b, self.cn
        self.classnames = {}     # name offset (section relative) -> (signature, name)
        self.class_order = []
        p, end = s.start, s.start + s.local_off
        while p < end and b[p] != 0xFF:
            sig = struct.unpack_from("<I", b, p)[0]
            if b[p + 4] != 0x09:
                raise HkxError("classname entry at 0x%X lacks the 0x09 separator" % p)
            z = b.index(b"\0", p + 5)
            name = b[p + 5:z].decode("latin1")
            self.classnames[p + 5 - s.start] = (sig, name)
            self.class_order.append((name, sig))
            p = z + 1
        self.cn_pad = b[p:end]
        if self.cn_pad.strip(b"\xff"):
            self.notes.append("classnames tail pad is not 0xFF")
        if (end - s.start) % 16:
            self.notes.append("classnames section size is not a multiple of 16")
        if not (s.local_off == s.global_off == s.virtual_off == s.exports_off == s.imports_off == s.end_off):
            self.notes.append("classnames section has fixup tables")

    def _read_fixups(self):
        b, s = self.b, self.data
        base = s.start
        self.local = {}
        self.glob = {}
        self.virtual = []        # (object offset, class name, signature)
        self.fix_pad_ok = True

        def table(a, e, n):
            out = []
            p = base + a
            stop = base + e
            if (e - a) % 16:
                self.notes.append("fixup table size is not a multiple of 16")
            while p + 4 * n <= stop:
                t = struct.unpack_from("<%dI" % n, b, p)
                if t[0] == 0xFFFFFFFF:
                    break
                out.append(t)
                p += 4 * n
            if b[p:stop].strip(b"\xff"):
                self.notes.append("fixup table pad is not 0xFF")
            return out

        for src, dst in table(s.local_off, s.global_off, 2):
            self.local[src] = dst
        for src, sec, dst in table(s.global_off, s.virtual_off, 3):
            self.glob[src] = (sec, dst)
        for src, sec, off in table(s.virtual_off, s.exports_off, 3):
            if sec != 0 or off not in self.classnames:
                raise HkxError("virtual fixup to unknown class name offset 0x%X" % off)
            sig, name = self.classnames[off]
            self.virtual.append((src, name, sig))
        if not (s.exports_off == s.imports_off == s.end_off):
            self.notes.append("data section has exports or imports")
        if s.start + s.end_off != len(b):
            self.notes.append("data section end is not the file end")
        if s.local_off % 16:
            self.notes.append("data payload size is not a multiple of 16")
        self.used = set()        # fixup sources this reader consumed
        self.objects = {off: name for off, name, _ in self.virtual}
        if self.contents_section != 2:
            raise HkxError("contents section index %d" % self.contents_section)
        if self.classnames.get(self.contents_cn_offset, (0, ""))[1] != "hkRootLevelContainer":
            raise HkxError("contents class is %r" % (self.classnames.get(self.contents_cn_offset),))

    # ---- typed access, offsets relative to the data section
    def u8(self, o): return self.b[self.data.start + o]
    def i8(self, o): return struct.unpack_from("<b", self.b, self.data.start + o)[0]
    def i16(self, o): return struct.unpack_from("<h", self.b, self.data.start + o)[0]
    def i32(self, o): return struct.unpack_from("<i", self.b, self.data.start + o)[0]
    def u32(self, o): return struct.unpack_from("<I", self.b, self.data.start + o)[0]
    def f32(self, o): return struct.unpack_from("<f", self.b, self.data.start + o)[0]
    def floats(self, o, n): return struct.unpack_from("<%df" % n, self.b, self.data.start + o)

    def ptr(self, o):
        """Target offset of the pointer stored at o, or None for null."""
        if struct.unpack_from("<Q", self.b, self.data.start + o)[0] != 0:
            self.notes.append("pointer slot at 0x%X is not zero on disk" % o)
        if o in self.local:
            self.used.add(o)
            return self.local[o]
        if o in self.glob:
            self.used.add(o)
            sec, dst = self.glob[o]
            if sec != 2:
                raise HkxError("global fixup into section %d" % sec)
            return dst
        return None

    def cstr(self, o):
        t = self.ptr(o)
        if t is None:
            return None
        a = self.data.start + t
        return self.b[a:self.b.index(b"\0", a)].decode("latin1")

    def array(self, o):
        """hkArray at o: (data offset or None, size). 16 bytes: ptr, int size, int capacityAndFlags."""
        size = self.i32(o + 8)
        cap = self.u32(o + 12)
        t = self.ptr(o)
        if cap != (0x80000000 | size):
            self.notes.append("hkArray capacityAndFlags 0x%08X with size %d" % (cap, size))
        if (t is None) != (size == 0):
            raise HkxError("hkArray at 0x%X: size %d but pointer %r" % (o, size, t))
        return t, size

    def expect_class(self, o, names):
        n = self.objects.get(o)
        if n not in names:
            raise HkxError("object at 0x%X is %r, expected %r" % (o, n, names))
        return n


# --------------------------------------------------------------------------- object model

def read_root(pf):
    root = pf.contents_offset
    pf.expect_class(root, ("hkRootLevelContainer",))
    t, n = pf.array(root + 0)
    out = []
    for i in range(n):
        e = t + 0x18 * i
        out.append({"name": pf.cstr(e), "className": pf.cstr(e + 8), "variant": pf.ptr(e + 0x10)})
    return out


def read_container(pf, o):
    pf.expect_class(o, ("hkaAnimationContainer",))
    r = {}
    for k, off in (("skeletons", 0x10), ("animations", 0x20), ("bindings", 0x30), ("attachments", 0x40), ("skins", 0x50)):
        t, n = pf.array(o + off)
        r[k] = [pf.ptr(t + 8 * i) for i in range(n)]
    return r


def read_skeleton(pf, o):
    pf.expect_class(o, ("hkaSkeleton",))
    sk = {"name": pf.cstr(o + 0x10)}
    t, n = pf.array(o + 0x18)
    sk["parentIndices"] = [pf.i16(t + 2 * i) for i in range(n)]
    t, n = pf.array(o + 0x28)
    sk["bones"] = [pf.cstr(t + 0x10 * i) for i in range(n)]
    sk["lockTranslation"] = [pf.u8(t + 0x10 * i + 8) for i in range(n)]
    t, n = pf.array(o + 0x38)
    sk["referencePose"] = [pf.floats(t + 0x30 * i, 12) for i in range(n)]
    t, n = pf.array(o + 0x48)
    sk["referenceFloats"] = list(pf.floats(t, n)) if n else []
    t, n = pf.array(o + 0x58)
    sk["floatSlots"] = [pf.cstr(t + 8 * i) for i in range(n)]
    t, n = pf.array(o + 0x68)
    sk["localFrames"] = [(read_local_frame(pf, pf.ptr(t + 0x10 * i)), pf.i16(t + 0x10 * i + 8)) for i in range(n)]
    t, n = pf.array(o + 0x78)
    sk["partitions"] = [(pf.cstr(t + 0x10 * i), pf.i16(t + 0x10 * i + 8), pf.i16(t + 0x10 * i + 10)) for i in range(n)]
    return sk


def read_local_frame(pf, o):
    """hkSimpleLocalFrame, 0x80 bytes: hkTransform at +0x10 (three rotation columns, then translation)."""
    pf.expect_class(o, ("hkSimpleLocalFrame",))
    t, n = pf.array(o + 0x50)
    return {"class": "hkSimpleLocalFrame", "transform": pf.floats(o + 0x10, 16), "children": [pf.ptr(t + 8 * i) for i in range(n)],
            "parentFrame": pf.ptr(o + 0x60), "group": pf.ptr(o + 0x68), "name": pf.cstr(o + 0x70)}


def read_binding(pf, o):
    pf.expect_class(o, ("hkaAnimationBinding",))
    bd = {"originalSkeletonName": pf.cstr(o + 0x10), "animation": pf.ptr(o + 0x18)}
    for k, off in (("transformTrackToBoneIndices", 0x20), ("floatTrackToFloatSlotIndices", 0x30), ("partitionIndices", 0x40)):
        t, n = pf.array(o + off)
        bd[k] = [pf.i16(t + 2 * i) for i in range(n)]
    bd["blendHint"] = pf.i8(o + 0x50)
    return bd


def read_reference_frame(pf, o):
    pf.expect_class(o, ("hkaDefaultAnimatedReferenceFrame",))
    rf = {"frameType": pf.i8(o + 0x10), "up": pf.floats(o + 0x20, 4), "forward": pf.floats(o + 0x30, 4), "duration": pf.f32(o + 0x40)}
    t, n = pf.array(o + 0x48)
    rf["samples"] = [pf.floats(t + 16 * i, 4) for i in range(n)]
    return rf


def read_animation(pf, o):
    cls = pf.expect_class(o, ("hkaSplineCompressedAnimation", "hkaInterleavedUncompressedAnimation", "hkaLosslessCompressedAnimation"))
    an = {"class": cls, "offset": o, "type": pf.i32(o + 0x10), "duration": pf.f32(o + 0x14),
          "numberOfTransformTracks": pf.i32(o + 0x18), "numberOfFloatTracks": pf.i32(o + 0x1C)}
    em = pf.ptr(o + 0x20)
    an["extractedMotion"] = read_reference_frame(pf, em) if em is not None else None
    t, n = pf.array(o + 0x28)
    tracks = []
    for i in range(n):
        e = t + 0x18 * i
        at, an_n = pf.array(e + 8)
        tracks.append({"trackName": pf.cstr(e), "annotations": [(pf.f32(at + 0x10 * j), pf.cstr(at + 0x10 * j + 8)) for j in range(an_n)]})
    an["annotationTracks"] = tracks
    if cls == "hkaSplineCompressedAnimation":
        (an["numFrames"], an["numBlocks"], an["maxFramesPerBlock"], an["maskAndQuantizationSize"]) = struct.unpack_from("<4i", pf.b, pf.data.start + o + 0x38)
        (an["blockDuration"], an["blockInverseDuration"], an["frameDuration"]) = pf.floats(o + 0x48, 3)
        an["pad54"] = pf.u32(o + 0x54)
        for k, off in (("blockOffsets", 0x58), ("floatBlockOffsets", 0x68), ("transformOffsets", 0x78), ("floatOffsets", 0x88)):
            t, n = pf.array(o + off)
            an[k] = list(struct.unpack_from("<%dI" % n, pf.b, pf.data.start + t)) if n else []
        t, n = pf.array(o + 0x98)
        an["dataOffset"] = t
        an["data"] = pf.b[pf.data.start + t:pf.data.start + t + n] if n else b""
        an["endian"] = pf.i32(o + 0xA8)
    elif cls == "hkaInterleavedUncompressedAnimation":
        t, n = pf.array(o + 0x38)
        an["transforms"] = pf.floats(t, 12 * n) if n else ()
        an["numTransforms"] = n
        t, n = pf.array(o + 0x48)
        an["floats"] = pf.floats(t, n) if n else ()
    elif cls == "hkaLosslessCompressedAnimation":
        D = pf.data.start
        for k, off, fmt in (("dynamicTranslations", 0x38, "f"), ("staticTranslations", 0x48, "f"), ("translationTypeAndOffsets", 0x58, "H"),
                            ("dynamicRotations", 0x68, "f"), ("staticRotations", 0x78, "f"), ("rotationTypeAndOffsets", 0x88, "H"),
                            ("dynamicScales", 0x98, "f"), ("staticScales", 0xA8, "f"), ("scaleTypeAndOffsets", 0xB8, "H"), ("floats", 0xC8, "f")):
            t, n = pf.array(o + off)
            an[k + ".count"] = n
            mult = 4 if k in ("translationTypeAndOffsets", "scaleTypeAndOffsets", "dynamicRotations", "staticRotations") else 1
            an[k] = struct.unpack_from("<%d%s" % (n * mult, fmt), pf.b, D + t) if n else ()
            an[k + ".align"] = (t % 16) if n else None
        an["numFrames"] = pf.i32(o + 0xD8)
        an["padDC"] = pf.u32(o + 0xDC)
    return an


def load(path):
    with open(path, "rb") as fh:
        return load_bytes(fh.read(), path)


def load_bytes(data, path=""):
    pf = Packfile(data, path)
    doc = {"pf": pf, "variants": read_root(pf), "containers": [], "skeletons": [], "animations": [], "bindings": [], "other": [], "localFrames": []}
    for v in doc["variants"]:
        cls = pf.objects.get(v["variant"])
        if cls == "hkaAnimationContainer":
            c = read_container(pf, v["variant"])
            doc["containers"].append(c)
            doc["skeletons"] += [read_skeleton(pf, s) for s in c["skeletons"]]
            doc["animations"] += [read_animation(pf, a) for a in c["animations"]]
            doc["bindings"] += [read_binding(pf, x) for x in c["bindings"]]
        elif cls == "hkMemoryResourceContainer":
            o = v["variant"]
            ha, hn = pf.array(o + 0x20)
            ca, cnum = pf.array(o + 0x30)
            doc["other"].append({"class": cls, "name": pf.cstr(o + 0x10), "parent": pf.ptr(o + 0x18), "resourceHandles": hn, "children": cnum})
        elif cls == "hkSimpleLocalFrame":
            lf = read_local_frame(pf, v["variant"])
            doc["other"].append({"class": cls, "name": lf["name"], "children": len(lf["children"]), "hasParent": lf["parentFrame"] is not None, "hasGroup": lf["group"] is not None})
            doc["localFrames"].append(lf)
        else:
            doc["other"].append({"class": cls})
    return doc


# --------------------------------------------------------------------------- spline decoder

def unpack_rot(fmt, d, p):
    """One quantized quaternion (x, y, z, w) at data offset p."""
    if fmt == 1:    # THREECOMP40: 3 x 12 bit, 2 bit index of the dropped component, 1 bit sign
        v = int.from_bytes(d[p:p + 5], "little")
        k = 0.70710678118654752 / 2047.0
        c = [((v & 0xFFF) - 2047) * k, (((v >> 12) & 0xFFF) - 2047) * k, (((v >> 24) & 0xFFF) - 2047) * k]
        idx = (v >> 36) & 3
        s = 1.0 - c[0] * c[0] - c[1] * c[1] - c[2] * c[2]
        m = math.sqrt(s) if s > 0 else 0.0
        if (v >> 38) & 1:
            m = -m
        c.insert(idx, m)
        return c
    if fmt == 2 or fmt == 3:    # THREECOMP48 (3 x u16) and THREECOMP24 (3 x u8)
        if fmt == 2:
            a, b_, c_ = struct.unpack_from("<3H", d, p)
            top, lim, sh, mid, k = 0x8000, 0x7FFF, 15, 16383.0, 0.70710678118654752 / 16383.0
        else:
            a, b_, c_ = d[p], d[p + 1], d[p + 2]
            top, lim, sh, mid, k = 0x80, 0x7F, 7, 63.0, 0.70710678118654752 / 63.0
        idx = ((b_ >> sh) << 1) | (a >> sh)
        c = [((a & lim) - mid) * k, ((b_ & lim) - mid) * k, ((c_ & lim) - mid) * k]
        s = 1.0 - c[0] * c[0] - c[1] * c[1] - c[2] * c[2]
        m = math.sqrt(s) if s > 0 else 0.0
        if c_ & top:
            m = -m
        c.insert(idx, m)
        return c
    if fmt == 5:
        return list(struct.unpack_from("<4f", d, p))
    if fmt == 4:    # STRAIGHT16: four nibbles, renormalised
        c = [((d[p] & 15) - 7) / 7.0, ((d[p] >> 4) - 7) / 7.0, ((d[p + 1] & 15) - 7) / 7.0, ((d[p + 1] >> 4) - 7) / 7.0]
        n = math.sqrt(sum(x * x for x in c)) or 1.0
        return [x / n for x in c]
    if fmt == 0:    # POLAR32
        v = struct.unpack_from("<I", d, p)[0]
        w = 1.0 - (((v >> 18) & 0x3FF) / 1023.0) ** 2
        rest = v & 0x3FFFF
        r = math.isqrt(rest)
        rem = rest - r * r
        theta = (r / 511.0) * (math.pi / 2)
        phi = (rem / (2.0 * r)) * (math.pi / 2) if r else 0.0
        e = math.sqrt(max(0.0, 1.0 - w * w))
        q = [math.cos(phi) * math.sin(theta) * e, math.sin(phi) * math.sin(theta) * e, math.cos(theta) * e, w]
        sg = v >> 28
        return [-q[i] if (sg >> i) & 1 else q[i] for i in range(4)]
    raise HkxError("rotation quantization %d" % fmt)


def read_knots(d, p):
    """NURBS header: u16 n (control points minus one), u8 degree, n + degree + 2 knot bytes."""
    n = d[p] | (d[p + 1] << 8)
    deg = d[p + 2]
    cnt = n + deg + 2
    return n, deg, d[p + 3:p + 3 + cnt], p + 3 + cnt


def find_span(n, deg, knots, qt):
    """Knot span the engine picks for the truncated local frame qt (0x1419B2C30)."""
    if qt >= knots[n + 1]:
        return n
    if qt <= knots[0]:
        return deg
    lo, hi = deg, n + 1
    mid = (lo + hi) >> 1
    while not (knots[mid] <= qt < knots[mid + 1]):
        if qt >= knots[mid]:
            lo = mid
        else:
            hi = mid
        mid = (lo + hi) // 2
    return mid


def de_boor(deg, knots, span, ctrl, u):
    """B-spline value at u. ctrl[i] are tuples, knots are the stored bytes (frame units)."""
    d = [list(ctrl[span - deg + i]) for i in range(deg + 1)]
    for r in range(1, deg + 1):
        for j in range(deg, r - 1, -1):
            a0 = knots[span - deg + j]
            den = knots[span + 1 + j - r] - a0
            al = (u - a0) / den if den else 0.0
            dj, dp = d[j], d[j - 1]
            for c in range(len(dj)):
                dj[c] = dp[c] + (dj[c] - dp[c]) * al
    return d[deg]


class Channel:
    """One decoded channel of one track in one block: a constant or a B-spline."""
    __slots__ = ("const", "n", "deg", "knots", "ctrl")

    def at(self, u):
        if self.ctrl is None:
            return self.const
        span = find_span(self.n, self.deg, self.knots, int(u))
        return de_boor(self.deg, self.knots, span, self.ctrl, u)


def read_vector(d, p, mask, width, default):
    """Translation, scale (3 lanes) or float track (lane 0). Returns (Channel, new offset)."""
    ch = Channel()
    ch.ctrl = None
    ch.n = ch.deg = 0
    ch.knots = None
    spline = mask & 0xF0
    if spline:
        ch.n, ch.deg, ch.knots, p = read_knots(d, p)
    p = align(p, 4)
    static = [default] * 3
    lo = [0.0] * 3
    hi = [0.0] * 3
    for ax in range(3):
        if mask & (1 << ax):
            static[ax] = struct.unpack_from("<f", d, p)[0]
            p += 4
        elif mask & (0x10 << ax):
            lo[ax], hi[ax] = struct.unpack_from("<2f", d, p)
            p += 8
    if not spline:
        ch.const = static
        return ch, p
    axes = [ax for ax in range(3) if mask & (0x10 << ax) and not mask & (1 << ax)]
    # The engine counts spline lanes as popcount(mask bits 4..6); a lane with both bits set would still
    # occupy control point storage. Vanilla files never set both, checked in the census.
    lanes = [ax for ax in range(3) if mask & (0x10 << ax)]
    fmt = "<%d%s" % (len(lanes), "H" if width == 2 else "B")
    scale = 1.0 / (65535.0 if width == 2 else 255.0)
    step = len(lanes) * width
    ctrl = []
    for i in range(ch.n + 1):
        raw = struct.unpack_from(fmt, d, p + i * step)
        v = list(static)
        for li, ax in enumerate(lanes):
            if ax in axes:
                v[ax] = lo[ax] + (hi[ax] - lo[ax]) * raw[li] * scale
        ctrl.append(v)
    ch.ctrl = ctrl
    ch.const = None
    return ch, p + (ch.n + 1) * step


def read_rotation(d, p, mask, fmt):
    ch = Channel()
    ch.ctrl = None
    ch.n = ch.deg = 0
    ch.knots = None
    size, al = ROT_SIZE[fmt], ROT_ALIGN[fmt]
    if mask & 0xF0:
        ch.n, ch.deg, ch.knots, p = read_knots(d, p)
        p = align(p, al)
        ch.ctrl = [unpack_rot(fmt, d, p + i * size) for i in range(ch.n + 1)]
        ch.const = None
        return ch, p + (ch.n + 1) * size
    if mask & 0x0F:
        p = align(p, al)
        ch.const = unpack_rot(fmt, d, p)
        return ch, p + size
    ch.const = [0.0, 0.0, 0.0, 1.0]
    return ch, p


def parse_block(an, blk, stats=None):
    """Walk one block. Returns (transform channels [(T, R, S)], float channels, end offsets)."""
    d = an["data"]
    nt, nf = an["numberOfTransformTracks"], an["numberOfFloatTracks"]
    base = an["blockOffsets"][blk]
    p = base + an["maskAndQuantizationSize"]
    tracks = []
    for t in range(nt):
        q, pm, rm, sm = d[base + 4 * t:base + 4 * t + 4]
        pq, rq, sq = q & 3, (q >> 2) & 0xF, q >> 6
        if pq > 1 or sq > 1 or rq > 5:
            raise HkxError("track %d quantization byte 0x%02X" % (t, q))
        tch, p = read_vector(d, p, pm, pq + 1, 0.0)
        p = align(p, 4)
        rch, p = read_rotation(d, p, rm, rq)
        p = align(p, 4)
        sch, p = read_vector(d, p, sm, sq + 1, 1.0)
        p = align(p, 4)
        tracks.append((tch, rch, sch))
        if stats is not None:
            stats["posQuant"][("BITS8", "BITS16")[pq]] += 1 if pm & 0xF0 else 0
            stats["scaleQuant"][("BITS8", "BITS16")[sq]] += 1 if sm & 0xF0 else 0
            stats["rotQuant"][ROT_NAMES[rq]] += 1
            stats["rotQuantDynamic"][ROT_NAMES[rq]] += 1 if rm & 0xF0 else 0
            stats["rotMask"]["0x%02X" % rm] += 1
            stats["posMaskKind"][mask_kind(pm)] += 1
            stats["scaleMaskKind"][mask_kind(sm)] += 1
            stats["rotKind"]["spline" if rm & 0xF0 else "static" if rm & 0x0F else "identity"] += 1
            if (pm & 0x07) & (pm >> 4) or (sm & 0x07) & (sm >> 4):
                stats["flags"]["axis with both static and spline bits"] += 1
            if (pm | sm) & 0x88:
                stats["flags"]["vector mask bit 3 or 7 set"] += 1
            for ch in (tch, rch, sch):
                if ch.ctrl is not None:
                    stats["degree"][ch.deg] += 1
                    stats["flags"]["knots non uniform"] += 0 if is_plain_knots(ch) else 1
    transform_end = p
    floats = []
    fend = None
    if nf:
        fp = base + an["floatBlockOffsets"][blk]
        if stats is not None and fp != transform_end:
            stats["flags"]["float data does not follow transform data"] += 1
        for k in range(nf):
            fm = d[base + 4 * nt + k]
            fq = (fm >> 1) & 3
            if fq > 1:
                raise HkxError("float track %d quantization" % k)
            fch, fp = read_vector(d, fp, fm & 0xF9, fq + 1, 0.0)
            fp = align(fp, 4)
            floats.append(fch)
            if stats is not None:
                stats["floatKind"]["spline" if fm & 0xF0 else "static" if fm & 1 else "zero"] += 1
        fend = fp
    return tracks, floats, (transform_end, fend)


def mask_kind(m):
    sp, st = (m >> 4) & 7, m & 7
    if sp:
        return "spline%d+static%d" % (bin(sp).count("1"), bin(st).count("1"))
    if st:
        return "static%d" % bin(st).count("1")
    return "default"


def is_plain_knots(ch):
    """True when the knot vector is clamped (degree+1 repeats at both ends)."""
    k, deg, n = ch.knots, ch.deg, ch.n
    return len(set(k[:deg + 1])) == 1 and len(set(k[n + 1:])) == 1


def block_of_frame(an, f):
    nf, mf = an["numFrames"], an["maxFramesPerBlock"]
    fi = min(f, nf - 2) if nf >= 2 else 0
    fi = max(fi, 0)
    blk = min(fi // (mf - 1), an["numBlocks"] - 1)
    return blk, f - blk * (mf - 1)


def decode_spline(an, stats=None):
    """All frames. Returns (frames[f][track] = (T xyz, R xyzw normalised, S xyz), floats[f][k], max |1-|q||)."""
    nfr = an["numFrames"]
    blocks = [parse_block(an, b, stats) for b in range(an["numBlocks"])]
    if stats is not None:
        check_block_sizes(an, blocks, stats)
    frames, ffr = [], []
    worst = 0.0
    for f in range(nfr):
        blk, u = block_of_frame(an, f)
        tracks, floats, _ = blocks[blk]
        row = []
        for tch, rch, sch in tracks:
            q = rch.at(u)
            n = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
            worst = max(worst, abs(1.0 - n))
            if n > 0:
                q = [c / n for c in q]
            row.append((tuple(tch.at(u)), tuple(q), tuple(sch.at(u))))
        frames.append(row)
        ffr.append([c.at(u)[0] for c in floats])
    return frames, ffr, worst


def check_block_sizes(an, blocks, stats):
    """Each block must end exactly where the next one starts (or at the data end), 16 byte aligned."""
    offs = an["blockOffsets"] + [len(an["data"])]
    for b, (_, _, (tend, fend)) in enumerate(blocks):
        end = fend if fend is not None else tend
        gap = offs[b + 1] - align(end, 16)
        if gap == 16 and b == len(blocks) - 1:
            stats["flags"]["16 spare bytes after the last block"] += 1     # Havok's THREECOMP40 read guard
        elif gap != 0:
            stats["flags"]["block end mismatch"] += 1
        if any(an["data"][end:offs[b + 1]]):
            stats["flags"]["nonzero block pad"] += 1


def decode_interleaved(an):
    nt = an["numberOfTransformTracks"]
    tr = an["transforms"]
    nfr = an["numTransforms"] // nt if nt else 0
    frames = []
    worst = 0.0
    for f in range(nfr):
        row = []
        for t in range(nt):
            o = 12 * (f * nt + t)
            q = tr[o + 4:o + 8]
            n = math.sqrt(sum(c * c for c in q))
            worst = max(worst, abs(1.0 - n))
            row.append((tuple(tr[o:o + 3]), tuple(q), tuple(tr[o + 8:o + 11])))
        frames.append(row)
    return frames, worst


def decode_lossless(an, stats=None):
    """hkaLosslessCompressedAnimation. Each component entry is a u16: low 2 bits type
    (0 clear, 1 static, 2 dynamic), upper 14 bits index. A dynamic index addresses the
    per-frame row: value = dynamic[index + frame * stride]."""
    nt, nfr = an["numberOfTransformTracks"], an["numFrames"]
    tt, st, rt = an["translationTypeAndOffsets"], an["scaleTypeAndOffsets"], an["rotationTypeAndOffsets"]
    problems = []
    if not (len(tt) == len(st) == 4 * nt and len(rt) == nt):
        raise HkxError("lossless type tables do not have one entry per track")

    def stride(table):
        return sum(1 for e in table if e & 3 == 2)

    ts, ss, rs = stride(tt), stride(st), stride(rt)
    if nfr > 0:
        for name, dyn, counted in (("translation", "dynamicTranslations", ts), ("scale", "dynamicScales", ss), ("rotation", "dynamicRotations", rs)):
            real, rem = divmod(an[dyn + ".count"], nfr)
            if rem == 0 and real > counted:
                if stats is not None:
                    stats["anomaly"]["%s row holds %d values, table marks %d dynamic" % (name, real, counted)] += 1
                if name == "translation":
                    ts = real
                elif name == "scale":
                    ss = real
                else:
                    rs = real
    for name, dyn, stat, table, s in (("translation", "dynamicTranslations", "staticTranslations", tt, ts),
                                      ("scale", "dynamicScales", "staticScales", st, ss),
                                      ("rotation", "dynamicRotations", "staticRotations", rt, rs)):
        nstat = sum(1 for e in table if e & 3 == 1)
        if an[dyn + ".count"] != s * nfr:
            problems.append("%s dynamic count %d, expected stride %d x frames %d" % (name, an[dyn + ".count"], s, nfr))
        if an[stat + ".count"] != nstat:
            problems.append("%s static count %d, expected %d" % (name, an[stat + ".count"], nstat))
        nd = ns = 0     # indices are handed out in table order, separately per type
        for e in table:
            if e & 3 == 2:
                if e >> 2 != nd:
                    problems.append("%s dynamic index out of sequence" % name)
                    break
                nd += 1
            elif e & 3 == 1:
                if e >> 2 != ns:
                    problems.append("%s static index out of sequence" % name)
                    break
                ns += 1
            elif e & 3 == 3 or e >> 2:
                problems.append("%s entry 0x%04X" % (name, e))
                break
        if stats is not None:
            for i, e in enumerate(table):
                if name == "rotation" or i % 4 != 3:
                    stats[name + "Type"][("clear", "static", "dynamic", "type3")[e & 3]] += 1
    if any(tt[3::4]) or any(st[3::4]):
        problems.append("fourth component of a vector entry is used")
    dT, sT, dS, sS, dR, sR = (an[k] for k in ("dynamicTranslations", "staticTranslations", "dynamicScales", "staticScales", "dynamicRotations", "staticRotations"))

    def scalar(e, stat, dyn, s, f, ident):
        k = e & 3
        return stat[e >> 2] if k == 1 else dyn[(e >> 2) + f * s] if k == 2 else ident

    frames = []
    worst = 0.0
    for f in range(nfr):
        row = []
        for t in range(nt):
            T = tuple(scalar(tt[4 * t + c], sT, dT, ts, f, 0.0) for c in range(3))
            S = tuple(scalar(st[4 * t + c], sS, dS, ss, f, 1.0) for c in range(3))
            e = rt[t]
            if e & 3 == 1:
                q = sR[4 * (e >> 2):4 * (e >> 2) + 4]
            elif e & 3 == 2:
                i = 4 * ((e >> 2) + f * rs)
                q = dR[i:i + 4]
            else:
                q = (0.0, 0.0, 0.0, 1.0)
            worst = max(worst, abs(1.0 - math.sqrt(sum(c * c for c in q))))
            row.append((T, tuple(q), S))
        frames.append(row)
    nfl = an["numberOfFloatTracks"]
    if an["floats.count"] != nfl * nfr:
        problems.append("float count %d, expected %d tracks x %d frames" % (an["floats.count"], nfl, nfr))
    return frames, worst, problems


# --------------------------------------------------------------------------- checks and census

def new_stats():
    keys = ("posQuant", "scaleQuant", "rotQuant", "rotQuantDynamic", "rotMask", "posMaskKind", "scaleMaskKind", "rotKind", "degree", "flags", "floatKind")
    return {k: collections.Counter() for k in keys}


def check_file(path, decode, census):
    """Parse one file, run the sanity checks, feed the census. Returns a list of problems."""
    doc = load(path)
    pf = doc["pf"]
    problems = list(pf.notes)
    c = census
    c["header"][(pf.layout.hex(), pf.version, pf.section_offset, pf.max_predicate, pf.flags, pf.user_tag, pf.header_extra.hex(), pf.version_raw[-1])] += 1
    c["classSets"][tuple(n for n, _ in pf.class_order)] += 1
    for n, sig in pf.class_order:
        c["signatures"][(n, "0x%08X" % sig)] += 1
    c["variants"][tuple((v["name"], v["className"]) for v in doc["variants"])] += 1
    c["counts"][(len(doc["skeletons"]), len(doc["animations"]), len(doc["bindings"]))] += 1
    for o in doc["other"]:
        c["other"][json.dumps(o, sort_keys=True)] += 1
    for cont in doc["containers"]:
        if cont["attachments"] or cont["skins"]:
            c["flags"]["container with attachments or skins"] += 1
    by_off = {a["offset"]: a for a in doc["animations"]}
    for bd in doc["bindings"]:
        an = by_off.get(bd["animation"])
        if an is None:
            problems.append("binding points at no animation")
            continue
        nt = an["numberOfTransformTracks"]
        nb = len(bd["transformTrackToBoneIndices"])
        c["blendHint"][BLEND_HINT.get(bd["blendHint"], bd["blendHint"])] += 1
        c["skeletonName"][bd["originalSkeletonName"]] += 1
        c["trackCounts"][(bd["originalSkeletonName"], nt, an["numberOfFloatTracks"])] += 1
        c["bindingShape"][("identity" if bd["transformTrackToBoneIndices"] == list(range(nb)) else "empty" if nb == 0 else "remapped",
                           len(bd["floatTrackToFloatSlotIndices"]), len(bd["partitionIndices"]))] += 1
        if nb not in (0, nt):
            problems.append("binding has %d track indices for %d transform tracks" % (nb, nt))
        if len(bd["floatTrackToFloatSlotIndices"]) not in (0, an["numberOfFloatTracks"]):
            problems.append("binding float index count differs from float track count")
    for an in doc["animations"]:
        c["animClass"][an["class"]] += 1
        c["animType"][ANIM_TYPE.get(an["type"], an["type"])] += 1
        nt = an["numberOfTransformTracks"]
        nann = sum(len(t["annotations"]) for t in an["annotationTracks"])
        c["annotationTracks"]["tracks == transform tracks" if len(an["annotationTracks"]) == nt else "tracks %d vs %d" % (len(an["annotationTracks"]), nt)] += 1
        c["annotationUse"]["none" if nann == 0 else "1-5" if nann <= 5 else "6-20" if nann <= 20 else ">20"] += 1
        for ti, t in enumerate(an["annotationTracks"]):
            c["annotationTrackName"]["empty string" if t["trackName"] == "" else "null" if t["trackName"] is None else "named"] += 1
            if t["annotations"]:
                c["annotationTrackIndex"][ti if ti < 3 else "3+"] += 1
            for _, text in t["annotations"]:
                c["annotationVocab"][(text or "").split(".")[0].strip()] += 1
        rf = an["extractedMotion"]
        if rf is None:
            c["referenceFrame"]["none"] += 1
        else:
            c["referenceFrame"]["samples %s" % ("1" if len(rf["samples"]) == 1 else "0" if not rf["samples"] else ">1")] += 1
            c["referenceFrameUp"][tuple(round(x, 4) for x in rf["up"])] += 1
            c["referenceFrameForward"][tuple(round(x, 4) for x in rf["forward"])] += 1
            c["referenceFrameType"][rf["frameType"]] += 1
            if abs(rf["duration"] - an["duration"]) > 1e-5:
                c["flags"]["reference frame duration differs from animation"] += 1
        if an["class"] == "hkaSplineCompressedAnimation":
            nfr, mf, nbk = an["numFrames"], an["maxFramesPerBlock"], an["numBlocks"]
            fd = an["frameDuration"]
            c["maxFramesPerBlock"][mf] += 1
            c["fps"][round(1.0 / fd, 2) if fd > 0 else 0] += 1
            c["endian"][an["endian"]] += 1
            c["offsetArrays"][(len(an["blockOffsets"]) == nbk, len(an["floatBlockOffsets"]) == nbk, len(an["transformOffsets"]), len(an["floatOffsets"]))] += 1
            if an["type"] != 3:
                problems.append("spline animation with type %d" % an["type"])
            if abs(an["duration"] - (nfr - 1) * fd) > 1e-4 * max(1.0, an["duration"]):
                problems.append("duration %.6f is not (frames-1)*frameDuration %.6f" % (an["duration"], (nfr - 1) * fd))
            if nbk != max(1, math.ceil((nfr - 1) / (mf - 1))):
                problems.append("numBlocks %d for %d frames at %d per block" % (nbk, nfr, mf))
            if an["maskAndQuantizationSize"] != align(4 * nt + an["numberOfFloatTracks"], 4):
                problems.append("maskAndQuantizationSize %d" % an["maskAndQuantizationSize"])
            if abs(an["blockDuration"] - (mf - 1) * fd) > 1e-5 * max(1.0, an["blockDuration"]) or abs(an["blockInverseDuration"] * an["blockDuration"] - 1.0) > 1e-4:
                problems.append("block duration fields are inconsistent")
            if an["pad54"]:
                c["flags"]["nonzero pad at +0x54"] += 1
            if an["dataOffset"] is not None and an["dataOffset"] % 16:
                c["flags"]["spline data not 16 aligned"] += 1
            c["frames"]["1" if nfr == 1 else "2" if nfr == 2 else "3-255" if nfr < 256 else "256+"] += 1
            if decode:
                st = new_stats()
                frames, ffr, worst = decode_spline(an, st)
                for k, v in st.items():
                    c.setdefault("spline." + k, collections.Counter()).update(v)
                for name in ("block end mismatch",):
                    if st["flags"][name]:
                        problems.append("%s x%d" % (name, st["flags"][name]))
                if len(frames) != nfr or any(len(r) != nt for r in frames):
                    problems.append("decoded frame or track count is wrong")
                if worst > 0.02:
                    problems.append("quaternion length off by %.4f before normalisation" % worst)
                c["quatWorst"]["<1e-3" if worst < 1e-3 else "<1e-2" if worst < 1e-2 else "<2e-2" if worst < 2e-2 else ">=2e-2"] += 1
                for r in frames:
                    for T, R, S in r:
                        if not all(math.isfinite(x) for x in T + R + S):
                            problems.append("non finite value decoded")
                            break
                c["decoded"]["files"] += 1
                c["decoded"]["frames"] += nfr
                c["decoded"]["trackFrames"] += nfr * nt
        elif an["class"] == "hkaLosslessCompressedAnimation":
            st = collections.defaultdict(collections.Counter)
            frames, worst, lp = decode_lossless(an, st)
            problems += lp
            for k, v in st.items():
                c["lossless." + k].update(v)
            nfr = an["numFrames"]
            c["lossless.frames"]["1" if nfr == 1 else "2" if nfr == 2 else "3-255" if nfr < 256 else "256+"] += 1
            c["lossless.fps(frames-1)"][round((nfr - 1) / an["duration"], 2) if an["duration"] > 0 else 0] += 1
            c["lossless.pad"][an["padDC"]] += 1
            for k in an:
                if k.endswith(".align") and an[k] is not None:
                    c["lossless.align"][(k, an[k])] += 1
            if worst > 0.02:
                problems.append("lossless quaternion length off by %.4f" % worst)
            c["quatWorstLossless"]["<1e-5" if worst < 1e-5 else "<1e-3" if worst < 1e-3 else "<2e-2" if worst < 2e-2 else ">=2e-2"] += 1
            if len(frames) != nfr or any(len(r) != nt for r in frames):
                problems.append("decoded frame or track count is wrong")
            c["decoded"]["losslessFiles"] += 1
        elif an["class"] == "hkaInterleavedUncompressedAnimation":
            if nt and an["numTransforms"] % nt:
                problems.append("interleaved transform count is not a multiple of the track count")
            frames, worst = decode_interleaved(an)
            c["interleavedFrames"][len(frames)] += 1
            c["decoded"]["interleavedFiles"] += 1
            if len(an["floats"]) != an["numberOfFloatTracks"] * len(frames):
                problems.append("interleaved float count")
            if worst > 0.02:
                problems.append("interleaved quaternion length off by %.4f" % worst)
            if len(frames) > 1:
                c["fps"][round((len(frames) - 1) / an["duration"], 2) if an["duration"] > 0 else 0] += 1
    for sk in doc["skeletons"]:
        c["skeletons"][(sk["name"], len(sk["bones"]), len(sk["floatSlots"]), len(sk["referenceFloats"]), len(sk["localFrames"]), len(sk["partitions"]))] += 1
        if not (len(sk["bones"]) == len(sk["parentIndices"]) == len(sk["referencePose"])):
            problems.append("skeleton array lengths differ")
    # Layout proof: every fixup inside the file was consumed by a typed field read.
    spare = unexplained_fixups(pf)
    if spare:
        problems.append("%d fixups not explained by the layouts, first at 0x%X" % (len(spare), min(spare)))
    for off, name, _ in pf.virtual:
        c["objectClasses"][name] += 1
    return problems


KNOWN_CLASSES = {"hkRootLevelContainer", "hkaAnimationContainer", "hkaSkeleton", "hkaAnimationBinding", "hkaSplineCompressedAnimation",
                 "hkaInterleavedUncompressedAnimation", "hkaLosslessCompressedAnimation", "hkaDefaultAnimatedReferenceFrame",
                 "hkMemoryResourceContainer", "hkSimpleLocalFrame"}


def unexplained_fixups(pf):
    """Fixup sources inside objects of the classes this reader models that no typed field read used.
    An object spans from its virtual fixup offset to the next object. Zero means the layouts account
    for every pointer the file stores in those objects."""
    import bisect
    starts = sorted(pf.objects)
    out = []
    for src in list(pf.local) + list(pf.glob):
        if src in pf.used:
            continue
        i = bisect.bisect_right(starts, src) - 1
        if i >= 0 and pf.objects[starts[i]] in KNOWN_CLASSES:
            out.append(src)
    return out


def iter_files(roots):
    for r in roots:
        if os.path.isfile(r):
            yield r
            continue
        for dp, dn, fn in os.walk(r):
            dn.sort()
            for f in sorted(fn):
                if f.lower().endswith(".hkx"):
                    yield os.path.join(dp, f)


def is_animation_file(path):
    """Cheap filter: a packfile whose classnames mention hkaAnimationContainer."""
    with open(path, "rb") as fh:
        head = fh.read(0x400)
    return head[:8] == MAGIC and b"hkaAnimationContainer" in head


def cmd_prove(args):
    roots, limit, every, out = [], None, 1, None
    it = iter(args)
    for a in it:
        if a == "--limit":
            limit = int(next(it))
        elif a == "--decode-every":
            every = int(next(it))
        elif a == "--json":
            out = next(it)
        else:
            roots.append(a)
    census = collections.defaultdict(collections.Counter)
    ok = fail = skipped = 0
    failures = []
    n = 0
    for path in iter_files(roots):
        if not is_animation_file(path):
            skipped += 1
            continue
        if limit is not None and n >= limit:
            break
        n += 1
        try:
            problems = check_file(path, every > 0 and n % every == 0, census)
        except (HkxError, struct.error, IndexError, ValueError, ZeroDivisionError) as e:
            problems = ["%s: %s" % (type(e).__name__, e)]
        if problems:
            fail += 1
            failures.append((path, problems[:4]))
        else:
            ok += 1
    print("files with an animation container: %d   pass: %d   fail: %d   other hkx skipped: %d" % (n, ok, fail, skipped))
    reasons = collections.Counter()
    first = {}
    for path, problems in failures:
        key = "".join(ch if not ch.isdigit() else "#" for ch in problems[0])
        reasons[key] += 1
        first.setdefault(key, (path, problems[0]))
    for key, n_ in reasons.most_common(30):
        print("FAIL x%d: %s\n      first: %s" % (n_, first[key][1], first[key][0]))
    for key in sorted(census):
        print("\n[%s]" % key)
        for k, v in census[key].most_common(40):
            print("  %8d  %s" % (v, k))
        if len(census[key]) > 40:
            print("  ... %d more keys" % (len(census[key]) - 40))
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"pass": ok, "fail": fail, "failures": failures,
                       "census": {k: [[str(a), b] for a, b in v.most_common()] for k, v in census.items()}}, fh, indent=1)
    return 0 if fail == 0 else 1


def cmd_dump(args):
    path = args[0]
    show_tracks = "--tracks" in args
    nframes = int(args[args.index("--frames") + 1]) if "--frames" in args else 2
    doc = load(path)
    pf = doc["pf"]
    print("file      ", path, len(pf.b), "bytes")
    print("header     userTag=%d version=%d layout=%s sections=%d contents=(%d,0x%X) contentsClass=(%d,0x%X) '%s' flags=%d maxPredicate=%d sectionOffset=%d extra=%s"
          % (pf.user_tag, pf.file_version, pf.layout.hex(" "), pf.num_sections, pf.contents_section, pf.contents_offset, pf.contents_cn_section,
             pf.contents_cn_offset, pf.version, pf.flags, pf.max_predicate, pf.section_offset, pf.header_extra.hex()))
    for s in pf.sections:
        print("section    %-15s hdr@0x%X start=0x%X local=0x%X global=0x%X virtual=0x%X exports=0x%X imports=0x%X end=0x%X"
              % (s.name, s.hdr_at, s.start, s.local_off, s.global_off, s.virtual_off, s.exports_off, s.imports_off, s.end_off))
    for off, (sig, name) in sorted(pf.classnames.items()):
        print("class      nameOff=0x%03X sig=0x%08X %s" % (off, sig, name))
    print("fixups     local=%d global=%d virtual=%d" % (len(pf.local), len(pf.glob), len(pf.virtual)))
    for off, name, sig in pf.virtual:
        print("object     data+0x%05X (file 0x%05X) %s" % (off, pf.data.start + off, name))
    for src, (sec, dst) in sorted(pf.glob.items()):
        print("global     0x%05X -> section %d + 0x%05X (%s)" % (src, sec, dst, pf.objects.get(dst)))
    for v in doc["variants"]:
        print("variant    name=%r className=%r -> 0x%X" % (v["name"], v["className"], v["variant"]))
    for o in doc["other"]:
        print("other     ", o)
    for sk in doc["skeletons"]:
        print("skeleton   %r bones=%d floatSlots=%d refFloats=%d partitions=%r" % (sk["name"], len(sk["bones"]), len(sk["floatSlots"]), len(sk["referenceFloats"]), sk["partitions"]))
        if show_tracks:
            for i, (n, p) in enumerate(zip(sk["bones"], sk["parentIndices"])):
                rp = sk["referencePose"][i]
                print("   %3d parent=%3d lock=%d %-28s T=(%.4f %.4f %.4f %.4f) R=(%.4f %.4f %.4f %.4f) S=(%.3f %.3f %.3f %.3f)" % ((i, p, sk["lockTranslation"][i], n) + tuple(rp)))
            for i, n in enumerate(sk["floatSlots"]):
                print("   float slot %d %s" % (i, n))
    for bd in doc["bindings"]:
        idx = bd["transformTrackToBoneIndices"]
        print("binding    skeleton=%r blendHint=%s trackToBone=%d (identity=%s) floatToSlot=%r partitions=%r"
              % (bd["originalSkeletonName"], BLEND_HINT.get(bd["blendHint"]), len(idx), idx == list(range(len(idx))), bd["floatTrackToFloatSlotIndices"], bd["partitionIndices"]))
    for an in doc["animations"]:
        print("animation  %s type=%s duration=%.6f transformTracks=%d floatTracks=%d annotationTracks=%d"
              % (an["class"], ANIM_TYPE.get(an["type"]), an["duration"], an["numberOfTransformTracks"], an["numberOfFloatTracks"], len(an["annotationTracks"])))
        rf = an["extractedMotion"]
        if rf:
            print("   referenceFrame type=%d up=%r forward=%r duration=%.6f samples=%d first=%r last=%r"
                  % (rf["frameType"], rf["up"], rf["forward"], rf["duration"], len(rf["samples"]), rf["samples"][:1], rf["samples"][-1:]))
        for ti, t in enumerate(an["annotationTracks"]):
            if t["annotations"] or (show_tracks and ti < 4):
                print("   annotation track %d %r: %r" % (ti, t["trackName"], t["annotations"][:12]))
        if an["class"] == "hkaSplineCompressedAnimation":
            print("   numFrames=%d numBlocks=%d maxFramesPerBlock=%d maskAndQuantizationSize=%d blockDuration=%.6f blockInverseDuration=%.6f frameDuration=%.8f (%.3f fps) endian=%d"
                  % (an["numFrames"], an["numBlocks"], an["maxFramesPerBlock"], an["maskAndQuantizationSize"], an["blockDuration"], an["blockInverseDuration"],
                     an["frameDuration"], 1 / an["frameDuration"] if an["frameDuration"] else 0, an["endian"]))
            print("   blockOffsets=%r floatBlockOffsets=%r transformOffsets=%r floatOffsets=%r dataSize=%d"
                  % (an["blockOffsets"][:8], an["floatBlockOffsets"][:8], an["transformOffsets"][:8], an["floatOffsets"][:8], len(an["data"])))
            st = new_stats()
            frames, ffr, worst = decode_spline(an, st)
            print("   decoded %d frames, worst |1-|q|| before normalisation %.2e" % (len(frames), worst))
            for k in ("rotQuant", "rotKind", "posMaskKind", "scaleMaskKind", "posQuant", "degree", "floatKind", "flags"):
                print("   %-14s %s" % (k, dict(st[k])))
            if show_tracks:
                d = an["data"]
                base = an["blockOffsets"][0]
                for t in range(an["numberOfTransformTracks"]):
                    q, pm, rm, sm = d[base + 4 * t:base + 4 * t + 4]
                    print("   track %3d quant=0x%02X pos=0x%02X rot=0x%02X scale=0x%02X" % (t, q, pm, rm, sm))
        elif an["class"] == "hkaLosslessCompressedAnimation":
            frames, worst, lp = decode_lossless(an)
            ffr = []
            print("   lossless numFrames=%d (fps by frames-1: %.3f) worst |1-|q|| %.2e problems=%r" % (an["numFrames"], (an["numFrames"] - 1) / an["duration"] if an["duration"] else 0, worst, lp))
            for k in ("dynamicTranslations", "staticTranslations", "translationTypeAndOffsets", "dynamicRotations", "staticRotations", "rotationTypeAndOffsets", "dynamicScales", "staticScales", "scaleTypeAndOffsets", "floats"):
                print("   %-26s count=%-6d first=%r" % (k, an[k + ".count"], an[k][:8]))
        else:
            frames, worst = decode_interleaved(an)
            ffr = []
            print("   interleaved frames=%d transforms=%d floats=%d" % (len(frames), an["numTransforms"], len(an["floats"])))
        for f in range(min(nframes, len(frames))):
            for t in range(min(4 if not show_tracks else 999, len(frames[f]))):
                T, R, S = frames[f][t]
                print("   f%-3d t%-3d T=(% .5f % .5f % .5f) R=(% .5f % .5f % .5f % .5f) S=(%.4f %.4f %.4f)" % ((f, t) + T + R + S))
            if ffr and ffr[f]:
                print("   f%-3d floats %r" % (f, ffr[f]))
    print("unexplained fixups: %d   layout notes: %r" % (len(unexplained_fixups(pf)), pf.notes))
    return 0


def cmd_refpose(args):
    """Compare a clip frame with the skeleton reference pose, bone by bone."""
    anim, skel = load(args[0]), load(args[1])
    f = int(args[args.index("--frame") + 1]) if "--frame" in args else 0
    sk = skel["skeletons"][0]
    an, bd = anim["animations"][0], anim["bindings"][0]
    frames = decode_spline(an)[0] if an["class"] == "hkaSplineCompressedAnimation" else decode_interleaved(an)[0]
    idx = bd["transformTrackToBoneIndices"] or list(range(an["numberOfTransformTracks"]))
    print("clip %r tracks=%d, skeleton %r bones=%d" % (bd["originalSkeletonName"], len(idx), sk["name"], len(sk["bones"])))
    dts, angs = [], []
    for t, bone in enumerate(idx):
        T, R, S = frames[f][t]
        rp = sk["referencePose"][bone]
        dt = math.dist(T, rp[0:3])
        dot = abs(sum(a * b for a, b in zip(R, rp[4:8])))
        ang = math.degrees(2 * math.acos(min(1.0, dot)))
        dts.append(dt)
        angs.append(ang)
        print("%3d %-28s dT=%8.4f dR=%7.2f deg  T=(% .3f % .3f % .3f) ref=(% .3f % .3f % .3f) S=(%.3f %.3f %.3f)" % ((bone, sk["bones"][bone], dt, ang) + T + tuple(rp[0:3]) + S))
    dts.sort()
    angs.sort()
    print("median dT %.4f, 90th pct dT %.4f; median dR %.2f deg, 90th pct dR %.2f deg" % (dts[len(dts) // 2], dts[int(len(dts) * 0.9)], angs[len(angs) // 2], angs[int(len(angs) * 0.9)]))
    return 0


def cmd_omitted(args):
    """What does an omitted component mean? Compare vanilla spline masks with the skeleton reference pose.
    omitted SKELETON DIR_OR_FILE... : only clips with blendHint NORMAL whose track count fits the skeleton."""
    sk = load(args[0])["skeletons"][0]
    ref = sk["referencePose"]
    eps = 1e-4
    cnt = collections.Counter()
    examples = {}
    bones_omit_nonzero = collections.Counter()
    for path in iter_files(args[1:]):
        if not is_animation_file(path):
            continue
        try:
            doc = load(path)
        except HkxError:
            continue
        if not doc["animations"] or not doc["bindings"]:
            continue
        an, bd = doc["animations"][0], doc["bindings"][0]
        if an["class"] != "hkaSplineCompressedAnimation" or bd["blendHint"] != 0:
            continue
        idx = bd["transformTrackToBoneIndices"] or list(range(an["numberOfTransformTracks"]))
        if max(idx, default=0) >= len(ref):
            continue
        cnt["clips"] += 1
        tracks, _, _ = parse_block(an, 0)
        d = an["data"]
        base = an["blockOffsets"][0]
        for t, bone in enumerate(idx):
            q, pm, rm, sm = d[base + 4 * t:base + 4 * t + 4]
            rp = ref[bone]
            tch, rch, sch = tracks[t]
            for ax in range(3):
                refv = rp[ax]
                if not (pm & (0x11 << ax)):
                    k = "T omitted, reference is zero" if abs(refv) < eps else "T omitted, reference is NOT zero"
                    cnt[k] += 1
                    if abs(refv) >= eps:
                        bones_omit_nonzero[sk["bones"][bone]] += 1
                        examples.setdefault(k, (path, sk["bones"][bone], ax, refv))
                elif pm & (1 << ax) and not pm & (0x10 << ax):
                    v = tch.const[ax] if tch.ctrl is None else tch.ctrl[0][ax]
                    if v == 0.0:
                        cnt["T static stored as exact 0.0"] += 1
                    elif abs(v - refv) < eps:
                        cnt["T static stored, equals nonzero reference"] += 1
                    else:
                        cnt["T static stored, differs from reference"] += 1
            rq = rp[4:8]
            ref_ident = abs(abs(rq[3]) - 1.0) < 1e-5
            if rm == 0:
                k = "R omitted, reference is identity" if ref_ident else "R omitted, reference is NOT identity"
                cnt[k] += 1
                if not ref_ident:
                    bones_omit_nonzero[sk["bones"][bone] + " (R)"] += 1
                    examples.setdefault(k, (path, sk["bones"][bone], rq))
            elif not rm & 0xF0:
                v = rch.const
                dot = abs(sum(a * b for a, b in zip(v, rq)))
                if abs(abs(v[3]) - 1.0) < 1e-6:
                    cnt["R static stored as identity"] += 1
                elif dot > 1 - 1e-6:
                    cnt["R static stored, equals non identity reference"] += 1
                else:
                    cnt["R static stored, differs from reference"] += 1
            for ax in range(3):
                if not (sm & (0x11 << ax)):
                    cnt["S omitted, reference is one" if abs(rp[8 + ax] - 1.0) < eps else "S omitted, reference is NOT one"] += 1
    print("skeleton %r, %d bones" % (sk["name"], len(ref)))
    for k, v in sorted(cnt.items()):
        print("  %9d  %s" % (v, k))
    for k, v in examples.items():
        print("  example:", k, v)
    print("  bones with an omitted component whose reference is not identity:", bones_omit_nonzero.most_common(12))
    return 0


# --------------------------------------------------------------------------- writer (proof of the layout rules)

SIGNATURES = {"hkClass": 0x33D42383, "hkClassMember": 0xB0EFA719, "hkClassEnum": 0x8A3609CF, "hkClassEnumItem": 0xCE6F8A6C,
              "hkRootLevelContainer": 0x2772C11E, "hkaAnimationContainer": 0x26859F4C, "hkaSplineCompressedAnimation": 0x8C3B5F7E,
              "hkaLosslessCompressedAnimation": 0x278BFFE8, "hkaInterleavedUncompressedAnimation": 0xA5EFF3F2,
              "hkaDefaultAnimatedReferenceFrame": 0x60F8E0B8, "hkaAnimationBinding": 0x0FAF9150, "hkMemoryResourceContainer": 0x1DE13A73,
              "hkSimpleLocalFrame": 0x798ADF92, "hkaSkeleton": 0xFEC1CEDB}


class Writer:
    """Builds the __data__ section the way the vanilla files are laid out:
    an object body starts 16 aligned and is padded to 16; an array body starts 16 aligned and has no end pad; a string is written
    where the cursor is and then padded to 16; nested data of a struct array follows the whole array
    body, element by element; child objects follow the parent and all its data, depth first."""

    def __init__(self):
        self.buf = bytearray()
        self.local = []
        self.glob = []           # (source offset, target object key)
        self.virtual = []        # (offset, class name)
        self.placed = {}

    def pad(self, a=16):
        self.buf += b"\0" * (align(len(self.buf), a) - len(self.buf))

    def body(self, size):
        self.pad(16)
        o = len(self.buf)
        self.buf += b"\0" * size
        self.pad(16)
        return o

    def put(self, o, fmt, *v):
        struct.pack_into(fmt, self.buf, o, *v)

    def array(self, slot, payload, count):
        """Fill the hkArray header at slot and append its body. An empty array keeps a null pointer."""
        self.put(slot + 8, "<iI", count, 0x80000000 | count)
        if count:
            self.pad(16)
            self.local.append((slot, len(self.buf)))
            o = len(self.buf)
            self.buf += payload
            return o
        return None

    def string(self, slot, text):
        if text is None:
            return
        self.local.append((slot, len(self.buf)))
        self.buf += text.encode("latin1") + b"\0"
        self.pad(16)

    def obj(self, key, cls, size):
        o = self.body(size)
        self.placed[key] = o
        self.virtual.append((o, cls))
        return o


def build_packfile(doc):
    """Serialise a parsed animation file again. doc is the dict load() returns."""
    w = Writer()
    pending = []     # object keys still to write, in pointer order

    def write_animation(an):
        cls = an["class"]
        o = w.obj(("anim", id(an)), cls, {"hkaSplineCompressedAnimation": 0xB0, "hkaLosslessCompressedAnimation": 0xE0, "hkaInterleavedUncompressedAnimation": 0x58}[cls])
        w.put(o + 0x10, "<ifii", an["type"], an["duration"], an["numberOfTransformTracks"], an["numberOfFloatTracks"])
        kids = []
        if an["extractedMotion"] is not None:
            w.glob.append((o + 0x20, ("rf", id(an["extractedMotion"]))))
            kids.append(("rf", an["extractedMotion"]))
        tracks = an["annotationTracks"]
        t = w.array(o + 0x28, b"\0" * (0x18 * len(tracks)), len(tracks))
        for i, tr in enumerate(tracks):
            e = t + 0x18 * i
            w.string(e, tr["trackName"])
            a = w.array(e + 8, b"\0" * (0x10 * len(tr["annotations"])), len(tr["annotations"]))
            for j, (time, text) in enumerate(tr["annotations"]):
                w.put(a + 0x10 * j, "<f", time)
            for j, (time, text) in enumerate(tr["annotations"]):
                w.string(a + 0x10 * j + 8, text)
        if cls == "hkaSplineCompressedAnimation":
            w.put(o + 0x38, "<4i3f", an["numFrames"], an["numBlocks"], an["maxFramesPerBlock"], an["maskAndQuantizationSize"],
                  an["blockDuration"], an["blockInverseDuration"], an["frameDuration"])
            for k, off in (("blockOffsets", 0x58), ("floatBlockOffsets", 0x68), ("transformOffsets", 0x78), ("floatOffsets", 0x88)):
                w.array(o + off, struct.pack("<%dI" % len(an[k]), *an[k]), len(an[k]))
            w.array(o + 0x98, an["data"], len(an["data"]))
            w.put(o + 0xA8, "<i", an["endian"])
        elif cls == "hkaLosslessCompressedAnimation":
            for k, off, fmt in (("dynamicTranslations", 0x38, "f"), ("staticTranslations", 0x48, "f"), ("translationTypeAndOffsets", 0x58, "H"),
                                ("dynamicRotations", 0x68, "f"), ("staticRotations", 0x78, "f"), ("rotationTypeAndOffsets", 0x88, "H"),
                                ("dynamicScales", 0x98, "f"), ("staticScales", 0xA8, "f"), ("scaleTypeAndOffsets", 0xB8, "H"), ("floats", 0xC8, "f")):
                w.array(o + off, struct.pack("<%d%s" % (len(an[k]), fmt), *an[k]), an[k + ".count"])
            w.put(o + 0xD8, "<i", an["numFrames"])
        else:
            w.array(o + 0x38, struct.pack("<%df" % len(an["transforms"]), *an["transforms"]), an["numTransforms"])
            w.array(o + 0x48, struct.pack("<%df" % len(an["floats"]), *an["floats"]), len(an["floats"]))
        for kind, rf in kids:
            r = w.obj(("rf", id(rf)), "hkaDefaultAnimatedReferenceFrame", 0x60)
            w.put(r + 0x10, "<b", rf["frameType"])
            w.put(r + 0x20, "<8ff", *(rf["up"] + rf["forward"] + (rf["duration"],)))
            flat = [c for smp in rf["samples"] for c in smp]
            w.array(r + 0x48, struct.pack("<%df" % len(flat), *flat), len(rf["samples"]))

    def write_binding(bd, anim_key):
        o = w.obj(("bind", id(bd)), "hkaAnimationBinding", 0x58)
        w.string(o + 0x10, bd["originalSkeletonName"])
        w.glob.append((o + 0x18, anim_key))
        for k, off in (("transformTrackToBoneIndices", 0x20), ("floatTrackToFloatSlotIndices", 0x30), ("partitionIndices", 0x40)):
            w.array(o + off, struct.pack("<%dh" % len(bd[k]), *bd[k]), len(bd[k]))
        w.put(o + 0x50, "<b", bd["blendHint"])

    root = w.obj("root", "hkRootLevelContainer", 0x10)
    variants = doc["variants"]
    t = w.array(root, b"\0" * (0x18 * len(variants)), len(variants))
    for i, v in enumerate(variants):
        w.string(t + 0x18 * i, v["name"])
        w.string(t + 0x18 * i + 8, v["className"])
        w.glob.append((t + 0x18 * i + 0x10, ("variant", i)))
    ci = 0
    li = 0
    for i, v in enumerate(variants):
        if v["className"] == "hkaAnimationContainer":
            cont = doc["containers"][ci]
            ci += 1
            if cont["skeletons"] or cont["attachments"] or cont["skins"]:
                raise HkxError("writer handles animation only containers")
            o = w.obj(("variant", i), "hkaAnimationContainer", 0x60)
            anims = doc["animations"]
            binds = doc["bindings"]
            w.put(o + 0x18, "<iI", 0, 0x80000000)
            a = w.array(o + 0x20, b"\0" * (8 * len(anims)), len(anims))
            b_ = w.array(o + 0x30, b"\0" * (8 * len(binds)), len(binds))
            w.put(o + 0x48, "<iI", 0, 0x80000000)
            w.put(o + 0x58, "<iI", 0, 0x80000000)
            for j, an in enumerate(anims):
                w.glob.append((a + 8 * j, ("anim", id(an))))
            for j, bd in enumerate(binds):
                w.glob.append((b_ + 8 * j, ("bind", id(bd))))
            for an in anims:
                write_animation(an)
            by_off = {an["offset"]: ("anim", id(an)) for an in anims}
            for bd in binds:
                write_binding(bd, by_off[bd["animation"]])
        elif v["className"] == "hkMemoryResourceContainer":
            o = w.obj(("variant", i), "hkMemoryResourceContainer", 0x40)
            w.put(o + 0x28, "<iI", 0, 0x80000000)
            w.put(o + 0x38, "<iI", 0, 0x80000000)
            w.string(o + 0x10, "")
        elif v["className"] == "hkSimpleLocalFrame":
            lf = doc["localFrames"][li]
            li += 1
            if lf["children"] or lf["parentFrame"] is not None or lf["group"] is not None:
                raise HkxError("writer handles a lone local frame only")
            o = w.obj(("variant", i), "hkSimpleLocalFrame", 0x80)
            w.put(o + 0x10, "<16f", *lf["transform"])
            w.put(o + 0x58, "<iI", 0, 0x80000000)
            w.string(o + 0x70, lf["name"])
        else:
            raise HkxError("writer does not handle variant class %s" % v["className"])
    w.pad(16)
    return assemble(w)


def assemble(w):
    """Header, section headers, classnames and fixup tables around a finished data section."""
    names = ["hkClass", "hkClassMember", "hkClassEnum", "hkClassEnumItem"]
    for _, cls in w.virtual:
        if cls not in names:
            names.append(cls)
    cn = bytearray()
    name_off = {}
    for n in names:
        cn += struct.pack("<IB", SIGNATURES[n], 0x09)
        name_off[n] = len(cn)
        cn += n.encode("latin1") + b"\0"
    cn += b"\xff" * (align(len(cn), 16) - len(cn))

    def table(rows):
        t = b"".join(struct.pack("<%dI" % len(r), *r) for r in rows)
        return t + b"\xff" * (align(len(t), 16) - len(t))

    local = table(w.local)
    glob = table(sorted((src, 2, w.placed[key]) for src, key in w.glob))
    virt = table([(o, 0, name_off[cls]) for o, cls in w.virtual])
    cn_start = 0x50 + 3 * 0x40
    data_start = cn_start + len(cn)
    n = len(w.buf)
    head = MAGIC + struct.pack("<ii", 0, 11) + bytes([8, 1, 0, 1]) + struct.pack("<5i", 3, 2, 0, 0, name_off["hkRootLevelContainer"])
    head += b"hk_2014.1.0-r1\0\xff" + struct.pack("<ihh", 0, 21, 16) + struct.pack("<I", 20) + b"\0" * 12

    def section(tag, start, offs):
        return tag.encode() + b"\0" * (19 - len(tag)) + b"\xff" + struct.pack("<7I", start, *offs) + b"\xff" * 16

    head += section("__classnames__", cn_start, [len(cn)] * 6)
    head += section("__types__", data_start, [0] * 6)
    e = n + len(local) + len(glob) + len(virt)
    head += section("__data__", data_start, [n, n + len(local), n + len(local) + len(glob), e, e, e])
    return bytes(head) + bytes(cn) + bytes(w.buf) + local + glob + virt


def cmd_rewrite(args):
    """Parse every animation file, serialise it again, and compare the bytes."""
    same = diff = skipped = 0
    first = []
    kinds = collections.Counter()
    for path in iter_files(args):
        if not is_animation_file(path):
            continue
        try:
            doc = load(path)
            if doc["skeletons"] or not doc["animations"]:
                skipped += 1
                continue
            out = build_packfile(doc)
        except HkxError as e:
            skipped += 1
            kinds[str(e)[:60]] += 1
            continue
        if out == doc["pf"].b:
            same += 1
            kinds[doc["animations"][0]["class"] + " identical"] += 1
        else:
            diff += 1
            src = doc["pf"].b
            at = next((i for i in range(min(len(out), len(src))) if out[i] != src[i]), min(len(out), len(src)))
            if len(first) < 8:
                first.append("%s: sizes %d vs %d, first difference at file offset 0x%X" % (path, len(src), len(out), at))
    print("byte identical: %d   different: %d   skipped: %d" % (same, diff, skipped))
    for k, v in kinds.most_common():
        print("  %7d  %s" % (v, k))
    for f in first:
        print("  DIFF", f)
    return 0 if diff == 0 else 1


# --------------------------------------------------------------------------- reference encoders

def pack_threecomp40(q):
    """Quaternion (x, y, z, w) to the 5 byte THREECOMP40 form."""
    idx = max(range(4), key=lambda i: abs(q[i]))
    rest = [q[i] for i in range(4) if i != idx]
    k = 2047.0 / 0.70710678118654752
    v = 0
    for i, c in enumerate(rest):
        v |= max(0, min(4094, int(round(c * k)) + 2047)) << (12 * i)
    v |= idx << 36
    if q[idx] < 0:
        v |= 1 << 38
    return v.to_bytes(5, "little")


def pack_threecomp48(q):
    """Quaternion (x, y, z, w) to the 6 byte THREECOMP48 form (inverse of unpack_rot format 2)."""
    idx = max(range(4), key=lambda i: abs(q[i]))
    rest = [q[i] for i in range(4) if i != idx]
    k = 16383.0 / 0.70710678118654752
    v = [max(0, min(32766, int(round(c * k)) + 16383)) for c in rest]
    v[0] |= (idx & 1) << 15
    v[1] |= (idx >> 1) << 15
    if q[idx] < 0:
        v[2] |= 0x8000
    return struct.pack("<3H", *v)


def encode_spline(frames, fps, float_frames=None, max_frames_per_block=256, eps=1e-6, rot_quant=1,
                  eps_t=None, eps_r=None, eps_s=None):
    """Simplest valid spline encoding: degree 1, one knot per frame, 16 bit vectors, THREECOMP40
    rotations. frames[f][track] = (T, R xyzw, S). Returns the hkaSplineCompressedAnimation fields.
    A component that never leaves its identity value is cleared, a constant one is stored once."""
    nfr = len(frames)
    if nfr < 2:
        raise HkxError("a spline clip needs at least two frames")
    if rot_quant not in (1, 2):
        raise HkxError("the probe encoder writes THREECOMP40 (1) or THREECOMP48 (2) rotations only")
    eps_t = eps if eps_t is None else eps_t
    eps_r = eps if eps_r is None else eps_r
    eps_s = eps if eps_s is None else eps_s
    pack_rot = pack_threecomp40 if rot_quant == 1 else pack_threecomp48
    rot_align = ROT_ALIGN[rot_quant]
    nt = len(frames[0])
    nfl = len(float_frames[0]) if float_frames else 0
    step = max_frames_per_block - 1
    nblocks = max(1, math.ceil((nfr - 1) / step))
    mq = align(4 * nt + nfl, 4)
    data = bytearray()
    block_offsets, float_offsets = [], []
    # rotation, translation and scale types written into every track's quantization byte

    def pad(a):
        data.extend(b"\0" * (align(len(data), a) - len(data)))

    def knots(m):
        data.extend(struct.pack("<HB", m - 1, 1) + bytes([0] + list(range(m)) + [m - 1]))

    def vector(cols, default, lanes, eps=eps):
        """cols[axis] = values over the block. Returns the mask byte and appends the channel."""
        mask = 0
        for ax in range(lanes):
            lo, hi = min(cols[ax]), max(cols[ax])
            if hi - lo > eps:
                mask |= 0x10 << ax
            elif abs(lo - default) > eps:
                mask |= 1 << ax
        m = len(cols[0])
        if mask & 0xF0:
            knots(m)
        pad(4)
        rng = {}
        for ax in range(lanes):
            if mask & (1 << ax):
                data.extend(struct.pack("<f", cols[ax][0]))
            elif mask & (0x10 << ax):
                lo, hi = struct.unpack("<2f", struct.pack("<2f", min(cols[ax]), max(cols[ax])))
                rng[ax] = (lo, hi)
                data.extend(struct.pack("<2f", lo, hi))
        if mask & 0xF0:
            for i in range(m):
                for ax, (lo, hi) in rng.items():
                    data.extend(struct.pack("<H", max(0, min(65535, int(round((cols[ax][i] - lo) / (hi - lo) * 65535.0))))))
        pad(4)
        return mask

    for b in range(nblocks):
        lo = b * step
        rows = frames[lo:min(lo + step, nfr - 1) + 1]
        m = len(rows)
        pad(16)
        base = len(data)
        block_offsets.append(base)
        data.extend(b"\0" * mq)
        for t in range(nt):
            tm = vector([[r[t][0][ax] for r in rows] for ax in range(3)], 0.0, 3, eps_t)
            quats = []
            prev = None
            for r in rows:
                q = r[t][1]
                if prev is not None and sum(x * y for x, y in zip(q, prev)) < 0:
                    q = tuple(-x for x in q)
                quats.append(q)
                prev = q
            spread = max(max(abs(q[c] - quats[0][c]) for c in range(4)) for q in quats)
            if spread > eps_r:
                rm = 0xF0
                knots(m)
                pad(rot_align)
                for q in quats:
                    data.extend(pack_rot(q))
            elif abs(abs(quats[0][3]) - 1.0) > eps_r:
                rm = 0x0F
                pad(rot_align)
                data.extend(pack_rot(quats[0]))
            else:
                rm = 0
            pad(4)
            sm = vector([[r[t][2][ax] for r in rows] for ax in range(3)], 1.0, 3, eps_s)
            data[base + 4 * t:base + 4 * t + 4] = bytes([1 | (rot_quant << 2) | (1 << 6), tm, rm, sm])
        float_offsets.append(len(data) - base)
        for k in range(nfl):
            fm = vector([[float_frames[lo + i][k] for i in range(m)]], 0.0, 1)
            data[base + 4 * nt + k] = fm | (1 << 1)
    tail = len(data)
    pad(16)
    if len(data) - tail < 3:
        data.extend(b"\0" * 16)     # the engine reads 8 bytes for a 5 byte quaternion
    fd = struct.unpack("<f", struct.pack("<f", 1.0 / fps))[0]
    return {"class": "hkaSplineCompressedAnimation", "type": 3, "duration": (nfr - 1) / fps, "numberOfTransformTracks": nt, "numberOfFloatTracks": nfl,
            "numFrames": nfr, "numBlocks": nblocks, "maxFramesPerBlock": max_frames_per_block, "maskAndQuantizationSize": mq,
            "blockDuration": step / fps, "blockInverseDuration": fps / step, "frameDuration": fd,
            "blockOffsets": block_offsets, "floatBlockOffsets": float_offsets, "transformOffsets": [], "floatOffsets": [],
            "data": bytes(data), "endian": 0}


def encode_lossless(frames, fps, eps=0.0):
    """hkaLosslessCompressedAnimation fields from frames. Clear, static or dynamic per component."""
    nfr, nt = len(frames), len(frames[0])
    out = {"class": "hkaLosslessCompressedAnimation", "type": 0, "duration": (nfr - 1) / fps, "numberOfTransformTracks": nt, "numberOfFloatTracks": 0,
           "numFrames": nfr, "floats": (), "floats.count": 0}

    def vectors(which, default, dyn_key, stat_key, tab_key):
        table, stat, dyn_cols = [], [], []
        for t in range(nt):
            for ax in range(3):
                col = [frames[f][t][which][ax] for f in range(nfr)]
                if max(col) - min(col) > eps:
                    table.append(2 | (len(dyn_cols) << 2))
                    dyn_cols.append(col)
                elif abs(col[0] - default) > eps:
                    table.append(1 | (len(stat) << 2))
                    stat.append(col[0])
                else:
                    table.append(0)
            table.append(0)
        out[tab_key], out[tab_key + ".count"] = tuple(table), nt
        out[stat_key], out[stat_key + ".count"] = tuple(stat), len(stat)
        out[dyn_key] = tuple(col[f] for f in range(nfr) for col in dyn_cols)
        out[dyn_key + ".count"] = len(out[dyn_key])

    vectors(0, 0.0, "dynamicTranslations", "staticTranslations", "translationTypeAndOffsets")
    vectors(2, 1.0, "dynamicScales", "staticScales", "scaleTypeAndOffsets")
    table, stat, dyn = [], [], []
    for t in range(nt):
        col = [frames[f][t][1] for f in range(nfr)]
        if any(max(abs(q[c] - col[0][c]) for c in range(4)) > eps for q in col):
            table.append(2 | (len(dyn) << 2))
            dyn.append(col)
        elif col[0] != (0.0, 0.0, 0.0, 1.0):
            table.append(1 | (len(stat) << 2))
            stat.append(col[0])
        else:
            table.append(0)
    out["rotationTypeAndOffsets"], out["rotationTypeAndOffsets.count"] = tuple(table), nt
    out["staticRotations"], out["staticRotations.count"] = tuple(c for q in stat for c in q), len(stat)
    out["dynamicRotations"] = tuple(c for f in range(nfr) for col in dyn for c in col[f])
    out["dynamicRotations.count"] = len(dyn) * nfr
    return out


def frame_error(a, b):
    """Largest translation, scale and rotation (degrees) difference between two decoded clips."""
    et = es = er = 0.0
    for ra, rb in zip(a, b):
        for (ta, qa, sa), (tb, qb, sb) in zip(ra, rb):
            et = max(et, max(abs(x - y) for x, y in zip(ta, tb)))
            es = max(es, max(abs(x - y) for x, y in zip(sa, sb)))
            na = math.sqrt(sum(x * x for x in qa)) or 1.0
            nb = math.sqrt(sum(x * x for x in qb)) or 1.0
            dot = min(1.0, abs(sum(x * y for x, y in zip(qa, qb))) / (na * nb))
            er = max(er, math.degrees(2.0 * math.acos(dot)))
    return et, es, er


def cmd_encode(args):
    """Decode each clip, encode it again with the reference encoders, write a whole new packfile,
    parse and decode that, and compare with the first decode."""
    out_dir = args[args.index("--out") + 1] if "--out" in args else None
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else None
    roots = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] not in ("--out", "--limit"))]
    n = bad = 0
    worst = [0.0, 0.0, 0.0]
    exact = collections.Counter()
    for path in iter_files(roots):
        if not is_animation_file(path):
            continue
        try:
            doc = load(path)
        except HkxError:
            continue
        if doc["skeletons"] or not doc["animations"] or len(doc["animations"]) != 1:
            continue
        an = doc["animations"][0]
        if limit is not None and n >= limit:
            break
        if an["class"] == "hkaSplineCompressedAnimation":
            frames, ffr, _ = decode_spline(an)
            new = encode_spline(frames, 1.0 / an["frameDuration"], ffr if an["numberOfFloatTracks"] else None)
            new["duration"] = an["duration"]
        elif an["class"] == "hkaLosslessCompressedAnimation":
            frames, _, _ = decode_lossless(an)
            if an["numberOfFloatTracks"]:
                continue
            new = encode_lossless(frames, (an["numFrames"] - 1) / an["duration"] if an["duration"] else 30.0)
            new["duration"] = an["duration"]
            same = all(new[k] == an[k] for k in ("dynamicTranslations", "staticTranslations", "translationTypeAndOffsets", "dynamicRotations",
                                                 "staticRotations", "rotationTypeAndOffsets", "dynamicScales", "staticScales", "scaleTypeAndOffsets"))
            exact["lossless arrays identical to the source" if same else "lossless arrays differ from the source"] += 1
        else:
            continue
        n += 1
        for k in ("offset", "extractedMotion", "annotationTracks"):
            new[k] = an[k]
        doc2 = dict(doc)
        doc2["animations"] = [new]
        data = build_packfile(doc2)
        back = load_bytes(data, path)
        an2 = back["animations"][0]
        if an2["class"] == "hkaSplineCompressedAnimation":
            st = new_stats()
            frames2 = decode_spline(an2, st)[0]
            if st["flags"]["block end mismatch"]:
                bad += 1
        else:
            frames2 = decode_lossless(an2)[0]
        if unexplained_fixups(back["pf"]) or back["pf"].notes:
            bad += 1
        e = frame_error(frames, frames2)
        worst = [max(a, b) for a, b in zip(worst, e)]
        exact[an["class"]] += 1
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "%04d_%s" % (n, os.path.basename(path))), "wb") as fh:
                fh.write(data)
    print("re-encoded clips: %d   structural problems: %d" % (n, bad))
    print("worst error against the first decode: translation %.6f units, scale %.6f, rotation %.4f degrees" % tuple(worst))
    for k, v in exact.most_common():
        print("  %7d  %s" % (v, k))
    return 0 if bad == 0 else 1


def main(argv):
    if len(argv) < 2 or argv[1] not in ("dump", "prove", "refpose", "omitted", "rewrite", "encode"):
        print(__doc__)
        return 2
    return {"dump": cmd_dump, "prove": cmd_prove, "refpose": cmd_refpose, "omitted": cmd_omitted, "rewrite": cmd_rewrite, "encode": cmd_encode}[argv[1]](argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
