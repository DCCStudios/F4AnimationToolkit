"""Read-only Fallout 4 BA2 archives: general (GNRL) and texture (DX10) archives.

    from maya_fo4 import ba2_reader as ba
    arc = ba.Ba2Archive(r"...\\Fallout4 - Textures1.ba2")
    data = arc.read("textures\\weapons\\10mmpistol\\10mmpistol_d.dds")   # a complete DDS file
    data = arc.read(name, max_size=512)    # the same DDS starting at the first mip no wider than 512

A GNRL entry is returned as stored (inflated when packed). A DX10 entry holds a texture split in
chunks of whole mip levels. read() rebuilds a DDS file from the record's height, width, mip count
and DXGI format, followed by the chunk data in mip order. Formats with a legacy FourCC (BC1, BC2,
BC3, BC4, BC5) get a plain DDS header, all others a DX10 extension header.

Layout (version 1, 7 and 8 share it; 2 and 3 add 8 or 12 header bytes):
  header   "BTDX", u32 version, char[4] type, u32 file count, u64 name table offset
  GNRL     per file: u32 name hash, char[4] ext, u32 dir hash, u32 flags, u64 offset,
           u32 packed size, u32 unpacked size, u32 0xBAADF00D
  DX10     per file: u32 name hash, char[4] ext, u32 dir hash, u8 unknown, u8 chunk count,
           u16 chunk header size, u16 height, u16 width, u8 mip count, u8 DXGI format,
           u8 cube map flag, u8 tile mode; then per chunk: u64 offset, u32 packed size,
           u32 unpacked size, u16 first mip, u16 last mip, u32 0xBAADF00D
  names    per file: u16 length, name bytes

Nothing here writes to an archive. No third-party imports.
"""
import os
import struct
import zlib


class Ba2Error(Exception):
    pass


# DXGI format -> (name, bytes per 4x4 block or 0, bytes per pixel or 0, legacy FourCC or None)
DXGI = {
    28: ("R8G8B8A8_UNORM", 0, 4, None),
    29: ("R8G8B8A8_UNORM_SRGB", 0, 4, None),
    61: ("R8_UNORM", 0, 1, None),
    56: ("R16_UNORM", 0, 2, None),
    49: ("R8G8_UNORM", 0, 2, None),
    71: ("BC1_UNORM", 8, 0, b"DXT1"),
    72: ("BC1_UNORM_SRGB", 8, 0, None),
    74: ("BC2_UNORM", 16, 0, b"DXT3"),
    75: ("BC2_UNORM_SRGB", 16, 0, None),
    77: ("BC3_UNORM", 16, 0, b"DXT5"),
    78: ("BC3_UNORM_SRGB", 16, 0, None),
    80: ("BC4_UNORM", 8, 0, b"ATI1"),
    81: ("BC4_SNORM", 8, 0, None),
    83: ("BC5_UNORM", 16, 0, b"ATI2"),
    84: ("BC5_SNORM", 16, 0, None),
    87: ("B8G8R8A8_UNORM", 0, 4, None),
    88: ("B8G8R8X8_UNORM", 0, 4, None),
    91: ("B8G8R8A8_UNORM_SRGB", 0, 4, None),
    95: ("BC6H_UF16", 16, 0, None),
    96: ("BC6H_SF16", 16, 0, None),
    98: ("BC7_UNORM", 16, 0, None),
    99: ("BC7_UNORM_SRGB", 16, 0, None),
}


def mip_size(fmt, width, height):
    """Bytes of one mip level of this DXGI format."""
    info = DXGI.get(fmt)
    if info is None:
        raise Ba2Error("unsupported DXGI format %d" % fmt)
    if info[1]:
        return max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * info[1]
    return width * height * info[2]


def dds_header(fmt, width, height, mips, cube=False, force_dx10=False):
    """A DDS header (magic included) for these fields. Legacy FourCC where one exists."""
    info = DXGI.get(fmt)
    if info is None:
        raise Ba2Error("unsupported DXGI format %d" % fmt)
    DDSD_CAPS, DDSD_HEIGHT, DDSD_WIDTH, DDSD_PITCH = 0x1, 0x2, 0x4, 0x8
    DDSD_PIXELFORMAT, DDSD_MIPMAPCOUNT, DDSD_LINEARSIZE = 0x1000, 0x20000, 0x80000
    flags = DDSD_CAPS | DDSD_HEIGHT | DDSD_WIDTH | DDSD_PIXELFORMAT
    if mips > 1:
        flags |= DDSD_MIPMAPCOUNT
    if info[1]:
        flags |= DDSD_LINEARSIZE
        pitch = mip_size(fmt, width, height)
    else:
        flags |= DDSD_PITCH
        pitch = width * info[2]
    caps = 0x1000 | ((0x8 | 0x400000) if mips > 1 else 0)          # TEXTURE, COMPLEX, MIPMAP
    caps2 = 0xFE00 if cube else 0
    dx10 = force_dx10 or info[3] is None
    if fmt in (87, 88) and not force_dx10:
        # Uncompressed BGRA as a classic RGB pixel format, which every reader takes.
        pf = struct.pack("<II4sIIIII", 32, 0x41 if fmt == 87 else 0x40, b"\0\0\0\0", 32,
                         0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000 if fmt == 87 else 0)
        dx10 = False
    elif fmt == 61 and not force_dx10:
        pf = struct.pack("<II4sIIIII", 32, 0x20000, b"\0\0\0\0", 8, 0xFF, 0, 0, 0)      # LUMINANCE
        dx10 = False
    elif dx10:
        pf = struct.pack("<II4sIIIII", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    else:
        pf = struct.pack("<II4sIIIII", 32, 0x4, info[3], 0, 0, 0, 0, 0)
    head = struct.pack("<4sIIIIIII", b"DDS ", 124, flags, height, width, pitch, 0, max(1, mips))
    head += b"\0" * 44 + pf + struct.pack("<IIIII", caps, caps2, 0, 0, 0)
    if dx10:
        head += struct.pack("<IIIII", fmt, 3, 0x4 if cube else 0, 6 if cube else 1, 0)
    return head


class Ba2Archive(object):
    """One archive. entries: {lower-case name with backslashes: record}."""

    def __init__(self, path):
        self.path = path
        self.mtime = os.path.getmtime(path)
        self.entries = {}
        with open(path, "rb") as f:
            magic, version, kind, count, name_off = struct.unpack("<4sI4sIQ", f.read(24))
            if magic != b"BTDX":
                raise Ba2Error("%s is not a BA2 archive" % path)
            if version in (2, 3):
                f.read(8 if version == 2 else 12)
            self.version = version
            self.kind = kind.decode("latin-1")
            if kind == b"GNRL":
                raw = f.read(36 * count)
                recs = [struct.unpack_from("<I4sIIQIII", raw, 36 * i) for i in range(count)]
                recs = [("g", r[4], r[5], r[6]) for r in recs]
            elif kind == b"DX10":
                recs = []
                for _ in range(count):
                    h = struct.unpack("<I4sIBBHHHBBBB", f.read(24))
                    nch = h[4]
                    chunks = [struct.unpack("<QIIHHI", f.read(24))[:5] for _ in range(nch)]
                    # ("t", height, width, mips, format, cube, chunks)
                    recs.append(("t", h[6], h[7], h[8], h[9], h[10], chunks))
            else:
                raise Ba2Error("%s: archive type %r is not read" % (path, kind))
            f.seek(name_off)
            names = f.read()
        p = 0
        for rec in recs:
            n = struct.unpack_from("<H", names, p)[0]
            name = names[p + 2:p + 2 + n].decode("latin-1").replace("/", "\\").lower()
            p += 2 + n
            self.entries[name] = rec

    def __contains__(self, name):
        return norm(name) in self.entries

    def info(self, name):
        """{"kind", "width", "height", "mips", "format", "format_name"} for a texture, {"kind", "size"} otherwise."""
        rec = self.entries[norm(name)]
        if rec[0] == "g":
            return {"kind": "file", "size": rec[3]}
        return {"kind": "texture", "height": rec[1], "width": rec[2], "mips": rec[3], "format": rec[4],
                "format_name": DXGI.get(rec[4], ("DXGI %d" % rec[4],))[0], "cube": bool(rec[5] & 1)}

    def read(self, name, max_size=0):
        """The file's bytes. A DX10 texture comes back as a DDS file; max_size > 0 drops the
        mips wider or taller than max_size (the first mip kept is the largest that fits)."""
        rec = self.entries[norm(name)]
        with open(self.path, "rb") as f:
            if rec[0] == "g":
                _, off, packed, unpacked = rec
                f.seek(off)
                data = f.read(packed or unpacked)
                if packed:
                    data = zlib.decompress(data)
                if len(data) != unpacked:
                    raise Ba2Error("size mismatch for %s in %s" % (name, self.path))
                return data
            _, height, width, mips, fmt, cube, chunks = rec
            if fmt not in DXGI:
                raise Ba2Error("%s: DXGI format %d is not supported" % (name, fmt))
            first = 0
            if max_size and not cube:
                while first < mips - 1 and max(width >> first, height >> first) > max_size:
                    first += 1
            faces = 6 if cube & 1 else 1
            body = []
            for off, packed, unpacked, mip0, mip1 in chunks:
                if mip1 < first:
                    continue
                f.seek(off)
                data = f.read(packed or unpacked)
                if packed:
                    data = zlib.decompress(data)
                if len(data) != unpacked:
                    raise Ba2Error("chunk size mismatch for %s in %s" % (name, self.path))
                if mip0 < first:
                    # Drop the leading mips of this chunk that are larger than wanted.
                    skip = sum(mip_size(fmt, max(1, width >> m), max(1, height >> m)) for m in range(mip0, first)) * faces
                    data = data[skip:]
                body.append(data)
        w, h = max(1, width >> first), max(1, height >> first)
        return dds_header(fmt, w, h, mips - first, bool(cube & 1)) + b"".join(body)


def norm(name):
    return name.replace("/", "\\").strip("\\").lower()


_OPEN = {}


def open_archive(path):
    """A shared Ba2Archive per path, reopened when the file changes."""
    key = os.path.normcase(os.path.abspath(path))
    mtime = os.path.getmtime(path)
    arc = _OPEN.get(key)
    if arc is None or arc.mtime != mtime:
        arc = Ba2Archive(path)
        _OPEN[key] = arc
    return arc
