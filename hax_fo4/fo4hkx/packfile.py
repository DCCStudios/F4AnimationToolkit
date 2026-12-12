"""hk_2014.1.0-r1 packfile container: header, sections, class names and fixup tables.

Only the 64-bit little-endian layout Fallout 4 uses (MSVC x64, layout bytes 08 01 00 01)
is read and written. Layout rules are in docs/research/01_fo4_hkx_format.md section 1.
"""
import struct

from .errors import (CorruptFileError, NotAPackfileError, TruncatedFileError,
                     UnsupportedLayoutError, UnsupportedVersionError)

MAGIC = bytes.fromhex("57e0e05710c0c010")
TAGFILE_MAGIC = bytes.fromhex("1e0db0cacefa11d0")
VERSION = "hk_2014.1.0-r1"
FILE_VERSION = 11
SECTION_NAMES = ["__classnames__", "__types__", "__data__"]

SIGNATURES = {
    "hkClass": 0x33D42383, "hkClassMember": 0xB0EFA719, "hkClassEnum": 0x8A3609CF,
    "hkClassEnumItem": 0xCE6F8A6C, "hkRootLevelContainer": 0x2772C11E,
    "hkaAnimationContainer": 0x26859F4C, "hkaSplineCompressedAnimation": 0x8C3B5F7E,
    "hkaLosslessCompressedAnimation": 0x278BFFE8,
    "hkaInterleavedUncompressedAnimation": 0xA5EFF3F2,
    "hkaDefaultAnimatedReferenceFrame": 0x60F8E0B8, "hkaAnimationBinding": 0x0FAF9150,
    "hkMemoryResourceContainer": 0x1DE13A73, "hkSimpleLocalFrame": 0x798ADF92,
    "hkaSkeleton": 0xFEC1CEDB,
}
BASE_CLASSES = ["hkClass", "hkClassMember", "hkClassEnum", "hkClassEnumItem"]


def align(x, a):
    return (x + a - 1) & ~(a - 1)


def describe_non_packfile(data):
    """Best guess at what a rejected file is, for the error text."""
    head = bytes(data[:16])
    if len(data) == 0:
        return "an empty file"
    if head[:8] == TAGFILE_MAGIC:
        return "a Havok binary tagfile (.hkt), not a packfile"
    if head.lstrip()[:5] in (b"<?xml", b"<hkpa", b"<hkta", b"<hkop"):
        return "an XML file (Havok XML packfile, tagfile or .hko options)"
    if head[4:8] == b"TAG0":
        return "a Havok 2015+ TAG0 tagfile"
    return "not a Havok packfile (first bytes %s)" % head[:8].hex(" ")


class Section:
    __slots__ = ("name", "start", "local_off", "global_off", "virtual_off",
                 "exports_off", "imports_off", "end_off")


class PackfileReader:
    """Parses the container and gives typed access to the data section.

    Offsets passed to the accessors are relative to the data section start. Every
    fixup source that a typed read consumes is recorded in ``used`` so a caller can
    prove that its struct layouts account for every pointer in the file.
    """

    def __init__(self, data, path=""):
        self.b = data
        self.path = path
        self.notes = []
        try:
            self._parse()
        except (struct.error, IndexError, ValueError) as exc:
            raise TruncatedFileError("%struncated or damaged packfile container (%s)"
                                     % (self.where(), exc)) from None

    def where(self):
        return ("%s: " % self.path) if self.path else ""

    def _parse(self):
        b = self.b
        if len(b) < 8 or bytes(b[:8]) != MAGIC:
            raise NotAPackfileError("%sthis is %s" % (self.where(), describe_non_packfile(b)))
        if len(b) < 0x40:
            raise TruncatedFileError("%spackfile header is cut off at %d bytes" % (self.where(), len(b)))
        self.user_tag, self.file_version = struct.unpack_from("<ii", b, 8)
        self.layout = bytes(b[0x10:0x14])
        ptr_size, little = b[0x10], b[0x11]
        (self.num_sections, self.contents_section, self.contents_offset,
         self.contents_cn_section, self.contents_cn_offset) = struct.unpack_from("<5i", b, 0x14)
        self.version = bytes(b[0x28:0x38]).split(b"\0")[0].decode("latin1")
        self.flags, self.max_predicate, self.section_offset = struct.unpack_from("<ihh", b, 0x38)
        what = "%s packfile, file version %d, %d-bit %s-endian layout (%s)" % (
            self.version or "unknown version", self.file_version, ptr_size * 8,
            "little" if little == 1 else "big", self.layout.hex(" "))
        if self.version != VERSION or self.file_version != FILE_VERSION:
            raise UnsupportedVersionError(
                "%sthis is a %s. Fallout 4 needs %s, file version %d"
                % (self.where(), what, VERSION, FILE_VERSION))
        if ptr_size != 8 or little != 1:
            hint = " (a 32-bit export; convert it to the MSVC x64 layout first)" if ptr_size == 4 else ""
            raise UnsupportedLayoutError(
                "%sthis is a %s%s. Fallout 4 needs the 64-bit little-endian layout 08 01 00 01"
                % (self.where(), what, hint))
        if self.layout != b"\x08\x01\x00\x01":
            self.notes.append("layout bytes are %s" % self.layout.hex(" "))
        if self.section_offset < 0:
            self.section_offset = 0
        self.header_extra = bytes(b[0x40:0x40 + self.section_offset])
        self.version_tail = b[0x37]
        at = 0x40 + self.section_offset
        self.sections = []
        for _ in range(self.num_sections):
            if at + 64 > len(b):
                raise TruncatedFileError("%ssection headers are cut off" % self.where())
            s = Section()
            s.name = bytes(b[at:at + 19]).split(b"\0")[0].decode("latin1")
            if b[at + 19] != 0xFF:
                self.notes.append("section tag byte 19 is not 0xFF")
            (s.start, s.local_off, s.global_off, s.virtual_off, s.exports_off,
             s.imports_off, s.end_off) = struct.unpack_from("<7I", b, at + 20)
            if bytes(b[at + 48:at + 64]) != b"\xff" * 16:
                self.notes.append("section header pad is not 16 x 0xFF")
            self.sections.append(s)
            at += 64
        if [s.name for s in self.sections] != SECTION_NAMES:
            raise CorruptFileError("%sunexpected sections %r" % (self.where(), [s.name for s in self.sections]))
        self.cn, self.ty, self.data = self.sections
        for s in self.sections:
            if s.start > len(b) or s.start + s.end_off > len(b):
                raise TruncatedFileError(
                    "%ssection %s needs %d bytes but the file has %d"
                    % (self.where(), s.name, s.start + s.end_off, len(b)))
        if self.cn.start != at:
            self.notes.append("classnames do not start right after the section headers")
        self._read_classnames()
        self._read_fixups()

    def _read_classnames(self):
        b, s = self.b, self.cn
        self.classnames = {}
        self.class_order = []
        p, end = s.start, s.start + s.local_off
        # The table ends at its 0xFF padding. A signature may itself start with 0xFF, so an
        # entry is recognised by the 0x09 separator after its four signature bytes.
        while p + 5 < end and not (b[p] == 0xFF and b[p + 4] != 0x09):
            sig = struct.unpack_from("<I", b, p)[0]
            if b[p + 4] != 0x09:
                raise CorruptFileError("%sclassname entry at 0x%X lacks the 0x09 separator" % (self.where(), p))
            z = b.index(b"\0", p + 5)
            name = bytes(b[p + 5:z]).decode("latin1")
            self.classnames[p + 5 - s.start] = (sig, name)
            self.class_order.append((name, sig))
            p = z + 1
        if bytes(b[p:end]).strip(b"\xff"):
            self.notes.append("classnames tail pad is not 0xFF")
        if (end - s.start) % 16:
            self.notes.append("classnames section size is not a multiple of 16")

    def _read_fixups(self):
        b, s = self.b, self.data
        base = s.start
        self.local = {}
        self.local_order = []
        self.glob = {}
        self.glob_order = []
        self.virtual = []

        def table(a, e, n):
            out = []
            p, stop = base + a, base + e
            if (e - a) % 16:
                self.notes.append("fixup table size is not a multiple of 16")
            while p + 4 * n <= stop:
                t = struct.unpack_from("<%dI" % n, b, p)
                if t[0] == 0xFFFFFFFF:
                    break
                out.append(t)
                p += 4 * n
            if bytes(b[p:stop]).strip(b"\xff"):
                self.notes.append("fixup table pad is not 0xFF")
            return out

        size = s.local_off
        for src, dst in table(s.local_off, s.global_off, 2):
            if src + 8 > size or dst > size:
                raise CorruptFileError("%slocal fixup 0x%X -> 0x%X is outside the data" % (self.where(), src, dst))
            self.local[src] = dst
            self.local_order.append((src, dst))
        for src, sec, dst in table(s.global_off, s.virtual_off, 3):
            if sec != 2 or src + 8 > size or dst >= size:
                raise CorruptFileError("%sglobal fixup 0x%X -> section %d + 0x%X is invalid" % (self.where(), src, sec, dst))
            self.glob[src] = dst
            self.glob_order.append(src)
        for src, sec, off in table(s.virtual_off, s.exports_off, 3):
            if sec != 0 or off not in self.classnames or src >= size:
                raise CorruptFileError("%svirtual fixup at 0x%X names no known class" % (self.where(), src))
            sig, name = self.classnames[off]
            self.virtual.append((src, name, sig))
        if not (s.exports_off == s.imports_off == s.end_off):
            self.notes.append("data section has exports or imports")
        if s.start + s.end_off != len(b):
            self.notes.append("data section end is not the file end")
        if s.local_off % 16:
            self.notes.append("data payload size is not a multiple of 16")
        self.data_size = size
        self.used = set()
        self.objects = {off: name for off, name, _ in self.virtual}
        if self.contents_section != 2:
            raise CorruptFileError("%scontents section index %d" % (self.where(), self.contents_section))
        if self.classnames.get(self.contents_cn_offset, (0, ""))[1] != "hkRootLevelContainer":
            raise CorruptFileError("%scontents class is %r, not hkRootLevelContainer"
                                   % (self.where(), self.classnames.get(self.contents_cn_offset, (0, None))[1]))
        if self.objects.get(self.contents_offset) != "hkRootLevelContainer":
            raise CorruptFileError("%sno hkRootLevelContainer at the contents offset" % self.where())

    # ---- typed access
    def _need(self, o, n):
        if o < 0 or o + n > self.data_size:
            raise TruncatedFileError("%sread of %d bytes at data offset 0x%X runs past the data (0x%X bytes)"
                                     % (self.where(), n, o, self.data_size))
        return self.data.start + o

    def u8(self, o): return self.b[self._need(o, 1)]
    def i8(self, o): return struct.unpack_from("<b", self.b, self._need(o, 1))[0]
    def i16(self, o): return struct.unpack_from("<h", self.b, self._need(o, 2))[0]
    def i32(self, o): return struct.unpack_from("<i", self.b, self._need(o, 4))[0]
    def u32(self, o): return struct.unpack_from("<I", self.b, self._need(o, 4))[0]
    def f32(self, o): return struct.unpack_from("<f", self.b, self._need(o, 4))[0]

    def unpack(self, o, fmt):
        return struct.unpack_from(fmt, self.b, self._need(o, struct.calcsize(fmt)))

    def raw(self, o, n):
        a = self._need(o, n)
        return bytes(self.b[a:a + n])

    def ptr(self, o):
        """Target offset of the pointer stored at o, or None for null."""
        if struct.unpack_from("<Q", self.b, self._need(o, 8))[0] != 0:
            self.notes.append("pointer slot at 0x%X is not zero on disk" % o)
        if o in self.local:
            self.used.add(o)
            return self.local[o]
        if o in self.glob:
            self.used.add(o)
            return self.glob[o]
        return None

    def cstr(self, o):
        t = self.ptr(o)
        if t is None:
            return None
        a = self._need(t, 1)
        z = self.b.find(b"\0", a, self.data.start + self.data_size)
        if z < 0:
            raise TruncatedFileError("%sstring at data offset 0x%X has no terminator" % (self.where(), t))
        return bytes(self.b[a:z]).decode("latin1")

    def array(self, o, elem_size=1):
        """hkArray at o: (data offset or None, size)."""
        size = self.i32(o + 8)
        cap = self.u32(o + 12)
        t = self.ptr(o)
        if cap != (0x80000000 | (size & 0x3FFFFFFF)):
            self.notes.append("hkArray capacityAndFlags 0x%08X with size %d" % (cap, size))
        if size < 0 or (t is None) != (size == 0):
            raise CorruptFileError("%shkArray at 0x%X: size %d but pointer %r" % (self.where(), o, size, t))
        if size:
            self._need(t, size * elem_size)
        return t, size


class DataWriter:
    """Builds the data section with the vanilla layout rules (format spec section 1.5)."""

    def __init__(self):
        self.buf = bytearray()
        self.local = []
        self.glob = []           # (source offset, target key, delta)
        self.virtual = []        # (offset, class name)
        self.placed = {}

    def pad(self, a=16):
        self.buf += b"\0" * (align(len(self.buf), a) - len(self.buf))

    def put(self, o, fmt, *v):
        struct.pack_into(fmt, self.buf, o, *v)

    def obj(self, key, cls, size):
        self.pad(16)
        o = len(self.buf)
        self.buf += b"\0" * size
        self.pad(16)
        self.placed[key] = o
        self.virtual.append((o, cls))
        return o

    def array(self, slot, payload, count):
        """Fill the hkArray header at slot and append its body. Empty arrays keep a null pointer."""
        self.put(slot + 8, "<iI", count, 0x80000000 | count)
        if not count:
            return None
        self.pad(16)
        o = len(self.buf)
        self.local.append((slot, o))
        self.buf += payload
        return o

    def string(self, slot, text):
        if text is None:
            return
        self.local.append((slot, len(self.buf)))
        self.buf += text.encode("latin1") + b"\0"
        self.pad(16)

    def pointer(self, slot, key, delta=0):
        if key is not None:
            self.glob.append((slot, key, delta))


DEFAULT_HEADER = {"user_tag": 0, "flags": 0, "max_predicate": 21,
                  "header_extra": struct.pack("<I", 20) + b"\0" * 12, "version_tail": 0xFF}


def assemble(w, signatures=None, header=None, global_rank=None):
    """Header, section headers, class names and fixup tables around a finished data section."""
    sigs = dict(SIGNATURES)
    sigs.update(signatures or {})
    h = dict(DEFAULT_HEADER)
    h.update(header or {})
    w.pad(16)
    # A file that was read keeps its class name order; new classes go after it.
    used = {cls for _, cls in w.virtual}
    names = list(BASE_CLASSES) + [n for n in h.get("class_order", ()) if n in used and n not in BASE_CLASSES]
    for _, cls in w.virtual:
        if cls not in names:
            names.append(cls)
    cn = bytearray()
    name_off = {}
    for n in names:
        if n not in sigs:
            raise CorruptFileError("no class signature known for %s" % n)
        cn += struct.pack("<IB", sigs[n], 0x09)
        name_off[n] = len(cn)
        cn += n.encode("latin1") + b"\0"
    cn += b"\xff" * (align(len(cn), 16) - len(cn))

    def table(rows):
        t = b"".join(struct.pack("<%dI" % len(r), *r) for r in rows)
        return t + b"\xff" * (align(len(t), 16) - len(t))

    local = table(w.local)
    rows = sorted((src, 2, w.placed[key] + delta) for src, key, delta in w.glob)
    # Files with physics or behavior objects do not sort this table by source. Keep their order.
    if global_rank and all(r[0] in global_rank for r in rows):
        rows.sort(key=lambda r: global_rank[r[0]])
    glob = table(rows)
    virt = table([(o, 0, name_off[cls]) for o, cls in w.virtual])
    extra = h["header_extra"]
    cn_start = 0x40 + len(extra) + 3 * 0x40
    data_start = cn_start + len(cn)
    n = len(w.buf)
    head = MAGIC + struct.pack("<ii", h["user_tag"], FILE_VERSION) + bytes([8, 1, 0, 1])
    head += struct.pack("<5i", 3, 2, 0, 0, name_off["hkRootLevelContainer"])
    head += VERSION.encode() + b"\0" + bytes([h["version_tail"]])
    head += struct.pack("<ihh", h["flags"], h["max_predicate"], len(extra)) + extra

    def section(tag, start, offs):
        return tag.encode() + b"\0" * (19 - len(tag)) + b"\xff" + struct.pack("<7I", start, *offs) + b"\xff" * 16

    head += section("__classnames__", cn_start, [len(cn)] * 6)
    head += section("__types__", data_start, [0] * 6)
    e = n + len(local) + len(glob) + len(virt)
    head += section("__data__", data_start, [n, n + len(local), n + len(local) + len(glob), e, e, e])
    return bytes(head) + bytes(cn) + bytes(w.buf) + local + glob + virt
