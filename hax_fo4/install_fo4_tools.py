#!/usr/bin/env python3
"""Install or remove the Fallout 4 tools in a Maya scripts folder.

    python install_fo4_tools.py status    --scripts <folder>
    python install_fo4_tools.py install   --scripts <folder> [--shelf <shelf file> | --no-shelf]
                                          [--rig <rig folder> | --no-rig] [--maya-env <file>]
                                          [--textures copy|in-place|skip]
    python install_fo4_tools.py uninstall --scripts <folder> [--shelf <shelf file> | --no-shelf] [--purge-backups]

<folder> is the Maya user scripts folder that holds HaxGameExporter.py and
hax_exporter_data, for example C:\\Users\\<you>\\Documents\\maya\\2025\\scripts.
The folder is always given explicitly. Close Maya first, or restart it afterwards.
Inside Maya, drag f4_toolkit\\INSTALL_F4_TOOLKIT.mel into the viewport instead: it runs the
same install for the running Maya and puts the button on the current shelf.

What install does:
  1. Copies the maya_fo4 package (and fo4hkx when it is beside this script) to
     <folder>\\hax_exporter_data\\fo4\\.
  2. Copies the F4 Toolkit to <folder>\\F4_Toolkit\\f4_toolkit\\ and writes the launcher
     <folder>\\f4_toolkit_launcher.py.
  3. Copies Process\\ExportProcess_Fallout4.py to <folder>\\hax_exporter_data\\Process\\.
  4. Applies the per-clip hook patch to HaxGameExporter.py and HaxExporterSettings.py
     (patches\\apply_hax_patch.py, which makes its own timestamped backups beside the files).
  5. Adds an "F4Toolkit" button to a shelf file. Default: prefs\\shelves\\shelf_Custom.mel
     beside the scripts folder, when it exists. Maya must be closed for this step, because
     Maya writes its shelves when it exits.

Install and uninstall are all or nothing. Everything is checked first: the exporter files'
patch state, that every file and folder to be written or moved is writable, and the shelf
file. A problem found there stops the run before anything changes (exit code 2). Then the new
files are staged in a temporary folder, and only after that are old files moved aside and the
new ones put in place; an error on the way undoes every step taken (exit code 1).

Every step is written to an on-disk journal (hax_exporter_data\\fo4_install_journal.jsonl) before
it happens. A run stopped by a hard kill or a power cut leaves the journal, and the next run of
install or uninstall reads it first: a run that had not finished is undone (rolled back), a run
that had finished gets its clean-up done (rolled forward); the output says which. Staging folders
(fo4_staging_<time>_<process id>) left by such a run are removed then too.

FO4 rig 1.3.0: with a rig folder (--rig, or the folder that holds hax_fo4 when the rig is there),
install adds FO4RIG_ROOT to Maya.env beside the scripts folder, under a marker line, keeping every
other byte of the file, and records the folder in hax_exporter_data\\fo4_install_settings.json for
the toolkit. A FO4RIG_ROOT line you wrote yourself is left as it is. Uninstall removes only the
installer's lines (and Maya.env itself when install created it).

Anything install replaces is first moved to
<folder>\\hax_exporter_data\\fo4_backups\\<timestamp>\\. The backups folder is outside the
Process folder on purpose: every ExportProcess_*.py inside Process is loaded as a live process.

The manifest (hax_exporter_data\\fo4\\install_manifest.json) records what this installer owns:
the files it put in place, the backup folders and patch backups it made, and the files it
found and moved aside that it did not write (an older partial install, or files of your own).
Uninstall reverts the patch, takes the shelf button out, moves the installed files to the
backups folder and puts back the files it had moved aside. --purge-backups then deletes only
what the manifest says this installer created. The toolkit's user data folder
(Documents\\maya\\fo4_toolkit: your weapon library and the texture cache) is never touched.
Standard library only. Runs under any Python 3, Maya is not needed.

Exit codes: 0 done, 1 failed and rolled back, 2 refused before any change.
"""
import argparse
import datetime
import glob
import io
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "patches"))
import apply_hax_patch  # noqa: E402

PACKAGES = ("maya_fo4", "fo4hkx", "maya_fo4_pa")      # each one is copied when it is beside this script
PROCESS_FILE = "ExportProcess_Fallout4.py"
TOOLKIT = "f4_toolkit"
TOOLKIT_FOLDER = "F4_Toolkit"
LAUNCHER = "f4_toolkit_launcher.py"
OLD_LAUNCHER = "fo4_hkx_import.py"          # written by the first version of this installer
MANIFEST = "install_manifest.json"
INSTALL_SETTINGS = "fo4_install_settings.json"   # in hax_exporter_data, outside the package: rig folder, texture folder
TEXTURES_REL = os.path.join("maya_fo4", "data", "weapons", "textures")   # the shipped weapon textures (about 1.3 GB)
GUIDE = os.path.join("docs", "F4_Toolkit_Guide.md")
WEAPONS_GUIDE = os.path.join("docs", "F4_Toolkit_Weapons.md")      # the weapon tools guide, when that lane has written it
GUIDE_MANIFEST = os.path.join("f4_toolkit", "guide", "guides.json")   # the guide window's tabs and the files they show


def guide_doc_files():
    """[(path, exists)] of every file the guide window's manifest (f4_toolkit/guide/guides.json) lists, paths from the
    project folder (the folder that holds hax_fo4 and the rig files). [] when there is no manifest or it does not parse."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), GUIDE_MANIFEST), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    project = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out, seen = [], set()
    for tab in data.get("tabs") or []:
        for rel in (tab.get("files") or []) if isinstance(tab, dict) else []:
            path = os.path.normpath(os.path.join(project, str(rel)))
            if path not in seen:
                seen.add(path)
                out.append((path, os.path.isfile(path)))
    return out
ICON = "F4_Toolkit_Icon.png"
SHELF_LABEL = "F4Toolkit"
SHELF_ANNOTATION = "Open the F4 Toolkit: Fallout 4 animation tools for Maya"
SHELF_COMMAND = "import f4_toolkit_launcher\nf4_toolkit_launcher.launch()"

LAUNCHER_TEXT = '''"""Launcher for the F4 Toolkit. Shelf button: import f4_toolkit_launcher; f4_toolkit_launcher.launch()"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LABEL = "%(label)s"
ANNOTATION = "%(annotation)s"


def _path():
    folder = os.path.join(HERE, "%(folder)s")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    return folder


def _mtime():
    try:
        return os.path.getmtime(os.path.abspath(__file__))
    except OSError:
        return None


_MTIME = _mtime()      # this file as it was when Maya loaded it: an install that writes a new one changes it


def _fresh():
    """This module loaded again when its file changed on disk since Maya loaded it (an install wrote a new launcher);
    None when it is current. The shelf command imports the module once per session, so launch() checks this first."""
    if _mtime() != _MTIME:
        import importlib
        return importlib.reload(sys.modules[__name__]) if __name__ in sys.modules else importlib.import_module(__name__)
    return None


def _forget_old_toolkit():
    """A toolkit from before live updates (no f4_toolkit.update_notes) loaded in this Maya while an install has put a newer
    one on disk: close its window and forget its modules, so the import below loads the installed code. The newer
    toolkit decides for itself (f4_toolkit.safe_launch)."""
    old = sys.modules.get("f4_toolkit")
    marker = os.path.join(HERE, "hax_exporter_data", "fo4_update_installed.json")
    if old is None or hasattr(old, "update_notes") or not os.path.isfile(marker):
        return False
    try:
        old.close()
    except Exception:
        pass
    roots = []
    for name in ("f4_toolkit", "maya_fo4", "maya_fo4_pa", "fo4hkx", "fo4_rig_tools"):
        f = getattr(sys.modules.get(name), "__file__", None)
        if f:
            roots.append(os.path.normcase(os.path.dirname(os.path.abspath(f))))
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None) if mod is not None else None
        d = os.path.normcase(os.path.dirname(os.path.abspath(f))) if f else ""
        if name.split(".")[0] in ("f4_toolkit", "maya_fo4", "maya_fo4_pa", "fo4hkx", "fo4_rig_tools") or \
                any(d == r or d.startswith(r + os.sep) for r in roots):
            sys.modules.pop(name, None)
    return True


def _apply_pending():
    """Files an install left as <file>.fo4new because Maya held them: put them in place before the toolkit loads."""
    import json
    data = os.path.join(HERE, "hax_exporter_data")
    path = os.path.join(data, "fo4_pending_replace.json")
    if "f4_toolkit" in sys.modules or not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as fh:
            rows = json.load(fh)
    except Exception:
        return
    left = []
    for row in rows if isinstance(rows, list) else []:
        try:
            if os.path.isfile(row.get("new") or ""):
                os.replace(row["new"], row["target"])
                print("F4 Toolkit: updated %%s (it was in use during the install)" %% row["target"])
        except Exception:
            left.append(row)
    try:
        if left:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(left, fh, indent=1)
        else:
            os.remove(path)
    except Exception:
        pass


def launch():
    """Open the F4 Toolkit window. After an update it loads the new code first (f4_toolkit.safe_launch reloads)."""
    mod = _fresh()
    if mod is not None:
        return mod.launch()
    _apply_pending()
    _path()
    _forget_old_toolkit()
    import f4_toolkit
    return f4_toolkit.safe_launch()


def restore():
    _apply_pending()
    _path()
    import f4_toolkit
    return f4_toolkit.restore()


def icon_path():
    return os.path.join(_path(), "f4_toolkit", "%(icon)s").replace("\\\\", "/")


def remove_shelf_button():
    """Delete F4 Toolkit buttons from every shelf of the running Maya. Returns how many."""
    import maya.cmds as cmds
    import maya.mel as mel
    removed = 0
    top = mel.eval("$f4tmp = $gShelfTopLevel")
    for shelf in cmds.tabLayout(top, query=True, childArray=True) or []:
        for child in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
            try:
                if cmds.shelfButton(child, query=True, label=True) == LABEL:
                    cmds.deleteUI(child)
                    removed += 1
            except Exception:
                continue
    return removed


def add_shelf_button():
    """Put the F4 Toolkit button on the current shelf of the running Maya, replacing an older one."""
    import maya.cmds as cmds
    import maya.mel as mel
    remove_shelf_button()
    top = mel.eval("$f4tmp = $gShelfTopLevel")
    shelf = cmds.tabLayout(top, query=True, selectTab=True)
    image = icon_path() if os.path.isfile(icon_path()) else "pythonFamily.png"
    return cmds.shelfButton(parent=shelf, label=LABEL, annotation=ANNOTATION, image=image, image1=image,
                            command="import f4_toolkit_launcher\\nf4_toolkit_launcher.launch()", sourceType="python", style="iconOnly")
''' % {"label": SHELF_LABEL, "annotation": SHELF_ANNOTATION, "folder": TOOLKIT_FOLDER, "icon": ICON}


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def _paths(scripts):
    data = os.path.join(scripts, "hax_exporter_data")
    return {
        "data": data,
        "fo4": os.path.join(data, "fo4"),
        "process": os.path.join(data, "Process", PROCESS_FILE),
        "toolkit_root": os.path.join(scripts, TOOLKIT_FOLDER),
        "toolkit": os.path.join(scripts, TOOLKIT_FOLDER, TOOLKIT),
        "launcher": os.path.join(scripts, LAUNCHER),
        "old_launcher": os.path.join(scripts, OLD_LAUNCHER),
        "backups": os.path.join(data, "fo4_backups"),
        "manifest": os.path.join(data, "fo4", MANIFEST),
        "settings": os.path.join(data, INSTALL_SETTINGS),
    }


class Refused(SystemExit):
    """A check before any change failed. Nothing was changed. main() returns exit code 2."""


class RolledBack(RuntimeError):
    """A step failed after changes began; every step taken was undone. main() returns exit code 1."""


EXPORTER_BUNDLE = "exporter"      # beside hax_fo4 in a release: the Hax Game Exporter, laid out as in a scripts folder


def exporter_bundle():
    """The folder of the Hax Game Exporter that ships with this release (<release>\\exporter), or "" without one."""
    folder = os.path.join(os.path.dirname(HERE), EXPORTER_BUNDLE)
    return folder if os.path.isfile(os.path.join(folder, "HaxGameExporter.py")) else ""


EXPORTER_FILES = ("HaxGameExporter.py", os.path.join("hax_exporter_data", "Process", "HaxExporterSettings.py"))
EXPORTER_SOURCE = "exporter_source.json"     # beside hax_fo4 in a release: where the exporter's own repository is
EXPORTER_FETCH_MAX = 64 * 1024 * 1024       # bytes; the exporter is a few MB, a wrong address must not fill the disk


def exporter_source():
    """{"zip_url": ..., "subfolder": ..., "page": ...} from <release>\\exporter_source.json, or None without one (the
    development tree, a release that ships its exporter in the folder)."""
    path = os.path.join(os.path.dirname(HERE), EXPORTER_SOURCE)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError):
        return None
    return cfg if isinstance(cfg, dict) and cfg.get("zip_url") else None


def _exporter_wanted(rel):
    """The exporter's files this toolkit needs, out of its whole repository."""
    return rel in ("HaxGameExporter.py", "HaxExporterHelper.py", "hax_exporter_data/Process/HaxExporterSettings.py") or (
        rel.startswith("hax_exporter_data/Resources/") and rel.count("/") == 2)


def refresh_exporter_bundle(out=print, timeout=30):
    """Fetch the current Hax Game Exporter from its own repository into <release>\\exporter, replacing the copy from
    an earlier run. Without a network, or when the download is not what is expected, the earlier copy stays and the
    install goes on with it. Returns True when a new copy was fetched."""
    cfg = exporter_source()
    if not cfg:
        return False
    import urllib.request
    import zipfile
    release = os.path.dirname(HERE)
    folder = os.path.join(release, EXPORTER_BUNDLE)
    tmp = folder + ".fetching"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        req = urllib.request.Request(cfg["zip_url"], headers={"User-Agent": "F4AnimationToolkit-installer"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(EXPORTER_FETCH_MAX + 1)
        if len(data) > EXPORTER_FETCH_MAX:
            raise ValueError("the download is larger than %d MB" % (EXPORTER_FETCH_MAX // (1024 * 1024)))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            tops = {n.split("/", 1)[0] for n in names}
            strip = len(tops) == 1 and all("/" in n for n in names)       # a repository zip has one top folder
            sub = str(cfg.get("subfolder") or "").replace("\\", "/").strip("/")
            count = 0
            for name in names:
                rel = name.split("/", 1)[1] if strip else name
                if sub:
                    if not rel.startswith(sub + "/"):
                        continue
                    rel = rel[len(sub) + 1:]
                if not _exporter_wanted(rel):
                    continue
                parts = rel.split("/")
                if ".." in parts or ":" in rel or rel.startswith("/"):
                    raise ValueError("unsafe path in the download: %s" % name)
                dst = os.path.join(tmp, *parts)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as fh:
                    fh.write(z.read(name))
                count += 1
        if not all(os.path.isfile(os.path.join(tmp, rel)) for rel in EXPORTER_FILES):
            raise ValueError("the download does not hold HaxGameExporter.py and HaxExporterSettings.py")
        for rel in EXPORTER_FILES:
            with open(os.path.join(tmp, rel), "rb") as fh:
                compile(fh.read(), os.path.basename(rel), "exec")          # a page of HTML or a cut-off file stops here
        try:
            apply_hax_patch.prepare(tmp, "apply")
        except apply_hax_patch.PatchError:
            raise ValueError("the exporter there has changed in a way this version of the toolkit does not know; "
                             "update the toolkit")
        if os.path.isdir(folder):                                         # swap, so a locked file cannot leave half a copy
            old = folder + ".old"
            shutil.rmtree(old, ignore_errors=True)
            os.replace(folder, old)
            try:
                os.replace(tmp, folder)
            except OSError:
                os.replace(old, folder)
                raise
            shutil.rmtree(old, ignore_errors=True)
        else:
            os.replace(tmp, folder)
        out("  Hax Game Exporter: fetched the current one from %s (%d files)." % (cfg.get("page") or cfg["zip_url"], count))
        return True
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        out("  Hax Game Exporter: the current one could not be fetched (%s). %s"
            % (e, "Going on with the copy from an earlier run." if exporter_bundle()
               else "There is no earlier copy either: an exporter already in the scripts folder is used, otherwise the "
                    "install stops below."))
        return False


def _same_bytes(a, b):
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def update_exporter(scripts, out=print):
    """An exporter is in the scripts folder, but the Fallout 4 hook does not fit it (an older Hax Game Exporter, such
    as the one in the STALKER 2 toolkit): replace its two patched files with the ones this release ships, each kept
    beside itself as <name>.bak_pre_f4toolkit_<stamp>. Presets, process files and everything else stay. Nothing is
    done when the hook fits, when this release ships no exporter, or when the shipped one would not help.
    Returns [(path, backup)] for undo_exporter."""
    bundle = exporter_bundle()
    if not bundle:
        return []
    try:
        apply_hax_patch.prepare(scripts, "apply")
        return []
    except apply_hax_patch.PatchError:
        pass
    stamp = time.strftime("%Y%m%d_%H%M%S")
    replaced = []
    try:
        for rel in EXPORTER_FILES:
            src, dst = os.path.join(bundle, rel), os.path.join(scripts, rel)
            if not os.path.isfile(src) or not os.path.isfile(dst) or _same_bytes(src, dst):
                continue
            backup = "%s.bak_pre_f4toolkit_%s" % (dst, stamp)
            shutil.copy2(dst, backup)
            replaced.append((dst, backup))
            shutil.copy2(src, dst)
        apply_hax_patch.prepare(scripts, "apply")
        helper_src, helper_dst = os.path.join(bundle, "HaxExporterHelper.py"), os.path.join(scripts, "HaxExporterHelper.py")
        if replaced and os.path.isfile(helper_src) and os.path.isfile(helper_dst) and not _same_bytes(helper_src, helper_dst):
            backup = "%s.bak_pre_f4toolkit_%s" % (helper_dst, stamp)
            shutil.copy2(helper_dst, backup)
            replaced.append((helper_dst, backup))
            shutil.copy2(helper_src, helper_dst)
    except (OSError, apply_hax_patch.PatchError):
        undo_exporter(scripts, [], replaced, out=None)       # the shipped exporter did not help: theirs goes back
        return []
    if replaced:
        out("  Hax Game Exporter: the one in %s is older than this toolkit needs, so its %d patched file(s) were replaced "
            "with the shipped ones. Yours are kept as *.bak_pre_f4toolkit_%s." % (scripts, len(replaced), stamp))
    return replaced


def _copy_missing_exporter_files(scripts):
    """The shipped exporter's files that are not in the scripts folder yet. Returns their relative paths."""
    bundle = exporter_bundle()
    copied = []
    for folder, dirs, files in os.walk(bundle) if bundle else ():
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            src = os.path.join(folder, name)
            rel = os.path.relpath(src, bundle)
            dst = os.path.join(scripts, rel)
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
                copied.append(rel.replace("\\", "/"))
    return copied


def undo_exporter(scripts, copied, replaced, out=print):
    """Take back what bootstrap_exporter and update_exporter did, when the install did not finish."""
    for dst, backup in replaced:
        try:
            shutil.copy2(backup, dst)
            os.remove(backup)
        except OSError:
            pass
    for rel in copied:
        try:
            os.remove(os.path.join(scripts, *rel.split("/")))
        except OSError:
            pass
    for rel in sorted({os.path.dirname(r) for r in copied if os.path.dirname(r)}, key=len, reverse=True):
        folder = os.path.join(scripts, *rel.split("/"))
        while os.path.normpath(folder) != os.path.normpath(scripts):
            try:
                os.rmdir(folder)                              # only when empty
            except OSError:
                break
            folder = os.path.dirname(folder)
    if out and (copied or replaced):
        out("  Hax Game Exporter: the exporter step was undone.")


def bootstrap_exporter(scripts, out=print):
    """On a computer without the Hax Game Exporter: copy the one this release ships into the scripts folder, before
    the install proper. Files that are already there are never replaced here (update_exporter handles an exporter
    the hook does not fit). The scripts folder is made when Maya has not made it yet. Returns the files copied, as
    paths relative to the scripts folder."""
    need = [os.path.join(scripts, rel) for rel in EXPORTER_FILES]
    if all(os.path.isfile(p) for p in need):
        return []
    bundle = exporter_bundle()
    if not bundle:
        return []
    copied = []
    for folder, dirs, files in os.walk(bundle):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            src = os.path.join(folder, name)
            rel = os.path.relpath(src, bundle)
            dst = os.path.join(scripts, rel)
            if os.path.exists(dst):
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(rel.replace("\\", "/"))
    if copied:
        out("  Hax Game Exporter: not found in %s, so the one this toolkit fetched or ships was copied there (%d files). "
            "Uninstall leaves it in place." % (scripts, len(copied)))
    return copied


def _check_scripts(scripts):
    need = [os.path.join(scripts, "HaxGameExporter.py"),
            os.path.join(scripts, "hax_exporter_data", "Process", "HaxExporterSettings.py")]
    missing = [p for p in need if not os.path.isfile(p)]
    if missing:
        src = exporter_source()
        raise Refused("The Hax Game Exporter is not in this scripts folder (missing: %s), and it could not be fetched%s. "
                      "Connect to the internet and run the install again, or put HaxGameExporter.py and its "
                      "hax_exporter_data folder into the scripts folder yourself. Nothing was changed."
                      % (", ".join(missing), " from %s" % (src.get("page") or src["zip_url"]) if src else
                         " (this copy of the toolkit names no place to fetch it from)"))


def _rel(path, scripts):
    return os.path.relpath(path, scripts).replace("\\", "/")


def _abs(rel, scripts):
    return os.path.join(scripts, *rel.split("/"))


def _read_manifest(path):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r") as fh:
            m = json.load(fh)
        return m if isinstance(m, dict) else None
    except Exception:
        return None


def _owned_set(manifest):
    """Relative paths the previous install owns: version 2 'owned', version 1 'files' (written by this installer too)."""
    if not manifest:
        return set()
    items = manifest.get("owned") or manifest.get("files") or []
    out = set(str(x).replace("\\", "/") for x in items)
    out.add(_rel_manifest())
    return out


def _rel_manifest():
    return "hax_exporter_data/fo4/" + MANIFEST


PROBE_PREFIX = ".fo4_write_probe_"


def _probe_dir_writable(folder):
    """True when a file can be created and removed in folder (or in its first existing parent).

    The probe file is removed again in any case, with a few tries (a virus scanner can hold a new
    file for a moment); stale probes of earlier runs are removed by _clean_debris."""
    while folder and not os.path.isdir(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            return False
        folder = parent
    probe = os.path.join(folder, "%s%d" % (PROBE_PREFIX, os.getpid()))
    ok = False
    try:
        with open(probe, "w") as fh:
            fh.write("x")
        ok = True
    except OSError:
        ok = False
    finally:
        for attempt in range(5):
            try:
                if os.path.exists(probe):
                    os.remove(probe)
                break
            except OSError:
                time.sleep(0.05 * (attempt + 1))
    return ok and not os.path.exists(probe)


def _read_only_files(path):
    """Files under path (or path itself) that carry the read-only flag."""
    out = []
    if os.path.isfile(path):
        return [path] if not apply_hax_patch.file_is_writable(path) else []
    for folder, _dirs, files in os.walk(path):
        for f in files:
            full = os.path.join(folder, f)
            if not apply_hax_patch.file_is_writable(full):
                out.append(full)
    return out


JOURNAL = "fo4_install_journal.jsonl"     # in hax_exporter_data, beside the package folder (never inside it)
JOURNAL_VERSION = 1
LOCK = "fo4_install.lock"                 # in hax_exporter_data while a run works; an OS lock, released if the run dies
LOCK_OFFSET = 1 << 30
STAGING_PREFIX = "fo4_staging_"
# Live update: a Maya that has the toolkit loaded writes hax_exporter_data\fo4_sessions\<pid>.json (maya_fo4.session);
# the installer then updates without asking for Maya to close, drops fo4_update_installed.json for the toolkit's Reload
# note, and parks a file it cannot replace as <file>.fo4new in fo4_pending_replace.json for the launcher's next start.
SESSIONS = "fo4_sessions"
UPDATE_MARKER = "fo4_update_installed.json"
PENDING = "fo4_pending_replace.json"
LIVE_WAIT = 300                 # seconds the installer waits for an import or export in a running Maya to end
RENAME_TRIES = 20               # a file or folder another process holds: tries, a quarter second apart
STEP_ARITY = {"move": 2, "created": 1, "tree": 1, "dir": 1, "replaced": 2}
FINISH_LISTS = ("remove", "purge", "empty_dirs", "kept")
LEDGER_LISTS = ("backups_owned", "patch_backups", "created_dirs", "returned", "created_files", "clear")


class JournalError(ValueError):
    """The journal cannot be trusted (wrong shape, unknown version, a path outside the install targets)."""


def _journal_path(p):
    return os.path.join(p["data"], JOURNAL)


def _lock_path(p):
    return os.path.join(p["data"], LOCK)


def _process_started(pid):
    """Creation time of a running process (an int that is stable for its life), or None when it does not run."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                code = wintypes.DWORD()
                k32.GetExitCodeProcess(handle, ctypes.byref(code))
                if code.value != 259:                          # STILL_ACTIVE
                    return None
                times = [wintypes.FILETIME() for _ in range(4)]
                if not k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                    return None
                return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return None
    try:
        with open("/proc/%d/stat" % pid) as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[19])
    except Exception:
        return None


def _pid_alive(pid):
    """True when a process with this id runs (never a signal on Windows)."""
    return _process_started(pid) is not None and int(pid) != os.getpid()


def live_sessions(scripts, clean=True):
    """The Mayas that have this scripts folder's toolkit loaded now: [{"pid", "busy", "shelf_button", ...}] from
    hax_exporter_data\fo4_sessions. A file whose process is gone is ignored (and removed when clean)."""
    folder = os.path.join(_paths(scripts)["data"], SESSIONS)
    out = []
    if not os.path.isdir(folder):
        return out
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                rec = json.load(fh)
            pid = int(rec.get("pid"))
        except (OSError, ValueError, TypeError):
            continue
        if _pid_alive(pid):
            rec["file"] = path
            out.append(rec)
        elif clean:
            try:
                os.remove(path)
            except OSError:
                pass
    return out


def _wait_until_idle(scripts, out, wait):
    """Wait while a running Maya imports or exports (its session says busy). Returns the live sessions; raises Refused
    when one is still busy after `wait` seconds: code is never swapped under a running operation."""
    end = time.time() + max(0, wait)
    said = False
    while True:
        sessions = live_sessions(scripts)
        busy = [s for s in sessions if s.get("busy")]
        if not busy:
            return sessions
        if time.time() >= end:
            raise Refused("Maya (process %s) is running an %s with the toolkit; the install waited %d s and did not start. Run it "
                          "again when the %s has finished. Nothing was changed." % (busy[0].get("pid"), busy[0].get("busy"), wait,
                                                                                    busy[0].get("busy")))
        if not said:
            out("Waiting: Maya (process %s) is running an %s with the toolkit; the install starts when it has finished."
                % (busy[0].get("pid"), busy[0].get("busy")))
            said = True
        time.sleep(0.5)


def _rename_retry(src, dst, tries=RENAME_TRIES):
    """os.rename with a short retry for a file or folder another process holds for a moment. True when renamed."""
    for i in range(tries):
        try:
            os.rename(src, dst)
            return True
        except OSError:
            if i == tries - 1:
                return False
            time.sleep(0.25)
    return False


def _movable(path):
    """True when path (a file or folder) can be renamed now, so it can be moved aside: renamed and put back at once."""
    probe = path + ".fo4probe"
    if not _rename_retry(path, probe):
        return False
    if not _rename_retry(probe, path):
        raise OSError("%s was renamed to %s and could not be renamed back" % (path, probe))
    return True


def _source_version():
    """__version__ of the f4_toolkit beside this installer, or None."""
    try:
        with open(os.path.join(HERE, TOOLKIT, "__init__.py"), "r", encoding="utf-8") as fh:
            import re
            m = re.search(r'__version__\s*=\s*"([^"]+)"', fh.read())
            return m.group(1) if m else None
    except OSError:
        return None


def _live_replace_tree(tx, src, dst, backup_root, scripts, out, pending):
    """Put the staged folder src in place of dst file by file, for a folder Maya holds a file of (it cannot be moved
    aside whole). Each replaced file is journalled with its backup (undo puts it back); a file that cannot be replaced
    gets its new bytes beside it as <file>.fo4new (journalled as created) and goes into `pending`, for the launcher at
    the next start. Files of dst that the new tree no longer has stay. Returns (replaced, added, parked)."""
    replaced = added = parked = 0
    for root, _dirs, files in os.walk(src):
        for f in files:
            new = os.path.join(root, f)
            rel = os.path.relpath(new, src)
            target = os.path.join(dst, rel)
            if os.path.exists(target):
                undo = os.path.join(backup_root, os.path.relpath(target, scripts))
                tx.created(undo)
                os.makedirs(os.path.dirname(undo), exist_ok=True)
                shutil.copy2(target, undo)
                tx.replaced(target, undo)
                done = False
                for i in range(RENAME_TRIES):
                    try:
                        os.replace(new, target)
                        done = True
                        break
                    except OSError:
                        time.sleep(0.25)
                if done:
                    replaced += 1
                else:
                    park = target + ".fo4new"
                    tx.created(park)
                    shutil.copy2(new, park)
                    pending.append({"target": target, "new": park})
                    parked += 1
                    out("  in use, replaced at the next start of Maya: %s" % os.path.relpath(target, scripts))
            else:
                tx.made_dir(os.path.dirname(target))
                tx.created(target)
                os.replace(new, target)
                added += 1
    return replaced, added, parked


def _force_remove(path):
    """Remove a file, clearing its read-only flag when that is what stops it. Returns True when it is gone."""
    import stat
    for attempt in range(3):
        try:
            if os.path.exists(path):
                os.remove(path)
            return True
        except PermissionError:
            try:
                os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
        except OSError:
            pass
        time.sleep(0.05)
    return not os.path.exists(path)


class _Lock(object):
    """One run at a time per scripts folder: hax_exporter_data\\fo4_install.lock, locked by the operating system
    (msvcrt on Windows, flock elsewhere). The OS drops the lock when the process ends in any way, a hard kill
    included, so a stale file never blocks and a reused process id plays no part. The file names the holder
    (process id and start time) for the message a second run gives; it is deleted at the end of the run."""

    def __init__(self, p, out):
        self.path = _lock_path(p)
        self.out = out
        self.fh = None

    def acquire(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        try:
            fh = open(self.path, "a+")
        except OSError as e:
            raise Refused("The installer lock %s cannot be opened (%s). Nothing was changed." % (self.path, e))
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(LOCK_OFFSET)          # a byte far past the text, so a second run can still read who holds it
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            holder = ""
            try:
                fh.seek(0)
                info = json.loads(fh.read() or "{}")
                holder = " (process %s)" % info.get("pid")
            except Exception:
                pass
            fh.close()
            raise Refused("Another run of this installer%s is working on this scripts folder. Wait for it to end and run "
                          "again. Nothing was changed." % holder)
        try:
            fh.seek(0)
            fh.truncate()
            fh.write(json.dumps({"pid": os.getpid(), "started": _process_started(os.getpid()),
                                       "program": "install_fo4_tools"}))
            fh.flush()
        except OSError:
            pass
        self.fh = fh

    def release(self):
        if self.fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self.fh.seek(LOCK_OFFSET)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            self.fh.close()
        except OSError:
            pass
        self.fh = None
        _force_remove(self.path)       # another run may have it open already; then it stays and that run removes it


class _Journal(object):
    """Write-ahead journal of the steps one install or uninstall takes, on disk.

    Every step is written to hax_exporter_data\\fo4_install_journal.jsonl (flushed to disk) before it
    happens, with what is needed to undo it whether or not it finished: a hard kill at any point
    leaves a journal the next run reads first (recover). Until the "commit" line the run is undone
    step by step, newest first; after it the run is finished (clean-up only). The journal is removed
    when the run is finished and cleaned up. Runs hold the installer lock (_Lock), so one journal is
    written at a time."""

    def __init__(self, path, out, header):
        self.path = path
        self.out = out
        self.steps = []
        self.committed = False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            _force_remove(path)
        self._fh = open(path, "x", encoding="utf-8")
        self._write(dict(header, op="begin", pid=os.getpid(), version=JOURNAL_VERSION))

    def _write(self, rec):
        self._fh.write(json.dumps(rec) + "\n")
        self._fh.flush()
        try:
            os.fsync(self._fh.fileno())
        except OSError:
            pass

    def _intent(self, *step):
        self._write({"op": step[0], "args": list(step[1:])})
        self.steps.append(step)

    # steps
    def move(self, src, dst):
        self._intent("move", src, dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)

    def made_dir(self, path):
        if not os.path.isdir(path):
            self._intent("dir", path)
            os.makedirs(path)

    def created(self, path):
        """Call before creating path (a file or a folder this run makes)."""
        self._intent("created", path)

    def tree(self, path):
        """Call before files go below path: on undo the folder goes when no file is left in it."""
        self._intent("tree", path)

    def replaced(self, path, backup):
        """Call after backup holds path's old bytes and before path is replaced."""
        self._intent("replaced", path, backup)

    def replace_file(self, path, new_bytes, undo):
        """Replace path's bytes (or create the file) with an undo copy, atomically."""
        if os.path.exists(path):
            self.created(undo)
            os.makedirs(os.path.dirname(undo), exist_ok=True)
            shutil.copy2(path, undo)
            self.replaced(path, undo)
        else:
            self.created(path)
        tmp = path + ".fo4tmp"
        self.created(tmp)
        with open(tmp, "wb") as fh:
            fh.write(new_bytes)
        os.replace(tmp, path)

    def intent(self, kind, *args):
        """For apply_hax_patch.commit(intent=...)."""
        self._intent(kind, *args)

    def commit(self, finish):
        """The run is done: from here a recovery finishes it instead of undoing it. finish: what is left to
        clean up ({"remove": [paths], "ledger": {...}})."""
        self._write({"op": "commit", "finish": finish})
        self.committed = True

    def close(self, delete):
        """Close the journal; delete it when the run is finished and clean. Never raises: a journal that cannot be
        deleted is only read again by the next run (a committed one is finished again, which changes nothing)."""
        try:
            self._fh.close()
        except Exception:
            pass
        if delete:
            if _force_remove(self.path):
                return True
            self.out("  WARNING: could not delete %s; the next run of the installer reads and removes it" % self.path)
        return False

    def undo(self):
        failed = _undo_steps(self.steps)
        self.steps = []
        return failed


def _undo_steps(steps):
    """Undo journal steps newest first. Each undo looks at the files as they are, so it is right whether the
    step finished, half finished (a move that copied part of a folder) or never started. Steps read from a
    journal file are checked first (_check_journal)."""
    failed = []
    for step in reversed(steps):
        kind, args = step[0], list(step[1:])
        try:
            if kind == "move":
                src, dst = args
                if os.path.exists(dst) and os.path.exists(src):
                    _remove(dst)                 # an unfinished copying move: the source is still whole
                elif os.path.exists(dst):
                    os.makedirs(os.path.dirname(src), exist_ok=True)
                    shutil.move(dst, src)
            elif kind == "created":
                if os.path.exists(args[0]) or os.path.islink(args[0]):
                    _remove(args[0])
            elif kind == "replaced":
                path, backup = args
                if os.path.exists(backup):
                    tmp = path + ".fo4undo"
                    shutil.copy2(backup, tmp)
                    os.replace(tmp, path)
                    os.remove(backup)
            elif kind == "dir":
                if os.path.isdir(args[0]) and not os.listdir(args[0]):
                    os.rmdir(args[0])
            elif kind == "tree":
                if os.path.isdir(args[0]) and not any(files for _r, _d, files in os.walk(args[0])):
                    shutil.rmtree(_long(args[0]))
        except Exception as e:
            failed.append("%s %s (%s)" % (kind, args[0] if args else "", e))
    return failed


def _is_str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _valid_record(rec, seen_begin, seen_commit):
    """None when rec is a well formed journal record in this place, else the reason."""
    if not isinstance(rec, dict) or not isinstance(rec.get("op"), str):
        return "not a record (an object with an op)"
    op = rec["op"]
    if op == "begin":
        if seen_begin:
            return "a second begin line"
        if rec.get("version", JOURNAL_VERSION) != JOURNAL_VERSION:
            return "journal version %r, this installer reads version %d" % (rec.get("version"), JOURNAL_VERSION)
        if rec.get("action") not in ("install", "uninstall") or not isinstance(rec.get("pid"), int):
            return "a begin line without its action and process id"
        return None
    if not seen_begin:
        return "a %s line before the begin line" % op
    if seen_commit:
        return "a %s line after the commit line" % op
    if op == "commit":
        fin = rec.get("finish")
        if not isinstance(fin, dict) or any(k not in FINISH_LISTS + ("ledger",) for k in fin):
            return "a commit line of the wrong shape"
        if any(k in fin and not _is_str_list(fin[k]) for k in FINISH_LISTS):
            return "a commit line of the wrong shape"
        led = fin.get("ledger")
        if led is not None and (not isinstance(led, dict) or any(k not in LEDGER_LISTS or not _is_str_list(v)
                                                                 for k, v in led.items() if v is not None)):
            return "a commit line with a ledger of the wrong shape"
        return None
    if op not in STEP_ARITY:
        return "an unknown step %r" % op
    args = rec.get("args")
    if not _is_str_list(args) or len(args) != STEP_ARITY[op]:
        return "a %s step with the wrong arguments" % op
    return None


def _read_journal(path):
    """(header, steps, finish or None) from a journal file. Raises JournalError for a journal that cannot be
    trusted. A bad last line is a torn write (a kill while writing it): its step had not started and it is
    ignored. Any other bad line (not JSON in the middle, valid JSON of the wrong shape anywhere, an unknown
    version, a misplaced line) is an error."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = [ln for ln in fh.read().split("\n") if ln.strip()]
    except OSError as e:
        raise JournalError("it cannot be read (%s)" % e)
    header, steps, finish = None, [], None
    for i, line in enumerate(lines):
        try:
            rec = json.loads(line)
        except ValueError:
            if i == len(lines) - 1:
                break                                   # torn last line: a kill while it was written
            raise JournalError("line %d: not JSON" % (i + 1))
        why = _valid_record(rec, header is not None, finish is not None)
        if why:
            raise JournalError("line %d: %s" % (i + 1, why))
        if rec["op"] == "begin":
            header = rec
        elif rec["op"] == "commit":
            finish = rec["finish"]
        else:
            steps.append([rec["op"]] + rec["args"])
    if header is None and (steps or finish is not None):
        raise JournalError("no begin line")
    return header, steps, finish


def install_targets(scripts, env_paths=(), shelf_files=()):
    """(folders, files) a journal may touch: the scripts folder (backups and staging live in it), the shelf
    folders, and the Maya.env files with their temporary siblings."""
    folders = [scripts] + [os.path.dirname(s) for s in shelf_files if s]
    files = []
    for e in env_paths:
        if e:
            files += [e, e + ".fo4tmp", e + ".fo4undo"]
    return folders, files


def _inside(path, folders, files):
    """True when path is one of files or lies strictly inside one of folders, after resolving symbolic links and
    junctions; a relative path or one with '..' is never inside."""
    if not isinstance(path, str) or not path or not os.path.isabs(path):
        return False
    if ".." in re.split(r"[\\/]+", path):
        return False
    real = os.path.normcase(os.path.realpath(path))
    for f in files:
        if real == os.path.normcase(os.path.realpath(f)):
            return True
    for d in folders:
        root = os.path.normcase(os.path.realpath(d)).rstrip("\\/")
        if real.startswith(root + os.sep):
            return True
    return False


def _check_journal(steps, finish, folders, files):
    """Raise JournalError when a step or the clean-up names a path outside the install targets."""
    paths = [a for step in steps for a in step[1:]]
    for key in FINISH_LISTS:
        if key != "kept":
            paths += list((finish or {}).get(key) or [])
    for path in paths:
        if not _inside(path, folders, files):
            raise JournalError("it names a path outside the install targets: %s" % path)


def _finish(p, scripts, finish, out, folders=None, files=()):
    """Clean-up after a finished run (also when a recovery completes one): remove what is listed and add the
    ledger entries. A path outside the install targets is never touched. Never raises. Returns what could not
    be removed."""
    folders = folders if folders is not None else [scripts]
    left = []

    def ok(path):
        if _inside(path, folders, files):
            return True
        left.append("%s (outside the install targets, left alone)" % path)
        return False
    for path in finish.get("remove") or []:
        if not ok(path):
            continue
        for attempt in range(3):
            try:
                if os.path.exists(path):
                    _remove(path)
                break
            except Exception as e:
                if attempt == 2:
                    left.append("%s (%s)" % (path, e))
                time.sleep(0.05)
    led = finish.get("ledger")
    if led:
        try:
            _ledger_add(p, scripts, led.get("backups_owned") or [], led.get("patch_backups") or [], led.get("created_dirs") or [],
                        out, returned=led.get("returned"), created_files=led.get("created_files"), clear=led.get("clear"))
        except Exception as e:
            left.append("ledger (%s)" % e)
    for path in finish.get("purge") or []:
        if not ok(path):
            continue
        try:
            if os.path.exists(path):
                _remove(path)
        except Exception as e:
            left.append("%s (%s)" % (path, e))
    try:
        _remove_empty_dirs(sorted([d for d in finish.get("empty_dirs") or [] if _inside(d, folders, files)], key=len, reverse=True))
    except Exception:
        pass
    return left


def _clean_debris(p, scripts, out, extra_folders=()):
    """Remove leftovers of earlier runs that no journal claims: staging folders and write probes (also in the
    Maya.env and shelf folders, which the probe checks too)."""
    for path in glob.glob(os.path.join(p["data"], STAGING_PREFIX + "*")):
        try:
            _remove(path)
            out("  removed %s, left by an earlier run that was stopped" % _rel(path, scripts))
        except Exception as e:
            out("  WARNING: could not remove %s (%s)" % (path, e))
    for folder in (p["data"], os.path.dirname(p["process"]), scripts, p["fo4"], p["toolkit_root"]) + tuple(f for f in extra_folders if f):
        for path in glob.glob(os.path.join(folder, PROBE_PREFIX + "*")):
            try:
                os.remove(path)
            except OSError:
                pass


def recover(scripts, out=print, env_paths=None, shelf_files=None, discard=False):
    """Bring the scripts folder to a consistent state after a run that was stopped (a hard kill or a crash).
    The caller holds the installer lock (install and uninstall take it), so a journal is never a live run's.

    Reads the journal: a run that had not committed is undone (rolled back to the state before it), a run
    that had committed has its clean-up finished (rolled forward). Every line is checked first: a journal of
    the wrong shape or version, or one naming a path outside the install targets (the scripts folder, the
    Maya.env files, the shelf folders), is refused with nothing changed; discard=True (--discard-journal)
    deletes such a journal without acting on it. Then stale staging folders and write probes go. Returns
    "rolled back", "rolled forward", "discarded" or None (nothing to recover). Raises Refused when the journal
    is refused or the undo itself fails (the journal stays for the next try)."""
    p = _paths(scripts)
    path = _journal_path(p)
    env_paths = [default_maya_env(scripts)] if env_paths is None else list(env_paths)
    if shelf_files is None:
        shelf_files = [default_shelf_file(scripts)]
    folders, files = install_targets(scripts, env_paths, shelf_files)
    debris = [os.path.dirname(e) for e in env_paths if e] + [os.path.dirname(s) for s in shelf_files if s]
    if not os.path.exists(path):
        _clean_debris(p, scripts, out, debris)
        return None
    if discard:
        if not _force_remove(path):
            raise Refused("The journal %s cannot be deleted (held by another program?). Nothing was changed." % path)
        out("Recovery: the journal was discarded without acting on it (--discard-journal). Check the scripts folder; "
            "a reinstall puts the tools in place again.")
        _clean_debris(p, scripts, out, debris)
        return "discarded"
    try:
        header, steps, finish = _read_journal(path)
        _check_journal(steps, finish, folders, files)
    except JournalError as e:
        raise Refused("The installer journal %s from an interrupted run cannot be trusted: %s. Nothing was changed. If "
                      "you did not edit it, run the same command again with --discard-journal: the journal is deleted "
                      "without acting on it, then check the scripts folder or reinstall." % (path, e))
    what = "%s of %s (process %s)" % ((header or {}).get("action", "a run"), (header or {}).get("stamp", "?"),
                                      (header or {}).get("pid", "?"))
    if header is None:
        state = None                                      # only a torn begin line: nothing had started
    elif finish is not None:
        left = _finish(p, scripts, finish, out, folders, files)
        state = "rolled forward"
        out("Recovery: the interrupted %s had finished; its clean-up is done now (rolled forward)." % what)
        if left:
            out("  WARNING: could not remove: %s" % "; ".join(left))
    else:
        failed = _undo_steps(steps)
        if failed:
            raise Refused("Recovery of the interrupted %s failed on: %s. The journal %s is kept; close the programs that "
                          "hold these files and run again." % (what, "; ".join(failed), path))
        state = "rolled back"
        out("Recovery: the interrupted %s was undone; the scripts folder is as it was before it (rolled back)." % what)
    if not _force_remove(path):
        raise Refused("Recovery is done (%s), but the journal %s cannot be deleted (held by another program?). Close "
                      "that program and run again; the journal then describes a finished recovery." % (state, path))
    _clean_debris(p, scripts, out, debris)
    return state


def _long(path):
    """The path in Windows' extended form, so folders deeper than 260 characters can be removed."""
    path = os.path.abspath(path)
    if os.name == "nt" and not path.startswith("\\\\?\\"):
        return "\\\\?\\" + path
    return path


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(_long(path))
    elif os.path.exists(path):
        os.remove(_long(path))


def _remove_empty_dirs(paths):
    for d in paths:
        try:
            if os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
        except OSError:
            pass


def _move_to_backup(path, backup_root, scripts, out, tx=None):
    if not os.path.exists(path):
        return None
    rel = os.path.relpath(path, scripts)
    dest = os.path.join(backup_root, rel)
    if tx is not None:
        tx.move(path, dest)
    else:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(path, dest)
    out("  backed up %s -> %s" % (rel, os.path.relpath(dest, scripts)))
    return dest


def _copy_tree(src, dst, skip_textures=False):
    """Copy a folder without caches. skip_textures leaves out maya_fo4's data/weapons/textures (handled on its own)."""
    base = shutil.ignore_patterns("__pycache__", "*.pyc")
    tex = os.path.normcase(os.path.join(os.path.abspath(src), "data", "weapons"))

    def ignore(folder, names):
        out = set(base(folder, names))
        if skip_textures and os.path.normcase(os.path.abspath(folder)) == tex and "textures" in names:
            out.add("textures")
        return out
    shutil.copytree(src, dst, ignore=ignore)
    return sum(len(files) for _r, _d, files in os.walk(dst))


def _tree_stat(folder):
    """{relative path: (size, modification time)} of the files below folder: equal for two copies made by copy2."""
    out = {}
    for root, _dirs, files in os.walk(folder):
        for f in files:
            full = os.path.join(root, f)
            st = os.stat(full)
            out[os.path.relpath(full, folder).replace("\\", "/")] = (st.st_size, int(st.st_mtime))
    return out


def _unique(path):
    """path, or path_2, path_3 ... when it exists (two runs in the same second)."""
    out, n = path, 2
    while os.path.exists(out):
        out = "%s_%d" % (path, n)
        n += 1
    return out


# --------------------------------------------------------------------------- shelf file

def default_shelf_file(scripts):
    """prefs\\shelves\\shelf_Custom.mel beside the scripts folder, or None when it does not exist."""
    path = os.path.join(os.path.dirname(os.path.abspath(scripts)), "prefs", "shelves", "shelf_Custom.mel")
    return path if os.path.isfile(path) else None


def _shelf_block(scripts, newline):
    icon = os.path.join(scripts, TOOLKIT_FOLDER, TOOLKIT, ICON).replace("\\", "/")
    command = SHELF_COMMAND.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    lines = [
        "    shelfButton",
        "        -enableCommandRepeat 1",
        "        -flexibleWidthType 3",
        "        -flexibleWidthValue 32",
        "        -enable 1",
        "        -width 35",
        "        -height 34",
        "        -manage 1",
        "        -visible 1",
        "        -preventOverride 0",
        '        -annotation "%s" ' % SHELF_ANNOTATION,
        "        -enableBackground 0",
        "        -backgroundColor 0 0 0 ",
        "        -highlightColor 0.321569 0.521569 0.65098 ",
        '        -align "center" ',
        '        -label "%s" ' % SHELF_LABEL,
        "        -labelOffset 0",
        "        -rotation 0",
        "        -flipX 0",
        "        -flipY 0",
        "        -useAlpha 1",
        "        -overlayLabelColor 0.8 0.8 0.8 ",
        "        -overlayLabelBackColor 0 0 0 0.5 ",
        '        -image "%s" ' % icon,
        '        -image1 "%s" ' % icon,
        '        -style "iconOnly" ',
        "        -marginWidth 0",
        "        -marginHeight 1",
        '        -command "%s" ' % command,
        '        -sourceType "python" ',
        "        -commandRepeatable 1",
        "        -flat 1",
        "    ;",
    ]
    return newline.join(lines) + newline


def _read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        return fh.read()


OWN_SHELF = "shelf_F4Toolkit.mel"      # a shelf of our own, for a Maya that has no shelf files yet


def own_shelf_file(scripts):
    return os.path.join(os.path.dirname(os.path.abspath(scripts)), "prefs", "shelves", OWN_SHELF)


def write_own_shelf(scripts, out=print):
    """A Maya user folder that has no shelf_Custom.mel (Maya has not been started and closed yet): write a shelf of our
    own, F4Toolkit, that holds the button. Maya reads every shelf file in prefs\\shelves when it starts for the first
    time. Does nothing when shelf_Custom.mel exists (the install put the button there) or our shelf is already there.
    Returns the file written, or None."""
    if default_shelf_file(scripts):
        return None
    path = own_shelf_file(scripts)
    if os.path.isfile(path):
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = ("global proc shelf_F4Toolkit () {\n    global string $gBuffStr;\n    global string $gBuffStr0;\n"
            "    global string $gBuffStr1;\n\n" + _shelf_block(scripts, "\n") + "\n}\n")
    _write_text(path, text)
    out("  shelf: this Maya has no shelf files yet, so the %s button is on a shelf of its own (%s)" % (SHELF_LABEL, path))
    return path


def remove_own_shelf(scripts, out=print):
    """Remove the shelf write_own_shelf made, when it still holds nothing but our button."""
    path = own_shelf_file(scripts)
    if not os.path.isfile(path):
        return False
    text = _read_text(path)
    if text.count("shelfButton") != 1 or ('-label "%s"' % SHELF_LABEL) not in text:
        out("  shelf: %s holds other buttons now, left alone" % path)
        return False
    os.remove(path)
    out("  shelf: removed %s" % path)
    return True


def _write_text(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        fh.write(text)


def _strip_shelf_button(text):
    """Remove every shelfButton block whose label is ours. Returns (text, count)."""
    count = 0
    marker = '-label "%s"' % SHELF_LABEL
    while True:
        at = text.find(marker)
        if at < 0:
            return text, count
        start = text.rfind("shelfButton", 0, at)
        if start < 0:
            return text, count
        start = text.rfind("\n", 0, start) + 1
        end = at
        while True:
            line_end = text.find("\n", end)
            if line_end < 0:
                line_end = len(text)
            line_start = text.rfind("\n", 0, line_end) + 1
            if text[line_start:line_end].strip() == ";":
                end = min(len(text), line_end + 1)
                break
            if line_end >= len(text):
                return text, count
            end = line_end + 1
        text = text[:start] + text[end:]
        count += 1


def add_shelf_button(shelf_file, scripts, out=print):
    """Append the button to a shelf .mel file. A button from an earlier install is replaced."""
    text = _read_text(shelf_file)
    newline = "\r\n" if "\r\n" in text else "\n"
    text, removed = _strip_shelf_button(text)
    close = text.rfind("}")
    if close < 0:
        out("  shelf: %s has no closing brace, left alone" % shelf_file)
        return False
    block = _shelf_block(scripts, newline)
    if not text[:close].endswith("\n"):
        block = newline + block
    _write_text(shelf_file, text[:close] + block + text[close:])
    out("  shelf: %s the %s button in %s" % ("replaced" if removed else "added", SHELF_LABEL, shelf_file))
    return True


def remove_shelf_button(shelf_file, out=print):
    text = _read_text(shelf_file)
    stripped, removed = _strip_shelf_button(text)
    if removed:
        _write_text(shelf_file, stripped)
    out("  shelf: removed %d %s button(s) from %s" % (removed, SHELF_LABEL, shelf_file))
    return removed


# --------------------------------------------------------------------------- actions

def status(scripts, out=print, shelf=None):
    _check_scripts(scripts)
    p = _paths(scripts)
    out("scripts folder: %s" % scripts)
    for name in PACKAGES:
        d = os.path.join(p["fo4"], name)
        out("  package %-9s %s" % (name, "installed" if os.path.isdir(d) else "not installed"))
    out("  F4 Toolkit        %s" % ("installed" if os.path.isdir(p["toolkit"]) else "not installed"))
    out("  toolkit launcher  %s" % ("installed" if os.path.isfile(p["launcher"]) else "not installed"))
    out("  process file      %s" % ("installed" if os.path.isfile(p["process"]) else "not installed"))
    shelf = shelf or default_shelf_file(scripts)
    if shelf and os.path.isfile(shelf):
        out("  shelf button      %s in %s" % ("present" if ('-label "%s"' % SHELF_LABEL) in _read_text(shelf) else "absent", shelf))
    patch = apply_hax_patch.status(scripts, out=lambda line: out("  patch  " + line))
    m = _read_manifest(p["manifest"])
    if m:
        out("  installed %s from %s" % (m.get("installed"), m.get("source")))
        if m.get("form"):
            out("  form: %s, %s files, %.1f MB" % (m["form"], m.get("installed_files", "?"), (m.get("installed_bytes") or 0) / 1048576.0))
        if m.get("preexisting"):
            out("  files found at install and kept aside: %s" % ", ".join(e["path"] for e in m["preexisting"]))
    return patch


def _resolve_shelf(scripts, shelf):
    """(shelf file or None, note). shelf: "auto", a path or None. Raises Refused for a named file that does not exist."""
    if shelf == "auto":
        f = default_shelf_file(scripts)
        return f, None if f else "  shelf: no shelf file given or found. In Maya run: import f4_toolkit_launcher; f4_toolkit_launcher.add_shelf_button()"
    if shelf:
        if not os.path.isfile(shelf):
            raise Refused("The shelf file %s does not exist. Nothing was changed. Give an existing shelf file, or --no-shelf." % shelf)
        return shelf, None
    return None, None


def _render(path):
    with open(path, "rb") as fh:
        return fh.read()


def _ledger_path(p):
    return os.path.join(p["backups"], "fo4_ownership.json")


def _ledger_read(p):
    """What earlier runs of this installer created (backup folders, patch backups, folders), for --purge-backups."""
    out = {"backups_owned": [], "patch_backups": [], "created_dirs": [], "returned": [], "created_files": []}
    try:
        with open(_ledger_path(p), "r") as fh:
            data = json.load(fh)
        for k in out:
            out[k] = [str(x) for x in data.get(k) or []]
    except Exception:
        pass
    return out


def _ledger_add(p, scripts, backups_owned, patch_backups, created_dirs, out, returned=None, created_files=None, clear=None):
    """Add to the ledger. returned: files an uninstall put back (an older install's), which a later uninstall
    without a manifest leaves alone. created_files: files outside the scripts folder this installer made
    (Maya.env when it had none). clear: keys to empty first (a new install clears "returned")."""
    data = _ledger_read(p)
    for key in clear or ():
        data[key] = []
    for key, items in (("backups_owned", backups_owned), ("patch_backups", patch_backups), ("created_dirs", created_dirs),
                       ("returned", returned or []), ("created_files", created_files or [])):
        for x in items:
            if x not in data[key]:
                data[key].append(x)
    if not any(data.values()):
        if os.path.isfile(_ledger_path(p)):
            os.remove(_ledger_path(p))
        return
    try:
        if _rel(p["backups"], scripts) not in data["created_dirs"] and not os.path.isdir(p["backups"]):
            data["created_dirs"].append(_rel(p["backups"], scripts))
        os.makedirs(p["backups"], exist_ok=True)
        tmp = _ledger_path(p) + ".fo4tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh, indent=1)
        os.replace(tmp, _ledger_path(p))
    except Exception as e:
        out("  WARNING: could not write %s (%s); a later --purge-backups may leave backups behind" % (_ledger_path(p), e))


# --------------------------------------------------------------------------- FO4 rig folder and Maya.env



def _fo4rig_root():
    """The shipped copy of the rig's fo4rig_root module (standalone, no Maya import at load)."""
    import importlib.util
    path = os.path.join(HERE, "maya_fo4", "fo4rig_root.py")
    spec = importlib.util.spec_from_file_location("fo4rig_root_for_installer", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def detect_rig_folder():
    """The rig folder of the release layout: the folder that holds hax_fo4 and FO4_AdvancedSkeleton_Rig.ma."""
    frr = _fo4rig_root()
    folder = os.path.dirname(HERE)
    return folder if frr.is_rig_folder(folder) else None


def resolve_rig(rig):
    """(rig folder or None, note). rig: "auto" (detect), None (skip) or a path. Raises Refused for a path that
    does not hold the rig."""
    frr = _fo4rig_root()
    if rig == "auto":
        folder = detect_rig_folder()
        if folder:
            return os.path.abspath(folder), None
        return None, ("  rig: no rig folder given and none found beside %s; FO4RIG_ROOT is not set. Run again with "
                      "--rig <folder with FO4_AdvancedSkeleton_Rig.ma>, or use 'Repair rig reference' in the toolkit." % HERE)
    if rig:
        if not frr.is_rig_folder(rig):
            raise Refused("The rig folder %s does not hold %s. Nothing was changed." % (rig, frr.RIG_FILES[0]))
        return os.path.abspath(rig), None
    return None, None


def default_maya_env(scripts):
    """Maya.env beside the scripts folder: <Maya user folder>\\2025\\Maya.env for <...>\\2025\\scripts."""
    return os.path.join(os.path.dirname(os.path.abspath(scripts)), "Maya.env")


def _app_dir(scripts):
    """Maya's user folder for a scripts folder <app>/<version>/scripts: <app>."""
    return os.path.dirname(os.path.dirname(os.path.abspath(scripts)))


def _app_rel(path, scripts):
    """path relative to Maya's user folder when it lies inside it (so a moved user profile still finds it), else None."""
    if not path:
        return None
    app = os.path.normcase(os.path.abspath(_app_dir(scripts)))
    full = os.path.normcase(os.path.abspath(path))
    if full.startswith(app.rstrip("\\/") + os.sep):
        return os.path.relpath(os.path.abspath(path), _app_dir(scripts)).replace("\\", "/")
    return None


def _from_app(rel, absolute, scripts):
    """A path the manifest stored: relative to Maya's user folder when it has that form, else the absolute one."""
    if rel:
        return os.path.join(_app_dir(scripts), *rel.split("/"))
    return absolute


def _env_transform(env_path, edit):
    """Run a fo4rig_root edit on a temporary copy of Maya.env (fo4rig_root is the one implementation of the
    text; the installer journals the change to the real file). Returns (old bytes or None, new bytes or None,
    what edit returned)."""
    import tempfile
    tmpdir = tempfile.mkdtemp(prefix="fo4_mayaenv_")
    try:
        tmp = os.path.join(tmpdir, "Maya.env")
        old = None
        if os.path.isfile(env_path):
            with open(env_path, "rb") as fh:
                old = fh.read()
            with open(tmp, "wb") as fh:
                fh.write(old)
        result = edit(tmp)
        new = None
        if os.path.isfile(tmp):
            with open(tmp, "rb") as fh:
                new = fh.read()
        return old, new, result
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def maya_env_plan(env_path, rig):
    """What install does to Maya.env: fo4rig_root.write_maya_env's text (the marker line and the FO4RIG_ROOT line
    under it, every other byte kept, a missing final newline included).

    Returns {"new": bytes or None (no change), "state": "added" | "updated" | "same" | "user", "value", "created"}.
    A FO4RIG_ROOT line the user wrote is respected: state "user", no change."""
    frr = _fo4rig_root()
    old, new, res = _env_transform(env_path, lambda tmp: frr.write_maya_env(rig, tmp))
    state = res.get("state") if isinstance(res, dict) else ("added" if new != old else "same")
    return {"new": new if state in ("added", "updated") else None, "state": state,
            "value": (res or {}).get("value", rig) if isinstance(res, dict) else rig, "created": old is None}


def maya_env_removal(env_path, block=None):
    """Maya.env without the installer's lines (fo4rig_root.remove_from_maya_env: the marker line and the line
    under it, every other byte kept). Returns the new bytes, or None when the file holds none of them. block
    (older manifests) is no longer needed."""
    frr = _fo4rig_root()
    if not env_path or not os.path.isfile(env_path):
        return None
    old, new, changed = _env_transform(env_path, frr.remove_from_maya_env)
    return new if changed and new is not None else None


def install(scripts, out=print, shelf="auto", rig="auto", maya_env="auto", textures=None, discard_journal=False, wait=LIVE_WAIT):
    """Install everything or nothing, holding the installer lock (one run per scripts folder; see _install). When a Maya
    has this folder's toolkit loaded (maya_fo4.session), the install waits for a running import or export (up to `wait`
    seconds) and then updates live (see _install)."""
    refresh_exporter_bundle(out)
    copied = bootstrap_exporter(scripts, out)
    replaced = []
    lock = None
    try:
        _check_scripts(scripts)
        replaced = update_exporter(scripts, out)
        if replaced:
            copied += _copy_missing_exporter_files(scripts)
        lock = _Lock(_paths(scripts), out)
        lock.acquire()
        sessions = _wait_until_idle(scripts, out, wait)
        return _install(scripts, out, shelf, rig, maya_env, textures, discard_journal, live=sessions)
    except BaseException:                                     # Refused is a SystemExit
        undo_exporter(scripts, copied, replaced, out)
        raise
    finally:
        if lock is not None:
            lock.release()


def _manifest_targets(scripts, m):
    """The Maya.env and shelf files an earlier install recorded (relative to Maya's user folder when it did)."""
    env = (m or {}).get("maya_env") or {}
    env_path = _from_app(env.get("app_rel"), env.get("path"), scripts)
    shelf = _from_app((m or {}).get("shelf_rel"), (m or {}).get("shelf_file"), scripts)
    return env_path, shelf


def _install(scripts, out, shelf, rig, maya_env, textures, discard_journal, live=None):
    """Install everything or nothing. shelf: "auto" (the default shelf file when it exists), a path, or None.
    rig: the FO4 rig folder ("auto": the folder that holds hax_fo4 when it holds the rig; None: skip). With a
    rig folder, Maya.env (maya_env: "auto" is the one beside the scripts folder) gets FO4RIG_ROOT, and
    hax_exporter_data\fo4_install_settings.json records rig_folder for the toolkit (maya_fo4.user_paths).
    textures: "copy" (default) installs the shipped weapon textures; "in-place" leaves them in this release
    folder and records weapon_textures_folder; "skip" leaves them out.

    Every step is journalled on disk first (see _Journal); a run stopped by a hard kill is rolled back or
    forward by the next run (recover). Returns True when installed. Raises Refused (nothing changed) when a
    check fails, and RolledBack when a step failed and every change was undone.

    live: the sessions of Mayas that have this folder's toolkit loaded (live_sessions). With one, the install is the same
    except: the shelf file is left alone (Maya saves its shelves from memory when it quits, which would drop or double an
    edit made now; the running toolkit adds a missing button itself), a package folder Maya holds a file of is replaced
    file by file with that file parked for the next start (_live_replace_tree), and fo4_update_installed.json tells the
    toolkit to offer Reload."""
    live = list(live or [])
    _check_scripts(scripts)
    p = _paths(scripts)
    if not os.path.isdir(os.path.join(HERE, "maya_fo4")):
        raise Refused("maya_fo4 is not beside this script. Nothing was changed.")
    env_path = default_maya_env(scripts) if maya_env == "auto" else maya_env
    old_env, old_shelf = _manifest_targets(scripts, _read_manifest(p["manifest"]))
    run_shelf = _resolve_shelf(scripts, shelf)[0] if shelf not in (None, "auto") else None
    recover(scripts, out, env_paths=[env_path, old_env, default_maya_env(scripts)],
            shelf_files=[run_shelf, old_shelf, default_shelf_file(scripts)], discard=discard_journal)
    rig_folder, rig_note = resolve_rig(rig)
    try:
        env_plan = maya_env_plan(env_path, rig_folder) if (rig_folder and env_path) else None
    except ValueError as e:
        # fo4rig_root refuses a rig folder Maya could not read back from Maya.env (characters outside its code page).
        raise Refused("Maya.env cannot point at the rig folder, nothing was changed: %s" % e)
    # 1. Checks. Nothing is written until all of them pass.
    try:
        patch_plans = apply_hax_patch.prepare(scripts, "apply")
    except apply_hax_patch.PatchError as e:
        raise Refused("The Hax Game Exporter in this scripts folder is a version this toolkit cannot work with, and a "
                      "current one could not be fetched to replace it. Connect to the internet and run the install "
                      "again; if it still stops here, update the toolkit. Nothing was changed. (Detail: %s)" % e)
    # None: FO4_INSTALL_TEXTURES (test sandboxes set "skip"), else copy.
    textures = textures or os.environ.get("FO4_INSTALL_TEXTURES", "").strip() or "copy"
    if textures not in ("copy", "in-place", "skip"):
        raise Refused("Unknown --textures %r: use copy, in-place or skip. Nothing was changed." % (textures,))
    tex_src = os.path.join(HERE, TEXTURES_REL)
    has_textures = os.path.isdir(tex_src)
    shelf_file, shelf_note = _resolve_shelf(scripts, shelf)
    shelf_text = None
    shelf_request = False
    if live and shelf_file:
        # Maya rewrites its shelf files from memory when it quits: an edit made now would be dropped then (or doubled
        # by the next install). The running toolkit adds the button to the shelf in memory instead, if it is missing.
        shelf_request = not all(s.get("shelf_button") for s in live)
        shelf_note = ("  shelf: Maya is running with the toolkit, so the shelf file is left alone%s" %
                      ("; the toolkit adds the F4Toolkit button to the current shelf" if shelf_request else
                       " (the F4Toolkit button is already on a shelf)"))
        shelf_file = None
    if shelf_file:
        text = _read_text(shelf_file)
        if text.rfind("}") < 0:
            raise Refused("The shelf file %s has no closing brace, so the button cannot be added. Nothing was changed." % shelf_file)
        newline = "\r\n" if "\r\n" in text else "\n"
        stripped, _removed = _strip_shelf_button(text)
        close = stripped.rfind("}")
        block = _shelf_block(scripts, newline)
        if not stripped[:close].endswith("\n"):
            block = newline + block
        shelf_text = stripped[:close] + block + stripped[close:]
    sources = [(name, os.path.join(HERE, name), os.path.join(p["fo4"], name)) for name in PACKAGES
               if os.path.isdir(os.path.join(HERE, name))]
    has_toolkit = os.path.isdir(os.path.join(HERE, TOOLKIT))
    settings = {}
    if rig_folder:
        settings["rig_folder"] = rig_folder
    if has_textures and textures == "in-place":
        settings["weapon_textures_folder"] = os.path.abspath(tex_src)
    targets = [d for _n, _s, d in sources] + [p["process"], p["old_launcher"], p["settings"]]
    if has_toolkit:
        targets += [p["toolkit"], p["launcher"]]
    env_change = env_plan is not None and env_plan["new"] is not None
    problems = []
    folders = [p["data"], os.path.dirname(p["process"]), scripts, p["fo4"], p["toolkit_root"]]
    if env_change:
        folders.append(os.path.dirname(env_path))
    for folder in folders:
        if not _probe_dir_writable(folder):
            problems.append("cannot write in %s" % folder)
    for t in targets + ([shelf_file] if shelf_file else []) + ([env_path] if env_change else []):
        ro = _read_only_files(t) if os.path.exists(t) else []
        if ro:
            problems.append("read-only: %s" % ", ".join(ro[:3]))
    if problems:
        raise Refused("Install refused, nothing was changed: %s" % "; ".join(problems))
    old = _read_manifest(p["manifest"])
    owned_before = _owned_set(old)
    stamp = _stamp()
    backup_root = _unique(os.path.join(p["backups"], stamp))
    staging = os.path.join(p["data"], "%s%s_%d" % (STAGING_PREFIX, stamp, os.getpid()))
    out("Installing into %s" % scripts)
    tx = _Journal(_journal_path(p), out, {"action": "install", "stamp": stamp, "staging": staging, "backup_root": backup_root})
    created_dirs = list((old or {}).get("created_dirs") or [])
    for d in (p["fo4"], p["toolkit_root"], p["backups"]):
        if not os.path.isdir(d) and _rel(d, scripts) not in created_dirs:
            created_dirs.append(_rel(d, scripts))
    preexisting = list((old or {}).get("preexisting") or [])
    backups_owned = list((old or {}).get("backups_owned") or [])
    patch_backups = list((old or {}).get("patch_backups") or [])
    owned = []
    undo_files = []
    env_info = dict((old or {}).get("maya_env") or {})
    try:
        if not os.path.isdir(p["backups"]):
            tx.tree(p["backups"])
        tx.tree(backup_root)
        # 2. Stage the new files.
        tx.created(staging)
        os.makedirs(staging)
        staged = []
        for name, src, dst in sources:
            count = _copy_tree(src, os.path.join(staging, name), skip_textures=(name == "maya_fo4"))
            staged.append((os.path.join(staging, name), dst, "copied %s (%d files)" % (name, count)))
        if has_textures and textures == "copy" and any(n == "maya_fo4" for n, _s, _d in sources):
            # 1.3 GB of weapon textures: reused from the install in place when they are the same files (one rename),
            # else copied once into the staged package, which then goes into place with one rename.
            here_tex = os.path.join(p["fo4"], TEXTURES_REL)
            into = os.path.join(staging, TEXTURES_REL)
            if os.path.isdir(here_tex) and _tree_stat(here_tex) == _tree_stat(tex_src):
                tx.move(here_tex, into)
                out("  weapon textures: the installed copy is the same, kept (%d files)" % len(_tree_stat(into)))
            else:
                count = _copy_tree(tex_src, into)
                out("  weapon textures: copied %d files" % count)
        elif has_textures and textures == "in-place":
            out("  weapon textures: left in %s; the toolkit reads them there (setting weapon_textures_folder)" % tex_src)
        elif has_textures:
            out("  weapon textures: skipped (--textures skip); weapons show untextured until a texture folder is set")
        if settings:
            st = os.path.join(staging, INSTALL_SETTINGS)
            with open(st, "w", encoding="utf-8") as fh:
                json.dump(dict(settings, writtenBy="install_fo4_tools.py", installed=stamp), fh, indent=1, sort_keys=True)
            staged.append((st, p["settings"], "wrote %s (%s)" % (INSTALL_SETTINGS, ", ".join(sorted(settings)))))
        if has_toolkit:
            tk = os.path.join(staging, TOOLKIT)
            count = _copy_tree(os.path.join(HERE, TOOLKIT), tk)
            for doc in (GUIDE, WEAPONS_GUIDE):
                if os.path.isfile(os.path.join(HERE, doc)):
                    shutil.copy2(os.path.join(HERE, doc), tk)
            # The guide window's documents, by base name, into <toolkit>\docs (inside the staged toolkit tree, so they are
            # journalled, moved into place and uninstalled with it).
            docs = os.path.join(tk, "docs")
            n_docs = 0
            for path, exists in guide_doc_files():
                if not exists:
                    out("  guide: %s is not in this release; the guide window shows that tab without it" % os.path.basename(path))
                    continue
                os.makedirs(docs, exist_ok=True)
                shutil.copy2(path, os.path.join(docs, os.path.basename(path)))
                n_docs += 1
            images = os.path.join(HERE, "docs", "images")       # pictures the guides show, found by name
            if os.path.isdir(images):
                n_docs += _copy_tree(images, os.path.join(docs, "images"))
            staged.append((tk, p["toolkit"], "copied %s (%d files, %d guide documents)" % (TOOLKIT, count, n_docs)))
            lt = os.path.join(staging, LAUNCHER)
            with open(lt, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(LAUNCHER_TEXT)
            staged.append((lt, p["launcher"], "wrote %s" % LAUNCHER))
        else:
            out("  %s is not beside this script, skipped" % TOOLKIT)
        pt = os.path.join(staging, PROCESS_FILE)
        shutil.copy2(os.path.join(HERE, "Process", PROCESS_FILE), pt)
        staged.append((pt, p["process"], "copied %s" % PROCESS_FILE))
        # The Hax Game Exporter's own presets for Fallout 4 (its Preset list reads hax_exporter_data\\Presets). A preset is
        # written when it is not there, or when the file there is still the one an install wrote (its hash is kept in
        # fo4_exporter_presets.json); a preset the user saved over from the exporter is left alone.
        try:
            import hashlib
            src_dir = os.path.join(HERE, "Presets")
            dst_dir = os.path.join(p["data"], "Presets")
            ledger_path = os.path.join(p["data"], "fo4_exporter_presets.json")
            try:
                with open(ledger_path, "r", encoding="utf-8") as fh:
                    ledger = json.load(fh)
            except (OSError, ValueError):
                ledger = {}
            wrote, kept = [], []
            for name in sorted(os.listdir(src_dir)) if os.path.isdir(src_dir) else []:
                if not name.lower().endswith(".json"):
                    continue
                with open(os.path.join(src_dir, name), "rb") as fh:
                    new = fh.read()
                dst = os.path.join(dst_dir, name)
                if os.path.isfile(dst):
                    with open(dst, "rb") as fh:
                        have = hashlib.sha1(fh.read()).hexdigest()
                    if have == hashlib.sha1(new).hexdigest():
                        ledger[name] = have
                        continue
                    if ledger.get(name) != have:
                        kept.append(name)
                        continue
                st = os.path.join(staging, "preset_" + name)
                with open(st, "wb") as fh:
                    fh.write(new)
                staged.append((st, dst, "wrote exporter preset %s" % name))
                ledger[name] = hashlib.sha1(new).hexdigest()
                wrote.append(name)
            if wrote or kept:
                os.makedirs(dst_dir, exist_ok=True)
                with open(ledger_path, "w", encoding="utf-8") as fh:
                    json.dump(ledger, fh, indent=1, sort_keys=True)
            if kept:
                out("  exporter presets left as you saved them: %s" % ", ".join(k[:-5] for k in kept))
        except Exception as exc:
            out("  exporter presets: not installed (%s)" % exc)
        # 3. Move what is in the way aside, then put the staged files in place (renames on one drive).
        held = set()          # live update: package folders a running Maya holds a file of (replaced file by file)
        pending = []
        if live:
            for _s, dst, _m in staged:
                if os.path.isdir(dst) and not _movable(dst):
                    held.add(dst)
                    out("  %s: a file in it is in use; replacing it file by file" % _rel(dst, scripts))
        for path in [dst for _s, dst, _m in staged] + [p["old_launcher"]]:
            if path in held:
                continue
            if os.path.exists(path):
                rel = _rel(path, scripts)
                if live and not _movable(path):
                    raise OSError("%s is in use by another program and cannot be replaced" % rel)
                dest = _move_to_backup(path, backup_root, scripts, out, tx)
                if rel not in owned_before:
                    preexisting.append({"path": rel, "backup": _rel(dest, scripts)})
                    out("  %s was not installed by this installer; it is kept aside and comes back on uninstall" % rel)
        for src, dst, msg in staged:
            if dst in held:
                n = _live_replace_tree(tx, src, dst, backup_root, scripts, out, pending)
                owned.append(_rel(dst, scripts))
                out("  %s (file by file: %d replaced, %d added, %d in use until the next start)" % (msg, n[0], n[1], n[2]))
                continue
            tx.made_dir(os.path.dirname(dst))
            tx.move(src, dst)
            owned.append(_rel(dst, scripts))
            out("  " + msg)
        # 4. The exporter hook: both files or neither (each step journalled through intent).
        made = []
        apply_hax_patch.commit(patch_plans, "apply", out=lambda line: out("  patch: " + line), created=made, intent=tx.intent)
        patch_backups += [_rel(b, scripts) for b in made]
        exporter_changed = bool(made)
        # 5. Shelf button. The copy in the backup folder stays as the backup of the shelf file.
        shelf_done = False
        if shelf_text is not None:
            backup = os.path.join(backup_root, "shelves", os.path.basename(shelf_file))
            tx.replace_file(shelf_file, shelf_text.encode("utf-8", "surrogateescape"), backup)
            shelf_done = True
            out("  shelf: added the %s button to %s" % (SHELF_LABEL, shelf_file))
        elif shelf_note:
            out(shelf_note)
        # 6. Maya.env: FO4RIG_ROOT for every later Maya session, every other byte kept.
        if env_change:
            tx.replace_file(env_path, env_plan["new"], os.path.join(backup_root, "maya_env", "Maya.env"))
            created = env_plan["created"] if env_plan["state"] == "added" else bool(env_info.get("created"))
            env_info = {"path": env_path, "app_rel": _app_rel(env_path, scripts), "created": created}
            out("  Maya.env: FO4RIG_ROOT = %s (%s)%s" % (env_plan["value"], env_path, "" if env_plan["value"] == rig_folder else
                ", the 8.3 short path of %s: Maya cannot read that name in this code page" % rig_folder))
        elif env_plan is not None and env_plan["state"] == "user":
            ok = _fo4rig_root().is_rig_folder(env_plan["value"])
            out("  Maya.env already sets FO4RIG_ROOT = %s (your line, left as it is)%s" % (
                env_plan["value"], "" if ok else ". WARNING: that folder does not hold the rig; the toolkit uses %s for this session"
                % rig_folder))
        elif env_plan is not None:
            out("  Maya.env: FO4RIG_ROOT already names %s" % rig_folder)
        elif rig_note:
            out(rig_note)
        if os.path.isdir(backup_root):
            backups_owned.append(_rel(backup_root, scripts))
        # 6b. Live update: the pending list for the launcher and the marker the running toolkit notices (Reload note).
        if live:
            if pending:
                tx.replace_file(os.path.join(p["data"], PENDING), json.dumps(pending, indent=1).encode("utf-8"),
                                os.path.join(backup_root, "live", PENDING))
            marker = {"installed": stamp, "version": _source_version(), "source": HERE, "pending": [r["target"] for r in pending],
                      "shelf_button": shelf_request, "exporter_changed": exporter_changed,
                      "sessions": [s.get("pid") for s in live]}
            tx.replace_file(os.path.join(p["data"], UPDATE_MARKER), json.dumps(marker, indent=1).encode("utf-8"),
                            os.path.join(backup_root, "live", UPDATE_MARKER))
        # 7. Manifest, then the commit line: from here a stopped run is finished, not undone.
        form = "full" if (has_textures and textures == "copy") else ("full, textures in the release folder"
                                                                    if (has_textures and textures == "in-place") else "lite")
        files_n = bytes_n = 0
        for rel in owned:
            path = _abs(rel, scripts)
            for d, _ds, fs in (os.walk(path) if os.path.isdir(path) else [(os.path.dirname(path), [], [os.path.basename(path)])]):
                for f in fs:
                    try:
                        bytes_n += os.path.getsize(os.path.join(d, f))
                        files_n += 1
                    except OSError:
                        pass
        manifest = {"version": 2, "installed": stamp, "source": HERE, "owned": owned + [_rel_manifest()],
                    "files": owned, "patch_applied": True, "patch_backups": patch_backups,
                    "shelf_file": shelf_file if shelf_done else (old or {}).get("shelf_file"),
                    "shelf_rel": _app_rel(shelf_file, scripts) if shelf_done else (old or {}).get("shelf_rel"),
                    "preexisting": preexisting, "backups_owned": backups_owned, "created_dirs": created_dirs,
                    "backup_folder": _rel(backup_root, scripts) if os.path.isdir(backup_root) else None,
                    "maya_env": env_info or None, "rig_folder": rig_folder, "textures": textures, "form": form,
                    "installed_files": files_n, "installed_bytes": bytes_n}
        undo = os.path.join(backup_root, "manifest", MANIFEST)
        tx.replace_file(p["manifest"], json.dumps(manifest, indent=1).encode("utf-8"), undo)
        undo_files.append(undo)
        created_files = [("app:" + env_info["app_rel"]) if env_info.get("app_rel") else env_path] if env_info.get("created") else []
        finish = {"remove": [staging] + undo_files,
                  "ledger": {"backups_owned": backups_owned, "patch_backups": patch_backups, "created_dirs": created_dirs,
                             "created_files": created_files, "clear": ["returned"]},
                  "empty_dirs": [os.path.dirname(undo), backup_root]}
        tx.commit(finish)
    except Exception as e:
        failed = tx.undo()
        tx.close(delete=not failed)
        if failed:
            raise RolledBack("Install failed (%s). These steps could not be undone: %s. The journal %s is kept; the next run "
                             "finishes the undo." % (e, "; ".join(failed), tx.path))
        raise RolledBack("Install failed (%s). Every change was undone; the scripts folder is as it was." % e)
    # Finished: drop the staging folder and the undo copies, and note what this installer made. A clean-up step that
    # fails does not undo the install: the journal stays and the next run finishes the clean-up.
    left = _finish(p, scripts, finish, out)
    tx.close(delete=not left)
    if left:
        out("  WARNING: the install is done, but these could not be removed yet: %s. The next run of the installer removes "
            "them." % "; ".join(left))
    out("Installed form: %s, %d files, %.1f MB." % (form, files_n, bytes_n / 1048576.0))
    if live:
        out("Done. Maya is running with the toolkit (process %s): press Reload in the note the toolkit shows to use the new "
            "code now%s." % (", ".join(str(s.get("pid")) for s in live),
                             "; %d file(s) in use are replaced when Maya starts next" % len(pending) if pending else ""))
        if exporter_changed:
            out("The exporter's files were patched again: restart Maya before you export, so the exporter loads them.")
        return True
    out("Done. Restart Maya and press the F4Toolkit shelf button, or run: import f4_toolkit_launcher; f4_toolkit_launcher.launch()")
    out("To export, open the exporter from the toolkit and set the scene to Fallout 4.")
    return True


def uninstall(scripts, out=print, shelf="auto", purge_backups=False, maya_env="auto", discard_journal=False):
    """Remove everything this installer put in place, holding the installer lock (see _uninstall)."""
    _check_scripts(scripts)
    sessions = live_sessions(scripts)
    if sessions:
        raise Refused("The F4 Toolkit is loaded in a running Maya (process %s). Close Maya, then uninstall: removing the "
                      "toolkit under a running session would leave it with code that is gone. Nothing was changed."
                      % ", ".join(str(s.get("pid")) for s in sessions))
    lock = _Lock(_paths(scripts), out)
    lock.acquire()
    try:
        return _uninstall(scripts, out, shelf, purge_backups, maya_env, discard_journal)
    finally:
        lock.release()


def _created_file(entry, scripts):
    """A ledger created_files entry as a path ("app:<relative>" is relative to Maya's user folder)."""
    return _from_app(entry[4:], None, scripts) if entry.startswith("app:") else entry


def _uninstall(scripts, out, shelf, purge_backups, maya_env, discard_journal):
    """Remove everything this installer put in place, put back what it moved aside, or change nothing.

    Journalled like install. Raises Refused when the exporter files cannot be reverted or a file is
    read-only, and RolledBack when a step failed and every change was undone. Returns True when done."""
    _check_scripts(scripts)
    p = _paths(scripts)
    m0 = _read_manifest(p["manifest"]) or {}
    old_env, old_shelf = _manifest_targets(scripts, m0)
    run_env = default_maya_env(scripts) if maya_env == "auto" else maya_env
    run_shelf = shelf if shelf not in (None, "auto") else None
    recover(scripts, out, env_paths=[run_env, old_env, default_maya_env(scripts)],
            shelf_files=[run_shelf, old_shelf, default_shelf_file(scripts)], discard=discard_journal)
    m = _read_manifest(p["manifest"]) or {}
    ledger = _ledger_read(p)
    try:
        patch_plans = apply_hax_patch.prepare(scripts, "revert")
    except apply_hax_patch.PatchError as e:
        raise Refused("The exporter files cannot be reverted, so nothing was removed: %s" % e)
    shelf_file = shelf
    if shelf == "auto":
        shelf_file = _manifest_targets(scripts, m)[1] or default_shelf_file(scripts)
    shelf_text = None
    if shelf_file and os.path.isfile(shelf_file):
        text = _read_text(shelf_file)
        stripped, removed = _strip_shelf_button(text)
        if removed:
            shelf_text = stripped
    owned = [r for r in (m.get("owned") or []) if r != _rel_manifest()] if m else []
    if not m:
        # No manifest: an install by an old version or by hand, or nothing at all after a finished uninstall. Places
        # holding files an earlier uninstall put back (an older install's) are left alone; the rest are moved to the
        # backups folder and kept even with --purge-backups.
        returned = [str(r) for r in ledger.get("returned") or []]

        def put_back(rel):
            return any(rel == r or r.startswith(rel + "/") or rel.startswith(r + "/") for r in returned)
        known = [_rel(x, scripts) for x in (p["process"], p["launcher"], p["old_launcher"], p["toolkit_root"], p["fo4"],
                                           p["settings"]) if os.path.exists(x)]
        kept = [r for r in known if put_back(r)]
        owned = [r for r in known if not put_back(r)]
        if kept:
            out("  no install manifest; left in place, because an earlier uninstall put them back: %s" % ", ".join(kept))
        if owned:
            out("  no install manifest: the known install places are moved to the backups folder and kept even with "
                "--purge-backups")
    removable = [_abs(r, scripts) for r in owned if os.path.exists(_abs(r, scripts))]
    if os.path.isfile(p["manifest"]):
        removable.append(p["manifest"])
    env_info = m.get("maya_env") or {}
    env_path = (_manifest_targets(scripts, m)[0] or default_maya_env(scripts)) if maya_env == "auto" else maya_env
    new_env = maya_env_removal(env_path) if env_path else None
    env_created = bool(env_info.get("created")) or os.path.normcase(os.path.abspath(env_path or "")) in [
        os.path.normcase(os.path.abspath(_created_file(c, scripts) or "")) for c in ledger.get("created_files") or []]
    if new_env is None and env_created and env_path and os.path.isfile(env_path) and os.path.getsize(env_path) == 0:
        new_env = b""        # the installer made Maya.env and its lines are gone already (removed by hand or by fo4rig_root)
    problems = []
    for t in removable + ([shelf_file] if shelf_text is not None else []) + ([env_path] if new_env is not None else []):
        ro = _read_only_files(t)
        if ro:
            problems.append("read-only: %s" % ", ".join(ro[:3]))
    for folder in (p["data"], scripts):
        if not _probe_dir_writable(folder):
            problems.append("cannot write in %s" % folder)
    if problems:
        raise Refused("Uninstall refused, nothing was changed: %s" % "; ".join(problems))
    stamp = _stamp()
    backup_root = _unique(os.path.join(p["backups"], stamp + "_uninstalled"))
    out("Removing the Fallout 4 tools from %s" % scripts)
    tx = _Journal(_journal_path(p), out, {"action": "uninstall", "stamp": stamp, "backup_root": backup_root})
    made = []
    returned = []
    try:
        if not os.path.isdir(p["backups"]):
            tx.tree(p["backups"])
        tx.tree(backup_root)
        if shelf_text is not None:
            tx.replace_file(shelf_file, shelf_text.encode("utf-8", "surrogateescape"),
                            os.path.join(backup_root, "shelves", os.path.basename(shelf_file)))
            out("  shelf: removed the %s button from %s" % (SHELF_LABEL, shelf_file))
        apply_hax_patch.commit(patch_plans, "revert", out=lambda line: out("  patch: " + line), created=made, intent=tx.intent)
        if new_env is not None:
            keep = os.path.join(backup_root, "maya_env", "Maya.env")
            if not new_env and env_created:
                tx.move(env_path, keep)
                out("  Maya.env: removed (the installer had created it)")
            else:
                tx.replace_file(env_path, new_env, keep)
                out("  Maya.env: removed the FO4RIG_ROOT line the installer wrote; every other line is as it was")
        for path in removable:
            if os.path.exists(path):
                _move_to_backup(path, backup_root, scripts, out, tx)
        for entry in m.get("preexisting") or []:
            src, dst = _abs(entry["backup"], scripts), _abs(entry["path"], scripts)
            if os.path.exists(src) and not os.path.exists(dst):
                tx.move(src, dst)
                returned.append(entry["path"])
                out("  put back %s, which was there before the first install" % entry["path"])
        # Compiled caches of the files this uninstall took away (Maya writes them when it imports the launcher and
        # loads the export process); nothing else imports them.
        for cache in glob.glob(os.path.join(scripts, "__pycache__", "f4_toolkit_launcher.*")) + \
                glob.glob(os.path.join(os.path.dirname(p["process"]), "__pycache__", os.path.splitext(PROCESS_FILE)[0] + ".*")):
            os.remove(cache)
        created_dirs = [_abs(d, scripts) for d in sorted(set((m.get("created_dirs") or []) + ledger["created_dirs"]))]
        made_rel = [_rel(b, scripts) for b in made]
        if purge_backups:
            # A run without a manifest moved files this installer did not write: its backup folder is kept.
            own_root = [_rel(backup_root, scripts)] if m else []
            purge = []
            for rel in sorted(set((m.get("backups_owned") or []) + ledger["backups_owned"] + own_root)):
                purge.append(_abs(rel, scripts))
            for rel in sorted(set((m.get("patch_backups") or []) + ledger["patch_backups"] + made_rel)):
                purge.append(_abs(rel, scripts))
            purge.append(_ledger_path(p))
            empty = []
            for entry in m.get("preexisting") or []:
                folder = os.path.dirname(_abs(entry["backup"], scripts))
                while folder.startswith(p["backups"]) and len(folder) > len(p["backups"]):
                    empty.append(folder)
                    folder = os.path.dirname(folder)
            empty += created_dirs
            finish = {"remove": [], "ledger": None, "purge": purge, "empty_dirs": empty,
                      "kept": [] if m else [_rel(backup_root, scripts)]}
        else:
            finish = {"remove": [], "ledger": {"backups_owned": [_rel(backup_root, scripts)] if m else [],
                                               "patch_backups": made_rel, "created_dirs": [], "returned": returned},
                      "empty_dirs": [d for d in created_dirs if not d.startswith(p["backups"])]}
        tx.commit(finish)
    except Exception as e:
        failed = tx.undo()
        tx.close(delete=not failed)
        if failed:
            raise RolledBack("Uninstall failed (%s). These steps could not be undone: %s. The journal %s is kept; the next "
                             "run finishes the undo." % (e, "; ".join(failed), tx.path))
        raise RolledBack("Uninstall failed (%s). Every change was undone." % e)
    count = sum(1 for x in finish.get("purge") or [] if os.path.exists(x) and x != _ledger_path(p))
    left = _finish(p, scripts, finish, out)
    tx.close(delete=not left)
    if left:
        out("  WARNING: could not remove yet: %s. The next run of the installer removes them." % "; ".join(left))
    # The exporter presets an install wrote: removed when still as written, kept when the user saved over them.
    try:
        import hashlib
        ledger_path = os.path.join(p["data"], "fo4_exporter_presets.json")
        if os.path.isfile(ledger_path):
            with open(ledger_path, "r", encoding="utf-8") as fh:
                ledger = json.load(fh)
            gone, kept_presets = 0, []
            for name, digest in sorted(ledger.items()):
                path = os.path.join(p["data"], "Presets", name)
                if not os.path.isfile(path):
                    continue
                with open(path, "rb") as fh:
                    same = hashlib.sha1(fh.read()).hexdigest() == digest
                if same:
                    os.remove(path)
                    gone += 1
                else:
                    kept_presets.append(name[:-5])
            os.remove(ledger_path)
            if gone or kept_presets:
                out("  exporter presets: removed %d%s" % (gone, ("; kept, because you saved over them: %s" % ", ".join(kept_presets))
                                                          if kept_presets else ""))
    except Exception as exc:
        out("  exporter presets: not removed (%s)" % exc)
    if purge_backups:
        kept = [e["backup"] for e in (m.get("preexisting") or []) if os.path.exists(_abs(e["backup"], scripts))]
        kept += [k for k in finish.get("kept") or [] if os.path.exists(_abs(k, scripts))]
        out("Done. Deleted %d backup item(s) this installer had made%s." % (
            count, "; kept these, which it did not write: %s" % ", ".join(kept) if kept else ""))
    else:
        out("Done. The removed files are in %s" % os.path.relpath(backup_root, scripts))
    return True


def install_from_maya():
    """Entry for INSTALL_F4_TOOLKIT.mel: install into the running Maya's scripts folder and add the shelf button."""
    import maya.cmds as cmds
    # F4_TOOLKIT_SCRIPTS_DIR points the installer at another scripts folder (the tests use a sandbox).
    scripts = os.path.normpath(os.environ.get("F4_TOOLKIT_SCRIPTS_DIR") or cmds.internalVar(userScriptDir=True))
    lines = []
    answer = cmds.confirmDialog(title="F4 Toolkit installer",
                                message="Install the F4 Toolkit and the Fallout 4 export process into:\n%s\n\n"
                                        "Files that are replaced are backed up first." % scripts,
                                button=["Install", "Cancel"], defaultButton="Install", cancelButton="Cancel", dismissString="Cancel")
    if answer != "Install":
        return False
    try:
        ok = install(scripts, out=lines.append, shelf=None)      # rig folder and textures: the defaults
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import importlib
        import f4_toolkit_launcher
        importlib.reload(f4_toolkit_launcher)
        f4_toolkit_launcher.add_shelf_button()
        lines.append("Shelf button added to the current shelf.")
        message = "The F4 Toolkit is installed.\n\nPress the F4Toolkit shelf button to open it.\nRestart Maya before you export, so the exporter loads its patched files."
    except (SystemExit, RolledBack) as e:
        message = "Install failed:\n%s" % e
        ok = False
    print("\n".join(str(line) for line in lines))
    cmds.confirmDialog(title="F4 Toolkit installer", message=message, button=["OK"])
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install or remove the Fallout 4 tools (F4 Toolkit, export process, exporter hook).")
    ap.add_argument("action", choices=("status", "install", "uninstall"))
    ap.add_argument("--scripts", required=True, help="Maya scripts folder that holds HaxGameExporter.py")
    ap.add_argument("--shelf", default="auto", help="shelf .mel file to add the button to (default: prefs\\shelves\\shelf_Custom.mel beside the scripts folder)")
    ap.add_argument("--no-shelf", action="store_true", help="do not touch any shelf file")
    ap.add_argument("--purge-backups", action="store_true", help="uninstall only: also delete every backup this installer made")
    ap.add_argument("--rig", default="auto", help="install only: the FO4 rig folder (FO4_AdvancedSkeleton_Rig.ma); default: the "
                                                   "folder that holds hax_fo4, when the rig is there")
    ap.add_argument("--no-rig", action="store_true", help="install only: do not record a rig folder or touch Maya.env")
    ap.add_argument("--maya-env", default="auto", help="the Maya.env to put FO4RIG_ROOT in (default: Maya.env beside the scripts folder)")
    ap.add_argument("--discard-journal", action="store_true",
                    help="install or uninstall: delete a journal the installer refuses to trust (from an interrupted run) "
                         "without acting on it, then go on")
    ap.add_argument("--lite", action="store_true", help="install only: the Lite form, without the shipped weapon textures "
                                                        "(the same as --textures skip); the weapon tools read the game files")
    ap.add_argument("--textures", default=None, choices=("copy", "in-place", "skip"),
                    help="install only: copy the shipped weapon textures (default), leave them in this folder and point the "
                         "toolkit at them (in-place), or leave them out (skip). Default: FO4_INSTALL_TEXTURES, else copy")
    ap.add_argument("--wait", type=int, default=LIVE_WAIT,
                    help="install only: seconds to wait for an import or export running in Maya with the toolkit (default %d)"
                         % LIVE_WAIT)
    args = ap.parse_args(argv)
    # A folder name the console code page cannot hold (piped output is cp1252 here) must not crash a print: the
    # refusal or the install log would end in a traceback instead of its exit code.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except Exception:
            pass
    scripts = os.path.abspath(args.scripts)
    shelf = None if args.no_shelf else args.shelf
    try:
        if args.action == "status":
            states = status(scripts, shelf=None if shelf in (None, "auto") else shelf)
            return 0 if all(apply_hax_patch.can_apply(v) for v in states.values()) else 1
        if args.action == "install":
            return 0 if install(scripts, shelf=shelf, rig=None if args.no_rig else args.rig, maya_env=args.maya_env,
                                textures="skip" if args.lite else args.textures, discard_journal=args.discard_journal,
                                wait=args.wait) else 1
        return 0 if uninstall(scripts, shelf=shelf, purge_backups=args.purge_backups, maya_env=args.maya_env,
                              discard_journal=args.discard_journal) else 1
    except Refused as e:
        print("REFUSED: %s" % e)
        return 2
    except RolledBack as e:
        print("FAILED: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
