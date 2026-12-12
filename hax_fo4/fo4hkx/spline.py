"""hkaSplineCompressedAnimation codec: decoder for every quantization type and an encoder
that follows Havok's compressor (hkaSplineCompressedAnimationCtor.cpp).

Data layout: docs/research/01_fo4_hkx_format.md section 5. Algorithm:
docs/research/02_havok_tools_2014_pipeline.md section 6.
"""
import math
import struct
from dataclasses import dataclass, field, replace

from . import nurbs
from .errors import CorruptFileError, EncodeError
from .limits import check_counts, check_encode_counts
from .objects import SplineAnimation

POLAR32, THREECOMP40, THREECOMP48, THREECOMP24, STRAIGHT16, UNCOMPRESSED = range(6)
BITS8, BITS16 = 0, 1
ROTATION_NAMES = ["POLAR32", "THREECOMP40", "THREECOMP48", "THREECOMP24", "STRAIGHT16", "UNCOMPRESSED"]
SCALAR_NAMES = ["BITS8", "BITS16"]
ROT_SIZE = [4, 5, 6, 3, 2, 16]
ROT_ALIGN = [4, 1, 2, 1, 2, 4]
_SQRT_HALF = 0.70710678118654752


def _align(x, a):
    return (x + a - 1) & ~(a - 1)


# --------------------------------------------------------------------------- quaternion packing

def unpack_rotation(fmt, d, p):
    """One packed quaternion (x, y, z, w) at offset p. Not renormalised, as in the engine."""
    if fmt == THREECOMP40:
        v = int.from_bytes(d[p:p + 5], "little")
        k = _SQRT_HALF / 2047.0
        c = [((v & 0xFFF) - 2047) * k, (((v >> 12) & 0xFFF) - 2047) * k, (((v >> 24) & 0xFFF) - 2047) * k]
        idx = (v >> 36) & 3
        s = 1.0 - c[0] * c[0] - c[1] * c[1] - c[2] * c[2]
        m = math.sqrt(s) if s > 0 else 0.0
        if (v >> 38) & 1:
            m = -m
        c.insert(idx, m)
        return c
    if fmt == THREECOMP48 or fmt == THREECOMP24:
        if fmt == THREECOMP48:
            a, b_, c_ = struct.unpack_from("<3H", d, p)
            top, lim, sh, mid, k = 0x8000, 0x7FFF, 15, 16383.0, _SQRT_HALF / 16383.0
        else:
            a, b_, c_ = d[p], d[p + 1], d[p + 2]
            top, lim, sh, mid, k = 0x80, 0x7F, 7, 63.0, _SQRT_HALF / 63.0
        idx = ((b_ >> sh) << 1) | (a >> sh)
        c = [((a & lim) - mid) * k, ((b_ & lim) - mid) * k, ((c_ & lim) - mid) * k]
        s = 1.0 - c[0] * c[0] - c[1] * c[1] - c[2] * c[2]
        m = math.sqrt(s) if s > 0 else 0.0
        if c_ & top:
            m = -m
        c.insert(idx, m)
        return c
    if fmt == UNCOMPRESSED:
        return list(struct.unpack_from("<4f", d, p))
    if fmt == STRAIGHT16:
        c = [((d[p] & 15) - 7) / 7.0, ((d[p] >> 4) - 7) / 7.0, ((d[p + 1] & 15) - 7) / 7.0, ((d[p + 1] >> 4) - 7) / 7.0]
        n = math.sqrt(sum(x * x for x in c)) or 1.0
        return [x / n for x in c]
    if fmt == POLAR32:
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
    raise CorruptFileError("rotation quantization type %d does not exist" % fmt)


def _quant(x, nearest):
    """Float to integer the way the packers do: Havok truncates, nearest halves the error."""
    return int(math.floor(x + 0.5)) if nearest else int(x)


def _f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def _scaled(c, scale, nearest):
    """Component times scale as an integer. Truncating mode multiplies in float32 and cuts
    toward zero, as HCT 2014's cvttps2dq does."""
    if nearest:
        return int(math.floor(c * scale + 0.5))
    return int(_f32(_f32(c) * _f32(scale)))


def pack_rotation(fmt, q, nearest=True):
    """Pack a unit quaternion (x, y, z, w). Mirrors hkaSignedQuaternion::packSignedQuaternionNN."""
    if fmt in (THREECOMP40, THREECOMP48, THREECOMP24):
        # When two components tie for largest, HCT 2014's lookup table drops the higher index.
        idx = 0
        for i in range(1, 4):
            if abs(q[i]) >= abs(q[idx]):
                idx = i
        rest = [q[i] for i in range(4) if i != idx]
        neg = 1 if q[idx] < 0 else 0
        if fmt == THREECOMP40:
            v = 0
            for i, c in enumerate(rest):
                v |= max(0, min(4095, _scaled(c, 2894.8951621777255, nearest) + 2047)) << (12 * i)
            v |= (idx << 36) | (neg << 38)
            return v.to_bytes(5, "little")
        if fmt == THREECOMP48:
            w = [max(0, min(32767, _scaled(c, 23169.060792358416, nearest) + 16383)) for c in rest]
            return struct.pack("<3H", w[0] | ((idx & 1) << 15), w[1] | ((idx >> 1) << 15), w[2] | (neg << 15))
        w = [max(0, min(127, _scaled(c, 89.09545442950499, nearest) + 63)) for c in rest]
        return bytes([w[0] | ((idx & 1) << 7), w[1] | ((idx >> 1) << 7), w[2] | (neg << 7)])
    if fmt == UNCOMPRESSED:
        return struct.pack("<4f", *q)
    if fmt == STRAIGHT16:
        n = [max(0, min(15, _scaled(c, 7.0, nearest) + 7)) for c in q]
        return bytes([n[0] | (n[1] << 4), n[2] | (n[3] << 4)])
    if fmt == POLAR32:
        signs = sum((1 << (28 + i)) for i in range(4) if q[i] < 0)
        x, y, z, w = (abs(c) for c in q)
        ln = math.sqrt(x * x + y * y + z * z)
        if ln == 0.0:
            # Havok writes 0 here, which turns (0, 0, 0, -1) into (0, 0, 0, 1): the same
            # rotation with the other sign. Keeping the sign bits keeps the track continuous.
            return struct.pack("<I", signs)
        x, y, z = x / ln, y / ln, z / ln
        ipitch = int((2.0 * math.acos(min(1.0, z)) / math.pi) * 511.0 + 0.5)
        yaw = math.atan2(y, x) if (x != 0.0 or y != 0.0) else 0.0
        iyaw = int((2.0 * yaw / math.pi) * (2 * ipitch) + 0.5)
        e = ipitch * ipitch + iyaw
        iw = int(math.sqrt(max(0.0, 1.0 - w)) * 1023.0 + 0.5)
        return struct.pack("<I", signs | ((iw & 0x3FF) << 18) | (e & 0x3FFFF))
    raise EncodeError("rotation quantization type %r does not exist" % (fmt,))


# --------------------------------------------------------------------------- decoder

def read_knots(d, p):
    n = d[p] | (d[p + 1] << 8)
    deg = d[p + 2]
    cnt = n + deg + 2
    knots = d[p + 3:p + 3 + cnt]
    if deg < 1 or deg > 3 or len(knots) != cnt:
        raise CorruptFileError("spline knot header at data offset 0x%X is invalid (n=%d, degree=%d)" % (p, n, deg))
    return n, deg, knots, p + 3 + cnt


def find_span(n, deg, knots, qt):
    """Knot span the engine picks for the truncated local frame qt."""
    if qt >= knots[n + 1]:
        return n
    if qt <= knots[0]:
        return deg
    lo, hi = deg, n + 1
    mid = (lo + hi) >> 1
    steps = 0
    while not (knots[mid] <= qt < knots[mid + 1]):
        if qt >= knots[mid]:
            lo = mid
        else:
            hi = mid
        mid = (lo + hi) // 2
        steps += 1
        if steps > 40:
            # Only a damaged knot vector (unsorted, or not clamped at the start) gets here.
            raise CorruptFileError("spline knot vector is not sorted")
    return mid


def de_boor(deg, knots, span, ctrl, u):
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
    """One channel of one track in one block: a constant or a B-spline over local frames."""
    __slots__ = ("const", "n", "deg", "knots", "ctrl", "ranges")

    def __init__(self):
        self.ranges = {}         # vector channels: spline axis -> stored (minimum, maximum)
        self.const = None
        self.n = self.deg = 0
        self.knots = None
        self.ctrl = None

    def at(self, u):
        if self.ctrl is None:
            return self.const
        span = find_span(self.n, self.deg, self.knots, int(u))
        return de_boor(self.deg, self.knots, span, self.ctrl, u)


def read_vector(d, p, mask, width, default):
    """Translation, scale (three axes) or float track (axis 0). Returns (Channel, new offset)."""
    ch = Channel()
    spline = mask & 0xF0
    if spline:
        ch.n, ch.deg, ch.knots, p = read_knots(d, p)
    p = _align(p, 4)
    static = [default] * 3
    lo = [0.0] * 3
    hi = [0.0] * 3
    for ax in range(3):
        if mask & (1 << ax):
            static[ax] = struct.unpack_from("<f", d, p)[0]
            p += 4
        elif mask & (0x10 << ax):
            lo[ax], hi[ax] = struct.unpack_from("<2f", d, p)
            ch.ranges[ax] = (lo[ax], hi[ax])
            p += 8
    if not spline:
        ch.const = static
        return ch, p
    axes = [ax for ax in range(3) if mask & (0x10 << ax) and not mask & (1 << ax)]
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
    return ch, p + (ch.n + 1) * step


def read_rotation(d, p, mask, fmt):
    ch = Channel()
    size, al = ROT_SIZE[fmt], ROT_ALIGN[fmt]
    if mask & 0xF0:
        ch.n, ch.deg, ch.knots, p = read_knots(d, p)
        p = _align(p, al)
        if p + (ch.n + 1) * size > len(d):
            raise CorruptFileError("spline rotation control points run past the data")
        ch.ctrl = [unpack_rotation(fmt, d, p + i * size) for i in range(ch.n + 1)]
        return ch, p + (ch.n + 1) * size
    if mask & 0x0F:
        p = _align(p, al)
        if p + size > len(d):
            raise CorruptFileError("spline static rotation runs past the data")
        ch.const = unpack_rotation(fmt, d, p)
        return ch, p + size
    ch.const = [0.0, 0.0, 0.0, 1.0]
    return ch, p


class Block:
    """Parsed block: tracks[t] = (translation, rotation, scale) channels and their mask bytes."""
    __slots__ = ("tracks", "floats", "masks", "float_masks", "transform_end", "float_end")


def parse_block(an, blk):
    d = an.data
    nt, nf = an.num_transform_tracks, an.num_float_tracks
    try:
        base = an.block_offsets[blk]
        if base + an.mask_and_quantization_size > len(d):
            raise CorruptFileError("spline block %d starts past the data" % blk)
        p = base + an.mask_and_quantization_size
        out = Block()
        out.tracks, out.masks, out.floats, out.float_masks = [], [], [], []
        for t in range(nt):
            q, pm, rm, sm = d[base + 4 * t:base + 4 * t + 4]
            pq, rq, sq = q & 3, (q >> 2) & 0xF, q >> 6
            if pq > 1 or sq > 1 or rq > 5:
                raise CorruptFileError("track %d has quantization byte 0x%02X, which names no known type" % (t, q))
            tch, p = read_vector(d, p, pm, pq + 1, 0.0)
            p = _align(p, 4)
            rch, p = read_rotation(d, p, rm, rq)
            p = _align(p, 4)
            sch, p = read_vector(d, p, sm, sq + 1, 1.0)
            p = _align(p, 4)
            out.tracks.append((tch, rch, sch))
            out.masks.append((q, pm, rm, sm))
        out.transform_end = p
        out.float_end = None
        if nf:
            fp = base + an.float_block_offsets[blk]
            for k in range(nf):
                fm = d[base + 4 * nt + k]
                fq = (fm >> 1) & 3
                if fq > 1:
                    raise CorruptFileError("float track %d has an unknown quantization type" % k)
                fch, fp = read_vector(d, fp, fm & 0xF9, fq + 1, 0.0)
                fp = _align(fp, 4)
                out.floats.append(fch)
                out.float_masks.append(fm)
            out.float_end = fp
        if max(p, out.float_end or 0) > len(d):
            raise CorruptFileError("spline block %d runs past the data" % blk)
        return out
    except (IndexError, struct.error, ValueError) as exc:
        raise CorruptFileError("spline block %d is damaged (%s)" % (blk, exc)) from None


def check_header(an):
    """Raise CorruptFileError when the header fields cannot describe the data."""
    nfr, mf = an.num_frames, an.max_frames_per_block
    if nfr < 1 or mf < 2 or mf > 256:
        raise CorruptFileError("spline animation has %d frames and %d frames per block" % (nfr, mf))
    check_counts(nfr, an.num_transform_tracks, an.num_float_tracks, "spline animation")
    want = max(1, math.ceil((nfr - 1) / (mf - 1)))
    if an.num_blocks != want or len(an.block_offsets) != want:
        raise CorruptFileError("spline animation has %d blocks (%d offsets) for %d frames, expected %d"
                               % (an.num_blocks, len(an.block_offsets), nfr, want))
    if an.num_float_tracks and len(an.float_block_offsets) != want:
        raise CorruptFileError("spline animation lacks float block offsets")
    if an.mask_and_quantization_size != _align(4 * an.num_transform_tracks + an.num_float_tracks, 4):
        raise CorruptFileError("maskAndQuantizationSize %d does not fit %d transform and %d float tracks"
                               % (an.mask_and_quantization_size, an.num_transform_tracks, an.num_float_tracks))
    # Every block must be its own bytes: offsets rise and each block at least holds its masks.
    # Otherwise a small file could alias one block thousands of times and claim millions of frames.
    prev = -1
    for b, off in enumerate(an.block_offsets):
        if off <= prev or off % 16 or off + an.mask_and_quantization_size > len(an.data):
            raise CorruptFileError("spline block offset %d (block %d) is out of order, unaligned or past the %d data bytes"
                                   % (off, b, len(an.data)))
        prev = off
    if an.block_offsets[0] != 0:
        raise CorruptFileError("the first spline block does not start at offset 0")


def parse_blocks(an):
    check_header(an)
    return [parse_block(an, b) for b in range(an.num_blocks)]


def block_of_frame(an, f):
    nf, mf = an.num_frames, an.max_frames_per_block
    fi = min(f, nf - 2) if nf >= 2 else 0
    fi = max(fi, 0)
    blk = min(fi // (mf - 1), an.num_blocks - 1)
    return blk, f - blk * (mf - 1)


def _transform(tch, rch, sch, u):
    q = rch.at(u)
    n = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
    if n > 0:
        q = [c / n for c in q]
    return (tuple(tch.at(u)), tuple(q), tuple(sch.at(u)))


def _row(block, u, fixed=None):
    if fixed is None:
        return [_transform(tch, rch, sch, u) for tch, rch, sch in block.tracks]
    return [x if x is not None else _transform(tch, rch, sch, u) for x, (tch, rch, sch) in zip(fixed, block.tracks)]


def decode(an, blocks=None):
    """All frames. Returns (frames, float_frames): frames[f][track] = (T, R, S) with R normalised.

    A track whose three channels are constant in a block gets one transform tuple for the
    whole block, shared by its rows (tuples are immutable), so constant tracks cost a pointer
    per frame and not four new tuples. The values are the same as sampling each frame."""
    blocks = blocks or parse_blocks(an)
    fixed = [[_transform(tch, rch, sch, 0.0) if tch.ctrl is None and rch.ctrl is None and sch.ctrl is None else None
              for tch, rch, sch in b.tracks] for b in blocks]
    frames, ffr = [], []
    for f in range(an.num_frames):
        blk, u = block_of_frame(an, f)
        frames.append(_row(blocks[blk], u, fixed[blk]))
        ffr.append([c.at(u)[0] for c in blocks[blk].floats])
    return frames, ffr


def sample(an, frame_position, blocks=None):
    """One pose at a fractional frame position in [0, num_frames - 1]."""
    blocks = blocks or parse_blocks(an)
    pos = min(max(frame_position, 0.0), float(an.num_frames - 1))
    f = min(int(pos), max(an.num_frames - 2, 0))
    blk, u0 = block_of_frame(an, f)
    u = u0 + (pos - f)
    return _row(blocks[blk], u), [c.at(u)[0] for c in blocks[blk].floats]


def describe(an, blocks=None):
    """Per block, per track: quantization types, masks, degree and control point count per channel."""
    out = []
    for b in blocks or parse_blocks(an):
        tracks = []
        for (tch, rch, sch), (q, pm, rm, sm) in zip(b.tracks, b.masks):
            tracks.append({"quantization": q, "translation_mask": pm, "rotation_mask": rm, "scale_mask": sm,
                           "translation_type": SCALAR_NAMES[q & 3], "rotation_type": ROTATION_NAMES[(q >> 2) & 0xF],
                           "scale_type": SCALAR_NAMES[q >> 6],
                           "channels": [None if c.ctrl is None else {"degree": c.deg, "points": c.n + 1, "knots": list(c.knots)}
                                        for c in (tch, rch, sch)]})
        out.append({"tracks": tracks, "float_masks": list(b.float_masks)})
    return out


# --------------------------------------------------------------------------- encoder options

_F32_MAX = 3.4028234663852886e38


@dataclass
class TrackCompressionParams:
    """hkaSplineCompressedAnimation::TrackCompressionParams with Havok's defaults.

    A tolerance is a distance: scene units for translation, plain numbers for scale and float
    tracks, and the 4D distance between unit quaternions for rotation (Havok's meaning).
    ``rotation_tolerance_degrees`` gives the same rotation tolerance as an angle."""
    rotation_tolerance: float = 0.001
    translation_tolerance: float = 0.001
    scale_tolerance: float = 0.001
    float_tolerance: float = 0.001
    rotation_degree: int = 3
    translation_degree: int = 3
    scale_degree: int = 3
    float_degree: int = 3
    rotation_quantization: int = THREECOMP40
    translation_quantization: int = BITS16
    scale_quantization: int = BITS16
    float_quantization: int = BITS16

    @property
    def rotation_tolerance_degrees(self):
        return degrees_from_4d(self.rotation_tolerance)

    def validate(self):
        for name in ("rotation_tolerance", "translation_tolerance", "scale_tolerance", "float_tolerance"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0.0:
                raise EncodeError("%s must be a finite number of zero or more, got %r" % (name, v))
        for name in ("rotation_degree", "translation_degree", "scale_degree", "float_degree"):
            if getattr(self, name) not in (1, 2, 3):
                raise EncodeError("%s must be 1, 2 or 3" % name)
        if self.rotation_quantization not in range(6):
            raise EncodeError("rotation_quantization must be 0 to 5")
        for name in ("translation_quantization", "scale_quantization", "float_quantization"):
            if getattr(self, name) not in (BITS8, BITS16):
                raise EncodeError("%s must be BITS8 or BITS16" % name)


@dataclass
class SplineOptions:
    """Spline Compression options.

    palette / track_palette / float_palette: per-track settings, as the filter's bone sets.
    fit: "havok" runs the tolerance-driven knot removal fit. "linear" is the safe mode:
         degree 1 with one control point per frame.
    solver: "cg" is Havok's conjugate gradient (50 iterations). "direct" solves the least
         squares system exactly, which accepts more fits.
    bound: "exact" charges each knot removal its true error and accepts a least squares fit
         only inside the tolerance. "havok" reproduces Havok: its accounting can exceed the
         tolerance (see nurbs.remove_knots_bound) and it accepts fits up to 1.1 times it.
    rounding: "nearest" quantizes to the nearest step. "truncate" is what Havok does.
    verify: enforce the tolerance. Each channel is decoded after it is written and its true
         error measured. A channel over tolerance is redone at half and at a quarter of the
         tolerance (both the static test and the fit), then with one knot per frame. With
         verify off the channel is written once, as Havok does, and only measured.
    half_frames: also check the curve halfway between frames, where a cubic can overshoot.
    continuity: negate quaternions so each track keeps one sign (Create Animations does this).
    tail_guard: append 16 zero bytes when fewer than 3 bytes follow the last THREECOMP40
         quaternion, as the Havok 2018 source does. HCT 2014 output and every vanilla file end at
         the 16-aligned end of the last block, so this is off by default.

    ``SplineOptions.havok()`` gives the Havok-faithful set: bound "havok", rounding
    "truncate", verify off.
    """
    palette: list = field(default_factory=lambda: [TrackCompressionParams()])
    track_palette: list = None
    float_palette: list = None
    max_frames_per_block: int = 256
    enable_sample_single_tracks: bool = False
    fit: str = "havok"
    solver: str = "cg"
    bound: str = "exact"
    rounding: str = "nearest"
    verify: bool = True
    continuity: bool = True
    half_frames: bool = True
    tail_guard: bool = False

    def with_params(self, **kw):
        return replace(self, palette=[replace(self.palette[0], **kw)] + list(self.palette[1:]))

    @classmethod
    def havok(cls, **kw):
        """Options that reproduce Havok's compressor: no enforcement, its error accounting,
        its truncating quantizers. The report still measures the true error."""
        base = dict(bound="havok", rounding="truncate", verify=False)
        base.update(kw)
        return cls(**base)


@dataclass
class ChannelWarning:
    """One channel that ended over its tolerance.

    cause is "quantization" when the encoder measured that quantization alone puts the channel
    over its tolerance: the decoded control points of the written fit are already over it, and
    so are the samples themselves after packing (which is what a knot-per-frame fit gives at
    whole frames). Anything else is "tolerance": the fit is the cause. For a "tolerance"
    warning, knot_per_frame says whether a knot-per-frame fit was tried; it is False only with
    verify off. A "quantization" warning ignores it."""
    channel: str            # "translation", "rotation", "scale" or "float"
    track: int              # transform track index, or float track index for "float"
    cause: str
    error: float            # worst true error: units, or degrees for rotation
    tolerance: float        # in the same unit
    quantization: str
    blocks: int = 1
    detail: str = ""
    knot_per_frame: bool = True

    @property
    def unit(self):
        return "deg" if self.channel == "rotation" else "units"

    @property
    def message(self):
        head = "%s track %d %s" % ("float" if self.channel == "float" else "track", self.track,
                                   "" if self.channel == "float" else self.channel)
        if self.cause == "quantization":
            return "%s: %s cannot meet the tolerance of %.3g %s; worst error %.3g %s%s" % (
                head.strip(), self.quantization, self.tolerance, self.unit, self.error, self.unit, self.detail)
        if not self.knot_per_frame:
            return ("%s: worst error %.3g %s is over the tolerance of %.3g %s; the fit causes it, not %s, and "
                    "enforcement is off, so no tighter fit was tried%s" % (
                        head.strip(), self.error, self.unit, self.tolerance, self.unit, self.quantization, self.detail))
        return "%s: worst error %.3g %s is over the tolerance of %.3g %s even with a knot per frame%s" % (
            head.strip(), self.error, self.unit, self.tolerance, self.unit, self.detail)


@dataclass
class EncodeReport:
    """What the encoder measured by decoding its own output.

    Errors are what playback sees. Rotation: the angle in degrees between the normalised
    decoded sample and the normalised input. Translation, scale: the full 3D distance, with
    static and omitted axes included. They are taken at whole frames.

    A channel is a violation when its error is over ``tolerance + slack``, whatever the cause.
    Slack is 2e-5 degrees for rotations and ``2.5e-7 * largest input value + 1e-9`` for vectors
    (four float32 steps), nothing else. The half-frame check counts too: there the reference is
    the midpoint of the two neighbouring inputs and the limit is widened by the local curvature
    of the input (see README).
    """
    channels: int = 0                 # channels written (3 per transform track per block, plus floats)
    spline_channels: int = 0
    refits: int = 0                   # channels redone at a tighter tolerance to get inside it
    fallbacks: int = 0                # channels that ended with one knot per frame
    degree_fallbacks: int = 0         # channels Havok's rule sent back to degree 1
    violations: int = 0               # channels whose true error is over tolerance, any cause
    quantization_limited: int = 0     # violations that the quantization type explains
    max_translation_error: float = 0.0
    max_rotation_error: float = 0.0   # degrees
    max_scale_error: float = 0.0
    max_float_error: float = 0.0
    worst_ratio: float = 0.0          # largest error / tolerance over all channels (1.0 = at tolerance)
    worst_excess: float = 0.0         # largest (error - limit) / tolerance; 0 when nothing is over
    worst_quantization_rotation_excess: float = 0.0   # degrees over tolerance, quantization limited channels
    worst_quantization_vector_excess: float = 0.0     # units over tolerance, quantization limited channels
    warnings: list = field(default_factory=list)      # ChannelWarning, one per track and channel kind

    @property
    def tolerance_violations(self):
        """Violations that quantization does not explain. Zero unless the input itself defeats
        the format (for example rotations that flip sign with continuity off)."""
        return self.violations - self.quantization_limited

    def messages(self):
        return [w.message for w in self.warnings]

    def summary(self):
        """A few lines for a UI: warnings grouped by channel kind, cause and quantization."""
        groups = {}
        for w in self.warnings:
            kpf = True if w.cause == "quantization" else bool(w.knot_per_frame)
            g = groups.setdefault((w.channel, w.cause, w.quantization, kpf), [0, 0.0, w.tolerance, w.unit])
            g[0] += 1
            g[1] = max(g[1], w.error)
        out = []
        for (channel, cause, quant, kpf), (n, worst, tol, unit) in sorted(groups.items()):
            if cause == "quantization":
                out.append("%d %s track(s): %s cannot meet the tolerance of %.3g %s (worst error %.3g %s). "
                           "Use a finer quantization type or accept the error."
                           % (n, channel, quant, tol, unit, worst, unit))
            elif kpf:
                out.append("%d %s track(s) are over the tolerance of %.3g %s even with a knot per frame "
                           "(worst error %.3g %s)." % (n, channel, tol, unit, worst, unit))
            else:
                out.append("%d %s track(s) are over the tolerance of %.3g %s (worst error %.3g %s). The fit causes it, "
                           "not %s; enforcement is off, so no tighter fit was tried."
                           % (n, channel, tol, unit, worst, unit, quant))
        return out


# --------------------------------------------------------------------------- error measures

_ROT_STEP = {THREECOMP40: _SQRT_HALF / 2047.0, THREECOMP48: _SQRT_HALF / 16383.0, THREECOMP24: _SQRT_HALF / 63.0}


def degrees_from_4d(d):
    """Angle between two rotations whose unit quaternions are the 4D distance d apart."""
    return math.degrees(4.0 * math.asin(min(1.0, max(0.0, d) / 2.0)))


def rotation_quantization_allowance(qtype, nearest=True):
    """Upper bound on the 4D distance between a unit quaternion and its packed form.

    Smallest-three types: each stored component is off by at most half a step (a whole step
    when truncating) and the rebuilt component by at most three times that, so the bound is
    sqrt(12) times it. STRAIGHT16: four nibbles of step 1/7, then a renormalise. POLAR32:
    4e-3, about twice the worst seen over 20,000 random rotations."""
    k = 0.5 if nearest else 1.0
    if qtype in _ROT_STEP:
        return _ROT_STEP[qtype] * k * math.sqrt(12.0)
    if qtype == STRAIGHT16:
        return (1.0 / 7.0) * k * 2.0 * 1.25
    if qtype == POLAR32:
        return 4e-3
    return 2e-7


def rotation_angle(a, b):
    """Angle in degrees between two rotations given as quaternions of any length and sign."""
    dm = dp = 0.0
    na = math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2] + a[3] * a[3])
    nb = math.sqrt(b[0] * b[0] + b[1] * b[1] + b[2] * b[2] + b[3] * b[3])
    if na == 0.0 or nb == 0.0:
        return 360.0
    for i in range(4):
        x, y = a[i] / na, b[i] / nb
        dm += (x - y) * (x - y)
        dp += (x + y) * (x + y)
    if dm > dp:
        dm, dp = dp, dm
    return math.degrees(4.0 * math.atan2(math.sqrt(dm), math.sqrt(dp)))


def _mid_rotation(a, b):
    """Midpoint of two unit quaternions the short way round. Not normalised."""
    s = -1.0 if a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3] < 0.0 else 1.0
    return (a[0] + s * b[0], a[1] + s * b[1], a[2] + s * b[2], a[3] + s * b[3])


# --------------------------------------------------------------------------- encoder

def _static_mask(mean, lo, hi, tol, ident):
    mask = 0
    for i in range(len(mean)):
        if abs(mean[i] - lo[i]) <= tol and abs(mean[i] - hi[i]) <= tol:
            if abs(mean[i] - ident[i]) > tol:
                mask |= 1 << i
        else:
            mask |= 1 << (i + 4)
    return mask


def _stats(points):
    dim = len(points[0])
    n = len(points)
    mean = [sum(p[i] for p in points) / n for i in range(dim)]
    lo = [min(p[i] for p in points) for i in range(dim)]
    hi = [max(p[i] for p in points) for i in range(dim)]
    return mean, lo, hi


def _fit(points, degree, tol, options):
    """Returns (degree, knots, points, used_degree_fallback)."""
    havok = options.bound == "havok"
    accept = 1.1 if havok else 1.0
    deg, U, P = nurbs.approximate_curve(points, degree, tol, options.solver, havok, accept)
    if len(P) > len(points):
        # Havok's rule: a fit with more control points than frames is redone at degree 1.
        deg, U, P = nurbs.approximate_curve(points, 1, tol, options.solver, havok, accept)
        return deg, U, P, True
    return deg, U, P, False


def _reciprocal32(d):
    """1 / d as HCT 2014 computes it: a reciprocal estimate refined by one Newton step, in
    float32. The estimate comes from the rcpps instruction, whose low bits differ between CPU
    makes, so HCT's own result is not reproducible bit for bit. This starts from the correctly
    rounded reciprocal instead."""
    if d <= 0.0:
        return 0.0
    r = _f32(1.0 / d)
    return _f32(r * _f32(2.0 - _f32(d * r)))


def _knot_header(deg, U, npoints):
    return struct.pack("<HB", npoints - 1, deg) + bytes(int(u + 0.5) for u in U)


class _Measure:
    """True error of one written channel. All values are in the channel's unit."""
    __slots__ = ("err", "eff", "qerr", "qallow", "limit", "tol", "spline", "linear", "degree_fallback", "detail")


class _BlockWriter:
    def __init__(self, options, report):
        self.data = bytearray()
        self.o = options
        self.report = report
        self.nearest = options.rounding == "nearest"
        self.worst = {}        # (channel, track) -> ChannelWarning

    def pad(self, a):
        self.data += b"\0" * (_align(len(self.data), a) - len(self.data))

    def _candidates(self, tol):
        """(tolerance, knot per frame) attempts in order."""
        linear = self.o.fit == "linear"
        if not self.o.verify:
            return [(tol, linear)]
        if linear:
            return [(tol, True), (tol * 0.5, True), (tol * 0.25, True)]
        return [(tol, False), (tol * 0.5, False), (tol * 0.25, False), (tol * 0.25, True)]

    def _probe(self, put, read):
        """Run put() on an empty scratch buffer and return read(buffer). self.data is untouched."""
        saved = self.data
        self.data = bytearray()
        try:
            put()
            return read(self.data)
        finally:
            self.data = saved

    def _drive(self, start, tol, attempt, channel, track, quant_name, state):
        """Run the attempts until one is inside the tolerance, and book the outcome.

        The cause of a miss is measured, not guessed from its size. Quantization is the cause
        only when (1) the written control points, decoded, are already over the tolerance
        (m.qerr), (2) the samples themselves, packed with the same type, are over it too
        (state["kpf"], the whole-frame error of a knot-per-frame fit), and (3) the excess is
        within the type's worst case (m.qallow). Without (2) a knot-per-frame fit could meet
        the tolerance, so the format is not the limit."""
        def quantized(m, mask):
            return m.qerr > m.limit and m.eff <= m.limit + m.qallow and state["kpf"](mask) > m.limit

        cands = self._candidates(tol)
        tries = []
        stopped = False
        for tk, linear in cands:
            del self.data[start:]
            m = attempt(tk, linear)
            tries.append((m, bytes(self.data[start:]), state["mask"]))
            if m.eff <= m.limit:
                break
            # Quantization alone is over tolerance: a tighter fit cannot help.
            if quantized(m, state["mask"]):
                stopped = True
                break
        m = tries[-1][0]
        pick = len(tries) - 1
        if m.eff > m.limit and len(tries) > 1:
            # Nothing got inside the tolerance. Keep the loosest attempt that is as good as the best.
            best = min(t[0].eff for t in tries)
            pick = next(i for i, t in enumerate(tries) if t[0].eff <= best * 1.05 + 1e-12)
            m, blob, state["mask"] = tries[pick]
            del self.data[start:]
            self.data += blob
        tried = pick + 1
        r = self.report
        r.channels += 1
        if m.spline:
            r.spline_channels += 1
            if m.degree_fallback:
                r.degree_fallbacks += 1
            if m.linear and self.o.fit != "linear":
                r.fallbacks += 1
            elif tried > 1:
                r.refits += 1
        elif tried > 1:
            r.refits += 1
        base = m.tol if m.tol > 0.0 else 1.0
        ratio = m.eff / base if m.tol > 0.0 else (0.0 if m.eff <= m.limit else float("inf"))
        r.worst_ratio = max(r.worst_ratio, ratio)
        if m.eff > m.limit:
            r.violations += 1
            r.worst_excess = max(r.worst_excess, (m.eff - m.limit) / base)
            # stopped: an attempt was measured as quantization limited, so every tighter fit,
            # the knot-per-frame one included, would be over tolerance as well.
            limited = stopped or quantized(m, state["mask"])
            kpf_tried = any(t[0].linear for t in tries)
            if limited:
                r.quantization_limited += 1
                if channel == "rotation":
                    r.worst_quantization_rotation_excess = max(r.worst_quantization_rotation_excess, m.eff - m.tol)
                else:
                    r.worst_quantization_vector_excess = max(r.worst_quantization_vector_excess, m.eff - m.tol)
            key = (channel, track)
            old = self.worst.get(key)
            cause = "quantization" if limited else "tolerance"
            if old is None:
                self.worst[key] = ChannelWarning(channel, track, cause, m.eff, m.tol, quant_name, 1, m.detail, kpf_tried)
            else:
                old.blocks += 1
                if cause == "tolerance":
                    if old.cause != "tolerance":
                        old.cause, old.knot_per_frame = cause, kpf_tried
                    else:
                        old.knot_per_frame = old.knot_per_frame and kpf_tried
                if m.eff > old.error:
                    old.error, old.detail = m.eff, m.detail
        return m

    # ---- vectors
    def _put_vector(self, mask, mean, curve, width, lanes):
        d = self.data
        if mask & 0xF0:
            deg, U, P = curve
            d += _knot_header(deg, U, len(P))
        self.pad(4)
        rng = {}
        exact = {}
        for ax in range(lanes):
            if mask & (0x10 << ax):
                exact[ax] = (min(p[ax] for p in P), max(p[ax] for p in P))
                lo = _f32(exact[ax][0])
                hi = _f32(exact[ax][1])
                rng[ax] = (lo, hi)
                d += struct.pack("<2f", lo, hi)
            elif mask & (1 << ax):
                d += struct.pack("<f", mean[ax])
        if mask & 0xF0:
            top = 65535 if width == 2 else 255
            code = "<H" if width == 2 else "<B"
            recip = {ax: _reciprocal32(hi - lo) for ax, (lo, hi) in rng.items()}
            for p in P:
                for ax, (lo, hi) in rng.items():
                    span = hi - lo
                    if span <= 0.0:
                        q = 0
                    elif self.nearest:
                        # Scale by the unrounded range so the lowest control point always gets code 0
                        # and the highest the top code, as in HCT's output (the stored float32 bounds
                        # can sit half a float step away, which is a whole code on a tiny range).
                        elo, ehi = exact[ax]
                        q = int(math.floor((p[ax] - elo) / (ehi - elo) * top + 0.5)) if ehi > elo else 0
                    else:
                        q = int(_f32(_f32(_f32(_f32(p[ax]) - lo) * recip[ax]) * top))
                    d += struct.pack(code, max(0, min(top, q)))
        return rng

    def vector(self, points, tol, degree, qtype, ident, lanes, channel, track, force_static=False):
        """Write a translation, scale or float channel. Returns (mask byte, true error)."""
        mean, lo, hi = _stats(points)
        width = qtype + 1
        start = len(self.data)
        n = len(points)
        mag = max(max(abs(v) for v in lo), max(abs(v) for v in hi))
        limit = tol + 2.5e-7 * mag + 1e-9
        top = 65535.0 if width == 2 else 255.0
        k = 0.5 if self.nearest else 1.0
        curv = []
        kpf = {}

        def knot_per_frame_error(mask):
            # Whole-frame error of a knot-per-frame fit with this mask: every sample is a control
            # point, so this is the quantization error of the samples themselves, measured by
            # packing and decoding them. Only spline axes count; static axes are not quantized.
            if not mask & 0xF0:
                return 0.0
            if mask not in kpf:
                curve = nurbs.linear_curve(points)
                ch = self._probe(lambda: self._put_vector(mask, mean, curve, width, lanes),
                                 lambda d: read_vector(d, 0, mask, width, ident[0])[0])
                dyn = [ax for ax in range(lanes) if mask & (0x10 << ax)]
                kpf[mask] = math.sqrt(max(sum((p[ax] - c[ax]) * (p[ax] - c[ax]) for ax in dyn)
                                          for p, c in zip(points, ch.ctrl)))
            return kpf[mask]

        state = {"kpf": knot_per_frame_error}

        def attempt(tk, linear):
            mask = _static_mask(mean, lo, hi, tk, ident)
            if force_static and mask == 0:
                mask = 1
            curve, dfb = None, False
            if mask & 0xF0:
                if linear:
                    curve = nurbs.linear_curve(points)
                else:
                    deg, U, P, dfb = _fit(points, degree, tk, self.o)
                    curve = (deg, U, P)
            rng = self._put_vector(mask, mean, curve, width, lanes)
            state["mask"] = mask
            m = _Measure()
            m.tol, m.limit, m.spline, m.linear, m.degree_fallback, m.detail = tol, limit, bool(mask & 0xF0), linear, dfb, ""
            ch, _ = read_vector(self.data, start, mask, width, ident[0])
            err = 0.0
            if ch.ctrl is None:
                c = ch.const
                for p in points:
                    e = 0.0
                    for ax in range(lanes):
                        e += (p[ax] - c[ax]) * (p[ax] - c[ax])
                    if e > err:
                        err = e
                m.err = m.eff = math.sqrt(err)
                # A constant is stored as a float32; limit already holds the float32 slack.
                m.qerr = m.qallow = 0.0
                return m
            deg, U, P = curve
            for f in range(n):
                v = ch.at(float(f))
                p = points[f]
                e = 0.0
                for ax in range(lanes):
                    e += (p[ax] - v[ax]) * (p[ax] - v[ax])
                if e > err:
                    err = e
            m.err = eff = math.sqrt(err)
            if self.o.half_frames and deg > 1 and n > 1:
                if not curv:
                    curv.extend(_vector_curvature(points, lanes))
                for f in range(n - 1):
                    v = ch.at(f + 0.5)
                    a, b = points[f], points[f + 1]
                    e = 0.0
                    for ax in range(lanes):
                        d_ = 0.5 * (a[ax] + b[ax]) - v[ax]
                        e += d_ * d_
                    e = math.sqrt(e) - curv[f]
                    if e > eff:
                        eff = e
            m.eff = eff
            dyn = list(rng)
            q = 0.0
            for p, c in zip(P, ch.ctrl):
                e = 0.0
                for ax in dyn:
                    e += (p[ax] - c[ax]) * (p[ax] - c[ax])
                if e > q:
                    q = e
            m.qerr = math.sqrt(q)
            steps = [(rng[ax][1] - rng[ax][0]) / top * k for ax in dyn]
            # The worst a code can be off. The float32 slack is in limit already, not repeated here.
            m.qallow = math.sqrt(sum(s * s for s in steps))
            if steps:
                m.detail = " (step %.3g over a range of %.4g)" % (max(steps) / k, max(rng[ax][1] - rng[ax][0] for ax in dyn))
            return m

        m = self._drive(start, tol, attempt, channel, track, SCALAR_NAMES[qtype], state)
        self.pad(4)
        return state["mask"], m.err

    # ---- rotations
    def _put_rotation(self, mask, mean, curve, qtype):
        d = self.data
        if mask & 0xF0:
            deg, U, P = curve
            d += _knot_header(deg, U, len(P))
            self.pad(ROT_ALIGN[qtype])
            for p in P:
                d += pack_rotation(qtype, _unit(p), self.nearest)
        elif mask & 0x0F:
            self.pad(ROT_ALIGN[qtype])
            d += pack_rotation(qtype, _unit(mean), self.nearest)

    def rotation(self, quats, tol, degree, qtype, track):
        """Write a rotation channel. Returns (mask byte, true error in degrees, end offset)."""
        mean, lo, hi = _stats(quats)
        nrm = math.sqrt(sum(c * c for c in mean))
        if nrm > 0.0:
            mean = [c / nrm for c in mean]
        start = len(self.data)
        n = len(quats)
        tol_deg = degrees_from_4d(tol)
        limit = tol_deg + 2e-5
        # The worst the packer can be off. The 2e-5 degree slack is in limit already.
        qallow = degrees_from_4d(rotation_quantization_allowance(qtype, self.nearest))
        ident = (0.0, 0.0, 0.0, 1.0)
        curv = []
        kpf = []

        def knot_per_frame_error(mask):
            # Whole-frame error of a knot-per-frame fit: the samples packed and decoded. The
            # rotation mask does not change how a quaternion is packed, so one value serves all.
            if not kpf:
                curve = nurbs.linear_curve(quats)
                ch = self._probe(lambda: self._put_rotation(0xF0, mean, curve, qtype),
                                 lambda d: read_rotation(d, 0, 0xF0, qtype)[0])
                kpf.append(max(rotation_angle(q, c) for q, c in zip(quats, ch.ctrl)))
            return kpf[0]

        state = {"kpf": knot_per_frame_error}

        def attempt(tk, linear):
            mask = _static_mask(mean, lo, hi, tk, ident)
            curve, dfb = None, False
            if mask & 0xF0:
                if linear:
                    curve = nurbs.linear_curve(quats)
                else:
                    deg, U, P, dfb = _fit(quats, degree, tk, self.o)
                    curve = (deg, U, P)
            self._put_rotation(mask, mean, curve, qtype)
            state["mask"] = mask
            m = _Measure()
            m.tol, m.limit, m.qallow, m.detail = tol_deg, limit, qallow, ""
            m.spline, m.linear, m.degree_fallback = bool(mask & 0xF0), linear, dfb
            ch, _ = read_rotation(self.data, start, mask, qtype)
            err = 0.0
            if ch.ctrl is None:
                c = ch.const
                for q in quats:
                    e = rotation_angle(q, c)
                    if e > err:
                        err = e
                m.err = m.eff = err
                m.qerr = rotation_angle(mean, c) if mask & 0x0F else 0.0
                return m
            deg, U, P = curve
            dec = [ch.at(float(f)) for f in range(n)]
            for f in range(n):
                e = rotation_angle(quats[f], dec[f])
                if e > err:
                    err = e
            m.err = eff = err
            if self.o.half_frames and n > 1:
                for f in range(n - 1):
                    if not curv and (deg > 1 or f == 0):
                        if deg > 1:
                            curv.extend(_rotation_curvature(quats))
                        else:
                            curv.extend([0.0] * (n - 1))
                    if deg > 1:
                        v = ch.at(f + 0.5)
                    else:
                        # Degree 1 with knots on whole frames: the sampler's value is the average
                        # of the two decoded neighbours. It can only go wrong when they lie on
                        # opposite sides of the sphere (a sign flip or a turn of over 180 degrees).
                        a, b = dec[f], dec[f + 1]
                        if a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3] > 0.0:
                            continue
                        v = (a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3])
                    e = rotation_angle(_mid_rotation(quats[f], quats[f + 1]), v) - curv[f]
                    if e > eff:
                        eff = e
            m.eff = eff
            q = 0.0
            for p, c in zip(P, ch.ctrl):
                e = rotation_angle(p, c)
                if e > q:
                    q = e
            m.qerr = q
            return m

        m = self._drive(start, tol, attempt, "rotation", track, ROTATION_NAMES[qtype], state)
        end = len(self.data)
        self.pad(4)
        return state["mask"], m.err, end


def _vector_curvature(points, lanes):
    """Per interval f..f+1: a quarter of the larger second difference at its two ends. A smooth
    curve through the samples leaves the chord midpoint by about an eighth of it."""
    n = len(points)
    d2 = [0.0] * n
    for k in range(1, n - 1):
        a, b, c = points[k - 1], points[k], points[k + 1]
        d2[k] = math.sqrt(sum((a[ax] - 2.0 * b[ax] + c[ax]) ** 2 for ax in range(lanes)))
    if n >= 3:
        d2[0], d2[n - 1] = d2[1], d2[n - 2]
    return [0.25 * max(d2[f], d2[f + 1]) for f in range(n - 1)]


def _rotation_curvature(quats):
    """Per interval f..f+1 in degrees: half the larger bend at its two ends, where the bend at k
    is the angle between sample k and the midpoint of its neighbours."""
    n = len(quats)
    bend = [0.0] * n
    for k in range(1, n - 1):
        bend[k] = rotation_angle(quats[k], _mid_rotation(quats[k - 1], quats[k + 1]))
    if n >= 3:
        bend[0], bend[n - 1] = bend[1], bend[n - 2]
    return [0.5 * max(bend[f], bend[f + 1]) for f in range(n - 1)]


def _unit(q):
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q) if n > 0.0 else (0.0, 0.0, 0.0, 1.0)


def make_continuous(frames):
    """Negate a quaternion when its dot product with the same track's previous frame is negative."""
    out = []
    prev = None
    for row in frames:
        new = []
        for t, (T, R, S) in enumerate(row):
            if prev is not None:
                p = prev[t][1]
                if R[0] * p[0] + R[1] * p[1] + R[2] * p[2] + R[3] * p[3] < 0.0:
                    R = (-R[0], -R[1], -R[2], -R[3])
            new.append((T, R, S))
        out.append(new)
        prev = new
    return out


def _number(x, what):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise EncodeError("%s is not a number: %r" % (what, x))
    if x != x:
        raise EncodeError("%s is NaN" % what)
    if x > _F32_MAX or x < -_F32_MAX:
        raise EncodeError("%s is %r, which does not fit a float32" % (what, x))
    return float(x)


def prepare_frames(frames):
    """Validate transforms and return a copy with unit quaternions. A zero quaternion becomes
    the identity. Raises EncodeError for NaN, infinite or out-of-range values and for rows of
    different lengths."""
    nt = len(frames[0])
    out = []
    for f, row in enumerate(frames):
        if len(row) != nt:
            raise EncodeError("frame %d has %d tracks, frame 0 has %d" % (f, len(row), nt))
        new = []
        for t, tr in enumerate(row):
            try:
                T, R, S = tr
                if len(T) != 3 or len(R) != 4 or len(S) != 3:
                    raise ValueError
            except (TypeError, ValueError):
                raise EncodeError("frame %d track %d is not a (T xyz, R xyzw, S xyz) transform" % (f, t)) from None
            where = "frame %d track %d" % (f, t)
            T = (_number(T[0], where + " translation"), _number(T[1], where + " translation"), _number(T[2], where + " translation"))
            S = (_number(S[0], where + " scale"), _number(S[1], where + " scale"), _number(S[2], where + " scale"))
            x, y, z, w = (_number(c, where + " rotation") for c in R)
            m = max(abs(x), abs(y), abs(z), abs(w))
            if m == 0.0:
                R = (0.0, 0.0, 0.0, 1.0)
            else:
                # Scale first so huge components cannot overflow the squares.
                x, y, z, w = x / m, y / m, z / m, w / m
                n = math.sqrt(x * x + y * y + z * z + w * w)
                R = (x / n, y / n, z / n, w / n)
            new.append((T, R, S))
        out.append(new)
    return out


def prepare_floats(float_frames, nfr):
    """Validate float tracks. Returns (rows, track count). None and rows without values mean no
    float tracks. Raises EncodeError for a wrong row count, ragged rows or bad values."""
    if float_frames is None:
        return None, 0
    rows = [list(r) for r in float_frames]
    if not rows or all(len(r) == 0 for r in rows):
        return None, 0
    if len(rows) != nfr:
        raise EncodeError("float_frames has %d rows for %d frames" % (len(rows), nfr))
    nfl = len(rows[0])
    for f, r in enumerate(rows):
        if len(r) != nfl:
            raise EncodeError("float_frames row %d has %d values, row 0 has %d" % (f, len(r), nfl))
        rows[f] = [_number(v, "float track %d at frame %d" % (k, f)) for k, v in enumerate(r)]
    return rows, nfl


def encode(frames, duration, float_frames=None, options=None):
    """Compress frames into a SplineAnimation. Returns (animation object, EncodeReport).

    frames[f][track] = (T xyz, R xyzw, S xyz). duration is (frames - 1) / fps. Quaternions are
    normalised first (a zero quaternion becomes the identity). The annotation tracks and
    extracted motion of the returned object are left empty for the caller.

    With the default options every channel ends inside its tolerance where the quantization
    type can resolve it. Check ``report.violations``, ``report.quantization_limited`` and
    ``report.warnings`` for the channels where it cannot."""
    o = options or SplineOptions()
    try:
        nfr = len(frames)
    except TypeError:
        raise EncodeError("frames must be a list of rows") from None
    if nfr < 2:
        raise EncodeError("a spline clip needs at least two frames, got %d" % nfr)
    nt = len(frames[0])
    if nt == 0 and not float_frames:
        raise EncodeError("the clip has no tracks")
    B = o.max_frames_per_block
    if isinstance(B, bool) or not isinstance(B, int) or not 2 <= B <= 256:
        raise EncodeError("max_frames_per_block must be a whole number from 2 to 256")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0.0:
        raise EncodeError("duration must be a finite positive number of seconds, got %r" % (duration,))
    if duration > _F32_MAX or duration / (nfr - 1) < 1e-30:
        raise EncodeError("duration %r does not give a usable frame time" % (duration,))
    if o.fit not in ("havok", "linear"):
        raise EncodeError("fit must be 'havok' or 'linear'")
    if o.rounding not in ("nearest", "truncate"):
        raise EncodeError("rounding must be 'nearest' or 'truncate'")
    if o.bound not in ("exact", "havok"):
        raise EncodeError("bound must be 'exact' or 'havok'")
    if o.solver not in ("cg", "direct"):
        raise EncodeError("solver must be 'cg' or 'direct'")
    if not o.palette:
        raise EncodeError("the palette needs at least one TrackCompressionParams")
    for p in o.palette:
        p.validate()
    check_encode_counts(nfr, nt, len(float_frames[0]) if float_frames and len(float_frames[0]) else 0)
    frames = prepare_frames(frames)
    float_frames, nfl = prepare_floats(float_frames, nfr)
    tpal = o.track_palette or [0] * nt
    fpal = o.float_palette or [0] * nfl
    if len(tpal) != nt or len(fpal) != nfl or any(
            isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(o.palette) for i in list(tpal) + list(fpal)):
        raise EncodeError("track_palette and float_palette must hold one palette index per track")
    if o.continuity:
        frames = make_continuous(frames)
    report = EncodeReport()
    w = _BlockWriter(o, report)
    data = w.data
    an = SplineAnimation()
    an.num_transform_tracks, an.num_float_tracks = nt, nfl
    # Header timing in float32, step by step in Havok's order. Every real HCT 2014 and vanilla
    # file has exactly these values; the same formulas in double differ in the last bit.
    an.duration = _f32(float(duration))
    an.num_frames = nfr
    an.max_frames_per_block = B
    an.num_blocks = max(1, (nfr + B - 3) // (B - 1))
    an.frame_duration = _f32(an.duration / (nfr - 1))
    an.block_duration = _f32(an.frame_duration * (B - 1))
    an.block_inverse_duration = _f32(1.0 / an.block_duration)
    mq = _align(4 * nt + nfl, 4)
    an.mask_and_quantization_size = mq
    last = 0
    min_size = 0
    for _ in range(an.num_blocks):
        base = len(data)
        an.block_offsets.append(base)
        count = min(B, nfr - last)
        rows = frames[last:last + count]
        data += b"\0" * mq
        for t in range(nt):
            if o.enable_sample_single_tracks:
                an.transform_offsets.append(len(data) - base)
            p = o.palette[tpal[t]]
            tm, et = w.vector([r[t][0] for r in rows], p.translation_tolerance, p.translation_degree,
                              p.translation_quantization, (0.0, 0.0, 0.0), 3, "translation", t)
            rm, er, end = w.rotation([r[t][1] for r in rows], p.rotation_tolerance, p.rotation_degree,
                                     p.rotation_quantization, t)
            min_size = end + 3 if p.rotation_quantization == THREECOMP40 else end
            sm, es = w.vector([r[t][2] for r in rows], p.scale_tolerance, p.scale_degree,
                              p.scale_quantization, (1.0, 1.0, 1.0), 3, "scale", t)
            data[base + 4 * t:base + 4 * t + 4] = bytes(
                [p.translation_quantization | (p.rotation_quantization << 2) | (p.scale_quantization << 6), tm, rm, sm])
            report.max_translation_error = max(report.max_translation_error, et)
            report.max_rotation_error = max(report.max_rotation_error, er)
            report.max_scale_error = max(report.max_scale_error, es)
        an.float_block_offsets.append(len(data) - base)
        for k in range(nfl):
            if o.enable_sample_single_tracks:
                an.float_offsets.append(len(data) - base)
            p = o.palette[fpal[k]]
            fm, ef = w.vector([(float_frames[last + i][k],) for i in range(count)], p.float_tolerance, p.float_degree,
                              p.float_quantization, (0.0,), 1, "float", k, force_static=True)
            data[base + 4 * nt + k] = fm | (p.float_quantization << 1)
            report.max_float_error = max(report.max_float_error, ef)
        last += count - 1
        w.pad(16)
    while o.tail_guard and len(data) < min_size:
        data += b"\0" * 16
    an.data = bytes(data)
    report.warnings = sorted(w.worst.values(), key=lambda x: (x.cause != "tolerance", x.channel, x.track))
    return an, report
