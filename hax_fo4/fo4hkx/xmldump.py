"""View XML equivalent: dump any animation or skeleton .hkx to readable JSON or XML, and build
a file back from that dump.

The dump holds decoded values (frames as local T, R, S), not Havok's XML packfile format.
Floats are written with repr(), so dump then build reproduces every stored float exactly for
lossless and interleaved clips. Spline clips are re-encoded on build.

In the XML form a string that holds a character XML 1.0 forbids (a C0 control other than tab,
line feed and carriage return) is written with t="esc": that character as \\uXXXX and a
backslash as two. Carriage returns are written as &#13;. Every string reads back exactly.
"""
import json
import re
import xml.etree.ElementTree as ET

from . import spline
from .api import clip_from_file, save_bytes
from .errors import HkxError
from .model import Animation, Annotation, Clip, RootMotion, Skeleton
from .objects import BLEND_HINT_NAMES, OpaqueObject, SplineAnimation, load_file, read_file
from .skeleton import build_skeleton_file, skeletons_from_file

FORMAT = "fo4hkx-dump"


def _flat(t):
    return list(t[0]) + list(t[1]) + list(t[2])


def _unflat(v):
    return (tuple(v[0:3]), tuple(v[3:7]), tuple(v[7:10]))


def clip_to_dict(clip, frames=True):
    a = clip.animation
    d = {"container_name": clip.container_name, "resource_data": clip.resource_data,
         "sync_offset": list(clip.sync_offset) if clip.sync_offset is not None else None,
         "prune_identity_binding": clip.prune_identity_binding,
         "annotation_times": clip.annotation_times, "keep_annotation_order": clip.keep_annotation_order,
         "source_class": a.source_class, "fps": a.fps, "duration": a.duration, "num_frames": a.num_frames,
         "num_tracks": a.num_tracks, "skeleton_name": a.skeleton_name, "blend_hint": a.blend_hint,
         "blend_hint_name": BLEND_HINT_NAMES.get(a.blend_hint, "?"), "track_to_bone": list(a.track_to_bone),
         "track_names": list(a.track_names), "float_to_slot": list(a.float_to_slot),
         "partition_indices": list(a.partition_indices),
         "annotations": [{"track": t, "time": x.time, "text": x.text} for t, x in a.all_annotations()],
         "root_motion": None}
    if a.root_motion is not None:
        rm = a.root_motion
        d["root_motion"] = {"up": list(rm.up), "forward": list(rm.forward), "duration": rm.duration,
                            "frame_type": rm.frame_type, "samples": [list(s) for s in rm.samples]}
    if frames:
        # One row per frame, one entry per track: tx ty tz  rx ry rz rw  sx sy sz.
        d["frames"] = [[_flat(t) for t in row] for row in a.frames]
        d["float_frames"] = [list(r) for r in a.float_frames] if a.float_frames else []
    return d


def clip_from_dict(d):
    if "frames" not in d:
        raise HkxError("the dump holds no frames; dump again without --no-frames to rebuild a clip")
    frames = [[_unflat(t) for t in row] for row in d["frames"]]
    nt = len(frames[0]) if frames else 0
    ann = [[] for _ in range(nt)]
    for x in d.get("annotations") or []:
        ann[int(x.get("track", 0))].append(Annotation(float(x["time"]), str(x["text"])))
    rm = None
    if d.get("root_motion"):
        r = d["root_motion"]
        rm = RootMotion([tuple(s) for s in r["samples"]], tuple(r.get("up", (0, 0, 1, 0))),
                        tuple(r.get("forward", (0, 1, 0, 0))), r.get("duration"), int(r.get("frame_type", 0)))
    names = list(d.get("track_names") or [""] * nt)
    anim = Animation(frames=frames, fps=float(d.get("fps", 30.0)), track_to_bone=list(d.get("track_to_bone") or range(nt)),
                     float_frames=[list(r) for r in d.get("float_frames") or []] or None,
                     float_to_slot=list(d.get("float_to_slot") or []) or None, annotations=ann, track_names=names,
                     blend_hint=int(d.get("blend_hint", 0)), root_motion=rm, skeleton_name=d.get("skeleton_name", "Root"),
                     partition_indices=list(d.get("partition_indices") or []), duration=d.get("duration"),
                     source_class=d.get("source_class", ""))
    return Clip(animation=anim, container_name=d.get("container_name", "Merged Animation Container"),
                resource_data=bool(d.get("resource_data", False)),
                sync_offset=tuple(d["sync_offset"]) if d.get("sync_offset") else None,
                prune_identity_binding=bool(d.get("prune_identity_binding", False)),
                annotation_times=d.get("annotation_times", "keep"),
                keep_annotation_order=bool(d.get("keep_annotation_order", True)))


def skeleton_to_dict(sk):
    return {"name": sk.name, "bones": [{"index": i, "name": n, "parent": sk.parents[i],
                                         "lock_translation": bool(sk.lock_translation[i]) if sk.lock_translation else False,
                                         "reference": _flat(sk.reference_pose[i]),
                                         "reference_w": list(sk.reference_pose_w[i]) if sk.reference_pose_w else [0.0, 0.0]}
                                        for i, n in enumerate(sk.bones)],
            "float_slots": list(sk.float_slots), "reference_floats": list(sk.reference_floats),
            "partitions": [list(p) for p in sk.partitions]}


def skeleton_from_dict(d):
    bones = d["bones"]
    return Skeleton(name=d.get("name", "Root"), bones=[b["name"] for b in bones], parents=[int(b["parent"]) for b in bones],
                    reference_pose=[_unflat(b["reference"]) for b in bones],
                    lock_translation=[bool(b.get("lock_translation", False)) for b in bones],
                    float_slots=list(d.get("float_slots") or []), reference_floats=list(d.get("reference_floats") or []),
                    partitions=[tuple(p) for p in d.get("partitions") or []],
                    reference_pose_w=[tuple(b.get("reference_w", (0.0, 0.0))) for b in bones])


def file_to_dict(hkx, frames=True, encoding_details=False):
    """Everything readable in a parsed file as plain dicts and lists."""
    out = {"format": FORMAT, "version": 1, "path": hkx.path,
           "classes": [{"name": o.class_name, "modelled": not isinstance(o, OpaqueObject)} for o in hkx.objects],
           "variants": [{"name": v.name, "class": v.class_name} for v in hkx.root.variants]}
    cont = hkx.container
    if cont is not None and len(cont.animations) == 1 and not isinstance(cont.animations[0], OpaqueObject):
        out["kind"] = "clip"
        out["clip"] = clip_to_dict(clip_from_file(hkx), frames)
        an = cont.animations[0]
        if isinstance(an, SplineAnimation):
            out["spline"] = {"num_blocks": an.num_blocks, "max_frames_per_block": an.max_frames_per_block,
                             "frame_duration": an.frame_duration, "data_bytes": len(an.data),
                             "per_track_offsets": bool(an.transform_offsets)}
            if encoding_details:
                out["spline"]["blocks"] = spline.describe(an)
    elif cont is not None and cont.skeletons:
        out["kind"] = "skeleton"
    else:
        out["kind"] = "other"
    sks = skeletons_from_file(hkx)
    if sks:
        out["skeletons"] = [skeleton_to_dict(s) for s in sks]
    return out


# ---- XML form of the same structure

def _to_xml(parent, key, value):
    e = ET.SubElement(parent, key)
    if isinstance(value, dict):
        e.set("t", "dict")
        for k, v in value.items():
            _to_xml(e, k, v)
    elif isinstance(value, (list, tuple)):
        if value and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value):
            e.set("t", "numbers")
            e.text = " ".join(repr(x) for x in value)
        else:
            e.set("t", "list")
            for x in value:
                _to_xml(e, "item", x)
    elif value is None:
        e.set("t", "null")
    elif isinstance(value, bool):
        e.set("t", "bool")
        e.text = "true" if value else "false"
    elif isinstance(value, int):
        e.set("t", "int")
        e.text = str(value)
    elif isinstance(value, float):
        e.set("t", "float")
        e.text = repr(value)
    else:
        s = str(value)
        if _XML_FORBIDDEN.search(s):
            # XML 1.0 forbids these characters even as references, so write them as \uXXXX.
            e.set("t", "esc")
            e.text = _ESCAPE.sub(_escape_one, s)
        else:
            e.set("t", "str")
            e.text = s
    return e


# Characters outside XML 1.0's Char production: C0 controls other than tab, line feed and
# carriage return, lone surrogates, U+FFFE and U+FFFF.
_XML_FORBIDDEN = re.compile("[^\t\n\r\x20-퟿-�\U00010000-\U0010ffff]")
_ESCAPE = re.compile("\\\\|" + _XML_FORBIDDEN.pattern)
_UNESCAPE = re.compile(r"\\(\\|u[0-9a-fA-F]{4})")


def _escape_one(m):
    c = m.group(0)
    return "\\\\" if c == "\\" else "\\u%04x" % ord(c)


def _unescape(text):
    return _UNESCAPE.sub(lambda m: "\\" if m.group(1) == "\\" else chr(int(m.group(1)[1:], 16)), text)


def _from_xml(e):
    t = e.get("t", "str")
    if t == "dict":
        return {c.tag: _from_xml(c) for c in e}
    if t == "list":
        return [_from_xml(c) for c in e]
    if t == "numbers":
        return [float(x) if any(ch in x for ch in ".einf") else int(x) for x in (e.text or "").split()]
    if t == "null":
        return None
    if t == "bool":
        return e.text == "true"
    if t == "int":
        return int(e.text)
    if t == "float":
        return float(e.text)
    if t == "esc":
        return _unescape(e.text or "")
    return e.text or ""


def _indent(e, level=0):
    pad = "\n" + "  " * level
    if len(e):
        if not (e.text or "").strip():
            e.text = pad + "  "
        for c in e:
            _indent(c, level + 1)
            c.tail = pad + "  "
        e[-1].tail = pad
    return e


def dump(path_or_bytes, fmt="json", frames=True, encoding_details=False):
    """Dump a .hkx (path or bytes) as text. fmt is "json" or "xml"."""
    hkx = read_file(bytes(path_or_bytes)) if isinstance(path_or_bytes, (bytes, bytearray)) else load_file(path_or_bytes)
    d = file_to_dict(hkx, frames, encoding_details)
    if fmt == "json":
        return json.dumps(d, indent=1)
    if fmt != "xml":
        raise HkxError("dump format must be json or xml")
    root = _to_xml(ET.Element("root"), "fo4hkx", d)
    # An XML parser turns a raw carriage return into a line feed, so write it as a reference.
    body = ET.tostring(_indent(root), encoding="unicode").replace("\r", "&#13;")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"


def parse_dump(text):
    """Dump text (JSON or XML) back to the dict form."""
    s = text.lstrip()
    try:
        d = _from_xml(ET.fromstring(s.encode("utf-8"))) if s.startswith("<") else json.loads(s)
    except (ET.ParseError, ValueError) as exc:
        raise HkxError("the dump is not valid JSON or XML: %s" % exc) from None
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise HkxError("the text is not a fo4hkx dump")
    return d


def build(text, encoding=None, spline_options=None):
    """Build .hkx bytes from a dump. A clip dump is written with its source class unless
    ``encoding`` says otherwise; a skeleton dump becomes a skeleton file."""
    d = parse_dump(text)
    if d.get("kind") == "clip":
        clip = clip_from_dict(d["clip"])
        from .api import CLASS_OF_ENCODING
        enc = encoding or {v: k for k, v in CLASS_OF_ENCODING.items()}.get(clip.animation.source_class, "spline")
        return save_bytes(clip, enc, spline_options)
    if d.get("skeletons"):
        return build_skeleton_file([skeleton_from_dict(s) for s in d["skeletons"]])
    raise HkxError("the dump holds neither a clip nor a skeleton")


def build_clip(text):
    """The Clip of a clip dump."""
    d = parse_dump(text)
    if d.get("kind") != "clip":
        raise HkxError("the dump does not hold a clip")
    return clip_from_dict(d["clip"])
