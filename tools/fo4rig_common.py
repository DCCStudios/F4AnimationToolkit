"""Shared paths and helpers for the Fallout 4 AdvancedSkeleton rig build.

No Maya imports at module level, so the orchestrator can import this from plain Python.

Everything specific to one rig (bone names, AS joint names, fit tables, pose sweeps,
verifier expectations) lives in a config module. The human rig's is
fo4rig_config_human.py. load_config() returns the active one: the module or file named
by the environment variable FO4RIG_CONFIG (build_fo4_rig.py --config sets it), else the
human config.

Staging: with the environment variable FO4RIG_OUTPUT_DIR set (build_fo4_rig.py
--output-dir sets it), every file the build writes goes below that folder: the rig, final
and environment scenes, the manifest, stage files, logs and the build and verifier JSON.
Inputs (base scene, measurement files, vanilla skeletons) are read from their usual places.
"""
import os

TOOLS = os.path.dirname(os.path.abspath(__file__))
RIG_ROOT = os.path.dirname(TOOLS)
WORK = os.path.join(RIG_ROOT, "work")


def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


OUTPUT_ROOT = os.path.abspath(os.environ.get("FO4RIG_OUTPUT_DIR") or RIG_ROOT)
STAGED = not _same(OUTPUT_ROOT, RIG_ROOT)
# Where the build writes stage files, logs and reports.
BUILD_WORK = os.path.join(OUTPUT_ROOT, "work") if STAGED else WORK
REPORT_DIR = BUILD_WORK if STAGED else os.path.join(RIG_ROOT, "docs", "research")

BASE_SCENE = os.path.join(RIG_ROOT, "FO4_BaseScene.ma")          # input, never staged
RIG_SCENE = os.path.join(OUTPUT_ROOT, "FO4_AdvancedSkeleton_Rig.ma")
STAGE1_SCENE = os.path.join(BUILD_WORK, "rig_stage1_as.ma")
STAGE1_INFO = os.path.join(BUILD_WORK, "rig_stage1_info.json")
FIT_REFERENCE = os.path.join(BUILD_WORK, "FO4_FitSkeleton.ma")
STAGE1_LOG = os.path.join(BUILD_WORK, "rig_stage1_as.log")
STAGE2_LOG = os.path.join(BUILD_WORK, "rig_stage2.log")
BUILD_JSON = os.path.join(REPORT_DIR, "06_rig_build.json")
VERIFY_JSON = os.path.join(REPORT_DIR, "06_rig_verification.json")
BAKE_JSON = os.path.join(BUILD_WORK, "rig_bake_sample.json")
TWIST_STATS_JSON = os.path.join(WORK, "vanilla_twist_stats.json")

# AdvancedSkeleton and Maya installs on this machine (not rig specific).
AS_MEL = "E:/Downloads/Misc/AdvancedSkeleton/AdvancedSkeleton.mel"
AS_STOCK_FIT = "E:/Downloads/Misc/AdvancedSkeleton/AdvancedSkeletonFiles/fitSkeletons/bipedGame.ma"
MAYA_EXE = r"C:\Program Files\Autodesk\Maya2025\bin\maya.exe"
MAYAPY = r"C:\Program Files\Autodesk\Maya2025\bin\mayapy.exe"

GAME_SPACE = "fo4_game_space"
# Environment variable in the final scenes' reference paths (rig 1.3.0). Maya expands it; when it is
# unset or names a folder without the file, Maya finds the file next to the scene that references it.
RIG_ROOT_VAR = "FO4RIG_ROOT"


def ensure_dirs():
    os.makedirs(BUILD_WORK, exist_ok=True)
    os.makedirs(REPORT_DIR, exist_ok=True)


def promote_folder(src, dst, backup):
    """Copy every file of a staged folder over the live one (files the staged folder lacks stay:
    the human and the power armor rig share the textures folder). A replaced file is backed up
    first; each copy goes through a temporary name. Returns the number of files copied."""
    import shutil
    n = 0
    for base, _dirs, files in os.walk(src):
        rel = os.path.relpath(base, src)
        for f in files:
            s, d = os.path.join(base, f), os.path.join(dst, rel, f)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            if os.path.exists(d):
                os.makedirs(os.path.join(backup, rel), exist_ok=True)
                shutil.copy2(d, os.path.join(backup, rel, f))
            shutil.copy2(s, d + ".promote_tmp")
            os.replace(d + ".promote_tmp", d)
            n += 1
    return n


_CONFIG = {}


def load_config(name=None):
    """The active rig config dict.

    `name` (or FO4RIG_CONFIG) is a module name on sys.path (fo4rig_config_human) or the
    path of a .py file (pa\\tools\\fo4rig_config_pa.py). A file's folder goes on sys.path
    first, so the config can import its own helper modules.
    """
    import importlib
    import importlib.util
    import sys
    name = name or os.environ.get("FO4RIG_CONFIG") or "fo4rig_config_human"
    if name in _CONFIG:
        return _CONFIG[name]
    if name.lower().endswith(".py") or os.sep in name or "/" in name:
        path = name if os.path.isabs(name) else os.path.join(RIG_ROOT, name)
        folder = os.path.dirname(os.path.abspath(path))
        if folder not in sys.path:
            sys.path.insert(0, folder)
        spec = importlib.util.spec_from_file_location(os.path.splitext(os.path.basename(path))[0], path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    else:
        mod = importlib.import_module(name)
    _CONFIG[name] = mod.CONFIG
    return mod.CONFIG


def hard_exit(code=0):
    """Leave a Maya process without running Maya's teardown.

    Maya 2025 crashes in its shutdown code (heap free under Foundation.dll) after a
    script's work is done, and the crash raises an Autodesk crash report window. A plain
    os._exit still runs DLL detach handlers on Windows, and one run crashed that way, so
    this ends the process with TerminateProcess, which skips them. Callers must have
    written and closed every output file first.
    """
    import sys
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes
            try:
                ctypes.cdll.ucrtbase.fflush(None)       # C stdio buffers of the whole process
            except Exception:
                pass
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p            # HANDLE
            k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            k32.TerminateProcess.restype = ctypes.c_int                # BOOL
            k32.TerminateProcess(k32.GetCurrentProcess(), int(code))
            # Still here: the call failed. Say so, because the fallback below can crash.
            print("hard_exit: TerminateProcess returned, falling back to os._exit", file=sys.stderr)
            sys.stderr.flush()
        except Exception as e:
            print("hard_exit: TerminateProcess raised %r" % (e,), file=sys.stderr)
            sys.stderr.flush()
    os._exit(int(code))


def maya_env():
    """Environment for every Maya process the build starts: crash reporter window off. Refuses (RuntimeError) without a
    sandbox MAYA_APP_DIR (rig 2.2.2, tools/fo4rig_mayasandbox.py); visual QA starts its Maya through this too."""
    env = dict(os.environ)
    import sys
    if TOOLS not in sys.path:
        sys.path.append(TOOLS)
    import fo4rig_mayasandbox
    fo4rig_mayasandbox.require(env)
    env["MAYA_DISABLE_CER"] = "1"
    # Final scenes reference "$FO4RIG_ROOT/<rig file>" (rig 1.3.0); a build's own Maya processes
    # resolve them in the folder they build into, never in a folder the user's FO4RIG_ROOT names.
    env[RIG_ROOT_VAR] = OUTPUT_ROOT
    return env


# Names that older scripts (tools\research, other lanes) read from this module. The build
# itself reads them from the config. They resolve to the human config's tables on first use.
_LEGACY = {"FINGERS": "fingers", "FIT_TO_GAME": ("fit", "to_game"), "FIT_DELETE": ("fit", "delete"),
           "FIT_CENTER": ("fit", "center"), "FIT_TWIST_JOINTS": ("fit", "twist_joints"),
           "WEAPON_PARTS": "weapon_parts", "SKYRIM_FIT": ("fit", "source"), "RIG_VERSION": "rig_version"}


def __getattr__(name):
    if name == "body_drive_map":
        return lambda: dict(load_config("fo4rig_config_human")["body_drive"])
    key = _LEGACY.get(name)
    if key is None:
        raise AttributeError(name)
    cfg = load_config("fo4rig_config_human")
    return cfg[key] if isinstance(key, str) else cfg[key[0]][key[1]]


AXES_TIMEOUT = 900


def axes_step(scene, manifest, log, roots, left, gui_runner, ik_joints=False, reshape=None):
    """Rig 2.0.0: control axes equal the game joint axes, through AS's Control Orient in GUI Maya
    (tools/fo4rig_axes.py). left: config key control_axes_left ("game" or "as_mirror"), overridden by the
    environment variable FO4RIG_CONTROL_AXES_LEFT. ik_joints: config key ik_control_joints (rig 2.1.0, joint-based
    IK hand and foot controls, tools/fo4rig_ikjoint.py), overridden by FO4RIG_IK_CONTROL_JOINTS ("0" or "1").
    Shared with pa/tools/build_fo4_pa_rig.py."""
    left = os.environ.get("FO4RIG_CONTROL_AXES_LEFT") or left
    ik = os.environ.get("FO4RIG_IK_CONTROL_JOINTS")
    ik_joints = (ik == "1") if ik in ("0", "1") else bool(ik_joints)
    os.environ.update({"FO4RIG_AXES_SCENE": scene, "FO4RIG_AXES_LEFT": left, "FO4RIG_AXES_LOG": log,
                       "FO4RIG_AXES_MANIFEST": manifest, "FO4RIG_AXES_ROOTS": os.pathsep.join(roots),
                       "FO4RIG_AXES_IKJOINT": "1" if ik_joints else "0",
                       # rig 2.2.1: the config's control_reshape table (tools/fo4rig_reshape.py)
                       "FO4RIG_AXES_RESHAPE": __import__("json").dumps(reshape or {})})
    if os.path.exists(log):
        os.remove(log)
    ok = gui_runner("import fo4rig_axes; fo4rig_axes.run()", log, AXES_TIMEOUT)
    text = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
    print(text[-1500:])
    if not (ok and "AXES OK" in text):
        print("control axes step failed, see " + log)
        return False
    return True
