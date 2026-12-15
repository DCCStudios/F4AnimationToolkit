"""Pure Python reader for Fallout 4 NIF files (20.2.0.7, user 12, bsver 130), for the weapon tools.

Vendored from tools\\fo4nif.py of the rig build (the project's tools folder, 2026-11-14).
Changes in this copy:
  * reads from a path or from bytes, so meshes can come straight out of a BA2 archive
  * more NiNode subclasses count as nodes (BSValueNode, NiSwitchNode, BSMultiBoundNode, ...).
    Their extra fields follow the child list and are skipped by the block size.
  * BSConnectPoint::Parents (sockets) and BSConnectPoint::Children (plugs)
  * NiStringExtraData, BSBehaviorGraphExtraData
  * the diffuse texture of a shape (BSLightingShaderProperty texture set, BSEffectShaderProperty
    source texture) and whether the shape uses an effect shader (glass, reticles)
  * a small read-only GNRL BA2 reader and a MeshLibrary that looks a game path up in loose
    folders first and in archives second

Conventions (unchanged from the source):
  A transform is (R, t, s) with R a 3x3 row-major nested list, used on column vectors:
  world_point = s * R * local_point + t. Transform.to_rows4() gives the Maya matrix.
  Quaternions in this module are (w, x, y, z), as the NIF stores connect points.

No third-party imports, so it runs in mayapy and in plain Python.
"""
import math
import os
import struct
import zlib

NODE_TYPES = {
    "NiNode", "BSFadeNode", "BSLeafAnimNode", "NiBone", "BSFaceGenNiNode",
    "BSValueNode", "NiBillboardNode", "BSOrderedNode", "NiSwitchNode", "BSMultiBoundNode",
    "BSMasterParticleSystem", "BSTreeNode", "NiLODNode", "BSRangeNode", "BSDamageStage",
    "BSBlastNode", "BSDebrisNode", "BSWeakReferenceNode",
}
SHAPE_TYPES = {"BSTriShape", "BSSubIndexTriShape", "BSMeshLODTriShape"}

VF_VERTEX = 0x001
VF_UV = 0x002
VF_UV2 = 0x004
VF_NORMAL = 0x008
VF_TANGENT = 0x010
VF_COLORS = 0x020
VF_SKINNED = 0x040
VF_LANDDATA = 0x080
VF_EYEDATA = 0x100
VF_INSTANCE = 0x200
VF_FULLPREC = 0x400

APP_CULLED = 0x1          # NiAVObject flag: hidden


class NifError(Exception):
    pass


class Reader:
    def __init__(self, data, pos=0):
        self.d = data
        self.p = pos

    def u8(self):
        v = self.d[self.p]
        self.p += 1
        return v

    def u16(self):
        v = struct.unpack_from("<H", self.d, self.p)[0]
        self.p += 2
        return v

    def u32(self):
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def i32(self):
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def u64(self):
        v = struct.unpack_from("<Q", self.d, self.p)[0]
        self.p += 8
        return v

    def f32(self):
        v = struct.unpack_from("<f", self.d, self.p)[0]
        self.p += 4
        return v

    def floats(self, n):
        v = struct.unpack_from("<%df" % n, self.d, self.p)
        self.p += 4 * n
        return list(v)

    def raw(self, n):
        v = self.d[self.p:self.p + n]
        self.p += n
        return v

    def short_string(self):
        n = self.u8()
        return self.raw(n).split(b"\0")[0].decode("latin-1")

    def sized_string(self):
        n = self.u32()
        if n > 4096:
            raise NifError("string of %d bytes at %d" % (n, self.p - 4))
        return self.raw(n).decode("latin-1")


# --------------------------------------------------------------------------- math

class Transform:
    """Rotation (3x3 row-major, column-vector convention), translation, uniform scale."""
    __slots__ = ("r", "t", "s")

    def __init__(self, r=None, t=None, s=1.0):
        self.r = r or [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        self.t = t or [0.0, 0.0, 0.0]
        self.s = s

    def apply(self, p):
        r, s, t = self.r, self.s, self.t
        return [
            s * (r[0][0] * p[0] + r[0][1] * p[1] + r[0][2] * p[2]) + t[0],
            s * (r[1][0] * p[0] + r[1][1] * p[1] + r[1][2] * p[2]) + t[1],
            s * (r[2][0] * p[0] + r[2][1] * p[1] + r[2][2] * p[2]) + t[2],
        ]

    def rotate(self, v):
        r = self.r
        return [r[0][0] * v[0] + r[0][1] * v[1] + r[0][2] * v[2],
                r[1][0] * v[0] + r[1][1] * v[1] + r[1][2] * v[2],
                r[2][0] * v[0] + r[2][1] * v[1] + r[2][2] * v[2]]

    def __mul__(self, o):
        """self * o: apply o first, then self."""
        a, b = self.r, o.r
        r = [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
        return Transform(r, self.apply(o.t), self.s * o.s)

    def inverse(self):
        r = self.r
        rt = [[r[j][i] for j in range(3)] for i in range(3)]
        inv_s = 1.0 / self.s
        t = self.t
        nt = [-inv_s * (rt[i][0] * t[0] + rt[i][1] * t[1] + rt[i][2] * t[2]) for i in range(3)]
        return Transform(rt, nt, inv_s)

    def copy(self):
        return Transform([list(row) for row in self.r], list(self.t), self.s)

    def to_rows4(self):
        """4x4 matrix as 16 floats in Maya layout (row vectors, translation in the last row)."""
        r, s, t = self.r, self.s, self.t
        return [
            s * r[0][0], s * r[1][0], s * r[2][0], 0.0,
            s * r[0][1], s * r[1][1], s * r[2][1], 0.0,
            s * r[0][2], s * r[1][2], s * r[2][2], 0.0,
            t[0], t[1], t[2], 1.0,
        ]

    def quat_wxyz(self):
        return rot_to_quat_wxyz(self.r)

    def max_diff(self, o):
        a, b = self.to_rows4(), o.to_rows4()
        return max(abs(x - y) for x, y in zip(a, b))

    @staticmethod
    def from_quat_wxyz(q, t, s=1.0):
        return Transform(quat_wxyz_to_rot(q), list(t), s)


def quat_wxyz_to_rot(q):
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / n, x / n, y / n, z / n
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def rot_to_quat_wxyz(r):
    m00, m01, m02 = r[0]
    m10, m11, m12 = r[1]
    m20, m21, m22 = r[2]
    tr = m00 + m11 + m22
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = 0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2
        w, x, y, z = (m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2
        w, x, y, z = (m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2
        w, x, y, z = (m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s
    if w < 0:
        w, x, y, z = -w, -x, -y, -z
    return [w, x, y, z]


def transform_error(a, b):
    """(distance between translations, angle between rotations in degrees)."""
    dt = math.sqrt(sum((x - y) ** 2 for x, y in zip(a.t, b.t)))
    qa, qb = rot_to_quat_wxyz(a.r), rot_to_quat_wxyz(b.r)
    dot = abs(sum(x * y for x, y in zip(qa, qb)))
    return dt, math.degrees(2.0 * math.acos(min(1.0, dot)))


# --------------------------------------------------------------------------- blocks

class Block:
    def __init__(self, index, type_name, offset, size):
        self.index = index
        self.type = type_name
        self.offset = offset
        self.size = size
        self.name = None


class Node(Block):
    def __init__(self, *a):
        super().__init__(*a)
        self.flags = 0
        self.local = Transform()
        self.children = []
        self.extra = []
        self.parent = None


class Shape(Block):
    def __init__(self, *a):
        super().__init__(*a)
        self.flags = 0
        self.local = Transform()
        self.parent = None
        self.extra = []
        self.skin_ref = -1
        self.shader_ref = -1
        self.alpha_ref = -1
        self.vertex_desc = 0
        self.vertex_flags = 0
        self.vertex_size = 0

    # The vertex arrays are decoded when something first asks for one. Reading a file for its nodes, sockets and
    # materials (the weapon builder opens hundreds that way) then costs no geometry; the mesh code that does want the
    # arrays sees the same lists as before.
    GEOMETRY = ("positions", "uvs", "normals", "colors", "weights", "bone_indices", "triangles")

    def __getattr__(self, name):
        if name in Shape.GEOMETRY or (name in ("tangents", "bitangents") and "_geom" in self.__dict__):
            for k in Shape.GEOMETRY:
                self.__dict__.setdefault(k, [])
            geom = self.__dict__.pop("_geom", None)
            if geom is not None:
                geom[0]._decode_shape(self, *geom[1:])
            if name in self.__dict__:
                return self.__dict__[name]
        raise AttributeError(name)


class SkinInstance(Block):
    def __init__(self, *a):
        super().__init__(*a)
        self.skeleton_root = -1
        self.data_ref = -1
        self.bones = []


class SkinBoneData(Block):
    def __init__(self, *a):
        super().__init__(*a)
        self.bounds = []
        self.skin_to_bone = []


class NifFile:
    """One NIF. NifFile(path) or NifFile(data=bytes, path=label)."""

    def __init__(self, path=None, data=None, tangents=False, geometry=True):
        self.path = path
        self.read_geometry = geometry     # False: shapes keep counts and bounds but no vertex arrays (fast scans)
        self.read_tangents = tangents     # also read per vertex tangents and bitangents (shape.tangents, .bitangents)
        if data is None:
            with open(path, "rb") as f:
                data = f.read()
        self.data = data
        self.blocks = []
        self.strings = []
        self.connect_parents = []    # sockets: {"parent", "name", "q_wxyz", "t", "s"}
        self.connect_children = []   # plugs: names
        self.children_skinned = None
        self.string_extra = {}
        self.behavior_graph = None
        self._read_header()
        self._read_blocks()
        self._link()

    def _read_header(self):
        d = self.data
        eol = d.index(b"\n")
        self.header_string = d[:eol].decode("latin-1")
        if not self.header_string.startswith("Gamebryo File Format"):
            raise NifError("not a Gamebryo NIF: %r" % self.header_string)
        r = Reader(d, eol + 1)
        self.version = r.u32()
        self.endian = r.u8()
        self.user_version = r.u32()
        num_blocks = r.u32()
        self.bsver = r.u32()
        if self.version != 0x14020007 or self.user_version != 12 or self.bsver != 130:
            raise NifError("unsupported NIF version %08X user %d bsver %d (need 20.2.0.7 / 12 / 130)"
                           % (self.version, self.user_version, self.bsver))
        self.author = r.short_string()
        self.process_script = r.short_string()
        self.export_script = r.short_string()
        self.max_filepath = r.short_string()
        num_types = r.u16()
        self.block_types = [r.sized_string() for _ in range(num_types)]
        type_idx = [r.u16() for _ in range(num_blocks)]
        sizes = [r.u32() for _ in range(num_blocks)]
        num_strings = r.u32()
        r.u32()
        self.strings = [r.sized_string() for _ in range(num_strings)]
        num_groups = r.u32()
        r.p += 4 * num_groups
        off = r.p
        self._layout = []
        for i in range(num_blocks):
            self._layout.append((self.block_types[type_idx[i] & 0x7FFF], off, sizes[i]))
            off += sizes[i]
        self.blocks_end = off
        if off > len(d):
            raise NifError("block sizes run past end of file")

    def _string(self, idx):
        if idx == 0xFFFFFFFF or idx >= len(self.strings):
            return None
        return self.strings[idx]

    def _read_blocks(self):
        for i, (tname, off, size) in enumerate(self._layout):
            if tname in NODE_TYPES:
                b = Node(i, tname, off, size)
                self._read_node(b)
            elif tname in SHAPE_TYPES:
                b = Shape(i, tname, off, size)
                self._read_shape(b)
            elif tname == "BSSkin::Instance":
                b = SkinInstance(i, tname, off, size)
                r = Reader(self.data, off)
                b.skeleton_root = r.i32()
                b.data_ref = r.i32()
                b.bones = [r.i32() for _ in range(r.u32())]
            elif tname == "BSSkin::BoneData":
                b = SkinBoneData(i, tname, off, size)
                r = Reader(self.data, off)
                n = r.u32()
                if 4 + n * 68 != size:
                    raise NifError("BSSkin::BoneData size mismatch in block %d" % i)
                for _ in range(n):
                    b.bounds.append(r.floats(4))
                    rot = r.floats(9)
                    t = r.floats(3)
                    s = r.f32()
                    b.skin_to_bone.append(Transform([rot[0:3], rot[3:6], rot[6:9]], t, s))
            else:
                b = Block(i, tname, off, size)
                try:
                    self._read_other(b)
                except (struct.error, NifError, IndexError):
                    pass
            self.blocks.append(b)

    def _read_other(self, b):
        r = Reader(self.data, b.offset)
        t = b.type
        if t == "BSConnectPoint::Parents":
            b.name = self._string(r.u32())
            for _ in range(r.u32()):
                parent = r.sized_string()
                name = r.sized_string()
                q = r.floats(4)
                tt = r.floats(3)
                s = r.f32()
                self.connect_parents.append({"parent": parent, "name": name, "q_wxyz": q, "t": tt, "s": s})
        elif t == "BSConnectPoint::Children":
            b.name = self._string(r.u32())
            self.children_skinned = bool(r.u8())
            self.connect_children += [r.sized_string() for _ in range(r.u32())]
        elif t == "NiStringExtraData":
            b.name = self._string(r.u32())
            self.string_extra[b.name] = self._string(r.u32())
        elif t == "BSBehaviorGraphExtraData":
            b.name = self._string(r.u32())
            self.behavior_graph = self._string(r.u32())
        elif t == "BSShaderTextureSet":
            n = r.i32()
            b.textures = [r.sized_string() for _ in range(max(0, min(n, 16)))]
        elif t == "BSLightingShaderProperty":
            r.u32()                              # shader type (bsver 130 writes it before the name)
            b.name = self._string(r.u32())
            n_extra = r.u32()
            r.p += 4 * n_extra                   # extra data refs
            r.i32()                              # controller
            b.flags1, b.flags2 = r.u32(), r.u32()
            uv = r.floats(4)                     # uv offset, uv scale
            b.uv_offset, b.uv_scale = uv[0:2], uv[2:4]
            b.texture_set = r.i32()
            b.emissive = r.floats(3)
            b.emissive_mult = r.f32()
            r.u32()                              # wet material (string index)
            r.u32()                              # texture clamp mode
            b.alpha = r.f32()
            r.f32()                              # refraction strength
            b.smoothness = r.f32()
            b.specular_color = r.floats(3)
            b.specular_strength = r.f32()
        elif t == "BSEffectShaderProperty":
            b.name = self._string(r.u32())
            n_extra = r.u32()
            r.p += 4 * n_extra
            r.i32()
            b.flags1, b.flags2 = r.u32(), r.u32()
            uv = r.floats(4)
            b.uv_offset, b.uv_scale = uv[0:2], uv[2:4]
            b.source_texture = r.sized_string()
            r.raw(4)                             # clamp mode, lighting influence, env map min LOD, unused
            r.floats(4)                          # falloff angles and opacities
            b.emissive = r.floats(4)
            b.emissive_mult = r.f32()
            r.f32()                              # soft falloff depth
            b.greyscale_texture = r.sized_string()
            r.sized_string()                     # env map
            b.normal_texture = r.sized_string()
        elif t == "NiAlphaProperty":
            b.name = self._string(r.u32())
            n_extra = r.u32()
            r.p += 4 * n_extra
            r.i32()
            b.alpha_flags = r.u16()
            b.threshold = r.u8()

    def _read_av(self, b, r):
        b.name = self._string(r.u32())
        n_extra = r.u32()
        b.extra = [r.i32() for _ in range(n_extra)]
        r.i32()  # controller
        b.flags = r.u32()
        t = r.floats(3)
        rot = r.floats(9)
        s = r.f32()
        b.local = Transform([rot[0:3], rot[3:6], rot[6:9]], t, s)
        r.i32()  # collision object

    def _read_node(self, b):
        r = Reader(self.data, b.offset)
        self._read_av(b, r)
        n = r.u32()
        b.children = [r.i32() for _ in range(n)]
        if r.p > b.offset + b.size:
            raise NifError("node block %d overran its size" % b.index)

    def _read_shape(self, b):
        d = self.data
        r = Reader(d, b.offset)
        self._read_av(b, r)
        b.bound = r.floats(4)
        b.skin_ref = r.i32()
        b.shader_ref = r.i32()
        b.alpha_ref = r.i32()
        desc = r.u64()
        b.vertex_desc = desc
        b.vertex_size = (desc & 0xF) * 4
        flags = (desc >> 44) & 0xFFF
        b.vertex_flags = flags
        num_tris = r.u32()
        num_verts = r.u16()
        data_size = r.u32()
        b.num_tris, b.num_verts = num_tris, num_verts
        if data_size == 0 or not self.read_geometry:
            return
        vsize = b.vertex_size
        if data_size != num_verts * vsize + num_tris * 6:
            raise NifError("shape %r: data size %d != %d verts * %d + %d tris * 6"
                           % (b.name, data_size, num_verts, vsize, num_tris))
        full = bool(flags & VF_FULLPREC)
        off = 0
        o_pos = o_uv = o_nrm = o_col = o_skin = -1
        if flags & VF_VERTEX:
            o_pos = off
            off += 16 if full else 8
        if flags & VF_UV:
            o_uv = off
            off += 4
        if flags & VF_UV2:
            off += 4
        if flags & VF_NORMAL:
            o_nrm = off
            off += 4
            if flags & VF_TANGENT:
                off += 4
        if flags & VF_COLORS:
            o_col = off
            off += 4
        if flags & VF_SKINNED:
            o_skin = off
            off += 12
        if flags & VF_EYEDATA:
            off += 4
        if off != vsize:
            raise NifError("shape %r: computed vertex size %d != descriptor size %d (flags 0x%03X)"
                           % (b.name, off, vsize, flags))
        if base_check := (r.p + data_size > len(d)):
            raise NifError("shape %r: its vertex data runs past the end of the file" % b.name)
        b._geom = (self, r.p, full, flags, num_verts, num_tris, vsize, o_pos, o_uv, o_nrm, o_col, o_skin)

    def _decode_shape(self, b, base, full, flags, num_verts, num_tris, vsize, o_pos, o_uv, o_nrm, o_col, o_skin):
        """Fill a shape's vertex arrays (Shape.__getattr__ calls this the first time one is read)."""
        d = self.data
        pos_fmt = "<3f" if full else "<3e"
        if self.read_tangents and o_nrm >= 0 and flags & VF_TANGENT:
            # Bitangent X follows the position, Y is the normal's 4th byte, Z the tangent's 4th byte.
            b.tangents, b.bitangents = [], []
            bx_fmt, bx_off = ("<f", 12) if full else ("<e", 6)
            for v in range(num_verts):
                o = base + v * vsize
                n = d[o + o_nrm:o + o_nrm + 8]
                b.tangents.append([n[4] / 127.5 - 1.0, n[5] / 127.5 - 1.0, n[6] / 127.5 - 1.0])
                bx = struct.unpack_from(bx_fmt, d, o + o_pos + bx_off)[0] if o_pos >= 0 else 0.0
                b.bitangents.append([bx, n[3] / 127.5 - 1.0, n[7] / 127.5 - 1.0])
        try:
            import numpy as np
        except ImportError:
            np = None
        if np is not None and num_verts:
            # The same values as the loop below (half floats widen exactly; the byte maths is the same expression in
            # doubles), a hundred times faster on a weapon with hundreds of meshes.
            rows = np.frombuffer(d, dtype=np.uint8, count=num_verts * vsize, offset=base).reshape(num_verts, vsize)

            def floats(off, count, kind):
                width = 4 if kind == "<f4" else 2
                return np.ascontiguousarray(rows[:, off:off + count * width]).view(kind).astype(np.float64).tolist()
            if o_pos >= 0:
                b.positions = floats(o_pos, 3, "<f4" if full else "<f2")
            if o_uv >= 0:
                b.uvs = floats(o_uv, 2, "<f2")
            if o_nrm >= 0:
                b.normals = (rows[:, o_nrm:o_nrm + 3].astype(np.float64) / 127.5 - 1.0).tolist()
            if o_col >= 0:
                b.colors = (rows[:, o_col:o_col + 4].astype(np.float64) / 255.0).tolist()
            if o_skin >= 0:
                b.weights = floats(o_skin, 4, "<f2")
                b.bone_indices = rows[:, o_skin + 8:o_skin + 12].tolist()
            num_verts_loop = 0
        else:
            num_verts_loop = num_verts
        for v in range(num_verts_loop):
            o = base + v * vsize
            if o_pos >= 0:
                b.positions.append(list(struct.unpack_from(pos_fmt, d, o + o_pos)))
            if o_uv >= 0:
                b.uvs.append(list(struct.unpack_from("<2e", d, o + o_uv)))
            if o_nrm >= 0:
                n = d[o + o_nrm:o + o_nrm + 3]
                b.normals.append([n[0] / 127.5 - 1.0, n[1] / 127.5 - 1.0, n[2] / 127.5 - 1.0])
            if o_col >= 0:
                b.colors.append([c / 255.0 for c in d[o + o_col:o + o_col + 4]])
            if o_skin >= 0:
                b.weights.append(list(struct.unpack_from("<4e", d, o + o_skin)))
                b.bone_indices.append(list(d[o + o_skin + 8:o + o_skin + 12]))
        tbase = base + num_verts * vsize
        tris = struct.unpack_from("<%dH" % (num_tris * 3), d, tbase)
        b.triangles = [tris[i:i + 3] for i in range(0, len(tris), 3)]
        if tris and max(tris) >= num_verts:
            raise NifError("shape %r: triangle index out of range" % b.name)

    def _link(self):
        for b in self.blocks:
            if isinstance(b, Node):
                for c in b.children:
                    if 0 <= c < len(self.blocks):
                        cb = self.blocks[c]
                        if isinstance(cb, (Node, Shape)):
                            cb.parent = b.index

    # ------------------------------------------------------------ queries
    def nodes(self):
        return [b for b in self.blocks if isinstance(b, Node)]

    def shapes(self):
        return [b for b in self.blocks if isinstance(b, Shape)]

    def root(self):
        for b in self.blocks:
            if isinstance(b, Node) and b.parent is None:
                return b
        return None

    def world(self, b):
        w = b.local
        p = b.parent
        while p is not None:
            pb = self.blocks[p]
            w = pb.local * w
            p = pb.parent
        return w

    def skin(self, shape):
        """(bone_names, skin_to_bone transforms, bone node blocks) or None."""
        if shape.skin_ref < 0 or shape.skin_ref >= len(self.blocks):
            return None
        inst = self.blocks[shape.skin_ref]
        if not isinstance(inst, SkinInstance):
            return None
        data = self.blocks[inst.data_ref]
        bones = [self.blocks[i] for i in inst.bones]
        if len(bones) != len(data.skin_to_bone):
            raise NifError("skin instance and bone data disagree on bone count")
        return [bn.name for bn in bones], data.skin_to_bone, bones

    def shader_info(self, shape):
        """{"texture": diffuse path or None, "effect": bool, "material": material path or None,
        "shader": the shader block or None, "textures": the texture set slots, "alpha": NiAlphaProperty
        block or None, "two_sided": bool, "uv_offset", "uv_scale"}."""
        out = {"texture": None, "effect": False, "material": None, "shader": None, "textures": [], "alpha": None,
               "two_sided": False, "uv_offset": [0.0, 0.0], "uv_scale": [1.0, 1.0]}
        if 0 <= shape.alpha_ref < len(self.blocks) and self.blocks[shape.alpha_ref].type == "NiAlphaProperty":
            out["alpha"] = self.blocks[shape.alpha_ref]
        if not (0 <= shape.shader_ref < len(self.blocks)):
            return out
        sh = self.blocks[shape.shader_ref]
        out["shader"] = sh
        out["material"] = sh.name
        out["two_sided"] = bool(getattr(sh, "flags2", 0) & 0x10)
        out["uv_offset"] = list(getattr(sh, "uv_offset", [0.0, 0.0]))
        out["uv_scale"] = list(getattr(sh, "uv_scale", [1.0, 1.0]))
        if sh.type == "BSEffectShaderProperty":
            out["effect"] = True
            out["texture"] = getattr(sh, "source_texture", None) or None
            out["textures"] = [out["texture"] or "", getattr(sh, "normal_texture", "") or ""]
        elif sh.type == "BSLightingShaderProperty":
            ts = getattr(sh, "texture_set", -1)
            if 0 <= ts < len(self.blocks) and self.blocks[ts].type == "BSShaderTextureSet":
                tex = getattr(self.blocks[ts], "textures", [])
                out["textures"] = list(tex)
                out["texture"] = tex[0] if tex and tex[0] else None
            # Refraction meshes (heat haze) use the lighting shader with an effects texture.
            tex = (out["texture"] or "").lower().replace("/", "\\")
            if getattr(sh, "flags1", 0) & 0x8000 or tex.startswith("textures\\effects") or "refraction" in (shape.name or "").lower():
                out["effect"] = True
        return out

    def children_of(self, node):
        # kept on the node: the swap plan copies the same trees thousands of times
        kids = node.__dict__.get("_kids")
        if kids is None:
            kids = node.__dict__["_kids"] = [self.blocks[c] for c in node.children
                                              if 0 <= c < len(self.blocks) and isinstance(self.blocks[c], (Node, Shape))]
        return kids

    def hierarchy(self):
        """Depth-first pre-order list of (node, parent_node_or_None) from the root."""
        out = []
        root = self.root()

        def walk(n, parent):
            out.append((n, parent))
            for c in n.children:
                if 0 <= c < len(self.blocks) and isinstance(self.blocks[c], Node):
                    walk(self.blocks[c], n)
        if root is not None:
            walk(root, None)
        return out


# --------------------------------------------------------------------------- BA2 archives

class Ba2Archive:
    """Read-only GNRL BA2. Entry names are kept lower case with backslashes."""

    def __init__(self, path):
        self.path = path
        self.entries = {}
        with open(path, "rb") as f:
            magic, version, kind, count, name_off = struct.unpack("<4sI4sIQ", f.read(24))
            if magic != b"BTDX" or kind != b"GNRL":
                raise NifError("%s is not a general BA2 (magic %r type %r)" % (path, magic, kind))
            if version in (2, 3):
                f.read(8 if version == 2 else 12)
            recs = [struct.unpack("<I4sIIQIII", f.read(36)) for _ in range(count)]
            f.seek(name_off)
            for rec in recs:
                n = struct.unpack("<H", f.read(2))[0]
                name = f.read(n).decode("latin-1").replace("/", "\\").lower()
                self.entries[name] = (rec[4], rec[5], rec[6])

    def read(self, name):
        key = name.replace("/", "\\").lower()
        off, packed, unpacked = self.entries[key]
        with open(self.path, "rb") as f:
            f.seek(off)
            data = f.read(packed or unpacked)
        if packed:
            data = zlib.decompress(data)
        if len(data) != unpacked:
            raise NifError("size mismatch for %s in %s" % (name, self.path))
        return data


def game_path(path):
    """Normalise a game data path: lower case, backslashes, starting at 'meshes\\' when it can."""
    p = path.replace("/", "\\").strip("\\").lower()
    i = p.find("meshes\\")
    return p[i:] if i >= 0 else p


class MeshLibrary:
    """Finds game files by data path ("meshes\\weapons\\...") in loose folders, then in BA2 archives.

    A loose folder is a Data-like folder (holding "meshes") or a folder named "Meshes" itself.
    """

    def __init__(self, folders=(), archives=()):
        self.folders = [os.path.normpath(f) for f in folders if f and os.path.isdir(f)]
        self.archive_paths = [a for a in archives if a and os.path.isfile(a)]
        self._archives = None
        self._cache = {}

    def _arch(self):
        if self._archives is None:
            self._archives = []
            for a in self.archive_paths:
                try:
                    self._archives.append(Ba2Archive(a))
                except Exception:
                    pass
        return self._archives

    def locate(self, path):
        """(kind, where) for a data path: ("file", full path) or ("ba2", archive path), or None.
        An absolute path to an existing file is used as it is."""
        if os.path.isabs(path) and os.path.isfile(path):
            return ("file", path)
        g = game_path(path)
        rel = g[len("meshes\\"):] if g.startswith("meshes\\") else g
        for folder in self.folders:
            for cand in (os.path.join(folder, g), os.path.join(folder, rel)):
                if os.path.isfile(cand):
                    return ("file", cand)
        for arch in self._arch():
            if g in arch.entries:
                return ("ba2", arch.path)
        return None

    def read(self, path):
        where = self.locate(path)
        if where is None:
            raise NifError("not found in the mesh sources: %s" % path)
        if where[0] == "file":
            with open(where[1], "rb") as f:
                return f.read()
        for arch in self._arch():
            if arch.path == where[1]:
                return arch.read(game_path(path))
        raise NifError("archive vanished: %s" % where[1])

    def exists(self, path):
        return self.locate(path) is not None

    def nif(self, path):
        g = path if (os.path.isabs(path) and os.path.isfile(path)) else game_path(path)
        if g not in self._cache:
            if len(self._cache) > 256:
                self._cache.clear()
            self._cache[g] = NifFile(path=g, data=self.read(g))
        return self._cache[g]

    def listdir(self, folder):
        """Data paths of the files under a data folder, from every source (loose first)."""
        g = game_path(folder).rstrip("\\") + "\\"
        rel = g[len("meshes\\"):] if g.startswith("meshes\\") else g
        out = set()
        for root in self.folders:
            for base, prefix in ((os.path.join(root, g), g), (os.path.join(root, rel), g)):
                if os.path.isdir(base):
                    for dirpath, _dirs, files in os.walk(base):
                        sub = os.path.relpath(dirpath, base)
                        for f in files:
                            out.add(game_path(os.path.join(prefix, "" if sub == "." else sub, f)))
        for arch in self._arch():
            for name in arch.entries:
                if name.startswith(g):
                    out.add(name)
        return sorted(out)
