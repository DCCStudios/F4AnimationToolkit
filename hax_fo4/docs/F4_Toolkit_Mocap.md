# F4 Toolkit: mocap onto the FO4 rigs

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

This guide covers bringing FBX motion capture (UE5 and UE4 mannequin exports, Mixamo and similar skeletons) onto the human rig (`FO4_Rig_Final.ma`) and the power armor rig (`FO4_PA_Rig_Final.ma`).

AdvancedSkeleton's own MoCap Matcher does the transfer. The toolkit panel "Mocap retarget" (Animation section) and the module `maya_fo4.mocap` add the steps the matcher has no button for, and they type everything into the matcher's own window, so you can always open that window and see what it will do.

Measured results, the per clip table and known limits are in `docs\research\19_mocap_retarget_report.md`.

## What you need

- GUI Maya 2025. The matcher reads its settings from its window, so it does not run in mayapy or batch mode.
- AdvancedSkeleton. When it is not loaded yet, the panel sources the `AdvancedSkeleton.mel` named by the location `advanced_skeleton_mel` in your toolkit settings file (`settings.json` in the toolkit data folder, by default `Documents\maya\fo4_toolkit\settings.json`, outside the installed toolkit). It is found by itself the first time: from the file Maya already sourced AdvancedSkeleton from, Maya's script path, your Maya scripts folders, or the "AS5" shelf button AdvancedSkeleton's installer makes. The panel's AdvancedSkeleton line says which file it uses, or that none was found; "Locations" there sets it. The environment variable `FO4_AS_MEL` wins over the file.
- The rig's tools folder (`fo4_rig_tools.py`) for the twist wrap fix. The panel finds it from the rig itself: a `tools` folder beside or one level above the rig file the scene references (or the open scene when the rig is not referenced), also when you reference the rig from another folder. When the tools live somewhere else, set the location `rig_tools_folder` with "Locations" (or `FO4_RIG_TOOLS`). Without them Retarget still runs and skips the twist wrap fix; the AdvancedSkeleton line says where it looked.
- Maya's own FBX plug-in (`fbxmaya`). The panel loads it if needed.
- A scene with one of the FO4 rigs: open `FO4_Rig_Final.ma` or `FO4_PA_Rig_Final.ma` and Save As. A rig referenced a second time with a namespace works too; pick it in the toolkit's rig picker.

## The short version

![The Mocap retarget panel.|420](images/tool_mocap_retarget.png)

1. Open the rig scene.
2. F4 Toolkit, Animation, Mocap retarget.
3. File: pick the FBX. The line under it shows the skeleton type, frame range and the rate of the keys.
4. Leave the options as they are and press Retarget.
5. Press Measure against the source to see the numbers. Fix feet with Lock feet if the clip has planted feet that should not move at all.
6. Export with the Hax Game Exporter and the Fallout 4 process, as for any rig animation (`hax_fo4\docs\FO4_Exporter_Guide.md`).

## What Retarget does

The panel runs the matcher's own steps in the order its window lists them, and adds the parts marked "added".

| Step | Matcher | What happens |
|---|---|---|
| Zero pose groups | no | Added, on the human rig 2.2.8 and the power armor rig 2.2.6-pa. The IK hands' zero pose groups go back to zero, and their poses go back onto `IKArm_L` and `IKArm_R`. |
| 1 Import the MoCap skeleton | yes | The FBX lands in namespace `MOCAP` under the group `MOCAP:AnimImport`. *Timing and interpolation below.* |
| Mapping | yes | The preset is typed into the matcher's Side and Joints fields. |
| 2 Scan | yes | The matcher's namespace field gets `MOCAP`. |
| 3 Scale the MoCap skeleton | yes, by hand | Added: the group is scaled so the source's leg length (hip joint to ankle) equals the rig's. |
| Placement | no | Added: the group is turned and moved so the clip's first frame stands at the origin facing +Z. The exporter's "Align to Root at the first frame" expects that. |
| 4 Zero-out and align | yes, by hand | Added, replacing zero-out: the source's rest pose is keyed on frame -1, and the rig is put in its build pose. See "Calibration" below. |
| Connect | yes | `asMappingUIFunction MoCapConnect` on frame -1. |
| Bake | yes | `asMoCapMatcherBake` from frame -1 to the clip's end, in DG evaluation with cached playback off; your evaluation mode comes back afterwards. |
| Disconnect | yes | `asMoCapMatcherDisconnect`. |
| Euler filter | no | Added: the matcher's bake leaves 360 degree jumps in rotation curves; between two frames Maya then swings the limb the long way round. |
| Twist wrap fix | no | Added: `fo4_rig_tools.fix_twist_wrap` on both arms over the clip. |
| Root motion | no | Added: travel onto `RootMotion_M`, see "Root motion". |
| Source | | Kept in the display layer `mocapSourceLayer` for comparison, or deleted. |

All of it is one undo step. Frame -1 holds the rig's build pose afterwards, as in the user's Skyrim import workflow; the clip runs from its first frame (frame 1 when the file's frame 0 is a T pose).

The matcher constrains both the FK and the IK controls, so both are baked. Arms and Legs in the panel only set `FKIKBlend` afterwards. You can switch a limb later without re-running anything.

#### Zero pose groups

- **The pose stays.** This is Rig utilities "Put back". The world pose on every key stays.
- **Why it runs.** The matcher measures its constraint offsets in the IK control's parent frame with the groups at zero. Without this step, a group keyed per clip by a batch import put the hands 8 units off.
- **Afterwards.** The retarget keys the IK hands in their rest frames. If you want them to read zero, select them and press "Zero here".

#### 1 Import the MoCap skeleton

- **Timing.** The scene keeps its 30 fps. Maya's importer converts key times.
- **No wrapping.** Rotation curves of the source switch to quaternion interpolation, so samples between keys do not wrap.

#### 3 Scale the MoCap skeleton

The matcher copies hip and IK foot positions in the source's own units. **Without this step a UE clip in centimetres is 1.4 times too big** for the human rig.

#### 4 Zero-out and align

The source's rest pose on frame -1 is turned so every mapped bone points where the rig's bone points in its build pose. *"Calibration" below has the details.*

## Calibration

The matcher connects with maintain-offset constraints. Whatever pose the source and the rig have on the connect frame becomes their correspondence for the whole clip. AdvancedSkeleton's step 4 says "go to start of animation and zero-out MoCap joints". That gives a rest pose only for skeletons whose zero rotation is a rest pose. UE4 and UE5 FBX exports keep the rest orientation in the rotate channels (jointOrient is 0), so zero-out folds them into a straight line, and the result is off by about 50 degrees per bone on average (measured, see the report).

The panel's calibration finds the source's rest pose in this order:

1. A T pose frame in the file (the first or last key frame with both arms straight and horizontal). Many of the user's UE exports start with one on frame 0.
2. The preset's stored rest pose. The UE5 mannequin rest is stored in `maya_fo4\mocap\data\ue5_mannequin_rest.json`, read from the skin clusters of the user's own UE5 rig scene (`UE5 Rig Setup 60.mb`).
3. The skin cluster bind pose, when the FBX has a skinned mesh (UE4 exports with `SK_Mannequin`, the `Mannequin_Female` files).
4. The first frame, as a last resort.

Then every mapped bone is swung onto the direction of the rig's matching deform joint in its build pose, and the hands also match the palm line (index to pinky knuckle). Bones that are not mapped keep their rest pose. The keys of the clip itself are not touched: the first key's tangents are frozen before the frame -1 key goes in, and the frame -1 key has a stepped tangent.

Turn Calibrate off only to see what the matcher does on its own: the panel then runs the matcher's zero-out on the first frame and connects there.

## Mapping presets

| Preset | Skeleton | Notes |
|---|---|---|
| UE5 mannequin | Manny, Quinn (`spine_01` to `spine_05`, `ik_foot_root`) | Five spine joints go onto the rig's three: `spine_01`, `spine_03`, `spine_05`. |
| UE4 mannequin | `spine_01` to `spine_03` | AdvancedSkeleton's own `Unreal.txt` plus `Spine2 = spine_02`. |
| Mixamo | `mixamorig:` names | Spine, Spine1 and Spine2 onto the rig's three spine joints. |
| Mixamo layout with l_ r_ prefixes and _JNT suffix | for example `l_upleg_JNT` | Found in the `sword_idle_test` files. |
| AdvancedSkeleton preset: ... | the matcher's own `.txt` files | Used as they are, read through the matcher window. |

Twist, corrective and IK helper bones of the source are never mapped. The rig's autotwist makes the twist bones from the hand and upper arm, and the wrap fix keeps them continuous.

### A mapping for another skeleton

1. Pick the closest preset and press Show in matcher window. AdvancedSkeleton's MoCap Matcher opens with that mapping typed in.
2. Edit the Side section (the side tokens, before or after the name, underscore) and the Joints rows there. The left column is the AdvancedSkeleton joint name without the side (`Shoulder`, `Elbow`, `Wrist`, `Hip`, `Knee`, `Ankle`, `Toes`, `Spine1`, `Spine2`, `Chest`, `Neck`, `Head`, `Scapula`, `ThumbFinger1` and so on), the right column the source name without the side.
3. Press Save matcher window as preset and give it a name. It goes to `mocap_mappings\map_<name>.json` in the toolkit data folder (by default `Documents\maya\fo4_toolkit\mocap_mappings`, outside the installed toolkit, so a reinstall keeps it) and appears in the Mapping list. Presets an older version saved in `maya_fo4\mocap\data\user\` are still listed.

A user preset has no detection rule and no stored rest pose, so choose it by hand. Calibration then uses a T pose frame or the bind pose. To add detection or a hint for the pole vectors, edit the JSON: `detect` (`all`, `any`, `none` joint name lists), `rest` (`{"method": "bind"}` or a file), `root_bone`, `pole_children`.

## Root motion

The matcher drives the hips (`RootX_M`) from the source pelvis, so all travel lands on the body and the game Root bone stays at the origin. The FO4 exporter extracts root motion from the Root track. The panel therefore keys `RootMotion_M` after the bake:

- Auto: the source's root bone (UE `root`) when it moves, else the hips on the ground when they end more than 10 units from where they started, else nothing.
- From the source root bone: position on the ground and turn, scaled with the source.
- From the hips on the ground: the hips' ground position, smoothed over half a second (the start and end stay exact), without turn.
- None: travel stays on the hips.

Moving `RootMotion_M` does not move the body (the rig keeps the body in world space), so this step changes only what the export writes into the root motion track.

## Clean-up

| Button | What it does |
|---|---|
| Lock feet | Finds the spans where the source foot is planted and holds each IK foot at its mean position over the span. Use it with legs in IK. |
| Floor fix | Moves `RootX_M`, both IK legs and their pole vectors up or down by one amount so the feet meet the floor. Without the source, use it on standing and walking clips only. |
| Slide report | Prints how far each foot moves over its planted spans, next to the source's own slide. |
| Make loop | Blends the last N frames so the last frame equals the first one. Horizontal travel of `RootX_M` and `RootMotion_M` is left alone, so a walk keeps moving. |
| Trim | Removes control keys outside the two frames and moves the clip to the new start frame. |
| Reduce keys | Maya's simplify filter with the tolerance in the box. |
| Smooth | Maya's smooth filter on the baked curves, then an Euler filter. |
| Measure against the source | The numbers in the report: bone direction error per segment, end effectors, hips, foot slide, floor, knees and elbows, flips at half frames. Needs the source kept in the scene. |

#### Lock feet

A source foot counts as planted when all of these hold:

| Test | Limit |
|---|---|
| Speed | Slower than 15 units per second |
| Height | Within 3 units of its lowest point |
| Length | At least 3 frames |

**The correction fades.** On the 3 frames before and after a span the correction fades out, so a step keeps its own motion.

#### Floor fix

- **What meets the floor.** The lowest point of the game foot and toe joints, with heights measured against the build pose.
- **With the source in the scene**, it matches the source's own lowest foot point instead of the floor. A foot lying on its side in a kneel or a fall sits lower than its standing height.

## Power armor

The same buttons work on `FO4_PA_Rig_Final.ma`. The leg length scale makes the UE5 mannequin's stride fit the power armor legs (scale about 1.0: the power armor legs are as long as the mannequin's in centimetres). The power armor torso is much wider than the mannequin's, so hands that touch the body or each other in the source can end up inside the armor; check those frames. The project exporter writes human clips only. Export power armor clips with `maya_fo4_pa.retarget.export_hkx` (see `docs\pa\Retargeting_Guide.md`) until the exporter learns the power armor skeleton.

## Scripting

In Maya with the toolkit installed, `maya_fo4` is importable once the toolkit window has been opened (or with the installed `hax_exporter_data\fo4` folder on `sys.path`):

```python
from maya_fo4.mocap import matcher, metrics, cleanup
res = matcher.retarget_fbx(r"<mocap folder>\DoorEnter_LH_UE5.FBX", rig_namespace="",
                           options={"arms": "fk", "legs": "ik", "root_motion": "auto"})
first, last = res["clip_range"]
m = metrics.measure(res["_info"], res["_preset"], "", first, last)
print(metrics.verdict(m))
```

`matcher.DEFAULT_OPTIONS` lists every option. `matcher.preview_fbx` places and calibrates a source without connecting it. `matcher.find_rigs()` lists the rigs in the scene from their `fo4RigInfo` nodes, and `matcher.rig_tools(namespace)` returns the rig's `fo4_rig_tools` module or raises with the folders it looked in.

## Limits

- The matcher itself must have its window open; the panel opens it. Closing it during a run stops the run with an error; one Ctrl+Z removes what the run did.
- Saving a scene made from `FO4_Rig_Final.ma` into another folder: the rig references are stored by bare file name, so keep animation scenes in the rig's folder or re-point the references (Reference Editor) after Save As.
- IK arms follow the source hands exactly but take the elbow direction from the matcher's pole vector, which differs from the source elbow by about 13 to 17 degrees on average. Keep arms in FK unless you need hand contact.
- The matcher's own "Extra" checkbox (FKExtra controls) is available as a script option only (`options={"extra": True}`); it gives the same result on the human rig.
- Kneeling and sitting clips: with legs in IK the feet land on the source's contacts but the thighs and calves can point 15 degrees (human) to 35 degrees (power armor) away from the source's, because the leg proportions and hip width differ. Set Legs to FK for those clips when the leg shape matters more than the contacts.
- The head keeps the offset between the source's reference head and the rig's build pose head (the UE skeletons have no head end joint to align it), so the head can read tilted compared with the source. Adjust `FKHead_M` on a layer if it matters.
- A file without a T pose frame takes its rest from the bind pose; a bind pose with curled fingers can leave the hand rolled by a constant (13 degrees on `REF_HeavyAttack`).
- Fingers are transferred when the source has them; the thumb's first joint differs most between skeletons.
- Nothing here has been checked in the running game.
