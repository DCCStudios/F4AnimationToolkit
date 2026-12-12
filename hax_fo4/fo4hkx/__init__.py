"""fo4hkx: read and write Fallout 4 animation HKX files (hk_2014.1.0-r1, 64-bit) and run the
animation filters of Havok Content Tools 2014 without Havok.

Pure Python, standard library only. Typical use from an exporter::

    import fo4hkx
    skeleton = fo4hkx.load_skeleton("skeleton.hkx")
    data = fo4hkx.export_clip(frames, skeleton, "Vanilla3rdPerson", annotations=[(0.5, "weaponFire")])
    clip = fo4hkx.load("walkforward.hkx")
"""
from . import annotations, interleaved, limits, lossless, mathutil, ops, presets, rigdata, spline, xmldump
from .api import (build_file, clip_from_file, convert, diff, load, matrix_from_sync_offset, save, save_bytes,
                  sync_offset_from_matrix, verify)
from .errors import (CorruptFileError, EncodeError, HkxError, NotAPackfileError, TruncatedFileError,
                     UnsupportedLayoutError, UnsupportedVersionError)
from .model import (ADDITIVE, ADDITIVE_DEPRECATED, NORMAL, Animation, Annotation, Clip, RootMotion, Scene,
                    SceneNode, Skeleton)
from .objects import HkxFile, load_file, read_file, write_file
from .presets import Preset, export_clip, get_preset, load_hko, preset_names, run_preset
from .skeleton import build_skeleton_file, load_skeleton
from .spline import SplineOptions, TrackCompressionParams

__version__ = "1.0.0"
__all__ = [
    "load", "save", "save_bytes", "export_clip", "run_preset", "convert", "diff", "verify", "build_file",
    "clip_from_file", "sync_offset_from_matrix", "matrix_from_sync_offset", "load_skeleton", "build_skeleton_file", "read_file", "write_file", "load_file", "HkxFile",
    "Animation", "Annotation", "Clip", "RootMotion", "Scene", "SceneNode", "Skeleton",
    "NORMAL", "ADDITIVE", "ADDITIVE_DEPRECATED", "SplineOptions", "TrackCompressionParams",
    "Preset", "get_preset", "preset_names", "load_hko",
    "HkxError", "NotAPackfileError", "UnsupportedLayoutError", "UnsupportedVersionError", "TruncatedFileError",
    "CorruptFileError", "EncodeError",
    "ops", "presets", "spline", "lossless", "interleaved", "annotations", "xmldump", "mathutil", "rigdata",
]
