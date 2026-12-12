"""F4 Toolkit: one dockable window for the Fallout 4 animation tools in Maya 2025.

    import f4_toolkit
    f4_toolkit.show()            # open, or bring forward
    f4_toolkit.safe_launch()     # the shelf button: never raises, prints the reason instead
    f4_toolkit.reload_and_show() # after editing a tool: load the code again and reopen

Importing this package does nothing to the Maya session. No hooks, no script jobs, no UI.
Tools live in the tools folder and are found by f4_toolkit.registry. Adding one is one
file, see README_F4_TOOLKIT.md.
"""
import sys
import time

__version__ = "1.0.0"
TITLE = "F4 Toolkit"


def show(tool=None):
    """Open the toolkit window. tool is an optional tool id to show straight away."""
    from . import window
    return window.show(tool)


def restore():
    """Called by Maya when it rebuilds the docked panel at startup."""
    from . import window
    return window.restore()


def close():
    from . import window
    window.close()


PACKAGES = ("f4_toolkit", "maya_fo4", "maya_fo4_pa", "fo4hkx")
# Modules a Reload forgets by name besides the packages above (the launcher is imported again by the shelf button).
EXTRA_MODULES = ("f4_toolkit_launcher",)


def _install_stamp():
    """The installer's update marker stamp when this code was loaded (maya_fo4.session), or None."""
    try:
        from . import common
        return common.maya_fo4("session").update_stamp()
    except Exception:
        return None


LOADED_UPDATE = _install_stamp()
LOADED_AT = time.time()          # source files newer than this were changed after this code loaded (update_notes)


def _newest_source():
    """(newest modification time, file) of the .py files of the loaded packages' folders."""
    import os
    best = (0.0, None)
    for name in PACKAGES:
        m = sys.modules.get(name)
        f = getattr(m, "__file__", None)
        if not f:
            continue
        for d, dirs, files in os.walk(os.path.dirname(os.path.abspath(f))):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            for n in files:
                if n.endswith(".py"):
                    try:
                        t = os.path.getmtime(os.path.join(d, n))
                    except OSError:
                        continue
                    if t > best[0]:
                        best = (t, os.path.join(d, n))
    return best


def update_notes():
    """Why the loaded code is not the code on disk, as the lines of the toolkit's update note ([] when it is): an install
    since this code loaded (the installer's marker, maya_fo4.session), a source file of the packages edited after it
    loaded, or the rig's tools changed on disk. The shelf button reloads when there is one (safe_launch)."""
    lines = []
    try:
        from . import common
        session = common.maya_fo4("session")
        m = session.update_marker() or {}
    except Exception:
        common, m = None, {}
    stamp = m.get("installed")
    if stamp and stamp != LOADED_UPDATE:
        when = stamp
        try:
            import datetime
            when = datetime.datetime.strptime(stamp, "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M")
        except Exception:
            pass
        text = "The toolkit was updated to %s (installed %s). Reload to use it." % (
            ("version %s" % m["version"]) if m.get("version") else "a new version", when)
        if m.get("pending"):
            text += (" %d file(s) were in use during the install and are replaced when Maya starts next: restart Maya to use all "
                     "of the update." % len(m["pending"]))
        if m.get("exporter_changed") and "HaxGameExporter" in sys.modules:
            text += " The exporter's files changed too, and Maya keeps the exporter it loaded: restart Maya before you export."
        lines.append(text)
    else:
        t, f = _newest_source()
        if t > LOADED_AT + 1.0:
            import os
            lines.append("The toolkit's files changed on disk after it loaded (%s). Reload to use them." % os.path.basename(f))
    try:
        changed = common.maya_fo4("user_paths").rig_tools_changed() if common else []
    except Exception:
        changed = []
    if changed:
        lines.append("The rig's tools changed on disk (%s). Reload to use them." % ", ".join(changed[:4]))
    return lines


def reload_roots():
    """Folders whose modules a Reload forgets: the four packages' folders and the rig's tools folder (fo4_rig_tools and
    its siblings: fo4rig_as_mirror, fo4_panel, fo4_selector, fo4rig_root ...), as normalised paths."""
    import os
    roots = set()
    for name in PACKAGES + ("fo4_rig_tools",):
        m = sys.modules.get(name)
        f = getattr(m, "__file__", None)
        if f:
            roots.add(os.path.normcase(os.path.dirname(os.path.abspath(f))))
    return roots


def reload_modules():
    """The names of the loaded modules a Reload forgets (by package name and by file location, see reload_roots)."""
    import os
    roots = reload_roots()
    out = []
    for name, mod in list(sys.modules.items()):
        if mod is None:
            continue
        top = name.split(".")[0]
        f = getattr(mod, "__file__", None)
        under = False
        if f:
            d = os.path.normcase(os.path.dirname(os.path.abspath(f)))
            under = any(d == r or d.startswith(r + os.sep) for r in roots)
        if top in PACKAGES or name in EXTRA_MODULES or name == "fo4_rig_tools" or under:
            out.append(name)
    return sorted(out)


def reload_and_show(tool=None):
    """Load everything the toolkit runs on again and reopen the window where it was: every module of f4_toolkit, maya_fo4,
    maya_fo4_pa and fo4hkx, the rig's tools modules loaded from the rig folder, the launcher. Before that the window and
    the guide close (their jobs and callbacks go, maya_fo4.jobs), and AdvancedSkeleton's Mirror wrapper the toolkit
    started is given back so the new code installs its own (rig_axes.session_start). The patched Hax exporter is not
    reloaded: Maya keeps the module it loaded (restart Maya after an install that changed it). Returns the new window."""
    import maya.cmds as cmds
    if tool is None:
        # Reopen on the page on show now (the saved last tool can be reset when Maya rebuilds the panel).
        try:
            from . import window as _w
            live = _w.instance()
            tool = live.current_tool() if live is not None and hasattr(live, "current_tool") else None
        except Exception:
            tool = None
    guide_open = False
    try:
        from .guide import viewer
        g = viewer.instance()
        guide_open = g is not None and g.isVisible()
        if g is not None:
            g.close()
    except Exception:
        pass
    try:
        from . import window
        window.close()
    except Exception:
        pass
    try:
        # The rig's AS Mirror watcher runs old code until it is stopped: give it back when the toolkit started it.
        from maya_fo4 import jobs
        mirror = sys.modules.get("fo4rig_as_mirror")
        if jobs.flag("as_mirror_fix_by_toolkit") and mirror is not None and hasattr(mirror, "uninstall"):
            mirror.uninstall()
            jobs.flag("as_mirror_fix_by_toolkit", None)
    except Exception as e:
        cmds.warning("[F4 Toolkit] the AS Mirror fix was not given back before the reload: %s" % e)
    gone = reload_modules()
    for name in gone:
        # The exporter parks sampled clips in maya_fo4.exporter between two steps of an export. No export runs while
        # someone presses Reload (the installer waits for one, maya_fo4.session), so nothing is lost.
        sys.modules.pop(name, None)
    import importlib
    importlib.invalidate_caches()
    fresh = importlib.import_module(__name__)
    fresh._last_reload = gone
    w = fresh.show(tool)
    try:
        from maya_fo4 import session
        session.note_loaded_update()
    except Exception:
        pass
    if guide_open:
        try:
            from f4_toolkit import guide as fresh_guide
            fresh_guide.show()
        except Exception:
            pass
    return w


def safe_launch():
    """Shelf button entry. Shows the window and reports a failure instead of raising. After an update (update_notes says
    the code on disk is newer) it reloads everything first, as the Reload button does, and reopens the window on the
    same tool; while an import or export runs it only shows the window, whose note offers Reload. With nothing new it
    raises the open window as it is."""
    try:
        if update_notes():
            busy = False
            try:
                from . import common
                busy = common.maya_fo4("session").is_busy()
            except Exception:
                pass
            if not busy:
                reload_and_show(None)          # reopens on the tool on show now (reload_and_show)
                return True
        show()
        return True
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        try:
            import maya.cmds as cmds
            cmds.warning("F4 Toolkit could not open: %s" % e)
        except Exception:
            pass
        return False
