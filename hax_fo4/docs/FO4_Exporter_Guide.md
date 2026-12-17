# Fallout 4 export in Maya

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

For the animator. This covers the "Fallout 4" process of the Hax Game Exporter and how annotations reach the file. Maya 2025.

Import is not part of the exporter. The HKX importer, the annotation editor, the space switcher and the other animation tools are in the F4 Toolkit, see `F4_Toolkit_Guide.md`. The toolkit also has a button that opens this exporter and sets a scene to the Fallout 4 process.

Status on 2026-11-14: the tools pass their scripted tests and the FO4 Animation Previewer accepts every file they wrote. No file has been loaded in the running game yet. The exporter fixes of that day (sampling from the live rig, alignment by default, paired clips, checks before writing) and the integration pass (import records tied to the keys, additive clips on the rig, paired offsets kept, one annotation table) are described in `docs\research\15_exporter_fix_report.md`.

## Install

If you downloaded the toolkit's folder, close Maya and double click `install.bat` in it; you do not need the command below. By hand, close Maya, then run this with any Python 3:

```
python "<release folder>\hax_fo4\install_fo4_tools.py" install --scripts "C:\Users\<you>\Documents\maya\2025\scripts"
```

It copies the tools into `hax_exporter_data\fo4`, installs the F4 Toolkit with its shelf button, adds `ExportProcess_Fallout4.py` to the `Process` folder, and adds a small hook to `HaxGameExporter.py` and `HaxExporterSettings.py`. Every file it changes gets a backup first. `uninstall` with the same arguments puts the exporter files back byte for byte and moves the installed files to `hax_exporter_data\fo4_backups`. `F4_Toolkit_Guide.md` has the details and the drag and drop installer.

The hook does nothing unless the Fallout 4 process is selected. Default and Skyrim exports run as before, with one exception you approved: the patch makes the exporter create its settings node without changing the selection. Without it, an export in a scene that had no `haxExportProcessSettings` node yet created that node in the middle of the export, lost the joint selection and wrote an FBX with 0 joints; with it the FBX holds the selected joints (tested in GUI Maya on copies of your exporter files: 0 joints unpatched, 3 of 3 patched). Scenes that already had the node export exactly as before. Running the installer over an older version of the hook upgrades it in place. The patch is all or nothing: both exporter files are checked first (anchors, a patched region edited by hand, read-only flags), and either both change or neither does.

## Export

### Select the process

1. Open the Hax Game Exporter and press SETTINGS.
2. Pick "Fallout 4" in the Export Process list and press Save.
3. The exporter window now shows "Export Process: Fallout4".

Or use the F4 Toolkit: its "Animation exporter" button opens the exporter and sets the scene to the Fallout 4 process first when it is on another one.

The process and its settings are stored in the scene, not in your preferences. A new scene starts on "Default" and exports FBX only. If you get an FBX and no HKX, check the process first.

### The exporter's Preset list

The Preset list at the top of the Hax Game Exporter has six entries for Fallout 4. Each one selects the game joints of its skeleton and sets the exporter's own options the way the Fallout 4 process needs them ("Move To Origin" and "Rotation Offset" off, children not added).

| Preset | Joints | Also sets |
| --- | --- | --- |
| Fallout 4 - Human - 3rd | The 95 third person bones | Nothing else |
| Fallout 4 - Human - 1st | The 94 first person bones | Nothing else |
| Fallout 4 - Human - 3rd - Paired Lead | The 95 third person bones | Paired clip on, Root track kept as it is |
| Fallout 4 - Human - 3rd - Paired Partner | The 95 third person bones | Paired clip on, Root aligned to the origin |
| Fallout 4 - Power Armor - 3rd | The 110 power armor bones | Nothing else |
| Fallout 4 - Power Armor - 1st | 92 of the 94 first person bones (the power armor rig has no joint for `L_RibHelper` and `R_RibHelper`) | Nothing else |

- **Power armor exports work from the power armor rig**, third and first person. A vanilla power armor clip imported onto the rig and exported again comes back with the same tracks, frames, events and root motion. *Its limits are listed after this list.*
- **The two paired presets also change the Fallout 4 settings for that export.** They lay three settings over the scene's own (Paired clip, Align to Root, also Z). The Fallout 4 settings window keeps showing the scene's values; the export log says which preset set what. The link goes by the preset's name, so a copy saved under another name does not have it.
- **They have no export path.** Choose the path and save the preset from the exporter; it then remembers it. A later install leaves a preset you saved over alone.
- **With a namespaced rig**, pick the rig's namespace in the exporter's Namespace list as usual. The presets hold the joint names without one.

**Power armor limits.** There are three:

- **Twist bones.** The four upper arm twist bones can be up to about 2.5 degrees off in direction. The twist angle itself is right.
- **Rib helpers.** In first person the export writes the two rib helper bones at their rest pose, because the rig has no joints for them.
- **First person in the viewport.** First person on the power armor rig does not look like the game in the viewport. The game's first person power armor skeleton has human arm lengths.

For a new first person clip, set "Skeleton" to 1st person in the Fallout 4 settings, as on the human rig.

### What happens on Export

The exporter still writes an FBX for each clip, because that is how it is built. The Fallout 4 process does not read that FBX. While each clip is set up (its layers on, Maya switched to the clip's frame rate), the process reads the game skeleton's joints straight from the scene, frame by frame. After all clips are done it writes one `.hkx` per clip and checks it.

Nothing is baked and your rig is not touched. The joints are found through the `FO4_ExportJoints` set of the rig, or through the `fo4HkxIndex` attribute on the base scene's joints.

**The process always reads the character's own joints**, never a copy the exporter makes.

- **The exporter's copy is ignored.** With "Remove Namespaces" or a sequence clip, the exporter builds a temporary copy of the skeleton for its FBX. On the rig that copy is wrong, because its constraints fail on the joints whose translation the rig locks. The process samples the rig itself, and the log says when the copy (and so the FBX) differs from the rig.
- **A second read before writing.** The process finds the character's joints a second time, without the first lookup: every joint with `fo4HkxIndex` in the namespace, each checked against its `fo4HkxBoneName`, the skeleton.hkx bone list and `fo4RigInfo`. It reads them by full path on the first, middle and last frame of every range (and of every sequence member). If anything disagrees, it **refuses to write**.
- **Normal rig states pass this check.** For example: FK/IK blend half way, a space switch keyed in the clip, foot lock off, Main moved far and turned, a namespaced reference, two rigs.

### An imported clip comes back the same

When the F4 Toolkit imports a clip, it leaves a record on the character's game Root joint (`fo4ImportedClipInfo`): blend hint, track list, reference frame and its sample count, variant list, annotation time offset, rotation quantization, a paired clip's SyncAnimOffset, the base an additive clip was composed onto, the clip's own rate, and a fingerprint of the keys the import wrote. It marks each bookmark with the annotation track it came from.

At export the process compares the keys in the exported range with each record (one log line per clip always says which case it found and what it applied):

| Case | When | What "Auto" takes from the record |
|---|---|---|
| Untouched | Every control the import keyed still has the same keys | Everything: blend hint and additive base, tracks, reference frame (also the imported one written back unchanged), variants, binding, annotation offset, rotation quantization, the paired offset byte for byte, the clip's own rate and frame count |
| Edited | The same clip with changes: at least a quarter of those controls are unchanged, or the exported range differs a little from the imported one | The structural facts: blend hint and additive base, tracks, skeleton, variants, binding, annotation offset, rotation quantization, reference frame axes and sample count. The paired offset follows the clip's Root on the first frame |
| Unrelated | The keys there are something else now | Nothing; the clip is exported as a new clip, with a warning |
| None | No record near the range | Nothing; a warning when the character holds records but none describes the range |

**How fine the comparison is.** The fingerprint holds sums over the keys, compared with a relative tolerance of 1e-4.

- **Small moves read as untouched.** On a long curve, a single key moved by less than about 0.5 degree (or a few thousandths of a unit) still reads as untouched *(audit A10 measured it)*.
- **Your edit still reaches the file.** The case only decides which record facts are used: blend hint, track list, reference frame, paired offset. The process **always samples the exported pose from the scene**, so the edit itself is in the file.
- **Why the tolerance is this loose.** Exact sums break on harmless float noise after a time unit change or a save and reopen.
- **Partial cover warns.** A record applied to frames it does not cover exactly (a second imported clip keyed over part of the first) comes with a warning. The warning names the record, its range, its blend hint and its track count.

**Records from another rig build.** Control channel values mean another pose on another rig build *(rig 2.0.0 changes the control axes)*. So a record also carries two more fields:

- `rigVersion`: the rig version it was made on.
- `gamePose`: the pose of the game joints at five times of the clip. The exporter's own sampler reads it, with the `Master_M` placement taken out of Root.

The process uses them like this:

- **Another rig version.** The record is compared by that pose, within 0.001 units and 0.01 degrees per bone. The same pose reads as **untouched**, whatever the keys say.
- **The same rig version.** The pose also confirms an untouched match by keys. Keys left as they were on a rig that changed under them read as **edited**, and the log names the bones that moved.
- **Older records.** Records written before this have neither field and are compared by their keys as before.

**A bake of the same motion keeps the record.** That means Bake Simulation over the range, keys on every frame, every channel.

- The fingerprint also holds the pose at the clip's own sample times, and the static values of the channels the import did not key.
- A control whose keys changed but whose pose there did not counts as unchanged.
- A baked channel that holds its recorded static value (the fixed translation of Chest or Camera) does not count.
- The log says how many controls were keyed again.

**When a record is ignored**, the warning lists what it would have set (blend hint, track list, paired offset, skeleton) and the FO4 export setting for each.

**Keys you moved as a block are followed.** When the exported range has the record's length and the keys there match the record shifted, the record applies. The log says by how many frames the keys moved.

- **Time unit changes.** A change of the scene's time unit with "update animation" is followed too.
- **Overlapping imports.** An import that overlaps another imported clip no longer deletes that clip's record. Its keys decide.
- **Tested.** A stale record (keys cut, a new animation keyed over the range) is ignored and warned about. These all keep the right case: a time unit change from 30 to 60 fps, all keys shifted by 100 frames, undo and redo, save and reopen, two namespaced rigs, and an edited additive clip.

**An untouched clip comes back the same.** A clip you import and export without edits keeps its blend hint, tracks, reference frame, annotations on every track, event times and variant list, and pose data at float precision. *Tested on 27 vanilla clips, 3 paired pairs and your 11 kit clips.* A value you pick by hand always wins. Two small differences remain by design:

- Events stored out of time order (45 vanilla clips) come back sorted.
- A one frame sequence member exports as two frames, as the exporter's own FBX does.

**Additive clips.** On the rig, the importer composes the stored differences onto a base pose so you see a pose. With the animation kind on auto the export removes that same base again (the library's formula for the clip's blend hint) and writes differences with the clip's hint. An untouched additive clip comes back as it was, an edited one as the edited difference.

**Frame rates.** A clip the importer keyed at its own times (a rate Maya has no time unit for, or "keep the clip's timing") is sampled at its own frames and written at its own rate and frame count (1.5, 6, 28.8 and 300.43 fps tested). A rate outside 1 to 240 fps is accepted only when it is the imported clip's own rate.

**Which character.** The exporter's Namespace menu, else the namespace of the joint you selected as the export root, else the only character in the scene. Two rigs in one scene, referenced with or without a namespace, are fine; pick one of them. When the process cannot tell (several characters, no namespace picked, and the exporter handed over a copy) it stops with a message instead of guessing.

**Sequence clips.** Each member range is read from the live rig and the clips are joined as the exporter joins them. With "continuous root" on, the Root's translation of each later range is shifted so it carries on from where the previous range ended, with the previous range's last velocity. Rotation is not shifted. That is the same clip the exporter's own sequence copy would hold if its constraints worked.

Clip settings in the exporter work as usual: start, end, fps (30, 60, 120, 240), per clip layers, namespaces, sequences.

**Evaluation.** The process switches Maya to DG evaluation and turns cached playback off while it reads the scene, then puts both back. In serial and parallel evaluation the bones at the end of the hand chain (WEAPON, the weapon parts, AnimObjectL and R, PipboyBone) can evaluate wrong when arm and weapon move together; DG gives the same result whatever mode you work in.

Three exporter options are not used with the Fallout 4 process:

- "Bake from Constraints" is skipped, with a warning in the log. It keys every game joint and would destroy the constraints between the rig and the game skeleton.
- "Move To Origin" of the exporter: the process refuses to write the HKX while it is ticked. It puts a layer on the game Root and the HKX would come out wrong (up to 43.8 units and 26 degrees in the audit). Use "Align to Root at the first frame" in the Fallout 4 settings, and "Move to origin" there if you want it.
- "Rotation Offset" of the exporter: refused the same way. It rotates the game Root in Maya axes. "Align to Root at the first frame" removes the character's facing on the first frame; the root motion axes set the forward direction.

#### Placement, rig skeleton and turned clips

**`Master_M` and `Main` (rig 1.4.0 and later).** Move `Master_M` to place a character with its root. `Main` offsets the body over a fixed root.

- **`Master_M` is placement.** The exporter reads the placement at the clip's first frame and takes it out of the sampled Root track *(audit A11, defect 1)*. It does that before alignment, motion extraction or any additive step, for every clip kind: normal, additive with hint 1 or 2, paired, first and third person.
- **No Root track.** A clip without a Root track has nothing to take the placement out of. The exporter writes it as sampled.
- **A master that moves during the clip.** `Master_M` animation during the clip stays in Root as root motion. The export log says how far it travels from the first to the last frame.
- **Two spaces.** In Maya, `Master_M` +X becomes game -X in the reference frame, and `RootMotion_M` +X becomes game +X. The two controls hang in different spaces.
- **A `Main` offset** stays in the body tracks relative to Root (on an additive clip, in the body deltas). It never goes into Root or the reference frame.
- **Paired clips.** Place the partner with `Master_M`. SyncAnimOffset still follows it.

Measured with `Master_M` moved (50, 0, 30) and turned 45 degrees:

| | Result |
|---|---|
| Before the fix | The four additive test clips had Root 50 units and 45 degrees off, because additive clips skip alignment |
| Now | Normal and additive exports equal the export at rest |

**Scale is refused.** A scale that reaches the character is refused before anything is written. That covers:

- `Master_M` or `Main` scaled.
- Any group above the rig, above the game Root or `fo4_game_space` with a world scale other than 1, negative and non-uniform included. *Audit A12 N2: a group scaled 2 above `Master_M` wrote tracks 132 units off.*

The import, the mocap retarget and the power armor retarget refuse the same way.

**Sequences.** The exporter puts each member in the master's frame at its own first frame. A master moved or turned between members (to place each one in the scene) therefore does not become a jump. With "continuous root" the members then join end to start, as they do without a master. *Audit A12, N6: the review measured a 64.77 unit and 45 degree jump before.*

**Clips whose Root starts turned.** An imported clip whose Root starts turned keeps that first frame. Vanilla clips with Root at or near a half turn on frame 0 are like this. The exporter aligns to the imported first frame, not to the identity.

- **Components from the record.** An untouched or edited clip takes the reference frame components (front and back, right and left, up and down, turning) from its record. A turn or a vertical travel the source kept in Root stays in Root.
- **Only the twist moves.** The turn the reference frame takes is the twist about the up axis only, unwrapped across the clip. The rest of a tilted Root stays in the Root track.
- **Before these fixes.** Such a clip came out with Root half a turn off and its reference frame 256.85 units off *(audit A11, defect 6)*. An edited clip moved a Root sweep into the reference frame *(audit A12, N5)*.
- **One vanilla exception.** `holdingbaby\scared\to_normal.hkx` keeps 0.0199 rad of turn in a reference frame that is not an extraction of its own Root. It comes back with that split moved by 1.1 degrees. The pose the game plays (reference frame times Root) is the same.

**Missing bones and control joints are refused.**

- **A game bone with no joint.** The exporter refuses to write when a game bone of the skeleton has no joint: 95 bones in third person, 94 in first person, 110 on power armor. Before, it filled the bone with the reference pose and a warning *(audit A11, defect 2)*.
- **A custom skeleton** that deliberately lacks bones needs "Tracks: Only the bones listed below" with the bones it has.
- **A rig control with a bone's identity.** The exporter also refuses a joint that carries a bone's identity and is marked as a rig control: rig 2.1.0 `fo4ControlJoint`, or a member of the rig's own `ControlSet`, in a namespace at any depth.
- Both messages name the node.

### Settings, Clip tab

![The Clip tab.|560](images/export_settings_clip.png)

| Setting | What it does |
|---|---|
| Preset | Fills the compression, root motion and container fields for new clips. Any edit afterwards switches the list to Custom. |
| Skeleton | Auto: the imported clip's skeleton when the range comes from one; else 95 tracks when the scene has the CamTarget joint, 94 without it. Pick 1st person to export 94 tracks from a third person scene. |
| Animation kind | Auto (default) takes the imported clip's blend hint, or Normal for a new clip. Use the keyed kinds for an additive clip you imported and edited. |
| Align to Root at the first frame | On in every preset. Moves the whole clip so the Root joint sits at the origin, unrotated, on the first frame: X, Y and rotation, and Z with "also Z". |
| Move to origin | Subtracts the Root joint's first frame position from the Root track, after the alignment. |
| Paired clip | Auto (default): an imported paired clip keeps its "Resource Data" and "SyncAnimOffset" entries, and a new clip gets none. On writes this character's placement as the offset. Off writes none. |
| Bake WeaponIKTargetL from the left hand | Off by default in every preset. On: the track gets the left hand in Weapon space on every frame. Use it only for third person fire, reload and assembly clips. |
| Bake WeaponIKTargetLMirror from the right hand | Off by default. On: the right hand in Weapon space, mirrored (translation x negated, quaternion components swapped in pairs), as vanilla third person assembly poses hold it. |
| Write timeline bookmarks as annotations | See "Annotations" below. |
| Write bone names into the clip | Off by default. On: every track carries its bone's name inside the file, in full and partial clips. The game ignores the names and the animation is the same either way (a 95 track clip grows by 176 bytes). Open Animation Replacer's planned dynamic bones feature uses the names to match tracks to bones. |
| Tracks | Auto (default): an imported clip keeps its own track list, and a new clip gets every bone. Or "Every bone of the skeleton", or "Only the bones listed below". |

#### Preset

- **Vanilla presets.** "Vanilla 3rd person" and "Vanilla 1st person" match what the game ships.
- **Kit preset.** "F4AK kit" matches what the F4AK Havok preset produces for a new clip.
- **Imported clips keep their own.** Every preset leaves the fields that describe a clip on "Auto". The preset's values apply to new clips.

#### Animation kind

**Auto** (default) takes the imported clip's blend hint (keyed deltas for an additive clip), and Normal for a new clip. The other choices are Normal, or one of these additive kinds:

| Kind | What it stores | Blend hint |
|---|---|---|
| "Additive, first frame" | Every bone as its difference to frame 0 of the clip | 2 |
| "Additive, reference pose" | The difference to the skeleton's reference pose | 2 |
| "Additive, keyed deltas" | The scene's values as they are, as the stored differences | 2 |
| "Additive deprecated, keyed deltas" | The same as keyed deltas | 1 *(108 vanilla clips use it)* |

**Additive clips never carry travel.** With root motion on, they get the all zero reference frame vanilla additive clips have.

#### Align to Root at the first frame

Where the exporter puts Root on the first frame:

| Clip | Root goes to |
|---|---|
| Imported, and its record applies (untouched or edited) | The imported clip's own first frame |
| New, or its record does not apply | The origin |

- **Imported clips keep their start.** A paired lead keeps the constant it holds in Root. A clip that must start turned or moved (a turn, a cover walk that holds a half turn) keeps its facing and position.
- **Placement is removed.** Moving Root alike on every frame is a placement, and the exporter removes it, as for any clip. That is how a bare skeleton is put somewhere in the scene.
- **An edit of the motion is kept.** Moving Root (or `RootMotion_M`) on the first frame relative to the rest of the clip, by more than 0.02 units or 0.1 degrees, is an edit. The exporter writes the clip with Root as it is in the scene, and the log says so *(audit A12, N6)*. *An untouched import matches its record to about 1e-6, so the decision never depends on float noise.*
- **How the two are told apart.** The exporter uses the imported clip's own first and last frame, on an export of the imported range. A clip imported before this rule (no last frame in its record) treats both as a placement.
- **"also Z".** On in the vanilla presets, because the Blender pipeline removes the height too. Off in the F4AK kit presets, because the kit's Align Scene To Node uses position X and Y and rotation only *(`docs\research\02_havok_tools_2014_pipeline.md`)*.
- **The log states the offset it removed.** No vanilla clip keeps an offset there (0 of 450 checked), except the lead actor of some paired clips.
- **With the option off**, the export warns when Root is more than 0.001 units or 0.01 degrees from the origin on the first frame.
- **Order.** Root motion is extracted after the alignment. Keyed additive deltas are never aligned.

#### Paired clip

- **Auto, untouched.** The offset is written byte for byte. The Root track keeps what the source keeps there (a lead's constant).
- **Auto, edited.** The source's placement is kept and moved with the clip's Root on the first frame.
- **On.** The offset is the world placement of this character's Root joint on the first frame in this scene, in game axes, without scale. Export both actors from one scene where they stand as they should meet. Each gets its own offset.
- **With "Align to Root" on**, the offset holds the placement the alignment removed from the Root track.
- **The Root must be rigid.** Any scale above 1e-4 (uniform or not) or a mirror in the Root joint's world matrix stops the clip, with a message naming the scaled node. That applies to the game space, a group above the rig, and the Root itself.

#### Bake WeaponIKTargetL from the left hand

- **What vanilla holds.** Vanilla third person weapon fire, reload and assembly clips hold the left hand in Weapon space on this track. The game's left hand IK reads it.
- **It replaces the track.** On replaces whatever the track holds, so turn it on only for such clips.
- **The export suggests it** when a third person clip moves the weapon and the left hand while WeaponIKTargetL stays at its rest.

#### Tracks

- **Auto** keeps a partial clip or a 94 track third person clip as it is.
- **"Only the bones listed below"** writes the listed bones, in the order listed, with a matching binding. "Use selected joints" fills the list from the selection. Use the list for camera offsets and similar clips.
- **Root motion** is extracted only when the first written bone is Root.

### Settings, Compression tab

![The Compression tab.|560](images/export_settings_compression.png)

| Setting | What it does |
|---|---|
| Compression | Spline is what the game ships. Lossless stores every float as sampled: exact and three to four times larger. Bethesda ships lossless clips too, mostly first person additive ones. "Uncompressed, interleaved" stores every transform as sampled with no packing at all; use it to rule out compression when a clip looks wrong. |
| Rotation quantization | Auto (default in every preset): the imported clip's own, else the preset's value for a new clip. Or THREECOMP40, or THREECOMP48. |
| Tolerances | How far the compressed curve may be from your animation. Translation and scale in game units, rotation as a quaternion distance. The kit values are 0.001, 0.00001 and 0.001. |
| Spline degree | 1 to 3. The kit uses 3. |
| Frames per block | 256 in every vanilla file. Leave it. |
| Binding | Auto (default): as the imported clip when the import recorded it, else the preset's value for new clips. "Keep" writes the track to bone list as vanilla files do. "Prune" leaves it out when it is the identity, as the Havok presets do. |
| Container name | Empty means Auto: the imported clip's name, else the preset's ("Merged Animation Container" in vanilla, "Animation Container" in kit exports). |
| Resource Data | Auto (default): as the imported clip, else the preset's value. "Add it" or "Leave it out": the empty "Resource Data" entry that most vanilla clips have (some first person clips lack it). Whether the game needs it is not known. |

The line at the bottom of the tab says whether the `fo4hkx` library loaded. It writes every file. When it is missing or fails on a clip, the export of that clip stops with an error and no file is written. There is no fallback writer any more: the old one wrote coarser files (static rotations off by up to 0.51 degrees) and only said so in a log line. The library's per channel compression warnings (a channel the chosen quantization cannot hold within its tolerance) appear in the log and in the summary.

#### Rotation quantization

| Value | Vanilla use | Precision |
|---|---|---|
| THREECOMP40 | Third person | About 0.04 degrees |
| THREECOMP48 | First person | About 0.005 degrees |

- **Your kit clips are THREECOMP40**, also in first person, so on Auto they come back at about their own size.
- **The log names it** when it came from the import.

### Settings, Advanced tab

![The Advanced tab.|560](images/export_settings_advanced.png)

| Setting | What it does |
|---|---|
| Spline fit | "Havok fit" is the tolerance driven knot removal of Havok Content Tools. "Linear" writes one knot per frame: larger and safe. |
| Havok's own error accounting | Off: the library decodes every channel after writing it and redoes it until it is inside its tolerance. On: each channel is written once with Havok's accounting and truncating quantizers, as Havok Content Tools does; the log still reports the true error. |
| Annotation times | Auto (default): the offset the importer detected in the imported clip, whole frames for a new clip. Or "Whole frames", or "Whole frames + 0.00001 s". |
| Write a constant translation on bones the rig drives in rotation only | On by default. Off writes the sampled translation of those bones, including any drift the rig adds. |
| Locked translations from | Bones the rig drives in rotation only (`fo4AllowTranslate` off) get a constant translation. This picks where it comes from: "skeleton.hkx reference pose" (default) or "NIF rest pose". |
| Bone without a joint | Since audit A11 the export stops with an error naming the bones whatever this setting says: a bone written at its reference pose made a wrong clip. For a skeleton that deliberately lacks bones, pick "Tracks: Only the bones listed below" with the bones it has. |

#### Annotation times

- **Havok's offset.** Havok Content Tools adds 0.00001 s to event times. 79 percent of vanilla times carry it.
- **Your own exports mostly lack it.** Of the 164 annotated clips in `D:\F4 Edited Anims`, 138 have plain whole frames and 26 have the offset.
- **Either plays the same.**
- **Never past the end.** The offset is never added to an event on the last frame, so no event passes the clip's end.

#### Write a constant translation on bones the rig drives in rotation only

- **Bone Offset is added either way.** The importer sets a joint's Bone Offset (`fo4BoneOffset`) when the clip holds a bone at another length than the rest pose. The file gets the rest translation plus the offset.
- **A warning names the bones and amounts**, in the log, the warnings list and the summary dialog.
- **A disconnected offset** that no longer reaches its joint is reconnected first, or left out and named when it cannot be.

#### Locked translations from

- **"skeleton.hkx reference pose"** (default) is the value the game itself uses for a bone a clip leaves out.
- **"NIF rest pose"** is the value the base scene was built from.
- **How far apart they are.** Up to 0.0013 units on the right hand fingers 21, 31, 41 and 51, and less than 0.0008 elsewhere.
- **Neither is exact.** Vanilla clips are spread by about 0.0006 around a value between the two. The difference is far below what can be seen.

### Settings, Root motion tab

![The Root motion tab.|560](images/export_settings_root_motion.png)

| Setting | What it does |
|---|---|
| Root motion | Auto (default): as the imported clip, or Extract for a new clip. Or "Extract from Root", "Off", or "Write a zero reference frame". |
| Take motion from | Root joint, or the COM joint when you animate travel on the body and leave Root alone. |
| Up axis, Forward axis | Z and Y in vanilla files. The kit preset uses forward X. |
| Extract | Which parts of the travel go into the reference frame: front and back, right and left, up and down, turning. |
| Samples | One per frame (third person vanilla) or a count. First person vanilla clips have 2. |

Author the character facing +Y in game space, which is the way the rig and base scene face.

#### Root motion

- **Auto** keeps the imported clip's choice: a reference frame or none, with its sample count and forward axis.
- **"Extract from Root"** turns the Root joint's travel into the clip's reference frame and removes it from the Root track.
- **"Off"** writes no reference frame.
- **"Write a zero reference frame"** writes one that does not move, as kit exports have for clips that stay in place.
- **Extract needs Root first.** Extract runs only when track 0 of the written clip is Root. A partial clip whose first bone is not Root gets no reference frame unless you pick the zero frame.
- **A stored reference frame is kept.** A clip imported by the F4 Toolkit with "leave Root as stored" (or a clip without Root) brings its reference frame along. The exporter keeps it on the Root joint and writes it back unchanged, unless root motion is Off. It uses it only when the exported range has the imported clip's length.

### Settings, Output tab

![The Output tab.|560](images/export_settings_output.png)

| Setting | What it does |
|---|---|
| Write the HKX | Beside the FBX (the exporter's path and clip prefix), or into one folder you pick. |
| Ask before replacing an HKX that is already in the folder | Folder mode only: asks Replace, Replace all or Skip when the HKX exists from an earlier export. |
| Keep the intermediate FBX | Untick to delete the FBX after the HKX passed its check. |
| Verify after export | Parses the new file's bytes, decodes every frame, and compares a rewrite of them byte for byte, before anything is written. A file that fails is not written, and an older file of the same name stays as it was. |
| Also run the FO4 Animation Previewer check | Runs the project's `tools\verify_hkx.ps1` per clip on a temporary copy before the file is put in place; a failure keeps the older file. Slow, and one run at a time. The box works only when "Previewer script" names the script (or the environment variable `FO4_PREVIEWER_SCRIPT` does); otherwise it is greyed out. No machine path is built in. |
| Show a summary dialog | One dialog after the export with the counts and any failures. |

The log lines of the process start with `[Fallout 4 Export]` and also go to `HaxExporterOutputLog.txt`.

#### Write the HKX

- **Beside the FBX**, the exporter's own question about replacing the FBX covers the HKX of the same name.
- **A failed write changes nothing.** The process writes every file to a temporary file first and then puts it in place, so a failed write leaves the old file as it was.
- **Folder mode.** Two clips of one export with the same name are an error for the second clip.

### Checks before writing

Shown in the log and the summary dialog. Errors stop the clip from being written, warnings do not.

**Errors.** These stop the clip:

- Annotation problems (see "Annotations").
- A frame rate outside 1 to 240, unless it is the imported clip's own rate.
- A paired clip set to additive, or with a scaled or mirrored Root.
- Two clips writing the same file.
- A mirrored joint.
- A missing game space node.
- The live check failing.
- The structural or previewer check failing.

**Warnings.** The clip is still written:

- **Import records.** An import record that no longer matches its keys. Records that exist, but none for the range. A range that covers other imported clips.
- **Weapon parts at rest.** The weapon animated while every weapon part bone sits on the third person reference pose. *Not for part bones whose values came from an imported clip, nor for parts a partial clip does not write.*
- **Weapon rest.** First person skeleton while the rig's `Main.weaponRest` is ThirdPerson, or the reverse.
- **Left hand target.** The suggestion to bake WeaponIKTargetL.
- **Scale and shear.** Tracks with scale other than 1. Non-uniform scale on a bone with children. Shear. A scaled `fo4_game_space`.
- **Very long clips.**
- **Bones without a joint.**
- **Compression.** Per channel compression warnings from the library. In Havok's own error accounting they say no tighter fit was tried, as the library reports it.

**Notes** go to the log only:

- A frame rate other than 30 (60 and 120 fps are normal for kit exports).
- Annotation hints.
- Events written at their recorded source time.

## Which settings for which clip

Find your kind of clip in the table, then read its short section for a vanilla example and the reason.

Imported a vanilla clip? Leave every "Auto" field on Auto. The import record carries the source's choices. The advice here is for new clips.

The numbers come from all 14,017 vanilla clips under `Data\meshes`. Paths below start at `meshes\actors\`.

### Quick reference

| Clip | Exporter Preset | Settings preset | Root motion | Also |
|---|---|---|---|---|
| Third person action, walk, attack | Human - 3rd | Vanilla 3rd person | Extract | Jumps: untick "up and down" |
| Turn in place | Human - 3rd | Vanilla 3rd person | Extract, "turning" on | |
| Idle, get up, anything in place | Human - 3rd | Vanilla 3rd person | Zero reference frame | |
| First person | Human - 1st | Vanilla 1st person | Extract (2 samples) | |
| Additive | Human - 3rd or 1st | Vanilla 3rd or 1st | Automatic | Animation kind: Additive; first person: Lossless |
| A few bones (camera, Pip-Boy) | Any | Any | Off | Tracks: Only the bones listed below |
| Paired, lead actor | Human - 3rd - Paired Lead | Vanilla 3rd person | Extract or Off | |
| Paired, partner | Human - 3rd - Paired Partner | Vanilla 3rd person | Extract or Off | |
| Power armor | Power Armor - 3rd or 1st | Vanilla 3rd or 1st | As for the human | |
| Furniture enter or exit | Human - 3rd | Vanilla 3rd person | Extract, "turning" on | "up and down" only for a raised seat |
| Furniture idle | Human - 3rd | Vanilla 3rd person | Zero reference frame | |
| Third person reload | Human - 3rd | Vanilla 3rd person | Extract | Bake WeaponIKTargetL on |
| Held pose | Any | Any | Zero reference frame | Clip range of two frames |

Exporter Preset names all start with "Fallout 4 - ". The settings preset is the first field of the Fallout 4 settings, Clip tab.

### Third person actions

Example: `character\animations\mt\neutral\jumprunland.hkx`. 95 tracks, 30 fps, travels 184.5 units forward in its reference frame.

| Setting | Use |
|---|---|
| Root motion | Extract from Root |
| Extract | Front and back, right and left, turning |
| Up and down | Off for jumps |
| Skeleton | Auto |

- Animate travel on Root (`RootMotion_M` on the rig). The export moves it into the reference frame, and the game moves the actor by it.
- Vanilla jumps keep their height in Root. `mt\neutral\jumprun.hkx` travels 75.2 units forward and 0 up.
- 95 and 94 tracks are both vanilla. The 94 track clips leave out `CamTarget`.

### Turning in place

Example: `character\animations\mt\confident\turninplaceleft180.hkx`. The reference frame turns half a turn and does not travel.

| Setting | Use |
|---|---|
| Root motion | Extract from Root |
| Extract | Turning on |

- Put the turn on Root, not only on the hips.
- Without "turning" the actor ends the clip facing the old way and snaps.

### Clips that stay in place

Examples: `character\animations\getup_face_down.hkx`, `essentialdown.hkx`. One reference frame sample per frame, every one zero.

| Setting | Use |
|---|---|
| Root motion | Write a zero reference frame |

- Extract with a still Root gives the same file. The zero frame also ignores a small Root wobble.

### First person

Example: `character\_1stperson\animations\44pistol\wpnreload.hkx`. 94 tracks, THREECOMP48, 2 reference frame samples, both zero.

| Setting | Use |
|---|---|
| Skeleton | 1st person (when the rig is a third person scene) |
| Rotation quantization | THREECOMP48 |
| Samples | 2 |
| Resource Data | Either |

- THREECOMP48 is in 1,260 of 1,264 first person spline clips. It holds rotation about eight times finer, which matters close to the camera.
- 1,613 of 2,105 first person clips have 2 samples. 386 have none, like `1hm\runforward.hkx`.
- Only 493 of 2,105 carry Resource Data. The preset adds it to new clips. Both kinds are vanilla.

### Additive clips

848 vanilla clips: 740 with blend hint 2, 108 with the older hint 1.

| Vanilla example | Clip | Kind | Compression | Tracks |
|---|---|---|---|---|
| `character\animations\wpnsightedadd.hkx` | Aim pose | Hint 2 | Spline | 95 |
| `character\animations\wpnfiresingleadditive.hkx` | Upper body recoil | Hint 2 | Spline | 13 |
| `character\_1stperson\animations\1hm\lookdownadd.hkx` | Look down | Hint 2 | Lossless | 94 |
| `character\_1stperson\animations\1hm\wpnidlesightedwobble.hkx` | Sway while aiming | Hint 2 | Lossless | 94 |
| `character\animations\1hm\staggerblended.hkx` | Stagger | Hint 1 | Spline | 94 |

| Setting | Use |
|---|---|
| Animation kind | "Additive, first frame" when frame 0 is the pose it adds onto. "Additive, reference pose" for a change from the rest pose. "Keyed deltas" for an imported additive you edited |
| Compression | Lossless in first person |
| Tracks | Only the bones it changes, for a one body part additive |

- Lossless stores the differences exactly, so no compression error lands on the base animation. 589 of the 848 are lossless.
- Bones you leave out stay as the base animation has them.
- Additives never carry travel. The export writes the zero reference frame vanilla additives have.

### Clips for a few bones

| Vanilla example | Tracks | Kind |
|---|---|---|
| `character\animations\camerapitchoffset.hkx` | Camera, CamTarget | Additive, hint 2 |
| `character\animations\pipboyoffset.hkx` | PipboyBone | Additive, hint 2 |
| `character\animations\furniture\sinkfacegen\bodyorbitcamera.hkx` | AnimObjectA | Additive, hint 2 |

| Setting | Use |
|---|---|
| Tracks | Only the bones listed below ("Use selected joints" fills the list) |
| Root motion | Off |

- Extract works only when the first track is Root. None of these have a reference frame.

### Paired clips

240 of 249 vanilla paired files carry a SyncAnimOffset, the partner's place relative to the lead. The others are camera clips such as `paired\pairedcamera01.hkx`.

| Vanilla pair | Lead | Partner |
|---|---|---|
| `paired\pairedbodyslam_*` | Offset (8.07, 1.66, 0). Root starts at the same place | Offset (23.0, 141.26, 0). Root at the origin |
| `paired\pairedkillmove1hmshort_*` | Offset 0. Root at the origin | Offset (0, 66.9, 0). Root at the origin |

How to export a pair:

1. Pose both actors in one scene, standing where they meet.
2. Export the lead with "Fallout 4 - Human - 3rd - Paired Lead". Align to Root is off, so the lead keeps what it holds in Root.
3. Export the partner with "Fallout 4 - Human - 3rd - Paired Partner". Align to Root is on, so its distance goes into the offset.

- Kill moves often leave bones out. Both actors of `pairedkillmove1hmshort` write 86 tracks, without the six AnimObject bones, the two rib helpers and CamTarget. Do the same when your clip does not animate them.
- Root motion follows the clip. `pairedbodyslam` extracts travel; some leads have no reference frame (`pairedbrahminhumanpet3rdp_humanlead.hkx`).
- First person pairs are first person clips: `character\_1stperson\animations\paired\pairedfrontbodyslam_attackerlead.hkx` has 94 tracks, THREECOMP48 and its own offset.

### Power armor

| Vanilla example | What it shows |
|---|---|
| `powerarmor\animations\1hm\attack180behind.hkx` | Third person, 109 tracks (no CamTarget), turns half a turn, travels 175.9 units |
| `powerarmor\animations\powerlessidle.hkx` | Third person, 110 tracks, a 2 frame pose |
| `powerarmor\animations\grips\minigun\wpnfiresingleadditive.hkx` | Additive recoil, 12 tracks |
| `powerarmor\_1stperson\animations\1hm\jumpimpactland.hkx` | First person, 94 tracks, THREECOMP48 |
| `powerarmor\animations\paired\pairedpowerarmor1hm_attackerlead.hkx` | Paired lead, 110 tracks, offset 0. Its partner is the human `character\animations\pairedpowerarmor1hm_victim.hkx` (95 tracks, offset (0, 84.68, 0)) |

| Setting | Use |
|---|---|
| Exporter Preset | "Fallout 4 - Power Armor - 3rd" or "- 1st" |
| Settings preset | Vanilla 3rd or 1st person, as for the human |

- Third person: 110 tracks (960 vanilla clips) or 109 without CamTarget (645).
- First person uses the human first person skeleton's 94 bones. 237 of 239 vanilla clips are THREECOMP48.
- A paired power armor lead: the paired Presets select human bones. Pick "Fallout 4 - Power Armor - 3rd", then set Paired clip On and Align to Root off in the Fallout 4 settings.

### Furniture

Furniture clips are named by state: `enterfromstand`, `posea_idle1`, `posea_idleflavor1`, `exittostand`.

| Vanilla example | Reference frame |
|---|---|
| `furniture\barber\patron\neutral\enterfromstand.hkx` | 86.2 units forward and half a turn: walk up, turn, sit |
| `furniture\barber\barber\neutral\exittostand.hkx` | 50.7 units forward |
| `furniture\vertibird\enterfromstand.hkx` | Rises 124.1 units: climbing in |
| `furniture\artilleryoperation\posea_idle1.hkx` | All zero |

All under `character\animations\`.

| Clip | Root motion | Extract |
|---|---|---|
| Enter, exit | Extract | Turning on. Up and down only for a raised or lowered seat |
| Idle, flavor | Zero reference frame | |

- 449 of 501 human enter and exit clips travel, and 191 turn.
- 97 vanilla clips put events on a bone's annotation track. `furniture\chair\female\pipboyflavor\posea_idleflavorpipboy1.hkx` has `HeadTrackingOff` and `HeadTrackingOn` on track 67. A new clip writes every event on track 0, which the game also reads.

### Third person reloads and the left hand

`character\animations\weapon\gripriflestraight\wpnreload.hkx` moves WeaponIKTargetL 54.6 units. `wpnidleready.hkx` and `wpnfiresingleready.hkx` of the same grip keep it still. The game's left hand IK follows that target.

| Clip | Bake WeaponIKTargetL from the left hand |
|---|---|
| Reload, weapon assembly | On |
| Idle, fire, locomotion | Off |

### Held poses

Two frame clips hold a pose: `character\animations\wpnsightedadd.hkx` (0.3 s), `furniture\cryopod\furnituredeath.hkx` (0.667 s).

- Make one with a clip range of two frames.
- An imported pose keeps its own length. That is why some vanilla clips read as 1, 3 or 6 fps.

## Annotations

![The Annotations tab.|560](images/export_settings_annotations.png)

Annotations are the events the game reads from a clip: `FootLeft`, `weaponFire`, `reloadComplete`, `SoundPlay.<sound descriptor>` and so on. In Maya they are timeline bookmarks, the same as in the Skyrim process.

- One bookmark is one event. The bookmark's name is the event text, exactly as the game expects it. Its start frame is the event time.
- A bookmark belongs to every clip whose frame range contains it. Two clips that share frames share those bookmarks.
- On export the frame becomes seconds from the clip's start, on the nearest whole export frame (a half frame goes to the later frame, and the log warns when a bookmark was off the grid and says the frame it was written at), and the event goes on its annotation track (track 0 unless the import recorded another). An event the importer recorded with an exact source time keeps that time while its bookmark stays where the import put it: between frames, and past the clip's end as Havok Content Tools writes it (the library is told to keep such a time). The log then says the event was written at its source time. A bookmark just outside the clip that carries no source time is not written, and a warning names it. The F4 Toolkit's annotation tools use the same conversion (`annotations.bookmarks_to_events`).
- Events on the same frame keep the order you created the bookmarks in.
- Bookmarks are authored in scene frames. A clip exported at another frame rate keeps each event at the same time in seconds.

Before writing, the export checks the events with the F4 Toolkit's rule set, the same check the Annotation editor shows. One table decides what stops a write: the rules marked `blocksExport` in `maya_fo4\data\annotation_validation_rules.json`, which are empty text, whitespace anywhere in the text ("Foot Left" as much as " FootLeft"), an event outside the clip, and an event that needs a parameter written without one (`SoundPlay`, `AnimObjLoad`, `CullBone` and the others the table lists). Characters the file cannot store (only Latin-1 fits) also stop it. Everything else is a warning (a reload clip without `reloadComplete`, graph input events, a cull without an uncull, a bone the skeleton lacks) or a note (exact duplicates, which vanilla has in 60 clips; sound descriptors and animation objects vanilla does not define, which is normal for a mod; the frame rate). Events the import recorded are not held against the clip: while a bookmark still holds the text the import gave it (the importer stores it on the bookmark, `fo4AnnotationSourceText`), no blocking rule about the text refuses it (empty, whitespace, a missing parameter as in vanilla's `SoundStop`, `CameraShake` and `SoundPlay.`), and a source time past the end or between frames is a note. Over all 14,398 readable vanilla clips imported untouched, none is refused. A bookmark whose frame or text cannot be read stops the export with an error naming it; settings of the exporter that are not readable JSON are reported and refused. Names your plugin defines raise nothing when the plugin is listed in the option variable `fo4AnnotationPlugins` (see the toolkit guide).

To add one: the F4 Toolkit's Annotation editor, which lists the events per clip and completes event names as you type, or Maya's Bookmark Manager, or the Annotations tab of the Fallout 4 settings.

The completion list is `hax_exporter_data\fo4\maya_fo4\data\annotation_vocabulary.json`. Edit it to add events. An entry that ends in a dot, such as `SoundPlay.`, takes an argument after the dot.

Importing a clip with the F4 Toolkit creates a bookmark for each of its annotations, so a vanilla clip shows you where the game expects its events.

## Import

Import moved out of the exporter. Use the HKX importer of the F4 Toolkit (`F4_Toolkit_Guide.md`, section "HKX importer"). It imports onto the rig controls in FK or IK per limb, or onto the bare game skeleton, and creates a bookmark for each annotation of the clip. The Fallout 4 settings panel of the exporter has no import functions.

## When something goes wrong

| What you see | Likely cause |
|---|---|
| FBX but no HKX | The scene's export process is "Default". Open SETTINGS. |
| "No Fallout 4 game joints found" | The scene's joints lack the `fo4HkxIndex` attribute. Use the FO4 base scene or rig. |
| "Game joints exist in 2 namespaces" | Pick the character in the exporter's Namespace menu, or select one of its joints. |
| "Refusing to write: the ... skeleton has N bones and M of them have no joint in the scene (...)" | A skeleton bone has no joint in the scene (or its joint lacks `fo4HkxIndex`, or is a rig control). Nothing is written. Add or fix the joints, or export the bones the scene has with "Tracks: Only the bones listed below". |
| "The exporter has no per-clip hook" | The patch is not installed. The process still exports, but it samples after the export loop, so per clip layers are not applied and sequence clips fail. Run the installer. |
| "Fallout 4 export: no HKX was written. The maya_fo4 package was not found" | The process file is installed but the package is not where it looks. Run the installer again. This also shows as a dialog, because the exporter's own "All exports completed successfully!" appears before the Fallout 4 step runs. |
| "The exporter's 'Move To Origin' is ticked" or "'Rotation Offset' is on" | Untick it in the exporter; use the Fallout 4 alignment instead (see "What happens on Export"). |
| "The exporter's temporary copy differs from the rig" | Information. The HKX is right; the FBX the exporter wrote beside it is not. |
| "Refusing to write: the sampled skeleton differs from the live game joints" | The two independent reads of one frame disagree. Something in the scene evaluates differently between reads (an expression or script node driven by time, for example). Nothing was written. |
| "No game space node for the character" | The `fo4_game_space` node of that character is missing or renamed. Root is measured against it. |
| "Bone ... is mirrored (negative scale)" | A game joint has negative scale. An HKX track cannot hold it. |
| "The fo4hkx library could not write this clip" | The library raised on this clip; the message says why. Nothing was written. |
| Events missing from the file | The bookmark is outside the clip's frame range. A bookmark just outside it is named in a warning. |
| "Import record: ... no longer that clip" | The keys in that range are not the imported clip any more, so its blend hint and tracks were not used. Set the animation kind and tracks by hand if it is still that clip. |
| "none describes frames" | The character holds import records, but none for the exported range; perhaps the keys moved and the clip range did not. Export the range the keys sit on. |
| An additive clip came out with blend hint 0 | The record did not apply (see the two lines above), or the animation kind is set by hand to Normal. |
