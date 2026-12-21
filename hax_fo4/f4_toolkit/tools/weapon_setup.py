"""Weapon browser: pick a vanilla weapon by its picture, show its mesh on the rig, set its seated pose.

One weapon tool. It also holds the pose features of the former Weapon setup panel: the
weapon pose from a clip frame, and saved presets. The scene logic is in maya_fo4.weapon_assembly
and maya_fo4.weapon_pose.
"""
import json
import os

import maya.cmds as cmds

from .. import common
from ..common import QtCore, QtGui, QtWidgets

TOOL = {
    "name": "Weapon browser",
    "category": "Rig",
    "tooltip": "Import any vanilla or user weapon mesh, textured, onto the rig by its picture, swap its parts, and set its "
               "seated pose. Also sets weapon poses from a clip or a saved preset.",
    "order": 20,
}

LAST_FOLDER = "haxFo4ImportLastFolder"
CATEGORIES = ("pistol", "rifle", "automatic", "shotgun", "heavy", "launcher", "energy", "melee", "thrown")
NONE = "(none)"


def _short(path):
    return os.path.splitext(os.path.basename(path or ""))[0]


# Display names for bench options the catalogue names only by file stem ("huntingriflestock", "barrelfinned"): the words
# the game's weapon files are made of, longest first when a stem is split. Display only: the bench is always set by index.
_WORDS = sorted(set("""
hunting rifle stock barrel finned box mag magazine scope sight sights short long light heavy ported vented compensator
suppressor muzzle brake grip standard sniper recon night vision reflex glow iron receiver extended quick drum pistol revolver
combat laser musket pipe bolt action automatic auto semi full marksman sharpshooter calibrated powerful hardened advanced
tactical comfort recoil compensated large small medium circle dot crosshair holo holographic bayonet blade spike serrated
assault gatling minigun shotgun double single round rounds shell ammo clip crank capacitor capacitors beam focuser splitter
gyro gyrocompensating improved reinforced shroud cover side top bottom front rear left right fire flame flamer tank nozzle
missile launcher fat man junk jet syringer radium deliverer ten mm forty four combat railway gauss cryolator plasma institute
alien blaster gamma gun broadsider harpoon handmade submachine thompson lever chinese officer sword machete knife pole hook
lightning extension irons blades nails razors chains logo barbed wire heating coil atom sledge duct tape leather wrap fluted
pin ring padded spring null oil filter supressor straight diffuser napalm fuel nozzle exploding base mod birdshead curved
plain copper bull raider sacrificial sacrifical wrench stun pack splitting camera cell shem drowne drowe fx world series
swatter bat saw no bracket glowpin rev sa hm f mag sac
""".split()), key=len, reverse=True)
_NOUNS = ("barrel", "stock", "mag", "magazine", "scope", "sight", "muzzle", "grip", "receiver")


def _split_words(stem):
    """'huntingriflestock' -> ['hunting', 'rifle', 'stock'] (known words, fewest unknown letters); underscores and numbers
    ('10mm', '45', '04') are word breaks; unknown runs stay whole."""
    import re
    out = []
    for part in re.split(r"[_\-\s]+", stem.lower()):
        for tok in re.findall(r"\d+mm|\d+|[a-z]+", part):
            out += [tok] if tok[0].isdigit() else _split_letters(tok)
    return out


def _split_letters(s):
    """The split of a run of letters into known words with the fewest unknown letters, then the fewest words."""
    words = set(_WORDS)
    best = [(0, 0, [])] + [None] * len(s)
    for i in range(len(s)):
        if best[i] is None:
            continue
        unk, n, toks = best[i]
        for j in range(i + 1, len(s) + 1):
            piece = s[i:j]
            cost = (unk + (0 if piece in words else len(piece)), n + 1, toks + [piece])
            if best[j] is None or cost[:2] < best[j][:2]:
                best[j] = cost
    toks = best[len(s)][2]
    out = []
    for t in toks:                         # unknown letters next to each other read as one word
        if out and t not in words and out[-1] not in words:
            out[-1] += t
        else:
            out.append(t)
    return out


def pretty_option(label, model=""):
    """A bench option's label for display: a game name stays as it is; a bare file stem is split into words and
    capitalised ("huntingriflestock" -> "Hunting rifle stock", "barrelfinned" -> "Barrel, finned", "boxmag" -> "Box mag").
    Returns (text, prettified: bool)."""
    raw = str(label or "")
    stem = _short(model)
    if not raw or not model or " " in raw or (raw.lower() != stem.lower() and not raw.islower()):
        return raw, False
    words = [w for w in _split_words(raw) if w]
    if not words:
        return raw, False
    if len(words) > 1 and words[0] in _NOUNS:
        text = "%s, %s" % (words[0].capitalize(), " ".join(words[1:]))
    else:
        text = " ".join(words).capitalize()
    return text, text != raw


def pretty_slot(slot):
    """A bench slot's name for display: a numbered copy reads as the next number ("Scope001" -> "Scope 2")."""
    import re
    m = re.match(r"^(.*?)(\d{3})$", str(slot))
    if m and m.group(1):
        return "%s %d" % (m.group(1), int(m.group(2)) + 1)
    return str(slot)


class WeaponPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(WeaponPanel, self).__init__(parent)
        self.wa = common.maya_fo4("weapon_assembly")
        self.wp = common.maya_fo4("weapon_pose")
        self.backend = common.maya_fo4("hkx_backend")
        self.entry = None
        self.chosen = {}
        self.part_boxes = {}
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(common.note("Pick a weapon, check its parts, press Import. The mesh follows the rig's weapon bones, so the bolt, "
                                  "magazine and trigger controls move their parts. It is for display only and never exports."))

        # ---- browser
        frame, box = common.section("Weapons")
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search by name")
        self.search.textChanged.connect(self.fill_grid)
        self.category = common.combo([("All categories", "")] + [(c.capitalize(), c) for c in CATEGORIES], "Show one category")
        common.sized(self.category, "setMinimumWidth", 140)
        self.category.currentIndexChanged.connect(self.fill_grid)
        self.origin = common.combo([("All sources", ""), ("Built-in", "built-in"), ("User weapons", "user")],
                                   "Built-in: the game's weapons that ship with the toolkit. User weapons: made with the Weapon builder.")
        self.origin.currentIndexChanged.connect(self.fill_grid)
        box.addWidget(common.row(self.search, self.category, self.origin, stretch=False))
        self.grid = QtWidgets.QListWidget()
        self.grid.setViewMode(QtWidgets.QListView.IconMode)
        common.sized(self.grid, "setIconSize", 96, 96)
        common.sized(self.grid, "setGridSize", 112, 128)
        self.grid.setResizeMode(QtWidgets.QListView.Adjust)
        self.grid.setMovement(QtWidgets.QListView.Static)
        self.grid.setWordWrap(True)
        common.sized(self.grid, "setMinimumHeight", 290)
        self.grid.currentItemChanged.connect(lambda *_: self.pick())
        self.grid.itemDoubleClicked.connect(lambda *_: self.import_weapon())
        box.addWidget(self.grid)
        self.count = common.note("")
        self.pictures = common.combo([("Textured pictures", False), ("Grey pictures", True)],
                                     "Which pictures the grid shows for the built-in weapons")
        self.pictures.currentIndexChanged.connect(self.fill_grid)
        box.addWidget(common.row(self.count, self.pictures, stretch=False))
        box.addWidget(common.row(common.button("Weapon builder", self.open_builder,
                                               "Open the Weapon builder to add a modded weapon from a folder of NIFs"),
                                 common.button("Edit in builder", self.edit_in_builder,
                                               "Reopen the picked user weapon in the Weapon builder to change its setup")))
        lay.addWidget(frame)

        # ---- details
        frame, box = common.section("Selected weapon")
        self.picture = QtWidgets.QLabel()
        common.sized(self.picture, "setFixedSize", 160, 160)
        self.title = QtWidgets.QLabel("Nothing picked")
        self.title.setProperty("f4", "section-label")
        self.status = common.note("")
        info = QtWidgets.QWidget()
        il = QtWidgets.QVBoxLayout(info)
        il.setContentsMargins(0, 0, 0, 0)
        il.addWidget(self.title)
        il.addWidget(self.status)
        il.addStretch()
        box.addWidget(common.row(self.picture, info, stretch=False))
        self.view = common.combo([("Follow Main.weaponRest", None), ("First person", "1st"), ("Third person", "3rd")],
                                 "First person uses the _1 models where they exist. Follow uses the rig's Main.weaponRest.")
        box.addWidget(common.row(QtWidgets.QLabel("Model"), self.view))
        self.parts_widget = QtWidgets.QWidget()
        self.parts_form = QtWidgets.QFormLayout(self.parts_widget)
        self.parts_form.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.parts_widget)
        box.addWidget(common.row(common.button("Back to the default parts", self.default_parts, "Put back the catalogue's default part on every socket")))
        lay.addWidget(frame)

        # ---- options and actions
        frame, box = common.section("Import")
        self.set_pose = QtWidgets.QCheckBox("Set the weapon part controls to this weapon's seated pose")
        self.set_pose.setChecked(True)
        self.set_pose.setToolTip("Sets the 13 part controls (bolt, extras, magazine and children, optics, trigger) so the bones hold the "
                                 "weapon's seated values. Main.weaponRest is respected: the bones get the values, whatever zero means.")
        self.pose_source = common.combo([("Clip seat where the study has one", "clip"), ("The NIF's node layout", "nif")],
                                        "Clip seat: the values vanilla clips of this weapon hold (39 weapons). NIF: the mesh's own node layout.")
        self.pose_source.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.grip = QtWidgets.QCheckBox("Also set Weapon_R to this weapon's grip")
        self.grip.setToolTip("The weapon's position in the hand from its clip preset. Off leaves Weapon_R as it is. WeaponLeft_L is never changed.")
        self.key = QtWidgets.QCheckBox("Key the controls on the current frame")
        self.key.setToolTip("Off: a held pose with no keys (a channel that already has keys gets a key instead, its keys stay). On: one key.")
        self.mt = common.maya_fo4("materials")
        self.textured = QtWidgets.QCheckBox("Show game textures")
        self.textured.setChecked(self.mt.textured_default())
        self.textured.setToolTip("On: each shape gets its game material (textures, normal map, alpha). Off: the plain grey look. "
                                 "A shape whose texture cannot be found is grey either way, and the log names the file.")
        self.textured.toggled.connect(lambda on: cmds.optionVar(intValue=(self.mt.TEXTURED_VAR, int(bool(on)))))
        self.tex_max = common.combo([("512", 512), ("1024", 1024), ("2048", 2048), ("Full size", 0)],
                                    "Largest texture side loaded. Smaller is faster on first import and uses less memory.")
        idx = self.tex_max.findData(self.mt.texture_max())
        self.tex_max.setCurrentIndex(idx if idx >= 0 else 1)
        self.tex_max.currentIndexChanged.connect(lambda *_: cmds.optionVar(intValue=(self.mt.TEX_MAX_VAR, int(self.tex_max.currentData()))))
        box.addWidget(self.set_pose)
        box.addWidget(common.row(QtWidgets.QLabel("Seated pose from"), self.pose_source))
        box.addWidget(self.grip)
        box.addWidget(self.key)
        box.addWidget(common.row(self.textured, QtWidgets.QLabel("Texture size"), self.tex_max))
        self.plain_view = QtWidgets.QCheckBox("Viewport view without tone mapping (brighter textures)")
        self.plain_view.setToolTip("Maya's default view (ACES SDR-video) darkens dark textures such as gun metal a lot. On: the color "
                                   "management view becomes Un-tone-mapped (sRGB), as the pictures use. Off: back to the view you had.")
        self.plain_view.setChecked(self._view_is_plain())
        self.plain_view.toggled.connect(self.set_plain_view)
        box.addWidget(self.plain_view)
        box.addWidget(common.row(common.button("Show textures in the viewports", self.show_viewport_textures,
                                               "Turn on texture display in every viewport (the same as pressing 6 in each)"),
                                 common.button("Fix texture paths", self.fix_texture_paths,
                                               "Weapons and props in this scene whose texture files are missing (a cleared or "
                                               "moved texture cache, a scene from another computer): find each texture again "
                                               "or make it again from your game and mod files"),
                                 common.button("Clear texture cache", self.clear_cache,
                                               "Delete the converted textures. They are made again on the next import; press "
                                               "Fix texture paths for the weapons already in this scene.")))
        self.fetch_one = common.button("Fetch this weapon's textures", lambda: self.fetch_textures(False),
                                       "Copy the picked weapon's materials and textures from your game files into your toolkit data "
                                       "folder (weapon_textures), so it shows textured later without the game files")
        self.fetch_all = common.button("Fetch all catalogue weapons", lambda: self.fetch_textures(True),
                                       "The same for every catalogue weapon and part (about 1.3 GB, once). Useful with the Lite "
                                       "package, which ships no weapon textures")
        box.addWidget(common.row(self.fetch_one, self.fetch_all))
        self.run_button = common.button("Import the weapon", self.import_weapon,
                                        "Assemble the picked weapon and show it on the rig under Working on", "primary")
        self.run_row = common.flow(self.run_button,
                                  common.button("Replace the shown weapon", self.replace_weapon,
                                                "Swap the weapon this rig shows for the one picked here, with these parts"),
                                  common.button("Remove the weapon", self.remove_weapon, "Remove the weapon mesh from the rig under Working on"),
                                  common.button("Seated pose only", self.pose_only,
                                                "Set the seated pose (and grip) of the picked weapon without touching the mesh"))
        self.on_rig = common.note("")
        box.addWidget(self.on_rig)
        self.sources = common.note("")
        box.addWidget(common.row(self.sources, common.button("Add a mesh folder...", self.add_folder,
                                                             "Add a folder with meshes (a Data folder or a mod folder) to the places searched for NIFs"),
                                 common.button("Locations...", self.edit_locations,
                                               "Where the game's Data folder, extracted meshes and textures and more archives are "
                                               "(saved in your toolkit settings file, outside the installed tools)"), stretch=False))
        lay.addWidget(frame)

        # ---- the weapon bench of an imported weapon (maya_fo4.weapon_control): one choice per attachment slot
        self.bench_ctrl = None
        self.bench_boxes = {}
        self.bench_frame, box = common.section("Weapon bench: swap the imported weapon's attachments")
        self.bench_pick = QtWidgets.QComboBox()
        self.bench_pick.setToolTip("The imported weapon whose attachments these choices swap (one per rig).")
        common.fit_combo(self.bench_pick, 16)
        self.bench_pick.currentIndexChanged.connect(lambda *_: self._bench_picked())
        self.bench_pick_row = common.row(QtWidgets.QLabel("Weapon"), self.bench_pick, stretch=False)
        box.addWidget(self.bench_pick_row)
        self.bench_note = common.note("")
        box.addWidget(self.bench_note)
        self.bench_widget = QtWidgets.QWidget()
        self.bench_form = QtWidgets.QFormLayout(self.bench_widget)
        self.bench_form.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.bench_widget)
        box.addWidget(common.row(common.button("Select the weapon bench control", self.select_bench,
                                               "Select the weapon's WeaponBench control (the amber gear above the weapon); its "
                                               "attributes in the channel box are the same choices")))
        lay.addWidget(self.bench_frame)

        # ---- the former Weapon setup features
        frame, box = common.section("Weapon pose from a clip")
        self.path = common.PathEdit("file", (".hkx",), "An idle or reload .hkx of the weapon")
        self.path.path_set.connect(lambda _p: self.describe())
        box.addWidget(common.row(self.path, common.button("Choose clip...", self.browse, "Pick a clip of the weapon"), stretch=False))
        self.frame = QtWidgets.QSpinBox()
        self.frame.setRange(0, 100000)
        self.frame.setToolTip("Frame of the clip to read, counted from 0")
        self.info = common.note("No clip picked.")
        box.addWidget(common.row(QtWidgets.QLabel("Clip frame"), self.frame))
        box.addWidget(self.info)
        box.addWidget(common.row(common.button("Apply the clip's weapon pose", self.apply_clip,
                                               "Reads that frame and sets Weapon_R, WeaponLeft_L and the part controls to it, in their default spaces.")))
        lay.addWidget(frame)

        frame, box = common.section("Presets")
        self.presets = QtWidgets.QComboBox()
        self.presets.setToolTip("Saved weapon poses. Yours are in the fo4_weapon_poses folder of your Maya folder.")
        box.addWidget(common.row(self.presets, common.button("Apply the preset", self.apply_preset, "Set the weapon controls to the chosen preset"), stretch=False))
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText("Name for a new preset, for example Hunting rifle")
        box.addWidget(common.row(self.name, common.button("Save the current pose", self.save_preset,
                                                          "Reads the weapon bones on the current frame and saves them under this name"), stretch=False))
        lay.addWidget(frame)
        self.log = common.LogBox("FO4 Weapon", 80)
        lay.addWidget(self.log)
        # The run buttons and, under them at full width, the bar that shows what a build or scan is doing.
        self.job = common.JobBar()
        self.run_holder = QtWidgets.QWidget()
        _hold = QtWidgets.QVBoxLayout(self.run_holder)
        common.margins(_hold, 0, spacing=4)
        _hold.addWidget(self.run_row)
        _hold.addWidget(self.job)
        lay.addWidget(self.run_holder)
        self.first_control = self.search
        common.pin(self, bottom=[self.run_holder])
        self.fill_grid()
        self.refresh()

    # ------------------------------------------------------------------ catalogue
    def catalogue(self):
        try:
            return self.wa.all_weapons()
        except Exception as e:
            self.count.setText("The weapon catalogue cannot be read: %s" % e)
            return []

    def fill_grid(self):
        text = self.search.text().strip().lower()
        cat = self.category.currentData()
        origin = self.origin.currentData()
        grey = bool(self.pictures.currentData())
        keep = self.entry["id"] if self.entry else None
        self.grid.blockSignals(True)
        self.grid.clear()
        shown = 0
        weapons = self.catalogue()
        for w in weapons:
            if cat and w["category"] != cat:
                continue
            if origin and w.get("origin") != origin:
                continue
            if text and text not in w["name"].lower() and text not in w["id"]:
                continue
            user = w.get("origin") == "user"
            item = QtWidgets.QListWidgetItem(w["name"] + (" (user)" if user else ""))
            thumb = self.wa.thumbnail_path(w, grey=grey)
            if thumb and os.path.isfile(thumb):
                item.setIcon(QtGui.QIcon(thumb))
            item.setData(QtCore.Qt.UserRole, w["id"])
            item.setToolTip("%s\n%s, %s, %s%s" % (w["name"], w["category"], w["status"], w.get("source", ""),
                                                  "\nUser weapon from %s" % w.get("source_folder", "") if user else ""))
            self.grid.addItem(item)
            shown += 1
            if w["id"] == keep:
                self.grid.setCurrentItem(item)
        self.grid.blockSignals(False)
        users = sum(1 for w in weapons if w.get("origin") == "user")
        self.count.setText("%d of %d weapons shown (%d user). Double click imports." % (shown, len(weapons), users))

    def select_weapon(self, weapon_id):
        """Pick a weapon by id from code. Returns True when it is in the grid."""
        for i in range(self.grid.count()):
            if self.grid.item(i).data(QtCore.Qt.UserRole) == weapon_id:
                self.grid.setCurrentRow(i)
                self.pick()
                return True
        return False

    def pick(self):
        item = self.grid.currentItem()
        if item is None:
            return
        try:
            self.entry = self.wa.catalogue_entry(item.data(QtCore.Qt.UserRole))
        except Exception as e:
            self.log.say(str(e))
            return
        e = self.entry
        self.title.setText(e["name"])
        pose = {"clip-verified": "clip-verified seated pose", "clip pose from the mod": "seated pose from one of the mod's clips"}.get(
            e["status"], "seated pose from the NIF only")
        lines = ["%s, %s" % (e["category"].capitalize(), pose)]
        if e.get("user"):
            lines.append("User weapon from %s." % (e.get("source_folder") or "?"))
        elif e.get("source") and e["source"] != "Fallout4":
            lines.append("From %s." % e["source"])
        if e.get("default_source") == "plugin" and e.get("plugin"):
            lines.append("Default parts: the game's %s template of %s." % (e["plugin"].get("template") or "default", e["plugin"].get("weapon")))
        elif e.get("default_rule") == "plugin" and e.get("plugin_weapon"):
            lines.append("Default parts from %s (%s)." % (e["plugin_weapon"].get("plugin"), e["plugin_weapon"].get("edid")))
        elif e.get("default_rule"):
            lines.append("Default parts: %s." % ("the builder's guess" if e.get("user") else "chosen by rule"))
        if e.get("skinned_note"):
            lines.append(e["skinned_note"])
        lines.append(_short(e["receiver"]))
        self.status.setText("\n".join(lines))
        thumb = self.wa.thumbnail_path(e, grey=bool(self.pictures.currentData()))
        self._thumb = thumb if thumb and os.path.isfile(thumb) else None
        self._show_picture()
        self.chosen = dict(e.get("default_parts") or {})
        self.build_parts()

    def _show_picture(self):
        """The picked weapon's picture at the picture box's size (160 pixels at text size 100 %)."""
        thumb = getattr(self, "_thumb", None)
        if thumb:
            self.picture.setPixmap(QtGui.QPixmap(thumb).scaled(common.px(160), common.px(160), QtCore.Qt.KeepAspectRatio,
                                                               QtCore.Qt.SmoothTransformation))
        else:
            self.picture.clear()

    def on_text_scale(self, scale):
        """Text size changed (the toolkit's Settings): the picture box grew or shrank, so redraw its picture."""
        self._show_picture()

    def default_parts(self):
        """With an imported weapon's bench shown: every slot back to its default, through the bench control. Before an
        import: the parts chosen for the next import back to the catalogue's defaults."""
        if self.bench_ctrl and cmds.objExists(self.bench_ctrl):
            def go():
                wc = common.maya_fo4("weapon_control")
                info = json.loads(cmds.getAttr(self.bench_ctrl + "." + wc.INFO_ATTR) or "{}")
                loadout = wc.set_loadout(self.bench_ctrl, {sl["slot"]: int(sl.get("default", 0)) for sl in info.get("slots", [])})
                self.log.say("Weapon bench: every slot back to its default (%s)." % ", ".join("%s %s" % kv for kv in sorted(loadout.items())))
                self.fill_bench()
                return loadout
            return common.guarded(self.log, go)
        if self.entry:
            self.chosen = dict(self.entry.get("default_parts") or {})
            self.build_parts()

    def build_parts(self):
        """One drop-down per socket the current assembly offers. A socket a part brings appears when that part is chosen."""
        while self.parts_form.rowCount():
            self.parts_form.removeRow(0)
        self.part_boxes = {}
        e = self.entry
        if not e:
            return
        sockets = {s["name"]: s for s in e.get("sockets", [])}
        names = dict(e.get("part_names") or {})
        for s in sockets.values():
            names.update(s.get("names") or {})
        try:
            ordered, _ = self.wa.resolve_parts(e, self.chosen)
            asm = self.wa.assemble(self.wa.library(extra=self.wa.entry_folders(e)), e["receiver"], ordered)
            placed = {a["socket"][2:] for a in asm.report["attached"]}
            offered = [s for s in sockets if s in placed or s in self.wa.available_sockets(asm)]
        except Exception as exc:
            offered = list(sockets)
            self.log.say("Parts of %s could not be checked: %s" % (e["name"], exc))
        if not offered:
            self.parts_form.addRow(common.note("This weapon has no swappable parts."))
        for name in offered:
            box = QtWidgets.QComboBox()
            box.addItem(NONE, "")
            for c in sockets[name]["candidates"]:
                box.addItem("%s (%s)" % (names[c], _short(c)) if names.get(c) else _short(c), c)
            want = self.chosen.get(name, "")
            idx = box.findData(want)
            box.setCurrentIndex(idx if idx >= 0 else 0)
            box.setToolTip("Parts that plug into the %s socket" % name)
            common.sized(box, "setMinimumWidth", 240)
            box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
            box.currentIndexChanged.connect(lambda _i, n=name, b=box: self._part_changed(n, b))
            self.part_boxes[name] = box
            self.parts_form.addRow(name, box)

    def _part_changed(self, socket, box):
        self.chosen[socket] = box.currentData() or ""
        QtCore.QTimer.singleShot(0, self.build_parts)

    def set_part(self, socket, path):
        """Choose a part from code ("" leaves the socket empty)."""
        self.chosen[socket] = path or ""
        self.build_parts()

    # ------------------------------------------------------------------ weapon bench
    def _bench_rows(self):
        try:
            return common.maya_fo4("weapon_control").list_weapons()
        except Exception:
            return []

    def refresh_bench(self, control=None):
        """Show the bench of an imported weapon: control when given, else the one on the rig under Working on, else the
        first in the scene. Hidden when the scene has none."""
        rows = [r for r in self._bench_rows() if r.get("control")]
        names = {}
        try:
            names = {r["namespace"]: r["name"] for r in common.maya_fo4("rig_utils").rigs()}
        except Exception:
            pass
        self.bench_pick.blockSignals(True)
        self.bench_pick.clear()
        for r in rows:
            self.bench_pick.addItem("%s on %s" % (r.get("name") or r.get("id"), names.get(r.get("namespace") or "", "the rig")), r["control"])
        want = control
        if want is None and self.bench_ctrl and any(r["control"] == self.bench_ctrl for r in rows):
            want = self.bench_ctrl
        if want is None:
            ns = common.rig_namespace()
            want = next((r["control"] for r in rows if (r.get("namespace") or "") == (ns or "")), rows[0]["control"] if rows else None)
        i = self.bench_pick.findData(want) if want else -1
        self.bench_pick.setCurrentIndex(i if i >= 0 else 0)
        self.bench_pick.blockSignals(False)
        self.bench_pick_row.setVisible(len(rows) > 1)
        self.bench_frame.setVisible(bool(rows))
        self._bench_picked()

    def _bench_picked(self):
        ctrl = self.bench_pick.currentData()
        self.bench_ctrl = ctrl if ctrl and cmds.objExists(ctrl) else None
        self.fill_bench()

    def fill_bench(self):
        """One choice per slot of the bench control, following its attributes: an attribute-changed callback on the
        control (OpenMaya, synchronous, so a channel box edit or an undo shows at once), in the toolkit's job registry. It
        goes on a rebuild, on the weapon's removal and when the toolkit closes, and with the scene, since it belongs to the
        control node."""
        jobs = common.maya_fo4("jobs")
        jobs.remove_callback("weapon_bench")
        while self.bench_form.rowCount():
            self.bench_form.removeRow(0)
        self.bench_boxes = {}
        ctrl = self.bench_ctrl
        if not ctrl:
            self.bench_note.setText("")
            return
        wc = common.maya_fo4("weapon_control")
        try:
            info = json.loads(cmds.getAttr(ctrl + "." + wc.INFO_ATTR) or "{}")
        except Exception as e:
            self.bench_note.setText("The weapon bench control cannot be read: %s" % e)
            return
        slots = info.get("slots") or []
        self.bench_note.setText("%s: %d attachment slot(s). A change swaps the shown part at once; the control %s holds the same "
                                "choices in the channel box." % (info.get("name") or info.get("weapon") or "Weapon", len(slots),
                                                                 ctrl.split("|")[-1]) if slots else "This weapon has no attachment slots.")
        for sl in slots:
            slot = sl["slot"]
            box = QtWidgets.QComboBox()
            for j, o in enumerate(sl.get("options") or []):
                label = o.get("label") if isinstance(o, dict) else str(o)
                model = o.get("model", "") if isinstance(o, dict) else ""
                text, _did = pretty_option(label, model)
                box.addItem(text + ("  (default)" if j == int(sl.get("default", 0)) else ""), j)
                box.setItemData(j, "%s\n%s" % (label, model) if model else label, QtCore.Qt.ToolTipRole)
            try:
                box.setCurrentIndex(int(cmds.getAttr("%s.%s" % (ctrl, slot))))
            except Exception:
                pass
            box.setToolTip("The %s of the imported weapon. Changing it swaps the part on the weapon (%s.%s)." % (
                pretty_slot(slot).lower(), ctrl.split("|")[-1], slot))
            common.fit_combo(box, 14)
            box.currentIndexChanged.connect(lambda i, sl_=slot: self._bench_changed(sl_, i))
            self.bench_boxes[slot] = box
            self.bench_form.addRow(pretty_slot(slot), box)
        names = set(sl["slot"] for sl in slots)
        if names:
            def add():
                import maya.api.OpenMaya as om
                sel = om.MSelectionList()
                sel.add(ctrl)
                node = sel.getDependNode(0)

                def changed(msg, plug, _other, _data):
                    if not common.alive(self):
                        return
                    if msg & om.MNodeMessage.kAttributeSet:
                        attr = plug.partialName(False, False, False, False, False, True)     # the long attribute name
                        if attr in names:
                            self._bench_follow(attr)
                return om.MNodeMessage.addAttributeChangedCallback(node, changed)
            jobs.register_callback("weapon_bench", add)

    def _bench_changed(self, slot, index):
        if not self.bench_ctrl or index < 0:
            return
        common.guarded(self.log, lambda: common.maya_fo4("weapon_control").set_loadout(self.bench_ctrl, {slot: int(index)}))

    def _bench_follow(self, slot):
        """The attribute changed (channel box, undo, a script): the choice follows, after Maya's command is done."""
        def later():
            try:
                box = self.bench_boxes.get(slot)
                # The panel or the box may be gone by now (a rebuild, the toolkit closed or reloaded): never touch a
                # deleted widget.
                if not common.alive(self) or not common.alive(box) or not self.bench_ctrl or not cmds.objExists(self.bench_ctrl):
                    return
                v = int(cmds.getAttr("%s.%s" % (self.bench_ctrl, slot)))
                if box.currentIndex() != v:
                    box.blockSignals(True)
                    box.setCurrentIndex(v)
                    box.blockSignals(False)
            except RuntimeError:
                pass                       # the panel is gone (closed or reloaded)
        QtCore.QTimer.singleShot(0, later)

    def select_bench(self):
        if not self.bench_ctrl or not cmds.objExists(self.bench_ctrl):
            self.log.say("No imported weapon has a weapon bench control. Import a weapon first.")
            return None
        cmds.select(self.bench_ctrl, replace=True)
        self.log.say("Selected %s." % self.bench_ctrl.split("|")[-1])
        return self.bench_ctrl

    # ------------------------------------------------------------------ rig and actions
    def rig(self):
        """The rig under Working on; refuses (RuntimeError with the reason) when there is none to act on."""
        return common.require_rig()

    def refresh(self):
        keep = self.presets.currentText()
        self.presets.clear()
        for name, path in sorted(self.wp.list_presets().items()):
            self.presets.addItem(name, path)
        if keep:
            self.presets.setCurrentText(keep)
        try:
            ns = self.rig()
            shown = [w for w in self.wa.list_weapons() if w["namespace"] == ns]
            self.on_rig.setText("This rig shows %s (%s person)." % (shown[0]["name"], "first" if shown[0]["view"] == "1st" else "third")
                                if shown else "This rig shows no weapon.")
        except Exception as e:
            self.on_rig.setText(str(e))
        try:
            lib = self.wa.library()
            text = "Mesh sources: %d folders, %d archives." % (len(lib.folders), len(lib.archive_paths))
            missing = common.maya_fo4("user_paths").missing_message(
                ["game_data_folder", "mesh_folders"], "weapon meshes cannot load (the pictures still show; textures come from "
                "the copy shipped with the tools where it has them)")
            self.sources.setText(missing or text)
        except Exception as e:
            self.sources.setText("Mesh sources: %s" % e)
        if hasattr(self, "bench_frame"):
            self.refresh_bench()

    def edit_locations(self):
        up = common.maya_fo4("user_paths")
        if up.show_locations_dialog(self, ["game_data_folder", "mesh_folders", "texture_folders", "archives", "mod_folders"]):
            self.wa.library(refresh=True)
            self.refresh()

    def _options(self):
        return dict(view=self.view.currentData(), parts={k: v for k, v in self.chosen.items()}, set_pose=self.set_pose.isChecked(),
                    pose_source=self.pose_source.currentData(), key=self.key.isChecked(), grip=self.grip.isChecked())

    def _import(self, replace):
        if not self.entry:
            self.log.say("Pick a weapon first.")
            return None
        opts = self._options()
        parts = {s: opts["parts"].get(s, "") for s in [x["name"] for x in self.entry.get("sockets", [])]}
        with self.job.running("Replacing the weapon" if replace else "Importing the weapon"):
            rep = self.wa.import_weapon(self.entry, namespace=self.rig(), view=opts["view"], parts=parts, set_pose=opts["set_pose"],
                                        pose_source=opts["pose_source"], key=opts["key"], grip=opts["grip"], replace=replace, log=self.log.say)
        for s in rep["assembly"]["skipped"]:
            self.log.say("Not shown, %s: %s" % (_short(s["part"]), s["reason"]))
        if rep.get("pose"):
            self.log.say("Seated pose: %s." % rep["pose"]["source"])
            if rep["pose"].get("skipped_animated"):
                self.log.say("Left as animated (their keys were not touched): %s." % ", ".join(rep["pose"]["skipped_animated"][:8]))
        control = rep.get("control")
        if control:
            # No viewport framing (it would move the animator's camera). The control is selected only when nothing was.
            if not (cmds.ls(selection=True) or []):
                cmds.select(control, replace=True)
                self.log.say("Weapon bench: %s is selected; its attributes swap the attachments (also under Weapon bench in "
                             "this panel)." % control.split("|")[-1])
            else:
                self.log.say("Weapon bench: %s, the amber gear above the weapon, swaps its attachments (selection left as it "
                             "was; Select the weapon bench control picks it)." % control.split("|")[-1])
        m = rep.get("materials") or {}
        if m.get("textured"):
            self.log.say("Textures: %d shapes textured, %d grey, %d see-through, %d materials, %.1f s."
                         % (m["textured_shapes"], m["grey_shapes"], m["glass_shapes"], m["materials"], m["seconds"]))
            shown = self.wa.viewport_textures()
            if shown and not any(shown.values()):
                self.log.say("The viewports do not show textures: press 6 in a viewport, or Show textures in the viewports.")
        self.refresh()
        if control:
            self.refresh_bench(control)
        return rep

    def open_builder(self, entry=None):
        """Open the Weapon builder tool of the toolkit window (and reopen a user weapon in it)."""
        def go():
            from .. import window
            w = window.instance()
            if w is None:
                raise RuntimeError("The toolkit window is not open.")
            w.open_tool("weapon_builder")
            panel = w.widgets.get("weapon_builder")
            if panel is not None and entry is not None:
                panel.edit_entry(entry["id"])
            return panel
        return common.guarded(self.log, go)

    def _view_is_plain(self):
        try:
            return cmds.colorManagementPrefs(q=True, viewTransformName=True) == common.maya_fo4("weapon_builder").PLAIN_VIEW
        except Exception:
            return False

    def set_plain_view(self, on):
        """Switch the color management view to Un-tone-mapped (sRGB), or back to the one used before."""
        wb = common.maya_fo4("weapon_builder")
        if on:
            old = wb.set_view_transform(cmds, wb.PLAIN_VIEW)
            if old and old != wb.PLAIN_VIEW:
                cmds.optionVar(stringValue=("fo4WeaponPreviousView", old))
            self.log.say("Viewport view: %s (it was %s)." % (wb.PLAIN_VIEW, old))
        else:
            back = cmds.optionVar(q="fo4WeaponPreviousView") if cmds.optionVar(exists="fo4WeaponPreviousView") else "ACES 1.0 SDR-video (sRGB)"
            wb.set_view_transform(cmds, back)
            self.log.say("Viewport view: back to %s." % back)
        return self._view_is_plain()

    def show_viewport_textures(self):
        shown = self.wa.viewport_textures(True)
        self.log.say("Texture display is on in %d viewports." % sum(1 for v in shown.values() if v))
        return shown

    def edit_in_builder(self):
        if not self.entry or not self.entry.get("user"):
            self.log.say("Pick a user weapon first. Built-in weapons are not edited in the builder.")
            return None
        return self.open_builder(self.entry)

    def fetch_textures(self, every):
        """materials.ship_catalogue_textures into the user's fetched folder, for the picked weapon or the whole catalogue,
        with a progress dialog that can cancel."""
        up = common.maya_fo4("user_paths")
        entry = getattr(self, "entry", None) or {}
        wid = entry.get("id")
        if not every and (not wid or entry.get("user")):
            self.log.say("Pick a catalogue weapon first (user weapons take their textures from their own mod folders).")
            return None
        out = up.fetched_textures_folder(create=True)
        dlg = QtWidgets.QProgressDialog("Fetching textures from the game files...", "Cancel", 0, 1000, self)
        dlg.setWindowTitle("Fetch weapon textures")
        dlg.setMinimumDuration(0)
        dlg.setValue(0)

        def progress(fraction, text):
            dlg.setValue(int(fraction * 1000))
            dlg.setLabelText(text)
            QtWidgets.QApplication.processEvents()
            return not dlg.wasCanceled()

        def go():
            try:
                rep = self.mt.ship_catalogue_textures(out=out, weapons=None if every else [wid], log=self.log.say, progress=progress)
            except RuntimeError as e:
                self.log.say("%s %s" % (e, up.missing_message(["game_data_folder", "texture_folders"],
                                                             "textures cannot be fetched") or ""))
                return None
            finally:
                dlg.close()
            self.log.say("%s %d textures and %d conversions into %s (%.1f MB in that folder)."
                         % ("Stopped:" if rep.get("cancelled") else "Fetched", rep["textures"], rep["converted"], out,
                            rep["bytes"] / 1048576.0))
            return rep
        return common.guarded(self.log, go)

    def fix_texture_paths(self):
        def go():
            missing = self.mt.missing_texture_nodes()
            if not missing:
                self.log.say("Every weapon and prop texture in this scene points at a file that exists (%d checked)."
                             % len(self.mt.scene_texture_nodes()))
                return None
            def run(extra):
                dlg = QtWidgets.QProgressDialog("Finding textures", "Stop", 0, len(missing), self)
                dlg.setWindowTitle("Fix texture paths")
                dlg.setWindowModality(QtCore.Qt.WindowModal)
                dlg.setMinimumDuration(300)

                def progress(i, n):
                    dlg.setValue(i)
                    dlg.setLabelText("Texture %d of %d" % (i + 1, n))
                    QtWidgets.QApplication.processEvents()
                    return not dlg.wasCanceled()
                try:
                    return self.mt.fix_texture_paths(extra_folders=extra, log=self.log.say, progress=progress)
                finally:
                    dlg.close()
            rep = run([])
            self.log.say("Fixed %d of %d missing textures." % (len(rep["fixed"]), rep["missing"]))
            left = rep["missing"] - len(rep["fixed"])
            if left:
                # The scene names no folder that holds them (or none was found): ask once for the mod folder.
                names = ", ".join(os.path.basename(f) for f in rep["missing_folders"][:3])
                ask = QtWidgets.QMessageBox.question(
                    self, "Fix texture paths",
                    "%d texture%s still missing.%s\n\nPick the mod folder they came from?" % (
                        left, " is" if left == 1 else "s are",
                        ("\nThe scene names mod folders that are not on this computer: %s." % names) if names else ""))
                if ask == QtWidgets.QMessageBox.Yes:
                    start = os.path.dirname(rep["missing_folders"][0]) if rep["missing_folders"] else ""
                    picked = QtWidgets.QFileDialog.getExistingDirectory(
                        self, "Mod folder of the missing textures (the folder that holds textures and materials)",
                        start if os.path.isdir(start) else "")
                    if picked:
                        before = len(rep["fixed"])
                        rep2 = run([picked])
                        rep2["fixed"] = rep["fixed"] + rep2["fixed"]
                        rep2["missing"] = rep["missing"]
                        rep = rep2
                        self.log.say("With %s: fixed %d more; %d of %d missing textures fixed in all." % (
                            picked, len(rep["fixed"]) - before, len(rep["fixed"]), rep["missing"]))
            if rep["not_found"]:
                self.log.say("Not found in your game or mod files: %s. %s" % (
                    ", ".join(rep["not_found"][:8]) + (" and %d more" % (len(rep["not_found"]) - 8) if len(rep["not_found"]) > 8 else ""),
                    common.maya_fo4("user_paths").missing_message(["game_data_folder", "texture_folders", "mod_folders"],
                                                                  "these textures cannot be found") or
                    "Check Locations: the mod folder may have moved."))
            for e in rep["errors"][:5]:
                self.log.say("Error: %s" % e)
            return rep
        return common.guarded(self.log, go)

    def clear_cache(self):
        def go():
            import shutil
            folder = common.maya_fo4("user_paths").texture_cache_folder()
            n = len(os.listdir(folder))
            shutil.rmtree(folder, ignore_errors=True)
            self.log.say("Deleted %d converted textures from %s." % (n, folder))
            gone = len(self.mt.missing_texture_nodes())
            if gone:
                self.log.say("%d textures of this scene's weapons used them: press Fix texture paths to make them again." % gone)
            return n
        return common.guarded(self.log, go)

    def import_weapon(self):
        return common.guarded(self.log, lambda: self._import(False))

    def replace_weapon(self):
        return common.guarded(self.log, lambda: self._import(True))

    def remove_weapon(self):
        def go():
            ns = self.rig()
            ok = self.wa.remove_weapon(ns)
            self.log.say("Removed the weapon from the rig." if ok else "This rig shows no weapon.")
            self.refresh()
            return ok
        return common.guarded(self.log, go)

    def pose_only(self):
        def go():
            if not self.entry:
                self.log.say("Pick a weapon first.")
                return None
            ns = self.rig()
            opts = self._options()
            view = opts["view"] or ("1st" if self.wa.weapon_rest(ns) == "FirstPerson" else "3rd")
            pose = self.wp.seat_pose(self.entry, view, opts["pose_source"] if opts["set_pose"] else None, grip=opts["grip"])
            if not pose["bones"]:
                self.log.say("Nothing to set: tick the seated pose or the grip.")
                return None
            rep = self.wp.set_bone_locals(pose["bones"], namespace=ns, key=opts["key"], log=self.log.say)
            self.log.say("Seated pose: %s." % pose["source"])
            return rep
        return common.guarded(self.log, go)

    def add_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with meshes (a Data folder or a mod folder)")
        if not folder:
            return
        self.wa.add_mesh_folder(folder)
        self.wa.library(refresh=True)
        self.log.say("Added %s to the mesh sources (%s)." % (folder, common.maya_fo4("user_paths").settings_path()))
        self.refresh()

    # ------------------------------------------------------------------ pose from a clip, presets (the former Weapon setup)
    def browse(self):
        path = common.choose_file(self, "Clip of the weapon", "hkx_weapon_pose", "Havok animation (*.hkx)", self.path.path())
        if path:
            self.set_path(path)

    def set_path(self, path):
        self.path.setText(path)
        self.describe()

    def describe(self):
        path = self.path.path()
        if not os.path.isfile(path):
            self.info.setText("File not found." if path else "No clip chosen.")
            return
        try:
            clip = self.backend.read_clip(path)
            count = len([b for b in clip["bone_names"] if self.wp.is_weapon_bone(b)])
            self.frame.setMaximum(max(0, len(clip["frames"]) - 1))
            self.info.setText("%d frames, %d weapon bone tracks, %s person." % (len(clip["frames"]), count, "1st" if clip.get("skeleton") in ("1st", "pa1st") else "3rd"))
        except Exception as e:
            self.info.setText("Cannot read this file: %s" % e)

    def _apply(self, pose):
        rep = self.wp.apply_pose(pose, key=self.key.isChecked(), namespace=self.rig(), log=self.log.say)
        if rep["missing_controls"]:
            self.log.say("Controls not in the scene: %s" % ", ".join(rep["missing_controls"][:8]))
        return rep

    def apply_clip(self):
        path = self.path.path()
        if not os.path.isfile(path):
            self.log.say("Pick a clip first.")
            return None
        return common.guarded(self.log, lambda: self._apply(self.wp.pose_from_clip(path, self.frame.value())))

    def apply_preset(self):
        path = self.presets.currentData()
        if not path:
            self.log.say("There is no preset to apply. Save one first.")
            return None
        return common.guarded(self.log, lambda: self._apply(self.wp.load_preset(path)))

    def save_preset(self):
        name = self.name.text().strip()
        if not name:
            self.log.say("Type a name for the preset.")
            return None
        path = common.guarded(self.log, lambda: self.wp.save_preset(name, self.wp.pose_from_scene(namespace=self.rig(), name=name)))
        if path:
            self.log.say("Saved %s" % path)
            self.refresh()
            self.presets.setCurrentText(os.path.splitext(os.path.basename(path))[0])
        return path


def create_widget(parent):
    return WeaponPanel(parent)
