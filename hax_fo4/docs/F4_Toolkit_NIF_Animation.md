# F4 Toolkit: NIF animation

Doors, containers, pickups and other world objects in Fallout 4 are animated inside their NIF file, not with HKX clips. The NIF holds named sequences ("Open", "Close", "AnimPlay01"), and each sequence moves the file's nodes with keys. The NIF animation tool brings such a file into Maya with its sequences as ordinary keys, lets you edit them beside a character clip on the same timeline, and writes them back into the NIF.

This pass covers animation and skin binding on meshes that already exist in a NIF. New geometry modelled in Maya does not export yet.

## What you need first

- Set the scene to 30 frames a second before importing. The game's NIF keys sit on a 30 fps grid. At another rate the keys land between frames. Untouched channels still export exactly, and a channel you edit is read on whole frames and on its own keys between them.
- Do not change the frame rate after importing. The tool remembers the rate at import and refuses to export, add a sequence or change a sequence's frames at another rate, because the same frame numbers would mean other times. Set the rate back, or remove the NIF and import it again.
- The scene's linear and angular units do not matter, at import or later. Keys are written and compared in Maya's internal units (centimetres and radians), which are the file's own numbers; changing the unit afterwards changes what the Channel Box shows, not what is exported.
- For textures: the same locations the Weapon browser and Props use.

## Import a NIF

![The NIF animation panel with JailDoor01.nif chosen: its Open and Close sequences are listed under the path.|480](images/tool_nif_animation.png)

1. Open F4 Toolkit, Animation, NIF animation.
2. Choose the NIF. The line under the path says what the file holds: block count, sequences and their lengths, the bones it is skinned to, and any notes kept in the file.
3. Press Import the NIF.

You get a group `fo4Nif_<file>` with the file's node tree and meshes. Each node that a sequence moves has keys.

The three checkboxes:

- Show game textures. Off gives the plain grey look.
- Stand it in the rig's game space. On places the object in the Z up space of the rig under Working on. A world object made to fit a character clip then lines up with the character. With no rig in the scene the object comes in at the origin as the file has it.
- First sequence starts at the current frame. Off starts at frame 0.

## How sequences sit on the timeline

Every sequence gets its own stretch of frames, in file order, with ten free frames between them. The Sequences table lists name, first and last frame, length in seconds, how it plays, and the nodes it moves.

Two sequences never share frames. The tool refuses a range that meets another sequence's frames and names that sequence.

A few vanilla files hold two sequences of one name (RedRGarageDoor.nif has "Closed" twice). The table shows them as "Closed (1 of 2)" and "Closed (2 of 2)", and each keeps its own keys and text keys. You cannot make a new duplicate: a name another sequence has is refused, because the game finds sequences by name.

- Show on the timeline sets the playback range to the picked sequence. Double clicking a row does the same.
- Show all covers every sequence.
- Select its nodes selects the nodes the sequence moves.

A node that any sequence moves has keys inside every sequence's stretch. Where a sequence does not move it, two holding keys keep it still. Scrubbing a stretch therefore shows that sequence alone.

The sequence list lives on the group, not in timeline bookmarks. Bookmarks belong to the HKX exporter, which would write them into the character clip.

## Edit

Edit the keys of the nodes as you would any keys, inside the sequence's frames.

- Apply name and plays renames the picked sequence and sets Play once, Loop, or Back and forth.
- Use the timeline range makes the playback range the picked sequence's frames. Keys do not move. The sequence's length follows, and its `end` text key moves to the new end.
- Add a sequence makes a new one over the playback range, with the name typed above. The range must be clear of the other sequences and at least one frame long. Key the nodes inside that range.
- Remove the sequence takes it off the list, so it is not exported. Its keys stay in the scene.

### Text keys

The game reads text keys by name. Every vanilla sequence begins with `start` at 0 and finishes with `end` at its stop time. The table shows frame, seconds and text for the picked sequence. Double click a frame or a text to change it. Add at the current frame and Remove the selected key do what they say. A key you did not touch keeps the file's exact time.

## Export

Press Export the NIF and pick where to write. The tool takes the file the NIF was imported from and replaces its sequences with the scene's list. Everything else in the file (meshes, collision, materials, extra data) is written back as it was.

Per sequence and node:

- Keys you did not change go out exactly as the source file had them: same key types, same values, same bytes. A NIF exported without any edit is the source file byte for byte. That holds for a NIF with no animation too: nothing is added to it until it has a sequence.
- A node whose keys you changed is read from the scene and written as linear translation keys, quaternion rotation keys and scale keys: one on every whole frame, and one on every key the node has between frames. A part that does not move over the sequence gets no keys; its value goes into the interpolator, as vanilla files do it.
- "Changed" is decided by comparing the scene with the file, node by node and sequence by sequence. A node is unchanged when its keys in the sequence's frames are the ones import writes for that file: the same keys on the same frames, every value within one float32 step of the file's (a NIF cannot store less), the same tangent kinds, the same slopes on the file's curved keys, and no weighted tangents. Anything else is a change, including a single key moved by 0.00002 units, an added or removed key, a tangent turned into a step, or a curve made weighted. Saving and reopening the scene, locking an attribute, or changing the scene's units is not a change.
- These also make a node count as changed, because they move it without touching a key: an animation layer, a constraint, an expression, a connected or edited offset parent matrix, another rotate order, a rotate axis, a moved pivot, a joint orientation. The node is then read from the scene as Maya shows it, and the export's notes say why.
- Keys that lie in no sequence's frames are not exported. The panel names them under the NIF, and the export's notes repeat it.
- A node you deleted in Maya keeps its channel in the file; the export's notes name it.
- Changing a sequence's length does not by itself re-read anything. A channel whose keys are unchanged and all lie inside the new length is kept as the file had it (after its last key a channel holds that key). A channel with keys after the new end is read from the scene up to the new end.
- A copy of a NIF group made with Edit > Duplicate has no keys: Maya copies the nodes, not their animation. The panel says so under the NIF, and export asks before writing still poses over the file's animation. Duplicate Special with "Duplicate input graph" keeps the keys.
- A node the file did not animate becomes part of a sequence only if it has keys inside that sequence's frames. In the other sequences nothing is written for it, and the game leaves it where the last sequence put it. If an idle sequence should put it back, key it inside the idle's frames too.
- Steps stay steps, per attribute. Where a key has a step out tangent and the value changes at the next frame, the export writes the hold and the jump, also when other attributes of the node move smoothly meanwhile. Translation or scale whose every change is a step becomes constant keys; otherwise the jump is two keys a float32 step apart. Rotation always uses the two keys. Vanilla files use both forms. Import turns such a pair back into a step key, so steps survive any number of exports and imports. One limit: a ramp that ends in a jump on the same frame (two different keys a few microseconds apart, as some baked vanilla files have) is shown in Maya with the first key a thousandth of a frame before the second.
- Editing any part of a node re-reads its whole channel. If the file had quaternion rotation keys for it, the rotation written is what Maya shows on each frame, and the log says so by node name.
- Keying a mesh itself (a BSTriShape) works in game. No vanilla file does it, so the export says so.
- A newly keyed node with a collision object on it or below it gets a warning. See "Choosing where to put keys".

Read every channel from the scene's keys turns the first rule off: every node is read from the scene.

Times are seconds: (frame minus the sequence's first frame) divided by the scene's frame rate. A sequence whose length in frames is unchanged keeps the source's stop time to the last bit.

A NIF node has one scale. If a node is scaled differently on its three axes, the export writes the average and says so.

The export does not change node rest transforms, meshes, or anything outside the sequences.

### Safety rules of the export

- The new file is written beside the target and swapped in at once, so a failed write leaves the old file as it was.
- A file the export replaces is first copied beside it as `<name>.bak` (then `.bak1`, `.bak2`). The tool never deletes backups, so they add up, one per export over an existing file. Delete the ones you do not need yourself.
- You may export over the file you imported. The scene notes which file is on disk; that note is not part of undo, because the file is not.
- If the file on disk is not the one the scene's note describes, the export stops and asks. That happens when you export over the source and then close the scene without saving, or when the file was replaced by hand. You can build on the backup that is the noted file (the tool finds it by content), take the file on disk as the source from now on, or choose another base file. In each case what your scene holds differently from the base is written from the scene.
- When the base is not the file the scene was imported from (the file changed and you took it from disk, or you chose another base), text keys and sequence settings (way of playing, frequency, weight) follow the same rule as keys: what you did not change in the scene comes from the base file, what you changed in the scene replaces the file's, and the export's notes list both.
- A read-only target is refused before anything is written.
- If the file was moved or renamed, or the scene comes from another computer, use Point to its file.
- Remove the sequence and Remove this NIF ask first, and undo brings either back.
- A NIF whose import failed half way leaves nothing in the scene. A list with no sequences is never written over a file that has sequences.
- A sequence or text key name with characters outside Latin-1 is refused when you type it.

## Add animation to a NIF that has none

1. Import the NIF. The sequence list is empty.
2. Key the nodes.
3. Set the playback range to the frames of the sequence, type a name, press Add a sequence.
4. Export.

The export creates the controller manager on the root node, the multi target transform controller, the object palette and the text keys, laid out as vanilla files have them. It also sets the "animated" bit of the root's BSXFlags (and makes the BSXFlags block if the file has none), which 1,073 of the 1,099 vanilla animated files with BSXFlags carry.

Whether the game plays the new sequence depends on its name and on the node you keyed: see "Choosing where to put keys".

## Choosing where to put keys

Two things decide whether your animation shows in game: something must play the sequence, and the node you keyed must be free to move.

The sequence name must be one that something plays:

- A static object with one looping sequence named `SpecialIdle` and no behavior file plays it by itself.
- A door plays `Open` and `Close`.
- An object with a behavior file (a BSBehaviorGraphExtraData block naming an `.hkx`) plays only the names that behavior asks for. `GenericBehaviors\GenericFurniture\GenericFurniture.hkx` asks for Enter, Unoccupied, Occupied, Exit, StartOccupiedSpecialTransition, OccupiedSpecialState and EndOccupiedSpecialTransition. A sequence of any other name in such a NIF never plays.
- A new name nothing asks for never plays, however well the file is made.

The node you key:

- A plain node with no collision on it or below it: key it.
- A node of a vanilla door or container that the file already animates: key it, also when it carries collision. That works.
- A node that carries the collision of a loose item (a misc item's NIF), or has such a node below it: it stays where it is in game. Key the mesh under it instead, or take the collision off the file first. From a script:

      from maya_fo4 import nif_anim
      doc = nif_anim.NifDoc.load(path)
      doc.remove_collision(doc.find_node("crowbar"))
      doc.save(new_path)

  Then import `new_path`. Why vanilla keyed nodes with collision move and this one does not is in the physics data and is not understood.

## What was checked in game

On Fallout 4 1.10.163, with files this tool wrote:

- A vanilla door (JailDoor01) with every key re-read from Maya opens and closes exactly as the vanilla file.
- The same door with its Open sequence edited (the door 40 units higher when open) plays the edit, and closes back down.
- A NIF that had no animation (crowbar_misc.nif), given a looping `SpecialIdle` and placed as a static: it plays when the keys are on the mesh, and when the collision object was removed and the keys are on the node.
- The same file with the keys on the node that carries the loose item's collision, or on a new node above it, loads but does not move. Clearing BSXFlags bits and patching the physics body did not change that.
- A character clip exported from the reproduced crowbar scene matches the original in game.
- Not shown in game: the crowbar pickup's own three sequences. Its behavior file never asks for their names, in the original mod as well.

## A character clip and a world object together

The crowbar pickup of SCAR-H Redux is the worked example. It has three parts: the player's clip, a NIF skinned to the character's AnimObjectA and AnimObjectB bones that the clip carries, and the object in the world with its own sequences.

1. Reference the human rig and import the clip with the HKX importer (first person for `fp\activate.hkx`).
2. Props tool: attach the skinned NIF (`CrowbarPickup_AnimObjSkinned.nif`). It is bound to the rig's AnimObject bones with the file's own weights, so it moves as in game.
3. NIF animation tool: import the world NIF with Stand it in the rig's game space on.
4. To put the object's play sequence on the clip's frames from a script, `nif_scene.import_nif(path, layout={"Open": 0}, start_frame=160)` places Open on frame 0 and lays the other sequences out from frame 160, clear of it. In the panel, import with the current frame where the first sequence should start.
5. Animate the AnimObject controls and the world object's nodes on the one timeline.
6. Export the clip with the Hax Game Exporter and the world NIF with Export the NIF.

## Bones of a skinned NIF

A NIF skinned to the character names its bones by node name. To make a copy that rides another bone, choose the NIF at the top, pick the bone it is skinned to and the bone it should ride, and press Write a copy. The mesh keeps its place relative to the bone. The bone's node is renamed, and with it every sequence line and palette entry that names it. A name that another node of the file already has is refused, unless that node is itself one of the skin's bones (both meshes then ride it).

## What the library reads and writes

`maya_fo4\nif_anim.py` reads every block of a Fallout 4 NIF and writes the whole file. It needs no Maya.

| Block | Read | Written unchanged | Built new |
|---|---|---|---|
| NiControllerManager, NiMultiTargetTransformController, NiDefaultAVObjectPalette | yes | yes | yes |
| NiControllerSequence with its controlled blocks | yes | yes | yes |
| NiTextKeyExtraData | yes | yes | yes |
| NiTransformInterpolator | yes | yes | yes |
| NiTransformData: linear, quadratic, TBC and constant keys, XYZ rotation with keys per axis, quaternion keys | yes | yes | linear keys only |
| NiFloatInterpolator and NiFloatData, NiBoolInterpolator, NiBoolTimelineInterpolator and NiBoolData, NiPoint3Interpolator and NiPosData | yes | yes | no |
| NiBlendFloat, Bool, Point3 and Transform interpolators, NiPathInterpolator, NiLookAtInterpolator | yes | yes | no |
| NiVisController and the shader, light and particle controllers | yes | yes | no |
| NiBSplineCompTransformInterpolator | layout present, no vanilla Fallout 4 file uses it | yes | no |
| BSSkin::Instance, BSSkin::BoneData | yes | yes | bone names can be changed |
| Nodes, shapes, shader properties, collision, extra data, particle systems | references and names read, the rest carried as bytes | yes | no |

How the game interpolates between quadratic keys is taken from public format knowledge (a cubic through the stored tangents, per key interval). It is not confirmed against the running game. It only matters for what Maya shows between sparse keys; untouched channels export exactly either way.

## Limits

- No new geometry from Maya.
- Visibility, shader, colour and particle channels are carried, not shown or edited.
- An edited node is written with one key per frame (linear translation and scale keys, quaternion rotation keys, constant keys or key pairs for steps). The file's own sparse or curved keys for that node and sequence are not kept. Unedited nodes keep theirs.
- At a scene rate other than 30 an edited node is read on the scene's frames and on its own keys between them. Curved motion between those readings becomes straight lines.
- Quaternion rotation keys are shown as Euler curves with a key on every whole frame, each read from the arc the game turns along, so Maya matches the game on every frame. Half way between two frames the picture can differ slightly.
- TBC keys are shown as straight lines between keys.
- How the game interpolates between curved (quadratic) keys is taken from public format knowledge and not confirmed in game. It matters only for what Maya shows between sparse keys.
- Every key within a thousandth of a frame of a whole frame is put on it. Two keys less than 0.05 milliseconds apart are a jump. A ramp that ends in a jump on the same frame is shown with the two keys a thousandth of a frame apart.
- Rest poses, node names and the node tree are not exported. Keys outside every sequence's frames are not exported.
- A keyed node with a loose item's collision on it or below it does not move in game. See "Choosing where to put keys".
- A NIF group can sit in a namespace or come from a referenced scene. Changes to a referenced group's sequence list are kept as reference edits in the scene you are working in; the group cannot be removed there.
- A copy made with Edit > Duplicate has no keys.
- Backups (`.bak`, `.bak1`, ...) add up beside the files you export over; the tool never deletes them.
- If a file holds a block type the library does not know, the import log names it and says blocks cannot be renumbered. The export then reuses block numbers and fills any leftover place with an empty key block, and says how many it wrote. No vanilla file needs this.
- In-game checks were made on Fallout 4 1.10.163 only.
