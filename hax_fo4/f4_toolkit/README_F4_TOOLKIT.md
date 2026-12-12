# F4 Toolkit for Maya

One dockable window for the Fallout 4 animation tools on the FO4 AdvancedSkeleton rig. Maya 2025, Python 3, PySide6.

## Install

Drag `INSTALL_F4_TOOLKIT.mel` from this folder (in the project, `hax_fo4\f4_toolkit`) into Maya's viewport, or with Maya closed run:

```
python hax_fo4\install_fo4_tools.py install --scripts "C:\Users\<you>\Documents\maya\2025\scripts"
```

Then press the F4Toolkit shelf button, or run `import f4_toolkit_launcher; f4_toolkit_launcher.launch()`.

## Tools

| Tool | Category | What it does |
|---|---|---|
| HKX importer | Animation | Imports an .hkx onto the rig controls in FK or IK per limb, or onto the bare game skeleton |
| Space switcher | Animation | Changes a control's space on one frame or over a range and keeps its world motion |
| Annotation editor | Animation | Adds, edits and removes the game's events, stored as timeline bookmarks |
| Power armor retarget | Animation | Opens the retarget dialog of `maya_fo4_pa` when that package is installed |
| Rig utilities | Rig | Reset, FK/IK switch with match, body mesh, visibility and autotwist switches, selection helpers |
| Weapon setup | Rig | Sets the weapon part controls to the pose a clip of the weapon holds, with presets |
| Scene setup | Rig | New animation scene that references the rig, reload the rig reference |
| Animation exporter | Export | Opens the Hax Game Exporter and sets the scene to the Fallout 4 process |
| HKX inspector | Files | Shows what an .hkx holds and verifies it |

The full guide is `F4_Toolkit_Guide.md` (beside this file once installed, `hax_fo4\docs` in the project).

## Structure

```
f4_toolkit/
    __init__.py              show(), safe_launch(), reload_and_show()
    window.py                the window: home page from the registry, one page per tool
    registry.py              finds the tools
    common.py                Qt names, paths, saved state, small widgets, the style sheet
    tools/                   one file per tool
    INSTALL_F4_TOOLKIT.mel   drag and drop installer
    F4_Toolkit_Icon.png      shelf icon
```

The scene logic is not in this folder. It is in the `maya_fo4` package (`importer`, `space_switch`, `fkik`, `weapon_pose`, `annotations`, `rig_utils`), so every tool can also be called from a script.

## Adding a tool

Drop one `.py` file into `tools/` with a `TOOL` dict and either `create_widget(parent)` or `launch()`, then press Reload in the toolkit. The guide has a 20 line example. A broken tool file cannot stop the toolkit from opening.
