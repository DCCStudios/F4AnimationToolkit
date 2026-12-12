"""The toolkit's session marker and the installer's update marker, both in hax_exporter_data beside the installed package.

The installer (install_fo4_tools.py) can then update a scripts folder while Maya runs:
  * fo4_sessions\\<pid>.json: written while the toolkit is loaded in a Maya (register, at the window's first show),
    removed when the window closes or Maya exits (unregister; a file whose process is gone is ignored and cleaned up).
    It carries "busy" while an import or an export runs (busy()), so the installer waits instead of swapping code under
    a running operation, and "shelf_button" (the F4Toolkit button exists in the running Maya's shelves).
  * fo4_update_installed.json: written by the installer after an install into a folder a running toolkit uses. The
    toolkit notices it and offers Reload (f4_toolkit.window).
  * fo4_pending_replace.json: files the installer could not replace because a process held them; their new bytes wait
    beside them as <file>.fo4new and the launcher puts them in place at the next start (apply_pending).

Only for an installed toolkit (maya_fo4 inside <scripts>\\hax_exporter_data\\fo4); from a source tree every function is a
no-op. Plain files and json, no Maya calls, so the installer and the launcher read the same format.
"""
import json
import os
import time

SESSIONS = "fo4_sessions"
UPDATE_MARKER = "fo4_update_installed.json"
PENDING = "fo4_pending_replace.json"
_busy = []          # labels of the operations running now (nesting)
_registered = {"path": None, "data": None}


def data_folder():
    """<scripts>\\hax_exporter_data when this maya_fo4 is the installed one, else None."""
    here = os.path.dirname(os.path.abspath(__file__))            # ...\hax_exporter_data\fo4\maya_fo4
    fo4 = os.path.dirname(here)
    data = os.path.dirname(fo4)
    if os.path.basename(fo4).lower() == "fo4" and os.path.basename(data).lower() == "hax_exporter_data":
        return data
    return None


def _write_json(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def register(toolkit_file=None, shelf_button=None, version=None):
    """Write (or refresh) this process's session file. Returns its path, or None outside an installed toolkit."""
    data = data_folder()
    if data is None:
        return None
    folder = os.path.join(data, SESSIONS)
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "%d.json" % os.getpid())
        rec = dict(_registered["data"] or {})
        rec.update({"pid": os.getpid(), "started": rec.get("started") or time.strftime("%Y-%m-%d %H:%M:%S"),
                    "toolkit": toolkit_file or rec.get("toolkit"), "version": version or rec.get("version"),
                    "busy": _busy[-1] if _busy else None, "loaded_update": rec.get("loaded_update", update_stamp())})
        if shelf_button is not None:
            rec["shelf_button"] = bool(shelf_button)
        _write_json(path, rec)
        _registered.update(path=path, data=rec)
        if not _registered.get("atexit"):
            import atexit
            atexit.register(unregister)
            _registered["atexit"] = True
        return path
    except OSError:
        return None


def unregister():
    path = _registered.get("path")
    if path:
        try:
            os.remove(path)
        except OSError:
            pass
    _registered.update(path=None, data=None)


def registered():
    return bool(_registered.get("path"))


class busy(object):
    """with session.busy("import"): the session file says an import runs, so an installer waits for it."""

    def __init__(self, label):
        self.label = label

    def __enter__(self):
        _busy.append(self.label)
        if _registered.get("path"):
            register()
        return self

    def __exit__(self, *exc):
        if self.label in _busy:
            _busy.remove(self.label)
        if _registered.get("path"):
            register()
        return False


def is_busy():
    return bool(_busy)


def update_marker():
    """The installer's update marker as a dict, or None."""
    data = data_folder()
    return _read_json(os.path.join(data, UPDATE_MARKER)) if data else None


def update_stamp():
    m = update_marker()
    return (m or {}).get("installed")


def note_loaded_update():
    """Remember that this session runs the code of the newest install (after a Reload)."""
    if _registered.get("data") is not None:
        _registered["data"]["loaded_update"] = update_stamp()
        register()


def pending_files():
    data = data_folder()
    rows = _read_json(os.path.join(data, PENDING)) if data else None
    return rows if isinstance(rows, list) else []


def apply_pending(data=None, out=None):
    """Put the new bytes of files an installer could not replace in place (<file>.fo4new -> <file>). Called by the
    launcher before it imports the toolkit, when nothing of the toolkit holds them. Returns (done, left)."""
    data = data or data_folder()
    if not data:
        return [], []
    path = os.path.join(data, PENDING)
    rows = _read_json(path)
    if not isinstance(rows, list) or not rows:
        return [], []
    done, left = [], []
    for row in rows:
        target, new = row.get("target"), row.get("new")
        try:
            if new and os.path.isfile(new):
                os.replace(new, target)
            done.append(target)
        except OSError:
            left.append(row)
    try:
        if left:
            _write_json(path, left)
        else:
            os.remove(path)
    except OSError:
        pass
    if out:
        for t in done:
            out("F4 Toolkit: updated %s (it was in use during the install)" % t)
    return done, left
