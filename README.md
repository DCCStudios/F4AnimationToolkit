# F4 Animation Toolkit

Fallout 4 character animation in Maya 2025: rigs for the human and for power armor, import and export of the game's `.hkx` animation files with no Havok tools, and a toolkit window that holds everything else.

Status: the tools pass their own tests in Maya and the files they write pass the checks of a separate previewer. Nothing has been verified in the running game yet.

## What you get

- **Two rigs**, built with AdvancedSkeleton: the human (third and first person, male and female, Vault 111 suit, hair) and power armor. Controls turn about the game bones' own axes, hands and feet switch between FK and IK, and weapons, props and the camera have their own controls.
- **HKX importer.** Any Fallout 4 animation onto the rig controls, as an exact copy or in an animator friendly form (IK, fewer keys). Events in the clip become timeline bookmarks.
- **HKX exporter.** Runs inside the Hax Game Exporter, which the installer fetches for you. Writes `.hkx` directly, with root motion, annotations, additive and paired clips.
- **Weapons and props.** A browser of the game's weapons with every attachment swappable on a control, a builder for mod weapons, and props for animation objects.
- **Paired animations.** Two or more rigs in one scene, placed as the game places the actors.
- **Mocap retarget, space switching, annotation editor, power armor retarget, HKX inspector**, and a searchable guide inside the toolkit.

## Requirements

- Windows and **Maya 2025**.
- **Fallout 4**, for the weapon and prop meshes and textures and for animations to import. The rigs, the importer and the exporter work without it. The toolkit looks for the game in the registry and in your Steam libraries; otherwise set the folder under Settings, Locations.
- An internet connection for the first install, to fetch the Hax Game Exporter (and AdvancedSkeleton, if you want it).
- Nothing else. No Python install, no Havok tools.

## Install

1. Download this repository (Code, Download ZIP, then unzip) or clone it. Put the folder where it can stay: the rig scenes are read from it.
2. Close Maya, then double click **`install.bat`**. Windows may ask whether to run a file that came from the internet; choose to run it.
3. Start Maya 2025 and press the **F4Toolkit** button. It is on the Custom shelf, or on a shelf named F4Toolkit if this is a Maya that had no shelves of its own yet.

That is all. If you would rather keep Maya open, drag **`INSTALL_IN_MAYA.mel`** into the viewport instead; it does the same and adds the shelf button at once. Do not run `install.bat` for the first install while Maya is open: Maya rewrites its shelf files when it closes, and the new button would be lost.

To update, replace the folder's contents (or `git pull`) and run `install.bat` again. Once the toolkit is installed this works while Maya is open: press Reload in the toolkit afterwards.

If the shelf button is missing, run this in Maya's Script Editor (Python tab):

```python
import f4_toolkit_launcher; f4_toolkit_launcher.launch()
```

### What the install does

- Copies the toolkit into Maya's user scripts folder (`Documents\maya\2025\scripts`). Every file it replaces is backed up first, and it installs everything or nothing.
- Fetches the current [Hax Game Exporter](https://github.com/DCCStudios/HaxGameExporter) into the `exporter` folder here, and copies it to the scripts folder if you have none.
- If you already have the exporter, yours is kept. The Fallout 4 process needs a per-clip step that current versions have; an older exporter gets it as a small, marked change to `HaxGameExporter.py` and `HaxExporterSettings.py`, each backed up beside itself first. One too old for that change has those two files replaced with the fetched ones, and yours are kept as `*.bak_pre_f4toolkit_*`. Your presets and other export processes are not touched.
- Adds the folder's location to `Maya.env` (`FO4RIG_ROOT`), so scenes find the rig wherever they are saved.
- Adds the F4Toolkit shelf button.

### Uninstall

Close Maya and double click `uninstall.bat`. It removes the toolkit, the Fallout 4 presets, the shelf button and the `Maya.env` entry, and takes the per-clip step out of the exporter's two files again (run the exporter's own installer if you want its original files back).

It leaves these in place, for you to delete if you want them gone:

- the Hax Game Exporter itself, in the scripts folder
- backups of what was removed, in `Documents\maya\2025\scripts\hax_exporter_data\fo4_backups`
- your toolkit settings, weapon library and texture cache, in `Documents\maya\fo4_toolkit`
- AdvancedSkeleton, if the toolkit downloaded it (about 100 MB in `Documents\maya\fo4_toolkit\AdvancedSkeleton_v6.945`), and its shelf buttons or shelf
- this folder and your scenes

## AdvancedSkeleton

The rigs are AdvancedSkeleton rigs. They play, import and export without AdvancedSkeleton installed. Its own tools need it: the picker and Selector, the Control Panel, Mirror, and the MoCap Matcher that the mocap retarget uses.

When the toolkit opens and finds no AdvancedSkeleton, it asks whether you already have it installed:

- **Yes, locate it.** Pick your `AdvancedSkeleton.mel`. The toolkit remembers it and offers to add any of its shelf buttons you don't have yet.
- **No, download it.** Choose where the shelf buttons go first: the current shelf, or a shelf of their own (named `AdvancedSkeleton` unless you type another name). The toolkit then downloads the version the rigs were built with (6.945, 47 MB) from its makers' site, [animationstudios.com.au](https://animationstudios.com.au), checks the file and unpacks it into `Documents\maya\fo4_toolkit`.

Either way you get the same five buttons AdvancedSkeleton's own installer makes: AdvancedSkeleton, Selector:biped, Selector:face, picker and panel (the Control Panel). Buttons already on a shelf are not added twice.

You can do this later from Settings in the toolkit. If AdvancedSkeleton is already set up but some of its buttons are missing, Settings has "Add the missing shelf buttons...".

AdvancedSkeleton is made by Animation Studios, not by this project, and is not included here. It is free for personal, educational and non-commercial use; commercial use needs a licence from its makers.

## First steps

1. In the toolkit, open **Scene setup** and press "Create the scene" under "New animation scene". This opens the rig with its environment at 30 fps.
2. Open **HKX importer**, choose an `.hkx` file from the game (for example from an extracted `Fallout4 - Animations.ba2`) and press Import.
3. Open **Weapon browser**, pick a weapon and press "Import the weapon".
4. Animate. Then press **Animation exporter**, tick your clip and export.

The **Guide** button at the bottom of the toolkit opens a searchable guide to every tool. The same documents are in `hax_fo4\docs` and `docs`.

## What is in this folder

| Path | What it is |
| --- | --- |
| `install.bat`, `uninstall.bat`, `INSTALL_IN_MAYA.mel`, `install.py` | The installer's front ends |
| `FO4_Rig_Final.ma`, `FO4_PA_Rig_Final.ma` | The scenes you start from, human and power armor |
| `FO4_AdvancedSkeleton_Rig.ma`, `FO4_PA_AdvancedSkeleton_Rig.ma`, `FO4_Environment.ma` | The rigs and the ground those scenes reference |
| `FO4_BaseScene.ma`, `FO4_PA_BaseScene.ma`, `FO4_Rig_Fit.ma`, `FO4_PA_Rig_Fit.ma` | The bare game skeletons and the AdvancedSkeleton fit scenes the rigs were built from |
| `textures\` | Body, head, outfit, Pip-Boy and power armor textures the rigs use |
| `tools\`, `as_selector\` | Scripts and pages the rigs load |
| `hax_fo4\` | The toolkit, the importer and exporter, the HKX library, the installer |
| `exporter_source.json` | Where the installer fetches the Hax Game Exporter from |
| `docs\`, `hax_fo4\docs\` | The guides |

Weapon textures are not in the repository (they are 1.3 GB). The weapon tools read them from your game files. The weapon browser's 200 small preview pictures are included.

## Known limits

- Not yet tested in the running game.
- A changed or new paired animation also needs its entry in the game's `ResolvedSyncAnimData.txt`, which the toolkit does not write.
- On the power armor rig, the upper arm twist bones can be up to about 2.5 degrees off in direction, and first person does not look like the game in the viewport (the game's first person power armor skeleton has human arm lengths).
- Maya 2025 on Windows only.

## Licence and credits

The toolkit's own code is under the licence in `LICENSE`.

These parts come from Fallout 4 and belong to Bethesda Softworks; you need the game to use them: the meshes inside the rig scenes, `textures\`, and the data under `hax_fo4\maya_fo4\data` that was read from the game (skeletons, the weapon catalogue and preview pictures, weapon rest poses).

The Hax Game Exporter has its own repository and licence. AdvancedSkeleton belongs to Animation Studios; its terms are in the `eula.txt` that comes with its download.
