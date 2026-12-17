# Release dependencies

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

What a release of the Fallout 4 tools for Maya contains, and what the person who installs it brings. Written on 2026-11-14 in the integration pass and brought up to date in the clean-up pass of 2026-11-15; the packaging itself comes later.

## What the release contains

Everything below sits in `hax_fo4\`, so one zip of that folder plus the rig scenes is the release.

| Part | Path | What it is |
|---|---|---|
| Maya package | `maya_fo4\` | importer, exporter process, sampler, annotations, space switch, FK/IK match, rig utilities, weapon and prop tools, mocap helpers, the user locations (`user_paths.py`) |
| Package data | `maya_fo4\data\` | skeleton tables (`skeleton_3rd.json`, `skeleton_1st.json`), the AdvancedSkeleton control map, export presets, space switch extras, annotation vocabulary, rules and parameter lists, weapon poses, the weapon catalogue with its thumbnails (`data\weapons\`) |
| Shipped weapon textures | `maya_fo4\data\weapons\textures\` | the materials and textures of the 100 catalogue weapons, every part included, so the browser shows textures without a game install. **1.3 GB.** *Details below the table.* |
| Mocap data | `maya_fo4\mocap\data\` | mapping presets and the rest pose table of the UE5 mannequin |
| HKX library | `fo4hkx\` | reads and writes the files; standard library only |
| Power armor package | `maya_fo4_pa\` | power armor retarget, with the four vanilla skeletons in `maya_fo4_pa\data\` (human and power armor, third and first person: every field of the game's `skeleton.hkx`, rebuilt byte for byte) |
| Toolkit | `f4_toolkit\` | the window, its tools, the icon, `INSTALL_F4_TOOLKIT.mel` |
| Export process | `Process\ExportProcess_Fallout4.py` | the file the Hax Game Exporter loads |
| Exporter patch | `patches\apply_hax_patch.py`, `hax_exporter_fo4_hook.diff` | the reversible per-clip hook and the approved selection fix |
| Installer | `install_fo4_tools.py` | install, uninstall, status; journalled on disk, options `--rig`, `--no-rig`, `--maya-env`, `--textures copy, in-place, skip` |
| Rig folder helper | `maya_fo4\fo4rig_root.py` | a copy of the rig's `tools\fo4rig_root.py` (same bytes; a test compares them), so the toolkit can set and repair `FO4RIG_ROOT` without the rig's tools folder |
| Guides | `docs\` | toolkit, exporter, weapons, mocap guides and this file |

**Shipped weapon textures.** `materials.ship_catalogue_textures()` makes them (see below). On 2026-11-15 they took 1,328 MB (1.3 GB):

- 410 material files.
- 1,095 DDS files, no larger than 1024 pixels.
- 402 PNG conversions.
- `index.json`.

What the installer does with them:

| Option | Result |
|---|---|
| Default | Copies them |
| `--textures in-place` | Leaves them in the release folder and records `weapon_textures_folder` |
| `--textures skip` | Leaves them out |

The rig is a separate part of the release: `FO4_Rig_Final.ma`, `FO4_AdvancedSkeleton_Rig.ma` with its `.manifest.json`, `FO4_Environment.ma`, the power armor equivalents, `FO4_BaseScene.ma`, and the rig's `tools\` folder (`fo4_rig_tools.py`, `fo4_selector.py` and the build scripts). The importer finds `fo4_rig_tools.py` in a `tools` folder beside or one level above the rig file, or where `FO4_RIG_TOOLS` points. The mocap panel finds it the same way from the rig in the scene (`user_paths.find_rig_tools`: the referenced rig file's folder, `fo4RigInfo.toolsFolder` when a rig records one, the open scene's folder, then the `rig_tools_folder` location), so it works when the rig is referenced from another folder. Without the tools, the twist wrap fix after an import or a mocap retarget is skipped (the tool says so) and the rig utility buttons that call it are greyed out with the reason.

Nothing the tools read at run time lies outside the package, the rig folder and the user's locations below. The installer copies the package into the user's Maya scripts folder and never needs the rig files. The shipped textures make every install 1.3 GB larger; the installer copies them with the rest of `maya_fo4`.

## Package forms

`python hax_fo4\package_forms.py list full|lite` lists a form's files and size from the project; `stage full|lite <folder>` copies them into an empty folder (no archive is built yet). Measured on 2026-11-15:

| Form | Files | Size | Weapon textures | What the user needs for textured weapons |
|---|---|---|---|---|
| Full | 2,354 | 1,427 MB | shipped (`maya_fo4\data\weapons\textures`, 1,328 MB) | nothing: works without a game install. The game files are still needed for weapon meshes (the package ships no NIFs) |
| Lite | 446 | 99 MB | none | the game files (`game_data_folder`, or extracted `texture_folders`), or one run of "Fetch all catalogue weapons" (writes about 1.3 GB into the toolkit data folder, then works offline) |

Both forms carry the rig scenes and the rig's own textures (`textures\` beside the rig files, about 50 MB: body, head parts, Pip-Boy, power armor), which the rig scenes reference. Installed (scripts folder only, rig not counted): Full 2,231 files, 1,335 MB; Lite 323 files, 7.2 MB. The weapon tools treat a missing or partial shipped folder as normal; `texture_source_order` (shipped first, game first, game only) picks the order.

What an install writes outside the package folder, and uninstall removes again: `hax_exporter_data\fo4_install_settings.json` (rig folder, and the texture folder for `--textures in-place`), one marked `FO4RIG_ROOT` line in `Maya.env` beside the scripts folder (the file is created when it does not exist, and removed again by uninstall in that case), and while a run is in progress `hax_exporter_data\fo4_install_journal.jsonl` and `hax_exporter_data\fo4_staging_<time>_<process id>\`.

## What the user supplies

| Need | Why | Without it |
|---|---|---|
| Maya 2025 | the tools are written for it | nothing runs |
| Python modules | none beyond Maya 2025's own (PySide6, OpenMaya); `numpy`, which mayapy ships, only speeds up texture decoding and is optional | nothing is missing |
| The Hax Game Exporter (`HaxGameExporter.py`, `hax_exporter_data\`) | the user's own exporter; the Fallout 4 process runs inside it and the patch adds its per-clip hook | no HKX export; the importer and the toolkit work |
| AdvancedSkeleton | not shipped; needed for its own tools (rebuild from the fit scene, MoCap Matcher, the mirror and dynamics it wraps) | the rig plays, imports and exports without it; the mocap panel says it was not found |
| Fallout 4 game files | meshes and textures for the weapon browser, the props and the weapon builder; animations to import | see below |

The exporter can live anywhere and be another version: the installer takes the scripts folder as an argument (`--scripts`) or uses the running Maya's own when started from the MEL file, checks the patch anchors in both exporter files first, and refuses with exit code 2 and no change when they do not match. It runs from whatever folder the release was unzipped to (every path is taken relative to `install_fo4_tools.py`) and for any Windows user (the default shelf file and data folder come from the scripts folder and Maya's own user folder).

## User locations and the settings file

Every place on the user's machine that the tools read from is a location in one settings file, never a path in the code (`maya_fo4\user_paths.py`):

- File: `settings.json` in the toolkit data folder. The data folder is `FO4_TOOLKIT_DATA` when set, else the folder picked in the Weapon builder (option variable `fo4ToolkitDataFolder`), else `<Maya user folder>\fo4_toolkit`, which is `Documents\maya\fo4_toolkit` unless `MAYA_APP_DIR` moves Maya's user folder. The same folder holds the user weapon library (`weapon_library\`), the texture cache (`texcache\`) and saved mocap mappings (`mocap_mappings\`). It is outside the installed package, so no install, reinstall or uninstall touches it.
- Edit it with "Locations" in the Weapon browser, the Weapon builder, Props and the Mocap retarget panel, from a script with `user_paths.set_location(name, value)`, or by hand. `python -m maya_fo4.user_paths` prints every location and where it came from.

| Location | Holds | Detected from | Environment override |
|---|---|---|---|
| `game_data_folder` | the Fallout 4 `Data` folder (with `Fallout4.esm` and the `.ba2` archives) | the Bethesda registry key, the GOG registry key, every Steam library in `libraryfolders.vdf`, the game folder of each Mod Organizer 2 install registered for Fallout 4 | `FO4_GAME_DATA` |
| `mesh_folders` | folders of extracted meshes | top-level folders of each fixed drive whose name holds "Fallout 4", "Fallout4" or "FO4" and that hold `Meshes\Weapons` (directly or under `Data\`) | `FO4_MESH_SOURCES` (folders and `.ba2` files, `;` separated) |
| `texture_folders` | folders of extracted materials and textures | the same drive folders, when they hold `Materials` or `Textures` | `FO4_TEXTURE_SOURCES` |
| `archives` | more `.ba2` archives | nothing | `FO4_ARCHIVES` |
| `mod_folders` | mod folders for prop meshes | Immersive Animation Framework and its chem add-on in the mods folder of a Mod Organizer 2 install | `FO4_MOD_FOLDERS` |
| `animation_folder` | extracted vanilla animations (holds `Meshes\Actors`), used by the power armor validation | the same drive folders, when they hold `Meshes\Actors\Character\Animations` | `FO4_ANIMATION_DATA` |
| `advanced_skeleton_mel` | `AdvancedSkeleton.mel` | where Maya sourced AdvancedSkeleton from when it is loaded (`whatIs`), Maya's script path, the user's Maya scripts folders, the `source "...AdvancedSkeleton.mel"` line of the shelf button AdvancedSkeleton's installer makes | `FO4_AS_MEL` |
| `rig_tools_folder` | the rig's `tools` folder, only when it is not beside the rig file; unset, `<rig_folder>\tools` is tried | nothing (found from the rig) | `FO4_RIG_TOOLS` |
| `rig_folder` | the FO4 rig folder (`FO4_AdvancedSkeleton_Rig.ma`): the value of `FO4RIG_ROOT` that rig 1.3.0 scenes reference their rig through | the installer's `fo4_install_settings.json`, else the release layout (the folder that holds `hax_fo4`); found each time, not written into the file | `FO4RIG_ROOT` |
| `weapon_textures_folder` | the shipped weapon textures | the installer's `fo4_install_settings.json` (`--textures in-place`), else the package's own `data\weapons\textures`; found each time | `FO4_WEAPON_TEXTURES` |
| `texture_source_order` | where the weapon tools read materials and textures first: `shipped_first` (default), `game_first`, `game_only`; a combo box in Locations, which also shows the texture cache size and has "Clear texture cache" | the default | `FO4_TEXTURE_SOURCE_ORDER` |

Textures fetched with the weapon browser's Fetch buttons go to `weapon_textures` in the toolkit data folder and count as shipped textures.

Detection runs once per location. What it finds is written into the file (and listed under `detected`), so the user sees it and can change it; a location the user clears stays empty until "Detect again". `FO4_NO_DETECT=1` turns detection off. When a location a tool needs is missing, its panel says so in one line, with the setting name and the file it goes into: the browser and Props when neither the game folder nor a mesh folder exists, the builder for base game parts, the mocap panel for AdvancedSkeleton and the rig's tools.

On the development machine detection found every location with no setup (the game through the registry, the extracted folders by their drive folder names, the Mod Organizer 2 mod folders, AdvancedSkeleton from its shelf button). The first run in the user's Maya writes what it finds into `Documents\maya\fo4_toolkit\settings.json`; the tests point `FO4_TOOLKIT_DATA` or `MAYA_APP_DIR` at a folder under `work\` instead.

### Features that need game files

| Feature | Needs | Without it |
|---|---|---|
| HKX importer, exporter, space switch, FK/IK, annotations | the `.hkx` files you work on | nothing else is needed; the skeleton tables are in the package |
| Weapon browser: picture grid, part lists, weapon poses | nothing (catalogue and thumbnails are in the package) | works |
| Weapon browser: putting a mesh on the rig | the game's meshes, extracted (`mesh_folders`) or in the game's `.ba2` archives (`game_data_folder`) | the import of a weapon mesh stops with a message naming the mesh it looked for, and the panel says which location to set |
| Textures on the built-in weapons | nothing: the shipped textures | works; a texture the shipped copy lacks comes from the game files |
| Textures on user weapons, props and rig meshes | the game's materials and textures, in folders or archives, and the mod's own | the meshes show grey and the log lists the missing files |
| Props | the prop meshes (game or mod; `mod_folders`, "Prop sources") | as for weapon meshes |
| Weapon builder | the mod's weapon NIFs, optionally its plugin | nothing to build from |
| Annotation names from a plugin | the plugin file (`fo4AnnotationPlugins`) | a mod's own sound and object names are hints instead of being known |
| Power armor retarget and export | nothing beyond the clip (the skeletons are in `maya_fo4_pa\data\`) | works |

## Caches and temporary files

- Texture cache: `<toolkit data folder>\texcache`, by default `Documents\maya\fo4_toolkit\texcache`, under the user profile (`FO4_TEXTURE_CACHE` moves it). Converted textures of user weapons, props, rig meshes, and of built-in weapons when the shipped copy lacks a texture or the texture size is above 1024. Safe to delete ("Clear texture cache").
- Weapon builder pictures are rendered to `%TEMP%\fo4_weapon_thumb.png` and then copied into the library.
- `ship_catalogue_textures` converts in a temporary folder under `%TEMP%` and deletes it.
- Saved mocap mappings: `<toolkit data folder>\mocap_mappings`. An older version saved them inside the package (`maya_fo4\mocap\data\user\`); those are still read.

## Shipped textures: how they are made and used

`materials.ship_catalogue_textures(out=None, max_size=1024, weapons=None, all_parts=True, clean=False)` reads the game files through the user's locations, collects every NIF the browser can put on the rig for the catalogue weapons (receivers of both views, default parts, every candidate part, each with its first person model: 1,051 NIFs), and writes into `maya_fo4\data\weapons\textures\`: the material files, each texture as a DDS starting at the first mip no larger than `max_size`, the conversions the browser would make for that size (normal maps, cut-outs, palette colors, formats Maya does not read) as PNG, and `index.json`, whose keys hold game paths only. At run time `asset_library()` searches the folder after the user's loose folders and before the archives, so the shipped copy wins over the game archives and a texture it lacks comes from the game files; `prepare_texture()` takes a shipped conversion from the index, so a built-in weapon converts and caches nothing. The run on 2026-11-15 took 47 s: 1,051 NIFs, 0 missing, 410 materials, 1,095 textures (the textures of glass and effect shapes included, so an import without a game install reports nothing missing), 402 conversions, 1,328 MB, 0 missing files, 0 errors.

The export campaign (`tests_export`) leaves this folder out of its snapshots.

## What the exporter would need for the power armor skeleton

Done on 2026-11-19 (see DEVELOPMENT_STATUS.md, "power armor clips on the power armor rig"): `skeleton_data` has the kinds `pa3rd` and `pa1st`, `scene.find_game_skeleton` gives them on the power armor rig, and the importer, sampler and exporter take them. The list below is kept as the plan it was.

The exporter (`maya_fo4.exporter`, `sampling`, `scene`, `skeleton_data`) knows two skeletons, the human third person (95 bones) and first person (94 bones). Power armor clips go out through `maya_fo4_pa.retarget.export_hkx` today. The first person power armor skeleton is the human first person file byte for byte (same SHA-256 as `meshes\actors\character\_1stperson\characterassets\skeleton.hkx`), so first person power armor clips can already use the exporter's `1st` skeleton. For the third person power armor skeleton a later pass would add:

1. Skeleton data. `skeleton_data` reads `data\skeleton_<kind>.json` with `name`, `bones`, `parents`, `reference_pose` and accepts only `"3rd"` and `"1st"`. Add a kind, for example `"pa"`, with `data\skeleton_pa.json`: 110 bones from `meshes\actors\powerarmor\characterassets\skeleton.hkx`. `maya_fo4_pa\data\skeleton_pa_3rd.json` already holds every field of that file (names, parents, reference pose, locks, float slots, partitions, the stored fourth floats) and can be copied or read.
2. Choosing the skeleton. `scene.find_game_skeleton` decides third or first person by the joint with `fo4HkxIndex` 94 (CamTarget); `skeleton_data.guess_kind` and `guess_kind_detail` by index 94 and the path. Power armor needs its own rule: the rig's `fo4RigInfo.skeleton` is `"PowerArmor"` and `fo4RigInfo.exportJoints` lists 110 joints; for a file, 110 tracks or bone indices above 94, or `\powerarmor\` in the path. The exporter's `skeleton` setting would take `"pa"`, and `sampling.sample_clip`'s `skeleton` argument with it.
3. Track order and binding. Tracks in skeleton bone order, track `i` bound to bone `i` (identity binding, as for the vanilla power armor clips), 110 tracks for a full clip; a partial clip lists bone names of the power armor skeleton. `sampling` maps joints by `fo4HkxIndex` and checks the name against `skel.bones[i]` only for the third person kind; that check should run against the power armor table too.
4. Presets. `data\export_presets.json` has `vanilla_3rd` and `vanilla_1st`. Add `vanilla_pa_3rd` matching what `export_hkx` writes now: spline, THREECOMP40, the vanilla tolerances, Extract Motion from Root (forward Y, up Z, one sample per frame), container `Merged Animation Container` with Resource Data. `fo4hkx.presets.Vanilla3rdPerson` is the library preset `export_hkx` uses.
5. Human only rules to skip or port for power armor: the weapon IK target bake and its suggestion (`ik_bake_choice`, `ik_bake_suggestion`, they read the human third person table), the weapon part warnings tied to `Main.weaponRest`, the locked rest translations (`lockedTranslationSource` reads the human reference pose), the annotation validation that assumes the human tracks, and the first person neck test in `guess_kind_detail`.
6. Import records. `import_record` stores `trackBones`; for a power armor clip they are power armor names, so the partial export check in `resolve_settings` needs the power armor table to decide "all bones".

`maya_fo4_pa.retarget.export_hkx` takes its skeleton from the package (`skeletons.hkx_skeleton("pa")`) and needs nothing from the game, the project or the rig's tools folder; the relocation check exports a power armor clip from a copy with the project folder blocked.

## Machine paths left in other lanes' files

A search of `hax_fo4\` (tests and the shipped textures left out) for drive letters, user profile paths and `sys.path` edits on 2026-11-15, after the clean-up pass, finds these in files outside the clean-up lane:

- `build_tools\weapons\*.py`: developer scripts that rebuild package data, with defaults that name folders of the development machine. Not used at run time, and left out of both package forms (`package_forms.py`), as are the data build scripts `maya_fo4\data\build_*.py` and the rig's build, check and test scripts in `tools\`.
- `maya_fo4\data\weapons\catalogue.json`: the `sources` and `study` fields record the folders the generator read (provenance only; no code reads them).
- `maya_fo4\batch_import.py`: a `D:\anims\reloads` example in the docstring.
- `sys.path` inserts that are part of how the package is found (`f4_toolkit\common.py`, `tools\pa_retarget.py`, `tools\exporter_launcher.py`, `Process\ExportProcess_Fallout4.py`, `install_fo4_tools.py`, `window.py`, `INSTALL_F4_TOOLKIT.mel`): they add the installed package folder or the user's scripts folder, computed at run time, never a fixed path.

In the clean-up lane's files every fixed path is gone: `weapon_assembly.py` (game folder and mod list fallbacks, the `D:` mesh source and the project's `work\weapon_tools\dlc`), `materials.py` (the `D:` material and texture sources), `prop_attach.py` (mesh folders filtered by folder name), `nif_reader.py`, `weapon_builder.py` and `weapon_library.py` (paths in docstrings), `mocap\matcher.py` (the AdvancedSkeleton path and the `sys.path` insert of the project's `tools` folder), `mocap\data\ue5_mannequin_rest.json` (a source path in a comment field), `maya_fo4_pa` (`sys.path` lines in docstrings, the vanilla animation folder, the project's `work\vanilla_hkx` skeletons, and an import of `fo4names` from the rig's tools folder, now vendored as `skeletons.maya_safe_name`). The tests still name this machine's test data (clips on `D:`, mods on `F:`, the mocap folder on `E:`); they are not part of the run time. Every test writes its results, sandboxes and exports under the folder that `FO4_TEST_OUT` names (default: the project's `work` folder, as before), so a run from a copy, or a second run beside the first, does not overwrite the live results. The inputs (rig copies, base scenes) are still read from `work`. `test_mocap_core.py` skips the checks whose mocap files are missing instead of failing.

## Check

`hax_fo4\tests\test_f4_toolkit_relocated.py` copies `hax_fo4`, the base scene and a rig with its `tools` folder to a folder outside the project, then in mayapy blocks every file open and folder listing under the project folder (a Python audit hook; Maya's user folder `MAYA_APP_DIR` is allowed) and imports every module, runs the library's quick suite, imports and exports a clip, installs and uninstalls the copy into a sandbox, and (clean-up pass) checks that the settings file is outside the package, that with the game folders pointed at an empty folder a vanilla weapon imported textured onto a rig referenced from another folder takes every texture from the copy's shipped textures, that the rig's tools are found from the referenced rig's folder, and that the power armor retarget exports a 110 track clip from the copy. Results: `docs\research\10_f4_toolkit_report.md`, section "Integration pass", and the clean-up pass numbers in the coordinator's record.
