# Weapon browser, Weapon builder and Props

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

Three tools of the F4 Toolkit, all under "Rig". The Weapon browser shows game weapons and your own weapons with their textures and puts them on the rig. The Weapon builder turns a folder of modded weapon NIFs into a weapon for the browser. Props puts animation objects (stimpak, chems, food, tools) on the AnimObject bones. Status on 2026-11-14: scripted tests pass in mayapy and in GUI Maya. Nothing was checked in the game.

All three show meshes for display only. A weapon or prop is a group at the top of the Outliner (`fo4Weapon_<rig>`, `fo4Prop_<rig>_<name>`), outside the rig, in no set but its shading groups, drawn as a reference so a viewport click does not pick it. The exporter never sees it. Each tool acts on the rig under Working on at the top of the toolkit (with several rigs, the one whose control you select, or the one you pick there).

## Weapon browser

![The Weapon browser panel.|480](images/tool_weapon_setup.png)

### Pick and import

1. Type in the search box, pick a category (pistol, rifle, automatic, shotgun, heavy, launcher, energy, melee, thrown) or a source: "Built-in" (100 game weapons: 81 from Fallout4, 4 from Automatron, 5 from Far Harbor, 10 from Nuka-World) or "User weapons" (the ones you made with the Weapon builder, marked "(user)").
2. Click a weapon. The pane below shows its picture, where its seated pose comes from, where its default parts come from, and one drop-down per socket. Part names come from the game's mod records where there is one, for example "Long Barrel (10mmlongbarrel)".
3. Change a part in a drop-down if you want. A socket that another part brings (a muzzle on a barrel) appears when that part is chosen. "(none)" leaves the socket empty. "Back to the default parts" puts the default setup back.
4. "Model": Follow Main.weaponRest (first person models when the rig's weapon rest is FirstPerson), First person, or Third person. First person uses each file's `_1st` or `_1` model where one exists.
5. Press Import, or double click the picture.

The mesh follows the rig's game weapon bones: the receiver sits on WEAPON, and the bolt, magazine, trigger, extras and optics follow their bones. Move `WeaponMagazine_R` and the magazine part moves with it.

| Button | What it does |
|---|---|
| Import the weapon | Assembles the weapon and shows it on the rig under Working on. A rig that already shows a weapon refuses, and the log says to use Replace. |
| Replace the shown weapon | Removes the rig's weapon and imports the picked one with the parts in the drop-downs. Use it also after you change a part. |
| Remove the weapon | Removes the weapon from the rig under Working on. |
| Seated pose only | Sets the seated pose (and the grip, when ticked) without touching the mesh. |
| Add a mesh folder... | Adds a Data folder or a mod folder to the places searched for NIFs, materials and textures (the `mesh_folders` location, see "Locations"). |
| Locations... | Opens the locations dialog: the game's Data folder, extracted mesh and texture folders, more archives and mod folders. See "Locations" below. |
| Weapon builder | Opens the Weapon builder. |
| Edit in builder | Reopens the picked user weapon in the Weapon builder. |
| Show textures in the viewports | Turns on texture display in every viewport (the same as pressing 6 in each). |
| Clear texture cache | Deletes the converted textures. They are made again on the next import. |
| Fetch this weapon's textures | Copies the picked weapon's materials and textures (every part) from your game files into `weapon_textures` in your toolkit data folder, with a progress bar and Cancel. Afterwards the weapon shows textured without the game files. |
| Fetch all catalogue weapons | The same for every built-in weapon (about 1.3 GB, once). With the Lite package this gives the Full package's offline behaviour without the larger download. |

Import, Replace and Remove are one undo step each. "Textured pictures" or "Grey pictures" picks which picture set the grid shows for the built-in weapons.

### Default parts

The default parts of 91 built-in weapons are what the game spawns: the tool read the weapon (WEAP) and mod (OMOD) records of `Fallout4.esm` and the DLC masters, took the object template the game uses for the base weapon, and put each mod's model on the socket its plug names. Where a weapon's Default template picks parts at random, the plugin's fixed "Standard" template is used. Where a family name asks for another setup (Laser Rifle, Plasma Pistol, Pipe Revolver Rifle), the template with that word is used. The other 9 (Hammer, Machete, the super mutant melee weapons, Shem Drowne Sword, Aluminum Baseball Bat, Signal Flare and two pipe guns on a receiver no record uses) keep the earlier rule. Mods with no model, such as iron sights built into the receiver or the 10mm's very short barrel, add nothing, as in the game.

A barrel, grip or magazine mod without a model does not mean the weapon lacks that part: its geometry is in another file of the default build, and the entry's notes say where. The hunting rifle is the clearest case. `Fallout4.esm` gives its Default template `mod_HuntingRifle_Barrel_Short`, which has no model, and `mod_HuntingRifle_Grip_StockShort`, whose `huntingriflestockshort.nif` holds the short barrel as the shape `HuntingRifleShortBarrel001` (the full stock, `huntingriflestock.nif`, carries its own barrel the same way). So the default hunting rifle is the short, pistol-gripped rifle with a barrel ending at the forend, as the game spawns it; the long barrel belongs to the game's "Rifle" template (`mod_HuntingRifle_Barrel_Long`, `huntingriflebarrel.nif`; the rifle is then 64 units long instead of 36). The gauss rifle, radium rifle, Tesla rifle, alien blaster, cryolator, gamma gun, Thirst Zapper and Broadsider have such slots too, built into their receivers.

The flamer's fuel tank is a receiver mod of the game's template (`mod_Flamer_Receiver_TankStandard`, `flamerfueltank.nif`) that plugs into the flamer's `P-Receiver` socket. Until 2026-11-15 the default flamer had no tank. The tank is now the `Receiver` part of the default build, and the flamer's thumbnails were made again. An audit of all 100 defaults on that date found no other weapon whose game template places a mesh that the default leaves out. The check for each weapon is in `tests\test_weapon_catalogue.py`.

Moved attach points (2026-11-16). A part can carry a socket named `P-<slot>Move`, for example a long barrel's `P-MuzzleMove`. When nothing plugs into it, it moves that slot's attach point: the muzzle part then sits on the end of the barrel instead of on the stock that offers `P-Muzzle`. The assembly follows this rule when the Move socket is on another part than the one offering the attach point. Among the 100 default builds it changes one weapon: the laser musket's iron sight moves from the receiver to the front of its compact barrel (`lasermusketcompact.nif`, `P-ScopeMove`), and its pictures were made again.

### Weapon bench: swapping attachments

Every imported weapon gets a control named `WeaponBench_<weapon>` (with the rig's namespace in front for a referenced rig, for example `WeaponBench_hero_hunting_rifle`), after the game's weapons workbench, where attachments are swapped. It is a small amber gear above the receiver that travels with the weapon. It has one attribute per attachment slot of that weapon (`Barrel`, `Grip`, `Mag`, `Scope`, `Muzzle`, and slots such as the flamer's `Receiver` tank), each a list of the game's names for the parts: "Short Barrel", "Long Barrel", "Short Stock", "Reflex Sight (Dot)", "Suppressor". Pick another entry in the channel box and the weapon changes at once.

- A slot offers an empty entry only where the game can leave it empty: "No Muzzle", "Standard Sights" on the 10mm (sights built into the receiver), or "Short Barrel" on the hunting rifle, whose short barrel is part of the short stock. A part file no game mod names is listed by its file name after the game's parts.
- Parts follow each other as in the game. A suppressor sits on the end of whichever barrel is chosen (on the stock with the short barrel: 30.5 units from the receiver root, with the long barrel 58.7), a front sight moves with the barrel, and a part shows only where it can attach to the parts chosen around it.
- Swapped parts keep their animation: a new magazine rides the magazine bone and its children, a new scope its optics bones, by the same rule as a single build.
- The control is for setting up the scene, not for animation: its attributes are not keyable, it is in no set, and the exporter never sees it. Its own transform is locked; it follows the weapon.
- It works in any Maya session, without the toolkit: every part of every slot is built once when the weapon is imported, hidden, and plain Maya nodes (condition, multDoubleLinear, plusMinusAverage, wtAddMatrix) switch them. No script runs when you change a slot, so the choice survives saving, reopening and referencing the scene. The cost is a larger scene: one to two thousand extra nodes for a gun, see the table below.
- Several weapons in a scene, or two rigs, each have their own control. Remove (or one undo of the import) deletes the control with the weapon. Weapons of your library get the same control from their saved setup.
- In the Weapon browser, "Weapon bench" shows the same choices for the imported weapon, one list per slot, and follows the channel box both ways (with several imported weapons, pick which one first). "Back to the default parts" sets every slot back to its default through the control, and "Select the weapon bench control" selects the gear. An import selects the control only when nothing was selected, and never moves the camera. Part names the game does not give (file names such as `huntingriflestock`) are shown as words ("Hunting rifle stock"), and a second slot such as `Scope001` reads "Scope 2"; the control itself keeps the file names.
- `fo4WeaponInfo` on the control (JSON) records the weapon, the view, every slot with its parts (label and file) and the default. From a script: `weapon_control.get_loadout(node)`, `set_loadout(node, {"Barrel": "Long Barrel"})`, `list_weapons()`.

Import time and size with every option built, third person, measured on 2026-11-16 over all 100 built-in weapons (`tests\test_weapon_control.py`, section "sizes"; textured):

| Class | Weapons | Slots | Options (mean) | Most nodes added | Slowest import |
|---|---|---|---|---|---|
| Pistols | 8 | 0 to 5 | 0 to 41 (20) | 584 | 1.2 s (pipe pistol) |
| Rifles | 11 | 0 to 5 | 0 to 41 (23) | 631 | 1.0 s (syringer) |
| Automatics | 5 | 4 to 5 | 15 to 35 (25) | 1,362 (Handmade rifle) | 1.2 s |
| Shotguns | 2 | 4 to 5 | 12 to 34 (23) | 483 | 0.7 s |
| Energy | 10 | 2 to 4 | 6 to 31 (18) | 691 | 0.9 s |
| Heavy | 8 | 0 to 4 | 0 to 12 (7) | 193 | 0.3 s |
| Launchers | 2 | 2 to 3 | 7 to 9 (8) | 188 | 0.3 s |
| Melee | 35 | 0 to 3 | 0 to 23 (3.5) | 402 | 1.6 s (baseball bat, 23 wraps and spikes) |
| Thrown | 19 | 0 | 0 | 49 | 0.04 s |

All 100 weapons together import in 25 s, one at a time; no weapon needed its rarer options loaded on demand. A weapon without slots (grenades, most melee weapons) still gets its control, with no attributes.

### Part controls on the weapon

The rig has a control for every weapon bone (`Weapon_R`, `WeaponMagazine_R`, `WeaponBolt_R`, `WeaponTrigger_R` and the others). On their own the part controls are small shapes at the bone, hidden by default. Importing a weapon makes them easy to pick:

- **An offset control for the whole weapon.** A green sphere (three circles) at the middle of the weapon. It is a control of its own, `WeaponOffset`, described below.
- **A box around each moving part.** Each control whose bone moves meshes of this weapon gets a wire box around those meshes. Click it to select the control and animate the part.
- **They belong to the rig's own controls**, so keys land where imported clips and the exporter expect them.
- **Boxes follow a swap.** Every attachment option has its own box. Change a slot on the WeaponBench control and the box changes with the mesh.
- **Bones that move nothing on this weapon** keep the rig's small shape.
- **Switches on the WeaponBench control**, each Hidden or Shown: "Controls Weapon" (the offset control's sphere), "Controls Magazine" (the magazine and its five children), "Controls Action" (bolt and trigger), "Controls Extras" (the three extras and the left weapon), "Controls Optics", "Controls IKTargets". A part group starts Shown when the weapon has meshes on one of its bones.

### The weapon offset control

`WeaponOffset` is the green sphere. It is an offset on top of `Weapon_R`: move or turn it and the whole gun moves, with the weapon parts and any hand that follows the weapon.

- **It rides the weapon.** A clip keys `Weapon_R`; the sphere and its pivot travel with that animation and stay at the middle of the gun.
- **Its own pivot.** It turns about the centre of the sphere, in the weapon's own directions, not about the weapon bone at the hand.
- **The grip lives in the rig's zero pose group** (human rig 2.2.8, power armor rig 2.2.6-pa). After an import `Weapon_R` reads zero and `ZeroWeapon_R` holds the grip of the clip's first frame. On an older rig `Weapon_R` holds the grip as plain values. The weapon plays the same either way. Measured on the hunting rifle reload in both views: weapon bone with the bake on against off 0.0, the controller at zero on the first frame, `Weapon_R` at zero with no keys.
- **An imported clip lands on it by default.** The HKX importer's option "Put the weapon's animation on the weapon controller" is ticked: the clip's weapon motion is keyed on `WeaponOffset`, and the rig's small weapon control `Weapon_R` holds the grip of the clip's first frame, with no animation. The sphere is at zero on that frame and its channels are the weapon's own axes: rotate X pitches it, rotate Y rolls it about the barrel, rotate Z turns it left and right, translate Y moves it along the barrel. The weapon plays the same either way (checked on a rifle reload: no difference in the weapon and hand bones). The values and keys the sphere had on the imported frames are replaced; its keys on other frames stay.
- **Unticked, it is a layer on top of a clip.** The clip's keys go on `Weapon_R`. With the sphere's channels at zero the clip plays exactly as without it, and its keys add to the clip. Importing a clip while it is turned leaves it turned and puts the clip underneath.
- **Translate and rotate are keyable.** Scale is locked.
- **It exports.** The exporter reads the weapon bone, which carries the offset.
- **It goes with the weapon.** Removing the weapon removes the control and its keys and puts the rig's own connections back.
- **`Weapon_R`'s cube does not move with it.** The offset is applied after `Weapon_R`, so the cube at the hand stays where `Weapon_R` is while the gun moves. Making the cube follow would make `Weapon_R` depend on its own animation, and a constraint on `Weapon_R` (the importer uses one) then loops.

**Pivot and size, in the Weapon builder.** The row "Weapon offset control: pivot" in the Weapon section has four numbers:

| Field | What it does |
| --- | --- |
| right, forward, up | Moves the sphere and its pivot from the middle of the weapon, in the weapon's own directions (forward is towards the muzzle). |
| size | Scales the sphere. 1 is the size worked out from the weapon; 2 is twice that. |

They are saved with the library weapon and used by the next preview or import. With "Update the preview when a part changes" ticked, changing a number redraws the preview. The built-in weapons of the browser use the middle of the weapon and size 1.

A prop gets a sphere on the control of the bone it rides (an AnimObject control), at the middle of the prop. That one is a pick shape of the existing control, not a control of its own.

The import turns the rig's own switch for the part controls on (`Main.weaponPartsVis`), and removing the weapon puts it back along with everything else the import changed on the rig.

### Options

- "Set the weapon part controls to this weapon's seated pose" (on by default) sets the 13 part controls (bolt, three extras, magazine and its five children, both optics, trigger) so their bones hold the weapon's seated values, whatever `Main.weaponRest` says. Controls keep their space. A control that already carries animation (a clip imported before the weapon) is left alone, so importing a weapon after its animation never changes the animation; the log names the controls it left.
- On the human rig 2.2.8 and the power armor rig 2.2.6-pa the seated pose goes into the part controls' zero pose groups (`ZeroWeaponBolt_R` and so on) and the controls read zero. The builder preview does the same (pieces 0.0 units from their place in the files, both views). Their channels then move each part from its seat, along and about the part's own axes as it sits there. A control that carries keys is keyed on the current frame instead and its group is left alone. Reset pose keeps the weapon seated; Reset to rig defaults takes the seat away with everything else. See the rig guide, "Zero pose groups", and Rig utilities, "Zero pose".
- "Seated pose from": "Clip seat where the study has one" uses the values vanilla clips of the weapon hold (37 weapons) and falls back to the NIF. "The NIF's node layout" puts each part exactly where the mesh has it.
- "Also set Weapon_R to this weapon's grip" (off by default) sets the weapon in the hand from the clip preset. `WeaponLeft_L` and the four IK targets are never changed.
- Mod weapons made for an extended skeleton: when a part names a bone the game skeleton does not have (for example `WeaponTopCover` or `WeaponBarrel1`), the import says so in the log and lists the bones. Those parts are shown and move with the weapon, but they cannot be animated or exported yet.
- "Key the controls on the current frame": off sets a held pose with no keys; on keys the seated pose on the current frame. Animated controls are skipped either way (see above).
- "Show game textures" (on by default) gives each shape its game material. Off gives the plain grey look. The choice is remembered and shared with Props.
- "Texture size": the largest texture side loaded, 512, 1024 (default), 2048 or full size. Smaller is faster on the first import of a weapon and uses less memory.
- "Viewport view without tone mapping (brighter textures)": see "Dark weapons" below.
- The weapon control the tools move for the grip is the one the rig names in `fo4RigInfo.weaponControl` (`Weapon_R`); the rig's hidden stand-ins `Weapon1_R` to `Weapon3_R` are never used.

### Weapon pose from a clip, presets

- Choose an idle or reload of the weapon ("Choose clip..." or drop it on the field), pick the frame, press "Apply the clip's weapon pose". `Weapon_R`, `WeaponLeft_L` and the part controls are set to that frame in their default spaces.
- On a rig with zero pose groups the pose goes into the groups and the controls read zero (held pose), as for the seated pose.
- Pick a preset and press "Apply the preset". "Save the current pose" stores the weapon bones of the current frame under a name in `Documents\maya\fo4_weapon_poses`.

## Textures

### What you see

Each shape gets a lambert shader (diffuse 1) built from the shape's game material: color from the diffuse map, the normal map through a tangent space bump node, incandescence from a glow map, transparency from the diffuse alpha where the material tests or blends alpha, and the material's UV offset and scale. One shader serves every shape that uses the same material. Weapons, props and the rig's Pip-Boy all use it, as the rig's own body does since revision 7. Arnold and V-Ray are not needed.

Why a lambert: until 2026-11-15 the tool built a standardSurface with specular and roughness from the smooth spec map. Under Viewport 2.0's default light, measured over the weapon pixels of the 10mm pistol, hunting rifle, laser rifle and double-barrel shotgun, it drew at 0.34 to 0.40 of a lambert with the same textures in Maya 2025's default ACES view (0.56 to 0.60 un-tone-mapped), so gun metal read as black next to the rig's skin. A lambert is also cheaper to draw. The normal map stays because it does not darken (a lambert without it was 0.91 to 1.0 as bright). The smooth spec map is not used: a blinn with a modest specular from it was 8 to 28 percent brighter but only added a sheen. Pictures before and after: `progress\toolkit\weapon_materials\`. A cut-out (grilles, sights) holds alpha 0 and 255 only; Viewport 2.0 draws it with depth when the scene has `hardwareRenderingGlobals.alphaCutPrepass` on, which the rig scenes set.

- A material that colors a grey diffuse map through a palette (the 10mm pistol, baseball bats) is shown with the palette applied.
- Alpha tested parts (grilles, sights) show as cut-outs: the tool makes the alpha fully on or off at the material's threshold.
- Effect shells (frost, sparks, glow, fire) are nearly clear. Glass, scope lenses and heat haze use the see-through glass material.
- A shape whose diffuse texture cannot be found is grey, and the log names the missing file. The import does not fail.

### Where textures come from

The shape's shader names a material file (`.bgsm` for lit surfaces, `.bgem` for effects), and the material names the textures. When the shader names no material, the shape's texture set gives the textures directly. Files are looked up in the order the setting `texture_source_order` picks (Locations, "Weapon texture source order"):

| Setting | Order |
|---|---|
| Shipped and fetched textures first (`shipped_first`, the default) | the mod folder of a user weapon; the textures shipped with the toolkit (`maya_fo4\data\weapons\textures`, see below) and the ones you fetched (`weapon_textures` in the toolkit data folder); your mesh folders and mod folders, your extracted material and texture folders, the game's Data folder (loose files); then the archives |
| Game files first (`game_first`) | the mod folder of a user weapon; the loose game folders; the archives; then the shipped and fetched textures |
| Game files only (`game_only`) | the mod folder of a user weapon; the loose game folders; the archives. The shipped and fetched textures are never read |

The loose game folders are, in order: your mesh folders and mod folders (`mesh_folders`, `mod_folders`, "Add mesh folder"), your extracted material and texture folders (`texture_folders`), the game's Data folder. The archives are the ones in the mod and mesh folders, the ones you listed (`archives`), then the game's: `Fallout4 - Materials.ba2`, `Fallout4 - Textures1.ba2` to `Textures9.ba2`, and the DLC `Main` and `Textures` archives. A missing or partial shipped folder is normal: whatever it lacks comes from the next source. With no shipped or fetched textures and no game files found, a weapon imports grey and the log has one line naming the `game_data_folder` setting and the Locations button.

Everything is read only. Material files in the JSON form some mods ship are read as well.

### Locations

Every place the tools read game files from is a location in your toolkit settings file, `settings.json` in the toolkit data folder (`Documents\maya\fo4_toolkit\settings.json` by default, see "Your library"). The file is outside the installed toolkit, so a reinstall keeps it. "Locations" in the browser, the builder and Props opens a dialog to change them; "Detect again" looks for them again.

| Location | What it is | Found by itself from |
|---|---|---|
| `game_data_folder` | the game's Data folder (the one with `Fallout4.esm` and the `.ba2` archives) | the Bethesda or GOG registry key, every Steam library, the game folder of a Mod Organizer 2 install set up for Fallout 4 |
| `mesh_folders` | folders of extracted meshes (each holds `Meshes`) | folders at the top of a fixed drive whose name holds "Fallout 4", "Fallout4" or "FO4" and that hold `Meshes\Weapons` |
| `texture_folders` | folders of extracted materials and textures | the same folders, when they hold `Materials` or `Textures` |
| `archives` | more `.ba2` files | nothing |
| `mod_folders` | mod folders searched for prop meshes | Immersive Animation Framework (and its chem add-on) in the mods folder of a Mod Organizer 2 install |

Detection runs once per location and writes what it found into the file, so you can see and change it. A location you clear stays empty. An environment variable wins over the file: `FO4_GAME_DATA`, `FO4_MESH_SOURCES` (folders and `.ba2` files, separated by `;`), `FO4_TEXTURE_SOURCES`, `FO4_ARCHIVES`, `FO4_MOD_FOLDERS`. When neither the game folder nor a mesh folder exists, the browser says so under the Import buttons, with the file the setting goes into. Folders added with "Add mesh folder" in an older version (the option variable `fo4WeaponMeshSources`) are still searched. From a script: `python -m maya_fo4.user_paths` prints every location and where it came from.

### Shipped textures

The release comes in two forms (see `Release_Dependencies.md`). Full ships the folder below and works without a game install. Lite ships no weapon textures: the browser, the builder and Props read your game files, and "Fetch all catalogue weapons" makes the offline copy once. The installer's `--lite` installs a Full release as Lite.

The materials and textures of the 100 built-in weapons, every part included, ship with the toolkit in `maya_fo4\data\weapons\textures`: 410 material files, 1,095 textures as DDS no larger than 1024 pixels, and 402 conversions (normal maps, cut-outs, palette colors) as PNG, 1,328 MB in all (made on 2026-11-15). The browser uses them in place, so a built-in weapon shows its textures without a game install and nothing is converted or cached. A texture the shipped copy does not have (a mod's, or a size above 1024 when you pick 2048) comes from your game files as before. A game texture you replaced with a loose file in the Data folder wins over the shipped one.

To make or refresh the shipped copy, with the game's locations set:

```python
from maya_fo4 import materials
materials.ship_catalogue_textures()            # all weapons, every part, size cap 1024
materials.ship_catalogue_textures(clean=True)  # empty the folder first
```

`ship_catalogue_textures(out=None, max_size=1024, weapons=None, all_parts=True, clean=False)` writes `materials\`, `textures\` and `converted\` with the game's own paths and an `index.json` whose keys hold game paths only, so the folder works wherever the toolkit is installed. The index also holds the mean color of every diffuse and glow texture (key `average`, 365 entries); `materials.extend_shipped_averages()` adds them to an existing folder without copying or converting anything. The package ships this folder. The installer copies it by default (`--textures copy`), or leaves it in the release folder and points the toolkit at it (`--textures in-place`, setting `weapon_textures_folder`).

### The texture cache

Maya reads BC1, BC2, BC3, BC5, BC7 and uncompressed DDS files itself, so most textures are used as DDS: a loose file in place, an archive texture as a DDS rebuilt in the cache. Three kinds are converted to PNG: normal maps (Fallout 4 stores two channels; the third is rebuilt and the green channel turned for Maya's tangent space), diffuse maps of alpha tested or palette materials, and any format Maya does not read. The cache is `texcache` in the toolkit data folder (see "Your library"), so it lives under your user profile, outside the installed toolkit (`FO4_TEXTURE_CACHE` moves it). It never writes beside a source file. Its file names hold a key made from the source path, size, date, role and size cap, so a changed texture is converted again. "Clear texture cache" in the browser, and in the Locations dialog beside the cache size readout, empties it; fetched textures stay. Built-in weapons need no cache while the shipped or fetched textures are there.

Times measured over the 100 built-in weapons before the textures shipped: the first import of a weapon with an empty cache took 0.29 s on average (1.25 s at most), a later import 0.06 s. The cache for all 100 held 503 files, 454 MB at the default size of 1024.

Maya's default viewport shows no textures until you press 6; "Show textures in the viewports" in the browser turns texture display on in every viewport. Without it each part shows the mean color of its texture: the diffuse and glow file nodes carry it as `defaultColor` (taken from the shipped index, or from a 64 pixel mip of the texture). Before, they kept Maya's 0.5 grey and the hunting rifle drew near white, a mean of 216 against 72, 49, 33 textured; it now draws at 90, 49, 36. Weapons imported before this change keep the grey until they are imported again.

### Missing textures in a saved scene

A scene stores the full path of every texture file. Those paths break when the texture cache is cleared, the mod manager moves to another drive, the library weapon is imported again under a new id, or the scene opens on another computer. On opening such a scene the toolkit warns in the Script Editor. "Fix texture paths" in the Weapons tool then finds every texture again, or makes it again in the cache, with the cut-out, palette and size cap of the first import.

It searches the mod folders the scene names:

* the folders saved on the weapon group (`fo4ModFolders`, written when the weapon is built and after a fix)
* the mod folders of the weapon's library entry. When its id is gone (a weapon imported again becomes `user:scar_h_2`), the one library weapon with the same name, or the same id apart from the number, is used, and the log says which.
* the folder each loose texture was read from (its path without the game path at its end)

A folder that does not exist is looked for as on import: a remembered move, the same path on another drive, the same folder name in a Mod Organizer 2 mods folder. The log names each folder it found and each one it could not. When textures are still missing, the button asks for the mod folder once and runs again with it.

A fix remembers what it found: the move goes into `moved_folders` in `settings.json` (old path to new path), the library weapon's mod folders, source folder and plugins point at the new place, and each weapon group records the folders in `fo4ModFolders`. Save the scene to keep them. The whole fix is one undo step.

Measured on a SCAR-H scene from another drive layout (231 texture nodes, all missing, empty cache, library entry renamed): before this, the button fixed 3 (the vanilla textures) and listed 206 as not found. Now it fixes all 231 with no folder given.

```python
from maya_fo4 import materials as mt
rep = mt.fix_texture_paths(log=print)                        # what the button does, without the folder question
rep = mt.fix_texture_paths(extra_folders=[r"<mods>\SCAR-H Redux"], log=print)
rep["moved"], rep["missing_folders"], rep["not_found"]       # what was found, what is still missing
mt.find_scene_mod_folders(log=print)                         # only the folder search, changes nothing
```

### Dark weapons

Gun metal textures are dark, and Maya's default color management view (ACES 1.0 SDR-video) darkens dark values further, so blued steel and black polymer read as near black. "Viewport view without tone mapping (brighter textures)" in the browser switches the view to Un-tone-mapped (sRGB); unticking it puts back the view you had. It is a Maya preference (Windows > Settings/Preferences > Color Management), so it affects everything you see, not only the weapons. Diffuse maps are read as sRGB, normal maps as Raw. With the lambert material a weapon in the default ACES view is 2.5 to 3 times as bright as with the earlier standardSurface, so the switch is rarely needed.

The pictures in the browser and of user weapons are made the same way for every weapon: the un-tone-mapped view, a neutral light rig (a key light near the camera, a fill from the right, a rim from behind and a flat ambient), the weapon alone on the grey background, framed from its own bounding box. The 100 built-in pictures were made with the earlier standardSurface and were not made again: under that light rig the lambert gives 1.2 to 1.3 times the mean brightness and a flatter look on metal, not a clear gain at grid size. A user weapon's picture made now uses the lambert, so it reads about a quarter brighter than the built-in ones.

### The rig's Pip-Boy

"Texture rig meshes" (Props tool, "On this rig") gives the rig's two Pip-Boy meshes (`pipboy_thirdPerson` from `Pipboy\CharacterAssets\PipboyLowPlayer.nif`, `pipboy_firstPerson` from `Pipboy.nif`) their game materials, face by face, in this scene only; "Back to grey" puts the rig's own grey material back. The meshes belong to the rig; nothing in the rig file changes. Body, hands and head are not textured by the tool. From a script, `materials.apply_nif_materials(mesh, nif_path, shapes=None)` does this for any mesh built from a NIF's shapes in file order, and `materials.restore_mesh_materials(mesh)` undoes it.

## Weapon builder

![The Weapon builder panel.|480](images/tool_weapon_builder.png)

### Step by step

1. Open the Weapon builder (under "Rig", or the "Weapon builder" button of the browser).
2. Choose the mod's weapon folder ("Choose NIF folder...", or drop it on the field), for example `...\mods\The M14 Standalone Rifle\Meshes\Weapons`. Subfolders are searched too. The mod folder (the one holding `Meshes`) fills in by itself, and so do the plugins found in it. Remove a plugin to see the guess without it, or add one with "Add a plugin...". For a mod that replaces a game weapon and has no plugin, add `Fallout4.esm` from the game's Data folder.
3. Press "Analyse the folder". The summary line counts the files by role and the weapons found. A folder with several weapons gives one proposal each; "Previous weapon", "Next weapon" and the "Weapon" box move between them.
4. Check "Files by role". Each file has a role, a confidence and the reason, for example "offers 5 sockets, plugs into none, has weapon bone nodes (WeaponBolt, WeaponMagazine)". To correct one, select it and use "Set role" with the role box, "Use as receiver", or "Exclude or include".
5. Check "Weapon": the name, the category, the first person receiver, and one drop-down per socket. A star marks the sockets of the default setup. "Put ... on ... Assign" puts any file on any socket by hand.
6. Read the notes under the drop-downs. They name problems the builder can see: a part that fits no socket, several receivers, no first person model, a weapon bone name used by more than one node (only the first in depth-first order is driven), skinned parts, missing materials or textures.
7. Press Preview. "Preview on" picks the rig chosen at the top or a bare weapon root at the origin. With "Update the preview when a part changes" ticked, changing a drop-down redraws it. "Remove preview" takes it away.
8. Choose the seated pose: the NIF node layout (right about nine times in ten for game weapons), or one of the mod's clips: browse to an idle or reload `.hkx` and pick the frame. "Also store Weapon_R's grip from the clip" keeps the weapon's position in the hand too, for the browser's grip option.
9. Press "Add to library" and confirm. The builder renders a picture and the weapon appears in the browser under "User weapons".

With a plugin in the list:

- **Only the plugin's weapons are proposed.** Other NIFs of the folder that look like receivers (backups, test files) are not listed as weapons of their own. The log says how many were left out.
- **A weapon with several receiver meshes gets a "Receiver" slot.** When the plugin has more than one receiver mod with its own mesh, the weapon is built on the game's own model for it (an empty "dummy receiver") and the receiver is the first drop-down, with the mods' game names. It swaps like any other part, here and on the WeaponBench control.
- **"Leave out receiver files the plugin does not name"** (ticked by default) keeps those other receiver-like files out of the weapon. Unticked, they become extra choices of the Receiver slot. Analyse again after changing it.
- **The mod folder is corrected for you.** If the "Mod folder" box holds a folder inside `Meshes`, the builder uses the folder that holds `Meshes` and shows it in the box.

A bar under the buttons shows what a scan, a preview or an import is doing. A weapon with very many options takes a while: the SCAR-H Redux (28 slots, 186 options) imports in about 20 seconds.

For a folder with many weapons, "Accept all with confidence at least" adds every proposal at or above the number in the box without asking one by one. Proposals from a plugin have confidence 0.95 or more; guesses from the NIFs have the receiver's confidence (0.9 for a receiver with sockets and weapon bones, 0.45 for a mesh without connect points).

### What the builder reads

From the NIFs alone:

| Role | How it is recognised |
|---|---|
| Receiver | offers sockets (`P-...`) and plugs into none, best with weapon bone nodes; or plugs only into a `Receiver` socket (the game's dummy receiver); or offers sockets while its plug matches no socket in the folder (melee hilts). In a folder with no gun receiver, every mesh without connect points becomes a weapon of its own (grenades, mines, plain melee). |
| Part | plugs into a socket (`C-...`) |
| First person | named like another file with `_1` or `_1st` at the end |
| Ammo | the name says ammo, casing, shell, bullet, round, cartridge or projectile, and it has no connect points |
| World | the name says world, static, ground, lod, display, explosion or effect |
| Dummy | has no shapes |

A part fits a socket when its plug name without the first two characters equals the socket name without the first two characters, as in the engine. Sockets that parts bring are followed. The default setup takes one part on each socket a complete weapon needs (Barrel, Grip, Mag, Stock, Handguard, Receiver and similar) and iron sights on Scope when there are some, ranking names with standard, default, base, iron, 01, short, small and medium first, then the shortest name.

With plugins, the builder reads the weapon (WEAP) and mod (OMOD) records and the keywords, resolves form IDs through the plugin's masters (found in the game's Data folder and in the folders beside the mod), and replaces the guess: the receiver is the model of the weapon's receiver mod, the parts per socket are the models of the mods whose target keywords meet the weapon's, the names are the mods' names, and the default setup is the template the game spawns. A receiver that the plugin names but that is only in the mod's archives is read from there. Plugins are never written.

### Measured accuracy

Run without plugins over the game's own weapon folders, the builder found the receiver of 99 of the 100 built-in weapons, guessed 86 categories right, and chose the game's default part on 61 of 152 sockets (47 weapons fully right; 9 of the game's parts are in other folders, so no guess from the folder can find them). On 13 test mods, 12 had weapon records for the files of their folder, and every one of those weapons assembled with all its default parts; the thirteenth is an add-on pack whose receiver lives in another mod. The research report `docs\research\18_weapon_textures_and_builder_report.md` has the tables.

## Your library

Your weapons are kept outside the installed toolkit, so an update does not touch them, in the toolkit data folder:

- `Documents\maya\fo4_toolkit\` by default, inside Maya's user folder (`weapon_library\` holds one `.json` file per weapon and its picture in `thumbnails\`, `texcache\` holds converted textures, `settings.json` holds the locations),
- or the folder you pick with "Change the data folder..." in the builder (the old folder's weapons stay where they are; move them by hand if you want them in the new place),
- or the folder in the environment variable `FO4_TOOLKIT_DATA`, which wins over both.

The "Your library" list in the builder shows your weapons:

| Button | What it does |
|---|---|
| Edit in the builder | Reopens the weapon in the builder: the folder is scanned again and your decisions are applied where the files still exist. The summary line lists files that are new or gone. Change what you want and press "Save changes". |
| Duplicate | Copies the weapon under a new name, for a second setup of the same mod. |
| Remove from the library | Deletes the weapon and its picture from the library (asks first). |
| Rescan its folder | Reads the weapon's folder again and updates the weapon where its files changed, keeping your decisions. |
| Export as .f4weapon... | Saves the weapon as one `.f4weapon` file. |
| Import a .f4weapon... | Adds a weapon from a `.f4weapon` file. |

### Sharing a weapon

Export writes a `.f4weapon` file (a zip with the weapon's settings and picture). It does not contain meshes or textures: the other person needs the same mod. The file keeps the sharer's absolute mod folder paths. When it is imported, each mod folder that does not exist at that path is looked for in this order:

1. a move this computer already learned (see "Missing textures in a saved scene" below)
2. the same path on every other fixed drive, so `F:\MO2\mods\...` is found as `D:\MO2\mods\...`
3. a folder of the same name in the mods folder of every Mod Organizer 2 install set up for Fallout 4

The log names each folder found this way. Only the folders still missing open a folder picker. The weapon's plugin follows its mod folder. Whatever is found or picked is remembered, so scenes made with the sharer's paths find the folder too. From a script, `weapon_library.import_file(path, folder_map={old: new})` overrides the search, `mods_root=...` looks under one mods folder by name, and the returned entry lists `found_folders` and `missing_folders`. When a folder is still missing, the log names it, and "Edit" points the weapon at the right place.

## Props

![The Props panel.|480](images/tool_props.png)

Shows an animation object on the AnimObject bones: `AnimObjectA`, `AnimObjectB`, `AnimObjectL1` to `L3`, `AnimObjectR1` to `R3`. The prop rides its bones, so what you key on the AnimObject controls shows on the mesh.

### Your own props

1. Under "Prop sources", press "Add a mod folder..." and pick your mod's folder (the one holding `meshes`, `materials`, `textures` and the plugin). Its plugins are added too; "Add a plugin..." adds one by hand. The list is remembered.
2. Choose one of your clips under "Props of a clip" ("Choose clip...", or drop it on the field). Each `AnimObjLoad.<name>` and `AnimObjDraw.<name>` annotation shows the model your plugin's animation object record names, and the plugin it came from.
3. Press "Attach the clip's props". Each prop goes on its bones, textured from your mod, and shows and hides on the timeline as the clip says.

How a name finds its model: the animation object (ANIO) records of your plugins and their masters are read when you use them, your mod's records first; then the shipped table of `Fallout4.esm`, the DLC masters and Immersive Animation Framework (219 records; 95 of the 97 names vanilla clips use resolve). The meshes of Immersive Animation Framework props come from its mod folder, which detection finds in a Mod Organizer 2 install (the `mod_folders` location). A name that still finds nothing lists the closest NIF files of your prop source folders and `mod_folders` by name; pick one and press "Attach the picked file for this name". When the game folder, the mesh folders and the mod folders are all missing, the Props tool says so under "On this rig".

### Bones and skinning

- Which bone the prop root rides: the NIF's parent node name (its `Prn` string) when the rig has that bone, else the bone you pick, else the bone that carries most of the prop's skin weight (your props name no parent node, so their root goes on `AnimObjectL1`), else `AnimObjectR1`. The log says which rule chose it.
- A skinned prop (a bottle with its cap on `AnimObjectL2`, a canteen top, the stimpak plunger) is bound with a skinCluster to the rig's game bones it names, with the file's weights, so a vertex weighted between two bones (the canteen's hinge) moves as in the game. It stays display only, outside the export set.

### Show and hide

With "Keep props always visible" off (the default), each prop is hidden before the clip loads it, shown from its `AnimObjLoad` or `AnimObjDraw` bookmark, and hidden again at `AnimObjUnequip` (with its name, or without a name for every prop). The rig's weapon mesh hides between `CullWeapons` and `UncullWeapons`, as your drinking clips do. The keys are stepped visibility keys on the prop groups. After you move or edit bookmarks, press "Refresh from annotations". "Keep props always visible" removes the keys. `CullBone` and `UncullBone` are not followed.

`CullBone.<bone>` and `UncullBone.<bone>` work the same way for one bone: the weapon parts and props that ride that bone, or a bone below it, hide at `CullBone` and come back at `UncullBone` for the same bone. `CullBone.WeaponMagazine` hides the magazine and its children; the rest of the gun stays. The body mesh is not cut: it is skinned, and hiding part of it by bone is not supported. These keys are made when you import a clip onto a rig that already shows a weapon or props, when you import a weapon, and with "Refresh from annotations".

- "Pick a prop": search the animation objects (the game's, Immersive Animation Framework's and your plugins'), pick the bone (or keep "From the file"), press Attach or double click. "Attach a NIF file" takes any prop `.nif` on disk.
- "Show game textures" works as in the browser and shares its setting.
- "On this rig": the props shown. "Remove selected", "Remove all". "Add mesh folder" as in the browser.

## Troubleshooting

| What you see | Why, and what to do |
|---|---|
| "Fallout 4 Data folder is not set" under the Import buttons | Neither the game folder nor a mesh folder was found. Press Locations and pick the Data folder of your game install. |
| A shape is grey with textures on | Its material or texture file was not found. The log names it. Add the folder that has it with "Add mesh folder" (for a user weapon, check its mod folder with Edit). Some mods need another mod's textures. |
| A weapon shows grey although textures are on | The viewport does not display textures. Press 6, or "Show textures in the viewports". |
| A weapon is very dark | The default viewport light is a head light; turn on scene lights or use Lighting > Use all lights. |
| A user weapon shows no parts | Its mod folder moved. Use Edit or Rescan; after an import from another computer, point the weapon at your copy of the mod. |
| The builder finds many "weapons" in a mod | The folder has no gun receiver (an add-on pack whose receiver is in another mod, or a folder of statics). Exclude what is not a weapon, or add the receiver's mod folder. |
| The builder finds no plugin weapon | The plugin's weapons use receivers that are not in this folder, or the plugin only changes game weapons (then add `Fallout4.esm`). The summary line counts the plugin's weapon records and how many use files of the folder. |
| A first person part is missing | Its `_1` file has no connect point, so the engine does not show it either (the leather and duct tape grips of the baseball bat and rolling pin). |
| A clip's prop says "no record found" | Add the mod's folder (and plugin) under "Prop sources", or pick one of the closest files listed and press "Attach the picked file for this name". |
| A prop never appears on the timeline | It shows from its `AnimObjLoad` or `AnimObjDraw` bookmark. Without bookmarks (a clip imported with annotations off), tick "Keep props always visible". |
| A saved scene opens with grey or untextured weapons, and the Script Editor says textures point at missing files | The cache was cleared, the mod folder moved, or the scene came from another computer. Press "Fix texture paths" in the Weapons tool, then save. See "Missing textures in a saved scene". |
| First import of a big mod is slow | Textures are converted once. Lower "Texture size" for speed; later imports use the cache. |

## From a script

```python
from maya_fo4 import weapon_assembly as wa
wa.import_weapon("hunting_rifle", namespace="hero", view="3rd",
                 parts={"Barrel": r"meshes\weapons\huntingrifle\huntingriflebarrelmedium.nif"},
                 pose_source="clip", key=False, grip=False, textured=True)
wa.import_weapon("user:m14", namespace="hero", replace=True)       # a user weapon
wa.remove_weapon("hero")

from maya_fo4 import weapon_builder as wb, weapon_library as wl
res = wb.analyse(r"<mods>\The M14 Standalone Rifle\Meshes\Weapons", plugins=[r"<mods>\The M14 Standalone Rifle\M14.esp"])
p = res["proposals"][0]
wb.assign(p, "Grip", r"meshes\weapons\m14\m14sniperstock.nif")
entry = wl.save(wb.build_entry(p, entry_id=wl.unique_id(p["name"])))
wl.export_entry(entry["id"], r"<share folder>\m14.f4weapon")

from maya_fo4 import prop_attach as pa
pa.set_prop_sources(mod_roots=[r"<mods>\Animated Consumables"])        # adds its plugin too
pa.attach_from_clip(r"<mods>\Animated Consumables\meshes\Animations\UseCanteen.hkx", namespace="")
pa.refresh_visibility(namespace="")                  # after editing bookmarks
pa.attach_from_clip(r"<animations>\common\usestimpackonself.hkx", namespace="")

from maya_fo4 import user_paths
user_paths.set_location("game_data_folder", r"<game>\Data")   # what the Locations dialog does
print(user_paths.locations(), user_paths.settings_path())
pa.attach_prop("AnimObjectPsycho", namespace="", bone="AnimObjectR1")
pa.remove_props(namespace="")
```
