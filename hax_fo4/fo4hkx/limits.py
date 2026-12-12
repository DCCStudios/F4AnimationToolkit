"""Hard caps applied when reading and writing clips.

A damaged or crafted file can claim any frame count. Without a cap the decoder would build
millions of frames from a few bytes. The largest real clip in the vanilla game and in the
HCT kit exports (14,254 animations) is idle_traintrain_song05.hkx with 3,685 frames on 95
tracks (350,075 transforms); the caps leave a wide margin above that.

Under the caps a file can still claim more frames than its data backs (an all-static lossless
clip stores no per-frame values). The decoders share one immutable transform tuple across the
frames of a part that does not move, so such a file costs one pointer per transform.
"""
from .errors import CorruptFileError, EncodeError

MAX_FRAMES = 262144                 # 2^18: 18 minutes at 240 fps
MAX_TRACKS = 32767                  # bone indices are int16
MAX_FRAME_TRANSFORMS = 8000000      # frames * (transform tracks + float tracks)


def check_counts(frames, tracks, float_tracks=0, what="clip", error=CorruptFileError):
    """Raise when the counts are negative or over the caps."""
    if frames < 0 or tracks < 0 or float_tracks < 0:
        raise error("%s has a negative count (%d frames, %d tracks, %d float tracks)" % (what, frames, tracks, float_tracks))
    if frames > MAX_FRAMES:
        raise error("%s claims %d frames; the cap is %d" % (what, frames, MAX_FRAMES))
    if tracks > MAX_TRACKS or float_tracks > MAX_TRACKS:
        raise error("%s claims %d tracks and %d float tracks; the cap is %d" % (what, tracks, float_tracks, MAX_TRACKS))
    if frames * (tracks + float_tracks) > MAX_FRAME_TRANSFORMS:
        raise error("%s claims %d frames of %d tracks; the cap is %d transforms in all"
                    % (what, frames, tracks + float_tracks, MAX_FRAME_TRANSFORMS))


def check_encode_counts(frames, tracks, float_tracks=0):
    check_counts(frames, tracks, float_tracks, "the clip", EncodeError)
