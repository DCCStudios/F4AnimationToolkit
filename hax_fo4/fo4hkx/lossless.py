"""hkaLosslessCompressedAnimation, Bethesda's uncompressed-with-constant-folding class.

Format: docs/research/01_fo4_hkx_format.md section 4.6. Every component is clear (identity),
static (stored once) or dynamic (one value per frame). Nothing is quantized.
"""
from .errors import CorruptFileError, EncodeError
from .limits import check_counts, check_encode_counts
from .objects import LosslessAnimation

CLEAR, STATIC, DYNAMIC = 0, 1, 2


def _stride(table, count, nfr, what):
    """Values per frame in a dynamic array. Taken from the array size, because one vanilla file
    (submachinegun\\wpnafterjiggleadd.hkx) stores a column its type table does not reference."""
    marked = sum(1 for e in table if e & 3 == DYNAMIC)
    if nfr <= 0:
        return marked
    real, rem = divmod(count, nfr)
    if rem or real < marked:
        raise CorruptFileError("lossless %s array holds %d values for %d frames and %d dynamic components"
                               % (what, count, nfr, marked))
    return real


def decode(an):
    """Returns (frames, float_frames). frames[f][track] = (T, R, S); rotations are as stored."""
    nt, nfr, nfl = an.num_transform_tracks, an.num_frames, an.num_float_tracks
    tt, st, rt = an.translation_types, an.scale_types, an.rotation_types
    if not (len(tt) == len(st) == 4 * nt and len(rt) == nt):
        raise CorruptFileError("lossless type tables do not have one entry per track")
    if nfr < 1:
        raise CorruptFileError("lossless animation has %d frames" % nfr)
    check_counts(nfr, nt, nfl, "lossless animation")
    # Nothing ties the frame count to the array sizes when no component is dynamic, so a
    # damaged count would otherwise decode millions of identical frames.
    if nfr > 2 and (an.duration <= 0.0 or (nfr - 1) / an.duration > 100000.0):
        raise CorruptFileError("lossless animation claims %d frames in %.6f seconds" % (nfr, an.duration))
    dT, sT, dS, sS = an.dynamic_translations, an.static_translations, an.dynamic_scales, an.static_scales
    dR, sR = an.dynamic_rotations, an.static_rotations
    ts = _stride(tt, len(dT), nfr, "translation")
    ss = _stride(st, len(dS), nfr, "scale")
    rs = _stride(rt, len(dR) // 4, nfr, "rotation")
    if len(an.floats) != nfl * nfr:
        raise CorruptFileError("lossless float array holds %d values for %d tracks and %d frames" % (len(an.floats), nfl, nfr))

    def scalar(e, stat, dyn, stride, f, ident):
        k = e & 3
        if k == STATIC:
            return stat[e >> 2]
        if k == DYNAMIC:
            return dyn[(e >> 2) + f * stride]
        if k == 3:
            raise CorruptFileError("lossless component type 3 does not exist")
        return ident

    def rotation(e, f):
        k = e & 3
        if k == STATIC:
            q = sR[4 * (e >> 2):4 * (e >> 2) + 4]
        elif k == DYNAMIC:
            i = 4 * ((e >> 2) + f * rs)
            q = dR[i:i + 4]
        elif k == CLEAR:
            q = (0.0, 0.0, 0.0, 1.0)
        else:
            raise CorruptFileError("lossless component type 3 does not exist")
        if len(q) != 4:
            raise IndexError
        return tuple(q)

    # A part with no dynamic component has the same value in every frame. It is built once and
    # the same (immutable) tuple goes into every row, so a file whose frame count no data backs
    # (all static, or mostly static) costs one pointer per transform instead of four new tuples.
    # The values are exactly those of building it per frame.
    def moving(table, t):
        return any(table[4 * t + c] & 3 == DYNAMIC for c in range(3))

    frames = []
    try:
        fixed = []      # per track: (T or None, R or None, S or None, whole transform or None)
        for t in range(nt):
            T = None if moving(tt, t) else tuple(scalar(tt[4 * t + c], sT, dT, ts, 0, 0.0) for c in range(3))
            S = None if moving(st, t) else tuple(scalar(st[4 * t + c], sS, dS, ss, 0, 1.0) for c in range(3))
            R = None if rt[t] & 3 == DYNAMIC else rotation(rt[t], 0)
            fixed.append((T, R, S, (T, R, S) if T is not None and R is not None and S is not None else None))
        if all(x[3] is not None for x in fixed):
            template = [x[3] for x in fixed]
            frames = [list(template) for _ in range(nfr)]
        else:
            for f in range(nfr):
                row = []
                for t in range(nt):
                    T, R, S, whole = fixed[t]
                    if whole is not None:
                        row.append(whole)
                        continue
                    if T is None:
                        T = tuple(scalar(tt[4 * t + c], sT, dT, ts, f, 0.0) for c in range(3))
                    if S is None:
                        S = tuple(scalar(st[4 * t + c], sS, dS, ss, f, 1.0) for c in range(3))
                    row.append((T, rotation(rt[t], f) if R is None else R, S))
                frames.append(row)
    except IndexError:
        raise CorruptFileError("lossless type table points past its value arrays") from None
    floats = [list(an.floats[f * nfl:(f + 1) * nfl]) for f in range(nfr)]
    return frames, floats


def encode(frames, duration, float_frames=None):
    """Build a LosslessAnimation. Classification is Bethesda's: exact float comparison,
    dynamic if a component changes at all, static if constant and not identity, else clear.

    Float tracks are written frame major. No vanilla file has one, so that layout is assumed."""
    nfr = len(frames)
    if nfr < 1:
        raise EncodeError("a clip needs at least one frame")
    nt = len(frames[0])
    check_encode_counts(nfr, nt, len(float_frames[0]) if float_frames and float_frames[0] else 0)
    an = LosslessAnimation()
    an.duration = duration
    an.num_transform_tracks = nt
    an.num_frames = nfr

    def vectors(which, default):
        table, stat, cols = [], [], []
        for t in range(nt):
            for ax in range(3):
                col = [frames[f][t][which][ax] for f in range(nfr)]
                if max(col) - min(col) > 0.0:
                    table.append(DYNAMIC | (len(cols) << 2))
                    cols.append(col)
                elif abs(col[0] - default) > 0.0:
                    table.append(STATIC | (len(stat) << 2))
                    stat.append(col[0])
                else:
                    table.append(0)
            table.append(0)
        if len(cols) > 0x3FFF or len(stat) > 0x3FFF:
            raise EncodeError("too many components for the 14-bit lossless index")
        return tuple(table), tuple(stat), tuple(col[f] for f in range(nfr) for col in cols)

    an.translation_types, an.static_translations, an.dynamic_translations = vectors(0, 0.0)
    an.scale_types, an.static_scales, an.dynamic_scales = vectors(2, 1.0)
    table, stat, dyn = [], [], []
    for t in range(nt):
        col = [tuple(frames[f][t][1]) for f in range(nfr)]
        if any(q != col[0] for q in col):
            table.append(DYNAMIC | (len(dyn) << 2))
            dyn.append(col)
        elif col[0] != (0.0, 0.0, 0.0, 1.0):
            table.append(STATIC | (len(stat) << 2))
            stat.append(col[0])
        else:
            table.append(0)
    an.rotation_types = tuple(table)
    an.static_rotations = tuple(c for q in stat for c in q)
    an.dynamic_rotations = tuple(c for f in range(nfr) for col in dyn for c in col[f])
    if float_frames and float_frames[0]:
        an.num_float_tracks = len(float_frames[0])
        an.floats = tuple(v for row in float_frames for v in row)
    return an
