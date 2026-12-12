"""
Export Process: Fallout 4 (HKX)
Maya 2025 (Python 3, PySide6)

Registers the "Fallout 4" process with the Hax Game Exporter settings system. The exporter
re-executes this file on every export and every time the settings dialog opens, so it
keeps no state and does no work at import. Everything else is in the maya_fo4 package,
which stays loaded between the per-clip step and the step after the export loop.

How the animation gets from the scene to the file:
  1. Per clip, inside the export loop (needs the hook patch in hax_fo4/patches): the game
     skeleton is sampled straight from the scene. No FBX is parsed and nothing is baked.
  2. After the loop: root motion, additive, annotations from timeline bookmarks, then
     the HKX is written next to the FBX and checked.

Without the hook patch the process still works: it samples after the loop from the clip
ranges, and the log says what that misses.
"""

from __future__ import print_function
import os
import sys
import traceback

try:
    from PySide6 import QtWidgets
    PYSIDE_VERSION = 6
except ImportError:
    try:
        from PySide2 import QtWidgets
        PYSIDE_VERSION = 2
    except ImportError:
        PYSIDE_VERSION = None

try:
    import HaxExporterSettings
except ImportError:
    HaxExporterSettings = None

# Process ID and display name
PROCESS_ID = "fallout4"
PROCESS_NAME = "Fallout 4"

# Tells a patched HaxExporterSettings.py that this process has a per-clip step.
# The exporter reads this line as text. Keep it at the top level, on one line.
HAX_PROCESS_CLIP_STEP = "fallout4"

PACKAGE_NAME = "maya_fo4"
PATH_FILE = "hax_fo4_path.txt"


def log_message(message):
    """Log a message"""
    print("[Fallout 4 Export] " + str(message))


def find_package_folder():
    """
    Folder that holds the maya_fo4 package (and fo4hkx beside it), or None.

    Looked for in this order: the HAX_FO4_HOME environment variable, a path written in
    hax_fo4_path.txt next to this file (development setups), then
    hax_exporter_data/fo4, where install_fo4_tools.py puts it.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [os.environ.get("HAX_FO4_HOME", "")]
    try:
        with open(os.path.join(here, PATH_FILE), "r") as f:
            candidates.append(f.read().strip())
    except Exception:
        pass
    candidates.append(os.path.join(os.path.dirname(here), "fo4"))
    for folder in candidates:
        if folder and os.path.isfile(os.path.join(folder, PACKAGE_NAME, "__init__.py")):
            return os.path.normpath(folder)
    return None


def load_package():
    """Import maya_fo4.exporter. Raises with a clear message when the package is missing."""
    folder = find_package_folder()
    if folder is None:
        raise ImportError("The Fallout 4 process needs the F4 Animation Toolkit, which is not installed. Get it from "
                          "https://github.com/DCCStudios/F4AnimationToolkit and run its install.bat (or set "
                          "HAX_FO4_HOME to the folder that holds maya_fo4).")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import importlib
    return importlib.import_module(PACKAGE_NAME + ".exporter")


def report_failure(message):
    """Make a failure visible: the log, Maya's script editor as a warning, and a dialog in the GUI.

    The exporter shows its own "All exports completed successfully!" before this process runs,
    so a printed line alone would leave the animator thinking the HKX files were written."""
    text = "Fallout 4 export: no HKX was written. %s" % message
    log_message("ERROR: " + text)
    try:
        import maya.cmds as cmds
        cmds.warning("[Fallout 4 Export] " + text)
        if not cmds.about(batch=True) and not os.environ.get("HAX_FO4_NO_DIALOG"):
            cmds.confirmDialog(title="Fallout 4 HKX Export", message=text, button=["OK"], defaultButton="OK",
                               cancelButton="OK", dismissString="OK", icon="critical")
    except Exception:
        pass


def process_clip_in_scene(context):
    """Per-clip step: sample the game skeleton while the exporter's clip setup is live."""
    try:
        module = load_package()
    except Exception as e:
        log_message("ERROR: %s" % str(e))
        try:
            import maya.cmds as cmds
            cmds.warning("[Fallout 4 Export] %s" % str(e))
        except Exception:
            pass
        return False
    return module.clip_step(context)


def process_exported_files(fbx_paths):
    """Step after the export loop: write one HKX per exported clip."""
    try:
        module = load_package()
    except Exception as e:
        log_message(traceback.format_exc())
        report_failure(str(e))
        return False
    try:
        return module.process_files(fbx_paths)
    except Exception as e:
        log_message(traceback.format_exc())
        report_failure("The process stopped with an error: %s" % str(e))
        return False


if PYSIDE_VERSION:
    class Fallout4SettingsWidget(QtWidgets.QWidget):
        """Settings widget for the Fallout 4 process. Hosts the panel from maya_fo4.exporter_ui."""

        def __init__(self, parent=None):
            super(Fallout4SettingsWidget, self).__init__(parent)
            layout = QtWidgets.QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            self.panel = None
            try:
                load_package()
                import importlib
                ui = importlib.import_module(PACKAGE_NAME + ".exporter_ui")
                self.panel = ui.Fallout4SettingsPanel(self)
                layout.addWidget(self.panel)
            except Exception as e:
                log_message("Could not build the settings panel: %s" % str(e))
                log_message(traceback.format_exc())
                label = QtWidgets.QLabel("The Fallout 4 settings panel could not load:\n%s" % str(e))
                label.setWordWrap(True)
                label.setStyleSheet("color: #e06060;")
                layout.addWidget(label)

        def validate(self):
            return self.panel.validate() if self.panel is not None else False

        def save_settings(self):
            if self.panel is not None:
                self.panel.save_settings()
else:
    Fallout4SettingsWidget = None


# Register this export process with the settings system
if HaxExporterSettings:
    try:
        # A patched HaxExporterSettings takes the per-clip step and the bake rule
        HaxExporterSettings.register_export_process(
            PROCESS_ID,
            PROCESS_NAME,
            Fallout4SettingsWidget,
            process_exported_files,
            clip_func=process_clip_in_scene,
            blocks_scene_bake=True
        )
    except TypeError:
        HaxExporterSettings.register_export_process(
            PROCESS_ID,
            PROCESS_NAME,
            Fallout4SettingsWidget,
            process_exported_files
        )
        log_message("The exporter has no per-clip hook. Apply hax_fo4/patches for exact sampling.")
    log_message("Registered Fallout 4 export process")
