# Start here

The F4 Toolkit is one window in Maya 2025 that holds the tools for animating Fallout 4 characters on the FO4 AdvancedSkeleton rig. Open it with the F4Toolkit shelf button. Its first page lists the tools by category; click one to open its panel, and "Back to the tools" to go back. The line under the title, "Working on", names the rig every tool acts on. The Hax Game Exporter stays its own window, and the toolkit opens it for you.

The other tabs of this window are the full guides. They are long and exact, written to be looked things up in, so use the search box at the top rather than reading them from the start.

## What you will do most

1. **Start a scene.** Scene setup, "New animation scene", opens a fresh scene with the rig, 30 fps and the camera set. Save it anywhere. See [Start a scene](F4_Toolkit_Guide.md#start-a-scene), and for which rig file to pick, [Which file to open](../../docs/rig/FO4_Rig_Guide.md#which-file-to-open).
2. **Bring in a vanilla clip.** The HKX importer puts a game `.hkx` onto the rig controls. "Exact copy of the clip" matches the game bones; "Animator friendly" gives you IK limbs that are easier to edit. See [HKX importer](F4_Toolkit_Guide.md#hkx-importer) and [Presets](F4_Toolkit_Guide.md#presets).
3. **Animate on the rig.** The rig guide lists every control and what it drives: [Body controls](../../docs/rig/FO4_Rig_Guide.md#body-controls-advancedskeleton), [FO4 controls](../../docs/rig/FO4_Rig_Guide.md#fo4-controls) and the [twist system](../../docs/rig/FO4_Rig_Guide.md#twist-system). To hand a weapon from one hand to the other without a pop, use the [Space switcher](F4_Toolkit_Guide.md#space-switcher). To switch a limb between FK and IK in place, use [Rig utilities](F4_Toolkit_Guide.md#rig-utilities).
4. **Add the game events.** Footsteps, reload and fire events are timeline bookmarks. The [Annotation editor](F4_Toolkit_Guide.md#annotation-editor) adds them, inserts typical sets and checks them before you export.
5. **Export to HKX.** Set the scene to the Fallout 4 process once, then export from the Hax Game Exporter. See [Select the process](FO4_Exporter_Guide.md#select-the-process) and [What happens on Export](FO4_Exporter_Guide.md#what-happens-on-export).

Weapons and props have their own guide: the [Weapon browser](F4_Toolkit_Weapons.md#weapon-browser) puts a game weapon in the rig's hand. Motion capture goes through [Mocap retarget](F4_Toolkit_Mocap.md#the-short-version). The power armor rig has its own [guide](../../docs/pa/FO4_PA_Rig_Guide.md#fo4-power-armor-rig-guide).

## How to use this guide

- Type in the search box (Ctrl+F). It searches every guide as you type, words in any order, also inside tables and code: a control name such as `Master_M`, an attribute such as `twistOffset`, or a button label such as "Convert scene".
- Press Enter or click a result to open its section. The words are marked in the text; F3 and Shift+F3, or the Next and Previous buttons, go to the next and previous one. Back returns to where you were before a link or a result. Esc clears the search.
- Tick "This guide only" to search the open tab alone.
- The contents on the left of each tab follow you as you scroll. Click a heading to jump there.
- Ctrl+plus and Ctrl+minus make the text of this window bigger or smaller, Ctrl+0 sets it back. The toolkit's own text size (Settings) applies here too.
- Links to another guide open its tab. Copy on a code block puts the code on the clipboard.
- Every panel of the toolkit has a "?" button in its title bar that opens this window at that panel's section.

## Where your settings are

- **Text size.** The toolkit's Settings button (at the bottom of the toolkit window) sets the size of all its text, this window included.
- **Locations.** Settings, "Locations...", holds the folders the tools read from: the game's Data folder, extracted meshes and textures, AdvancedSkeleton, the rig folder and the texture cache. See [Locations](F4_Toolkit_Weapons.md#locations).
- **The settings file.** Everything is kept in `settings.json` in the toolkit data folder, by default `Documents\maya\fo4_toolkit\settings.json`, outside the installed tools, so a reinstall keeps it. This window stores its last tab and section, its size and your recent searches there too.
- **Installing and removing the tools.** See [Install](Deployment.md#install) and [Uninstall](Deployment.md#uninstall).
