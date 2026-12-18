"""The F4 Toolkit window: a home page built from the tool registry, and one page per tool.

It sits in a Maya workspaceControl, so it docks, floats, and Maya remembers where it was.
There is one instance. show() brings it forward. Tool panels are built the first time
they are opened, and a tool that fails to build shows its error instead of a panel.
"""
import os
import sys
import textwrap
import traceback

import maya.cmds as cmds
import maya.OpenMayaUI as omui

from . import TITLE, __version__
from . import common
from . import registry
from .common import QtCore, QtGui, QtWidgets, wrapInstance

WORKSPACE = "F4ToolkitWorkspaceControl"
ROOT_NAME = "F4ToolkitRoot"
_instance = None


def _ui_script():
    """What Maya runs to refill the panel when it restores its layout at startup."""
    parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return ("import sys\np = r'%s'\nif p not in sys.path: sys.path.insert(0, p)\n"
            "try:\n    import f4_toolkit\n    f4_toolkit.restore()\nexcept Exception as e:\n"
            "    print('[F4 Toolkit] could not restore the panel: %%s' %% e)\n" % parent)


SETTINGS_PAGE = "__settings__"
AUTO = "__selection__"
AUTO_LABEL = "Automatic: the rig you have selected"


def _help_button(parent, topic):
    """The guide viewer's "?" for a topic (f4_toolkit.guide.help_button, built by another lane), or None when the viewer
    is not installed. Never raises."""
    try:
        from . import guide
        fn = getattr(guide, "help_button", None)
        return fn(parent, topic) if callable(fn) else None
    except Exception:
        return None


class RigRow(QtWidgets.QWidget):
    """The header line that says which rig the toolkit's tools act on ("Working on").

    One rig: its name as plain text with a status dot. Several: a choice, Automatic first (the rig of the selection),
    which shows the rig it resolves to right in the closed box. No rig: says so, with buttons that open the human or the
    power armor rig scene, or a game skeleton scene for imports without a rig. Below it, the states the scene needs
    acting on: a rig reference that is not loaded (Repair), and animation made on older control axes (Convert)."""

    def __init__(self, toolkit):
        super(RigRow, self).__init__()
        self.toolkit = toolkit
        self.rigs = []
        self.last_auto = None           # the namespace Automatic resolved to last, kept while nothing of a rig is selected
        self._fill_count = 0
        self._state_key = None
        lay = QtWidgets.QVBoxLayout(self)
        common.margins(lay, 0, spacing=4)
        top = QtWidgets.QHBoxLayout()
        common.margins(top, 0, spacing=6)
        lay.addLayout(top)
        self.label = QtWidgets.QLabel("Working on:")
        self.label.setToolTip("The toolkit's tools act on this rig.")
        self.dot = QtWidgets.QLabel("●")
        self.dot.setProperty("f4", "dot-ok")
        self.name = QtWidgets.QLabel("")
        self.name.setProperty("f4", "rig-name")
        self.name.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.combo = QtWidgets.QComboBox()
        common.fit_combo(self.combo, 16)
        self.combo.setToolTip("The toolkit's tools act on this rig. Automatic follows your selection: select any control of a "
                              "rig and the tools work on that rig.")
        self.combo.currentIndexChanged.connect(lambda *_: self.toolkit._rig_changed())
        top.addWidget(self.label)
        top.addWidget(self.dot)
        top.addWidget(self.name, 1)
        top.addWidget(self.combo, 1)
        self.help = _help_button(self, "rig picker")
        if self.help is not None:
            top.addWidget(self.help)
        self.state = common.note("")
        lay.addWidget(self.state)
        self.buttons = QtWidgets.QWidget()
        bl = common.FlowLayout(self.buttons)          # wraps at a large text size instead of widening the toolkit
        bl.setContentsMargins(0, 0, 0, 0)
        self.open_human = common.button("Open the human rig", lambda: self.open_rig("human"),
                                        "Start a new animation scene with the human rig (FO4_Rig_Final.ma from the rig folder). "
                                        "Asks first when the open scene has unsaved changes.")
        self.open_pa = common.button("Open the power armor rig", lambda: self.open_rig("pa"),
                                     "Start a new animation scene with the power armor rig (FO4_PA_Rig_Final.ma from the rig folder). "
                                     "Asks first when the open scene has unsaved changes.")
        self.open_skeleton = common.button("Game skeleton only (no rig)", self.open_skeleton_scene,
                                           "Open FO4_BaseScene.ma, the game skeleton without a rig, for HKX imports that key the "
                                           "game joints directly. Asks first when the open scene has unsaved changes.")
        self.repair = common.button("Repair rig reference", self.repair_reference,
                                    "Load the FO4 rig references of this scene that did not load, from the rig folder, keeping your animation.")
        self.convert = common.button("Convert scene to this rig...", self.convert_axes,
                                     "Open Rig utilities and convert this scene's animation to the rig's control axes.")
        for b in (self.open_human, self.open_pa, self.open_skeleton, self.repair, self.convert):
            bl.addWidget(b)
        lay.addWidget(self.buttons)

    # ---- reading the scene
    def scan(self):
        try:
            self.rigs = common.maya_fo4("rig_utils").rigs()
        except Exception:
            self.rigs = []
        return self.rigs

    def _selected_ns(self):
        try:
            return common.maya_fo4("rig_utils").rig_of_selection()
        except Exception:
            return None

    def _rig_by_ns(self, ns):
        for r in self.rigs:
            if r["namespace"] == ns:
                return r
        return None

    def fill(self):
        """Rebuild the choice from the scene, keeping what was picked."""
        keep = self.combo.currentData()
        self._fill_count += 1
        self.scan()
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItem(AUTO_LABEL, AUTO)
        self.combo.setItemData(0, "Follows your selection: the tools work on the rig whose control you select. With one rig "
                                  "in the scene, that rig.", QtCore.Qt.ToolTipRole)
        for r in self.rigs:
            self.combo.addItem(r["name"], r["namespace"])
            self.combo.setItemData(self.combo.count() - 1, r["details"], QtCore.Qt.ToolTipRole)
        index = self.combo.findData(keep) if keep is not None else 0
        self.combo.setCurrentIndex(index if index >= 0 else 0)
        self.combo.blockSignals(False)
        if self.last_auto is not None and self._rig_by_ns(self.last_auto) is None:
            self.last_auto = None
        return self.resolve()

    def resolve(self):
        """Work out the target from the choice and the selection, show it, and hand it to the tools. Returns
        (namespace or None, resolved)."""
        data = self.combo.currentData()
        rigs = self.rigs
        ns, resolved, how = None, False, ""
        if not rigs:
            reason = common.NO_RIG_IN_SCENE
        elif data not in (AUTO, None) and self._rig_by_ns(data) is not None:
            ns, resolved, how = data, True, "picked"
            reason = ""
        else:
            sel = self._selected_ns()
            if sel is not None and self._rig_by_ns(sel) is not None:
                ns, resolved, how = sel, True, "selection"
                self.last_auto = sel
            elif len(rigs) == 1:
                ns, resolved, how = rigs[0]["namespace"], True, "only"
            elif self.last_auto is not None:
                ns, resolved, how = self.last_auto, True, "last"
            reason = "" if resolved else common.NO_RIG_CHOSEN
        common.set_rig_choice(ns, resolved, reason)
        self._show(ns, resolved, how)
        return ns, resolved

    def _show(self, ns, resolved, how):
        rigs = self.rigs
        rig = self._rig_by_ns(ns) if resolved else None
        single = len(rigs) == 1
        self.name.setVisible(len(rigs) <= 1)
        self.combo.setVisible(len(rigs) > 1)
        if not rigs:
            skel = self._skeleton_only()
            try:
                unloaded = bool(common.maya_fo4("rig_reference").unresolved())
            except Exception:
                unloaded = False
            self.dot.setVisible(skel or unloaded)
            self.name.setText("The rig is not loaded" if unloaded else "Game skeleton only (no rig)" if skel else "No FO4 rig in this scene")
            self.name.setToolTip("This scene refers to a rig file that did not load: Repair rig reference below loads it." if unloaded else
                                 "The HKX importer keys the game joints of this scene directly (Import onto: The game skeleton's joints)."
                                 if skel else "Open a rig scene with the buttons below.")
            self._dot("warn" if skel and not unloaded else "bad")
        elif single:
            self.dot.setVisible(True)
            self.name.setText(rigs[0]["name"])
            self.name.setToolTip("The toolkit's tools act on this rig.\n\n" + rigs[0]["details"])
            self._dot("ok")
        else:
            self.dot.setVisible(True)
            if self.combo.currentData() in (AUTO, None):
                text = {"selection": "Automatic: %s",
                        "last": "Automatic: %s (selected last)",
                        "only": "Automatic: %s"}.get(how, "Automatic: %s")
                self.combo.setItemText(0, text % rig["name"] if rig else "Automatic: select a control of the rig to work on")
                self._dot("ok" if rig else "warn")
            else:
                self.combo.setItemText(0, AUTO_LABEL)
                self._dot("ok")
            self.combo.setToolTip("The toolkit's tools act on this rig." + ("\n\n" + rig["details"] if rig else
                                  "\n\nAutomatic follows your selection: select any control of a rig."))
        # The scene states (reference, conversion) are read again only when the target changed or the scene was re-read,
        # not on every selection change.
        key = (ns, resolved, len(rigs), self._fill_count)
        if key != self._state_key:
            self._state_key = key
            self._states(rigs)

    def _dot(self, kind):
        self.dot.setProperty("f4", "dot-" + kind)
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)
        self.dot.setToolTip({"ok": "Ready: the tools have a rig to act on.",
                             "warn": "The tools have no rig to act on yet." if self.rigs else "No rig: only HKX imports onto the game skeleton work.",
                             "bad": "No FO4 rig in this scene."}[kind])

    def _skeleton_only(self):
        try:
            gs = common.maya_fo4("scene").find_game_skeleton()
            return bool(gs and gs.joints)
        except Exception:
            return False

    def _states(self, rigs):
        notes, show = [], set()
        try:
            missing = common.maya_fo4("rig_reference").unresolved()
        except Exception:
            missing = []
        if missing:
            notes.append("A rig reference of this scene is not loaded (%s). Repair loads it from the rig folder."
                         % ", ".join(os.path.basename(raw) for _rn, raw in missing[:2]))
            show.add(self.repair)
        need = None
        ns = common.rig_namespace()
        if rigs and ns is not None:
            try:
                ax = common.maya_fo4("rig_axes")
                conv = ax.scene_conversions(ns) if ax.has_control_axes(ns) else None
                need = conv
            except Exception:
                need = None
        if need:
            notes.append("This scene's animation was made on rig %s; the rig is now %s. Convert it (%s) so the game joints keep "
                         "their pose and motion." % (need[0], need[1], " and ".join(common.maya_fo4("rig_axes").STEP_LABELS[k] for k in need[2])))
            show.add(self.convert)
        if not rigs:
            notes.append("Open a rig to animate, or the game skeleton alone to import HKX clips onto its joints.")
            show.update((self.open_human, self.open_pa, self.open_skeleton))
        elif not common.rig_choice()["resolved"]:
            notes.append(common.NO_RIG_CHOSEN)
        self.state.setText(" ".join(notes))
        self.state.setVisible(bool(notes))
        for b in (self.open_human, self.open_pa, self.open_skeleton, self.repair, self.convert):
            b.setVisible(b in show)
        self.buttons.setVisible(bool(show))

    # ---- actions
    def _confirm_discard(self, title):
        if not cmds.file(query=True, modified=True):
            return True
        answer = QtWidgets.QMessageBox.question(self, title, "The open scene has unsaved changes. Discard them?")
        return answer == QtWidgets.QMessageBox.StandardButton.Yes

    def _rig_folder(self):
        try:
            return common.maya_fo4("rig_reference").rig_folder()
        except Exception:
            return None

    def open_rig(self, kind):
        ru = common.maya_fo4("rig_utils")
        folder = self._rig_folder()
        path = os.path.join(folder, ru.FINAL_SCENES[kind]) if folder else ""
        if not path or not os.path.isfile(path):
            QtWidgets.QMessageBox.warning(self, TITLE, "%s was not found in the rig folder (%s). Set the rig folder in Settings, "
                                          "Locations." % (ru.FINAL_SCENES[kind], folder or "not set"))
            return None
        if not self._confirm_discard("Open the %s rig" % ("power armor" if kind == "pa" else "human")):
            return None
        try:
            ru.new_animation_scene(path, "")
        except Exception as e:
            print(traceback.format_exc())
            QtWidgets.QMessageBox.warning(self, TITLE, "The rig scene could not open:\n%s" % e)
            return None
        self.toolkit.refresh_rigs()
        return path

    def open_skeleton_scene(self):
        folder = self._rig_folder()
        path = os.path.join(folder, "FO4_BaseScene.ma") if folder else ""
        if not path or not os.path.isfile(path):
            QtWidgets.QMessageBox.warning(self, TITLE, "FO4_BaseScene.ma was not found in the rig folder (%s)." % (folder or "not set"))
            return None
        if not self._confirm_discard("Game skeleton only"):
            return None
        cmds.file(path, open=True, force=True)
        # A new name (not saved yet), so a save never writes over the shipped base scene; as Scene setup names new scenes.
        cmds.file(rename=os.path.join(folder, "FO4_Skeleton_Animation.ma"))
        self.toolkit.refresh_rigs()
        importer = self.toolkit.widgets.get("hkx_importer")
        if importer is not None and hasattr(importer, "target"):
            importer.target.setCurrentIndex(importer.target.findData("skeleton"))
        return path

    def repair_reference(self):
        try:
            common.maya_fo4("rig_reference").repair(log=lambda m: print("[F4 Toolkit] " + m))
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, TITLE, "The rig reference could not be repaired:\n%s" % e)
        self.toolkit.refresh_rigs()

    def convert_axes(self):
        if self.toolkit.open_tool("rig_utilities"):
            panel = self.toolkit.widgets.get("rig_utilities")
            if panel is not None and hasattr(panel, "convert_axes"):
                panel.convert_axes()
        self.toolkit.refresh_rigs()


class SettingsPanel(QtWidgets.QWidget):
    """The toolkit's own per-user settings: the text size (live, saved in settings.json) and a link to the Locations
    dialog, which holds the folders the tools read from and the texture cache."""

    def __init__(self, toolkit):
        super(SettingsPanel, self).__init__()
        self.toolkit = toolkit
        lo, hi = common.TEXT_SCALE_RANGE
        step = common.TEXT_SCALE_STEP
        lay = QtWidgets.QVBoxLayout(self)
        common.margins(lay, 0, spacing=8)

        frame, box = common.section("Text size")
        box.addWidget(common.note("The size of all text in the toolkit, its panels, dialogs and tooltips. 100 %% is the "
                                  "toolkit's first size; the default is %d %%. It changes as you drag and is saved for "
                                  "you when you let go." % int(round(common.DEFAULT_TEXT_SCALE * 100))))
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(int(round(lo * 100)), int(round(hi * 100)))
        self.slider.setSingleStep(int(round(step * 100)))
        self.slider.setPageStep(int(round(step * 100)) * 2)
        self.slider.setTickInterval(int(round(step * 100)) * 2)
        self.slider.setValue(int(round(common.text_scale() * 100)))
        self.slider.setToolTip("Text size, %d %% to %d %% in steps of %d %%." % (lo * 100, hi * 100, step * 100))
        self.percent = QtWidgets.QLabel()
        self.percent.setProperty("f4", "section-label")
        self.reset = common.button("Reset to default", self.reset_default,
                                   "Back to %d %%, the default text size." % int(round(common.DEFAULT_TEXT_SCALE * 100)))
        box.addWidget(common.row(self.percent, self.slider, stretch=False))
        box.addWidget(common.row(self.reset))
        lay.addWidget(frame)

        frame, box = common.section("Locations")
        path = ""
        try:
            path = common.maya_fo4("user_paths").settings_path()
        except Exception:
            pass
        box.addWidget(common.note("The folders the tools read from (the game's Data folder, extracted meshes and textures, "
                                  "AdvancedSkeleton, the rig's tools) and the texture cache are set in the Locations dialog. "
                                  "Your settings are kept in %s, outside the installed tools, so a reinstall keeps them."
                                  % (path or "the toolkit data folder")))
        box.addWidget(common.row(common.button("Locations...", self.open_locations, "Open the Locations dialog")))
        lay.addWidget(frame)

        # AdvancedSkeleton: found, or downloaded from its makers' site on request (maya_fo4.as_install).
        frame, box = common.section("AdvancedSkeleton")
        self.as_info = common.note("")
        box.addWidget(self.as_info)
        self.as_button = common.button("Set up AdvancedSkeleton...", lambda: install_advanced_skeleton(self, ask=False),
                                       "Asks whether you already have AdvancedSkeleton. Yes: pick your AdvancedSkeleton.mel. No: "
                                       "download the version the rigs were built with from animationstudios.com.au into the "
                                       "toolkit's data folder. Either way you choose the shelf for its five buttons. Free for "
                                       "non-commercial use; commercial use needs a licence from its makers.")
        self.as_shelf_button = common.button("Add the missing shelf buttons...", lambda: add_advanced_skeleton_buttons(self),
                                             "Adds the AdvancedSkeleton shelf buttons no shelf has yet (AdvancedSkeleton, "
                                             "Selector:biped, Selector:face, picker, panel), on the current shelf or a shelf "
                                             "of their own.")
        box.addWidget(common.row(self.as_button, self.as_shelf_button))
        lay.addWidget(frame)
        self.show_as_info()

        # Update from the folder the toolkit was installed from, with the options of that install, while Maya runs.
        frame, box = common.section("Update")
        self.update_info = common.note("")
        box.addWidget(self.update_info)
        self.update_button = common.button("Update the toolkit from the project folder", self.update_from_project,
                                           "Run the installer of the folder this toolkit was installed from, with the same scripts "
                                           "folder, rig folder and textures setting, then reload the toolkit. Maya stays open; the "
                                           "open scene is not touched.")
        box.addWidget(common.row(self.update_button))
        self.update_log = QtWidgets.QPlainTextEdit()
        self.update_log.setReadOnly(True)
        common.sized(self.update_log, "setMinimumHeight", 120)
        self.update_log.setVisible(False)
        box.addWidget(self.update_log)
        lay.addWidget(frame)
        lay.addStretch()
        self._process = None
        self._show_update_info()

        # Debounced: a drag applies the size a moment after the slider stops moving, so dragging stays smooth.
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._apply_pending)
        self.slider.valueChanged.connect(self._moved)
        self.slider.sliderReleased.connect(self._released)
        self._show_percent(self.slider.value())

    def show_as_info(self):
        try:
            asi = common.maya_fo4("as_install")
            have = asi.found()
        except Exception as e:
            self.as_info.setText("AdvancedSkeleton could not be looked for: %s" % e)
            return
        try:
            missing = asi.addable(have) if have else []
            gone = asi.unavailable(have) if have else []
        except Exception:
            missing, gone = None, []
        if have:
            text = ("Found: %s. The rig's AdvancedSkeleton tools (picker, Selector, Control Panel, Mirror, MoCap Matcher) "
                    "use it." % have)
            if missing is None:
                text += " The shelves could not be checked for its buttons."
            elif missing:
                text += " Shelf buttons not on any shelf yet: %s." % ", ".join(missing)
            elif not gone:
                text += " All five of its shelf buttons are on a shelf."
            if gone:
                text += (" This AdvancedSkeleton is too old to have: %s. %s" % (", ".join(gone), asi.UPDATE_HINT))
            self.as_info.setText(text)
        else:
            self.as_info.setText("Not found. The rig plays, imports and exports without it; the picker, Selector, Control Panel, "
                                 "Mirror and the mocap retarget need it. %s" % asi.LICENCE)
        common.depends(self.as_button, not have, "AdvancedSkeleton is already set up. To use a different copy, change "
                       "advanced_skeleton_mel in Locations.")
        common.depends(self.as_shelf_button, bool(have) and missing != [],
                       "Every AdvancedSkeleton shelf button this version has is already on a shelf." if have
                       else "Set up AdvancedSkeleton first.")

    def _show_percent(self, value):
        self.percent.setText("%d %%" % value)
        self.reset.setEnabled(abs(value / 100.0 - common.DEFAULT_TEXT_SCALE) > 1e-6)

    def _moved(self, value):
        self._show_percent(value)
        self._timer.start()

    def _apply_pending(self):
        # While the slider is held: live, not saved. A keyboard or click step (slider not held): live and saved.
        if not common.alive(self) or not common.alive(self.toolkit):
            return                          # the debounce outlived the settings page or the toolkit
        self.toolkit.set_text_scale(self.slider.value() / 100.0, save=not self.slider.isSliderDown())

    def _released(self):
        self._timer.stop()
        self.toolkit.set_text_scale(self.slider.value() / 100.0, save=True)

    def reset_default(self):
        self.slider.setValue(int(round(common.DEFAULT_TEXT_SCALE * 100)))
        self._timer.stop()
        self.toolkit.set_text_scale(common.DEFAULT_TEXT_SCALE, save=True)

    def install_record(self):
        """(command line, release folder, None) to update from, or (None, None, the reason it cannot)."""
        session = common.maya_fo4("session")
        data = session.data_folder()
        if data is None:
            return None, None, "This toolkit runs from a source tree, not an install: there is nothing to update."
        manifest = os.path.join(data, "fo4", "install_manifest.json")
        try:
            import json
            with open(manifest, "r", encoding="utf-8") as fh:
                m = json.load(fh)
        except (OSError, ValueError):
            return None, None, "The install record (%s) cannot be read, so the toolkit does not know where it came from." % manifest
        source = m.get("source") or ""
        installer = os.path.join(source, "install_fo4_tools.py")
        if not os.path.isfile(installer):
            return None, source, ("The folder this toolkit was installed from (%s) is gone or has no installer, so there is nothing "
                                  "to update from. Run install_fo4_tools.py from the new release folder instead." % (source or "?"))
        mayapy = os.path.join(os.path.dirname(sys.executable), "mayapy.exe" if os.name == "nt" else "mayapy")
        if not os.path.isfile(mayapy):
            return None, source, "Maya's Python (%s) was not found, so the installer cannot run from here." % mayapy
        cmd = [mayapy, installer, "install", "--scripts", os.path.dirname(data)]
        cmd += ["--rig", m["rig_folder"]] if m.get("rig_folder") else ["--no-rig"]
        if m.get("textures") in ("copy", "in-place", "skip"):
            cmd += ["--textures", m["textures"]]
        return cmd, source, None

    def _show_update_info(self):
        try:
            cmd, source, why = self.install_record()
        except Exception as e:
            cmd, source, why = None, None, "The install record cannot be read: %s" % e
        if why:
            self.update_info.setText(why)
            common.depends(self.update_button, False, why)
        else:
            self.update_info.setText("Installed from %s. Updating runs its installer with the options of that install, while Maya "
                                     "stays open, then reloads the toolkit." % source)
            common.depends(self.update_button, True, "")

    def update_from_project(self):
        """Run the installer in a subprocess (QProcess, so Maya stays responsive), show its output, then reload."""
        cmd, _source, why = self.install_record()
        if why:
            self.update_info.setText(why)
            return False
        if self._process is not None:
            return False
        self.update_log.setVisible(True)
        self.update_log.setPlainText("Running: %s\n" % " ".join('"%s"' % c if " " in c else c for c in cmd))
        proc = QtCore.QProcess(self)
        env = QtCore.QProcessEnvironment.systemEnvironment()
        for k in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"):
            env.remove(k)
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(lambda: self.update_log.appendPlainText(
            bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").rstrip()))
        proc.finished.connect(self._update_finished)
        self._process = proc
        common.depends(self.update_button, False, "The installer is running.")
        proc.start(cmd[0], cmd[1:])
        return True

    def _update_finished(self, code, _status=None):
        proc, self._process = self._process, None
        if not common.alive(self):
            return
        common.depends(self.update_button, True, "")
        if code == 0:
            self.update_log.appendPlainText("The install finished. Reloading the toolkit...")
            if common.alive(self.toolkit):
                self.toolkit.reload()
        else:
            self.update_log.appendPlainText("The installer stopped with code %s; the toolkit was not reloaded. Its lines above say "
                                            "why." % code)

    def open_locations(self):
        try:
            common.maya_fo4("user_paths").show_locations_dialog(self)
        except Exception as e:
            print(traceback.format_exc())
            QtWidgets.QMessageBox.warning(self, TITLE, "The Locations dialog could not open:\n%s" % e)


class CurrentPageStack(QtWidgets.QStackedWidget):
    """A page stack sized by the page on show only. Qt's own stack takes the largest minimum of every page, so one wide
    page would keep the whole toolkit from being narrower than it."""

    def minimumSizeHint(self):
        w = self.currentWidget()
        return w.minimumSizeHint() if w is not None else super(CurrentPageStack, self).minimumSizeHint()

    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super(CurrentPageStack, self).sizeHint()


class ToolkitWidget(QtWidgets.QWidget):

    def keyPressEvent(self, event):
        # Enter and Return stop here. A number box or a text field takes the key and then passes it on (Qt's spin boxes
        # ignore it after use), and Maya's main window runs the Script Editor's current tab on the numeric keypad's
        # Enter: with anything but code in that tab, every value typed into the toolkit ended in "# Error: invalid
        # syntax" in the Script Editor.
        if event.key() in (QtCore.Qt.Key_Enter, QtCore.Qt.Key_Return):
            event.accept()
            return
        super(ToolkitWidget, self).keyPressEvent(event)
    def __init__(self, parent=None, extra_tool_folders=None):
        super(ToolkitWidget, self).__init__(parent)
        self.setObjectName(ROOT_NAME)
        self.setProperty("f4TextScale", common.text_scale())
        self.setStyleSheet(common.style())
        self.specs = registry.discover(extra_tool_folders)
        self.pages = {}             # tool id -> index in the stack
        self.areas = {}             # tool id -> the scroll area of its page
        self.widgets = {}           # tool id -> the tool's own widget
        self.build_errors = {}      # tool id -> text
        self._build()
        common.apply_text_scale(self)
        # Live update: this Maya says it has the toolkit loaded (an installer then updates without asking for Maya to
        # close), and a timer looks for an install or a rig tools change and offers Reload (_check_updates).
        self._shelf_added = set()
        register_session()
        self._update_timer = QtCore.QTimer(self)
        self._update_timer.setInterval(2000)
        self._update_timer.timeout.connect(self._check_updates)
        self._update_timer.start()
        QtCore.QTimer.singleShot(0, self._check_updates)

    def set_text_scale(self, scale, save=True):
        """Change the toolkit's text size live (every panel, open or opened later). Returns the value used."""
        s = common.set_text_scale(scale, save=save)
        common.apply_text_scale(self, s)
        for tool_id, b in self.tool_buttons.items():
            spec = self.spec(tool_id)
            if spec is not None:
                b.setText(self._tool_text(spec))
        return s

    # ---- layout
    def _build(self):
        outer = QtWidgets.QVBoxLayout(self)
        common.margins(outer, 10, spacing=8)
        title = QtWidgets.QLabel(TITLE)
        title.setProperty("f4", "title")
        title.setAlignment(QtCore.Qt.AlignCenter)
        outer.addWidget(title)
        version = QtWidgets.QLabel("Version %s. Fallout 4 animation tools for Maya" % __version__)
        version.setProperty("f4", "version")
        version.setAlignment(QtCore.Qt.AlignCenter)
        outer.addWidget(version)

        self.rig_row = RigRow(self)
        self.rig = self.rig_row.combo          # the choice itself (scripts and tests pick a rig through pick_rig)
        outer.addWidget(self.rig_row)
        # The update note: shown when an installer updated this toolkit while it was loaded, or the rig's tools changed on
        # disk. Non-modal; Reload loads the new code (f4_toolkit.reload_and_show).
        self.update_note = QtWidgets.QFrame()
        self.update_note.setProperty("f4", "update-note")
        note_lay = QtWidgets.QHBoxLayout(self.update_note)
        common.margins(note_lay, 6)
        self.update_text = QtWidgets.QLabel("")
        self.update_text.setWordWrap(True)
        self.update_reload = common.button("Reload", self.reload, "Load the new code now (every toolkit module and the rig's tools)",
                                           "primary")
        note_lay.addWidget(self.update_text, 1)
        note_lay.addWidget(self.update_reload)
        self.update_note.setVisible(False)
        outer.addWidget(self.update_note)
        self.refresh_rigs()
        self._watch_scene()

        self.bar = QtWidgets.QWidget()
        bar = QtWidgets.QHBoxLayout(self.bar)
        common.margins(bar, 0)
        self.back = common.button("Back to the tools", self.show_home, "Back to the list of tools")
        self.page_title = QtWidgets.QLabel("")
        self.page_title.setProperty("f4", "section-label")
        bar.addWidget(self.back)
        bar.addWidget(self.page_title, 1)
        # The guide section of the page on show (the viewer maps every tool id and the Settings page to a section).
        self.page_help = _help_button(self.bar, self._page_topic)
        if self.page_help is not None:
            bar.addWidget(self.page_help)
        outer.addWidget(self.bar)

        self.stack = CurrentPageStack()
        outer.addWidget(self.stack, 1)
        self.stack.addWidget(self._home_page())
        self.stack.currentChanged.connect(lambda *_: self.stack.updateGeometry())

        footer = QtWidgets.QHBoxLayout()
        footer.addWidget(common.button("About", self.show_about, "What this is and which tools it holds", "footer"))
        footer.addWidget(common.button("Guide", self.open_guide, "Open the F4 Toolkit guide", "footer"))
        self.settings_button = common.button("Settings", self.show_settings, "Text size, and the Locations dialog", "footer")
        footer.addWidget(self.settings_button)
        footer.addStretch()
        footer.addWidget(common.button("Reload", self.reload, "Load the toolkit's code and tools again. Use it after adding or editing a tool.", "footer"))
        outer.addLayout(footer)
        self.show_home()

    def _scroll(self, inner):
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        # As needed in both directions: at a large text size a panel may be wider than a narrow dock.
        area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner.setProperty("f4", "page")
        area.setWidget(inner)
        return area

    def _home_page(self):
        inner = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(inner)
        common.margins(lay, 9, spacing=10)
        self.tool_buttons = {}
        by_category = []
        for spec in self.specs:
            if not by_category or by_category[-1][0] != spec.category:
                by_category.append((spec.category, []))
            by_category[-1][1].append(spec)
        for category, specs in by_category:
            frame, box = common.section(category)
            for spec in specs:
                b = QtWidgets.QPushButton(self._tool_text(spec))
                b.setProperty("f4", "tool")
                b.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Minimum)
                icon = self._icon(spec)
                if icon is not None:
                    b.setIcon(icon)
                    common.sized(b, "setIconSize", 28, 28)
                if spec.broken:
                    b.setEnabled(False)
                    b.setToolTip("This tool failed to load and was left out:\n%s" % spec.error)
                else:
                    b.setToolTip(spec.tooltip)
                    b.clicked.connect(lambda *_a, tid=spec.id: self.open_tool(tid))
                self.tool_buttons[spec.id] = b
                box.addWidget(b)
            lay.addWidget(frame)
        lay.addStretch()
        return self._scroll(inner)

    @staticmethod
    def _tool_text(spec):
        """A home page button's text: the tool's name and its description, wrapped to fewer characters per line at a
        larger text size (54 at 100 %, so the button stays about the same width), at most three lines."""
        desc = spec.tooltip if not spec.broken else "Could not load. See the tooltip."
        width = max(20, int(54 / max(1.0, common.text_scale())))
        lines = textwrap.wrap(desc, width)
        if len(lines) > 3:
            lines = lines[:2] + [textwrap.shorten(" ".join(lines[2:]), width, placeholder=" ...")]
        return "%s\n%s" % (spec.name, "\n".join(lines))

    def _icon(self, spec):
        if not spec.icon:
            return None
        path = os.path.join(registry.tools_folder(), spec.icon)
        icon = QtGui.QIcon(path if os.path.isfile(path) else ":/%s" % spec.icon)
        return None if icon.isNull() else icon

    # ---- rig picker
    def refresh_rigs(self):
        """Read the rigs of the scene again and show the target (the scene callbacks call it; so can scripts)."""
        before = common.rig_choice()
        self.rig_row.fill()
        self._refresh_current(before)

    def _rig_changed(self):
        before = common.rig_choice()
        self.rig_row.resolve()
        self._refresh_current(before)

    def _refresh_current(self, before=None):
        """Refresh the open panel when the target rig changed (or always, without before)."""
        now = common.rig_choice()
        if before is not None and before == now:
            return
        current = getattr(self, "stack", None)
        if current is not None:
            for tool_id, index in self.pages.items():
                if index == self.stack.currentIndex() and hasattr(self.widgets.get(tool_id), "refresh"):
                    try:
                        self.widgets[tool_id].refresh()
                    except Exception:
                        print(traceback.format_exc())

    def pick_rig(self, namespace):
        """Choose a rig by namespace from code (None or "__selection__": Automatic). Returns True when it is in the list."""
        index = self.rig.findData(AUTO if namespace is None else namespace)
        if index < 0:
            return False
        self.rig.setCurrentIndex(index)
        self._rig_changed()
        return True

    def _watch_scene(self):
        """Keep the Working on line live: selection changes (Automatic), scenes opened, references added, loaded, unloaded
        or removed (a second rig makes the choice appear at once). Through maya_fo4.jobs, so a Reload or the toolkit's
        close removes them. Never raises."""
        try:
            from maya_fo4 import jobs
        except Exception:
            try:
                jobs = common.maya_fo4("jobs")
            except Exception:
                return

        def later(fn):
            # Qt's event loop, after the reference command is done (the scene is consistent then).
            return lambda *a: QtCore.QTimer.singleShot(0, lambda: _call_live(fn))
        try:
            jobs.register("toolkit_rig_selection", "SelectionChanged", lambda: _call_live("_rig_changed"))
            jobs.register("toolkit_rig_scene_opened", "SceneOpened", later("refresh_rigs"))
            jobs.register("toolkit_rig_new_scene", "NewSceneOpened", later("refresh_rigs"))

            def add():
                import maya.api.OpenMaya as om
                ids = []
                for msg in (om.MSceneMessage.kAfterCreateReference, om.MSceneMessage.kAfterLoadReference,
                            om.MSceneMessage.kAfterUnloadReference, om.MSceneMessage.kAfterRemoveReference,
                            om.MSceneMessage.kAfterImport):
                    ids.append(om.MSceneMessage.addCallback(msg, later("refresh_rigs")))
                return ids
            jobs.register_callback("toolkit_rig_references", add)
        except Exception as e:
            print("[F4 Toolkit] the Working on line will not follow scene changes by itself: %s" % e)
        try:
            # Alt navigation steers the first person camera in any viewport looking through it (Rig utilities switch)
            common.maya_fo4("camera_steer").enable_auto()
        except Exception as e:
            print("[F4 Toolkit] first person camera steering will not start by itself: %s" % e)

    # ---- pages
    def spec(self, tool_id):
        for spec in self.specs:
            if spec.id == tool_id:
                return spec
        return None

    def show_home(self):
        self.stack.setCurrentIndex(0)
        self.bar.setVisible(False)
        common.save_state(last_tool=None)

    def build_tool(self, tool_id):
        """Build a tool's panel if it has one. Returns the widget, or None (launch-only, broken, failed)."""
        spec = self.spec(tool_id)
        if spec is None or spec.broken or not callable(spec.create_widget):
            return None
        if tool_id in self.widgets:
            return self.widgets[tool_id]
        try:
            widget = spec.create_widget(self)
            if not isinstance(widget, QtWidgets.QWidget):
                raise TypeError("create_widget returned %r, not a QWidget" % type(widget).__name__)
        except Exception as e:
            self.build_errors[tool_id] = "%s: %s" % (type(e).__name__, e)
            print("[F4 Toolkit] Tool '%s' could not build its panel:\n%s" % (tool_id, traceback.format_exc()))
            widget = QtWidgets.QLabel("This tool could not build its panel:\n%s\n\nThe script editor has the full error." % self.build_errors[tool_id])
            widget.setWordWrap(True)
            widget.setProperty("f4", "bad")
            widget.setAlignment(QtCore.Qt.AlignTop)
        else:
            self.widgets[tool_id] = widget
            try:
                common.fit_panel(widget)
            except Exception:
                print(traceback.format_exc())
        self.pages[tool_id] = self.stack.addWidget(self._page(tool_id, widget))
        # A panel built after a text size change: its sized() values were applied at the current scale already; the
        # style sheet cascades from the root. Its own on_text_scale hook runs once so it starts consistent.
        hook = getattr(widget, "on_text_scale", None)
        if callable(hook):
            try:
                hook(common.text_scale())
            except Exception:
                print(traceback.format_exc())
        return self.widgets.get(tool_id)

    @staticmethod
    def _detach(widget):
        """Take a widget out of whatever layout holds it, so it can be put elsewhere."""
        parent = widget.parentWidget()
        lay = parent.layout() if parent is not None else None

        def walk(layout):
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if item.widget() is widget:
                    layout.takeAt(i)
                    return True
                if item.layout() is not None and walk(item.layout()):
                    return True
            return False
        if lay is not None:
            walk(lay)

    def _page(self, tool_id, widget):
        """A tool's page: what the panel pins to the top (common.pin), the rest of the panel in a scroll area, and what it
        pins to the bottom (its run button row), so those never scroll out of view."""
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        common.margins(v, 0, spacing=4)
        for where in ("top", None, "bottom"):
            if where is None:
                holder = QtWidgets.QWidget()
                lay = QtWidgets.QVBoxLayout(holder)
                common.margins(lay, 2)
                lay.addWidget(widget)
                lay.addStretch()
                area = self._scroll(holder)
                v.addWidget(area, 1)
                continue
            pinned = [w for w in (getattr(widget, "pin_" + where, None) or []) if isinstance(w, QtWidgets.QWidget)]
            if not pinned:
                continue
            box = QtWidgets.QWidget()
            box.setObjectName("F4Pinned_" + where)
            bl = QtWidgets.QVBoxLayout(box)
            common.margins(bl, 2, spacing=4)
            for w in pinned:
                self._detach(w)
                bl.addWidget(w)
            v.addWidget(box)
        self.areas[tool_id] = area
        return page

    def _to_top(self, tool_id):
        """A page always opens scrolled to its top, so its first control is in view (no remembered scroll position)."""
        area = self.areas.get(tool_id)
        if area is not None:
            area.verticalScrollBar().setValue(0)
            area.horizontalScrollBar().setValue(0)

    def page_area(self, tool_id):
        """The scroll area of a tool's page (its scrolling middle part)."""
        return self.areas.get(tool_id)

    def show_settings(self):
        """The Settings page: text size and the link to the Locations dialog."""
        if SETTINGS_PAGE not in self.pages:
            panel = SettingsPanel(self)
            self.widgets[SETTINGS_PAGE] = panel
            self.pages[SETTINGS_PAGE] = self.stack.addWidget(self._page(SETTINGS_PAGE, panel))
        self._to_top(SETTINGS_PAGE)
        self.stack.setCurrentIndex(self.pages[SETTINGS_PAGE])
        self.page_title.setText("Settings")
        self.bar.setVisible(True)
        return self.widgets[SETTINGS_PAGE]

    def current_tool(self):
        """The id of the tool page on show, or None on the home page."""
        index = self.stack.currentIndex()
        for tool_id, i in self.pages.items():
            if i == index and index != 0:
                return tool_id
        return None

    def open_tool(self, tool_id):
        spec = self.spec(tool_id)
        if spec is None or spec.broken:
            return False
        if callable(spec.create_widget):
            if tool_id not in self.pages:
                self.build_tool(tool_id)
            self._to_top(tool_id)
            self.stack.setCurrentIndex(self.pages[tool_id])
            self.page_title.setText(spec.name)
            self.bar.setVisible(True)
            common.save_state(last_tool=tool_id)
            if self.rig.currentData() == "__selection__":
                self._rig_changed()
            widget = self.widgets.get(tool_id)
            if widget is not None and hasattr(widget, "refresh"):
                try:
                    widget.refresh()
                except Exception:
                    print(traceback.format_exc())
            return True
        try:
            spec.launch()
            return True
        except Exception as e:
            print(traceback.format_exc())
            QtWidgets.QMessageBox.warning(self, TITLE, "%s could not start:\n%s" % (spec.name, e))
            return False

    # ---- footer
    def about_text(self):
        lines = ["<h3>%s %s</h3>" % (TITLE, __version__),
                 "<p>Tools for animating Fallout 4 characters on the FO4 AdvancedSkeleton rig in Maya 2025. "
                 "The Hax Game Exporter stays its own window. This toolkit opens it and holds everything else.</p><ul>"]
        for spec in self.specs:
            lines.append("<li><b>%s</b> (%s): %s</li>" % (spec.name, spec.category, spec.tooltip if not spec.broken else "not loaded, " + spec.error))
        lines.append("</ul><p>Tools are files in the toolkit's tools folder. The guide explains how to add one.</p>")
        return "".join(lines)

    def show_about(self):
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("About " + TITLE)
        box.setTextFormat(QtCore.Qt.RichText)
        box.setText(self.about_text())
        box.exec()

    def _page_topic(self):
        """The tool id of the page on show (SETTINGS_PAGE for Settings), the guide topic of the page's "?"."""
        index = self.stack.currentIndex()
        return next((tid for tid, i in self.pages.items() if i == index), None)

    def open_guide(self):
        from . import guide
        guide.show()

    def reload(self):
        import f4_toolkit
        current = self.current_tool() or common.load_state().get("last_tool")
        # Deferred: this widget is deleted by the reload, so it must not be inside its own click.
        cmds.evalDeferred(lambda: f4_toolkit.reload_and_show(current))

    def update_notes(self):
        """The lines of the update note now ([] when there is nothing to reload): f4_toolkit.update_notes, the same test
        the shelf button uses."""
        import f4_toolkit
        return f4_toolkit.update_notes()

    def _check_updates(self):
        if not common.alive(self):
            return
        try:
            session = common.maya_fo4("session")
            m = session.update_marker() or {}
            stamp = m.get("installed")
            if m.get("shelf_button") and stamp and stamp not in self._shelf_added:
                # The installer leaves the shelf file alone while Maya runs (Maya saves its shelves when it quits); the
                # button goes on the current shelf in memory instead, and Maya's own save keeps it.
                self._shelf_added.add(stamp)
                if not shelf_button_present():
                    add_shelf_button()
                register_session()
            lines = self.update_notes()
        except Exception:
            lines = []
        self.update_text.setText("\n".join(lines))
        self.update_note.setVisible(bool(lines))


# --------------------------------------------------------------------------- the workspace control

def shelf_button_present():
    """True when a shelf of this Maya has the F4Toolkit button (in memory)."""
    try:
        import maya.mel as mel
        top = mel.eval("$f4tmp = $gShelfTopLevel")
        for shelf in cmds.tabLayout(top, query=True, childArray=True) or []:
            for child in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
                try:
                    if cmds.objectTypeUI(child) == "shelfButton" and cmds.shelfButton(child, query=True, label=True) == "F4Toolkit":
                        return True
                except Exception:
                    continue
    except Exception:
        return False
    return False


def add_shelf_button():
    """Put the F4Toolkit button on the current shelf of this Maya (the launcher's own function). Returns True when added."""
    try:
        import importlib
        import f4_toolkit_launcher
        importlib.reload(f4_toolkit_launcher)
        f4_toolkit_launcher.add_shelf_button()
        return True
    except Exception as e:
        cmds.warning("[F4 Toolkit] the shelf button could not be added: %s" % e)
        return False


def register_session():
    """Write this Maya's session file for the installer (maya_fo4.session). Never raises; batch Maya has no shelf."""
    try:
        import f4_toolkit
        common.maya_fo4("session").register(toolkit_file=f4_toolkit.__file__, version=__version__,
                                            shelf_button=(shelf_button_present() if not cmds.about(batch=True) else None))
    except Exception:
        pass


def _call_live(method):
    """Call a ToolkitWidget method on the live window, if there is one (scene callbacks outlive a closed window)."""
    w = instance()
    if w is None:
        return
    try:
        getattr(w, method)()
    except Exception:
        print(traceback.format_exc())


def _control_widget():
    ptr = omui.MQtUtil.findControl(WORKSPACE)
    return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None


def _as_title():
    return "%s: AdvancedSkeleton" % TITLE


def _refresh_as_info():
    live = instance()
    page = live.widgets.get(SETTINGS_PAGE) if live is not None and hasattr(live, "widgets") else None
    if page is not None and hasattr(page, "show_as_info"):
        page.show_as_info()


def ask_as_shelf(parent, asi, labels, optional=False):
    """Ask where the AdvancedSkeleton shelf buttons go. Returns "" for the current shelf, a shelf name for a shelf of
    their own, or None when the user cancelled (optional: "Skip the buttons")."""
    dlg = QtWidgets.QDialog(parent)
    dlg.setWindowTitle(_as_title())
    lay = QtWidgets.QVBoxLayout(dlg)
    lay.addWidget(common.note("AdvancedSkeleton's shelf buttons: %s. Where should they go?" % ", ".join(labels)))
    try:
        current = asi.current_shelf()
    except Exception:
        current = ""
    own = QtWidgets.QRadioButton("A separate shelf, named:")
    here = QtWidgets.QRadioButton("The current shelf (%s)" % current if current else "The current shelf")
    name = QtWidgets.QLineEdit(asi.DEFAULT_SHELF)
    name.setValidator(QtGui.QRegularExpressionValidator(QtCore.QRegularExpression(r"[A-Za-z_][A-Za-z0-9_]*"), name))
    name.setToolTip("Letters, digits and underscores. A shelf that already has this name gets the buttons.")
    own.setChecked(True)
    lay.addWidget(own)
    lay.addWidget(name)
    lay.addWidget(here)
    buttons = QtWidgets.QDialogButtonBox()
    ok = buttons.addButton("Add the buttons", QtWidgets.QDialogButtonBox.AcceptRole)
    buttons.addButton("Skip the buttons" if optional else "Cancel", QtWidgets.QDialogButtonBox.RejectRole)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    lay.addWidget(buttons)

    def update(*_):
        name.setEnabled(own.isChecked())
        ok.setEnabled(here.isChecked() or asi.valid_shelf_name(name.text()))
    own.toggled.connect(update)
    name.textChanged.connect(update)
    update()
    if dlg.exec() != QtWidgets.QDialog.Accepted:
        return None
    return name.text() if own.isChecked() else ""


def _add_as_buttons(parent, asi, mel_path, shelf):
    """Add the missing buttons to shelf ("" = current). Returns a sentence for the result message."""
    try:
        shelf_name, added = asi.add_shelf_buttons(mel_path, shelf or None)
    except Exception as e:
        cmds.warning("[F4 Toolkit] the AdvancedSkeleton shelf buttons were not added: %s" % e)
        return "The shelf buttons were not added: %s" % e
    text = ("Added to the shelf %s: %s." % (shelf_name, ", ".join(added)) if added
            else "Its shelf buttons were already on a shelf.")
    gone = asi.unavailable(mel_path)
    if gone:
        text += ("\n\nNot added, because this AdvancedSkeleton does not have them: %s. %s Then use Settings, "
                 "\"Add the missing shelf buttons...\"." % (", ".join(gone), asi.UPDATE_HINT))
    return text


def locate_advanced_skeleton(parent=None):
    """Ask for the user's own AdvancedSkeleton.mel, remember it, then offer the shelf buttons it lacks. Returns the
    path, or "" when the user cancelled."""
    asi = common.maya_fo4("as_install")
    start = os.path.join(os.path.expanduser("~"), "Documents", "maya")
    while True:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(parent, "Where is AdvancedSkeleton.mel?", start,
                                                        "AdvancedSkeleton.mel (AdvancedSkeleton.mel);;MEL files (*.mel)")
        if not path:
            return ""
        reason = asi.check_mel(path)
        if not reason:
            break
        QtWidgets.QMessageBox.warning(parent, _as_title(), reason + "\n\nPick it again, or press Cancel in the file dialog.")
        start = os.path.dirname(path)
    mel_path = asi.use_existing(path)
    try:
        missing = asi.addable(mel_path)
    except Exception:
        missing = None
    message = "The toolkit will use:\n%s" % mel_path
    if missing is None:
        message += "\n\nMaya's shelves could not be checked. Add the buttons later from Settings."
    elif missing:
        shelf = ask_as_shelf(parent, asi, missing, optional=True)
        if shelf is not None:
            message += "\n\n" + _add_as_buttons(parent, asi, mel_path, shelf)
    else:
        message += "\n\nIts shelf buttons are already on a shelf."
        gone = asi.unavailable(mel_path)
        if gone:
            message += "\n\nThis AdvancedSkeleton does not have: %s. %s" % (", ".join(gone), asi.UPDATE_HINT)
    QtWidgets.QMessageBox.information(parent, _as_title(), message)
    _refresh_as_info()
    return mel_path


def add_advanced_skeleton_buttons(parent=None):
    """Settings: add the AdvancedSkeleton shelf buttons no shelf has yet."""
    try:
        asi = common.maya_fo4("as_install")
        mel_path = asi.found()
        missing = asi.addable(mel_path)
    except Exception as e:
        QtWidgets.QMessageBox.warning(parent, _as_title(), str(e))
        return
    if missing is None:
        QtWidgets.QMessageBox.warning(parent, _as_title(), "Maya's shelves could not be read.")
    elif mel_path and missing:
        shelf = ask_as_shelf(parent, asi, missing)
        if shelf is not None:
            QtWidgets.QMessageBox.information(parent, _as_title(), _add_as_buttons(parent, asi, mel_path, shelf))
    _refresh_as_info()


def install_advanced_skeleton(parent=None, ask=True):
    """Set up AdvancedSkeleton. Asks first whether the user already has it: yes, pick that AdvancedSkeleton.mel; no,
    choose the shelf for its buttons, then download and unpack it with a progress dialog. ask: the first-run offer,
    which also has "Do not ask again". Returns AdvancedSkeleton.mel, or "" when the user said no or it failed (the
    reason is shown)."""
    try:
        asi = common.maya_fo4("as_install")
    except Exception as e:
        cmds.warning("[F4 Toolkit] AdvancedSkeleton setup is not available: %s" % e)
        return ""
    have = asi.found()
    if have:
        return have
    box = QtWidgets.QMessageBox(parent)
    box.setWindowTitle(_as_title())
    box.setIcon(QtWidgets.QMessageBox.Question)
    box.setText(asi.question_text())
    locate = box.addButton("Yes, locate it...", QtWidgets.QMessageBox.ActionRole)
    get = box.addButton("No, download it", QtWidgets.QMessageBox.ActionRole)
    box.addButton("Not now", QtWidgets.QMessageBox.RejectRole)
    never = box.addButton("Do not ask again", QtWidgets.QMessageBox.DestructiveRole) if ask else None
    box.exec()
    clicked = box.clickedButton()
    if never is not None and clicked is never:
        asi.set_offer_declined(True)
        return ""
    if clicked is locate:
        try:
            return locate_advanced_skeleton(parent)
        except Exception as e:
            QtWidgets.QMessageBox.warning(parent, _as_title(), str(e))
            return ""
    if clicked is not get:
        return ""
    shelf = ask_as_shelf(parent, asi, [b[0] for b in asi.BUTTONS])
    if shelf is None:
        return ""
    dlg = QtWidgets.QProgressDialog("Downloading AdvancedSkeleton", "Cancel", 0, 1000, parent)
    dlg.setWindowTitle(_as_title())
    dlg.setWindowModality(QtCore.Qt.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)

    def progress(fraction, text):
        dlg.setLabelText(text)
        dlg.setValue(int(fraction * 1000))
        QtWidgets.QApplication.processEvents()
        return not dlg.wasCanceled()
    try:
        mel_path = asi.install(progress=progress, log=lambda m: print("[F4 Toolkit] " + m))
        dlg.close()
        QtWidgets.QMessageBox.information(parent, _as_title(), "AdvancedSkeleton %s is set up:\n%s\n\n%s"
                                          % (asi.VERSION, mel_path, _add_as_buttons(parent, asi, mel_path, shelf)))
        return mel_path
    except Exception as e:
        dlg.close()
        QtWidgets.QMessageBox.warning(parent, _as_title(), str(e))
        return ""
    finally:
        _refresh_as_info()


def offer_advanced_skeleton():
    """Once per Maya session, a moment after the toolkit opens: when no AdvancedSkeleton is found and the user has not
    said "do not ask again", ask whether to download it. Never in batch mode, never raises."""
    global _as_offered
    try:
        if _as_offered or cmds.about(batch=True) or os.environ.get("F4_TOOLKIT_NO_AS_OFFER"):
            return
        _as_offered = True
        asi = common.maya_fo4("as_install")
        if asi.found() or asi.offer_declined():
            return
        install_advanced_skeleton(instance(), ask=True)
    except Exception as e:
        cmds.warning("[F4 Toolkit] the AdvancedSkeleton check failed: %s" % e)


_as_offered = False


def session_start():
    """At every toolkit start (open and Maya's rebuild of the docked panel): FO4RIG_ROOT for this session from the
    rig folder setting, and the SceneOpened check that offers 'Repair rig reference' (rig 1.3.0). Never raises."""
    try:
        from maya_fo4 import rig_reference
        rig_reference.set_for_session(log=lambda m: cmds.warning("[F4 Toolkit] " + m))
        rig_reference.install_scene_check()
    except Exception as e:
        cmds.warning("[F4 Toolkit] FO4RIG_ROOT setup failed: %s" % e)
    try:
        # Rig 2.0.0: the scene's animated rig version, AS's Mirror fix, and the offer to convert older animation.
        from maya_fo4 import rig_axes
        rig_axes.session_start(log=lambda m: cmds.warning("[F4 Toolkit] " + m))
    except Exception as e:
        cmds.warning("[F4 Toolkit] rig 2.0 axes check failed: %s" % e)
    try:
        # Weapon and prop textures that point at missing files: a warning naming the Weapons tool's Fix texture paths.
        from maya_fo4 import jobs, materials
        jobs.register("weapon_texture_check", "SceneOpened", materials.warn_missing_textures)
    except Exception as e:
        cmds.warning("[F4 Toolkit] the texture path check was not set up: %s" % e)


def _fill(parent, tool=None):
    """Put a fresh ToolkitWidget into the workspace control, replacing an older one."""
    global _instance
    session_start()
    layout = parent.layout()
    for child in parent.findChildren(QtWidgets.QWidget, ROOT_NAME):
        child.setParent(None)
        child.deleteLater()
    _instance = ToolkitWidget(parent)
    layout.addWidget(_instance)
    wanted = tool or common.load_state().get("last_tool")
    if wanted and _instance.spec(wanted) and callable(_instance.spec(wanted).create_widget):
        _instance.open_tool(wanted)
    QtCore.QTimer.singleShot(1500, offer_advanced_skeleton)      # after the window is up, never in its way
    return _instance


def instance():
    """The live ToolkitWidget, or None."""
    global _instance
    try:
        if _instance is not None and common.alive(_instance) and _instance.objectName() == ROOT_NAME:
            return _instance
    except RuntimeError:
        pass
    _instance = None
    return None


def show(tool=None):
    if cmds.workspaceControl(WORKSPACE, query=True, exists=True):
        cmds.workspaceControl(WORKSPACE, edit=True, restore=True)
        cmds.workspaceControl(WORKSPACE, edit=True, visible=True)
        live = instance()
        if live is None:
            live = _fill(_control_widget(), tool)
        elif tool:
            live.open_tool(tool)
        return live
    # First size follows the text size, within 90 % of the screen; the minimum width stays small so the panel can be
    # docked narrower than its content (the pages scroll).
    width, height = common.px(480), common.px(760)
    try:
        geo = QtGui.QGuiApplication.primaryScreen().availableGeometry()
        width, height = min(width, int(geo.width() * 0.9)), min(height, int(geo.height() * 0.9))
    except Exception:
        pass
    cmds.workspaceControl(WORKSPACE, label=TITLE, retain=False, floating=True, initialWidth=width, initialHeight=height,
                          minimumWidth=380, uiScript=_ui_script(), closeCommand=lambda *a: on_closed())
    live = instance()
    if live is None:
        live = _fill(_control_widget(), tool)
    elif tool and live.current_tool() != tool and live.spec(tool) and callable(live.spec(tool).create_widget):
        # Maya ran the uiScript while it made the control (restore() filled it on the home page): open the tool asked for.
        live.open_tool(tool)
    return live


def restore():
    """Fill the panel Maya is rebuilding. Maya makes the control current while it runs the uiScript."""
    ptr = omui.MQtUtil.getCurrentParent()
    parent = wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else _control_widget()
    if parent is not None and instance() is None:
        return _fill(parent)
    return instance()


def on_closed():
    """The toolkit closed (its panel's close button, close(), or a Reload, which starts them again): its scriptJobs go,
    and AS's Mirror is given back when the toolkit installed the rig's fix and no FO4 rig is left. Never raises."""
    try:
        from maya_fo4 import jobs, rig_axes, camera_steer
        try:
            if camera_steer._steer_nodes():
                camera_steer.stop()      # its callbacks go with kill_all; the free camera and the panel go here
            camera_steer.hold_all()      # with the toolkit closed nothing takes a move onto Camera_M
        finally:
            jobs.kill_all()              # the watchers go even when stop() fails
        rig_axes.release_as_mirror_fix(log=lambda m: cmds.warning("[F4 Toolkit] " + m))
    except Exception as e:
        cmds.warning("[F4 Toolkit] clean-up at close failed: %s" % e)


def close():
    global _instance
    _instance = None
    on_closed()
    if cmds.workspaceControl(WORKSPACE, query=True, exists=True):
        cmds.deleteUI(WORKSPACE)
