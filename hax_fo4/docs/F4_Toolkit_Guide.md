# F4 Toolkit guide

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

For the animator. The F4 Toolkit is one dockable window in Maya 2025 that holds the Fallout 4 animation tools for the FO4 AdvancedSkeleton rig. The Hax Game Exporter stays its own window. The toolkit opens it and holds everything else.

Status on 2026-11-15, after the fixes for audit A9: the scripted tests pass in mayapy on rig version 1.3.0 (the GUI runs are listed in the A9 report's status section). Screenshots of every panel are in `progress\toolkit\`. Nothing has been loaded in the running game. The weapon and prop tools have their own guide, [F4_Toolkit_Weapons.md](F4_Toolkit_Weapons.md), with the [Weapon builder](F4_Toolkit_Weapons.md#weapon-builder) for your own weapons and the [textures](F4_Toolkit_Weapons.md#textures) section.

## Install

Two ways. Both install the toolkit, the `maya_fo4` package (with its data, the weapon catalogue in `data\weapons` included), the `fo4hkx` library, the power armor package `maya_fo4_pa` when it is in the project, the Fallout 4 process of the exporter and the exporter's per-clip hook. Both back up every file they replace. Neither loads a plugin: the toolkit ships no plugin, so Maya shows no plugin security prompt.

If you downloaded the toolkit's folder, `install.bat` in it does all of this with Maya's own Python; you do not need the command below. By hand, from any Python 3, with Maya open or closed:

```
python "<release folder>\hax_fo4\install_fo4_tools.py" install --scripts "C:\Users\<you>\Documents\maya\2025\scripts"
```

Updating does not need Maya closed. A Maya with the toolkit loaded writes a session file (`hax_exporter_data\fo4_sessions\<process id>.json`), and the installer then updates live:
- It waits while that Maya runs an import or an export (up to `--wait` seconds, default 300), then refuses with a sentence if one is still running. Code is never swapped under a running operation.
- It leaves the shelf file alone. Maya writes its shelves from memory when it quits, so an edit made while it runs would be lost or doubled. If the button is missing, the toolkit adds it to the shelf that is open.
- It replaces a package folder file by file if another program holds one of its files. That file's new copy waits beside it (`<file>.fo4new`) and goes into place the next time Maya starts the toolkit.
- It leaves a marker, and the toolkit shows a note: "The toolkit was updated to version ... Reload to use it."

**After an update, the shelf button or Reload loads the new version.**

- **The shelf button** reloads only when something changed: an install, an edited toolkit file or a changed rig tool. Otherwise it just brings the window forward. While an import or export runs, it shows the note instead.
- **Reload loads everything again.** That is every module of `f4_toolkit`, `maya_fo4`, `maya_fo4_pa` and `fo4hkx`, the rig's tools loaded from the rig folder (`fo4_rig_tools` and its siblings), and the launcher. It also closes and reopens the window and the guide where they were, starts the scene jobs once, and installs AdvancedSkeleton's Mirror fix from the new code.
- **Rig tools changed on disk.** The note also offers Reload when the rig's tools change on disk without an install.
- **One case needs a restart.** An install that patched the exporter's files again while Maya has the exporter loaded. Maya keeps the exporter module it loaded, so the note says to restart Maya before you export, but only then.

*In measurements, Maya held no installed file, even with the toolkit, the guide, the weapon browser's thumbnails, an imported clip and the exporter window open.*

Settings has "Update the toolkit from the project folder". It runs the installer of the folder the toolkit was installed from, with the same scripts folder, rig folder and textures setting, shows its output, and reloads. It does not touch the open scene. It is offered only while that folder still exists.

Uninstall refuses while a Maya has the toolkit loaded: close Maya first.

`<release folder>` is the folder you unpacked, the one that holds `hax_fo4` and the rig files. This also adds an F4Toolkit button to `prefs\shelves\shelf_Custom.mel`. Use `--shelf <file>` for another shelf file or `--no-shelf` for none.

**Rig folder.** Rig 1.3.0 scenes find the rig through the variable `FO4RIG_ROOT`. The installer adds one line for it to `Maya.env` beside the scripts folder (`Documents\maya\2025\Maya.env`), under a marker line, and keeps every other byte of that file. The rig folder is the release folder when the rig files are there; `--rig <folder>` names another, `--no-rig` skips it. A `FO4RIG_ROOT` line you wrote yourself is left as it is. The folder also goes into `scripts\hax_exporter_data\fo4_install_settings.json`, which the toolkit reads (setting `rig_folder`, see Locations). The toolkit sets the variable for the session at every start, in case Maya.env was not read.

**Weapon textures and the two forms.** A Full release ships the game textures of the catalogue weapons (`maya_fo4\data\weapons\textures`, 1.3 GB). A Lite release does not, and its weapon tools read your game files.

| Option | What it does |
|---|---|
| `--textures copy` *(default)* | Installs the shipped textures. A reinstall keeps the installed copy when it holds the same files. |
| `--textures in-place` | Leaves them in the release folder and points the toolkit at them (setting `weapon_textures_folder`), for a release folder that stays on disk |
| `--lite` (or `--textures skip`) | Installs the Lite form, also from a Full release |

The installer prints the form and the installed size. The manifest records the form, so uninstall and an upgrade between forms stay exact. Measured:

| Form | Files | Size |
|---|---|---|
| Full | 2,231 | 1,335 MB |
| Lite | 323 | 7.2 MB |

**Both forms ship the rig's own files.** These belong to the rig:

- The rig's own body, head, outfit, Pip-Boy and power armor textures (`textures\` beside the rig files, 60 files, 57.9 MB on rig 1.4.0).
- The Selector page (`as_selector\`).
- The run time rig tools: `fo4_rig_tools`, `fo4_panel` for the Control Panel layout's buttons, `fo4_selector`, `fo4rig_root`, `fo4rig_textures`, `fo4rig_common`.

With Maya open, also the first time: drag `hax_fo4\f4_toolkit\INSTALL_F4_TOOLKIT.mel` into the viewport. It asks once, installs, and puts the button on the shelf that is open. On a first install, restart Maya before you export, so the exporter loads its patched files.

To open the toolkit without the button:

```python
import f4_toolkit_launcher
f4_toolkit_launcher.launch()
```

To remove everything: the same command with `uninstall`. Removed files go to `scripts\hax_exporter_data\fo4_backups`. Add `--purge-backups` to delete the backups as well. In the installer test that leaves the scripts folder and the shelf file byte for byte as they were.

Install and uninstall change everything or nothing. They first check that both exporter files can be patched (or reverted) and read, that no file to be written or moved is read-only, and that a shelf file you named exists. If a check fails they stop with a message and change nothing (exit code 2); an exporter file another program holds open is such a refusal. Then they stage the new files, move the old ones aside and put the new ones in place; an error on the way undoes every step (exit code 1). Exit code 0 means done. A clean-up step that fails after a finished install (a staging folder held by another program) is a warning, and the next run finishes it.

**A journal on disk.** The installer writes every step to a journal (`hax_exporter_data\fo4_install_journal.jsonl`) before it happens.

- **After a killed run.** If the run is killed or the machine stops, the next install or uninstall reads the journal first and says what it did. A run that had not finished is undone ("rolled back"). A run that had finished gets its clean-up ("rolled forward"). Staging folders and write probes left by such a run go then too.
- **A bad journal is refused.** The installer checks every journal line first. It refuses a journal of the wrong shape or of another version, or one that names a path outside the install targets (the scripts folder, the Maya.env file, the shelf folder), with nothing changed (exit 2).
- **If you did not edit it**, run the same command again with `--discard-journal`. That deletes the journal without acting on it. Then check the scripts folder or reinstall.
- **One run at a time.** A second install or uninstall on the same scripts folder while one is working refuses with exit 2 and changes nothing. The lock `hax_exporter_data\fo4_install.lock` is an operating system lock, so a run that was killed never blocks the next one.

*Kill tests: see the A9 and A10 reports, status sections.*

The installer keeps a manifest of what it owns (`hax_exporter_data\fo4\install_manifest.json`) and a list of the backups it made (`fo4_backups\fo4_ownership.json`). Files it finds in its way that it did not write, for example an older partial install, are moved aside and put back by uninstall; `--purge-backups` never deletes them, also not on a second uninstall after the first one put them back. Your toolkit data folder (`Documents\maya\fo4_toolkit`: the weapon library and the texture cache) is never touched by install, reinstall, uninstall or purge.

The exporter patch also carries one fix to the exporter itself, which you approved: the exporter's settings node is created without changing the selection, so an export in a scene that had no settings node yet writes the selected joints instead of an FBX with 0 joints. Scenes that already have the node export exactly as before.

| What | Where |
|---|---|
| Toolkit | `scripts\F4_Toolkit\f4_toolkit\` (this guide and the weapon guide beside it) |
| Launcher | `scripts\f4_toolkit_launcher.py` |
| `maya_fo4`, `fo4hkx`, `maya_fo4_pa` | `scripts\hax_exporter_data\fo4\` |
| Fallout 4 process | `scripts\hax_exporter_data\Process\ExportProcess_Fallout4.py` |
| Your weapon pose presets | `Documents\maya\fo4_weapon_poses\` |

## The window

The window docks like any Maya panel and Maya keeps its place between sessions. The first page lists the tools by category. Click a tool to open its panel, and "Back to the tools" to go back. The toolkit reopens on the tool you used last.

### Working on: the rig the tools act on

The line under the title says which rig every tool acts on.

- One rig in the scene: its name, for example "Human rig 2.1.0" or "Power armor rig 2.1.0-pa", with a green dot. There is nothing to choose. Hover the name for the details (namespace, the rig file it comes from, version, skeleton, control axes).
- Several rigs: a choice. "Automatic" (first) follows your selection: select any control of a rig and the tools work on that rig; the closed box shows which, for example "Automatic: Human rig 2.1.0, namespace Raider2". With nothing of a rig selected, the rig you selected last stays the target and the box says "(selected last)". With nothing selected yet it says "select a control of the rig to work on", and every tool refuses with that sentence instead of picking a rig itself. Pick a rig in the list to fix the target whatever the selection.
- Rig names: kind and version from the rig, then the namespace when there is one ("Human rig 2.1.0, namespace Raider1"). A rig without a namespace beside another of the same kind is told apart by its file ("Human rig 2.1.0, from FO4_AdvancedSkeleton_Rig.ma").
- No rig: it says so, with "Open the human rig" and "Open the power armor rig" (a new animation scene from the final rig scene in the rig folder, asking first when the open scene has unsaved changes) and "Game skeleton only (no rig)" (`FO4_BaseScene.ma`, for imports onto the game joints).
- A rig reference that did not load: "The rig is not loaded", with "Repair rig reference". Animation made on an older rig: the note and "Convert scene to this rig...", which runs Rig utilities' conversion.

The line follows the scene by itself: a selection change, a scene opened, a rig referenced, loaded, unloaded or removed (the choice appears as soon as a second rig is referenced). Every panel uses this choice; the power armor retarget names its human source "From" and its armor target "To" with the same rig names.

### Settings: text size

"Settings" at the bottom opens the toolkit's own settings. "Locations..." there opens the dialog with the folders the tools read from.

**"Text size"** scales all text in the toolkit, its panels, dialogs it opens (Locations) and tooltips.

| | Value |
|---|---|
| Range | 80 % to 250 %, in steps of 5 % |
| Default | **150 %** |
| The toolkit's first size | 100 % |

- **Saved when you let go.** The text changes as you drag. The toolkit saves it when you let go, in your toolkit settings file (`settings.json`, key `ui_text_scale`, in the toolkit data folder), so a reinstall keeps it.
- **"Reset to default"** goes back to 150 %.
- **Sizes follow the text.** Widths and heights that must follow the text grow with it: list heights, the weapon pictures, margins, the window's first size.
- **On top of Maya's scaling.** The size is on top of Maya's own interface scaling and Windows display scaling, which reach the toolkit through Maya's font and Qt. Maya's own windows and other tools keep their fonts.

### Panels

- **Fixed top and bottom.** What you do first in a panel stays at the top (the file to import, the folder to analyse). Its main button stays at the bottom (Import, Retarget, Switch space). Only the options between them scroll, and a panel always opens scrolled to its top.
- **Hidden until they apply.** Options that do not apply are hidden until they do. The importer shows the additive options only for an additive clip, and "Resample to" only in resample mode. A button that cannot act yet is off, and its tooltip says why.
- **Path fields** take a file or folder dragged from Explorer, and a pasted path with or without quotes.
- **"Choose..." dialogs** start in the folder that field used last (kept in `settings.json`). For HKX files they otherwise start in your animation folder (Locations).

At the bottom: "About" lists the tools, "Guide" opens the guide window (every guide of the tools, with search; the "?" beside a page or the Working on line opens its section), "Settings" the text size, "Reload" loads the toolkit's code again (use it after you add or edit a tool). The toolkit's scene-open checks (the conversion note, the rig reference repair) are `scriptJob`s kept in one registry that survives a Reload: each Reload kills the old job before it registers the new one, so there is always one of each, and closing the toolkit kills them all.

## Start a scene

![The Scene setup panel.|420](images/tool_scene_setup.png)

**Scene setup, "New animation scene".**

1. Pick `FO4_Rig_Final.ma` from the rig folder.
2. Press "Create the scene".

What you get:

- **The final scene, opened.** The rig comes in without a namespace and the environment in `ENV`. The scene has 30 fps, the playback range and the camera the rig lane set, and the textured rig's viewport setting (alpha cut prepass).
- **Not saved yet.** The scene is renamed to "Scene name" (default `FO4_Animation.ma`) in the rig folder.
- **Save it in any folder (rig 1.3.0).** Rig 1.3.0 references the rig and the environment as `$FO4RIG_ROOT/<file>`. You can save the scene in any folder while `FO4RIG_ROOT` names the rig folder (the installer sets it). *Tested: a scene saved into an unrelated folder opened in a fresh Maya session with its rig and keys.*
- **Older rigs** use bare file names, which resolve only beside the rig files.
- **A namespace** typed in the box moves the rig into that namespace, through `$FO4RIG_ROOT` when that resolves.

"Repair rig reference" (Rig utilities) loads a rig reference that did not resolve, from the rig folder, and keeps your animation and the portable path. When you open a scene whose rig did not load, the toolkit shows a note with that button (never in batch mode, never a blocking dialog).

For a paired clip, "Add a second rig" references the rig again under a name prefix, a namespace (default `B`). Choose it under Working on, or select one of its controls, to work on it. The second rig is referenced as `$FO4RIG_ROOT/<file>` when that resolves, else by its full path, because Maya resolves a bare file name only against a saved scene's folder.

"Reload the rig file" loads the file of the rig under Working on again after a rig rebuild. Your animation stays.

### Master and sub control (rig 1.4.0)

Move `Master_M` to place a character with its root; `Main` offsets the body over a fixed root. `Master_M` (the outer ring) moves everything, the game Root included; `Main` is now the sub control and no longer moves Root. The final scene opens with arms and legs in IK and the spine in FK.

- The HKX importer, the mocap retarget and the power armor retarget put their result where `Master_M` placed the character: the import builds its temporary skeleton at that placement, the mocap retarget runs with `Master_M` at rest (AdvancedSkeleton's Go to Build Pose would otherwise zero it) and puts it back, so the baked controls, the root motion and the kept source skeleton move with it. Tested with `Master_M` moved (50, 0, 30) and turned 45 degrees: every sampled bone equals the import at rest times that placement (8e-14 units), `RootMotion_M` gets the same keys, `Master_M` and its keys stay, and the export equals the export at rest.
- **The export rule** *(audit A11, defect 1)*. `Master_M` is placement: where the character stands, not animation.
  - The exporter reads `Master_M` at the clip's first frame and takes that placement out of the Root track before anything else runs. That holds for every clip kind: normal, additive (hint 1 and 2), paired, first and third person, and clips without a Root track.
  - Animation of `Master_M` during the clip stays in Root as root motion.
  - `Main` is the body offset over a fixed Root, so it goes into the body tracks relative to Root. On an additive clip it goes into the body deltas, never into Root or the reference frame.
  - Measured on the four additive test clips (hint 1 and 2, first and third person) with `Master_M` moved (50, 0, 30) and turned 45 degrees: **Root equals the rest export**. Before this fix Root was 50 units and 45 degrees off.
- A scaled `Master_M` or `Main` is refused by the import, the mocap retarget, the power armor retarget and the export, with nothing changed: a clip cannot hold a scaled character. (The rig locks those scale channels, so this only happens when someone unlocks them.) A keyed `Master_M` is stated in the import summary: the import uses its placement at the current frame.
- Paired clips: place the partner with `Master_M`. Its SyncAnimOffset follows (moved 58.31 units for a (50, 0, 30) placement, tracks unchanged); a `Main` offset leaves the offset where it was and moves the body inside the tracks instead. The section "Paired animations" has the whole workflow.

### Control axes (rig 2.0.0 and 2.0.0-pa)

Every FK control and the IK hand and foot controls turn about their game joint's axes: rotate a finger control 20 degrees about its X and the game finger joint turns 20 degrees about its own X. `RootX_M`, `Main` and `Master_M` stay world aligned; rotate orders stay AdvancedSkeleton's. The rig guide (`docs\rig\FO4_Rig_Guide.md`, "Control axes") has the details and the table (`fo4RigInfo.controlAxes`).

- The toolkit computes every control value through matrices, so the importer, the FK/IK match, the space switcher, weapon seating, the power armor retarget and the mocap helpers give the same game joints on 2.0.0 as on 1.4.0. Measured: HKX imports (Exact copy and Animator friendly, third and first person) within 2e-7 units and 4e-6 degrees, the hunting rifle and the 10mm pistol seated in first and third person within 4e-8 units, the power armor retarget within 3e-6 units. The mocap floor fix, foot lock and loop move controls in world space, so they do not depend on which way a control's translate channels point.
- **Animation made on an older rig.** When a scene's rig reference points at 2.0.0 but its animation was keyed on 1.4.0 or older, the same keys give another pose (75 degrees off on a walk). Rig utilities, "Convert scene to this rig", runs the rig's `convert_scene_axes`: it re-keys the control rotations (and IK hand and foot translations) so the game joints keep the pose they had. It asks first and is one undo step. Measured on a walk: the game joints come back within 0.002 units and 0.011 degrees, and the export equals the 1.4.0 export (6.6e-5 units).
- **The toolkit knows which rig a scene was animated on.** On first use in a scene it records the rig version on a node in the scene (`fo4ToolkitScene.animatedRigVersions`). Import records carry the rig version they were made on.
  - **The rig decides which versions need converting.** Rig 2.1.0: animation made on 1.0.0 to 1.4.0 and on 2.0.0, listed in `fo4RigInfo.controlAxes["convertFrom"]` and answered by `fo4_rig_tools.needs_axes_conversion`.
  - **A note, never a block.** When the recorded version needs it, opening the scene (with the toolkit started) shows a note with the button.
  - **When the button is on.** Only then, or when the version is unknown and the rig holds keys (a rig that already held keys before the toolkit first saw the scene).
  - **Unknown version.** The button asks which rig the animation was made on. It offers the versions the rig converts from and "this rig's version: nothing to do". Answering this rig's version only records it.
  - **No double conversion.** The toolkit never converts animation recorded as this rig's own version, and the rig refuses a second conversion of the same scene.
  - **Recorded only after success.** The scene is recorded as the new version only after a conversion succeeds, so a refused or failed one leaves the record as it was.
  - **No save prompt.** Recording the version does not mark an unsaved scene as modified: opening a scene and closing it does not ask to save it.
- Rig 2.1.0 makes the IK and IKExtra controls joints, tagged `fo4ControlJoint`. The toolkit takes only the rig's own `ControlSet` (in the namespace of its `fo4RigInfo`) and that tag as the mark of a control; a set of another name never hides a joint. A joint that carries a game bone's identity (named by the export set or the rig info, or the only joint with its bone index) and is also marked as a control is refused with the node's name, and the exporter refuses to write when a game bone has no joint (the rig skeleton has 95 bones in third person, 94 in first person, 110 on power armor) instead of filling it with the reference pose.
- Import records survive the conversion: the exporter compares a record made on another rig version by the game joints' pose, and the toolkit's conversion also re-takes the fingerprint of the controls it converted, so records written before rig versions were recorded survive too.
- **AdvancedSkeleton's Mirror.** On 2.0.0 AS's own Mirror (Pose > Mirror) copies the channels of FK limbs and fingers, which is wrong for game axes. Use the Mirror pose buttons in Rig utilities (the rig's `mirror_pose`, which mirrors those pairs as the game joints need). The rig's tools have `install_as_mirror_fix`, which wraps AS's Mirror for the session without touching AS's files; the toolkit runs it whenever AdvancedSkeleton is loaded with a 2.0.0 rig in the scene (at toolkit start, on Rig utilities and before Mirror pose) and logs its state, and AS's own Mirror is then right too. With older rig tools that lack it, the log says so once.
- IK hand and foot controls (rig 2.0.0): both their rotation and their translate channels are in the game hand's and foot's frame, so moving an IK foot along its Y does not move it straight up in world. The toolkit's own tools (import, match, mocap floor fix, foot lock, loop) work in world space through matrices and do not depend on it.
- FK to IK on the arm (from the rig guide): "On the arm, the vanilla elbow bends 31 degrees at rest in a plane whose normal is 7 degrees off the game forearm's Z, and AS's IK hinge follows that plane. If you bend an FK elbow about its control Z and then switch to IK, the upper arm roll differs by 5.79 degrees. That happens with AS's switch and with `frt.switch_limb_exact`, and the positions still match. No IK channel rolls the UpperArm joint itself: the twist rings drive only the twist bones. So a non-planar elbow bend cannot be represented in IK. A bend about AS's hinge switches exactly, and IK to FK is exact."
- **IK spaces (rig 2.2.0).** Rig 2.2.0 gives the IK hand and foot controls a `space` instead of AdvancedSkeleton's follow attributes.
  - **Defaults.** IK hands follow COG by default (also World and the other hand). IK feet follow World (also COG).
  - **Space switcher.** It lists them as "Left hand IK", "Right hand IK", "Left foot IK" and "Right foot IK", and refuses to make each hand follow the other.
  - **HKX import.** It keys them in their default spaces on the start frame and says so in its summary. COG suits most clips. A hand that holds still in the world can be switched afterwards with the pose kept.
  - **Resets.** Reset pose keeps the spaces as they are. Reset to rig defaults puts them back to the defaults.
  - **Animation made before 2.2.0** needs the rig's `convert_scene_spaces` (the old follow behaviour was World). "Convert scene to this rig" runs every conversion the rig says the scene needs: control axes first, then the spaces, each refusing a second run. It records the scene as the new rig only when all succeeded.
  - **Mocap.** The mocap retarget sets the IK spaces to their defaults before the matcher bakes.
- A rig that says which earlier versions need converting (a rig tools function, or "convertFrom" or "axesVersion" in `fo4RigInfo.controlAxes`) decides when the toolkit offers the conversion; without such a statement the toolkit offers it for animation made below 2.0.0. A scene recorded on the rig's own version is never offered it.

## HKX importer

![The HKX importer with a rifle reload chosen: the line under the path describes the clip.|420](images/tool_hkx_importer.png)

Imports a Fallout 4 `.hkx` onto the rig controls, or onto the joints of a scene without a rig.

1. Drop the `.hkx` on the path field, paste its path, or press "Choose HKX file...". The line under the path says what the file is: frames, frame rate, first or third person, additive or not, paired or not, root motion, events and tracks. Until a file is chosen the options stay hidden behind "Choose an HKX file to see its import options", and Import is off.
2. "Import onto": the rig's controls (the rig under Working on), or the game skeleton's joints for a bare skeleton such as `FO4_BaseScene.ma`.
3. Set the start frame and the frame rate:
   - "Set the scene to the clip's rate": the scene takes the clip's rate when it is a common rate (24, 25, 30, 48, 50, 60 or 120 fps). For any other rate (1.5, 6, 28.8, 300.43 fps) the scene keeps its rate and the clip's frames are keyed at their own times, as the third mode does, with a note. It never resamples, and it never turns the whole scene into an odd rate.
   - "Resample the clip to a rate": the clip is resampled to the rate in "Resample to" (shown in this mode only; or the scene rate) and the scene is set to it. The clip's own frames are not kept.
   - "Keep the scene rate and the clip's timing": every clip frame is keyed at its own time, between scene frames when needed (a 28.8 fps clip keys at 0, 1.0417, 2.0833 and so on). Nothing is resampled.
   A clip keyed at its own times goes back out at its own rate and frame count: the import record says so and the exporter samples those times.
4. "Root motion" (shown for clips that have it): "Baked onto Root" puts the clip's travel on `RootMotion_M` (or the Root joint). "Kept as the file stores it" keeps a walk on the spot and stores the clip's reference frame on the Root joint for the exporter.
   "First or third person": Read from the file, Third person or First person. A choice you make always wins: the report, the import record, `Main.weaponRest` and the exporter all follow it. On Auto the importer reads, in this order, the clip's tracks (a CamTarget track means third person), the path (`_1stperson`), then the clip itself: in first person clips the neck is turned 80 to 180 degrees from the reference pose, in third person clips almost never more than 32. When those disagree or say little (a first person clip saved under `meshes\Animations`, as your consumable clips are), the panel asks which skeleton the clip uses; from a script the note says so.
5. Pick a preset or set the limbs (see below), then press Import. The progress bar shows the steps, and Cancel stops the import and undoes what it did so far. The bake itself is one Maya step, so a cancel takes effect before or after it.

One Ctrl+Z removes the import, also its bookmarks and the import records on the Root joint. Redo brings it back. The import replaces the animation on every control it bakes.

**The import records are JSON on the Root joint** (`fo4ClipInfo`). The exporter and the importer check every field of a record when they read it:

- Its type.
- That numbers are finite and in range.
- Sizes against the clip: frame and sample counts, at most four reference frame samples per frame, track lists of at most 256 bones.

**A damaged field is left out.** Examples are a `gamePose` that is not a table, a frame rate that is text, or a sample count of 1e99. A warning names the Root node and the field, and the record works without that fact. A record without a usable frame range is ignored.

**The export never fails on a record** and never runs away on one. *Audit A12, N3: a sample count of 1e99 used to run until memory ran out.*

### Additive clips

An additive clip (blend hint 1 or 2) stores differences from a base pose, not a pose. Keyed as they are, the rig would show nonsense and the export wrote wrong differences (audit A8: the weapon 48.96 units off). Now:

- "Show on a base pose" (the default for a rig): the differences are composed onto a base with the library's formula for the hint (hint 2: base times delta, hint 1: delta times base), so the rig shows a real pose you can edit. The base is the skeleton's reference pose, or "A frame of a base clip": vanilla additive clips are differences from the first frame of the matching normal clip (`wpnpitchdownsightedadd` from `wpnidlesighted`), which shows the pose the game would show.
- The import record keeps the base. An export with the animation kind on auto removes the same base again and writes differences with the clip's blend hint. An untouched clip comes back as it was (10 vanilla clips of both hints, third and first person: within 0.03 degrees in third person, 0.11 in first person, which is the rig's own rules; translation within 0.044 units, the worst being `_1stperson\animations\flamer\wpnjumpstartadd.hkx`, which audit A9 measured at 0.042 and this pass at 0.0436); an edited one writes the edited difference.
- The import refuses, with the reason and with nothing changed: a third person base clip under a first person additive clip (by its tracks, its path and its neck pose; a weak guess that differs is a warning instead), a base frame that is not a whole frame (2.5), and a clip whose tracks the chosen skeleton does not have (a third person clip imported as first person).
- "Key the stored differences" keys the values as they are. Only the bare game skeleton can hold them; on a rig the import refuses with a message and changes nothing.

### Presets

| Preset | What it sets | Use it for |
|---|---|---|
| **Exact copy of the clip** *(default)* | Every limb FK, twist from the clip, `footLock` at the rig default | Exports that must match the clip, and **every first person clip** |
| **Animator friendly** | Every limb IK, autotwist on | Third person clips you will rework by hand, where the IK controls matter more than an exact match |

#### Exact copy of the clip

- **Game bones match the clip** to about 0.001 degrees; hands and feet to about 0.006 units.
- *First person hunting rifle reload:* limb bones 0.000 degrees, twist bones 0.03 degrees.

#### Animator friendly

**What stays exact.** Hands and feet stay within 0.02 units of the clip, and the weapon within 0.003. The pose looks the same.

**What changes.** The IK chain, not the clip, decides how far the upper arm, forearm, thigh and calf turn about their own length. The twist bones follow the rig's rule.

How far that is, measured on 48 clips *(`docs\research\21_fidelity_limits_recheck.md`, rerun after that report's fixes)*:

| | Typical (95 percent of frames) | Worst |
|---|---|---|
| Third person upper arm roll | Up to 18 degrees off | 52 degrees |
| First person upper arm roll | Within 0.2 degrees | 147 degrees, on a frame bent less than 20 degrees |
| Third person upper arm twist bones | About 19 degrees off | 55 degrees |
| First person upper arm twist bones | 25 to 30 degrees off | 168 degrees |
| Body mesh, third person | Arm vertices move less than 1 unit | The worst tenth of clips move them 2 to 3 units: *a visibly twisted upper arm* |

**Straight limbs.** On a frame where an arm or leg is bent less than 1 degree, the clip gives no elbow or knee direction. The importer then turns the pole until the rig's upper arm or thigh has the clip's roll, measured on the rig after the bake.

- On 60 clips (those 48 and 12 from audit A13), straight frames came back **within 0.01 degrees**, arms and legs, first and third person. *The rule before put first person arms up to 178.5 degrees off.*
- Where a straight run meets a bent frame, the pole jumps by the roll the IK chain gets wrong on that bent frame. 6 of 240 pole controls jump further than before; the largest went from 12.4 to 49.9 units *(a third person arm the IK chain leaves 72.7 degrees off on its bent frames)*.

**Twist bones on straight frames.** They follow the rig's rule there too.

- *In world space*, which the skin follows: one twist bone got worse by more than 2 degrees on 95 percent of frames (a third person melee clip, 27.8 to 30.4).
- *In the HKX's local values*, against an upper arm that is now right: four first person clips show up to 47 degrees more on their upper twist bones.

**Use Exact copy** when the export must match the clip, and for first person clips.

Changing a limb or the twist makes the preset **Custom**.

**Import first person clips with twist from the clip.** Vanilla first person upper arm twist follows no single rule. In 23 first person clips, the share of the upper arm twist that `UpperTwist2` keeps runs from 0.01 to 1.84 per arm, against the rig's 0.53. The rig's automatic twist therefore leaves those bones about 25 degrees off on a typical clip, and up to 168 on the worst. *The file line under the path warns about this for a first person clip.*

### FK or IK per limb

"All FK", "All IK" and "Arms FK, legs IK" set all four limbs at once. The four boxes under them set each limb by itself.

- Each limb's FK/IK switch (`FKIKArm_L.FKIKBlend` and so on) is set and keyed on the start frame, whatever mode the rig opens in (rig 1.4.0 opens with arms and legs in IK). The mocap retarget also sets the limbs itself (arms FK and legs IK by default, chosen in its panel).
- The spine is always FK and `FKIKSpine_M.FKIKBlend` is set to 0. The AdvancedSkeleton IK spine places three bones from a curve between two controls, so it cannot reproduce three independent bone rotations.
- The import keys only keyable channels. Rig revision 5 made 837 dead channels non-keyable (AS scale, dead FK translations and others); the import leaves them alone.
- In IK the hand and foot controls come from the clip's hand and foot, the pole vectors sit out from the elbow and knee in the plane of the limb. Foot roll and swivel are zero, the follow attributes, `Lenght1`, `Lenght2`, `stretchy`, `antiPop`, `volume` and `Fatness` are at their rig defaults and keyed. Only keyable channels of controls get keys: a setting such as `Main.weaponRest` is set and the result says "a setting, not keyed", and an attribute that only passes its value to another node is set, not keyed.
- Controls that move game bones without being baked (`HipSwinger_M`, the `FKSub` and `IKSub` controls, the finger curls on `Fingers_L/R`) are put at their rig default from the rig manifest and keyed on the start frame, so an old key on one of them cannot add to the pose. A channel that cannot be reset (locked) is named in the result, because it may still add to the pose.
- After the bake the importer checks every control that hangs below an IK solved bone (fingers, `PipboyBone_L`, the left hand weapon and anim object controls) on every frame and re-matches the ones whose game bone is off. Inside one bake an IK chain can be read before it is solved for the frame; on the first person reload that left `PipboyBone` 54 degrees off before this step and 0.000 degrees (world) after it.
- "Also bake the other mode" keys the other set of controls too, so a limb can be switched on any frame. It is off by default because it is slower.

### Key reduction

After the bake, "Key reduction" (or the preset) thins the keys.

| Choice | What it does | Preset |
|---|---|---|
| "A key at each end on channels that hold one value" | **Exact.** Two keys with straight tangents, so a later import in a batch cannot bend the segment. | Exact copy of the clip |
| "Also thin the FO4 extra controls" | Also removes keys on the anim object, weapon part and camera controls that a straight line between their neighbours reproduces within 0.001 units and 0.01 degrees | Animator friendly |
| "Off" | Keeps a key on every frame | |

- **Rotation** is thinned only when all three rotate channels of the control hold one value.
- **The result states the largest change** "Also thin the FO4 extra controls" measured on any frame. *On your canteen clip: 0.0005 units and 0.005 degrees.*

### Twist

| Choice | What it does |
|---|---|
| "From the clip" | Turns autotwist off and keys each ring's `twistOffset` with the twist of the clip's twist bone. The rings are not rotated. |
| "Rig computes twist" | Leaves autotwist on and the rings at zero. The twist bones then follow the rig's rule. |

**The twist wrap fix.** After the bake the importer runs the rig tools' twist wrap fix (`fo4_rig_tools.fix_twist_wrap`) on both arms, and decides each crossing against the clip. *It finds the fix in the `tools` folder beside the rig files, or in the folder `FO4_RIG_TOOLS` names.*

- **Where the rig's automatic twist jumps past 180 degrees**, the importer tries the arm with and without the unwind. It keeps whichever puts the twist bones closer to the clip on the frames from that crossing to the next one. It judges by the median over those frames (up to 40), so one frame cannot outvote the rest.
- **Crossings the clip has are left.** Vanilla clips flip their twist bones at plus or minus 180 degrees instead of turning on, and some snap the hand across in a single frame. Those crossings stay as the clip has them.
- **Crossings the IK solve makes are unwound.** That is a crossing the rig's own IK solve makes while the clip's twist bones are continuous.
- **The import log** names each crossing, what was done and both distances.
- **A batch import** decides each clip against its own source.

Measured on 60 clips (the 48 of report 21 and 12 from audit A13):

| Crossings in IK and FK imports | Count |
|---|---|
| All | 51 |
| Unwound | 8, all in IK imports, the kneeling grenade throw among them |
| Left | 43 |

On the first person missile launcher reload the hand snaps at frame 63. The forearm twist bones stay within 0.2 degrees after it, against 120.8 degrees before this rule.

**The Rig utilities button "Fix twist wrap"** has no clip to compare with. It unwinds a crossing when the twist stays on the far side a frame later (a snap that comes back is left alone). It names every unwind it makes in the script editor.

### What the import tells you

The "Result of the last import" list compares the clip with the rig's game joints after the import:

- What the numbers mean for this clip: an additive clip composed onto a base, a paired clip's SyncAnimOffset kept for the export, a reference frame whose stated length differs from the animation, events with empty text, the key reduction.
- Twist bones, listed apart, with the reason: the rig's automatic twist, or the rings keyed from the clip.
- World error of the hands, knees, feet, head and weapon. The knees show the IK leg's residual (0.43 units on the left knee of one IK import in audit A8).
- First person arms in IK: one sentence for the roll the IK chain gives the upper arms, forearms and twist bones while the hands stay in place, instead of a list of large angles. With the elbow bent, first person upper arms stay within 0.2 degrees on 95 percent of frames; on frames where an arm is straight the pole is turned until the upper arm has the clip's roll (within 0.01 degrees in the 60 clip check); the larger values are the twist bones on the rig's rule.
- The largest local rotation and translation differences, each bone with the reason when a rig rule sets it (an IK solve, the automatic twist).
- Bone lengths the clip holds (now on the rig): the bones the clip holds more than 0.05 units off the rest pose, with the amount. Each got a Bone Offset on its game joint, so the mesh shows it and the export writes it. The same sentence is in the log, starting with BONE LENGTHS.
- Source channels the rig ignored, with their size: translation of 0.05 units or less on a bone the rig drives in rotation only (fo4AllowTranslate off), and bone scale.
- Not reproduced: a bone the clip rotates that no control reaches, or a translating bone the clip moves with no control for it. The importer builds this table for every import from the control map, the rig's `fo4RigInfo.controlBoneMap` and each joint's `fo4AllowTranslate`; on the current rig all 95 bones have a path in FK, IK and mixed modes, and every bone that may translate has one.
- Notes: resampling, events moved onto the clip, events on other annotation tracks, zero scale holds, the re-matched controls.

A bone scaled to zero on some frames (a hidden prop) keeps the rotation of the frame before on those frames, since a zero scale holds no rotation.

### Bone lengths

Some clips hold a bone at another length than the rig's rest pose, and the game shows that. For example:

- The power armor idle has thighs and calves 7.5 units shorter.
- The first person desk terminal clips pull the neck 22.4 units.

**The import keeps it as Bone Offset.** The rig drives those bones in rotation only. The import puts the difference on the game joint as Bone Offset (the attribute `fo4BoneOffset`, X, Y, Z). The mesh stands where the game puts it, and an export writes the rest pose plus the offset. A bone the clip moves gets a key on every frame.

**Where the controls sit.**

- **Rigs from human 2.2.7 and power armor 2.2.5-pa.** The controls follow. FK controls sit on their bones, and IK hands and feet solve at the clip's lengths, so an IK control sits on the hand or foot.
- **Older rigs.** The controls keep the rig's own lengths, so a control can sit a little off its bone.
- **A scene whose offsets were made on an older rig** keeps them when the rig is updated. The first import, export or "Read from the rig" tidies its leftover reference edits, and the log says so with its counts. *Only failed edits that name `fo4BoneOffset` are removed, and a scene node you wired something into is left and named.*

Update the rig and the toolkit together. A toolkit older than this one on a rig from 2.2.7 or 2.2.5-pa refuses the offsets of an imported clip, and its warning names a node called `<joint>_fo4Offset_needsNewerF4Toolkit`: install this toolkit. A scene made on an older rig with a limb in IK and a bone length offset on it changes pose on the newer rig. The export's warnings, this panel's Bone lengths note and Rig utilities say which limbs ("Bone lengths, pose changed by the rig update"): import the clip again, or fix the IK controls by hand and press "I have checked this scene" in Rig utilities.

The Bone lengths section of the panel reads the rig under Working on:

- The line at the top names the bones that are off the rig's rest length now, and by how much.
- Read from the rig: reads it again, after you changed or keyed an offset by hand, and reconnects an offset that lost its link to the joint (the line says NOT CONNECTED until then).
- Select these joints: selects the game joints that carry an offset. The Channel Box shows Bone Offset X, Y, Z; edit and key them like any channel.
- Reset to the rig's lengths: every offset to zero, keys removed. One undo step. An export then writes the rest pose on these bones, as before 2026-12-14.

**A clip with nothing to carry clears the offsets.** It puts every offset back to zero when it is imported (in a batch: inside its own frame range), and the result list names the bones it cleared. A channel you locked or drive yourself is left alone and named.

**Offsets stay until something clears them**, and every export writes them, with a warning that names the bones. Before you key a new animation on a rig that holds some, press Reset to the rig's lengths, or Reset to rig defaults in Rig utilities.

- Reset pose keeps them and says so.
- The mocap retarget and the power armor retarget reset them themselves.
- A limb imported in IK works too. Its IK control is baked where the rig's own chain ends, which is off the mesh by the offsets above it.

### Weapon controls

"Weapon space" sets the space of the weapon controls for the bake and keys it on the start frame. Default spaces put `Weapon_R` in RightHand, `WeaponLeft_L` in LeftHand and the 17 part controls in Weapon, where the control channels are the clip's own values. "Weapon in World" is for clips where the weapon is not carried. "Weapon in COG" bakes `Weapon_R` and `WeaponLeft_L` in COG, so the weapon moves with the body. "Keep the scene's spaces" bakes into whatever each control is set to. "Afterwards, return each control to the space it had" re-spaces the baked keys back, with the same world motion.

For a first person clip the import sets `Main.weaponRest` to FirstPerson before the bake, and to ThirdPerson for any other clip.

### Zero pose

"Weapon controls and IK hands read zero on the first frame" (on by default; human rig 2.2.8, power armor rig 2.2.6-pa). The pose each weapon control, anim object control and IK hand has on the clip's first frame goes into the control's zero pose group (`Zero<Control>`), and the control is keyed from zero.

- Why: a weapon in the hand reads about 80 degrees on the middle rotate channel of `Weapon_R` otherwise, where rotate X and rotate Z turn about almost the same axis (gimbal lock). From zero, each rotate channel turns the object about one of its own axes.
- The game bones are the same with the option on and off (measured: 1e-9 units with the Exact preset, 0.0007 units and 0.009 degrees with Animator friendly, which is the key reduction working on other curves).
- The control's channels are then the change from the first frame, not the clip's own local values.
- **The reference frame.** Per control and clip, the import counts the keyed frames whose middle angle comes within 20 degrees of 90. It counts them for every keyed frame as the frame the control reads zero on, and for the rest frame.
  - **The first frame wins by default.** It is used unless another keyed frame leaves at least 3 frames, and 5 percent of the clip's keyed frames, fewer. After that, the rest frame wins only by the same margin.
  - **Why a margin.** It keeps the choice from flipping on a frame that sits at the 20 degree edge.
  - **The log** names every control zeroed on another frame ("WeaponLeft_L frame 13 (0 frames near lock against 39 from the first frame)") or kept in its rest frame.
  - **The group records it** (`fo4ZeroReference`), so a second import, "Zero the whole scene" and Rig utilities agree.
- A batch import gives each clip its own zero: the group is keyed with a stepped key at each clip's first frame.
- With hands in IK following the weapon, the hands are zeroed again after they move into Weapon space.
- On a rig without the groups the import says so once ("ZERO POSE: This rig ... has no zero pose groups") and keys the controls as before.
- Unticked: the groups go to zero over the clip and the controls are keyed in their rest frames.
- Afterwards: Rig utilities, "Zero pose", to zero a control at another pose, put a pose back or convert an older scene.

### Hands in IK follow the weapon

On a rig whose IK hands have a `Weapon` space (rig 2.2.2 and later), "Hands in IK follow the weapon" puts the IK hand controls in Weapon space after the bake, so moving the weapon control carries the hands. The choice shows only when the rig has that space, at least one arm is imported in IK, and the clip moves the Weapon bone.

- Off (the default) imports as before.
- Both hands, Right hand only, Left hand only: those IK hands.
- Hands that grip the weapon: the import measures, on the clip's own game joints, how far each hand moves against the Weapon bone. A hand counts as gripping when it stays within 1 unit and 10 degrees of where it holds the weapon on every frame. The summary lists both hands with their drift and which were chosen. The left hand usually leaves the weapon during reloads, and in some third person cover reloads the right hand does too (the vanilla hunting rifle cover reloads move it 2 to 21 units off the weapon), so read the summary.

**The weapon control leaves the hands.** A hand can only follow the weapon while the weapon does not follow that hand. So with this option the weapon control ends in COG ("Default spaces" or "Weapon in COG") or World ("Weapon in World").

- **"Keep the scene's spaces".** The weapon control must already be in COG or World.
- **Refused before anything changes.** If the weapon control follows a hand, or a script asks for a hand space, the import is refused with the reason.

**What the import does.**

1. It bakes the weapon and the hands as usual.
2. It moves the weapon control to COG or World and the hands to Weapon space, each with its world motion kept on every frame.
3. It keys their spaces on the start frame.
4. The fidelity check afterwards compares the game joints with the clip, as for any import.

**Details.**

- **An arm imported in FK** keeps its IK hand as it is, and the import says so.
- **"Return the weapon controls to their old spaces afterwards"** only returns the weapon part controls when the hands follow the weapon. The weapon control stays in COG or World, and the IK hands stay in Weapon space. Its tooltip and the import summary say so. *(It never moves the IK hands and feet back, with or without this option.)*
- **Switching FK and IK.** Rig utilities' FK/IK switch keeps the arm's Weapon space. AdvancedSkeleton's own FK to IK puts the hand's `space` back to COG, so switch the hand to Weapon space again afterwards (Space switcher, "Weapon drives the hands").
- **Batch import.** Each clip decides for itself, and "Hands that grip the weapon" measures every clip.
- **From a script:** `{"hands_follow_weapon": "both"}` (or "right", "left", "grip", "off").

**The export matches.** An untouched clip imported this way exports to the same clip as one imported without it, within 0.000001 units and 0.0001 degrees *(checked on 20 clips)*. The match is to float rounding, not byte for byte, because the hands are evaluated through the weapon control.

**Playback costs about 18 percent.** With the hands following the weapon, Maya's parallel evaluation runs the arms, the weapon and their helpers as one serial group (not a cycle). On the hunting rifle reloads *(rig 2.2.2, parallel evaluation, viewport stepping in a minimized window on the test machine)*:

| View | Frames per second before | With the hands following |
|---|---|---|
| First person | 150 | 122 |
| Third person | 113 | 94 |

### Annotations from the clip

Every event becomes a timeline bookmark. An event on an annotation track other than 0 keeps its track in the bookmark attribute `fo4AnnotationTrack`. An event after the clip's last frame (Havok Content Tools writes such events) or before 0 is put on the last or first frame, the import says so, and the bookmark keeps the source time in seconds in `fo4AnnotationSourceTime`. An event between two frames keeps its exact time there too. The exporter writes those source times back as long as the bookmark stays where the import put it, past the end included.

Events with empty text (Havok Content Tools writes some, for example in your Deliverer equip clip): the import says how many and on which frames. Kept (the default), they become bookmarks without a name, marked `fo4AnnotationImportedEmpty`, and the export writes them back as they came. With "Drop events with empty text" they are left out and listed.

### What the import writes for the exporter

On the game Root joint of the rig or skeleton:

| Attribute | Content |
|---|---|
| `fo4ImportedClipInfo` | JSON list, one record per import, newest last. *Fields below.* |
| `fo4ImportedRootMotion` | The reference frame as JSON when the import left it in place, with `clip_duration`, `sample_count`, `frames` and `fps`. Removed by any import that does not store one. |
| `fo4ImportedBlendHint` | Blend hint of the last import: 2 additive, 1 additive deprecated, 0 normal |

They survive save, reopen and referencing, and undo removes them with the import.

#### What a clip record holds

| Group | Fields |
|---|---|
| Where it came from | `sourcePath`, `class` |
| Timing | `startFrame`, `endFrame`, `sceneFps`, `fps`, `duration`, `numFrames`, `keepTiming`; `fpsOriginal` and `numFramesOriginal` when the clip was resampled |
| Skeleton and tracks | `skeleton` (and `skeletonReason`), `trackBones`, `bindingStored` |
| Kind | `blendHint`, `additive` *(the base an additive clip was composed onto)* |
| Root motion | `hasReferenceFrame`, `referenceFrameSamples`, `referenceFrameForward`, `referenceFrameUp`, `referenceFrameComponents`, `rootFirstFrame` |
| Paired | `syncOffset` *(the 16 stored floats)* |
| Container | `variants`, `rotationQuant` |
| Events | `annotationTimeOffset`, `emptyAnnotations` |
| Change detection | `fingerprint`: per control (or joint), the key count and the sums of key times and values in the clip's range |

- **The fingerprint** lets the exporter tell an untouched clip from an edited one or from unrelated keys, and follow keys that moved *(see the exporter guide)*.
- **Overlapping imports.** An import removes only the records whose whole range it covers. An overlapped neighbour keeps its record.

### Batch import

"Batch import a folder" imports every `.hkx` of a folder one after another from the start frame, with the settings above, `Gap` empty frames apart. Keys outside each clip's range are kept, so earlier clips stay. **One undo removes the whole batch.**

**Frame rates on one shared timeline.** The frame rate setting works as for one clip:

- **"Set"** may set the scene to the first clip's rate when it is a common one. It keys every later clip whose rate differs at its own times. The scene rate never changes in the middle of a batch.
- **"Keep the clip's timing"** keys every clip at its own times.
- **"Resample"** resamples them all.

**The exporter's clip list.** Every clip becomes an entry of the Hax Game Exporter's clip list (scene node `haxGameExporterData`, attribute `clipData`), named after its file.

- A second file with the same name gets `_2`, `_3`.
- An existing exporter clip of that name with another range is kept.
- **Close and reopen the exporter window afterwards.** An open window keeps its own copy of the list and writes it back on its next save.

Keep first and third person clips in separate scenes. `Main.weaponRest` (what zero means on the weapon part controls) is one setting for the whole scene, not a key, so in a batch that mixes the two views the clips of the other view export their weapon part bones against the wrong rest pose (up to 180 degrees on the bolt). The batch says so, and the export warns when the weapon rest does not match the clip's skeleton.

### From a script

```python
from maya_fo4 import importer, batch_import
importer.import_to_rig(r"D:\anims\walkforward.hkx", None, {"preset": "exact", "namespace": "B"})
importer.import_to_rig(r"D:\anims\walkforward.hkx", None, {"mode": "fk", "limb_modes": {"leg_L": "ik", "leg_R": "ik"}})
importer.import_to_skeleton(r"D:\anims\walkforward.hkx", {"start_frame": 0, "fps_mode": "keep_timing"})
batch_import.import_folder(r"D:\anims\reloads", target="rig", gap=10, options={"preset": "exact"})
```

`progress` takes a function `(fraction, text)` that returns `False` to cancel. The report holds `fidelity`, `fidelity_lines`, `coverage_gaps`, `ignored_channels`, `notes`, `fixup`, `key_reduction`, `additive`, `reset_failures` and `clip_info`. Options added in the integration pass: `additive` ("auto", "base", "raw"), `additive_base` ("reference", "clip"), `additive_base_clip`, `additive_base_frame`, `empty_annotations` ("keep", "drop"), `key_reduction` ("off", "static", "extras"), `skeleton_ask` (a function `(kind, confidence, reason)` that returns "1st", "3rd" or None). `importer.ImportRefused` is raised for an import that cannot be done as asked; nothing is changed then.

## Space switcher

![The Space switcher panel.|420](images/tool_space_switcher.png)

Changes what a control follows without moving it in the world. It reads the rig's own table (`fo4RigInfo.spaceSwitch`): `Weapon_R` and `WeaponLeft_L` (RightHand, LeftHand, World, COG) and the 17 weapon part controls (Weapon, RightHand, LeftHand, World, COG).

1. Tick the controls in the list, or select them and press "Tick the selection".
2. Pick the target space.
3. Pick the mode:
   - Current frame: keys the old space and the control on the frame before, the new space and the matched control on this frame.
   - Frame range: re-spaces the control from start to end and keeps its world motion. The frame before the range keeps the old space. Tick "Go back to the old space after the range" to key the old space again after the end.
   - All keys: the same over the control's whole key range.
4. Press "Switch space". The log says per control whether it stayed in place (largest world change below 0.001 units and 0.01 degrees) or, in capitals, that it was NOT KEPT IN PLACE, with how far it moved: a locked or limited channel cannot follow. Undo then, or unlock the channel.

In Frame range mode the line under "Go back to the old space after the range" states what happens: unticked (the default) the control stays in the new space after the range, so later frames are in the new space too; ticked, it goes back and later frames play as before.

Where the space changes between two frames, the control's keys on the earlier frame get stepped tangents, as the space key has. Without that the control would swing through an arbitrary pose between the two frames (90 degrees on a weapon part in the test), because it would be read in the old space while moving towards values meant for the new one. Frames outside a switched range keep their world transform (within 1e-4). It is one undo step, also for many controls.

Before it switches, the switcher runs the rig's `check_space_proxy` (rig revision 5) and refuses a duplicated control whose `space` attribute drives the original's stored space. Switch the original control.

Animation layers: the keys go where Maya would put them, which is the selected layer the control is a member of, else BaseAnimation.

### Weapon and hands

On a rig whose IK hands have a `Weapon` space (rig 2.2.2 and later) the panel has a "Weapon and hands" section; on other rigs it is hidden. Both buttons work on the frames chosen above (current frame, range or all keys), keep the pose, and are one undo step.

- "Weapon drives the hands" puts the weapon control in COG or World ("Weapon follows") and the chosen IK hands ("Hands") in Weapon space. Moving the weapon control then carries the hands.
- "Hands drive the weapon" is the reverse. The hands go back to their default space and the weapon control goes back to following the hand.

When the rig's tools have `weapon_drives_hands` and `hands_drive_weapon` (rig 2.2.2), the buttons call them and show their refusals as they are. Otherwise the toolkit does the same two switches itself. Rig 2.2.2's `hands_drive_weapon` moves every hand that is in Weapon space, so with one hand picked the toolkit does that one hand itself. A switch that would make the weapon follow a hand that follows the weapon is refused (the rig's `cycleGuard`).

```python
from maya_fo4 import space_switch as ss
ss.weapon_drives_hands("", hands=("L", "R"), weapon_space="COG", mode="all")
ss.hands_drive_weapon("", hands=("L", "R"), mode="all")
```

```python
from maya_fo4 import space_switch as ss
ss.switch_space(["Weapon_R"], "LeftHand")
ss.switch_space(["B:WeaponMagazine_R"], "World", mode="range", start=20, end=40, restore_after=True)
```

## Annotation editor

![The Annotation editor panel.|420](images/tool_annotation_editor.png)

Annotations are the events the game reads from a clip, such as `FootLeft`, `weaponFire`, `reloadComplete` and `SoundPlay.<sound>`. In Maya each one is a timeline bookmark: the bookmark's name is the event text and its start frame the event time. This is the storage the Skyrim workflow of the exporter uses (`timeSliderBookmark` nodes), so bookmarks made with the Skyrim tools or Maya's Bookmark Manager show up here and the other way round. The typical sets below use the position format of the Skyrim preset files (`frame0`, `frameX+3`).

1. Pick the clip: the playback range, the whole scene, or one of the exporter's clips in this scene. Type the export name (the clip type comes from it: `WPNReload` is a reload) or pick the clip type.
2. To add: set the frame, type the event (names complete as you type and the line under the box describes the event). For an event with a parameter the Parameter box lists the values: vanilla sound descriptors (7,427), animation objects (167), skeleton bones for CullBone, camera shake values, face archetypes, and so on, the ones used in vanilla clips first. Type to search; any text is accepted. "Use" puts the value after the dot.
3. To change: select a row, edit, press "Apply to selected". To remove: select rows and press "Remove selected".
4. "Insert a typical set" adds events at vanilla-typical timings: reload (reloadComplete, initiateStart, reloadEnd 11, 7 and 6 frames before the end), single and automatic fire, melee (HitFrame on the current frame with weaponSwing and preHitFrame 5 frames before and attackStop 21 after), throw, footsteps with sync points on the foot plants found on the game feet, and the paired clip end.

**The Check list** shows every problem with its severity, rule id and confidence.

- **Errors.** Empty text, whitespace anywhere in the text (such as "Foot Left"), a time outside the clip, a missing parameter, a bare sound name, a malformed camera shake, a probable typo. Missing events: a reload without `reloadComplete`, a fire clip without `weaponFire`, a throw without its pair, a melee attack without `HitFrame`.
- **Warnings.** Spelling case, unknown events, graph input events such as `attackStart` (from the full list of 1,002), a bone the skeleton lacks, a draw without a load, a cull without an uncull, off-grid times.
- **Hints.** Exact duplicates, which vanilla has in 60 clips. A sound or animation object that vanilla does not define, which is normal for a mod's own names. The frame rate.

**Fixing spelling.** "Fix the selected spelling" and "Fix every spelling" write the suggested text: canonical case, the typo's correction, the text without whitespace.

**The exporter runs the same check** on export, from the same table. The rules marked `blocksExport` in `data\annotation_validation_rules.json` stop the write: empty text, whitespace, a time outside the clip, a missing parameter. Everything else is reported.

**Imported events are not held against the clip.** While a bookmark still holds the text the import gave it:

- No blocking rule about its text applies: empty text, whitespace, a missing parameter. *Vanilla has `SoundStop`, `CameraShake` and `SoundPlay.` without one.*
- A source time past the end or between frames is a note.

Rename the bookmark and the rules apply to it as to your own.

*Census: all 14,398 readable vanilla clips, as untouched imports, pass with none refused (4 were refused before this fix).*

Your plugin's names: set the option variable `fo4AnnotationPlugins` to your plugin files (paths joined by `;`), or the environment variable `FO4_ANNOTATION_PLUGINS`, and the check reads the animation objects and sound descriptors they define (read only, through `maya_fo4.plugin_reader`), so those names raise nothing at all. From a script: `maya_fo4.annotations.set_plugin_paths([r"...\Animated Consumables.esp"])`. `AnimObjUnequip.<name>` with a name is valid.

From a script: `maya_fo4.annotations.validate_clip_annotations(annotations, duration, clip_name="", fps=30.0, clip_type=None, skeleton="3rd", tracks=None, exempt=None, plugins=None)` returns `{"errors", "warnings", "hints", "notes", "blocking", "items", "clip_types"}`; each item has `blocks`. `validate_annotations` is the same function under the name the exporter calls. `bookmarks_to_events` is the one conversion from bookmarks to events that the exporter and this editor share.

## Rig utilities

![The Rig utilities panel.|420](images/tool_rig_utilities.png)

Every name is read from the rig and its manifest (`fo4RigInfo.manifestFile`, found beside the rig file). A control whose attribute the rig lacks is greyed out and its tooltip says why.

- **Reset selected controls and Reset pose (all controls)** put every keyable attribute back to the manifest default. Each limb stays in the FK or IK mode it is in, so a reset mid-shot never flips a limb.
  - Space switches, view settings and `Master_M` (where the character stands) stay too. To reset `Master_M`, select it and use Reset selected controls.
  - **"Reset to rig defaults"** restores everything as the rig file opens: pose, FK/IK blends (arms and legs IK, spine FK on rig 1.4.0), space switches, view and mesh settings, outfit, hair colour and `Master_M`.
  - Each is one undo step.
  - **A locked or connected channel is never unlocked.** The log names each one that stayed off its default.
  - **On a rig without a manifest**, Reset pose falls back to every keyable channel of the controls and still keeps `Master_M`.
  - **Two known differences on rig 2.1.0.** After Reset to rig defaults, two attributes differ from the rig file, because the rig's manifest and its file disagree: `IKSpine3_M.followRoot` (manifest 0, file 10) and `Main.jointVis` (manifest on, file off). The manifest belongs to the rig, so that is for the rig to settle.
  - Visibility channels are left alone by design.
  - **"Check the rig against its manifest"** lists controls, attributes and rotate orders that differ.
- Select all controls (the rig's `ControlSet`) and Select export joints (the 95 game joints).
- **FK/IK switch with match, per limb.** The match keeps the game bones where they are.
  - **Accuracy.** Legs both ways and arms to FK within 1e-3 units and 0.1 degrees *(measured on the rig without a namespace and on a second rig `B`)*.
  - **Arms to IK.** An arm switched to IK keeps the hand and the elbow. The IK chain sets the roll of the upper arm and forearm, which the match cannot change.
  - **"Key the switch on the current frame"** is on by default and switches this frame only. The blend steps to the new mode here and back on the next frame. The matched controls get hold keys on the frames before and after, so every other whole frame keeps its pose, and so does every point between the frame before and this frame.
  - **Half frames after the switch.** Between this frame and the next, the blend holds the new mode while the body moves on, so the switched limb differs from the clip at half frames there. On the submachine gun reload, switched at frame 40, the left arm is off by up to 3.5 units at frames 40.25 to 40.75 and the right leg by 0.02 units. *Audit A9 measured 0.2 to 0.43 units on its cases.*
  - **The HKX does not see it.** The exporter samples whole frames only. Scrub on whole frames to judge the switch.
  - **Unticked** on a blend that has keys, the log says the switch will not stick.
  - **Refusals.** A locked channel the match needs stops it with a message and changes nothing. The log says when the match could not hold the bones in place, and how far off they are.
  - One undo removes the switch.
- First person view: look through `FirstPersonCam` or back through the perspective camera, `View_M.meshMode`, `View_M.fov` with the angle the camera shows (fov plus the `Camera Control` bone's translate Z), the sighted preview (`sightedBlend` and the zoom offset).
![The first person view with the .44 revolver: the camera handle top left selects Camera_M, the crosshair sits at the centre. Control curves are hidden for the picture.|640](images/fp_camera_handle_and_crosshair.png)

- **Steering the first person camera** (human rig 2.2.12, power armor rig 2.2.10-pa). Select `Camera_M` (the camera icon in the top left of the picture selects it), look through `FirstPersonCam` and use Maya's own navigation:
  - **Alt + left drag** turns the view about the eye.
  - **Alt + middle drag** moves it sideways.
  - **Alt + right drag** moves it forward.
  - **Only while `Camera_M` is selected.** With `Camera_M` not selected the camera does not move. The rig holds its own translate and rotate at zero with transform limits, and the toolkit lifts them only while `Camera_M` is selected.
  - **The move lands on `Camera_M`.** When you let go of the mouse, the move goes onto `Camera_M` and the camera's own channels go back to zero. The camera stays where you steered it, and the move is keyed and exported like any control.
  - **Keys.** Auto Key keys the `Camera_M` channels that already have keys. With Auto Key off, a move on an animated `Camera_M` is lost at the next frame change, as for any animated control: key it with "Key camera" or S. Steering during playback keys the frame you let go on. "Key camera" keys `Camera_M`'s translate and rotate on this frame.
  - **Undo.** Maya never puts a camera move on the undo queue. The move onto `Camera_M` is one undo step, and that undo puts the camera back where it was before the drag.
  - **Held otherwise.** With the toolkit closed, or "Alt navigation steers the first person camera" off, the camera stays held whatever is selected. The scene is saved with the camera held, so it opens locked without the toolkit too.
  - **Older rigs** (2.2.11, 2.2.9-pa) work the same while the toolkit is open. Update the rig reference so the camera is held with the toolkit closed as well.
  - **The crosshair.** The crosshair in the first person view (`View_M` "Crosshair (first person)") keeps the direction the camera has with `Camera_M` at rest. Steering the camera or animating `Camera_M` turns the view and not the crosshair, so it shows where the unanimated view aims. Turn on `View_M` "Crosshair follows camera" (human rig 2.2.13, power armor 2.2.11-pa) to keep it at the picture centre instead, as the game's HUD crosshair is.
- Body mesh (`View_M.bodyMesh` on rig 1.2.0 and later, else `Main.bodyMesh`), Pip-Boy (`View_M.pipboy`, rig 1.2.0), hair (`View_M.hair`, rig 1.3.0), weapon rest (`Main.weaponRest`), the environment's visibility (`ENV:Environment`), the visibility switches on `Main`. The names come from `fo4RigInfo.meshVisibility`. Rig 1.3.0 textures its own meshes (`fo4RigInfo.meshSources`); the props panel's "texture the rig meshes" leaves those meshes as they are.
- Outfit (`View_M.outfit`: None or Vault111) and Hair colour (`View_M.hairColor`: the game's 22 hair colours, JetBlack at open), rig 1.4.0. Both lists are read from the rig, so an outfit a later rig adds appears without a toolkit change.
- "Show the AnimObject controls" (`View_M.animObjectControls`, rig 1.4.0, hidden at open). Hidden controls stay keyed and selectable. An HKX import that moves an AnimObject bone, or a prop the Props tool attaches to one, shows them and says so in one line (the import summary, the Props log); nothing else changes the switch.
- "Cam Target control" (`View_M.camTargetControl`, rig 2.2.0, Hidden at open) shows or hides the curve of the Cam Target control; it stays keyed and selectable either way. An HKX import of a clip that moves CamTarget shows it and says so in the log; the vanilla third person walk does.
- "AS Control Panel" opens AdvancedSkeleton's own Control Panel (`AdvancedSkeletonFiles\panel\panel.mel` beside the AdvancedSkeleton you loaded) and loads the rig's FO4 layout (`Panel3D`: FO4 controls, spaces, FK/IK, view). It needs AdvancedSkeleton loaded in the session; without it the button is greyed out and says so. If the layout does not load by itself, pick Load Layout, "[ Scene ] Panel3D" in the panel.
- "Repair rig reference": see Start a scene.
- AdvancedSkeleton tools made safe for the FO4 controls, from the rig's `fo4_rig_tools` (rig 1.2.0): mirror pose right to left, left to right and swap (AdvancedSkeleton's own mirror copies the twist ring offsets with the wrong sign and misplaces the FO4 centre controls), dynamics on the selected controls, the FO4 control picker (AdvancedSkeleton's own Picker with the rig's `fo4` tab when AdvancedSkeleton is loaded, else `fo4_selector.show()`), open the fit scene (`FO4_Rig_Fit.ma`) and rebuild the rig from it into staging. Each button is greyed out with the reason when the rig tools are not found.
- Reset pose leaves channel box settings alone (the manifest marks them `"keyable": false`, for example `View_M.pipboy`) and keeps every space, the IK spaces of rig 2.2.0 included; Reset to rig defaults restores them and puts the spaces back to the rig's defaults.
- "Convert scene to this rig" (rig 2.0.0 and later, and their power armor rigs): see Control axes and IK spaces. The note under it says which rig the scene was animated on, when the toolkit knows.
- Mirror and dynamics install the rig's AdvancedSkeleton Mirror fix (`fo4_rig_tools.install_as_mirror_fix`) first. It keeps an idle `scriptJob` that re-wraps `asMirror` when AdvancedSkeleton reloads it; the A11 audit measured 5.3 microseconds per idle event. When the toolkit closes it calls the rig's `fo4rig_as_mirror.uninstall` only if the toolkit itself installed the fix and no FO4 rig is left in the scene, so a fix the rig or the user installed stays.
- Mirror, dynamics and the FO4 picker load AdvancedSkeleton from the file named in Locations when it is not loaded yet. "Rebuild the rig from the fit" needs the rig build script (`tools\build_fo4_rig.py`), which a release does not ship; there the button is greyed out and says so.
- Foot lock (`FKIKLeg_L/R.footLock`) and the automatic twist switches for both arms. "Fix twist wrap" keys the twist rings of both arms over the playback range where a hand or upper arm turns past 180 degrees, so the twist bones carry on instead of jumping; "Remove twist wrap fix" takes it back. Both call the rig's `fo4_rig_tools` (rig revision 5) and are each one undo step.

**Zero pose** (human rig 2.2.8, power armor rig 2.2.6-pa; `maya_fo4.zero_pose`). The line at the top says which groups hold a pose, and which controls zeroing would take off gimbal lock: only those where it gains at least the margin, with the frame to zero on and the count it gives ("WeaponLeft_L 37 frame(s), 0 zeroed on frame 13").

- "Zero here": the selected weapon controls, anim object controls and IK hands read zero on the current frame, in the pose they have there, and their groups hold that pose. Nothing moves on any frame: a control with keys is done over its whole animation (or the playback range), and frames between far apart keys whose pose would change get keys on the channels that need them; the log gives the largest change on any frame and how many frames got keys. The frame is recorded on the group. One undo step.
- "Only the playback range": Zero here and Put back work on those frames only; the group is keyed with stepped keys so the other frames keep what they had.
- "Key every frame": keys every frame of the range first. Without it only the frames that need keys get them; the motion is the same either way.
- "Put back": the group goes to zero and the pose is on the control again.
- "Zero the whole scene": for a scene animated before the rig had the groups. Each control is zeroed on each imported clip's reference frame, chosen as the import chooses it (a range the import recorded keeps its recorded frame). The game bones keep their pose on every frame.
- "Zero here" has no such rule: it zeroes on the frame you are on.
- Mirror (the panel's and AdvancedSkeleton's R2L and L2R) gives the same world pose whether a pose sits in a group or on the control. The panel's Swap also does, for the centre controls `AnimObjectA_M`, `AnimObjectB_M` and `PelvisArmor_M` too. AdvancedSkeleton's own Swap without the panel was not the mirror for those centre controls on 2.2.7 either, and is not with a pose in their groups.
- Mocap retarget: the IK hands' groups go back to zero first (their poses onto the controls), see the mocap guide.
- "Select the groups": selects the groups of the selected controls, or all of them.
- Reset pose and AdvancedSkeleton's Go to Build Pose (the picker's and Selector's Reset) leave the groups alone (the weapon stays seated, an imported clip comes back on the next frame change). Reset to rig defaults empties them and names them in the log.
- On a rig without the groups the buttons are off and the note says which rig versions have them.
- A control driven by a constraint, a driver or an animation layer is refused with the reason.

Use these FK/IK buttons rather than AdvancedSkeleton's own switch: the AS switch with align matches the AS joints and moves the left game leg by about 0.15 units, because the vanilla left leg is not the mirror of the right.

## Weapon browser and Props

The Weapon browser (it replaces the former Weapon setup tool) puts a vanilla weapon mesh on the rig by its picture, swaps its parts per socket, and sets the weapon part controls from a clip or a preset. Props attaches a prop mesh to an AnimObject bone. Both show meshes for display only, in groups at the top of the Outliner (`fo4Weapon_<rig>`, `fo4Prop_<rig>_<name>`) that the exporter never sees and the rig tools leave alone: reset pose, select all controls, a new scene and a reference reload do not touch them, and only these two tools remove them. Everything about them is in [F4_Toolkit_Weapons.md](F4_Toolkit_Weapons.md).

## Animation exporter, HKX inspector, power armor retarget

![The HKX inspector panel.|420](images/tool_hkx_inspector.png)

The Animation exporter button opens the Hax Game Exporter directly. A scene that is on another export process is set to Fallout 4 first (one undo step). The inspector shows what an `.hkx` holds and verifies it. The power armor retarget moves a human animation onto the power armor: "From" is a human `.hkx` file or a human rig of the scene (over a frame range), "To" a power armor rig (its controls baked, legs IK with the feet locked and arms FK by default), the power armor game skeleton, or only an `.hkx` file; it needs `maya_fo4_pa` beside `maya_fo4` and says so when it is missing.

## Paired animations

A paired animation is two clips that play together on two actors: a kill move, a greeting, a throw. One actor is the lead, the other the partner (the victim, in a kill move). Each actor has its own `.hkx` file. This section covers editing a vanilla pair and making a new one.

Status: everything here is tested in Maya and in the FO4 Animation Previewer. Nothing has been checked in the running game yet.

### What a paired clip holds

- **Its own tracks**, like any clip.
- **A placement, `SyncAnimOffset`.** It says where the actor stands in the space the two actors share. The game places each actor with it, the lead included, then plays root motion and the tracks on top.
- **Events for the pair**, such as `SyncDeferDeath.Enter`, `PairEnd`, `pairedStop` and `KillActor`. The lead and the partner have different events.

Vanilla clips follow a pattern. A lead keeps its placement in its Root track as well as in the offset. A partner has Root at the origin in its tracks, and its placement is only in the offset. In the front choke, the victim's offset puts it about 88 units in front of the lead, turned around to face them.

### Set up the scene

1. Scene setup, "New animation scene". The first rig comes in without a namespace.
2. Scene setup, "Add a second rig". It comes in under a namespace, `B` by default.
3. Under "Working on", choose which rig the tools act on. Selecting one of a rig's controls does the same.

Three or more rigs in a scene work the same way. Each one needs its own namespace.

### Import a vanilla pair

1. Choose the first rig under "Working on" and import the lead clip with the HKX importer.
2. Choose the second rig and import the partner clip.

What the import does for a paired clip:

- **It stands each rig where the game puts the actor.** `Master_M` gets the clip's offset, so the two characters meet in the viewport. The import log says how far it moved the rig. It only does this when `Master_M` is at rest and has no keys. If you placed `Master_M` yourself first, it stays where you put it.
- **It tags the events with their rig.** Events become timeline bookmarks. Each bookmark the importer makes remembers which rig it was imported for.
- **It adds each clip to the Hax Game Exporter's list**, with the file's name and frame range.
- **With a weapon in the scene it puts the weapon's animation on the weapon controller** (the green sphere), and leaves the rig's small weapon control at rest. Untick "Put the weapon's animation on the weapon controller" to keep the keys on the rig's weapon control, with the sphere as a layer on top.

### Animate

- **Move a whole character with `Master_M`.** That is its placement. Use `Main` to shift the body without moving its root.
- **Keep both clips on the same frame range** so they stay in step.
- **Add events for the rig you are working on.** With more than one rig in the scene, an event you add in the Annotation editor belongs to the rig under "Working on", and only that rig's export writes it. Choose the victim's rig before you add `KillActor`. A bookmark made with Maya's own bookmark tools belongs to no rig and goes into every rig's export.

### Export

The exporter writes one rig at a time. For each actor:

1. Open the Hax Game Exporter and pick that rig's namespace.
2. Tick that actor's clip in the list.
3. Choose the preset (see below) and export.
4. Repeat for the other rig.

Each file gets only its own rig's events.

The quickest way: in the exporter's own Preset list at the top, pick "Fallout 4 - Human - 3rd - Paired Lead" for the lead's export and "Fallout 4 - Human - 3rd - Paired Partner" for the partner's. Each selects the game joints and sets the paired options for that export. For an imported pair you are not re-placing, "Fallout 4 - Human - 3rd" is enough.

The same choices exist as presets inside the Fallout 4 settings window. Which one to use there:

| Situation | Preset | What is written |
| --- | --- | --- |
| An imported pair, edited or not | Any ordinary preset, such as "Vanilla 3rd person" | The clip keeps the offset it was imported with. An untouched clip comes back the same. |
| A new clip for the lead | "Paired clip, lead actor (3rd person)" | The offset is taken from the scene. The Root track keeps its own values. |
| A new clip for the partner | "Paired clip, partner or victim (3rd person)" | The offset is taken from the scene. Root is moved to the origin on the first frame, as vanilla partners have it. |

"Taken from the scene" means the exporter works out the offset that puts the clip's Root where the rig's Root stands on the first frame. So what you see in the viewport on the first frame is what the game aims for. Run on an imported vanilla pair, both paired presets write the vanilla offsets back.

### What reaches the game

The game does not read the offset from the `.hkx` file while it runs. It reads a copy from one text file, `Meshes\AnimTextData\SyncAnimData\ResolvedSyncAnimData.txt`, which lists every paired animation in the game by its sync event name.

- **Replacing a vanilla pair's motion** works with the files alone, because the text file already has that pair's entry. Keep the offsets as they were: use an ordinary preset on the imported pair.
- **Changing where the partner stands** changes the offset in your `.hkx`, but the game keeps using the old numbers from the text file. The toolkit does not write that file yet.
- **A brand new pair** also needs a new sync event in the behavior graph and a new entry in the text file. Both are outside what the toolkit does today.

The game also eases the two actors into place over the first half second, so the first frames in game can differ from the first frame in Maya.

### Check the result

- **In Maya:** scrub the scene. The two rigs play their clips together.
- **In the FO4 Animation Previewer:** select either half of a pair and the other half plays on a second actor ("Partner" under the timeline). It places both actors by their offsets, as the game does.

On the vanilla front choke, Maya and the previewer agree: the two Roots start 86.23 units apart, and the lead's hands come within about 6 units of the victim's neck.

### Limits

- **Power armor clips go onto the power armor rig only.** The importer takes a power armor clip (third person, 110 bones, or first person, 94 bones) when the rig under Working on is the power armor rig, and refuses it on the human rig. A human third person clip is refused on the armor: use the power armor retarget. The armor's lead clip of a pair imports onto a power armor rig beside the human rig.
- **Power armor first person on the armor rig is not what the game shows.** The game's first person armor skeleton has human bone lengths; the rig has the armor's. The import keeps the clip's rotations and free translations, and an export writes the first person skeleton's lengths, so an untouched clip comes back as it was, but in the scene the arms are longer than in the game. `L_RibHelper` and `R_RibHelper` have no joint on the armor rig and are written at their reference pose.
- **Upper arm twist bones on the armor rig** follow their twist angle exactly and can be up to about 1 degree off in direction on a strongly twisted arm (2.5 at most): the rig's twist rings turn about the line from shoulder to elbow, which on the armor skeleton is 1.23 degrees off the bone's own axis.
- **The paired presets are for third person.** No first person paired preset exists yet.
- **`ResolvedSyncAnimData.txt` is not written**, as described above.

## How to add a tool

A tool is one `.py` file in `f4_toolkit\tools\`. The toolkit finds it by itself. Press Reload and it appears. A tool that fails to import, or fails to build its panel, is shown greyed out or with its error, and the rest of the toolkit keeps working.

```python
"""Counts the keys on the selected controls."""
import maya.cmds as cmds
from .. import common
from ..common import QtWidgets

TOOL = {"name": "Key counter", "category": "Animation", "tooltip": "Count the keys on the selected controls.", "order": 90}


class Panel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(Panel, self).__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        self.log = common.LogBox("Key counter")
        lay.addWidget(common.button("Count", self.count, "Count keys on the selection", "primary"))
        lay.addWidget(self.log)

    def count(self):
        self.log.say("%d keys" % (cmds.keyframe(cmds.ls(selection=True), query=True, keyframeCount=True) or 0))


def create_widget(parent):
    return Panel(parent)
```

Rules:

- `TOOL` needs `name`.
- Define `create_widget(parent)` for a panel, or `launch()` for a tool with its own window.
- A `refresh()` method is called each time the page is shown and when the Working on target changes.
- `common.require_rig()` is the rig to act on. It raises with the sentence to show when there is none (no rig, or several and none chosen), so **never pick a rig yourself**.
- Give fixed sizes through `common.sized()` and `common.px()` so they follow the text size.
- Mark the first control and the run row with `common.pin(panel, top=[...], bottom=[...])`.
- Switch a control that only applies sometimes with `common.depends(widget, on, why)`.
- **Do nothing at import time except define things**: no hooks, no script jobs, no plugins.

## When something goes wrong

| What you see | Likely cause |
|---|---|
| A tool button is grey with "Could not load" | The tool file has an error. The tooltip and the script editor show it. |
| "No rig in this scene" in Rig utilities | The scene has no node named `Main`. Open or reference the rig. |
| The space switcher lists nothing | The rig has no `fo4RigInfo.spaceSwitch`. |
| "Not reproduced" in the import result | A bone the clip animates has no control path. The import still ran; the line names the bone and the reason. |
| Batch clips missing in the exporter | The exporter window was open during the batch. Close and reopen it. |
| "This clip is additive ... nothing was imported" | "Key the stored differences" was picked for a rig. Use "Show on a base pose", or import onto the bare skeleton. |
| The import asks "First or third person?" | Path and content disagree or say little. Pick the skeleton, or set it before the import. |
| A space switch says NOT KEPT IN PLACE | A channel of the control is locked or limited. Undo, unlock it and switch again. |
| The installer says REFUSED | A check failed before anything changed: a read-only file, an edited patch region, a missing shelf file. The message names it. |
| Exporter panel: "Not ready" | Run the installer, see the command the panel shows. |
