# Deployment

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

How to install the Fallout 4 tools into your own Maya 2025, check them, and take them out again. Rehearsed on 2026-11-15 on a fresh copy of your real `Documents\maya\2025` folder (scripts folder, `Maya.env`, shelf folder) under `work\deploy_rehearsal\`, against the promoted rig 2.1.0 and power armor 2.1.0-pa; your real folder was not touched.

Rig 2.2.2 (and 2.2.2-pa): the IK hands also have a `Weapon` space. The HKX importer's "Hands in IK follow the weapon" and the Space switcher's "Weapon drives the hands" / "Hands drive the weapon" use it; on older rigs both stay hidden. Scenes made on 2.2.0 or 2.2.1 need no conversion. See the toolkit guide, "Hands in IK follow the weapon" and "Weapon and hands".

Rig 2.2.0 (and 2.2.0-pa): the IK hand and foot controls have a `space` (hands COG by default, also World and the other hand; feet World, also COG) instead of AdvancedSkeleton's follow attributes, and `View_M.camTargetControl` shows or hides the Cam Target control. Scenes animated before 2.2.0 need the spaces converted too: the toolkit's "Convert scene to this rig" runs every conversion the rig says is needed, axes first, then spaces. See the toolkit guide, "IK spaces".

Rig 2.1.0: every control turns about its game joint's axes, and the IK and IKExtra controls are now joints whose translate channels are world axes. Scenes animated on rig 1.4.0 or older, or on 2.0.0, need one conversion (Rig utilities, "Convert scene to this rig"). The toolkit offers it when the scene's recorded version needs it, asks which rig the animation was made on when that is not recorded, and never converts a scene already on 2.1.0. The toolkit runs the rig's AS Mirror fix when AdvancedSkeleton is loaded, so AS's own Mirror is right on FO4 rigs; Mirror pose in Rig utilities does the same. See the toolkit guide, "Control axes".

What else changed with the A11 fixes: moving `Master_M` no longer changes an exported clip of any kind (additive clips included); a clip whose Root starts turned exports right; a damaged import record is ignored with a warning instead of stopping the export; a scaled `Master_M` or `Main` is refused; Reload no longer piles up scene-open jobs.

What changed for you with rig 1.4.0: move `Master_M` (the outer ring) to place a character with its root; `Main` now offsets the body over a fixed root. The final scene opens with arms and legs in IK. Rig utilities has Outfit, Hair colour, "Show the AnimObject controls", "Reset to rig defaults" and "AS Control Panel".

## Reinstall over an installed toolkit

The same install command installs a new version over the one you have, and Maya may stay open. If Maya has the toolkit loaded, the installer waits for a running import or export, leaves the shelf file alone (the toolkit adds a missing button to the open shelf), and the toolkit then shows "The toolkit was updated to ... Reload to use it." Press Reload in that note: after an update, the shelf button or Reload loads the new version. One case needs a restart instead: an install that changed the exporter's patched files while Maya has the exporter loaded, and the note says so when it happens. A Maya that loaded a toolkit from before live updates (before 2026-11-17) shows no note, and its shelf button keeps opening the old toolkit. Press the toolkit's Reload button twice, or restart Maya: the first press loads the new Reload, and the second reloads everything. Later updates offer Reload themselves. Settings has "Update the toolkit from the project folder", which does the same from inside Maya. Uninstall still needs Maya closed. Your settings stay (the toolkit data folder with `settings.json`, the text size, the folders under Locations, your weapon library and texture cache, which live outside the installed tools); the installer moves the old files aside into `scripts\hax_exporter_data\fo4_backups\<date>_<time>\` and keeps the exporter hook and the `Maya.env` and shelf lines as they are. Rehearsed on a copy of your installed folder (`work\deploy_rehearsal\reinstall_rehearsal.py`): reinstall exit 0, every installed toolkit and `maya_fo4` file equal to the release's (294 compared), and an uninstall with `--purge-backups` afterwards gave back the folder as it was before the first deployment, 336 files byte for byte.

## Before you start

- For a first install, close Maya: the installer adds the shelf button to `shelf_Custom.mel` and `FO4RIG_ROOT` to `Maya.env`, and Maya reads both only at start (and writes its shelves when it exits). Updates can run with Maya open (see "Reinstall over an installed toolkit").
- The rig folder stays where it is: `<toolkit folder>` (it holds `FO4_AdvancedSkeleton_Rig.ma`, the final scenes, `textures\` and `tools\`). Scenes find the rig through `FO4RIG_ROOT`, which the install puts in `Maya.env`.
- The weapon textures stay in the release folder (`--textures in-place`), so 1.3 GB is not copied into Documents. Keep `<toolkit folder>\hax_fo4` on disk while you use the tools.

## Install

From a Command Prompt or PowerShell, with any Python 3:

```
python "<toolkit folder>\hax_fo4\install_fo4_tools.py" install --scripts "C:\Users\<you>\Documents\maya\2025\scripts" --rig "<toolkit folder>" --textures in-place
```

What it changes (everything else stays byte for byte as it is):

| Place | Change |
|---|---|
| `scripts\hax_exporter_data\fo4\` | new: `maya_fo4`, `fo4hkx`, `maya_fo4_pa`, `install_manifest.json` |
| `scripts\F4_Toolkit\f4_toolkit\` and `scripts\f4_toolkit_launcher.py` | new: the toolkit (with the guide window and its documents in `docs\`) and its launcher |
| `scripts\hax_exporter_data\Process\ExportProcess_Fallout4.py` | new: the Fallout 4 export process |
| `scripts\hax_exporter_data\fo4_install_settings.json` | new: the rig folder and the weapon texture folder |
| `scripts\HaxGameExporter.py`, `scripts\hax_exporter_data\Process\HaxExporterSettings.py` | patched (the per-clip hook and the approved selection fix) |
| `prefs\shelves\shelf_Custom.mel` | one F4Toolkit button added |
| `Maya.env` | two lines added: a marker comment and `FO4RIG_ROOT = <toolkit folder>` |

Expected size: 345 files, 8.1 MB in the scripts folder (Full form, textures in the release folder; the toolkit now carries the guide window's documents in `F4_Toolkit\f4_toolkit\docs\`). The installer prints "Installed form: full, textures in the release folder, 345 files, 8.1 MB." at the end; exit code 0 means done, 1 means a step failed and everything was undone, 2 means it refused before changing anything.

Backups it makes:

- `scripts\HaxGameExporter.py.bak_pre_fo4hook_<date>_<time>` and `scripts\hax_exporter_data\Process\HaxExporterSettings.py.bak_pre_fo4hook_<date>_<time>`: the two exporter files as they were.
- `scripts\hax_exporter_data\fo4_backups\<date>_<time>\`: `shelves\shelf_Custom.mel` and `maya_env\Maya.env` as they were.
- `scripts\hax_exporter_data\fo4_backups\fo4_ownership.json`: the list of what the installer made, used by `--purge-backups`.

## Check it

1. Start Maya. The shelf has an F4Toolkit button; press it.
2. In the toolkit, Scene setup, "New animation scene" with `<toolkit folder>\FO4_Rig_Final.ma`. Save the scene anywhere: the rig comes through `$FO4RIG_ROOT`.
3. HKX importer: import a vanilla clip onto the rig. Open the Hax Game Exporter from the toolkit, set the process to Fallout 4 and export the clip.
4. Rig utilities: the limbs show IK, Outfit shows Vault111 and Hair colour JetBlack. With AdvancedSkeleton loaded from your shelf, "AS Control Panel" opens its panel with the FO4 tabs.

The rehearsal did these steps in mayapy against the rehearsal copy and rig 2.1.0 (`work\deploy_rehearsal\rehearsal_results.json`, 14 of 14):
- `FO4RIG_ROOT` arrived from `Maya.env`; the toolkit and `maya_fo4` loaded from the installed scripts folder.
- `FO4_Rig_Final.ma` copied into an unrelated folder opened with its rig through `$FO4RIG_ROOT`: rig 2.1.0 with `Master_M`, arms and legs in IK, spine FK.
- `FO4_PA_Rig_Final.ma` copied into the same folder opened the power armor rig 2.1.0-pa through `$FO4RIG_ROOT`.
- IK foot `translateY` +10 moved the foot control +10 in world Y (`IKLeg_L` is a joint on 2.1.0).
- A scene animated and stamped on rig 2.0.0, whose reference then pointed at 2.1.0, was offered the conversion; the rig converted from 2.0.0 and the game joints kept their pose.
- The outfit switched to None through the toolkit and back to Vault111 through the rig's own `set_outfit`.
- With AdvancedSkeleton loaded, the toolkit's start ran the rig's AS Mirror fix and logged it (AS's `asMirror` wrapped).
- `walkforward.hkx` imported onto the rig and exported through the installed process (38 frames).
- `to_clipboard.hkx` (moves AnimObjectR1) switched the AnimObject controls from Hidden to Shown, with one line in the import summary.
- The patched `HaxGameExporter.py` imported, and the patched settings module registered the same non-Fallout process as your copy (Skyrim) plus Fallout 4.

## Uninstall

Close Maya, then:

```
python "<toolkit folder>\hax_fo4\install_fo4_tools.py" uninstall --scripts "C:\Users\<you>\Documents\maya\2025\scripts"
```

It reverts the two exporter files byte for byte, takes the shelf button and the two `Maya.env` lines out, and moves the installed files to `scripts\hax_exporter_data\fo4_backups\<date>_<time>_uninstalled\`. Add `--purge-backups` to delete every backup the installer made as well. In the rehearsal, install then uninstall with `--purge-backups` left every file the installer touches byte for byte as in the copy of your folder. A second rehearsal on a fresh copy, install then uninstall with `--purge-backups` without starting Maya in between, gave all 336 files and every folder back byte for byte. In the rehearsal with the Maya check the only differences were files Maya and Python themselves wrote while the check ran in that folder: the two `__pycache__` files of your exporter files (Python rebuilds them from the source on the next import) and the folders Maya makes at its first start with a new user folder (`prefs` with its subfolders, `presets` and `user.toolclips`).

If a run is interrupted (power cut, killed process), run the same command again: the installer finishes or undoes the interrupted run first and says which. If it refuses a journal it cannot trust, add `--discard-journal` after checking that nobody edited `scripts\hax_exporter_data\fo4_install_journal.jsonl`.

## Hashes of your files before deployment

Checked at the start and the end of the rehearsal; your real folder was not changed:

| File | SHA-256 |
|---|---|
| `scripts\HaxGameExporter.py` | `72ab6f203fc7e567c7f9937b03be0b8d6f4e544a002327029b02f31622058a3c` |
| `scripts\hax_exporter_data\Process\HaxExporterSettings.py` | `4e97ecf9da351b55de52d818d12ef3142021661e73b18ac9a7f5ec648307bbdf` |
| `Maya.env` (empty) | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
