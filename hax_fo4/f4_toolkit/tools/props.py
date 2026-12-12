"""Props: show animation object meshes (stimpak, chems, food, tools) on the AnimObject bones of a rig."""
import os

import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtWidgets

TOOL = {
    "name": "Props",
    "category": "Rig",
    "tooltip": "Attach prop meshes to the AnimObject bones, textured and skinned, picked by hand or read from a clip's annotations "
               "(also from your own mod's plugin), shown and hidden on the timeline as the clip says. Display only.",
    "order": 21,
}

LAST_FOLDER = "haxFo4ImportLastFolder"
AUTO = "From the file (Prn, else skin)"


class PropsPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(PropsPanel, self).__init__(parent)
        self.pa = common.maya_fo4("prop_attach")
        self.wa = common.maya_fo4("weapon_assembly")
        self.found = []
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(common.note("A prop rides its AnimObject bones, so what you key on the AnimObject controls shows on the mesh. "
                                  "Props are for display only and never export."))

        frame, box = common.section("Prop sources")
        box.addWidget(common.note("Add your mod's plugin and folder so the names in your clips' annotations find their meshes, "
                                  "materials and textures there first. Remembered for next time."))
        self.sources = QtWidgets.QListWidget()
        common.sized(self.sources, "setMaximumHeight", 70)
        self.sources.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        box.addWidget(self.sources)
        box.addWidget(common.row(common.button("Add a mod folder...", self.add_mod_root, "Add a mod folder; the plugins in it are added too"),
                                 common.button("Add a plugin...", self.add_plugin, "Add a plugin whose animation object (ANIO) records name the props"),
                                 common.button("Remove the selected sources", self.remove_source, "Remove the selected plugins and folders")))
        lay.addWidget(frame)

        frame, box = common.section("Props of a clip")
        self.clip = common.PathEdit("file", (".hkx",), "A clip with AnimObjLoad or AnimObjDraw events, for example usestimpackonself.hkx")
        self.clip.path_set.connect(lambda _p: self.read_clip())
        self.clip_row = common.row(self.clip, common.button("Choose clip...", self.browse_clip, "Pick the clip whose props to attach"), stretch=False)
        box.addWidget(self.clip_row)
        self.clip_list = QtWidgets.QListWidget()
        common.sized(self.clip_list, "setMaximumHeight", 110)
        box.addWidget(self.clip_list)
        self.run_button = common.button("Attach the clip's props", self.attach_clip,
                                        "Attach every prop the clip loads, each on the bone its file names", "primary")
        self.run_row = common.flow(self.run_button)
        box.addWidget(common.row(common.button("Attach the picked file for this name", self.attach_candidate,
                                               "For a name that found no model: attach the closest file picked in the list")))
        self.always = QtWidgets.QCheckBox("Keep props always visible")
        self.always.setToolTip("Off: props show and hide on the timeline as the clip's AnimObjLoad, AnimObjDraw and AnimObjUnequip "
                               "bookmarks say, and the weapon hides between CullWeapons and UncullWeapons. On: no visibility keys.")
        self.always.setChecked(bool(int(cmds.optionVar(q=self.pa.ALWAYS_VAR)) if cmds.optionVar(exists=self.pa.ALWAYS_VAR) else 0))
        self.always.toggled.connect(self._always_changed)
        box.addWidget(common.row(self.always, common.button("Key show and hide again", self.refresh_visibility,
                                                            "Key show and hide again from the timeline bookmarks (after you edit them)")))
        lay.addWidget(frame)

        frame, box = common.section("Pick a prop")
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search the animation objects of the game and Immersive Animation Framework")
        self.search.textChanged.connect(self.fill_list)
        box.addWidget(self.search)
        self.list = QtWidgets.QListWidget()
        common.sized(self.list, "setMinimumHeight", 160)
        self.list.itemDoubleClicked.connect(lambda *_: self.attach_picked())
        box.addWidget(self.list)
        self.bone = common.combo([(AUTO, None)] + [(b, b) for b in self.pa.ANIMOBJECT_BONES],
                                 "The bone the prop rides. From the file uses the bone the NIF names (its Prn string).")
        box.addWidget(common.row(QtWidgets.QLabel("Rides on bone"), self.bone))
        box.addWidget(common.row(common.button("Attach the picked prop", self.attach_picked, "Attach the prop picked in the list above"),
                                 common.button("Attach a NIF file...", self.attach_file, "Pick any prop .nif on disk and attach it")))
        self.mt = common.maya_fo4("materials")
        self.textured = QtWidgets.QCheckBox("Show game textures")
        self.textured.setChecked(self.mt.textured_default())
        self.textured.setToolTip("On: props get their game textures. Off: the plain grey look. Shared with the Weapon browser.")
        self.textured.toggled.connect(lambda on: cmds.optionVar(intValue=(self.mt.TEXTURED_VAR, int(bool(on)))))
        box.addWidget(self.textured)
        lay.addWidget(frame)

        frame, box = common.section("On this rig")
        self.attached = QtWidgets.QListWidget()
        self.attached.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        common.sized(self.attached, "setMaximumHeight", 110)
        box.addWidget(self.attached)
        box.addWidget(common.row(common.button("Remove the selected props", self.remove_selected, "Remove the props selected in this list"),
                                 common.button("Remove every prop", self.remove_all, "Remove every prop of the rig under Working on"),
                                 common.button("Add a mesh folder...", self.add_folder, "Add a mod or Data folder to the places searched for meshes"),
                                 common.button("Locations...", self.edit_locations,
                                               "Where the game's Data folder, extracted meshes and textures and your mod folders are "
                                               "(saved in your toolkit settings file)")))
        self.game_note = common.note("")
        box.addWidget(self.game_note)
        box.addWidget(common.row(common.button("Texture the rig's Pip-Boy", self.texture_rig,
                                               "Give the rig's Pip-Boy meshes their game textures, in this scene only (display only)"),
                                 common.button("Pip-Boy back to grey", self.grey_rig, "Put the rig's own grey materials back on the Pip-Boy meshes")))
        lay.addWidget(frame)
        self.log = common.LogBox("FO4 Props", 70)
        lay.addWidget(self.log)
        lay.addWidget(self.run_row)
        self.first_control = self.clip
        common.pin(self, top=[self.clip_row], bottom=[self.run_row])
        self.fill_sources()
        self.fill_list()
        self.refresh()

    # ------------------------------------------------------------------ sources
    def fill_sources(self):
        self.sources.clear()
        plugins, roots = self.pa.prop_sources()
        for r in roots:
            item = QtWidgets.QListWidgetItem("Folder: %s" % r)
            item.setData(QtCore.Qt.UserRole, ("root", r))
            self.sources.addItem(item)
        for p in plugins:
            item = QtWidgets.QListWidgetItem("Plugin: %s" % p)
            item.setData(QtCore.Qt.UserRole, ("plugin", p))
            self.sources.addItem(item)
        if not plugins and not roots:
            self.sources.addItem("None added: only the game's and Immersive Animation Framework's props are known.")

    def set_sources(self, plugins=None, mod_roots=None):
        """From code: replace the prop sources."""
        self.pa.set_prop_sources(plugins or [], mod_roots or [])
        self.fill_sources()
        self.fill_list()
        self.read_clip()

    def add_mod_root(self, folder=None):
        folder = folder or QtWidgets.QFileDialog.getExistingDirectory(self, "Mod folder (the one holding meshes, materials, textures)")
        if folder:
            plugins, roots = self.pa.prop_sources()
            self.set_sources(plugins, roots + [folder])
            self.log.say("Added %s to the prop sources." % folder)

    def add_plugin(self, path=None):
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Plugin", "", "Plugins (*.esp *.esm *.esl)")
        if path:
            plugins, roots = self.pa.prop_sources()
            self.set_sources(plugins + [path], roots)
            self.log.say("Added %s to the prop sources." % path)

    def remove_source(self):
        plugins, roots = self.pa.prop_sources()
        for item in self.sources.selectedItems():
            data = item.data(QtCore.Qt.UserRole)
            if data and data[0] == "plugin" and data[1] in plugins:
                plugins.remove(data[1])
            elif data and data[0] == "root" and data[1] in roots:
                roots.remove(data[1])
        cmds.optionVar(stringValue=(self.pa.ROOTS_VAR, ";".join(roots)))
        cmds.optionVar(stringValue=(self.pa.PLUGINS_VAR, ";".join(plugins)))
        self.fill_sources()
        self.fill_list()

    def texture_rig(self):
        def go():
            reps = self.mt.texture_rig_meshes(self.rig(), log=self.log.say)
            if not reps:
                self.log.say("This rig names no Pip-Boy meshes (fo4RigInfo.meshVisibility).")
            return reps
        return common.guarded(self.log, go)

    def grey_rig(self):
        def go():
            n = self.mt.grey_rig_meshes(self.rig())
            self.log.say("Rig meshes back to grey: %d." % n)
            return n
        return common.guarded(self.log, go)

    def _always_changed(self, on):
        cmds.optionVar(intValue=(self.pa.ALWAYS_VAR, int(bool(on))))
        self.refresh_visibility()

    def refresh_visibility(self):
        def go():
            return self.pa.refresh_visibility(self.rig(), always=self.always.isChecked(), log=self.log.say)
        return common.guarded(self.log, go)

    def rig(self):
        """The rig under Working on; refuses (RuntimeError with the reason) when there is none to act on."""
        return common.require_rig()

    def refresh(self):
        if hasattr(self, "textured"):
            self.textured.blockSignals(True)
            self.textured.setChecked(self.mt.textured_default())
            self.textured.blockSignals(False)
        if hasattr(self, "game_note"):
            try:
                self.game_note.setText(common.maya_fo4("user_paths").missing_message(
                    ["game_data_folder", "mesh_folders", "mod_folders"], "the game's prop meshes cannot load (files you attach by "
                    "path and your prop sources still work)"))
            except Exception as e:
                self.game_note.setText(str(e))
        self.attached.clear()
        try:
            ns = self.rig()
        except Exception as e:
            self.attached.addItem(str(e))
            return
        for p in self.pa.find_props(ns):
            item = QtWidgets.QListWidgetItem("%s on %s" % (p["anio"] or os.path.basename(p["model"]), p["bone"]))
            item.setData(QtCore.Qt.UserRole, p["group"])
            self.attached.addItem(item)

    def fill_list(self):
        text = self.search.text().strip().lower()
        self.list.clear()
        try:
            table = dict(self.pa.anio_table())
            table.update(self.pa.plugin_anio(self.pa.prop_sources()[0]))      # the added plugins' props, theirs first
        except Exception as e:
            self.list.addItem("The ANIO table cannot be read: %s" % e)
            return
        for key, rec in sorted(table.items()):
            if not rec.get("model"):
                continue
            if text and text not in key and text not in rec["model"]:
                continue
            item = QtWidgets.QListWidgetItem("%s  (%s)" % (rec["edid"], os.path.basename(rec["model"])))
            item.setData(QtCore.Qt.UserRole, rec["edid"])
            item.setToolTip("%s\n%s" % (rec["model"], rec.get("plugin", "")))
            self.list.addItem(item)

    def browse_clip(self):
        path = common.choose_file(self, "Clip whose props to attach", "hkx_props", "Havok animation (*.hkx)", self.clip.path())
        if path:
            self.set_clip(path)

    def set_clip(self, path):
        self.clip.setText(path)
        self.read_clip()

    def read_clip(self):
        self.clip_list.clear()
        self.found = []
        path = self.clip.path()
        if not os.path.isfile(path):
            return
        try:
            self.found = self.pa.props_from_clip(path)
        except Exception as e:
            self.clip_list.addItem("Cannot read this clip: %s" % e)
            return
        if not self.found:
            self.clip_list.addItem("No AnimObjLoad or AnimObjDraw annotation in this clip.")
        for p in self.found:
            if p["model"]:
                item = QtWidgets.QListWidgetItem("%s at %.2f s: %s (%s)" % (p["anio"], p["time"], os.path.basename(p["model"]),
                                                                          p.get("plugin") or "game table"))
                self.clip_list.addItem(item)
                continue
            self.clip_list.addItem("%s at %.2f s: no record found%s" % (p["anio"], p["time"],
                                                                          "; closest files:" if p["candidates"] else
                                                                          "; add the mod's folder and plugin under Prop sources"))
            for score, path in p["candidates"]:
                item = QtWidgets.QListWidgetItem("    %s  (match %.0f%%)" % (os.path.basename(path), 100 * score))
                item.setData(QtCore.Qt.UserRole, (p["anio"], path))
                item.setToolTip(path)
                self.clip_list.addItem(item)

    def attach_candidate(self):
        item = self.clip_list.currentItem()
        data = item.data(QtCore.Qt.UserRole) if item is not None else None
        if not data:
            self.log.say("Pick one of the closest files listed under a name that found no model.")
            return None
        anio, path = data
        rep = common.guarded(self.log, lambda: self.pa.attach_prop(path, namespace=self.rig(), anio=anio, log=self.log.say,
                                                                     textured=self.textured.isChecked()))
        if rep:
            self.refresh_visibility()
        self.refresh()
        return rep

    def attach_clip(self):
        def go():
            path = self.clip.path()
            if not os.path.isfile(path):
                self.log.say("Choose a clip first.")
                return None
            done, missing = self.pa.attach_from_clip(path, namespace=self.rig(), log=self.log.say, textured=self.textured.isChecked(),
                                                     timing=False)
            self.pa.refresh_visibility(self.rig(), always=self.always.isChecked(), log=self.log.say)
            if missing:
                self.log.say("No model for: %s. Pick one of the closest files in the list and press "
                             "Attach the picked file for this name, or add the mod under Prop sources." % ", ".join(missing))
            if not done and not missing:
                self.log.say("Nothing new to attach.")
            self.refresh()
            return done
        return common.guarded(self.log, go)

    def attach_picked(self):
        item = self.list.currentItem()
        if item is None or not item.data(QtCore.Qt.UserRole):
            self.log.say("Pick a prop in the list first.")
            return None
        return common.guarded(self.log, lambda: self._attach(item.data(QtCore.Qt.UserRole)))

    def attach_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Prop mesh", "", "NIF (*.nif)")
        if path:
            return common.guarded(self.log, lambda: self._attach(path))
        return None

    def _attach(self, what):
        rep = self.pa.attach_prop(what, namespace=self.rig(), bone=self.bone.currentData(), log=self.log.say,
                                  textured=self.textured.isChecked())
        self.refresh()
        return rep

    def remove_selected(self):
        def go():
            n = 0
            for item in self.attached.selectedItems():
                g = item.data(QtCore.Qt.UserRole)
                if g:
                    n += self.pa.remove_props(group=g)
            self.log.say("Removed %d props." % n)
            self.refresh()
            return n
        return common.guarded(self.log, go)

    def remove_all(self):
        def go():
            n = self.pa.remove_props(namespace=self.rig())
            self.log.say("Removed %d props." % n)
            self.refresh()
            return n
        return common.guarded(self.log, go)

    def add_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with meshes (a Data folder or a mod folder)")
        if not folder:
            return
        self.wa.add_mesh_folder(folder)
        self.wa.library(refresh=True)
        self.log.say("Added %s to the mesh sources (%s)." % (folder, common.maya_fo4("user_paths").settings_path()))
        self.refresh()

    def edit_locations(self):
        up = common.maya_fo4("user_paths")
        if up.show_locations_dialog(self, ["game_data_folder", "mesh_folders", "texture_folders", "archives", "mod_folders"]):
            self.wa.library(refresh=True)
            self.refresh()


def create_widget(parent):
    return PropsPanel(parent)
