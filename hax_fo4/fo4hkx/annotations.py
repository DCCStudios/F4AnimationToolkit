"""Annotation helpers for the Fallout 4 vocabulary.

An annotation is free text at a time in seconds. The game reads the text as an event name,
optionally followed by a dot and a payload (``SoundPlay.WPNPistolReloadMagIn``). Any text is
allowed; the known names are data for auto-complete, not a whitelist.

Rules taken from vanilla files (format spec section 4.2):
- one annotation track per transform track, every track name the empty string;
- annotations go on track 0 (the Root track), sorted by time;
- times are float32 seconds from the clip start, inside [0, duration].
"""
import struct

from .annotation_data import OTHER_EVENTS, VANILLA_EVENTS
from .model import Annotation

# Events that take a payload after the dot, with what the payload names.
PAYLOAD_EVENTS = {
    "SoundPlay": "sound descriptor EditorID", "SoundStop": "sound descriptor EditorID",
    "AnimObjLoad": "anim object EditorID", "AnimObjDraw": "anim object EditorID",
    "CullBone": "bone name", "UncullBone": "bone name", "CameraShake": "strength or preset",
}


def _f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def frame_to_time(frame, fps=30.0, start_frame=0.0):
    """Time of a frame as the float32 the file stores: (frame - start) / fps."""
    return _f32((frame - start_frame) / fps)


def time_to_frame(time, fps=30.0):
    return time * fps


def snap_time(time, fps=30.0):
    """Move a time to the nearest whole frame."""
    return frame_to_time(round(time * fps), fps)


def split_event(text):
    """'SoundPlay.Foo' -> ('SoundPlay', 'Foo'). Text without a dot has payload None."""
    head, dot, tail = text.partition(".")
    return (head.strip(), tail if dot else None)


def known_events(include_other=True):
    """Known event names, most frequent in vanilla first."""
    names = list(VANILLA_EVENTS)
    return names + list(OTHER_EVENTS) if include_other else names


def suggest(prefix, limit=20):
    """Event names that start with the prefix, case insensitive, most frequent first."""
    p = prefix.lower()
    return [n for n in known_events() if n.lower().startswith(p)][:limit]


def is_known(text):
    name = split_event(text)[0].lower()
    return any(name == n.lower() for n in VANILLA_EVENTS) or any(name == n.lower() for n in OTHER_EVENTS)


def check_text(text):
    """Problems that would break or silently change an annotation. Returns a list of strings."""
    out = []
    if not text:
        out.append("empty annotation text")
    if "\0" in text:
        out.append("text holds a NUL character")
    try:
        text.encode("latin1")
    except UnicodeEncodeError:
        out.append("text has characters outside Latin-1; the file stores one byte per character")
    if text != text.strip():
        out.append("text has leading or trailing white space, which the game does not trim")
    return out


def make(items, fps=30.0, start_frame=0.0, frames=False):
    """Build Annotation objects from (time, text) pairs, or from (frame, text) pairs when
    ``frames`` is set. Existing Annotation objects pass through."""
    out = []
    for it in items:
        if isinstance(it, Annotation):
            out.append(Annotation(it.time, it.text))
        else:
            t, text = it
            out.append(Annotation(frame_to_time(t, fps, start_frame) if frames else float(t), text))
    return out


def sort_annotations(items):
    """Stable sort by time, so events on the same frame keep the order they were given in."""
    return sorted(items, key=lambda a: a.time)


def normalize(items, duration, fps=None):
    """Sort, clamp to [0, duration] as Create Animations does, and round times to float32.
    With fps the times are also snapped to whole frames."""
    out = []
    for a in sort_annotations(items):
        t = min(max(a.time, 0.0), duration)
        if fps:
            t = min(snap_time(t, fps), _f32(duration))
        out.append(Annotation(_f32(t), a.text))
    return out


def place(anim, items, track=0, replace=True):
    """Return a copy of the animation with the annotations on one track (track 0 in vanilla)."""
    out = anim.copy()
    new = normalize(make(items), anim.duration)
    if replace:
        out.annotations = [[] for _ in range(out.num_tracks)]
        out.annotations[track] = new
    else:
        out.annotations[track] = sort_annotations(out.annotations[track] + new)
    return out
