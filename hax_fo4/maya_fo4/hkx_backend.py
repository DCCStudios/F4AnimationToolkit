"""The one place where the Maya tools touch HKX bytes.

    write_clip(neutral_clip, options) -> bytes
    read_clip(path) -> neutral_clip
    self_check(data) -> list of problems

Two backends sit behind these functions:

  "fo4hkx"  the pure Python library in hax_fo4/fo4hkx (preferred when it imports and
            offers the high level functions named in _FO4HKX_API below)
  "probe"   maya_fo4/_probe_backend.py, a vendored copy of the research reader and writer

Select one with options["backend"] or the environment variable HAX_FO4_HKX_BACKEND
("auto", "fo4hkx", "probe"). Writing always uses fo4hkx unless "probe" is asked for by name;
when fo4hkx cannot write, write_clip raises and nothing is written. Reading with "auto" tries
fo4hkx and then the probe, which stays as the independent reader for cross checks.

Write options (all optional):
    compression            "spline" (default), "lossless" or "interleaved" (uncompressed, fo4hkx only)
    spline_fit             "havok" (tolerance driven fit, default) or "linear" (one knot per frame)
    spline_faithful        True: Havok's own error accounting and truncating quantizers, no
                           enforcement (SplineOptions.havok()). Default False: every channel is
                           decoded after writing and redone until it is inside its tolerance.
    sync_offset            16 stored floats (see sync_offset_from_maya_matrix) for a paired clip.
                           Adds "Resource Data" and "SyncAnimOffset" as vanilla paired clips have.
    rotation_quantization  "THREECOMP40" (third person vanilla) or "THREECOMP48" (first person vanilla)
    translation_tolerance, rotation_tolerance, scale_tolerance   Havok spline tolerances
    translation_degree, rotation_degree, scale_degree            1 to 3
    max_frames_per_block   256
    identity_binding       "keep" (vanilla) or "prune" (Havok Content Tools presets)
    container_name         "Merged Animation Container"
    resource_data          False. True adds the empty "Resource Data" variant most vanilla clips have
    backend                see above

The probe backend writes degree 1 splines with one control point per frame. It uses the
tolerances only to decide whether a channel is static or identity, and it ignores the
degree options, and it drops static rotations by up to 0.51 degrees, so it is never chosen
for a write by itself. The fo4hkx backend runs the tolerance driven spline fit and honours
every option.

Pure Python, no Maya.
"""
import math
import os

from . import clip as clipmod
from . import skeleton_data

DEFAULT_OPTIONS = {
    "compression": "spline",
    "rotation_quantization": "THREECOMP40",
    "translation_tolerance": 0.001,
    "rotation_tolerance": 0.00001,
    "scale_tolerance": 0.001,
    "translation_degree": 3,
    "rotation_degree": 3,
    "scale_degree": 3,
    "max_frames_per_block": 256,
    "identity_binding": "keep",
    "container_name": "Merged Animation Container",
    "resource_data": False,
    "track_names": False,               # True: each annotation track carries its bone's name
    "backend": "auto",
    "spline_fit": None,
    "spline_faithful": False,
    "sync_offset": None,
    "annotation_times": None,
}

_ROT_QUANT = {"THREECOMP40": 1, "THREECOMP48": 2}
_last_notes = []
_last_backend = None
_last_report = None

# What this adapter uses of the fo4hkx package (as it stood on 2026-11-14):
#   fo4hkx.api.load(path or bytes) -> Clip        fo4hkx.api.save_bytes(clip, encoding, spline_options)
#   fo4hkx.model.Animation, Annotation, Clip, RootMotion
#   fo4hkx.spline.SplineOptions, TrackCompressionParams, ROTATION_NAMES
_FO4HKX_API = {"api": ("load", "save_bytes"), "model": ("Animation", "Annotation", "Clip", "RootMotion"),
               "spline": ("SplineOptions", "TrackCompressionParams", "ROTATION_NAMES")}


def notes_from_last_write():
    """Remarks from the backend about the last write_clip call (ignored options and so on)."""
    return list(_last_notes)


def backend_used():
    """Name of the backend the last read or write went through."""
    return _last_backend


def last_report():
    """The fo4hkx EncodeReport of the last spline write, or None (probe backend, other classes)."""
    return _last_report


def _grouped(report, quantization):
    """EncodeReport warnings of one cause, grouped by channel kind into short lines."""
    groups = {}
    for w in getattr(report, "warnings", None) or []:
        if (getattr(w, "cause", "") == "quantization") != quantization:
            continue
        # The library says whether a knot per frame was tried (ChannelWarning.knot_per_frame, False in
        # fidelity mode, where enforcement is off); older versions of the library lack the field.
        kpf = bool(getattr(w, "knot_per_frame", True))
        g = groups.setdefault((w.channel, getattr(w, "quantization", ""), kpf), [0, 0.0, w.tolerance, w.unit])
        g[0] += 1
        g[1] = max(g[1], w.error)
    out = []
    for (channel, quant, kpf), (n, worst, tol, unit) in sorted(groups.items()):
        if quantization:
            out.append("%d %s track(s) are limited by %s, not by the tolerance of %.3g %s (worst error %.3g %s)"
                       % (n, channel, quant, tol, unit, worst, unit))
        elif kpf:
            out.append("%d %s track(s) are over the tolerance of %.3g %s even with a knot per frame (worst error %.3g %s)"
                       % (n, channel, tol, unit, worst, unit))
        else:
            out.append("%d %s track(s) are over the tolerance of %.3g %s; enforcement is off (Havok's own fit), so no tighter "
                       "fit was tried (worst error %.3g %s)" % (n, channel, tol, unit, worst, unit))
    return out


def report_warnings(report=None):
    """Channels over their tolerance for a reason other than the quantization type, as short lines.

    These are real problems (the input defeats the format). Channels whose error is what the
    chosen quantization can resolve are in report_notes: with the vanilla tolerances and
    THREECOMP40 that is most rotation tracks of every clip, so it is information, not a warning."""
    report = report if report is not None else _last_report
    return _grouped(report, False) if report is not None else []


def report_notes(report=None):
    """Quantization limited channels of the last spline write, grouped, as short lines."""
    report = report if report is not None else _last_report
    return _grouped(report, True) if report is not None else []


def sync_offset_from_maya_matrix(flat16, tolerance=1e-4):
    """The 16 stored floats of a "SyncAnimOffset" from a flat Maya row-vector matrix (rigid).

    Uses fo4hkx.api.sync_offset_from_matrix when the package offers it (it checks rigidity),
    else builds the vanilla layout here: rotation column 0, 1, 2, then translation, four
    floats each with the fourth 0.0 (docs/research/13 part 1). Row i of a Maya matrix is
    column i of the column-vector matrix, so the rows are stored in order.
    """
    try:
        import importlib
        api = importlib.import_module("fo4hkx.api")
        fn = getattr(api, "sync_offset_from_matrix", None)
        if fn is not None:
            return tuple(fn([float(v) for v in flat16], tolerance))
    except ImportError:
        pass
    m = [float(v) for v in flat16]
    out = []
    for r in range(4):
        out += [m[4 * r], m[4 * r + 1], m[4 * r + 2], 0.0]
    return tuple(out)


def merged_options(options=None):
    out = dict(DEFAULT_OPTIONS)
    if options:
        out.update({k: v for k, v in options.items() if v is not None})
    return out


def _fo4hkx_module():
    """The fo4hkx package if it is importable and complete enough, else None."""
    import importlib
    mods = {}
    try:
        for sub, names in _FO4HKX_API.items():
            mods[sub] = importlib.import_module("fo4hkx." + sub)
            if not all(hasattr(mods[sub], n) for n in names):
                return None
    except Exception:
        return None
    return mods


def available_backends():
    out = ["probe"]
    if _fo4hkx_module() is not None:
        out.insert(0, "fo4hkx")
    return out


def _pick_backend(options):
    want = (options or {}).get("backend") or os.environ.get("HAX_FO4_HKX_BACKEND") or "auto"
    if want == "probe":
        return "probe"
    lib = _fo4hkx_module()
    if want == "fo4hkx":
        if lib is None:
            raise RuntimeError("the fo4hkx backend was requested but the package does not import "
                               "or lacks part of %r" % (_FO4HKX_API,))
        return "fo4hkx"
    return "fo4hkx" if lib is not None else "probe"


# --------------------------------------------------------------------------- public API

def write_clip(neutral_clip, options=None):
    """Serialise a neutral clip to the bytes of a 64 bit hk_2014.1.0-r1 packfile."""
    global _last_backend, _last_report
    del _last_notes[:]
    _last_report = None
    opts = merged_options(options)
    problems = clipmod.validate(neutral_clip)
    if opts.get("annotation_times") == "keep":
        # The exporter restores an imported event's source time past the clip end on purpose.
        problems = [p for p in problems if not (p.startswith("annotation ") and " is outside " in p)]
    if problems:
        raise ValueError("clip is not valid: " + "; ".join(problems[:4]))
    want = opts.get("backend") or os.environ.get("HAX_FO4_HKX_BACKEND") or "auto"
    if want == "probe":
        # Only on explicit request (tests, cross checks). The probe drops static rotations by
        # up to 0.51 degrees (tests_export/repro/probe_backend_static_rotation.py).
        _last_backend = "probe"
        _last_notes.append("probe backend requested explicitly; it is a reference reader, its writer is coarser")
        return _write_probe(neutral_clip, opts)
    if _fo4hkx_module() is None:
        raise RuntimeError("The fo4hkx library did not import, so no HKX can be written. It must sit beside maya_fo4 "
                           "(hax_fo4/fo4hkx, installed by install_fo4_tools.py). The fallback writer was removed because "
                           "it wrote lower quality files without saying so.")
    _last_backend = "fo4hkx"
    try:
        return _write_fo4hkx(neutral_clip, opts)
    except Exception as e:
        raise RuntimeError("The fo4hkx library could not write this clip (%s: %s). No file was written." % (type(e).__name__, e))


def read_clip(path, options=None):
    """Decode an animation HKX file to a neutral clip."""
    global _last_backend
    name = _pick_backend(options or {})
    _last_backend = name
    if name == "fo4hkx":
        try:
            return _read_fo4hkx(path)
        except Exception:
            if _forced(options):
                raise
            _last_backend = "probe"
    with open(path, "rb") as fh:
        return _read_probe(fh.read(), path)


def read_clip_bytes(data, path_hint=""):
    """Decode packfile bytes with the probe backend. Tests use it as the independent decoder."""
    return _read_probe(data, path_hint)


def self_check(data, expect=None):
    """Structural check of written bytes. Returns a list of problems, empty when the file is sound.

    Parses the bytes again, checks every layout rule the research reader knows, decodes every
    frame, serialises the parse result again and compares it with the input byte for byte.
    expect may hold "frames", "tracks", "annotations", "motion_samples", "blend_hint".
    """
    import collections
    from . import _probe_backend as pb
    problems = []
    try:
        doc = pb.load_bytes(data, "<self check>")
    except Exception as e:
        return ["does not parse: %s" % e]
    pf = doc["pf"]
    problems += list(pf.notes)
    if len(doc["animations"]) != 1 or len(doc["bindings"]) != 1:
        return problems + ["expected one animation and one binding, found %d and %d" % (len(doc["animations"]), len(doc["bindings"]))]
    an, bd = doc["animations"][0], doc["bindings"][0]
    nt = an["numberOfTransformTracks"]
    try:
        if an["class"] == "hkaSplineCompressedAnimation":
            st = pb.new_stats()
            frames, _, worst = pb.decode_spline(an, st)
            if st["flags"]["block end mismatch"]:
                problems.append("spline block end mismatch")
            nfr = an["numFrames"]
            mf = an["maxFramesPerBlock"]
            if an["numBlocks"] != max(1, math.ceil((nfr - 1) / float(mf - 1))):
                problems.append("numBlocks %d does not fit %d frames" % (an["numBlocks"], nfr))
            if an["maskAndQuantizationSize"] != pb.align(4 * nt + an["numberOfFloatTracks"], 4):
                problems.append("maskAndQuantizationSize is wrong")
            if abs(an["duration"] - (nfr - 1) * an["frameDuration"]) > 1e-4 * max(1.0, an["duration"]):
                problems.append("duration does not equal (frames - 1) * frameDuration")
        elif an["class"] == "hkaLosslessCompressedAnimation":
            frames, worst, lp = pb.decode_lossless(an)
            problems += lp
            nfr = an["numFrames"]
        else:
            frames, worst = pb.decode_interleaved(an)
            nfr = len(frames)
    except Exception as e:
        return problems + ["does not decode: %s" % e]
    if len(frames) != nfr or any(len(r) != nt for r in frames):
        problems.append("decoded frame or track count is wrong")
    if worst > 0.02:
        problems.append("quaternion length off by %.4f" % worst)
    for row in frames:
        if any(not math.isfinite(v) for T, R, S in row for v in T + R + S):
            problems.append("non finite value decoded")
            break
    idx = bd["transformTrackToBoneIndices"]
    if len(idx) not in (0, nt):
        problems.append("binding has %d indices for %d tracks" % (len(idx), nt))
    if len(an["annotationTracks"]) != nt:
        problems.append("%d annotation tracks for %d transform tracks" % (len(an["annotationTracks"]), nt))
    for tr in an["annotationTracks"]:
        for time, text in tr["annotations"]:
            if (time < 0 or time > an["duration"] + 1e-4) and not (expect or {}).get("annotations_outside_ok"):
                problems.append("annotation %r at %.4f s is outside the clip" % (text, time))
    rf = an["extractedMotion"]
    if rf is not None and abs(rf["duration"] - an["duration"]) > 1e-5:
        problems.append("reference frame duration differs from the animation")
    spare = pb.unexplained_fixups(pf)
    if spare:
        problems.append("%d fixups not explained by the layouts" % len(spare))
    try:
        if pb.build_packfile(doc) != bytes(data):
            problems.append("serialising the parsed file again does not give the same bytes")
    except Exception as e:
        problems.append("cannot serialise the parsed file again: %s" % e)
    if expect:
        have = {"frames": nfr, "tracks": nt,
                "annotations": sum(len(t["annotations"]) for t in an["annotationTracks"]),
                "motion_samples": len(rf["samples"]) if rf else 0, "blend_hint": bd["blendHint"]}
        for k, v in expect.items():
            if k in have and have[k] != v:
                problems.append("expected %s = %r, file has %r" % (k, v, have[k]))
    return problems


# --------------------------------------------------------------------------- probe backend

def _clip_fps(an, nfr):
    """Sample rate from duration and frame count, which is what drives playback."""
    dur = an["duration"]
    if nfr > 1 and dur > 0:
        fps = (nfr - 1) / dur
        if abs(fps - round(fps)) < 1e-3:
            fps = float(round(fps))
        return fps
    return 30.0


def _read_probe(data, path=""):
    from . import _probe_backend as pb
    doc = pb.load_bytes(data, path)
    if not doc["animations"]:
        raise pb.HkxError("%s holds no animation" % (path or "the file"))
    an = doc["animations"][0]
    bd = None
    for cand in doc["bindings"]:
        if cand["animation"] == an["offset"]:
            bd = cand
    if bd is None:
        raise pb.HkxError("no binding points at the animation")
    float_frames = None
    if an["class"] == "hkaSplineCompressedAnimation":
        frames, float_frames, _ = pb.decode_spline(an)
        if not an["numberOfFloatTracks"]:
            float_frames = None
    elif an["class"] == "hkaLosslessCompressedAnimation":
        frames, _, problems = pb.decode_lossless(an)
        if problems:
            raise pb.HkxError("lossless clip is inconsistent: %s" % problems[0])
    else:
        frames, _ = pb.decode_interleaved(an)
    nt = an["numberOfTransformTracks"]
    indices = list(bd["transformTrackToBoneIndices"]) or list(range(nt))
    kind = skeleton_data.guess_kind(path, indices)
    names_from = skeleton_data.get(kind or "3rd")
    names = [names_from.bones[i] if 0 <= i < len(names_from) else "bone_%d" % i for i in indices]
    out = clipmod.new_clip(_clip_fps(an, len(frames)), names, indices,
                           [[(tuple(T), tuple(R), tuple(S)) for T, R, S in row] for row in frames], kind)
    out["duration"] = an["duration"]
    out["skeleton_name"] = bd["originalSkeletonName"] or "Root"
    out["blend_hint"] = bd["blendHint"]
    tracks = an["annotationTracks"]
    if tracks:
        out["annotations"] = [(float(t), s or "") for t, s in tracks[0]["annotations"]]
    other = {i: [(float(t), s or "") for t, s in tr["annotations"]] for i, tr in enumerate(tracks) if i and tr["annotations"]}
    if other:
        out["annotation_tracks"] = other
    rf = an["extractedMotion"]
    if rf is not None:
        out["root_motion"] = {"up": tuple(rf["up"]), "forward": tuple(rf["forward"]), "duration": rf["duration"],
                              "samples": [tuple(s) for s in rf["samples"]]}
    if float_frames:
        out["float_frames"] = float_frames
        out["float_slots"] = list(bd["floatTrackToFloatSlotIndices"])
    out["source"] = {"path": path, "class": an["class"], "variants": [v["name"] for v in doc["variants"]],
                     "identity_binding_stored": bool(bd["transformTrackToBoneIndices"]),
                     "frame_duration": an.get("frameDuration")}
    return out


def _write_probe(clip, opts):
    from . import _probe_backend as pb
    frames = clip["frames"]
    fps = clip["fps"]
    nt = len(clip["bone_names"])
    float_frames = clip.get("float_frames")
    if opts["compression"] == "lossless":
        if float_frames:
            raise ValueError("the probe backend cannot write float tracks in a lossless clip")
        an = pb.encode_lossless(frames, fps)
    elif opts["compression"] == "interleaved":
        raise ValueError("the probe backend cannot write uncompressed (interleaved) clips; it needs the fo4hkx package")
    elif opts["compression"] == "spline":
        rq = _ROT_QUANT.get(str(opts["rotation_quantization"]).upper())
        if rq is None:
            raise ValueError("the probe backend writes THREECOMP40 or THREECOMP48 rotations, not %r" % (opts["rotation_quantization"],))
        an = pb.encode_spline(frames, fps, float_frames, int(opts["max_frames_per_block"]),
                              rot_quant=rq, eps_t=float(opts["translation_tolerance"]),
                              eps_r=float(opts["rotation_tolerance"]), eps_s=float(opts["scale_tolerance"]))
        _last_notes.append("probe backend: degree 1 spline with one control point per frame; the degree options "
                           "are ignored and the tolerances only decide static and identity channels")
    else:
        raise ValueError("unknown compression %r" % (opts["compression"],))
    dur = clip.get("duration")
    nominal = (len(frames) - 1) / float(fps)
    if dur is not None and abs(dur - nominal) > 1e-4 * max(1.0, nominal):
        _last_notes.append("clip duration %.6f differs from (frames - 1) / fps %.6f; wrote the latter" % (dur, nominal))
    an["offset"] = 0
    ann = [(float(t), str(s)) for t, s in sorted(clip.get("annotations") or [], key=lambda a: a[0])]
    extra = clip.get("annotation_tracks") or {}
    an["annotationTracks"] = [{"trackName": "", "annotations": (ann if i == 0 else [(float(t), str(s)) for t, s in extra.get(i, extra.get(str(i), []))])}
                              for i in range(nt)]
    rm = clip.get("root_motion")
    if rm:
        an["extractedMotion"] = {"frameType": 0, "up": tuple(float(x) for x in rm["up"]),
                                 "forward": tuple(float(x) for x in rm["forward"]),
                                 "duration": float(an["duration"]),
                                 "samples": [tuple(float(x) for x in s) for s in rm["samples"]]}
    else:
        an["extractedMotion"] = None
    indices = list(clip["bone_indices"])
    identity = indices == list(range(nt))
    stored = [] if (identity and opts["identity_binding"] == "prune") else indices
    bd = {"originalSkeletonName": clip.get("skeleton_name") or "Root", "animation": 0,
          "transformTrackToBoneIndices": stored,
          "floatTrackToFloatSlotIndices": list(clip.get("float_slots") or []) if float_frames else [],
          "partitionIndices": [], "blendHint": int(clip.get("blend_hint", 0))}
    variants = [{"name": opts["container_name"], "className": "hkaAnimationContainer", "variant": 0}]
    sync = opts.get("sync_offset")
    if opts["resource_data"] or sync is not None:
        variants.append({"name": "Resource Data", "className": "hkMemoryResourceContainer", "variant": 0})
    frames_lf = []
    if sync is not None:
        if len(sync) != 16:
            raise ValueError("sync_offset must hold the 16 stored floats")
        variants.append({"name": "SyncAnimOffset", "className": "hkSimpleLocalFrame", "variant": 0})
        frames_lf.append({"class": "hkSimpleLocalFrame", "transform": [float(v) for v in sync], "children": [],
                          "parentFrame": None, "group": None, "name": None})
    doc = {"variants": variants, "containers": [{"skeletons": [], "animations": [0], "bindings": [0], "attachments": [], "skins": []}],
           "skeletons": [], "animations": [an], "bindings": [bd], "other": [], "localFrames": frames_lf}
    return pb.build_packfile(doc)


# --------------------------------------------------------------------------- fo4hkx backend

def _forced(options):
    return (options or {}).get("backend") == "fo4hkx" or os.environ.get("HAX_FO4_HKX_BACKEND") == "fo4hkx"


def _write_fo4hkx(clip, opts):
    """Hand the clip to the fo4hkx package."""
    lib = _fo4hkx_module()
    model, spline, api = lib["model"], lib["spline"], lib["api"]
    nt = len(clip["bone_names"])
    ann = [[] for _ in range(nt)]
    ann[0] = [model.Annotation(float(t), str(x)) for t, x in sorted(clip.get("annotations") or [], key=lambda a: a[0])]
    for track, items in (clip.get("annotation_tracks") or {}).items():
        if 0 < int(track) < nt:
            ann[int(track)] = [model.Annotation(float(t), str(x)) for t, x in items]
    rm = clip.get("root_motion")
    motion = model.RootMotion([tuple(x) for x in rm["samples"]], tuple(rm["up"]), tuple(rm["forward"])) if rm else None
    floats = clip.get("float_frames") or None
    anim = model.Animation(frames=[list(r) for r in clip["frames"]], fps=float(clip["fps"]),
                           track_to_bone=list(clip["bone_indices"]), float_frames=floats,
                           float_to_slot=(list(clip.get("float_slots") or []) or None) if floats else None,
                           annotations=ann, blend_hint=int(clip.get("blend_hint", 0)), root_motion=motion,
                           track_names=[str(n) for n in clip["bone_names"]] if opts.get("track_names") else None,
                           skeleton_name=clip.get("skeleton_name") or "Root")
    sync = opts.get("sync_offset")
    out = model.Clip(animation=anim, container_name=opts["container_name"],
                     resource_data=bool(opts["resource_data"]) or sync is not None,
                     prune_identity_binding=(opts["identity_binding"] == "prune"))
    if sync is not None:
        out.sync_offset = tuple(float(v) for v in sync)
    # The exporter validated and placed the annotations already: refuse rather than move a time,
    # and keep the order it chose for events on the same frame. "keep" when the exporter restores
    # an imported event's source time past the clip end (Havok Content Tools writes such events).
    for field_name, value in (("annotation_times", opts.get("annotation_times") or "error"), ("keep_annotation_order", True)):
        if hasattr(out, field_name):
            setattr(out, field_name, value)
    spline_options = None
    if opts["compression"] == "spline":
        name = str(opts["rotation_quantization"]).upper()
        if name == "AUTO":
            # A caller that did not resolve the exporter's "auto": the vanilla third person value.
            name = "THREECOMP40"
            _last_notes.append("rotation quantization 'auto' reached the writer unresolved; THREECOMP40 was used")
        if name not in spline.ROTATION_NAMES:
            raise ValueError("unknown rotation quantization %r" % (opts["rotation_quantization"],))
        params = spline.TrackCompressionParams(
            rotation_tolerance=float(opts["rotation_tolerance"]), translation_tolerance=float(opts["translation_tolerance"]),
            scale_tolerance=float(opts["scale_tolerance"]), rotation_degree=int(opts["rotation_degree"]),
            translation_degree=int(opts["translation_degree"]), scale_degree=int(opts["scale_degree"]),
            rotation_quantization=spline.ROTATION_NAMES.index(name))
        if opts.get("spline_faithful") and hasattr(spline.SplineOptions, "havok"):
            spline_options = spline.SplineOptions.havok(palette=[params], max_frames_per_block=int(opts["max_frames_per_block"]))
        else:
            spline_options = spline.SplineOptions(palette=[params], max_frames_per_block=int(opts["max_frames_per_block"]))
        if opts.get("spline_fit"):
            spline_options.fit = opts["spline_fit"]
    elif opts["compression"] not in ("lossless", "interleaved"):
        raise ValueError("unknown compression %r" % (opts["compression"],))
    build = getattr(api, "build_file", None)
    write = getattr(lib.get("objects"), "write_file", None) if lib.get("objects") else None
    if build is not None and write is None:
        import importlib
        write = getattr(importlib.import_module("fo4hkx.objects"), "write_file", None)
    if build is not None and write is not None:
        global _last_report
        hkx, report = build(out, opts["compression"], spline_options)
        _last_report = report
        return write(hkx)
    return api.save_bytes(out, opts["compression"], spline_options)


def _rotation_quantization(hkx):
    """Name of the rotation quantization most animated tracks of a spline file use, or None."""
    try:
        an = hkx.container.animations[0]
        if "Spline" not in getattr(an, "class_name", ""):
            return None
        import importlib
        spline = importlib.import_module("fo4hkx.spline")
        counts = {}
        for block in spline.describe(an):
            for t in block["tracks"]:
                if t["channels"][1] is not None:
                    counts[t["rotation_type"]] = counts.get(t["rotation_type"], 0) + 1
        return max(counts.items(), key=lambda kv: kv[1])[0] if counts else None
    except Exception:
        return None


def _read_fo4hkx(path):
    lib = _fo4hkx_module()
    api = lib["api"]
    hkx = api.load_file(path) if isinstance(path, str) and hasattr(api, "load_file") else None
    c = api.clip_from_file(hkx) if hkx is not None else api.load(path)
    a = c.animation
    indices = list(a.track_to_bone)
    kind = skeleton_data.guess_kind(path if isinstance(path, str) else "", indices)
    names_from = skeleton_data.get(kind or "3rd")
    names = [names_from.bones[i] if 0 <= i < len(names_from) else "bone_%d" % i for i in indices]
    fps = a.fps
    if abs(fps - round(fps)) < 1e-3:
        fps = float(round(fps))
    out = clipmod.new_clip(fps, names, indices, [[(tuple(T), tuple(R), tuple(S)) for T, R, S in row] for row in a.frames], kind)
    out["duration"] = a.duration
    out["skeleton_name"] = a.skeleton_name or "Root"
    out["blend_hint"] = a.blend_hint
    if a.annotations:
        out["annotations"] = [(float(x.time), x.text or "") for x in a.annotations[0]]
        other = {i: [(float(x.time), x.text or "") for x in lst] for i, lst in enumerate(a.annotations) if i and lst}
        if other:
            out["annotation_tracks"] = other
    if a.root_motion is not None:
        rm = a.root_motion
        out["root_motion"] = {"up": tuple(rm.up), "forward": tuple(rm.forward),
                              "duration": a.duration if rm.duration is None else rm.duration,
                              "samples": [tuple(x) for x in rm.samples]}
    if a.float_frames:
        out["float_frames"] = a.float_frames
        out["float_slots"] = list(a.float_to_slot or [])
    variants = [c.container_name] + (["Resource Data"] if c.resource_data else [])
    if getattr(c, "sync_offset", None) is not None:
        variants.append(getattr(c, "sync_offset_name", None) or "SyncAnimOffset")
        out["sync_offset"] = [float(v) for v in c.sync_offset]
    out["source"] = {"path": path if isinstance(path, str) else "", "class": a.source_class,
                     "variants": variants,
                     "identity_binding_stored": not c.prune_identity_binding}
    rq = _rotation_quantization(hkx) if hkx is not None else None
    if rq:
        out["source"]["rotation_quantization"] = rq
    return out
