"""hkaInterleavedUncompressedAnimation: one hkQsTransform per track per frame.

Status: verified against real files. Vanilla ships none, but 24 mod exports in the user's
load order use the class. Three of them are fixtures in tests/data; they rewrite byte for
byte and decode. The layout is 0x58 bytes: transforms at +0x38 (frame major), floats at +0x48,
type 1, class signature 0xA5EFF3F2. The frame count is transforms / tracks.

The fourth float of each stored translation and scale is not meaningful. In the real files
the translation's fourth float holds leftovers (5.96e-08, 19.1 and so on) and the scale's is
0. The encoder writes 0 in both.

Timing: duration is (frames - 1) / fps in the HCT exports checked (140 frames, 4.6333 s;
2,881 frames, 3.0 s). The Vanilla Reanimation Project files store frames / fps instead
(25 frames, 0.8333 s), a quirk of the tool chain that made them.
"""
from .errors import CorruptFileError, EncodeError
from .limits import check_counts, check_encode_counts
from .objects import InterleavedAnimation


def num_frames(an):
    nt = an.num_transform_tracks
    count = len(an.transforms) // 12
    if nt <= 0:
        return len(an.floats) // an.num_float_tracks if an.num_float_tracks else 0
    if count % nt:
        raise CorruptFileError("interleaved animation holds %d transforms for %d tracks" % (count, nt))
    return count // nt


def decode(an):
    """Returns (frames, float_frames). Rotations are as stored, not renormalised."""
    nt, nfl = an.num_transform_tracks, an.num_float_tracks
    nfr = num_frames(an)
    check_counts(nfr, nt, nfl, "interleaved animation")
    tr = an.transforms
    if len(an.floats) != nfl * nfr:
        raise CorruptFileError("interleaved float array holds %d values for %d tracks and %d frames" % (len(an.floats), nfl, nfr))
    frames = []
    for f in range(nfr):
        row = []
        for t in range(nt):
            o = 12 * (f * nt + t)
            row.append((tuple(tr[o:o + 3]), tuple(tr[o + 4:o + 8]), tuple(tr[o + 8:o + 11])))
        frames.append(row)
    return frames, [list(an.floats[f * nfl:(f + 1) * nfl]) for f in range(nfr)]


def encode(frames, duration, float_frames=None, pad_w=(0.0, 0.0)):
    """Build an InterleavedAnimation. pad_w is the value written to the unused fourth float
    of translation and scale."""
    if not frames:
        raise EncodeError("a clip needs at least one frame")
    nt = len(frames[0])
    check_encode_counts(len(frames), nt, len(float_frames[0]) if float_frames and float_frames[0] else 0)
    an = InterleavedAnimation()
    an.duration = duration
    an.num_transform_tracks = nt
    flat = []
    for row in frames:
        if len(row) != nt:
            raise EncodeError("every frame must have the same number of tracks")
        for T, R, S in row:
            flat += [T[0], T[1], T[2], pad_w[0], R[0], R[1], R[2], R[3], S[0], S[1], S[2], pad_w[1]]
    an.transforms = tuple(flat)
    if float_frames and float_frames[0]:
        an.num_float_tracks = len(float_frames[0])
        an.floats = tuple(v for row in float_frames for v in row)
    return an
