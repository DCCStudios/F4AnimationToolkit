"""FO4RIG_ROOT: where Maya finds the FO4 rig files that animation scenes reference (rig 1.3.0).

Standalone: no Maya import at module level and no other project module, so the F4 Toolkit and its
installer can import it from the rig's tools folder or ship a copy.

Why. The final scenes reference "$FO4RIG_ROOT/FO4_AdvancedSkeleton_Rig.ma" (and the power armor rig
and the environment the same way). Measured in Maya 2025: with the variable set, a scene saved from a
final scene into any folder finds the rig; with it unset or wrong, Maya looks next to the referencing
scene (the shipped final scenes in the rig folder still work, a scene saved elsewhere does not).

Calls for the toolkit and its installer:
    install:        write_maya_env(rig_folder)            persistent, read by maya.exe and mayapy before any scene
    toolkit start:  set_for_session(rig_folder)          this session, in case Maya.env was not read or is stale
    toolkit button: repair_rig_references(rig_folder)    a scene whose rig reference did not resolve
    uninstall:      remove_from_maya_env()

Non-ASCII folders. Measured with mayapy 2025 on Windows 11, system ANSI code page cp1252 (work\\envenc, audit A11
delta item 9):
    - Maya reads Maya.env bytes in the system ANSI code page. A UTF-8 BOM changes nothing: Maya keeps the BOM bytes
      as part of the first line, so a variable on the first line after a BOM is lost.
    - Maya converts every path it opens to that code page, with best fit ("\\u0142" becomes "l"). It cannot open or
      reference a .ma whose path has a character outside the code page, by a literal path or through a variable,
      whatever the process environment holds.
    - The 8.3 short path of such a folder, when the volume has one, is plain ASCII and works for Maya.env, for the
      session variable and for references.
    - Not measured: the Windows setting "Beta: Use Unicode UTF-8" (code page 65001). "mbcs" then means UTF-8, which
      matches Maya as long as Maya follows the system code page there as it does here.
maya_path() picks that value; write_maya_env, set_for_session and repair_rig_references all use it, and refuse with
UnrepresentablePath (a ValueError) when no form of the folder is readable by Maya.
"""
import os
import re

VAR = "FO4RIG_ROOT"
MARKER = "# F4 Toolkit: FO4 rig folder (written by the F4 Toolkit installer; remove with fo4rig_root.remove_from_maya_env)"
RIG_FILES = ("FO4_AdvancedSkeleton_Rig.ma", "FO4_PA_AdvancedSkeleton_Rig.ma", "FO4_Environment.ma")


class UnrepresentablePath(ValueError):
    """The rig folder has characters outside the code page Maya uses for paths, and it has no 8.3 short path that
    Maya could use instead. Attributes: folder, code_page."""

    def __init__(self, folder, code_page):
        self.folder, self.code_page = folder, code_page
        ValueError.__init__(self, (
            "The rig folder %s has characters outside code page %s. Maya 2025 reads Maya.env and opens files in that "
            "code page, so it cannot load the rig from this folder, and the folder has no 8.3 short name to use instead. "
            "Move the rig to a folder whose path uses only characters of %s (plain ASCII always works)."
            % (folder, code_page, code_page)))


def _maya_encoding():
    """The encoding Maya uses for Maya.env and for paths: the system ANSI code page on Windows ("mbcs"), else UTF-8."""
    return "mbcs" if os.name == "nt" else "utf-8"


def _code_page_name():
    if os.name != "nt":
        return "utf-8"
    try:
        import ctypes
        return "cp%d" % ctypes.windll.kernel32.GetACP()
    except Exception:
        return "the system ANSI code page"


def _readable_by_maya(text):
    try:
        text.encode(_maya_encoding())
        return True
    except UnicodeError:
        return False


def _short_path(folder):
    """The Windows 8.3 short form of folder, or None (not Windows, no short names on the volume, or an error)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(folder, buf, 32768)
    except Exception:
        return None
    return buf.value if 0 < n < 32768 else None


def maya_path(folder):
    """folder in a form Maya can read: the folder itself when the code page holds every character, else its 8.3
    short path when that exists, the code page holds it and it still holds the rig. Raises UnrepresentablePath."""
    folder = os.path.abspath(folder)
    if _readable_by_maya(folder):
        return folder
    short = _short_path(folder)
    if short and _readable_by_maya(short) and is_rig_folder(short):
        return short
    raise UnrepresentablePath(folder, _code_page_name())


def default_rig_folder():
    """The rig folder this module belongs to (tools\\.. ), when it holds the rig."""
    folder = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return folder if is_rig_folder(folder) else None


def is_rig_folder(folder):
    return bool(folder) and os.path.isfile(os.path.join(folder, RIG_FILES[0]))


def set_for_session(folder=None):
    """Set FO4RIG_ROOT in this process (and Maya's MEL environment). Returns the value set: the folder, or its
    8.3 short path when Maya cannot read the folder's own name (see maya_path). Raises ValueError when the folder
    does not hold the rig, UnrepresentablePath when Maya cannot read any form of it (nothing is changed then)."""
    folder = os.path.abspath(folder or default_rig_folder() or "")
    if not is_rig_folder(folder):
        raise ValueError("%s does not hold %s" % (folder, RIG_FILES[0]))
    folder = maya_path(folder)
    os.environ[VAR] = folder
    try:
        import maya.mel as mel
        mel.eval('putenv "%s" "%s"' % (VAR, folder.replace("\\", "/")))
    except Exception:
        pass
    return folder


def maya_env_path(maya_version="2025"):
    """Maya.env of the current user: <MAYA_APP_DIR or Documents\\maya>\\<version>\\Maya.env."""
    app = os.environ.get("MAYA_APP_DIR") or os.path.join(os.path.expanduser("~"), "Documents", "maya")
    return os.path.join(app, maya_version, "Maya.env")


# Maya.env editing contract (the same as the F4 Toolkit installer's): only the two lines this module
# owns are ever touched, the marker line and the FO4RIG_ROOT line right under it. Every other byte stays
# as it was, line endings (LF, CRLF, mixed) and a missing final newline included. A FO4RIG_ROOT line the
# user wrote (not under the marker) is never replaced or removed. The file is backed up once, before the
# first change, as Maya.env.fo4bak.

def _read_bytes(path):
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def _write_bytes(path, data, original):
    if original is not None and not os.path.exists(path + ".fo4bak"):
        with open(path + ".fo4bak", "wb") as f:
            f.write(original)
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def _value_re():
    # Bytes, like the whole file: \s is ASCII white space, and bytes.splitlines splits only at \n, \r and \r\n.
    return re.compile(br"\s*" + VAR.encode("ascii") + br"\s*=\s*(.*?)\s*$")


def _decode_value(raw):
    """A FO4RIG_ROOT value from Maya.env bytes, as Maya reads it (its code page)."""
    return raw.decode(_maya_encoding(), "replace")


def _env_line(value):
    """The FO4RIG_ROOT line as bytes in the encoding Maya reads Maya.env with. value comes from maya_path, so it
    always encodes. An ASCII folder gives exactly the bytes this module always wrote."""
    return ("%s = %s" % (VAR, value)).encode(_maya_encoding())


def _owned(lines):
    """Index of the FO4RIG_ROOT line right under the marker line, or None. lines: bytes lines."""
    rx = _value_re()
    marker = MARKER.encode("ascii")
    for i, ln in enumerate(lines[:-1]):
        if ln.strip() == marker and rx.match(lines[i + 1]):
            return i + 1
    return None


def maya_env_state(path=None):
    """{"path", "owned": value under the marker or None, "user": value of a FO4RIG_ROOT line the user wrote
    or None}. Values are decoded the way Maya reads them."""
    path = path or maya_env_path()
    lines = (_read_bytes(path) or b"").splitlines(True)
    rx = _value_re()
    owned = _owned(lines)
    user = [_decode_value(rx.match(ln).group(1)) for i, ln in enumerate(lines) if rx.match(ln) and i != owned]
    return {"path": path, "owned": _decode_value(rx.match(lines[owned]).group(1)) if owned is not None else None,
            "user": user[0] if user else None}


def write_maya_env(folder, path=None):
    """Set FO4RIG_ROOT in Maya.env under this module's marker line, keeping every other byte.

    The file is edited as bytes: other lines keep their bytes whatever their encoding, and our line is written in
    Maya's code page. Returns {"path", "state", "value"}. state: "added" (marker and line appended), "updated" (the
    owned line changed in place, its line ending kept), "same" (nothing to do) or "user" (a FO4RIG_ROOT line the
    user wrote is there: left alone, nothing written; "value" is the user's). "value" is what Maya reads: the folder,
    or its 8.3 short path when the code page cannot hold the folder's name (see maya_path). Raises ValueError when
    the folder does not hold the rig and UnrepresentablePath (a ValueError) when Maya cannot read any form of it;
    nothing is written then."""
    folder = os.path.abspath(folder)
    if not is_rig_folder(folder):
        raise ValueError("%s does not hold %s" % (folder, RIG_FILES[0]))
    path = path or maya_env_path()
    data = _read_bytes(path)
    text = data or b""
    lines = text.splitlines(True)
    rx = _value_re()
    owned = _owned(lines)
    users = [i for i, ln in enumerate(lines) if rx.match(ln) and i != owned]
    if users:
        return {"path": path, "state": "user", "value": _decode_value(rx.match(lines[users[0]]).group(1))}
    value = maya_path(folder)
    value_line = _env_line(value)
    if owned is not None:
        body = lines[owned].rstrip(b"\r\n")
        if body == value_line:
            return {"path": path, "state": "same", "value": value}
        lines[owned] = value_line + lines[owned][len(body):]
        _write_bytes(path, b"".join(lines), data)
        return {"path": path, "state": "updated", "value": value}
    nl = b"\r\n" if b"\r\n" in text else (b"\n" if b"\n" in text else b"\r\n")
    marker = MARKER.encode("ascii")
    if text and not text.endswith((b"\n", b"\r")):
        # No final newline: one separator before the marker and none after our line, so that removing
        # our two lines gives the file back byte for byte.
        new = text + nl + marker + nl + value_line
    else:
        new = text + marker + nl + value_line + nl
    _write_bytes(path, new, data)
    return {"path": path, "state": "added", "value": value}


def remove_from_maya_env(path=None):
    """Remove the marker line and the FO4RIG_ROOT line under it, keeping every other byte. A FO4RIG_ROOT
    line the user wrote stays. Returns True when the file changed."""
    path = path or maya_env_path()
    data = _read_bytes(path)
    if data is None:
        return False
    lines = data.splitlines(True)
    owned = _owned(lines)
    if owned is None:
        return False
    last_without_newline = owned == len(lines) - 1 and not lines[owned].endswith((b"\n", b"\r"))
    del lines[owned - 1:owned + 1]
    if last_without_newline and lines:
        # write_maya_env put the separator on the line before the marker; take it off again.
        lines[-1] = lines[-1].rstrip(b"\r\n")
    _write_bytes(path, b"".join(lines), data)
    return True


def rig_references():
    """[(reference node, unresolved path, resolved path or None, loaded)] of the FO4 rig files."""
    import maya.cmds as cmds
    out = []
    for rn in cmds.ls(type="reference"):
        if "sharedReferenceNode" in rn or rn.startswith("_UNKNOWN_REF_NODE_"):
            continue
        try:
            raw = cmds.referenceQuery(rn, filename=True, unresolvedName=True)
        except Exception:
            continue
        if os.path.basename(raw.replace("\\", "/")) not in RIG_FILES and VAR not in raw:
            continue
        try:
            loaded = cmds.referenceQuery(rn, isLoaded=True)
        except Exception:
            loaded = False
        resolved = cmds.referenceQuery(rn, filename=True)
        out.append((rn, raw, resolved if os.path.isfile(resolved) else None, loaded))
    return out


def repair_rig_references(folder=None):
    """Load FO4 rig references that did not resolve, keeping their reference edits (keys on controls,
    set values, space switches): set FO4RIG_ROOT for the session to `folder` (default: the rig folder
    of this module), then load each unloaded rig reference by its own node. A reference that still
    does not resolve (an old bare file name) is pointed at <folder>\\<file name> as a last step, which
    keeps the edits too. The reference keeps its "$FO4RIG_ROOT/<file>" path when the variable route
    works. Both routes use maya_path(folder): a folder whose name has characters outside Maya's code page is
    used through its 8.3 short path, and UnrepresentablePath is raised before anything changes when it has
    none (Maya 2025 cannot open such a path at all). Returns [(node, before, after, loaded)]."""
    import maya.cmds as cmds
    folder = set_for_session(folder)
    report = []
    for rn, raw, resolved, loaded in rig_references():
        if loaded and resolved and os.path.normcase(os.path.dirname(resolved)) == os.path.normcase(folder):
            report.append((rn, raw, resolved, True))
            continue
        base = os.path.basename(raw.replace("\\", "/"))
        # Load through the variable path: it resolves now and the scene keeps "$FO4RIG_ROOT/<file>",
        # so it saves portable. (A plain reload of the node kept failing in Maya 2025: tested.)
        try:
            cmds.file("$%s/%s" % (VAR, base), loadReference=rn, prompt=False)
        except Exception:
            pass
        ok = cmds.referenceQuery(rn, isLoaded=True) and os.path.isfile(cmds.referenceQuery(rn, filename=True))
        if not ok:
            target = os.path.join(folder, os.path.basename(raw.replace("\\", "/"))).replace("\\", "/")
            try:
                cmds.file(target, loadReference=rn, prompt=False)
            except Exception:
                pass
        after = cmds.referenceQuery(rn, filename=True)
        report.append((rn, raw, after, cmds.referenceQuery(rn, isLoaded=True)))
    return report
