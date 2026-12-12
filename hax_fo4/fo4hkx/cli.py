"""Command line: python -m fo4hkx <command>.

  info FILE...                       one summary block per file
  dump FILE [-o OUT] [--xml] [--no-frames] [--details]
  build DUMP -o OUT.hkx [--class spline|lossless|interleaved] [options]
  convert IN.hkx -o OUT.hkx [--class C] [--fps N] [--retime] [options]
  verify FILE_OR_DIR...              structural self check, exit code 1 on any problem
  diff A.hkx B.hkx [--skeleton S.hkx] [--top N]
  census DIR... [--json OUT]         class, timing and compression statistics

Spline options for build and convert:
  --rot-tol X --trans-tol X --scale-tol X --float-tol X --degree N
  --rot THREECOMP40|THREECOMP48|POLAR32|THREECOMP24|STRAIGHT16|UNCOMPRESSED
  --scalar BITS8|BITS16 --block N --fit havok|linear --solver cg|direct
  --bound exact|havok --rounding nearest|truncate --preset NAME
"""
import argparse
import collections
import json
import os
import sys

from . import api, presets, spline, xmldump
from .errors import HkxError
from .objects import (BLEND_HINT_NAMES, AnimationBinding, InterleavedAnimation, LosslessAnimation, OpaqueObject,
                      ReferenceFrame, SkeletonObject, SplineAnimation, load_file)


def iter_hkx(roots):
    for r in roots:
        if os.path.isfile(r):
            yield r
            continue
        for dp, dn, fn in os.walk(r):
            dn.sort()
            for f in sorted(fn):
                if f.lower().endswith(".hkx"):
                    yield os.path.join(dp, f)


def _spline_options(a):
    if a.preset:
        o = presets.get_preset(a.preset).options("Spline Compression")
        base = presets.spline_options_from(o) if o else spline.SplineOptions()
    else:
        base = spline.SplineOptions()
    p = base.palette[0]
    for name, attr in (("rot_tol", "rotation_tolerance"), ("trans_tol", "translation_tolerance"),
                       ("scale_tol", "scale_tolerance"), ("float_tol", "float_tolerance")):
        if getattr(a, name) is not None:
            setattr(p, attr, getattr(a, name))
    if a.degree is not None:
        p.rotation_degree = p.translation_degree = p.scale_degree = p.float_degree = a.degree
    if a.rot:
        p.rotation_quantization = spline.ROTATION_NAMES.index(a.rot.upper())
    if a.scalar:
        p.translation_quantization = p.scale_quantization = p.float_quantization = spline.SCALAR_NAMES.index(a.scalar.upper())
    if a.block:
        base.max_frames_per_block = a.block
    for name in ("fit", "solver", "bound", "rounding"):
        if getattr(a, name):
            setattr(base, name, getattr(a, name))
    return base


def _add_spline_args(p):
    p.add_argument("--class", dest="cls", choices=api.ENCODINGS)
    for n in ("rot-tol", "trans-tol", "scale-tol", "float-tol"):
        p.add_argument("--" + n, type=float)
    p.add_argument("--degree", type=int, choices=(1, 2, 3))
    p.add_argument("--rot")
    p.add_argument("--scalar")
    p.add_argument("--block", type=int)
    p.add_argument("--fit", choices=("havok", "linear"))
    p.add_argument("--solver", choices=("cg", "direct"))
    p.add_argument("--bound", choices=("exact", "havok"))
    p.add_argument("--rounding", choices=("nearest", "truncate"))
    p.add_argument("--preset")


def cmd_info(a):
    code = 0
    for path in a.files:
        try:
            hkx = load_file(path)
        except HkxError as exc:
            print("%s\n  ERROR %s" % (path, exc))
            code = 1
            continue
        print("%s (%d bytes)" % (path, os.path.getsize(path)))
        print("  variants   " + ", ".join("%s (%s)" % (v.name, v.class_name) for v in hkx.root.variants))
        for sk in hkx.find(SkeletonObject):
            print("  skeleton   %r, %d bones, %d float slots, %d partitions" % (sk.name, len(sk.bones), len(sk.float_slots), len(sk.partitions)))
        cont = hkx.container
        for an in (cont.animations if cont else []):
            if isinstance(an, OpaqueObject):
                print("  animation  %s (not supported)" % an.class_name)
                continue
            b = next((x for x in cont.bindings if isinstance(x, AnimationBinding) and x.animation is an), None)
            frames = an.num_frames if hasattr(an, "num_frames") else len(an.transforms) // 12 // max(1, an.num_transform_tracks)
            fps = (frames - 1) / an.duration if an.duration > 0 and frames > 1 else 0.0
            print("  animation  %s, %d frames, %.4f s, %.3f fps, %d transform tracks, %d float tracks"
                  % (an.class_name, frames, an.duration, fps, an.num_transform_tracks, an.num_float_tracks))
            if b is not None:
                idx = b.track_to_bone
                kind = "pruned (identity)" if not idx else "identity" if idx == list(range(len(idx))) else "remapped %r" % (idx[:12],)
                print("  binding    skeleton %r, blend hint %d %s, track to bone %s"
                      % (b.skeleton_name, b.blend_hint, BLEND_HINT_NAMES.get(b.blend_hint, "?"), kind))
            em = an.extracted_motion
            if isinstance(em, ReferenceFrame):
                print("  motion     %d samples, up %r, forward %r, last sample %r"
                      % (len(em.samples), tuple(em.up[:3]), tuple(em.forward[:3]), tuple(round(x, 4) for x in em.samples[-1]) if em.samples else None))
            else:
                print("  motion     none")
            notes = [(i, t, x) for i, tr in enumerate(an.annotation_tracks) for t, x in tr.annotations]
            print("  events     %d%s" % (len(notes), "".join("\n             %.4f  track %d  %s" % (t, i, x) for i, t, x in sorted(notes, key=lambda n: n[1])[:a.events])))
            if isinstance(an, SplineAnimation):
                blocks = spline.parse_blocks(an)
                quant = collections.Counter(spline.ROTATION_NAMES[(m[0] >> 2) & 15] for blk in blocks for m in blk.masks)
                deg = collections.Counter(c.deg for blk in blocks for tr in blk.tracks for c in tr if c.ctrl is not None)
                print("  spline     %d block(s) of up to %d frames, %d data bytes, rotations %s, degrees %s"
                      % (an.num_blocks, an.max_frames_per_block, len(an.data), dict(quant), dict(sorted(deg.items()))))
    return code


def cmd_dump(a):
    text = xmldump.dump(a.file, "xml" if a.xml else "json", not a.no_frames, a.details)
    if a.output:
        with open(a.output, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


def cmd_build(a):
    with open(a.dump, "r", encoding="utf-8") as fh:
        text = fh.read()
    data = xmldump.build(text, a.cls, _spline_options(a))
    with open(a.output, "wb") as fh:
        fh.write(data)
    print("wrote %s (%d bytes)" % (a.output, len(data)))
    return 0


def cmd_convert(a):
    clip = api.load(a.file)
    data = api.convert(clip, a.cls, a.fps, _spline_options(a), a.retime)
    with open(a.output, "wb") as fh:
        fh.write(data)
    d = api.diff(clip, api.load(data)) if a.fps is None else None
    print("wrote %s (%d bytes, source %d bytes)" % (a.output, len(data), os.path.getsize(a.file)))
    if d:
        print("worst error against the source: translation %.6f, rotation %.4f degrees, scale %.6f"
              % (d["max_translation"], d["max_rotation_degrees"], d["max_scale"]))
    return 0


def cmd_verify(a):
    bad = total = 0
    for path in iter_hkx(a.files):
        total += 1
        notes = []
        problems = api.verify(path, notes)
        if a.verbose:
            for n in notes:
                print("note %s: %s" % (path, n))
        if problems:
            bad += 1
            print("FAIL %s" % path)
            for p in problems[:6]:
                print("     %s" % p)
        elif a.verbose:
            print("ok   %s" % path)
    print("%d file(s) checked, %d with problems" % (total, bad))
    return 1 if bad else 0


def cmd_diff(a):
    sk = None
    if a.skeleton:
        from .skeleton import load_skeleton
        sk = load_skeleton(a.skeleton)
    d = api.diff(api.load(a.a), api.load(a.b), sk)
    print("frames %d, same binding %s, same blend hint %s" % (d["frames"], d["same_binding"], d["same_blend_hint"]))
    print("worst: translation %.6f units, rotation %.4f degrees, scale %.6f" % (d["max_translation"], d["max_rotation_degrees"], d["max_scale"]))
    print("mean:  translation %.6f units, rotation %.4f degrees" % (d["mean_translation"], d["mean_rotation_degrees"]))
    rows = sorted(d["tracks"], key=lambda r: -(r["rotation_degrees"] + r["translation"]))[:a.top]
    for r in rows:
        print("  track %3d %-24s T %.6f  R %.4f deg  S %.6f" % (r["track"], r["name"], r["translation"], r["rotation_degrees"], r["scale"]))
    return 0


def cmd_census(a):
    c = collections.defaultdict(collections.Counter)
    for path in iter_hkx(a.dirs):
        try:
            hkx = load_file(path)
        except HkxError as exc:
            c["rejected"][type(exc).__name__] += 1
            continue
        c["files"]["parsed"] += 1
        c["variants"][" + ".join(v.name for v in hkx.root.variants)] += 1
        cont = hkx.container
        if cont is None:
            continue
        for sk in cont.skeletons:
            if isinstance(sk, SkeletonObject):
                c["skeletons"]["%s, %d bones" % (sk.name, len(sk.bones))] += 1
        for an in cont.animations:
            c["class"][an.class_name] += 1
            if isinstance(an, OpaqueObject):
                continue
            nt = an.num_transform_tracks
            c["tracks"][nt] += 1
            b = next((x for x in cont.bindings if isinstance(x, AnimationBinding) and x.animation is an), None)
            if b is not None:
                c["blend hint"][BLEND_HINT_NAMES.get(b.blend_hint, b.blend_hint)] += 1
                idx = b.track_to_bone
                c["binding"]["pruned" if not idx else "identity" if idx == list(range(len(idx))) else "remapped"] += 1
            em = an.extracted_motion
            c["motion"]["none" if em is None else "other class " + em.class_name if not isinstance(em, ReferenceFrame)
                        else "2 samples" if len(em.samples) == 2 else "per frame or more"] += 1
            if isinstance(em, ReferenceFrame):
                c["motion forward"][tuple(round(x, 3) for x in em.forward[:3])] += 1
            n = sum(len(t.annotations) for t in an.annotation_tracks)
            c["annotations"]["none" if n == 0 else "1-5" if n <= 5 else "6-20" if n <= 20 else ">20"] += 1
            if isinstance(an, SplineAnimation):
                c["fps"][round(1.0 / an.frame_duration, 2) if an.frame_duration > 0 else 0] += 1
                c["frames per block"][an.max_frames_per_block] += 1
                if not a.fast:
                    try:
                        for blk in spline.parse_blocks(an):
                            for (q, pm, rm, sm), chans in zip(blk.masks, blk.tracks):
                                c["rotation type"][spline.ROTATION_NAMES[(q >> 2) & 15]] += 1
                                c["rotation storage"]["spline" if rm & 0xF0 else "static" if rm & 0x0F else "identity"] += 1
                                for ch in chans:
                                    if ch.ctrl is not None:
                                        c["degree"][ch.deg] += 1
                    except HkxError:
                        c["files"]["spline data damaged"] += 1
            elif isinstance(an, LosslessAnimation):
                c["fps"][round((an.num_frames - 1) / an.duration, 2) if an.duration > 0 else 0] += 1
            elif isinstance(an, InterleavedAnimation):
                frames = len(an.transforms) // 12 // max(1, nt)
                c["fps"][round((frames - 1) / an.duration, 2) if an.duration > 0 else 0] += 1
    for key in c:
        print("[%s]" % key)
        for k, v in c[key].most_common(a.top):
            print("  %8d  %s" % (v, k))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({k: [[str(x), n] for x, n in v.most_common()] for k, v in c.items()}, fh, indent=1)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fo4hkx", description="Fallout 4 animation HKX tools", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("info"); p.add_argument("files", nargs="+"); p.add_argument("--events", type=int, default=12); p.set_defaults(fn=cmd_info)
    p = sub.add_parser("dump"); p.add_argument("file"); p.add_argument("-o", "--output"); p.add_argument("--xml", action="store_true")
    p.add_argument("--no-frames", action="store_true"); p.add_argument("--details", action="store_true"); p.set_defaults(fn=cmd_dump)
    p = sub.add_parser("build"); p.add_argument("dump"); p.add_argument("-o", "--output", required=True); _add_spline_args(p); p.set_defaults(fn=cmd_build)
    p = sub.add_parser("convert"); p.add_argument("file"); p.add_argument("-o", "--output", required=True); p.add_argument("--fps", type=float)
    p.add_argument("--retime", action="store_true"); _add_spline_args(p); p.set_defaults(fn=cmd_convert)
    p = sub.add_parser("verify"); p.add_argument("files", nargs="+"); p.add_argument("-v", "--verbose", action="store_true"); p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("diff"); p.add_argument("a"); p.add_argument("b"); p.add_argument("--skeleton"); p.add_argument("--top", type=int, default=10); p.set_defaults(fn=cmd_diff)
    p = sub.add_parser("census"); p.add_argument("dirs", nargs="+"); p.add_argument("--json"); p.add_argument("--top", type=int, default=12)
    p.add_argument("--fast", action="store_true", help="skip the spline block walk"); p.set_defaults(fn=cmd_census)
    a = ap.parse_args(argv)
    if not getattr(a, "fn", None):
        ap.print_help()
        return 2
    try:
        return a.fn(a)
    except HkxError as exc:
        print("ERROR %s" % exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print("ERROR %s" % exc, file=sys.stderr)
        return 1
