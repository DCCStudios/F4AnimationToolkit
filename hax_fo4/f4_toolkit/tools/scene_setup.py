"""New animation scene from the rig's final scene, a second rig for paired clips, rig reference reload."""
import os

import maya.cmds as cmds

from .. import common
from ..common import QtWidgets

TOOL = {
    "name": "Scene setup",
    "category": "Rig",
    "tooltip": "Start a new animation scene from FO4_Rig_Final.ma, add a second rig for a paired clip, or reload the rig reference.",
    "order": 30,
}

LAST_RIG = "f4ToolkitLastRigFile"


class ScenePanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(ScenePanel, self).__init__(parent)
        self.ru = common.maya_fo4("rig_utils")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        frame, box = common.section("New animation scene")
        form = QtWidgets.QFormLayout()
        box.addLayout(form)
        self.path = common.PathEdit("file", (".ma", ".mb"), "FO4_Rig_Final.ma from the rig folder")
        self.path.setText(cmds.optionVar(q=LAST_RIG) if cmds.optionVar(exists=LAST_RIG) else "")
        self.path.setToolTip("Pick FO4_Rig_Final.ma. The new scene opens it, so the rig and the environment come in as the rig lane set them up. "
                             "A rig file (FO4_AdvancedSkeleton_Rig.ma) also works: the scene then references only the rig.")
        form.addRow("Rig scene to start from", common.row(self.path, common.button("Choose scene file...", self.browse,
                                                                                   "Pick FO4_Rig_Final.ma (or FO4_PA_Rig_Final.ma) in the rig folder"),
                                                          stretch=False))
        self.name = QtWidgets.QLineEdit("FO4_Animation.ma")
        self.name.setToolTip("The new scene takes this name in the rig folder and is not saved yet. Rig 1.3.0 references the rig and "
                             "the environment through $FO4RIG_ROOT, so you can save it in any folder while FO4RIG_ROOT names the rig "
                             "folder (the installer sets it in Maya.env). Older rigs use bare file names: keep the scene beside the rig.")
        form.addRow("New scene name", self.name)
        self.namespace = QtWidgets.QLineEdit()
        self.namespace.setPlaceholderText("Empty for one rig")
        self.namespace.setToolTip("Optional. Maya puts this name in front of every node of the rig (a namespace), which a second rig "
                                  "needs. Leave it empty for one rig: the exporter and its presets match joints by their plain names.")
        form.addRow("Rig name prefix (optional)", self.namespace)
        self.fps = common.combo([("From the final scene (30 fps)", None), ("30 fps", 30), ("60 fps", 60)], "Vanilla Fallout 4 clips are 30 fps.")
        form.addRow("Frame rate", self.fps)
        self.run_button = common.button("Create the scene", self.create,
                                        "Opens the rig scene under the new name. Asks first when the open scene has unsaved changes.", "primary")
        self.run_row = common.flow(self.run_button)
        lay.addWidget(frame)

        frame, box = common.section("Second rig for a paired clip")
        self.second_ns = QtWidgets.QLineEdit("B")
        self.second_ns.setToolTip("The second rig's name prefix (its namespace), for example B. It tells the two rigs apart.")
        self.add_button = common.button("Add a second rig", self.add_rig, "Brings the rig file in once more under this name prefix")
        box.addWidget(common.row(QtWidgets.QLabel("Name prefix"), self.second_ns, self.add_button))
        box.addWidget(common.note("Choose which rig the tools act on under Working on at the top, or select one of its controls."))
        lay.addWidget(frame)

        frame, box = common.section("Rig reference")
        self.rigs = common.note("")
        box.addWidget(self.rigs)
        self.reload_button = common.button("Reload the rig file", self.reload,
                                           "Loads the rig file of the rig under Working on again, for example after a rig rebuild. Your animation stays.")
        box.addWidget(common.row(self.reload_button))
        lay.addWidget(frame)
        self.log = common.LogBox("FO4 Scene", 60)
        lay.addWidget(self.log)
        lay.addWidget(self.run_row)
        self.first_control = self.path
        common.pin(self, bottom=[self.run_row])
        if not self.path.text():
            self.path.setText(self._guess_final())
        self.refresh()

    def _guess_final(self):
        for rig in self.ru.rigs():
            if rig["referenced"]:
                cand = os.path.join(os.path.dirname(rig["file"]), self.ru.FINAL_SCENE)
                if os.path.isfile(cand):
                    return cand
        return ""

    def refresh(self):
        rigs = self.ru.rigs()
        self.rigs.setText("Rigs in this scene: %s" % ("; ".join("%s (%s)" % (r["label"], ("file " + os.path.basename(r["file"])) if r["referenced"]
                                                                                    else "in this scene file") for r in rigs) or "none"))
        picked = common.rig_namespace()
        referenced = [r for r in rigs if r["referenced"] and r["namespace"] == picked]
        common.depends(self.reload_button, bool(referenced),
                       "No rig to reload: open or choose a rig under Working on." if picked is None else
                       "The rig under Working on is saved inside this scene, not brought in from a rig file, so there is nothing to reload.")
        has_ref = any(r["referenced"] for r in rigs)
        common.depends(self.add_button, has_ref, "Needs a scene whose rig comes from the rig file. Create the scene first.")

    def browse(self):
        path = common.choose_file(self, "Rig scene to start from", "rig_scene", "Maya scenes (*.ma *.mb)", self.path.path())
        if path:
            self.path.setText(path)

    def _top_refresh(self):
        top = self.window().findChild(QtWidgets.QWidget, "F4ToolkitRoot")
        if top is not None and hasattr(top, "refresh_rigs"):
            top.refresh_rigs()

    def create(self, confirm=True):
        path = self.path.path()
        if not os.path.isfile(path):
            self.log.say("Choose FO4_Rig_Final.ma first.")
            return None
        if confirm and cmds.file(query=True, modified=True):
            answer = QtWidgets.QMessageBox.question(self, "New animation scene", "The open scene has unsaved changes. Discard them and make a new scene?")
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return None
        cmds.optionVar(stringValue=(LAST_RIG, path))
        rigs = common.guarded(self.log, lambda: self.ru.new_animation_scene(path, self.namespace.text().strip(), self.fps.currentData(),
                                                                           scene_name=self.name.text().strip() or None))
        if rigs is not None:
            self.log.say("New scene %s with %d rig(s): %s. Save it before you animate%s."
                         % (cmds.file(query=True, sceneName=True), len(rigs), ", ".join(r["label"] for r in rigs),
                            " (any folder: the rig comes through $FO4RIG_ROOT)" if os.environ.get("FO4RIG_ROOT") else
                            " in that folder (FO4RIG_ROOT is not set, so the rig resolves only beside it)"))
        self._top_refresh()
        self.refresh()
        return rigs

    def add_rig(self):
        ns = self.second_ns.text().strip()
        rigs = common.guarded(self.log, lambda: self.ru.add_rig(ns))
        if rigs is not None:
            self.log.say("Added the rig with the name prefix %s. Rigs now: %s" % (ns, ", ".join(r["label"] for r in rigs)))
        self._top_refresh()
        self.refresh()
        return rigs

    def reload(self):
        try:
            picked = common.require_rig()
        except RuntimeError as e:
            self.log.say(str(e))
            return
        done = []
        for rig in self.ru.rigs():
            if rig["referenced"] and rig["namespace"] == picked:
                if common.guarded(self.log, lambda r=rig: self.ru.reload_reference(r["namespace"])):
                    done.append(rig["label"])
        self.log.say("Reloaded: %s" % (", ".join(done) or "nothing"))
        self.refresh()


def create_widget(parent):
    return ScenePanel(parent)
