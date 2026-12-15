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


# Bones the game's pose buffer holds per skeleton, from a static read of the game executables by the Open Animation
# Replacer project (docs\\DYNAMIC_BONES_DESIGN.md there): track offsets are signed 16 bit at about 196 bytes a bone.
# Not measured in the running game.
POSE_BONE_LIMITS = {"3rd": 146, "pa3rd": 148, "1st": 160, "pa1st": 160}
MANY_ADDED_BONES = 20               # one rig adding more than this takes a large share of what all mods share


def check_bone_set(names, base_count=None, kind=None):
    """Problems with a list of bone names, as (errors, warnings).

    Always: a name used twice (the game binds by name, so the second one is never driven). With base_count (the
    bones of the base skeleton, which come first): a warning when more than MANY_ADDED_BONES follow them. With kind
    (a key of POSE_BONE_LIMITS): an error when the list is longer than the game's pose buffer holds."""
    errors, warnings = [], []
    seen, twice = {}, []
    for n in names:
        key = str(n).lower()
        if key in seen and key not in twice:
            twice.append(key)
        seen.setdefault(key, str(n))
    if twice:
        errors.append("Bone names used more than once: %s. The game binds bones by name, so only the first of each "
                      "would be driven." % ", ".join(seen[k] for k in twice[:8]))
    limit = POSE_BONE_LIMITS.get(kind) if kind else None
    if limit and len(names) > limit:
        errors.append("%d bones, and the game's pose buffer holds %d for this skeleton." % (len(names), limit))
    if base_count is not None and len(names) - base_count > MANY_ADDED_BONES:
        warnings.append("%d bones added to the base skeleton's %d. Every installed mod's added bones share one limit%s, "
                        "so a rig that adds more than %d leaves little for the others."
                        % (len(names) - base_count, base_count, " of %d" % limit if limit else "", MANY_ADDED_BONES))
    return errors, warnings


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
