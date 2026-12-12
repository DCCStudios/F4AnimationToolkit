"""Checks run on a written HKX file. No Maya needed.

    structural(path_or_bytes, expect)     parse, decode and rewrite the file with our own reader
    previewer(path, game_path, script)    optional: tools/verify_hkx.ps1 of the project, which drives a
                                          private copy of the FO4 Animation Previewer (one run at a time)

The previewer check is off unless a script is named: the exporter's "Previewer script" setting,
or the environment variable FO4_PREVIEWER_SCRIPT. No path of a particular machine is built in.
"""
import os
import subprocess
import sys

from . import hkx_backend

def default_previewer_script():
    """The script FO4_PREVIEWER_SCRIPT names, or "" (no previewer check)."""
    return os.environ.get("FO4_PREVIEWER_SCRIPT", "").strip()


DEFAULT_PREVIEWER_SCRIPT = default_previewer_script()


def structural(path_or_bytes, expect=None):
    """Return a list of problems. Empty means the file passed."""
    data = path_or_bytes
    if isinstance(path_or_bytes, str):
        with open(path_or_bytes, "rb") as fh:
            data = fh.read()
    return hkx_backend.self_check(data, expect)


def game_path_for(name, skeleton_kind):
    """A game path the previewer accepts for a test file. '_1stperson' selects the first person rig, the actor folder
    (character or powerarmor) the skeleton. The power armor kinds need the fixture Data folder to hold
    meshes\\actors\\powerarmor\\characterassets and ...\\_1stperson\\characterassets (skeleton.hkx and skeleton.nif)."""
    stem = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in os.path.splitext(os.path.basename(name))[0]).lower()
    actor = "powerarmor" if skeleton_kind in ("pa3rd", "pa1st") else "character"
    view = "_1stperson\\" if skeleton_kind in ("1st", "pa1st") else ""
    return "meshes\\actors\\%s\\%sanimations\\_haxverify\\%s.hkx" % (actor, view, stem)


def previewer_available(script=None):
    script = script or default_previewer_script()
    return bool(script) and os.path.exists(script)


def previewer(hkx_path, game_path, script=None, expect=None, timeout=240):
    """Run verify_hkx.ps1. Returns (passed, output text). passed is None when the script is absent."""
    script = script or default_previewer_script()
    if not script:
        return None, "no previewer script is set (the exporter's Previewer script setting, or FO4_PREVIEWER_SCRIPT)"
    if not os.path.exists(script):
        return None, "previewer wrapper not found: %s" % script
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "-Hkx", hkx_path, "-GamePath", game_path]
    if expect:
        cmd += ["-Expect", ",".join("%s=%s" % kv for kv in expect.items())]
    startupinfo = None
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, startupinfo=startupinfo)
    except subprocess.TimeoutExpired:
        return False, "previewer check timed out after %d s" % timeout
    except Exception as e:
        return None, "previewer check could not start: %s" % e
    out = (res.stdout or "") + (res.stderr or "")
    return res.returncode == 0 and out.lstrip().startswith("PASS"), out.strip()
