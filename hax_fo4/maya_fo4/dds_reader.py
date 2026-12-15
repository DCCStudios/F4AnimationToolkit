"""DDS files: header parsing, block decoders and a PNG writer, for showing game textures in Maya.

    from maya_fo4 import dds_reader as dr
    info = dr.parse(data)                       # format, size, mips, where the pixels start
    w, h, rgba = dr.decode(data, max_size=1024) # top mip, or the first mip no larger than max_size
    dr.write_png(path, w, h, rgba)

Decoders: BC1, BC2, BC3, BC4, BC5, BC7 and the uncompressed 8-bit formats (BGRA, BGRX, RGBA,
R8, R8G8). The result is always RGBA, 8 bits per channel, rows from the top. BC4 gives grey,
BC5 gives red and green with blue 0 (normal maps rebuild blue later, see materials.py).

Every decoder has a pure Python path. When numpy can be imported (mayapy ships it) a vectorised
path is used instead; tests check that both give the same bytes. Tables for BC7 (partitions and
anchor indices) are those of the D3D11 format specification, as DirectXTex lists them.
"""
import struct
import zlib

try:
    import numpy as _np
except Exception:          # plain Python without numpy
    _np = None


class DdsError(Exception):
    pass


BLOCK_BYTES = {71: 8, 72: 8, 74: 16, 75: 16, 77: 16, 78: 16, 80: 8, 81: 8, 83: 16, 84: 16, 95: 16, 96: 16, 98: 16, 99: 16}
PIXEL_BYTES = {28: 4, 29: 4, 87: 4, 88: 4, 91: 4, 61: 1, 49: 2}
FOURCC = {b"DXT1": 71, b"DXT2": 74, b"DXT3": 74, b"DXT4": 77, b"DXT5": 77, b"ATI1": 80, b"BC4U": 80,
          b"BC4S": 81, b"ATI2": 83, b"BC5U": 83, b"BC5S": 84}
NAMES = {71: "BC1", 72: "BC1", 74: "BC2", 75: "BC2", 77: "BC3", 78: "BC3", 80: "BC4", 81: "BC4", 83: "BC5", 84: "BC5",
         95: "BC6H", 96: "BC6H", 98: "BC7", 99: "BC7", 28: "RGBA8", 29: "RGBA8", 87: "BGRA8", 88: "BGRX8", 91: "BGRA8",
         61: "R8", 49: "RG8"}


class DdsInfo(object):
    __slots__ = ("format", "width", "height", "mips", "offset", "cube", "name")

    def __repr__(self):
        return "DdsInfo(%s %dx%d mips=%d)" % (self.name, self.width, self.height, self.mips)


def parse(data):
    """Read a DDS header. Returns DdsInfo with format as a DXGI number."""
    if len(data) < 128 or data[:4] != b"DDS ":
        raise DdsError("not a DDS file")
    size, flags, height, width, pitch, depth, mips = struct.unpack_from("<7I", data, 4)
    pf_size, pf_flags, fourcc, bits, rmask, gmask, bmask, amask = struct.unpack_from("<II4sIIIII", data, 76)
    caps2 = struct.unpack_from("<I", data, 112)[0]
    info = DdsInfo()
    info.width, info.height, info.mips = width, height, max(1, mips)
    info.cube = bool(caps2 & 0x200)
    info.offset = 128
    if pf_flags & 0x4:
        if fourcc == b"DX10":
            info.format = struct.unpack_from("<I", data, 128)[0]
            info.cube = info.cube or bool(struct.unpack_from("<I", data, 136)[0] & 0x4)
            info.offset = 148
        elif fourcc in FOURCC:
            info.format = FOURCC[fourcc]
        else:
            raise DdsError("DDS FourCC %r is not supported" % fourcc)
    elif pf_flags & 0x40 and bits == 32:
        if rmask == 0x00FF0000 and bmask == 0xFF:
            info.format = 87 if (pf_flags & 0x1 and amask) else 88
        elif rmask == 0xFF and bmask == 0x00FF0000:
            info.format = 28
        else:
            raise DdsError("DDS 32-bit masks %08X %08X %08X are not supported" % (rmask, gmask, bmask))
    elif (pf_flags & 0x20000 or pf_flags & 0x2) and bits == 8:
        info.format = 61
    elif pf_flags & 0x80000 and bits == 16:
        info.format = 49
    else:
        raise DdsError("DDS pixel format (flags %X, %d bits) is not supported" % (pf_flags, bits))
    info.name = NAMES.get(info.format, "DXGI %d" % info.format)
    return info


def level_size(fmt, w, h):
    if fmt in BLOCK_BYTES:
        return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * BLOCK_BYTES[fmt]
    if fmt in PIXEL_BYTES:
        return w * h * PIXEL_BYTES[fmt]
    raise DdsError("format %d is not supported" % fmt)


def pick_level(info, max_size=0):
    """(level, width, height, byte offset) of the top mip, or of the first mip no larger than max_size."""
    level, w, h, off = 0, info.width, info.height, info.offset
    while max_size and level < info.mips - 1 and max(w, h) > max_size:
        off += level_size(info.format, w, h)
        level += 1
        w, h = max(1, w >> 1), max(1, h >> 1)
    return level, w, h, off


def decode(data, max_size=0, use_numpy=True):
    """(width, height, RGBA bytes) of one mip of a DDS file (see pick_level)."""
    info = parse(data)
    _level, w, h, off = pick_level(info, max_size)
    n = level_size(info.format, w, h)
    if off + n > len(data):
        raise DdsError("DDS data is shorter than its header says")
    return w, h, decode_level(info.format, w, h, data[off:off + n], use_numpy and _np is not None)


def sample_pixels(data, max_size=0, max_blocks=4096):
    """RGBA bytes of an even sample of one mip's pixels, in no particular order: for a mean color. The mip is the one
    decode() would take; when it is block compressed and larger than max_blocks blocks (a texture saved without small
    mips), every n-th block is decoded and the rest is skipped, which is what makes this cheap. Returns None when a
    sample cannot be taken this way (no numpy, or an uncompressed format): decode() the level then."""
    if _np is None:
        return None
    info = parse(data)
    _level, w, h, off = pick_level(info, max_size)
    fn = {71: "bc1", 72: "bc1", 74: "bc2", 75: "bc2", 77: "bc3", 78: "bc3", 80: "bc4", 81: "bc4",
          83: "bc5", 84: "bc5", 98: "bc7", 99: "bc7"}.get(info.format)
    if fn is None:
        return None
    n = level_size(info.format, w, h)
    if off + n > len(data):
        raise DdsError("DDS data is shorter than its header says")
    count = max(1, (w + 3) // 4) * max(1, (h + 3) // 4)
    blocks = _np.frombuffer(data[off:off + n], dtype=_np.uint8).reshape(count, BLOCK_BYTES[info.format])
    if count > max_blocks:
        step = -(-count // max_blocks)
        if step % max(1, (w + 3) // 4) == 0:        # never one whole column of the picture
            step += 1
        blocks = blocks[::step]
    px = globals()["_np_" + fn](blocks)                                # (blocks, 16, 4)
    return px.reshape(-1, 4).astype(_np.uint8).tobytes()


def decode_level(fmt, w, h, raw, use_numpy=True):
    fn = {71: "bc1", 72: "bc1", 74: "bc2", 75: "bc2", 77: "bc3", 78: "bc3", 80: "bc4", 81: "bc4",
          83: "bc5", 84: "bc5", 98: "bc7", 99: "bc7"}.get(fmt)
    if fn is None:
        return _uncompressed(fmt, w, h, raw)
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    if use_numpy and _np is not None:
        blocks = _np.frombuffer(raw, dtype=_np.uint8).reshape(bw * bh, BLOCK_BYTES[fmt])
        px = globals()["_np_" + fn](blocks)                       # (blocks, 16, 4)
        img = px.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
        return img[:h, :w].astype(_np.uint8).tobytes()
    dec = globals()["_py_" + fn]
    size = BLOCK_BYTES[fmt]
    out = bytearray(w * h * 4)
    for by in range(bh):
        for bx in range(bw):
            i = by * bw + bx
            px = dec(raw[i * size:(i + 1) * size])
            for py in range(4):
                y = by * 4 + py
                if y >= h:
                    break
                for pxi in range(4):
                    x = bx * 4 + pxi
                    if x >= w:
                        break
                    o = (y * w + x) * 4
                    out[o:o + 4] = px[py * 4 + pxi]
    return bytes(out)


def _uncompressed(fmt, w, h, raw):
    n = w * h
    if fmt in (28, 29):
        return bytes(raw[:n * 4])
    if fmt in (87, 88, 91):
        if _np is not None:
            a = _np.frombuffer(raw[:n * 4], dtype=_np.uint8).reshape(n, 4)[:, [2, 1, 0, 3]].copy()
            if fmt == 88:
                a[:, 3] = 255
            return a.tobytes()
        out = bytearray(n * 4)
        for i in range(n):
            b, g, r, a = raw[4 * i:4 * i + 4]
            out[4 * i:4 * i + 4] = bytes((r, g, b, 255 if fmt == 88 else a))
        return bytes(out)
    if fmt == 61:
        out = bytearray(n * 4)
        for i in range(n):
            v = raw[i]
            out[4 * i:4 * i + 4] = bytes((v, v, v, 255))
        return bytes(out)
    if fmt == 49:
        out = bytearray(n * 4)
        for i in range(n):
            out[4 * i:4 * i + 4] = bytes((raw[2 * i], raw[2 * i + 1], 0, 255))
        return bytes(out)
    raise DdsError("format %d is not supported" % fmt)


# --------------------------------------------------------------------------- pure Python block decoders

def _rgb565(c):
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return [(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)]


def _color_block(b, bc1):
    c0, c1, idx = struct.unpack_from("<HHI", b, 0)
    e0, e1 = _rgb565(c0), _rgb565(c1)
    if c0 > c1 or not bc1:
        pal = [e0 + [255], e1 + [255], [(2 * x + y + 1) // 3 for x, y in zip(e0, e1)] + [255],
               [(x + 2 * y + 1) // 3 for x, y in zip(e0, e1)] + [255]]
    else:
        pal = [e0 + [255], e1 + [255], [(x + y) // 2 for x, y in zip(e0, e1)] + [255], [0, 0, 0, 0]]
    return [list(pal[(idx >> (2 * i)) & 3]) for i in range(16)]


def _alpha_block(b):
    a0, a1 = b[0], b[1]
    bits = int.from_bytes(b[2:8], "little")
    if a0 > a1:
        pal = [a0, a1] + [((7 - i) * a0 + i * a1 + 3) // 7 for i in range(1, 7)]
    else:
        pal = [a0, a1] + [((5 - i) * a0 + i * a1 + 2) // 5 for i in range(1, 5)] + [0, 255]
    return [pal[(bits >> (3 * i)) & 7] for i in range(16)]


def _py_bc1(b):
    return [bytes(p) for p in _color_block(b, True)]


def _py_bc2(b):
    px = _color_block(b[8:16], False)
    bits = int.from_bytes(b[0:8], "little")
    for i in range(16):
        a = (bits >> (4 * i)) & 15
        px[i][3] = a * 17
    return [bytes(p) for p in px]


def _py_bc3(b):
    px = _color_block(b[8:16], False)
    al = _alpha_block(b[0:8])
    for i in range(16):
        px[i][3] = al[i]
    return [bytes(p) for p in px]


def _py_bc4(b):
    return [bytes((v, v, v, 255)) for v in _alpha_block(b[0:8])]


def _py_bc5(b):
    r, g = _alpha_block(b[0:8]), _alpha_block(b[8:16])
    return [bytes((r[i], g[i], 0, 255)) for i in range(16)]


# BC7 tables (D3D11 specification).
P2 = ("0011001100110011000100010001000101110111011101110001001100110111000000010001001100110111011111110001001101111111"
      "0000000100110111000000000001001100110111111111110000000101111111000000000001011100010111111111110000000011111111"
      "0000111111111111000000000000111100001000111011110111000100000000000000001000111001110011000100000011000100000000"
      "0000100011001110000000001000110001110011001100010011000100010000000010001000110001100110011001100011011001101100"
      "0001011111101000000011111111000001110001100011100011100110011100010101010101010100001111000011110101101001011010"
      "0011001111001100001111000011110001010101101010100110100101101001010110101010010101110011110011100001001111001000"
      "0011001001001100001110111101110001101001100101100011110011000011011001101001100100000110011000000100111001000000"
      "0010011100100000000000100111001000000100111001000110110010010011001101101100100101100011100111000011100111000110"
      "0110110011001001011000110011100101111110100000010001100011100111000011110011001100110011111100000010001011101110"
      "0100010001110111")
P3 = ("0011001102212222000100112211222100002001221122110222002200110111000000001122112200110011002200220022002211111111"
      "0011001122112211000000001111222200001111111122220000111122222222001200120012001201120112011201120122012201220122"
      "0011011211221222001120012200222000010011011211220111001120012200000011221122112200220022002211110111011102220222"
      "0001000122212221000000110122012200001100221022100122012200110000001200121122222201101221122101100000011012211221"
      "0022110211020022011001102002222200110122012200110000200022112221000000021122122202220022001200110011001200220222"
      "0120012001200120000011112222000001201201201201200120201212010120001122001122001100111122220000110101010122222222"
      "0000000021212121002211220022112200220011002200110220122102201221010122222222010100002121212121210101010101012222"
      "0222011102220111000211120002111200002112211221120222011101110222000211121112000201100110011022220000000021122112"
      "0110011022222222002200110011002200221122112200220000000000002112000200010002000102221222022212220101222222222222"
      "0111201122012220")
A2 = (15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2,
      15, 15, 6, 8, 2, 8, 15, 15, 2, 8, 2, 2, 2, 15, 15, 6, 6, 2, 6, 8, 15, 15, 2, 2, 15, 15, 15, 15, 15, 2, 2, 15)
A3A = (3, 3, 15, 15, 8, 3, 15, 15, 8, 8, 6, 6, 6, 5, 3, 3, 3, 3, 8, 15, 3, 3, 6, 10, 5, 8, 8, 6, 8, 5, 15, 15,
       8, 15, 3, 5, 6, 10, 8, 15, 15, 3, 15, 5, 15, 15, 15, 15, 3, 15, 5, 5, 5, 8, 5, 10, 5, 10, 8, 13, 15, 12, 3, 3)
A3B = (15, 8, 8, 3, 15, 15, 3, 8, 15, 15, 15, 15, 15, 15, 15, 8, 15, 8, 15, 3, 15, 8, 15, 8, 3, 15, 6, 10, 15, 15, 10, 8,
       15, 3, 15, 10, 10, 8, 9, 10, 6, 15, 8, 15, 3, 6, 6, 8, 15, 3, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 3, 15, 15, 8)
W2 = (0, 21, 43, 64)
W3 = (0, 9, 18, 27, 37, 46, 55, 64)
W4 = (0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64)
WEIGHTS = {2: W2, 3: W3, 4: W4}
# mode: subsets, partition bits, rotation bits, index selection bit, color bits, alpha bits,
#       endpoint p-bits, shared p-bits, index bits, second index bits
MODES = ((3, 4, 0, 0, 4, 0, 1, 0, 3, 0), (2, 6, 0, 0, 6, 0, 0, 1, 3, 0), (3, 6, 0, 0, 5, 0, 0, 0, 2, 0),
         (2, 6, 0, 0, 7, 0, 1, 0, 2, 0), (1, 0, 2, 1, 5, 6, 0, 0, 2, 3), (1, 0, 2, 0, 7, 8, 0, 0, 2, 2),
         (1, 0, 0, 0, 7, 7, 1, 0, 4, 0), (2, 6, 0, 0, 5, 5, 1, 0, 2, 0))


def _partition(ns, part):
    if ns == 1:
        return [0] * 16, (0,)
    if ns == 2:
        return [int(c) for c in P2[part * 16:part * 16 + 16]], (0, A2[part])
    return [int(c) for c in P3[part * 16:part * 16 + 16]], (0, A3A[part], A3B[part])


def _unq(v, n):
    v <<= 8 - n
    return v | (v >> n)


def _interp(e0, e1, w):
    return ((64 - w) * e0 + w * e1 + 32) >> 6


def _py_bc7(b):
    v = int.from_bytes(bytes(b), "little")
    mode = 0
    while mode < 8 and not (v >> mode) & 1:
        mode += 1
    if mode == 8:
        return [bytes((0, 0, 0, 0))] * 16
    ns, pb, rb, isb, cb, ab, epb, spb, ib, ib2 = MODES[mode]
    pos = mode + 1

    def take(n):
        nonlocal pos
        r = (v >> pos) & ((1 << n) - 1)
        pos += n
        return r

    part = take(pb)
    rot = take(rb)
    isel = take(isb)
    ne = ns * 2
    ep = [[0, 0, 0, 255] for _ in range(ne)]
    for c in range(3):
        for e in range(ne):
            ep[e][c] = take(cb)
    if ab:
        for e in range(ne):
            ep[e][3] = take(ab)
    if epb:
        pbits = [take(1) for _ in range(ne)]
    elif spb:
        sp = [take(1) for _ in range(ns)]
        pbits = [sp[e // 2] for e in range(ne)]
    else:
        pbits = None
    for e in range(ne):
        for c in range(4 if ab else 3):
            n = cb if c < 3 else ab
            x = ep[e][c]
            if pbits is not None:
                x = (x << 1) | pbits[e]
                n += 1
            ep[e][c] = _unq(x, n)
    subset, anchors = _partition(ns, part)
    idx1 = []
    for i in range(16):
        n = ib - 1 if i in anchors else ib
        idx1.append(take(n))
    idx2 = None
    if ib2:
        idx2 = []
        for i in range(16):
            n = ib2 - 1 if i == 0 else ib2
            idx2.append(take(n))
    out = []
    for i in range(16):
        s = subset[i]
        e0, e1 = ep[2 * s], ep[2 * s + 1]
        if idx2 is None:
            w = WEIGHTS[ib][idx1[i]]
            px = [_interp(e0[c], e1[c], w) for c in range(4)]
        else:
            if isel:
                wc, wa = WEIGHTS[ib2][idx2[i]], WEIGHTS[ib][idx1[i]]
            else:
                wc, wa = WEIGHTS[ib][idx1[i]], WEIGHTS[ib2][idx2[i]]
            px = [_interp(e0[c], e1[c], wc) for c in range(3)] + [_interp(e0[3], e1[3], wa)]
        if rot:
            px[rot - 1], px[3] = px[3], px[rot - 1]
        out.append(bytes(px))
    return out


# --------------------------------------------------------------------------- numpy block decoders

def _np_565(c):
    c = c.astype(_np.int32)
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return _np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)], axis=-1)


def _np_color(blocks, bc1):
    c0 = blocks[:, 0].astype(_np.int32) | (blocks[:, 1].astype(_np.int32) << 8)
    c1 = blocks[:, 2].astype(_np.int32) | (blocks[:, 3].astype(_np.int32) << 8)
    idx = (blocks[:, 4].astype(_np.int64) | (blocks[:, 5].astype(_np.int64) << 8) |
           (blocks[:, 6].astype(_np.int64) << 16) | (blocks[:, 7].astype(_np.int64) << 24))
    e0, e1 = _np_565(c0), _np_565(c1)
    n = len(blocks)
    pal = _np.zeros((n, 4, 4), dtype=_np.int32)
    pal[:, 0, :3], pal[:, 1, :3] = e0, e1
    pal[:, :, 3] = 255
    four = (c0 > c1) if bc1 else _np.ones(n, dtype=bool)
    p2_4 = (2 * e0 + e1 + 1) // 3
    p3_4 = (e0 + 2 * e1 + 1) // 3
    p2_3 = (e0 + e1) // 2
    pal[:, 2, :3] = _np.where(four[:, None], p2_4, p2_3)
    pal[:, 3, :3] = _np.where(four[:, None], p3_4, 0)
    pal[:, 3, 3] = _np.where(four, 255, 0)
    sel = (idx[:, None] >> (2 * _np.arange(16))[None, :]) & 3
    return _np.take_along_axis(pal, sel[:, :, None].repeat(4, axis=2).astype(_np.intp), axis=1)


def _np_alpha(blocks):
    a0 = blocks[:, 0].astype(_np.int32)
    a1 = blocks[:, 1].astype(_np.int32)
    bits = _np.zeros(len(blocks), dtype=_np.int64)
    for k in range(6):
        bits |= blocks[:, 2 + k].astype(_np.int64) << (8 * k)
    n = len(blocks)
    pal = _np.zeros((n, 8), dtype=_np.int32)
    pal[:, 0], pal[:, 1] = a0, a1
    eight = a0 > a1
    for i in range(1, 7):
        pal[:, 1 + i] = ((7 - i) * a0 + i * a1 + 3) // 7
    six = _np.zeros((n, 8), dtype=_np.int32)
    for i in range(1, 5):
        six[:, 1 + i] = ((5 - i) * a0 + i * a1 + 2) // 5
    six[:, 6], six[:, 7] = 0, 255
    pal[:, 2:] = _np.where(eight[:, None], pal[:, 2:], six[:, 2:])
    sel = (bits[:, None] >> (3 * _np.arange(16))[None, :]) & 7
    return _np.take_along_axis(pal, sel.astype(_np.intp), axis=1)


def _np_bc1(blocks):
    return _np_color(blocks, True)


def _np_bc2(blocks):
    px = _np_color(blocks[:, 8:16], False)
    bits = _np.zeros(len(blocks), dtype=_np.uint64)
    for k in range(8):
        bits |= blocks[:, k].astype(_np.uint64) << _np.uint64(8 * k)
    a = (bits[:, None] >> (_np.arange(16, dtype=_np.uint64) * _np.uint64(4))[None, :]) & _np.uint64(15)
    px[:, :, 3] = a.astype(_np.int32) * 17
    return px


def _np_bc3(blocks):
    px = _np_color(blocks[:, 8:16], False)
    px[:, :, 3] = _np_alpha(blocks[:, 0:8])
    return px


def _np_bc4(blocks):
    a = _np_alpha(blocks[:, 0:8])
    return _np.stack([a, a, a, _np.full_like(a, 255)], axis=-1)


def _np_bc5(blocks):
    r, g = _np_alpha(blocks[:, 0:8]), _np_alpha(blocks[:, 8:16])
    return _np.stack([r, g, _np.zeros_like(r), _np.full_like(r, 255)], axis=-1)


_NP_TABLES = {}


def _np_tables():
    if not _NP_TABLES:
        sub = {1: _np.zeros((64, 16), dtype=_np.intp)}
        anc = {1: _np.zeros((64, 16), dtype=bool)}
        for ns, table in ((2, P2), (3, P3)):
            sub[ns] = _np.array([[int(c) for c in table[p * 16:p * 16 + 16]] for p in range(64)], dtype=_np.intp)
            a = _np.zeros((64, 16), dtype=bool)
            for p in range(64):
                a[p, 0] = True
                a[p, A2[p] if ns == 2 else A3A[p]] = True
                if ns == 3:
                    a[p, A3B[p]] = True
            anc[ns] = a
        anc[1][:, 0] = True
        _NP_TABLES.update(sub=sub, anc=anc, w={k: _np.array(v, dtype=_np.int32) for k, v in WEIGHTS.items()})
    return _NP_TABLES


def _np_bc7(blocks):
    n = len(blocks)
    out = _np.zeros((n, 16, 4), dtype=_np.int32)
    bits = _np.unpackbits(blocks, axis=1, bitorder="little").astype(_np.int64)     # (n, 128)
    low = blocks[:, 0]
    mode = _np.full(n, 8, dtype=_np.int32)
    for m in range(7, -1, -1):
        mode = _np.where((low >> m) & 1 == 1, m, mode)
    tab = _np_tables()
    for m in range(8):
        sel = _np.nonzero(mode == m)[0]
        if not len(sel):
            continue
        out[sel] = _np_bc7_mode(m, bits[sel], tab)
    return out


def _np_field(bits, start, n):
    v = _np.zeros(len(bits), dtype=_np.int64)
    for i in range(n):
        v |= bits[:, start + i] << i
    return v


def _np_bc7_mode(m, bits, tab):
    ns, pb, rb, isb, cb, ab, epb, spb, ib, ib2 = MODES[m]
    k = len(bits)
    pos = m + 1
    part = _np_field(bits, pos, pb) if pb else _np.zeros(k, dtype=_np.int64)
    pos += pb
    rot = _np_field(bits, pos, rb) if rb else _np.zeros(k, dtype=_np.int64)
    pos += rb
    isel = _np_field(bits, pos, isb) if isb else _np.zeros(k, dtype=_np.int64)
    pos += isb
    ne = ns * 2
    ep = _np.zeros((k, ne, 4), dtype=_np.int64)
    ep[:, :, 3] = 255
    for c in range(3):
        for e in range(ne):
            ep[:, e, c] = _np_field(bits, pos, cb)
            pos += cb
    if ab:
        for e in range(ne):
            ep[:, e, 3] = _np_field(bits, pos, ab)
            pos += ab
    nch = 4 if ab else 3
    if epb or spb:
        pbits = _np.zeros((k, ne), dtype=_np.int64)
        if epb:
            for e in range(ne):
                pbits[:, e] = bits[:, pos]
                pos += 1
        else:
            for s in range(ns):
                pbits[:, 2 * s] = bits[:, pos]
                pbits[:, 2 * s + 1] = bits[:, pos]
                pos += 1
        for c in range(nch):
            n = (cb if c < 3 else ab) + 1
            x = (ep[:, :, c] << 1) | pbits
            x <<= 8 - n
            ep[:, :, c] = x | (x >> n)
    else:
        for c in range(nch):
            n = cb if c < 3 else ab
            x = ep[:, :, c] << (8 - n)
            ep[:, :, c] = x | (x >> n)
    part_i = part.astype(_np.intp)
    subset = tab["sub"][ns][part_i]                       # (k, 16)
    anchor = tab["anc"][ns][part_i]                       # (k, 16)
    width1 = ib - anchor.astype(_np.int64)                # bits per pixel index
    off1 = pos + _np.concatenate([_np.zeros((k, 1), dtype=_np.int64), _np.cumsum(width1, axis=1)[:, :-1]], axis=1)
    rows = _np.arange(k)[:, None]
    idx1 = _np.zeros((k, 16), dtype=_np.int64)
    for b in range(ib):
        valid = b < width1
        col = _np.minimum(off1 + b, 127)
        idx1 |= _np.where(valid, bits[rows, col], 0) << b
    pos_end1 = pos + 16 * ib - ns
    w1 = tab["w"][ib][idx1]
    if ib2:
        width2 = _np.full((k, 16), ib2, dtype=_np.int64)
        width2[:, 0] -= 1
        off2 = pos_end1 + _np.concatenate([_np.zeros((k, 1), dtype=_np.int64), _np.cumsum(width2, axis=1)[:, :-1]], axis=1)
        idx2 = _np.zeros((k, 16), dtype=_np.int64)
        for b in range(ib2):
            valid = b < width2
            col = _np.minimum(off2 + b, 127)
            idx2 |= _np.where(valid, bits[rows, col], 0) << b
        w2 = tab["w"][ib2][idx2]
        wc = _np.where(isel[:, None] == 1, w2, w1)
        wa = _np.where(isel[:, None] == 1, w1, w2)
    else:
        wc = wa = w1
    e0 = _np.take_along_axis(ep, (2 * subset)[:, :, None].repeat(4, axis=2), axis=1)      # (k, 16, 4)
    e1 = _np.take_along_axis(ep, (2 * subset + 1)[:, :, None].repeat(4, axis=2), axis=1)
    px = _np.zeros((k, 16, 4), dtype=_np.int64)
    px[:, :, :3] = ((64 - wc)[:, :, None] * e0[:, :, :3] + wc[:, :, None] * e1[:, :, :3] + 32) >> 6
    px[:, :, 3] = ((64 - wa) * e0[:, :, 3] + wa * e1[:, :, 3] + 32) >> 6
    if rb:
        for r in (1, 2, 3):
            s = rot == r
            if s.any():
                tmp = px[s, :, r - 1].copy()
                px[s, :, r - 1] = px[s, :, 3]
                px[s, :, 3] = tmp
    return px.astype(_np.int32)


# --------------------------------------------------------------------------- PNG and helpers

def write_png(path, width, height, rgba, channels=4, level=6):
    """Write 8-bit RGBA (or RGB when channels is 3) rows from the top as a PNG file."""
    stride = width * 4
    if _np is not None:
        a = _np.frombuffer(rgba, dtype=_np.uint8).reshape(height, width, 4)[:, :, :channels]
        rows = _np.concatenate([_np.zeros((height, 1), dtype=_np.uint8), a.reshape(height, width * channels)], axis=1)
        raw = rows.tobytes()
    else:
        parts = []
        for y in range(height):
            row = rgba[y * stride:(y + 1) * stride]
            if channels == 3:
                row = bytes(b for i, b in enumerate(row) if i % 4 != 3)
            parts.append(b"\0" + bytes(row))
        raw = b"".join(parts)

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    color_type = 6 if channels == 4 else 2
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, level)) + chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)
    return path


def read_png(path):
    """(width, height, RGBA bytes) of an 8-bit RGB or RGBA PNG without interlace (for tests)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise DdsError("not a PNG file")
    p, idat, w = 8, [], None
    while p < len(data):
        n = struct.unpack_from(">I", data, p)[0]
        tag = data[p + 4:p + 8]
        body = data[p + 8:p + 8 + n]
        if tag == b"IHDR":
            w, h, depth, ctype, _c, _f, inter = struct.unpack(">IIBBBBB", body)
            if depth != 8 or ctype not in (2, 6) or inter:
                raise DdsError("PNG kind not read here")
        elif tag == b"IDAT":
            idat.append(body)
        p += 12 + n
    ch = 4 if ctype == 6 else 3
    raw = zlib.decompress(b"".join(idat))
    stride = w * ch
    out = bytearray(w * h * 4)
    prev = bytearray(stride)
    for y in range(h):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - ch] if i >= ch else 0
            b = prev[i]
            c = prev[i - ch] if i >= ch else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else (b if pb <= pc else c))) & 255
        for x in range(w):
            o = (y * w + x) * 4
            out[o:o + 3] = line[x * ch:x * ch + 3]
            out[o + 3] = line[x * ch + 3] if ch == 4 else 255
        prev = line
    return w, h, bytes(out)
