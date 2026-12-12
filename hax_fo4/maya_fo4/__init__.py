"""maya_fo4: Maya side of the Fallout 4 animation pipeline (HaxGameExporter process and HKX importer).

Modules:
    sampling      game skeleton -> neutral clip, read straight from the scene
    hkx_backend   neutral clip <-> HKX bytes (fo4hkx package, or the vendored probe as fallback)
    motion        align to Root, move to origin, root motion, additive, partial clips
    annotations   timeline bookmarks <-> HKX annotations
    exporter      settings and the two entry points of the "Fallout 4" export process
    importer      HKX -> keys on the game skeleton or on rig controls
    importer_ui   the import window

qsmath, clip, skeleton_data, hkx_backend, motion and _probe_backend do not import maya
and run under any Python 3.
"""
import sys

__version__ = "0.1.0"

_PURE = ("qsmath", "clip", "skeleton_data", "_probe_backend", "hkx_backend", "motion")
_MAYA = ("evalguard", "scene", "sampling", "annotations", "import_record", "verify", "exporter", "exporter_ui", "importer",
         "importer_ui")


def reload_all():
    """Reload every loaded module of this package (subpackages included), in dependency order. For development.

    The modules named in _PURE and _MAYA come first, in that order; every other loaded module of the
    package follows (weapon, prop, material, mocap and later modules), so a new module is never left
    out. Parked export samples are not carried over: the exporter drops a sample whose FBX changed."""
    import importlib
    order = ["%s.%s" % (__name__, n) for n in _PURE + _MAYA]
    rest = sorted(k for k in list(sys.modules) if k.startswith(__name__ + ".") and k not in order and sys.modules.get(k) is not None)
    done = []
    for name in order + rest:
        mod = sys.modules.get(name)
        if mod is not None:
            importlib.reload(mod)
            done.append(name)
    return done
