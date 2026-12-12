"""Rig 2.2.2: every Maya the rig tools start runs with a sandbox MAYA_APP_DIR, never the user's own prefs.

require(env) raises before a Maya process starts when env has no MAYA_APP_DIR, or when it names the user's own Maya
folder (<Documents>\\maya, including a OneDrive Documents folder). Plain Python, no Maya import. Set MAYA_APP_DIR to a
folder under the rig's work folder (for example work\\mayaapp) before running a build, a check or visual QA.
"""
import os


def _norm(p):
    return os.path.normcase(os.path.abspath(os.path.expandvars(os.path.expanduser(p)))).rstrip("\\/")


def user_maya_dirs():
    home = os.path.expanduser("~")
    out = {_norm(os.path.join(home, "Documents", "maya")), _norm(os.path.join(home, "My Documents", "maya"))}
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(var):
            out.add(_norm(os.path.join(os.environ[var], "Documents", "maya")))
    return out


def require(env):
    app = env.get("MAYA_APP_DIR")
    if not app:
        raise RuntimeError("REFUSED: MAYA_APP_DIR is not set, so Maya would use your own prefs (Documents\\maya). Set it to a "
                           "sandbox folder, for example <rig folder>\\work\\mayaapp, and run again.")
    n = _norm(app)
    for u in user_maya_dirs():
        if n == u or n.startswith(u + os.sep):
            raise RuntimeError("REFUSED: MAYA_APP_DIR %s is your own Maya folder. Use a sandbox folder, for example "
                               "<rig folder>\\work\\mayaapp." % app)
    return app
