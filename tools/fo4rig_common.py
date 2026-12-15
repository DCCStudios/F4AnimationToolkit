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


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def same_but_ids(a, b):
    """True when two Maya ASCII scenes differ only in what Maya writes anew on every save: the "Last modified" line,
    the file's UUID and the nodes' "rename -uid" lines."""
    import re
    skip = re.compile(r'^(//Last modified:|fileInfo "UUID"|\s*rename -uid )')

    def lines(p):
        with open(p, encoding="utf-8", errors="surrogateescape") as f:
            return [ln.rstrip("\r\n") for ln in f if not skip.match(ln)]
    return lines(a) == lines(b)


def rig_version_in_file(path):
    """fo4RigInfo.rigVersion as a Maya ASCII rig scene stores it, read from the text, or None."""
    import re
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        for ln in f:
            m = re.match(r'\s*setAttr "\.rigVersion" -type "string" "([^"]*)";', ln)
            if m:
                return m.group(1)
    return None


def from_rig_record(log_path, name):
    """(source path, sha256) a --from-rig build recorded for the file `name` in its log, or None."""
    import re
    if not os.path.exists(log_path):
        return None
    for ln in open(log_path, encoding="utf-8", errors="replace"):
        m = re.match(r"copied (.+) -> (.+) sha256 ([0-9a-f]{64})\s*$", ln)
        if m and os.path.basename(m.group(1)) == name:
            return m.group(1), m.group(3)
    return None


def promote_guards(staged_rig, verify_logs, final_pairs, from_rig_log, live_rig):
    """Reasons a staged build must not be promoted, beyond its logs showing success: [] when there are none.
    The live rig changed since a --from-rig build was staged from it (sha256 in its log); the staged rig scene is newer
    than a verifier log (it was changed after it was checked); a final scene is newer than the log of the step that made
    it. final_pairs: [(scene, log)]."""
    out = []
    rec = from_rig_record(from_rig_log, os.path.basename(live_rig)) if from_rig_log else None
    if rec:
        if not os.path.exists(live_rig):
            out.append("this build was staged from %s, which is gone" % live_rig)
        elif sha256_file(live_rig) != rec[1]:
            out.append("the live rig %s changed since this build was staged from it (sha256 then %s..., now %s...). "
                       "Stage again from the rig as it is now." % (live_rig, rec[1][:12], sha256_file(live_rig)[:12]))
    for log in verify_logs:
        if os.path.exists(log) and os.path.exists(staged_rig) and os.path.getmtime(staged_rig) > os.path.getmtime(log) + 2.0:
            out.append("the staged rig scene %s is newer than %s: it changed after it was verified. Run the verifier on the "
                       "staged build again (--verify-only --output-dir <staged>)." % (staged_rig, os.path.basename(log)))
    for scene, log in final_pairs:
        if os.path.exists(log) and os.path.exists(scene) and os.path.getmtime(scene) > os.path.getmtime(log) + 120.0:
            out.append("the staged scene %s is newer than %s: it changed after the step that made it" % (scene, os.path.basename(log)))
    return out


def replace_files(items, log=print):
    """Replace live files by staged ones, all or nothing. items: [(source, destination, backup path, transform)];
    transform is None (a byte copy) or a function of the file's text. Every destination that exists is copied to its
    backup path first. Each replacement goes through <destination>.promote_tmp and a rename. When one fails, every
    file already replaced is put back from its backup (a file that did not exist before is removed) and no
    .promote_tmp is left behind. Returns True when everything was replaced. When the way back fails too, the message
    names each file that is still the new one and where its backup is."""
    import shutil
    for _s, dst, _b, _t in items:
        if os.path.exists(dst + ".promote_tmp"):
            os.remove(dst + ".promote_tmp")            # left by an earlier run that was stopped
    for _s, dst, backup, _t in items:
        if os.path.exists(dst):
            os.makedirs(os.path.dirname(backup), exist_ok=True)
            shutil.copy2(dst, backup)
    done = []
    try:
        for src, dst, backup, transform in items:
            tmp = dst + ".promote_tmp"
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if transform is None:
                shutil.copy2(src, tmp)
            else:
                with open(src, encoding="utf-8", errors="surrogateescape") as f:
                    text = transform(f.read())
                with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                    f.write(text)
            existed = os.path.exists(dst)
            os.replace(tmp, dst)
            done.append((dst, backup if existed else None))
            log("promoted %s" % dst)
        return True
    except Exception as e:
        log("PROMOTE FAILED at %s: %s" % (items[len(done)][1] if len(done) < len(items) else "?", e))
        stuck = []
        for dst, backup in reversed(done):
            try:
                if backup is None:
                    os.remove(dst)
                else:
                    shutil.copy2(backup, dst + ".promote_tmp")
                    os.replace(dst + ".promote_tmp", dst)
            except Exception as e2:
                stuck.append((dst, backup, e2))
        for _s, dst, _b, _t in items:
            try:
                if os.path.exists(dst + ".promote_tmp"):
                    os.remove(dst + ".promote_tmp")
            except Exception:
                pass
        if stuck:
            log("PROMOTE FAILED AND THE WAY BACK FAILED TOO. These files are still the NEW ones; put the old ones back by hand:")
            for dst, backup, e2 in stuck:
                log("   %s   (old file: %s)   %s" % (dst, backup or "none, the file is new: delete it", e2))
        else:
            log("Every file already replaced (%d) was put back from the backup. The live rig is as it was." % len(done))
        return False


def folder_items(src, dst, backup):
    """replace_files items for every file of a staged folder (files the staged folder lacks stay in the live one)."""
    out = []
    for base, _dirs, files in os.walk(src):
        rel = os.path.relpath(base, src)
        for f in sorted(files):
            out.append((os.path.join(base, f), os.path.normpath(os.path.join(dst, rel, f)), os.path.normpath(os.path.join(backup, rel, f)), None))
    return out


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
