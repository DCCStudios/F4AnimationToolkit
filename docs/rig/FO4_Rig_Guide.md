# FO4 rig guide

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

Scene: `<toolkit folder>\FO4_AdvancedSkeleton_Rig.ma`. Maya 2025, AdvancedSkeleton 6.945, 30 fps, 1 Maya unit = 1 game unit. The character stands y up, faces +Z, and is 120.8 units tall at the head joint.

This guide assumes you know `Skyrim_Basemesh.0037.ma`. The body rig is the same AdvancedSkeleton setup with the same build options (game engine, offset parent matrix, sub controllers). The parts that differ are listed first.

## Which file to open

| File | Use |
|---|---|
| `FO4_Rig_Final.ma` | Start here. A small scene that references the rig and the environment, with 30 fps, the playback range and the camera set. Save As from it for every new animation. |
| `FO4_AdvancedSkeleton_Rig.ma` | The rig itself. Never animate in it. The build script rewrites it, and every scene that references it picks up the new version on its next open. |
| `FO4_Environment.ma` | Floor and space markers, referenced by the final scene. Swap or unload it in the Reference Editor, or hide it with `ENV:Environment.visibility`. |
| `FO4_Rig_Fit.ma` | The AdvancedSkeleton fit (rig 1.2.0). Open it to change the fit with AS's Fit tools, then rebuild; see "Editing the fit (AS Rebuild)". |

Keep the files in one folder, with its `textures\` and `as_selector\` subfolders. The rig scene finds its textures by paths relative to its own folder, so the folder can move as a whole.

Where animation scenes may live (rig 1.3.0). The final scene references the rig and the environment as `$FO4RIG_ROOT/FO4_AdvancedSkeleton_Rig.ma` and `$FO4RIG_ROOT/FO4_Environment.ma`:

* With the environment variable `FO4RIG_ROOT` set to the rig folder, Save As from the final scene into any folder; the scene finds the rig wherever it is saved. The F4 Toolkit's installer writes it into `Maya.env` and the toolkit sets it at start (`tools\fo4rig_root.py`; calls in the report, "Revision 7 follow-up"). Without the toolkit: one line `FO4RIG_ROOT = <your rig folder>` in `Documents\maya\2025\Maya.env`, or `import fo4_rig_tools as frt; frt.set_rig_root()` for the current session.
* Without it, Maya finds the rig only next to the scene. A scene saved elsewhere then opens with its rig reference unresolved; skip the missing file, then `frt.repair_rig_references()` (or the toolkit's repair button) sets the variable and loads the rig with every key and set value the scene holds.
* A moved rig folder needs nothing: the shipped final scenes find the files next to themselves when the variable is unset or names another folder. Update the variable after a move.

Measured in Maya 2025 for revision 7: bare file names (rig 1.2.0 and earlier) broke case two; the variable passes both, see `docs\research\06_rig_build_report.md`, Revision 7.

The rig comes in without a namespace, as in `Skyrim_BaseRig_Final.mb`, so node names are the plain names in this guide. For a paired animation reference the rig a second time with a namespace (File, Create Reference, namespace `B`). Everything works per rig: `B:Weapon_R.space`, `B:Main.weaponRest`, and the helper functions take the namespace from the control name or a `namespace="B"` argument.

A rebuilt rig keeps control names, attribute names, enum orders, rotate orders and defaults. The build compares them against `FO4_AdvancedSkeleton_Rig.manifest.json` and refuses to write a rig that would break existing scenes. Changes you make to the referenced rig inside an animation scene (keys, an unlocked channel, a set value) are stored in that scene and are applied again each time it opens. They do not change the rig file.

Rig version 1.1.0 (revision 5) made 837 channels non-keyable on purpose, see "Channels that are not keyable". Keys you already have on them still play.

Rig version 1.2.0 adds the Pip-Boy, `View_M.pipboy` and `View_M.bodyMesh`, the fit scene and fixes for three AdvancedSkeleton tools (Rebuild in this scene, Bake Controls to ExtraControls, Remove Unused Attributes). Nothing was removed or renamed. See "AdvancedSkeleton tools on this rig".

Rig version 1.3.0 (revision 7) adds the rest of the default game head (rear of the head, eyes, eyelashes, mouth and teeth, and the default hair behind `View_M.hair`), the game textures on every display mesh, `fo4RigInfo.meshSources`, and the FO4 controls in AdvancedSkeleton's own Picker and in a Selector page. The only new control attribute is `View_M.hair`. See "Head parts", "Textures" and "AdvancedSkeleton tools on this rig".

Rig version 1.4.0 (control panel pass) adds a master control `Master_M` above `Main` (the Skyrim rig's layout: `Main` is now the sub control and no longer moves the game `Root`), the Vault 111 suit as the default outfit (`View_M.outfit`), the game's hair colours (`View_M.hairColor`, default black), a switch for the AnimObject control curves (`View_M.animObjectControls`, default Hidden), a gear-shaped `View_M`, bigger `Main` and COG controls, line widths by control class, a layout for AdvancedSkeleton's Control Panel (`Panel3D`), and the limbs open in IK in the final scene. New attributes only, plus four changed defaults: `FKIKArm_L/R.FKIKBlend` and `FKIKLeg_L/R.FKIKBlend` now default to 10 (IK). The values saved in the rig file are unchanged, so a scene made on an older rig keeps its blends. See "Master and sub controls", "Outfit", "Hair colour", "AnimObject controls" and "AdvancedSkeleton tools on this rig".

Rig version 2.0.0 gives every control its game joint's axes (see "Control axes"). Rig version 2.1.0 makes the IK hand and foot controls (`IKArm_L/R`, `IKLeg_L/R`) and their `IKExtra` controls joints: they still turn about the game hand or foot axes, and their translate channels are world X, Y and Z again, so `IKLeg_L.translateY` is up. No control or attribute was removed or renamed. Scenes with IK keys made on 2.0.0 need `frt.convert_scene_axes(namespace, source="2.0.0")` once (the F4 Toolkit offers it); see "Control axes".

Do not move, rotate or unlock the top node `Group`. It is locked. AdvancedSkeleton feeds world matrices into its deformation joints, so a transform on `Group` reaches them twice and the exported pose changes (by up to 7 units on the AS spine). Place the character with `Master_M` (everything, the game Root included) or `Main` (the body, not the Root).

## What changed from the Skyrim rig

| Topic | Skyrim rig | FO4 rig |
|---|---|---|
| Scale | 2.54 on the top joint, character about 332 units tall | No scale anywhere. Controls are about 0.4 times the size you are used to. |
| Root motion | `FKroot_M` and the AS `root` joint | `RootMotion_M`, a control under `Master_M` that drives the game `Root` bone |
| Master and sub | Outer `Root` ring (master) above AS's `Main` (sub) | `Master_M` (master) above AS's `Main` (sub), the same layout (rig 1.4.0) |
| Weapon | `WEAPON_R` with `SPACESWITCH` | `Weapon_R.space` with four spaces. `WeaponLeft_L` and every weapon part control have a `space` too. |
| Twist controls | `ElbowPart1_LCtrl`, `ElbowPart2_LCtrl`, `ShoulderPart1_LCtrl` plus separate ring gizmos | `TwistForeArm2_L`, `TwistForeArm3_L`, `TwistUpperArm1_L`, `TwistUpperArm2_L`. Each one is a ring you rotate directly. |
| Twist toggle | `FKIKArm_L.autoForearmTwist` switched all three | `autoForearmTwist` switches the two forearm rings, `autoUpperArmTwist` the two upper arm rings |
| Twist offset | The gizmo's rotation fed `twistOffset`, so you keyed the gizmo | `twistOffset` is a free keyable attribute and the ring's own rotateX adds on top of it |
| Bone lengths | Game joints followed the AS joints in position too | Only 37 bones can translate. All limb, spine and finger bones are rotation only and keep their vanilla length, plus a Bone Offset when an imported clip holds another one (see Bone lengths a clip holds). |
| Skirt, jaw, eye, camera FK chains | Present | Not built. FO4 has no such bones in this skeleton. The camera bones have their own controls. |
| Leg twist joints | One per thigh and calf | None. The FO4 animation skeleton has no leg twist bones. |
| Fit skeleton | Joints kept under `Group|FitSkeleton` | Joints removed from the scene, see "Rebuilding" |

## Scene layout

```
Group
    FitSkeleton            AS option attributes only, no fit joints
    MotionSystem           AS controls, plus FO4Extras (all FO4 controls) and FO4TwistSystem;
                           MasterSystem|Master_M|MainSystem|Main (rig 1.4.0: the master carries AS's Main)
    DeformationSystem      AS joints. Nothing is skinned to them.
    Geometry
        male               body, hands, face, rear of head, eyes, eyelashes, mouth; male_hairGroup (hair);
                           first person meshes in a hidden subgroup.
        female             same, hidden. Switch with Main.bodyMesh.
        pipboy             the two Pip-Boy models
fo4_game_space             the 145 game joints in game axes. Hidden layer fo4_skeleton_lyr.
picker_biped:Group, picker_fo4:Group
                           AdvancedSkeleton picker tabs (rig 1.3.0), 200 units below the floor
Panel3D                    layout for AdvancedSkeleton's Control Panel (rig 1.4.0), hidden
```

The meshes are skinned to the game joints. Every one of the 95 animated game joints follows the rig through one constraint named `<joint>_fo4Drive`. For the 37 bones that translate in vanilla animation it is a `parentConstraint`. For the other 58 it is an `orientConstraint`, and the joint's translate channels are locked at rest. What you see on the game skeleton and the mesh is what an export holds. The other 50 game joints (the `_skin` helpers, `CamTargetParent`, `CharacterBumper`) are not animated in the game and stay at rest.

The geometry layers are reference layers, so you cannot select a mesh by accident. Set a layer to normal in the Layer Editor if you need to pick vertices.

## Body controls (AdvancedSkeleton)

These behave as in the Skyrim rig. Bone names are the game names.

| Control | Drives |
|---|---|
| `Master_M` | Everything, the game `Root` included (rig 1.4.0). Scale locked. |
| `Main` | Every control and body bone, not the game `Root` (rig 1.4.0; everything before). Its scale is locked: the game has no bone scale. |
| `FKIKArm_L/R`, `FKIKLeg_L/R` | `FKIKBlend` 10 is IK, 0 FK. Rig 1.4.0: the final scene opens with arms and legs in IK (the Skyrim final rig does too), the attribute defaults and AS's Go to Build Pose give IK, and the rest pose in IK equals the FK rest pose (largest difference 5e-7). The rig file keeps the arms' saved FK value, so scenes made on an older rig keep their blends. |
| `RootX_M` | The whole body. The `COM` bone follows this control in translation and rotation. It is the only control that moves the body. |
| `FKRoot_M`, `HipSwinger_M` | The orientation of `Pelvis`. The hip swinger turns the pelvis and leaves `COM` and the chest alone. `FKRoot_M` also carries the FK spine controls, as in any AS rig. Translating `FKRoot_M` does nothing to the game skeleton: `Pelvis` does not translate in the game. |
| `FKIKSpine_M` | `FKIKBlend` 0 is FK spine (default), 10 is IK spine |
| `FKSpine1_M`, `FKSpine2_M`, `FKChest_M` | `SPINE1`, `SPINE2`, `Chest` in FK |
| `IKSpine1_M` to `IKSpine3_M`, `IKhybridSpine1_M` to `IKhybridSpine3_M` | The same spine bones in IK |
| `FKNeck_M`, `FKHead_M` | `Neck`, `HEAD`. `FKHead_M.Global` at 10 keeps the head's world orientation when the chest turns. |
| `FKScapula_L/R` | `LArm_Collarbone`, `RArm_Collarbone` |
| `FKIKArm_L/R` | `FKIKBlend` 0 is FK (default), 10 is IK. Also holds the twist toggles. |
| `FKShoulder`, `FKElbow`, `FKWrist` `_L/R` | `UpperArm`, `ForeArm1`, `Hand` |
| `IKArm_L/R`, `PoleArm_L/R` | The same arm bones in IK |
| `FKIKLeg_L/R` | `FKIKBlend` 10 is IK (default), 0 is FK |
| `IKLeg_L/R`, `PoleLeg_L/R` | `Thigh`, `Calf`, `Foot`. `IKLeg.roll` is the foot roll attribute. |
| `RollHeel`, `RollToes`, `RollToesEnd`, `IKToes` `_L/R` | Foot roll pivots and the toe |
| `FKHip`, `FKKnee`, `FKAnkle`, `FKToes` `_L/R` | Legs in FK. `Toes` drives `LLeg_Toe1` and `RLeg_Toe1`. |
| `FK<Thumb/Index/Middle/Ring/Pinky>Finger1` to `3` `_L/R` | `Finger11` to `13` (thumb), `21` to `23` (index), `31` to `33` (middle), `41` to `43` (ring), `51` to `53` (pinky) |
| `Fingers_L/R` | `spread`, `indexCurl`, `middleCurl`, `ringCurl`, `pinkyCurl`, `thumbCurl`, range -2 to 10 |

Every FK control has its `FKSub` control (turn on `subControl` on the FK control to show it). The `FKExtra` nodes are the usual AS offset groups.

AS tools work on this rig, in `FO4_Rig_Final.ma` and on a reference with a namespace. Tested in GUI Maya on both (revision 5): Go to Build Pose (back to the zero pose within 5e-7), FK to IK and IK to FK switch with align on both arms and both legs, Mirror right to left (left arm within 0.0095 units of the mirror image, which is the vanilla skeleton's own asymmetry; left foot 0.16, the same), and select all from the Selector (exactly the 271 controls). AS takes the namespace from the selection, so select a control of the rig you mean before Go to Build Pose or Mirror.

The AS switch with align moves the left game leg by 0.13 to 0.15 units (0.164 to 0.240 in the visual QA lane's poses), see "Foot lock". For a switch with no pop use the F4 Toolkit's match on the game bones, which is exact (4e-14 to 1.3e-6 units in the verifier):

```python
import fo4_rig_tools as frt
frt.switch_limb_exact("leg_L", "fk")     # or "ik"; also "leg_R", "arm_L", "arm_R"; key=True keys it
```

### Control axes (rig 2.0.0 and later; 2.1.0 and 2.1.0-pa current)

Every FK control (spine, neck, head, clavicles, arms, all fingers, legs, toes) and the IK hand and foot controls have their game joint's axes. Rotate a control 20 degrees about its X, Y or Z, and the game joint turns 20 degrees about its own X, Y or Z. For the FK controls the build applies this with AdvancedSkeleton's own Control Orient (Body tab, Detach and Attach). That creates `CustomOrient*` nodes and sets `customAxis`, so AS's FK/IK switch with align keeps working. `tools\fo4rig_axes.py` runs it in GUI Maya after stage 2. The IK hand and foot controls are joints since rig 2.1.0, see "IK hand and foot controls" below.

Exceptions:
- **COG (`RootX_M`), `Main` and `Master_M`** stay world aligned.
- **`IKToes`** keeps AS's axes. With a custom orient, AS's FK to IK align turned the toe 8.5 degrees on the right and 180 on the left.
- **Twist rings** take the game roll only. Their X stays on AS's bone axis, which is 1.24 degrees off the power armor upper arm twist bones and 0.03 degrees off on the human rig.
- **Rotate orders** stay AS's. AS's IK to FK align copies rotation values between nodes built with the control's order. Changing the order broke the switch, by 35 to 104 degrees.

The table is in `fo4RigInfo.controlAxes`: per control, the joint, the class, the rest offset, the translate frame (`translateOffset`), the rotate order and the mirror rule. Its `axesVersion` and `convertFrom` keys say which older rigs' animation needs converting (the F4 Toolkit reads them, or asks `frt.needs_axes_conversion(old_version)`).

The config key `control_axes_left` chooses the left side:
- **`game` (this build).** Both sides have the game axes. AS's own Mirror copies FK channels, so on its own it is wrong for FK limbs and fingers. `fo4_rig_tools.install_as_mirror_fix()` fixes it for the session without touching AS's files. The F4 Toolkit calls it at start, and any FO4 Control Panel button does too. The fix wraps AS's `asMirror`: AS runs unchanged, its proc text is read from AS's own file at runtime, and FO4 FK pairs get (-rx, -ry, +rz) afterwards. Every AS entry point is covered: Pose > Mirror, the Selector, the Picker, the hotkey, the AS window and the shelf. Other AS rigs in the scene get exactly AS's result. It re-wraps when AS sources its files again, it is one undo chunk, and it stands down with a warning on an unknown AS version. Without it, use the panel's MIRROR buttons or `frt.mirror_pose()`; the panel warns while AS's Mirror is unfixed.
- **`as_mirror`.** Right and middle controls have game axes. Left controls are AS's behaviour mirror of the right ones: a left control turns its joint about the same axis lines, with the sense flipped on X and Y for FK controls and on X and Z for IK. AS's Mirror is right everywhere.

Rebuilding with the other value needs no code change. You can also set the environment variable `FO4RIG_CONTROL_AXES_LEFT`.

On the arm, the vanilla elbow bends 31 degrees at rest in a plane whose normal is 7 degrees off the game forearm's Z, and AS's IK hinge follows that plane. If you bend an FK elbow about its control Z and then switch to IK, the upper arm roll differs by 5.79 degrees. That happens with AS's switch and with `frt.switch_limb_exact`, and the positions still match. No IK channel rolls the UpperArm joint itself: the twist rings drive only the twist bones. So a non-planar elbow bend cannot be represented in IK. A bend about AS's hinge switches exactly, and IK to FK is exact.

### IK hand and foot controls (rig 2.1.0 and 2.1.0-pa)

`IKArm_L/R`, `IKLeg_L/R` and their extra controls `IKExtraArm_L/R`, `IKExtraLeg_L/R` are joints. Their rotate channels turn about the game hand or foot joint's axes, as in 2.0.0. Their translate channels are world X, Y and Z at rest (with `Main` and `Master_M` unrotated), so `IKLeg_L.translateY` raises the foot. In 2.0.0 a translate key of -3 on that channel dropped the foot by 2.478 units; now it drops it by 3.

How it works (Verified in the build and the verifier). A transform cannot do this, because its rotate and translate channels share one frame. A joint's local matrix is rotate * jointOrient * translate, so `jointOrient` sets the rotate axes and translate stays in the parent's frame. The build (`tools\fo4rig_ikjoint.py`, in the axes step, config key `ik_control_joints`) leaves these controls out of Control Orient and rebuilds each one as a joint with the same name, attributes, connections, set membership and curve shape. `jointOrient` holds the game orientation. The IK control's `offsetParentMatrix` takes the extra control's turn back out, so its translate is world too. The sub control `IKSub*` keeps AS's frame through its own `offsetParentMatrix`, as AS's `CustomOrientReverse` node did in 2.0.0. AS's FK to IK target (`AlignIKToWrist_*`, `AlignIKToAnkle_*`) is re-aimed onto the control the way AS's own Attach does it.

What you see and use:
- The curves keep the world shape AdvancedSkeleton built them with, as in 1.4.0 (since rig 2.1.1; 2.0.0 and 2.1.0 had turned them with the control frames, see "Control curve shapes" below), and the channel box shows translate, rotate and the control's own attributes. No `jointOrient`, `radius` or other joint attribute is shown.
- The joints draw no bone (draw style None). With Show > Joints off the curves stay visible and selectable, and X-ray joints changes nothing.
- They carry the attribute `fo4ControlJoint` and sit in no joint set. The exporter, the toolkit, AS's deformation joints and `FO4_ExportJoints` never take them for skeleton joints.
- AdvancedSkeleton works on them unchanged, with no wrapper: FK/IK switch and align, foot roll and every IK attribute, poles, stretch and anti-pop, Go to Build Pose, T-pose, Mirror and Flip, Bake to ExtraControls, SwitchPivot, PivotControl, Parent constraints, Select all, the Picker, the Selector, the Control Panel and the MoCap Matcher. The numbers are in `docs\rig\AdvancedSkeleton_Compatibility.md`.

### Control curve shapes (rig 2.1.1 and 2.1.1-pa)

Every control curve has the world shape it had on rig 1.4.0, at rest: flat IK foot boxes around the feet, FK rings across their bones, the finger, hand and chest shapes as AdvancedSkeleton built them. Rigs 2.0.0 and 2.1.0 had turned 53 control curves with their new frames (the IK feet up to 28 units off on the human rig, 35 on the power armor). The axes step now records every control's world CVs before it changes any frame and writes them back afterwards (`tools\fo4rig_axes.py`, `capture_shapes` and `restore_shapes`). The record is `fo4RigInfo.controlShapeReference`, and the verifier checks every control against it within 1e-4. Measured against 1.4.0: all 193 human and 208 power armor controls within 1.4e-6. Only the curves changed. Controls, attributes, axes and the game skeleton did not.

Rig 2.2.1 reshapes a few curves on purpose, CVs only, from the config table `control_reshape` (`tools\fo4rig_reshape.py`). The collarbone arcs `FKScapula_L/R` and `FKSubScapula_L/R` used to lie over the base of the neck, half inside the body and the Vault suit collar. Rig 2.2.1 moved them 11 units out and 4 up; the user then found them floating out beside the head, so 2.2.3 brings them back: 8 units out and 2 up from the AS-built place, tilted 40 degrees about Z so the arc follows the shoulder slope. They now sit over the trapezius between the neck and the shoulder joint, 3 units further in and 3.5 lower at the top than in 2.2.1. In every outfit, both sexes, and with the collarbones turned 20 degrees each way, no point of them is inside a mesh, and the nearest mesh is 1.26 units away (the Vault 111 suit collar). The nearest other control curves are the neck ring (5.0 units) and the shoulder ring (5.1). The first person camera sees none of them at FOV 80 at rest, sighted, or in five vanilla hunting rifle clips (2.2.1 showed two points of the left arc in the reload). The power armor rig reshapes more (see the power armor guide). Those new shapes are the approved reference. The verifier proves that each reshaped control is its AS-built shape moved by its listed transform, and that no other control moved. Record: `fo4RigInfo.controlReshape`. Stills: `progress\rig_rev7\r7h_collar_*.png` (2.2.1) and `r7j_collar_front_*_<before|after>.png` (2.2.3).

Rule for control shapes (rig 2.2.2): a shape matches what it wraps and how the animator reads it.
- IK hands (`IKArm_L/R`): a cube in the control's own frame, which is the game hand joint's frame, centred on the control's rotate pivot (the wrist). Its faces are square to the hand's axes and it turns about its own centre with the rotate manipulator. Its size is the one the user approved in 1.4.0: edge 8.2642 units on the human rig, 12.2903 on the power armor rig. (2.1.1 had put the hand boxes back to AS's world-aligned cube. 2.2.2 turned them onto the hand's axes but also wrapped the hand, which made them larger and moved their centre 5.6 units toward the fingers. 2.2.3 keeps the orientation and goes back to the 1.4.0 size, centred on the pivot.) On the power armor rig the cube is at most 31 % inside the armor in any mesh mode. On the human rig the left cube is 23 % inside the Pip-Boy and the right one 3 % inside the hand. The `IKExtraArm` joints have no shape.
- IK feet (`IKLeg_L/R`): flat on the ground around the foot's footprint, as fixed in 2.1.1 and enlarged on the power armor rig in 2.2.1, not tilted with the foot joint.
- FK rings, fingers, toes and twist rings: perpendicular to their bone, which on this rig is one of the control's local axes. A measurement of every ring against its control's axes found these off by more than 5 degrees after the axis change, so 2.2.2 turns them onto the nearest axis about their own pivot: the finger tip rings (`FK*Finger3`, 28 to 40 degrees on the human rig), `FKAnkle` (34), `FKChest_M` (9.7) and `FKWrist` (5.8). The rest were within 5 degrees; twist rings are exact.
- Poles, COG, `Main`, `Master_M`, the view gear and other world style controls: world aligned.

The camera's control `Camera_M` (rig 2.2.2): its frustum used to sit on the eye with its bottom edge at eye height a few units in front, so the first person camera saw that edge as a thin pink line across the picture. The curve now sits behind the eye plane and above the head (human 14 up and 5 back, power armor 20 up and 6 back): no first person FOV the rig offers (10 to 160 degrees, sighted preview included) shows it, it stays clear of the skull (2.9 units) and of the power armor helmet (7.1), and it is selectable from the side, three quarter and back views. `CamTarget_M` marks the point the third person camera aims at, in front of the face, so the first person camera sees it whenever it is shown; it is hidden by default (`View_M.camTargetControl`). On the power armor rig the 2.2.1 head rings had grown into the first person view; they are tilted 20 degrees front down and stay out of it at the default FOV. Stills: `progress\rig_rev7\r7i_*.png`.

Scenes animated on an older rig: point the rig reference at the new rig, then run `frt.convert_scene_axes(namespace, source=<old version>)` once. The F4 Toolkit offers this ("Convert scene to rig axes") and passes the version it recorded for the scene. Without `source` the function reads that record (node `fo4ToolkitScene`), else assumes a rig older than 2.0.0.
- From 1.3.0 or 1.4.0 (`source="1.4.0"`): every control's rotation keys become M * L * inverse(M), with M the control's rest offset. Translation keys keep their values on the IK controls and are turned into the control's new frame on FK controls with translate keys.
- From 2.0.0 (`source="2.0.0"`): only the IK hand and foot controls and their extra controls change. Rotation keys keep their values, and translation keys become t * O, with O the 2.0.0 frame.
- The scene's fileInfo records the conversion (`fo4ConvertAxes`), and a second conversion for the same rig version is refused unless `force=True`.
- Missing channel keys are inserted, and a stepped key steps all three channels.
- Tangents follow the converted motion.
- Where an Euler curve between keys drifts more than 0.05 degrees from the converted motion, a key is added on that frame.
- Animation layers are converted against the new curves below them.

Measured against the game joints:

| Test scene, converted to 2.1.0 | Before conversion | After, at key frames | After, at half frames | Keys added |
|---|---|---|---|---|
| Human, from 1.4.0 | 29.7 units, 105 degrees | 0.037 units, 0.069 degrees | 0.046 units, 0.066 degrees | 294 |
| Human, from 1.3.0 | same as 1.4.0 | same | same | same |
| Human, from 2.0.0 | 16.4 units, 41.8 degrees | 0.0039 units, 0.0064 degrees | 0.027 units, 0.085 degrees | 18 |
| Power armor, from 1.4.0-pa | 36.9 units, 105 degrees | 0.040 units, 0.056 degrees | 0.050 units, 0.048 degrees | 354 |
| Power armor, from 2.0.0-pa | 14.5 units, 40.4 degrees | 0.0034 units, 0.0025 degrees | 0.023 units, 0.038 degrees | 30 |

The test scenes (`tools\research\convert_axes_test.py`) have every control class, six tangent types, an additive layer and a keyed space switch. "Key frames" are the key times of any control, so a converted control is often between its own keys there; the remaining error is spline interpolation between keys.

### Channels that are not keyable

Since rig version 1.1.0 these AS channels are not keyable and do not show in the channel box. None is locked: Go to Build Pose and the FK/IK switch still write them.

| Channels | Why |
|---|---|
| Scale on every AS control | The game has no bone scale. Most scale channels move nothing; the others only shear child rotations or stretch AS joints. |
| Translate on `FKShoulder`, `FKElbow`, `FKWrist`, `FKHip`, `FKKnee`, `FKAnkle`, `FKToes`, `FKNeck`, `FKHead`, the finger FK controls, and their `FKSub` and `FKExtra` controls | Those game bones only rotate, so the channels move no bone (tested in default, FK, IK and posed states). |
| Every channel of `FKSubToesTemp_L/R`, rotate on `IKcvExtraSpine*` and `PoleExtra*` | They move no bone. |

Still keyable and tested not to tear the game skeleton (rotation-only bones keep their length, no bone gets scale or shear): translate on `FKRoot_M`, the FK spine and chest, `FKScapula_L/R`, every IK control, the pole vectors and the foot roll controls, and all custom attributes. Translating `FKScapula_L/R` moves the collarbones, which translate in first person clips. `stretchy`, `Lenght1`, `Lenght2`, `Fatness` and `volume` move AS joints but not the game skeleton; vanilla clips do not stretch limbs.

### Foot lock

The left leg is a mirror of the right in AS, and the vanilla left leg is not: its knee joint sits 0.52 units from the mirrored right knee. A game leg that only copies the AS leg's rotation, with vanilla bone lengths, puts the left foot up to 0.31 units off the AS ankle.

`FKIKLeg_L/R.footLock` (keyable, 0 to 1, default 1) fixes that in IK. With the leg in IK the game leg is solved with its own bone lengths so the game foot sits on the AS ankle (within 0.00004 units), in the orientation of the AS ankle. The knee points where the pole vector puts it. The game knee angle differs from the AS knee by less than 0.15 degrees, and by 0.4 degrees just before the leg is straight. Past full reach the leg is straight and aimed at the target.

In FK the lock does nothing: the game leg follows `FKHip`, `FKKnee` and `FKAnkle` exactly, about any axis, and the left foot shows the 0.31 unit offset (0.17 typical). Between FK and IK the two results blend with `FKIKBlend`.

One thing to know: an AS FK/IK switch with align keeps the AS leg in place, and the left game leg then moves by that offset (0.15 units in the test pose), because it follows in one mode and is solved in the other. The right leg and both arms switch without a pop. Use `frt.switch_limb_exact` (above) for a pop free switch, or set `footLock` to 0 if you need that more than a planted foot.

Imported clips: in IK the left knee joint sits about 0.44 units from where a source clip has it (the vanilla left leg is not the mirror of the right one), and a calf placed by the solve can differ from the source clip by 6 to 10 degrees while the foot is exact. Import in FK when the knee itself must match the clip.

## FO4 controls

All of them live under `MotionSystem|FO4Extras`. Each sits in an offset group, has zero channels at rest, and drives exactly one bone. Scale is locked on all of them. The weapon and anim object controls also have a zero pose group (rig 2.2.8, see "Zero pose groups"): after an import or a weapon import they read zero in the pose they hold, not only at rest.

| Control | Bone | Follows | Shape, colour | Main switch |
|---|---|---|---|---|
| `RootMotion_M` | `Root` | `Main` | ring with four arrows on the floor, green | `rootMotionVis` |
| `Weapon_R` | `WEAPON` | space switch, default right hand | cube at the right hand, orange | `weaponVis` |
| `WeaponLeft_L` | `WeaponLeft` | space switch, default left hand | cube at the left hand, orange | `weaponVis` |
| `WeaponBolt_R`, `WeaponExtra1_R` to `WeaponExtra3_R`, `WeaponMagazine_R`, `WeaponOptics1_R`, `WeaponOptics2_R`, `WeaponTrigger_R`, `WeaponIKTargetL_R`, `WeaponIKTargetR_R`, `WeaponIKTargetLMirror_R`, `WeaponIKTargetRMirror_R` | the bone of the same name | space switch, default `Weapon_R` | small shapes, light orange | `weaponPartsVis`, off by default |
| `WeaponMagazineChild1_R` to `WeaponMagazineChild5_R` | the bone of the same name | space switch, default `WeaponMagazine_R` | small diamonds | `weaponPartsVis` |
| `AnimObjectA_M`, `AnimObjectB_M` | `AnimObjectA`, `AnimObjectB` | `RootMotion_M` | cubes at the origin, green | `animObjectsVis` |
| `AnimObjectL1_L` to `AnimObjectL3_L` | `AnimObjectL1` to `L3` | left hand | diamonds, three sizes, green | `animObjectsVis` |
| `AnimObjectR1_R` to `AnimObjectR3_R` | `AnimObjectR1` to `R3` | right hand | diamonds, three sizes, green | `animObjectsVis` |
| `PipboyBone_L` | `PipboyBone` | the `LArm_ForeArm3` twist frame | ball, cyan | `helpersVis` |
| `RibHelper_L`, `RibHelper_R` | `L_RibHelper`, `R_RibHelper` | chest | balls, cyan | `helpersVis` |
| `Camera_M` | `Camera` | `RootMotion_M` | frustum at head height, purple | `cameraVis` |
| `CameraControl_M` | `Camera Control` | `RootMotion_M` | large diamond at the origin, purple | `cameraVis` |
| `CamTarget_M` | `CamTarget` | `RootMotion_M` | ball at head height, purple | `cameraVis` |

Several weapon part bones share the weapon's origin at rest (`WeaponExtra2`, `WeaponExtra3`, `WeaponOptics2` and the four IK targets). Their controls have different sizes and shapes so you can pick them apart. The outliner is the sure way.

The part controls share the suffix `_R` because they hang off the right hand weapon. AS Mirror finds no `_L` partner for them. Swap mirrors the weapon and its parts onto themselves; R2L and L2R leave them where they are (see "Mirror and the IK spaces").

### Root motion

`RootMotion_M` follows `Master_M` (rig 1.4.0; it followed `Main` before). Move `RootMotion_M` and only the `Root` bone and the things in root space move (`AnimObjectA`, `AnimObjectB`, `Camera`, `Camera Control`, `CamTarget`). The body stays where its controls put it, because every body bone is constrained in world space. The exported local transform of `COM` changes to compensate.

Two ways to make a moving clip:

1. Animate the body travelling through the scene with `RootX_M` and the IK feet, then animate `RootMotion_M` to follow the hips on the ground. This is the usual way.
2. Animate in place and translate `Master_M`. The root follows `Master_M` with no extra key. (On rig 1.3.0 and earlier this was `Main`.)

### Master and sub controls (rig 1.4.0)

The same layout as the Skyrim rig (`Skyrim_Basemesh.0037.ma`, measured): an outer master control carries AdvancedSkeleton's `Main`, and the game root follows the master, not `Main`.

| Control | Moves | Leaves behind | Shape |
|---|---|---|---|
| `Master_M` | everything: the control rig, the game `Root` and every game bone | nothing | white double ring with four arrows on the floor, 1.20 times the character height across (as the Skyrim master), arrows to 1.34 |
| `Main` (sub) | every control and every body bone | the game `Root` and the bones that follow `Root` in game (`AnimObjectA`, `AnimObjectB`, `Camera`, `Camera Control`, `CamTarget`) | AS's ring, 1.00 times the height across (as the Skyrim `Main`) |

Moving `Main` by (50, 0, 30) and 45 degrees leaves `Root`'s world matrix unchanged and moves the other 89 bones rigidly; moving `Master_M` moves all 95. "World" space of the weapon and part switches is `Main` (the Skyrim rig's `camera_WORLD` hangs under its `Main` too), so a World-space weapon goes with the body. Export: a `Main` offset shows as body animation relative to `Root`, root motion comes from `Master_M` plus `RootMotion_M`, and the exporter's first frame alignment takes a constant `Master_M` offset out (tested with the toolkit's exporter, report, "Revision 7, control panel"). An animation scene made on rig 1.3.0 looks the same after the update: `Master_M` sits at rest. If that scene moved or keyed `Main` to place the character, the game `Root` stays at the origin now and the body carries the offset; move the character with `Master_M` instead.

The COG control `RootX_M` is 0.485 times the height across (the Skyrim rig's proportion), outside the body silhouette.

Line widths by control class: `Master_M` 3, `Main` and `RootX_M` 2.5, FK controls 2, FK fingers 1.5, IK, pole and foot roll controls 2, twist rings 1, `View_M` 2, other FO4 controls 1.5. Stills: `progress\rig_rev7\r7d_main_controls_*.png`, `r7d_cog_control.png`, `r7d_control_thickness_*.png`.

### View control, first person camera and mesh modes

`View_M` is the gear shaped control beside the head (a Vault-Tec gear since rig 1.4.0: ten flat-topped teeth and a round hole, facing front; a frustum before). It does not move. Its attributes:

| Attribute | Default | Effect |
|---|---|---|
| `meshMode` | ThirdPerson | ThirdPerson: body, hands, head (face and every head part, hair when `hair` is Shown), third person Pip-Boy. FirstPerson: only the first person arm meshes and the first person Pip-Boy, as the game draws first person. HeadHidden: body, hands, third person Pip-Boy, no head part. Hidden: no meshes. Works for male and female. |
| `hair` | Hidden | Hidden or Shown (rig 1.3.0): the race's default hair (male `HairMale01`, female `HairFemale01`). Channel box, not keyable. Off by default so the head shape reads clearly; `meshMode` still applies. |
| `pipboy` | Shown | Hidden or Shown (rig 1.2.0). Channel box, not keyable. Shown is the default because the player wears the Pip-Boy in vanilla; set Hidden for NPC style work. `meshMode` still picks which Pip-Boy model shows, and Hidden mode hides it. |
| `bodyMesh` | male | The same switch as `Main.bodyMesh` (a proxy, rig 1.2.0), so every mesh switch is on this one control. `Main.bodyMesh` still works. |
| `outfit` | Vault111 | None or Vault111 (rig 1.4.0): the clothes the character wears, see "Outfit". Channel box, not keyable. `Main.outfit` is a proxy of it, as with `bodyMesh`. |
| `hairColor` | JetBlack | The game's 22 vanilla hair colours (rig 1.4.0), see "Hair colour". Channel box, not keyable. |
| `animObjectControls` | Hidden | Hidden or Shown (rig 1.4.0): the curves of the eight AnimObject controls, see "AnimObject controls". Channel box, not keyable. |
| `fov` | 80 | The game's first person FOV number: the horizontal angle of a 16:9 picture (50.53 degrees vertical). |
| `nearClip` | 1.0 | Near plane of the first person camera, game units |
| `sightedBlend`, `zoomOffsetX/Y/Z` | 0 | Preview of aiming down sights: moves the eye by blend x (x right, y forward, z up). Typical: iron sights about (0, 0, -0.25), scopes (0, -5, 0). It is a preview only and never exports. |
| `orbitYaw`, `orbitPitch`, `orbitDistance` | 180, -8, 160 | The third person convenience camera |
| `worldFov`, `cameraVis` | 70, on | Information, and the camera icons |
| `crosshair` | on | **Crosshair (first person).** A white crosshair at the centre of the first person picture (human rig 2.2.9, power armor 2.2.7-pa). Channel box, not keyable. |
| `cameraHandle` | on | **Camera handle (first person).** The camera icon in the top left of the first person picture. Click it to select `Camera_M`. Channel box, not keyable. |
| `crosshairFollowsCamera` | off | **Crosshair follows camera** (human 2.2.13, power armor 2.2.11-pa). Off: the crosshair keeps the aim of the unanimated camera. On: it stays at the picture centre, as the game's HUD crosshair does. |

`FirstPersonCam` sits exactly on the game `Camera` bone and looks where the game camera looks, so animate the camera with `Camera_M`. `CameraControl_M.translateZ` is added to the FOV, in degrees, as the engine does: key it to animate FOV. X and Y of that bone drive an image space effect in game and show nothing in Maya.

Maya cannot switch what a viewport looks through from an attribute. Use the panel menu (Panels, Perspective, FirstPersonCam) or:

```python
import fo4_rig_tools as frt
frt.look_through(first_person=True)     # and frt.look_through(False) to go back
frt.set_mesh_mode("FirstPerson")
```

#### Selecting and steering the first person camera

![The first person view with the .44 revolver: the camera handle top left and the crosshair at the centre. Control curves are hidden for the picture.|640](../../hax_fo4/docs/images/fp_camera_handle_and_crosshair.png)

You can select and move the camera without leaving the first person view:

1. **Look through `FirstPersonCam`.**
2. **Click the camera handle** in the top left of the picture. It is a shape on `Camera_M`, so the click selects `Camera_M`.
3. **Steer with Maya's Alt navigation** while `Camera_M` is selected:
   - *Alt + left drag* turns the view about the eye.
   - *Alt + middle drag* moves it sideways.
   - *Alt + right drag* moves it forward.
4. **Let go.** The move lands on `Camera_M`, where you key it like any control. It exports with the clip.

Good to know:

- **Nothing else moves the camera.** With `Camera_M` not selected, Alt navigation in this view does nothing. That keeps a stray tumble from changing your animation.
- **Steering needs the F4 Toolkit open** (human rig 2.2.12, power armor 2.2.10-pa). With it closed the camera stays held. The handle still selects `Camera_M`, and the move and rotate tools still work on it.
- **The crosshair and `Camera_M`.** By default the crosshair shows where the camera aims with `Camera_M` at rest, so you can see how far an animated camera turns away. Turn on `crosshairFollowsCamera` to keep it at the picture centre.
- The F4 Toolkit guide, Rig utilities, has the details on keys and undo.

For first person work you normally want three things together: `meshMode` FirstPerson, look through `FirstPersonCam`, and `Main.weaponRest` FirstPerson. They are separate switches on purpose.

`ThirdPersonCam` orbits `CamTarget` at FOV 70. It is approximate: the game's boom distance and offsets were not read from the game.

What Maya cannot show: camera shake (an annotation effect in game). `StartAnimatedCamera.<node>` makes the game leave first person and follow that node on the third person skeleton. A camera bone pitch during a clip probably also bends the arms a little in game through the behavior graph's pitch additive. First person melee idles put the hands below the bottom of an 80 degree frame even though the pose is right, so that framing is not a rig fault.

### Pip-Boy

The rig carries the player's Pip-Boy as display geometry, like the game: `Fallout4.esm` gives the worn Pip-Boy (ARMO `Pipboy`, ARMA `PipboyAA`) `Pipboy\CharacterAssets\PipboyLowPlayer.nif` in third person and `Pipboy\CharacterAssets\Pipboy.nif` in first person, the same files for both sexes. Both are rigid models the game hangs on the `PipboyBone` skeleton node, so in Maya each is one mesh (`pipboy_thirdPerson`, `pipboy_firstPerson` under `Group|Geometry|pipboy`) bound to `PipboyBone` alone. Animate the bone with `PipboyBone_L` as before; the Pip-Boy follows exactly.

The Pip-Boy's own moving parts (clasps, hinge, knobs, buttons, needles, tape deck lid) hang off nodes of the Pip-Boy file that the game animates with the Pip-Boy's own behaviour graph, not with character clips. The human skeleton has none of them, so in Maya they sit at their rest position. Nothing of the Pip-Boy is in `FO4_ExportJoints`.

On the female body the Pip-Boy sits a little loose round the slimmer forearm (the game uses the same model for both); no part of the arm shows through it. Stills: `progress\as_compat\pipboy_*.png`.

Tools read the switches by name from `fo4RigInfo.meshVisibility` (`control`, `meshMode`, `pipboy`, `bodyMesh`, `bodyMeshSource`, names and defaults; since rig 1.3.0 also `hair`, `hairNames`, `hairDefault`, `hairGroups`, `headParts`; since 1.4.0 `outfit`, `outfitNames`, `outfitDefault`, `outfitGroups`, `outfitGates`, `hairColor`, `hairColorNames`, `animObjectControls`), or `frt.mesh_visibility()`, `frt.set_pipboy(shown)`, `frt.set_hair(shown)`, `frt.set_outfit(name)`, `frt.set_hair_color(name)`, `frt.set_anim_object_controls(shown)`.

### Outfit (rig 1.4.0)

The character wears the Vault 111 suit by default, as the player starts the game. From `Fallout4.esm`: ARMO `Armor_Vault111Clean_Underwear` (0976B7, biped slots 33 body and 36 to 40) with the addon ARMA `AAVault111SuitClean` (0976B6, slot 33), whose models are `Clothes\Vault111Suit\Vault111Suit.nif` (male), `FemaleVault111Suit.nif`, `VaultSuit1stPerson.nif` and `FemaleVault111Suit1stPerson.nif` (first person). The NIFs carry the dirty suit materials; the addon's material swaps (MSWP `VaultSuit111Clean`, `VaultSuit111CleanF`) put the clean ones on, the "111" decal on the back included, and the rig applies them the same way.

Slot 33 is the body: the race's naked skin gives it to `NakedTorso` (the body and the first person body), while the hands (slots 34, 35), head, head parts, hair and Pip-Boy are separate. So with the suit on, the nude body and the first person body are hidden and everything else stays, as in game. The first person suit holds the sleeves; the first person hands stay. The suit is skinned with the NIF's own weights and bind data and follows the game's linear blend (within 0.00001 units). Nothing of it is in `FO4_ExportJoints`. With the suit hidden (`outfit` None) the rig is the 1.3.0 body. `frt.set_outfit("None")`, `frt.set_outfit("Vault111")`. More outfits are entries in `CONFIG["outfits"]` (name, male, female and first person NIFs, slots, material swap). Stills: `progress\rig_rev7\r7d_outfit_*.png`.

### Hair colour (rig 1.4.0)

The game colours hair through a palette: the hair texture is grey, and its green value picks a colour from one row of `haircolor_lgrad_d.dds`; the hair colour form (CLFM) chosen in the character creator names the row. `View_M.hairColor` offers the 22 vanilla colours of the human race in its order (`LightRed` to `Auburn`) and picks the same row, per pixel, in Viewport 2.0. Default `JetBlack` (HairColor13JetBlack). Before 1.4.0 the hair showed the material's own row, which is `LightRed` (the orange-blond). The ten Nuka-World colours are left out: their rows are not in the base game palette. `frt.set_hair_color("Blond")`. The default race has no eyebrows; the eyelashes keep their own texture. Stills: `progress\rig_rev7\r7d_hair_black_*.png`.

### AnimObject controls (rig 1.4.0)

`View_M.animObjectControls` shows or hides the curves of the eight AnimObject controls (`AnimObjectA_M`, `AnimObjectB_M`, `AnimObjectL1_L` to `L3_L`, `AnimObjectR1_R` to `R3_R`). Default Hidden: they clutter the view when no clip or prop uses them. Only the curves go: the controls stay selectable from the AS Picker, the Selector page, `fo4_selector` and the Control Panel, their keys still play, the game joints still follow, and props stay visible (the toolkit's Props tool hangs them on the game joints). Set Shown when a clip animates them or you attach a prop. `Main.animObjectsVis` still hides the whole AnimObject branch as before. `frt.set_anim_object_controls(True)`. Stills: `progress\rig_rev7\r7d_animobject_controls_*.png`.

### CamTarget control (rig 2.2.0)

`View_M.camTargetControl` shows or hides the curve of `CamTarget_M`, the third person camera target. Default Hidden, as with the AnimObject controls: only the curve goes, the control stays selectable from the AS Picker, `fo4_selector` and the Control Panel, its keys play and the `CamTarget` bone still follows it. Nothing else connects the camera to the target (no aim line), so the camera and camera control curves stay. `frt.set_cam_target_control(True)`. Power armor rig: the same. Stills: `progress\rig_rev7\r7g_cam_target_*.png`.

### Head parts

The base scene has the face only (`BaseMaleHead.nif`, `BaseFemaleHead.nif`). The game builds a head from the race's default head parts, read from `Fallout4.esm` (RACE `HumanRace`, HDPT records; `python tools\fo4rig_head_data.py` prints them):

| Part (HDPT) | Male file | Female file | In the rig |
|---|---|---|---|
| Face (`MaleHeadHuman`, `FemaleHeadHuman`) | `BaseMaleHead.nif` | `BaseFemaleHead.nif` | `<sex>_head` (base scene) |
| Rear of head (`...HeadHumanRearTEMP`) | `FaceParts\maleheadRear.nif` | `FaceParts\FemaleheadRear.nif` | `<sex>_headRear` |
| Eyes (`...EyesHumanHazel`) | `FaceParts\MaleEyes.nif` | `FaceParts\FemaleEyes.nif` | `<sex>_eyes`, hazel texture set as in game |
| Eyelashes (extra part of the eyes) | `FaceParts\EyeParts.nif` | `FaceParts\FemaleLashes.nif` | `<sex>_eyeLashes` |
| Mouth and teeth (`...MouthHumanoidDefault`) | `FaceParts\MaleMouth.nif` | `FaceParts\FemaleMouth.nif` | `<sex>_mouth` |
| Hair (`HairMale01`, `HairFemale01`) | `Hair\Male\Hair01.nif` | `Hair\Female\HairLong01.nif` | `<sex>_hair`, behind `View_M.hair` |
| Wet eye layer, eye shadow card, mouth shadow card, hairline (extra parts) | | | not built: see-through overlays that would hide the eyes, show as cards, or (the hairline) draw a hard band at the nape |
| Neck gore cap (meatcap) | | | not built: drawn only on a dismembered actor |

The race has no default eyebrows. Each part is one mesh with the file's own skin weights and bind data on the game skeleton (HEAD, Head_skin, Neck, Neck1_skin, Neck_skin, Neck_Low_skin, Chest, Chest_skin, Chest_Rear_Skin and the collarbone skin bones), so it follows the head and neck exactly as the game's skinning does. The female hair's nine cloth bones (`Hair_*_Cloth00` to `02`, simulated in game) are not in the animation skeleton; their weights go to HEAD, which is exact at rest. Nothing of it is in `FO4_ExportJoints`. The rear of the head meets the face with no gap (every border vertex of the rear lies on the face, within 0.0012 units).

### Textures

Every display mesh shows its game textures in Viewport 2.0 (textured display on, key 6): body, hands, face, the head parts, the first person arms and the Pip-Boy. They are resolved as the game does, through the material file each NIF shape names (for example `Materials\Actors\Character\BaseHumanMale\basehumanskin.bgsm`), read from the game archives at build time and stored in the rig folder under `textures\` with the game's paths. One lambert per material file (diffuse 1, normal map); the hair and eyelashes are cut-outs from the diffuse alpha, drawn with depth by Viewport 2.0's alpha cut prepass, which the rig and final scenes switch on (`hardwareRenderingGlobals.alphaCutPrepass`; in another scene `frt.viewport_settings()`). The rear of the head uses the body skin material, as the game does. Skin tone is the textures' own: the game's near-white skin tone tint and face tint layers are not applied. Maya 2025's default view transform, ACES 1.0 SDR-video, darkens mid-tones by about a sixth against Un-tone-mapped (sRGB). Stills: `progress\rig_rev7\r7b_*.png`.

Untextured display (rig 2.2.0, textures off, key 5 without hardware texturing). Viewport 2.0 then draws a texture's default colour (the file node's `defaultColor`; measured: the colour value under the connection is ignored), which was a near white grey. Each display texture now carries a flat tone: skin a clay grey, the Vault suit a muted blue-grey, hair dark, the Pip-Boy olive-grey, eyes off-white, teeth light grey, the power armor frame and armor pieces two greys, and the floor of `FO4_Environment.ma` a dark grey (`tools\fo4rig_untextured.py`, values in `fo4RigInfo.untexturedTones`). The textured look is unchanged except a few pixels where the texture filter blends the default colour in at UV borders (0 to 9 of 360,000 in a full body still). In "Use default material" mode Viewport 2.0 ignores all of this and draws its own grey. The environment has no sky or backdrop. Above the horizon you see Maya's viewport background, which is your own preference (Windows > Settings/Preferences > Color Settings, 3D View > Background; 0.36 grey by default, lighter than the floor), and the rig leaves it alone. A playblast to PNG stores that background as transparent, so image viewers show it white. The space markers use an untextured material that looks the same in both modes, so they are unchanged (changing them would change the textured look). Stills: `progress\rig_rev7\r7g_untextured_*.png`.

Playback cost: the normal maps are the largest part (about 8 percent in an offscreen playblast); turning viewport textures off (key 5) does not remove much more. The picker tabs are not drawn while the timeline plays. Numbers per step are in the report, "Revision 7 follow-up".

The materials are display only. Tools read where each mesh came from in `fo4RigInfo.meshSources` (`frt.mesh_sources()`): per mesh the NIF (`nif`, a data path, and `nifSource`), its shapes in face order with the first face and face count of each, and the material and texture files each shape got.

### First person weapon rest

`Main.weaponRest` chooses what zero on the weapon part controls means: ThirdPerson (default) or FirstPerson. Neither puts the parts on a particular weapon's own offsets; the F4 Toolkit's weapon tools set those. The first person skeleton has other reference transforms for 13 weapon part bones (bolt, the three extras, magazine and its five children, both optics, trigger), up to 11.9 units and 180 degrees away. Set FirstPerson before you import or animate a first person clip, and the parts sit where the first person skeleton has them with all controls at zero. The body, `Weapon_R`, `WeaponLeft_L` and the IK targets are the same in both.

The offset is applied under whatever space a part control is in. In Weapon space that is the first person reference pose. In the other spaces zero is the third person rest in that space plus the same offset. Importers and exporters read the active value from `fo4RigInfo.weaponRestAttr` and both rest tables from `fo4RigInfo.weaponRest`.

### Space switches

| Control | `space` values in order | Default |
|---|---|---|
| `Weapon_R` | RightHand, LeftHand, World, COG | RightHand |
| `WeaponLeft_L` | RightHand, LeftHand, World, COG | LeftHand |
| Each of the 17 weapon part controls | Weapon, RightHand, LeftHand, World, COG | Weapon |
| `IKArm_L` (rig 2.2.0) | COG, World, RightHand | COG |
| `IKArm_R` (rig 2.2.0) | COG, World, LeftHand | COG |
| `IKLeg_L`, `IKLeg_R` (rig 2.2.0) | World, COG | World |

`WeaponIKTargetL_R` set to LeftHand rides the left hand, which is where a left hand IK target usually belongs.

RightHand and LeftHand are the game hand joints, so the weapon stays on the hand that exports whatever the AS arm does. World is `Main`, so the whole rig can still be placed with `Main`. COG is `RootX_M`. Weapon means the part's normal place in the weapon: the five magazine children follow `WeaponMagazine_R`, every other part follows `Weapon_R`. In any other space a part follows that target and ignores the weapon.

`space` is a keyable enum on the control. It is a proxy: the value lives on the transform `fo4SpaceSwitch` (attribute `fo4SpaceSwitch.<control>`), and keys you set on `<control>.space` land there. `Weapon_R.SPACESWITCH` and `Main.weaponSpace` from the first build no longer exist.

Changing `space` makes the control jump unless the character is at rest. To switch without a jump:

```python
import sys; sys.path.insert(0, r"<toolkit folder>\tools")
import fo4_rig_tools as frt
frt.switch_space("Weapon_R", "LeftHand")                          # current frame, no keys
frt.switch_space("WeaponMagazine_R", "World", frames=range(20, 41))   # keys every frame of the range
```

It reads the control's world transform, changes the space and puts the control back. With `frames` it does that for every frame of the range and keys the space (stepped) and the control's translate and rotate. On the frame before and the frame after the range it inserts hold keys that do not change the curves' shape and freezes the tangents outside the range, so the animation before and after does not change at whole or half frames, with spline or linear keys (checked within 1e-15). It keeps rotations close to the previous frame and is one undo step. The two one-frame spans next to the range are the transition between the spaces.

Do not duplicate a switchable control (Edit, Duplicate): the copy's `space` attribute drives the original's space. `frt.find_space_proxy_problems()` lists such copies, and `switch_space` refuses them. Tools can read `fo4RigInfo.spaceSwitch`, a JSON table with the plug, the enum names, the target of each space and the default for every switchable control.

#### IK hand and foot spaces (rig 2.2.0 and 2.2.0-pa)

The IK hand and foot controls have a `space` attribute in place of AdvancedSkeleton's `followMain`, `followRoot` and `followChest`, which are out of the channel box and drive nothing (they stay in the rig because AS sets them). COG follows the centre of gravity control `RootX_M`; World follows `Main`; RightHand and LeftHand follow the other hand, for two handed holds. `Main` and `Master_M` move everything in every space. Every space holds the rest pose, so the defaults move nothing, and the IK controls keep their two properties in every space at rest: translate in world X, Y, Z, rotation about the game hand or foot axes.

- Hands default to COG (AS's own default was World). Feet default to World, as before.
- The hand spaces follow the other game hand in FK and in IK. To keep the node graph free of loops, `IKArm_R`'s LeftHand space follows the left game hand joint, and `IKArm_L`'s RightHand space follows `IKSpaceHandTarget_R`, a helper that rebuilds the right game hand from the right arm's FK wrist and IK chain (within 1e-6 units of the hand in FK and in IK while the hand reaches its control).
- Both hands following each other would be a loop: `frt.switch_space` refuses it. Set by hand, the second hand sees the first one in World instead (no Maya cycle).
- AS's FK to IK switch resets the IK control's custom attributes, `space` included, to their defaults (it did the same to the follow attributes). Mirror: see "Mirror and the IK spaces" below. R2L and L2R keep the destination's own space; Swap exchanges the spaces with the limbs.
- The poles keep AS's own follow attributes (`PoleArm_*` follows `Main` by default, `PoleLeg_*` follows its leg). They are unchanged.
- Scenes made on 2.1.x or older with IK hand or foot keys: `frt.convert_scene_spaces(namespace)` once after the reference points at 2.2.0. It sets World on controls whose follow attributes were at AS's default (exact) and bakes the old world motion onto the others. `frt.needs_space_conversion(old_version)` says whether a version needs it.

#### Weapon space for the IK hands (rig 2.2.2 and 2.2.2-pa)

`IKArm_L.space` and `IKArm_R.space` gain a fourth value, `Weapon`, appended so the old indices (COG 0, World 1, the other hand 2) keep their meaning. Weapon follows the weapon control `Weapon_R`; the game `WEAPON` bone rides `Weapon_R` rigidly, so a hand in Weapon space keeps its grip on the gun whatever moves the gun. Both hands follow the main weapon. `WeaponLeft_L` (the second weapon of dual or left handed setups) is not a hand space: no vanilla clip data argued for it.

The two handed gun workflow, animate the gun and let the hands ride it:

- `frt.weapon_drives_hands(namespace="", hands=("L", "R"), weapon_space="COG", frames=None)` switches the weapon out of hand space into COG or World, then the chosen hands into Weapon, keeping every world transform on the current frame or on each frame of `frames`. The weapon goes first, so no step forms a loop. One undo chunk.
- `frt.hands_drive_weapon(namespace="", weapon_space="RightHand", hands_space="COG", frames=None)` is the reverse: the hands that are in Weapon space go to COG or World first, then the weapon back to a hand.
- Loops are refused with a sentence that names them: the weapon in RightHand while the right hand follows the weapon, the same on the left, and the three way loops through the other hand (for example the weapon follows the right hand, the right hand follows the left hand, and the left hand would follow the weapon). The table's `cycleGuard` on `IKArm_L`, `IKArm_R` and `Weapon_R` says, per space, which control that space follows, so a tool can find any loop without a list of combinations (`frt.space_loop`).
- No combination of the three spaces forms a Maya dependency cycle: the hands follow helpers that rebuild the weapon and the right hand from their own local matrices (`IKSpaceWeaponTarget_L/R`, `IKSpaceWeaponTargetNoHand`, `IKSpaceHandTarget_R`, `IKSpaceHandTarget_RNoWeapon`), each exact in every combination that is not a loop. Maya's evaluation manager still groups the arms, the weapon and those helpers into one serially evaluated cluster (2.2.0's hand spaces already formed one); DG, serial and parallel evaluation give the same pose on every frame.
- In FK the space does nothing to the arm, as with the other IK spaces: the IK control follows the weapon, the arm follows the FK controls.
- The Control Panel's exact FK and IK buttons and `frt.switch_limb_exact` keep the space. AS's own FK to IK switch resets `space` to COG, so after it a hand that was on the weapon no longer follows the weapon; use the exact buttons, or set Weapon again.
- Mirror with a hand in Weapon space: see "Mirror and the IK spaces" below. R2L and L2R leave the weapon where it is; Swap mirrors the weapon too, so a two handed hold stays on it.
- Scenes made on 2.2.x need no conversion (the indices are unchanged); `frt.needs_space_conversion` and `frt.convert_scene_spaces(source=...)` say so.

When you import a clip onto the rig, keep the defaults: `Weapon_R` in RightHand, parts in Weapon, `WeaponLeft_L` in LeftHand. The game bones are children of the hand and the weapon, so in those spaces the control channels are the clip's own values. Switch to World afterwards with `switch_space` for the frames where you want the weapon to stay put, for example lying on a table. An importer should set the space itself before baking rather than use whatever the scene has.

#### Mirror and the IK spaces (tools fix for the 2.2.2 rigs)

AS's Mirror moves IK controls through a flip group built for AS's own follow setup, and it copies the `space` value to the other side. With the rig's IK spaces that put a mirrored hand in the wrong place whenever its space is not symmetric about the mirror plane: Weapon, the other hand, and COG once `RootX_M` turns. On a keyed scene the mirrored values also went back to the curves at the next frame change, because nothing keyed them. The rig scenes did not change. The fix is in `tools\fo4_rig_tools.py` (`resolve_space_cycles`, `mirror_pose`) and `tools\fo4rig_as_mirror.py`, so every entry point gets it: the Control Panel's MIRROR buttons, `frt.mirror_pose`, and AS's own Mirror from the AS window, the Selector menu and its options window, the Picker, the hotkey and the shelf (through the FO4 Mirror wrapper, `frt.install_as_mirror_fix`).

The mirror plane is the YZ plane of `Main`. Move or turn `Main` and the plane moves with it.

Right to left, left to right (R2L, L2R):

- The destination hand or foot gets the world mirror image of the source hand or foot.
- The destination keeps the space it had before the mirror. Only the world pose crosses over.
- The source keeps its world pose, also when it follows the destination through the other hand's space.
- The weapon and its 17 parts stay where they are. A destination hand in Weapon space therefore lands at the mirror image of the source hand, which is on the gun only when the gun lies symmetric to the plane. To mirror a two handed hold, use Swap.
- Should keeping the destination's space close a loop, the destination takes its default space and `resolve_space_cycles` lists the change. A loop free pose cannot produce one, so this is a guard.

Swap:

- Each limb gets the world mirror image of the other limb, with the other limb's space. RightHand and LeftHand exchange.
- The weapon and its parts get their own mirror images. Positions are reflected; the weapon's local X (its lateral axis: local Y runs along the barrel, local Z points up) flips sign, so the gun still points forward and stays upright. `WeaponIKTargetL_R` and `WeaponIKTargetR_R` exchange places, and so do the two Mirror targets. A weapon in RightHand space goes to LeftHand, and back.
- So a two handed hold stays on the gun, held with the other hand at the mirrored grip.

Both rules:

- Poles and the IKSub controls follow their limb's rule.
- A mirrored IK control gets AS's orientation: the reflected matrix with the control's local X flipped. For these controls that is the rest pose correspondence of the two sides, so the game hand and foot rotations land within 0.0004 degrees of the reflection.
- On a keyed rig, each keyed channel the mirror changed gets a key at the current frame, so the mirror stays when the time changes. Channels without keys stay without keys. This also holds for AS's Mirror on these rigs through the wrapper.
- `frt.mirror_pose` is one undo step. The wrapper runs AS's Mirror and the fix inside one undo chunk too. Undo is exact. Redo after undoing a mirror did not give the mirrored pose back in testing; mirror again instead.
- Rigs that are not FO4 rigs (a stock AS rig) get exactly AS's own result.

The vanilla skeletons are not symmetric. At rest the human left foot bone sits 0.159 units from the mirror image of the right foot, and the left hand 0.0075 units (power armor: 0.0004 and 0.0015). The rule makes the IK controls exact mirror images, so mirroring the rest pose gives back the rest pose, and a destination foot lands within that asymmetry of the reflected source foot. The tests allow 0.02 units on the hands and 0.02 units plus the rest asymmetry on the feet (0.179 on the human rig).

Tests: `tools\test_fo4_rig_tools.py` (`mirror_cases`, both rigs and a namespaced reference) and, in GUI Maya, the AS entry points with the Skyrim stock rig as the bit identical control. Numbers in `docs\research\06_rig_build_report.md`, "Mirror and the IK spaces".

## Bone lengths a clip holds (Bone Offset)

Fallout 4 applies a clip's translation on every bone, whatever the skeleton's lock flags say (verified in game, 2026-12-14). Some vanilla clips hold a bone at another offset from its parent than the rest pose, and a few move such bones: 414 of 9,479 vanilla pose clips (`tools\scan_clip_bone_lengths.py`). The rig drives these bones in rotation only, at its own lengths, so it could not show or export that.

Since 2026-12-14 a game joint can carry a Bone Offset, the attribute `fo4BoneOffset` (X, Y, Z, keyable, zero by default, game units, in the frame of the bone's HKX parent):

    game joint local translation = rest translation + fo4BoneOffset

* The HKX importer sets it. A bone the clip holds more than 0.05 units off the rest pose gets a constant value; a bone the clip moves by more than 0.05 units gets a key on every frame. The import log, the result list and the Notes name the bones and the amounts.
* The viewport shows it: the joint, its children and the skinned mesh stand where the game puts them. The value reaches the joint through its `offsetParentMatrix`, so the joint's own translate channels stay locked at rest as the rig built them.
* The export writes the rest pose plus the offset, for full and partial clips, with "Write a constant translation" on or off.
* From rig 2.2.7 the attribute is built into the rig: each of the 58 game joints the rig drives in rotation only has it, at zero, with one `composeMatrix` node (`<joint>_fo4Offset_needsNewerF4Toolkit`, see "Rig and tools go together" below for the name). The importer uses the rig's attribute as it is. That is 58 more keyable channel triples in the scene, on game joints only. They stay keyable and visible in the Channel Box on purpose: the importer keys them when a clip moves a bone, a batch import keys them per clip, and an animator who wants another bone length has to be able to see, set and key the value. No control gets a new channel, and the game joints sit on a hidden layer, so nothing shows up where animation is done. On 2.2.6 and older the importer added the attribute and the node to the joints of the rig in your scene, the first time a clip needed them.
* From rig 2.2.7 the controls follow, see "Controls follow the offsets" below. On 2.2.6 and older they kept the rig's own lengths: a control sat off the mesh by the offset, and an IK control was baked where the rig's own chain ended.
* To see them: F4 Toolkit, HKX importer, Bone lengths. "Select these joints" selects the game joints with an offset, and the Channel Box shows Bone Offset X, Y, Z. "Reset to the rig's lengths" zeroes them and removes their keys (one undo step). From a script: `maya_fo4.bone_offsets.list_offsets(ns)`, `reset(ns)`, `select(ns)`.
* To author one yourself, import any clip that has one on that bone, or run `maya_fo4.bone_offsets.ensure(joint)` and key the attribute.
* An offset stays on the rig until something clears it, and an export writes it. So that it cannot go out unnoticed: every export that writes one has a warning that names the bones and amounts (log, warnings, summary dialog); an import clears every offset of the rig first, also on bones the new clip does not have, and names what it cleared; "Reset to rig defaults", the mocap retarget and the power armor retarget reset them and say so. "Reset pose" keeps them, because it resets the controls on one frame and the offsets belong to the whole clip; its log line names them.
* A Bone Offset channel you locked, or drive with a layer or a connection, is never changed by an import or a reset. The import goes through and its warning names the bone.
* The exporter checks that each offset in use still reaches its joint (the node can be lost by deleting it or by swapping the reference). It reconnects it, or, when something else sits on the joint's `offsetParentMatrix`, leaves the offset out of the file and names the bone, so the file always matches the viewport. "Read from the rig" in the panel reconnects too.
* An import that fails or is cancelled puts the offsets back as they were.

### Controls follow the offsets (rig 2.2.7)

What Maya shows is what the game shows, controls included.

* FK. Every FK control sits on its bone at the clip's lengths. The `FKOffset<Name>` group above each control takes the offset, so the control, the AdvancedSkeleton joint below it and everything further down the chain move with the bone. The Pelvis offset moves `FKRoot_M` and the legs with it; the spine stays, as in game, because SPINE1 hangs off COM.
* IK arms and legs. The IK chains have the clip's lengths, so the IK hand or foot control sits on the hand or foot, and the importer bakes IK controls on the clip's own hands and feet and poles in the plane of the limb. The foot lock (the solve of the game leg in IK) uses the clip's lengths too: hip point, both bone lengths, knee direction.
* Twist rings sit on their twist bones.
* AdvancedSkeleton's own tools work on a rig with offsets. The part of an offset that runs along an IK chain is added to AS's own rest length of that joint (`IKX<Name>_IKLenght.input2X`), which AS's FK/IK switch with align reads to work out `Lenght1` and `Lenght2`, so the switch keeps the pose. Go to Build Pose and Mirror do not touch the offsets: they are not controls.
* FK/IK switching and matching work as before. With the offsets of the power armor idle the match leaves what it leaves at zero offset.
* With every offset at zero the rig is the 2.2.6 rig. The build measures that: the world matrices of all 438 game joints, controls and deformation joints in five FK, IK and blended poses are equal to the last bit before and after the change, and five scenes made on 2.2.6 export the same bytes on 2.2.7.
* The build step is `tools\fo4rig_boneoffsets.py`, run after the control axes step. It measures each control's dependence on each offset (one constant 3x3 matrix per control and bone) and checks the result in posed rigs. `fo4RigInfo.boneOffsets` records the joints, the followers and the check.

Limits, all at zero when the offsets are zero:

* IK `stretchy` uses the clip's lengths along the bones: the rest length it compares with grows and shrinks with the offsets. An offset across a bone (a kink) is not part of that length, so with `stretchy` on and such an offset the stretch ratio is a little off.
* IK `antiPop` with offsets moves the hand or foot off its control near full reach. Measured by the review with `antiPop` at 10 and offsets along the bones: the distance from the IK hand control to the hand joint changes by 0.64 to 0.87 units against the same pose at zero offset; with `antiPop` off (the default, and what the importer sets) it changes by 0.0004. Leave `antiPop` off on a limb that carries offsets.
* An offset across the bone on a limb's middle or end bone (calf, foot, forearm, hand) kinks the chain. FK shows it exactly. In IK the hand or foot is exact, and the two limb bones can roll about their own axes by a few degrees against the FK pose, because Maya's IK bends a chain in the plane of its joints. An FK/IK match on such a limb leaves that roll. Offsets along the bone (a longer or shorter bone, the common case) have none of this.
* An offset on a bone below a twist bone (ForeArm3, the hand, UpperTwist2) is carried in the untwisted frame. Along the bone it is exact. Across the bone the control sits off by the offset times the sine of the twist.
* The IK toe chain and the foot roll pivots keep the rig's own lengths, and the IK spine chain is not changed. The importer brings the spine in as FK.

### Scenes made before rig 2.2.7

* A scene with no offsets opens and exports as before, byte for byte.
* A scene with offsets from an import on 2.2.6 keeps every value and key. Its controls now follow. Limbs imported in FK export the same bytes as before.
* Such a scene holds its own `composeMatrix` per joint and four `addAttr` edits per joint, which fail against a rig that already has the attribute. Maya says nothing about them; `referenceQuery -failedEdits` lists them. The first import, the first export, or "Read from the rig" in the HKX importer cleans up (`maya_fo4.bone_offsets.adopt(namespace)`): the joint goes back to the rig's own node, the scene's node is deleted and the failed edits are removed. Values and keys do not change. Save the scene afterwards to keep it clean.
* One case changes, and the tools say so: a limb imported in IK on 2.2.6 with a bone length offset on it, or on a bone above it (a pelvis or spine offset moves the hips and shoulders of a rig that follows). Its IK control was keyed where the rig's own chain ended, so on 2.2.7 the limb reaches for a point that is off by the offset. Measured: 3.9 units and 12 degrees on `1hm\attacksprinting.hkx` with every limb in IK, 1.27 units on the power armor idle. A scene with those limbs in FK is the same on both rigs.
  * The warning ("Bone lengths, pose changed by the rig update: ...") names the limbs, the bones, both rig versions and the clip. It is in every export's warnings and summary, in the HKX importer's Bone lengths note and log when the working rig is picked, and in Rig utilities. `maya_fo4.bone_offsets.old_rig_ik(namespace)` returns the rows.
  * It is found from three things together: the import record of the clip (or, in a scene without records, the "animated on" stamp) names a rig version below 2.2.7 (2.2.5-pa for power armor); offsets are in use; and the limb's FK/IK blend is in IK inside the record's frames.
  * What to do: import the clip again, which keys the IK controls on the clip's own hands and feet and writes a record of this rig. If the animation was edited, fix the IK controls by hand, or switch the limb to FK with keys on the old rig first (the backup folder of the promote holds it). Then press "I have checked this scene" in Rig utilities (`bone_offsets.mark_old_rig_ik_checked(namespace)`); the warning stops for that character.
  * No automatic repair is offered. An exact one needs the old pose on every frame, and the import record keeps the game pose on five frames. The pose can be rebuilt from the scene (with the offsets at zero the rig is the old rig), but that is a bake of the limb on every frame, which is what importing again does.
  * An export also warns when the import record names a rig that differs from the scene's rig in whether the controls follow ("This clip was imported on rig 2.2.6 and the scene now has rig 2.2.7 ..."). Between two rigs that behave alike it stays a log line.

### Rig and tools go together

Update the rig and the F4 Toolkit in one step. The pairings:

| Rig | Tools | Result |
|---|---|---|
| 2.2.7 | this version | everything above |
| 2.2.6 or older | this version | as before: the importer adds the offsets to the scene, the controls keep the rig's lengths. 57 of 57 test clips export the same bytes as with the older tools. |
| 2.2.7 | older (import-time offsets, or none) | an import of a clip with bone lengths refuses the offsets and says so; see below |

The third row is why the rig's offset node is called `<joint>_fo4Offset_needsNewerF4Toolkit`. Tools that do not know a rig can follow would key IK controls where a chain of the rig's own lengths ends, on a rig whose chains have the clip's lengths: 3.9 units off on `1hm\attacksprinting.hkx`, with nothing said. Those tools look for a node of their own (`..._fo4BoneOffset...`) on the joint's `offsetParentMatrix`; finding this one, they leave the offset unwritten and their import warning reads "Not written, these keep what they had: LLeg_Calf (its offsetParentMatrix is driven by LLeg_Calf_fo4Offset_needsNewerF4Toolkit)". The clip then plays at the rig's own lengths, FK and IK alike, as it did before bone offsets existed, and the message names the fix. Older tools that export a scene made with the newer ones leave the offsets out of the file and warn that they are not connected.

## Zero pose groups (rig 2.2.8)

A control whose natural pose is far from where it reads zero sits near gimbal lock. With a rifle in first person `Weapon_R` read (-98.0, 81.3, -20.1) degrees; its rotate order is xyz, so with the middle angle at 81 degrees rotate X and rotate Z turn about almost the same axis and no channel does one thing. The same held for the IK hands on a weapon, for `WeaponLeft_L`, the bolt, the magazine and a prop in a hand. Measured on 44 vanilla clips (3,939 frames) on rig 2.2.7, counting a frame when the middle angle is within 20 degrees of 90: `Weapon_R` 1,827 frames in 19 clips, `IKArm_L` 645, `IKArm_R` 539, `WeaponBolt_R` 451, `WeaponLeft_L` 346.

Rig 2.2.8 gives each of these controls a group that holds its natural pose, so the control reads zero in that pose and its rotate channels are the object's own axes there.

| Which controls | Count |
|---|---|
| `Weapon_R`, `WeaponLeft_L`, the 13 weapon part controls, the four `WeaponIKTarget` controls | 19 |
| The eight `AnimObject` controls | 8 |
| `IKArm_L`, `IKArm_R` | 2 |

Not the IK feet (no frame near lock in the 44 clips, largest middle angle 63 degrees) and no body FK control: AdvancedSkeleton's Mirror copies FK channel values between the sides, which is only right while both sides read their rest frames. One body control did come near lock in the 44 clips, `FKThumbFinger1_L` (44 frames of the power armor hunting rifle reload); it is left out for the same reason.

### How it is built

* `Zero<Control>` (for example `ZeroWeapon_R`) is a plain transform under `MotionSystem|FO4Extras|fo4ZeroPose`. Translate and rotate are keyable, scale and visibility are locked. Nothing drives it. It has no shape, so nothing shows in the viewport; find it in the outliner or with "Select the groups" in Rig utilities.
* Its matrix feeds the control's own `offsetParentMatrix`. Maya treats that as a parent directly above the control: world matrix, constraints and `xform -ws` all see it. The control keeps its place in the hierarchy, so the reference edits and animation curves of existing scenes find it under the same path.
* The groups are not in `ControlSet`. Select all controls, key all, AS Mirror and the rig's interface manifest do not include them.
* The groups are not in AdvancedSkeleton's build pose. Go to Build Pose (also the Reset of the picker, the Selector and the AS panel) puts the controls at zero and leaves the groups, so a seated weapon stays seated and an imported clip is back on the next frame change. Reset to rig defaults in Rig utilities empties the groups. (A first build of 2.2.8 had the groups in the build pose; a Reset then emptied for good the groups a single import had set, and the hunting rifle reload's weapon moved 65 units on every frame.)
* `fo4RigInfo.zeroPose` lists them for the tools.

With every group at zero the rig is rig 2.2.7, value for value. The build step (`tools\fo4rig_zeropose.py`) measures that on 438 nodes in five poses and stops on any difference.

### What the channels mean now

World pose of a control = the control's own channels, on top of what its group holds, on top of its space.

* After an import, a weapon import or "Zero here", the control reads (0, 0, 0, 0, 0, 0) in its natural pose. Rotate X, Y and Z turn the object about its own axes as it stands there. Translate moves it along those axes.
* The channels no longer equal the clip's local track. On rig 2.2.7 `Weapon_R` in RightHand space read the WEAPON bone's own values. Now it reads the change from the clip's first frame. The game bone is the same.
* A control can still come near lock when the object turns far from the frame it reads zero on. On the same 44 clips (weapon controller bake off, so `Weapon_R` carries the weapon) the controls with a group went from 4,784 frames near lock to 54: `Weapon_R` 1,827 to 0, `IKArm_L` 645 to 6, `IKArm_R` 539 to 4, `WeaponBolt_R` 451 to 16, `WeaponLeft_L` 346 to 2, `PelvisArmor_M` and `AnimObjectR3_R` 201 to 0. What is left are parts that spin or swing through 155 to 180 degrees (the minigun's barrel parts and bolt, the Fat Man's parts) and single frames of hands in attacks and blocks.
* The reference frame. A control reads zero on the clip's first frame unless another keyed frame of the clip leaves clearly fewer frames near lock: at least 3 frames and 5 percent of the clip's keyed frames fewer (a frame at the 20 degree edge flips in or out of the count with a tiny change, so smaller differences mean nothing, and the choice must not flip between two imports of a slightly edited clip). The rest frame wins over that by the same margin. On the 44 clips 30 controls were zeroed on another frame (`WeaponLeft_L` on frame 13 of the hunting rifle reload: 0 frames near lock against 40 from the first frame; `WeaponBolt_R` on frame 64: 0 against 27); none stayed in its rest frame. The import log names them, and the group records the frame per clip (`fo4ZeroReference`, readable in the Attribute Editor), so a second import, "Zero the whole scene" and Rig utilities give the same answer. Below the margin a control can sit near lock on 1 to 3 more frames than in its rest frame (7 control/clip pairs of the 44 clips).

### What sets a group

| Action | What happens |
|---|---|
| HKX import (option "Weapon controls and IK hands read zero on the first frame", on by default) | Each weapon control, anim object control and IK hand the clip is baked onto gives the pose of its reference frame (the clip's first frame unless another keyed frame is clearly better, see above) to its group and is keyed from zero there. The log names every control zeroed on another frame. |
| Several clips on one timeline (batch import) | Each clip has its own zero: the group is keyed with stepped keys, one at each clip's first frame. |
| Weapon import, "Set the seated pose", the weapon pose presets, the grip | The seated pose goes into the groups and the 13 part controls read zero. A control that already has keys is keyed instead and its group is left alone. |
| "Zero here" in Rig utilities | The selected controls give their pose to their groups. See below. |
| "Put back" in Rig utilities | The group goes to zero and the pose is on the control again. |
| Reset pose | Controls to zero. The groups keep what they hold, so the weapon stays seated and in the grip. |
| Reset to rig defaults (Rig utilities) | Groups to zero too: the rig as the file opens. A group with keys gets its value back from its curve on the next frame change, like any keyed channel. |
| AS Go to Build Pose, the picker's and the Selector's Reset | Controls to zero, groups left as they are (like Reset pose). |
| Mocap retarget (F4 Toolkit) | The IK hands' groups go back to zero first and their poses onto the controls, because the MoCap Matcher measures its constraint offsets with the groups at zero. |

None of these moves a game bone, except the two resets.

### Zero here, by hand

Rig utilities, section "Zero pose". Select controls, press "Zero here".

* It works on the current frame: the control reads zero there.
* A control without keys: its pose now goes into the group, the control reads zero.
* A control with keys: its pose on the current frame goes into the group (that frame gets a key) and every key is rewritten on top of it. The frames between far apart keys are measured too, and a frame whose pose would change gets keys on the channels that need them; the log says how many. The control's world pose on every frame is what it was.
* The frame is recorded on the group (`fo4ZeroReference`, in the Attribute Editor).
* "Only the playback range": the same on those frames only. The group is then keyed with stepped keys, so the frames outside keep their meaning.
* "Key every frame": keys every frame of the range first. Without it only the frames that need keys get them. The motion is the same on every frame either way.
* After a space switch a control reads its pose in the new space. Press "Zero here" again if the values are far from zero.
* "Put back" is the opposite. "Select the groups" selects them, to look at or edit what they hold. Editing a group moves its control.
* In code: `maya_fo4.zero_pose.zero_here(controls, start, end)`, `clear(controls)`, `status(namespace)`.

### Scenes made before rig 2.2.8

* They open and play as before. Every group rests at zero, so every key means what it meant. Measured on ten scenes made with the 2.2.7 tools on rig 2.2.7 and power armor 2.2.5-pa (reloads in both views, a melee clip, a walk in IK, a chair clip with a prop, two clips on one timeline with and without the weapon controller bake, a seated weapon only, a power armor reload and the power armor idle with bone offsets), opened with these tools on 2.2.8 and 2.2.6-pa: all twelve exports are the same bytes, the game joints are the same to the last bit on every frame, no reference edit fails, the keys are unchanged and no group holds a pose.
* Nothing has to be redone. To get the new behaviour in such a scene press "Zero the whole scene" in Rig utilities (`zero_pose.convert_scene(namespace)`): every weapon control, anim object control and IK hand is zeroed on the first frame of each imported clip, on each clip's reference frame, chosen as the import chooses it. The game bones keep their pose on every key (on the ten scenes: within 2e-6 units on every frame; their exports within 1.2e-7 units and 3e-6 degrees of the old ones). Rig utilities names the controls that sit near lock, so you can see whether a scene needs it.
* A scene with the weapon's animation on the weapon controller (the green sphere) keeps working. On rig 2.2.7 `Weapon_R` held the grip as plain values; it still does in such a scene. A new import puts the grip into `ZeroWeapon_R` and `Weapon_R` reads zero.

### Rig and tools

| Rig | Tools | Result |
|---|---|---|
| 2.2.8 | this version | everything above |
| 2.2.7 or older | this version | as before. The import says once that the rig has no zero pose groups; "Zero here" and the other buttons are off and say which rig versions have them. |
| 2.2.8 | older | They work as on 2.2.7 while every group is at zero. **Install the tools with the rig.** *Details below the table.* |

**Rig 2.2.8 with older tools.** The older tools do not know the groups and never set one, so with every group at zero they work as on 2.2.7. Measured with the 2.2.7 tools in a scene the newer tools have touched:

* The scene plays the same and exports the same bytes.
* Their import into a scene with a seated weapon lands within 0.0005 units of the newer tools' import.
* Their seat and space switch keep the pose exactly.

**One difference.** Their Reset to rig defaults leaves the groups holding their poses, so the rig is then not at the file's rest.

Promote the rig and install the tools in one step, then reload the F4 Toolkit (or restart Maya) before working: a Maya that was open during the install still runs the older tools until then.

Scenes with two or more clips on one timeline made with the weapon controller bake of the tools before 2.2.8: the second import set `Weapon_R`'s grip for the whole timeline, so the first clip's weapon moved by the difference between the two grips (6.4 units for two reloads, measured in the review). These tools keep each clip's grip (`weapon_control.bake_to_offset`, stepped keys per clip). Such a scene opens unchanged; to correct the first clip, import it again (or import all clips again with the batch import).

### Limits

* A group is one pose per range. A control whose object turns 90 degrees during a clip comes near lock on those frames whatever the group holds.
* Animation copied to another scene by channel values (a pose library, ATOM, copied keys) carries the control's values, not the group's. Copy the group's values with it, or use "Put back" first.
* Animation layers: "Zero here" refuses a control whose channels are driven by a layer, a constraint or a driver, and says so. Bake it first.

## Twist system

The rig has one twist system. I removed the AS `twistAmount` and `twistAddition` network from the arms and wired the AS arm joints to the same frames the game bones use, so `ElbowPart1`, `ElbowPart2` and `ShoulderPart1` match the game twist bones exactly.

| Ring | Bone | Default `twistWeight` |
|---|---|---|
| `TwistForeArm2_L/R` | `ForeArm2`, one third down the forearm | 0.335 |
| `TwistForeArm3_L/R` | `ForeArm3`, two thirds down the forearm | 0.671 |
| `TwistUpperArm1_L/R` | `UpperTwist1`, at the shoulder | 0.047 |
| `TwistUpperArm2_L/R` | `UpperTwist2`, mid upper arm | 0.532 |

The defaults are measured from 80 vanilla third person clips (about 17,000 frames per bone). Vanilla forearm twist follows thirds within 0.7 degrees rms. Vanilla upper arm twist is looser (3 to 5 degrees rms), so treat 0.047 and 0.532 as "none at the shoulder, half in the middle".

How the twist is computed:

* Forearm: the rig takes the hand's rotation relative to the forearm, removes the swing, and keeps the part that turns about the forearm's own axis. `ForeArm2` turns by `twistWeight` times that angle, and so does `ForeArm3`. `ForeArm1` never twists with the hand.
* Upper arm: `UpperArm` carries the full shoulder rotation, as in vanilla clips. The rig measures the upper arm's twist about its own axis relative to the collarbone. `UpperTwist1` and `UpperTwist2` keep `twistWeight` times that twist and counter-rotate the rest, so the shoulder end does not candy wrap.
* The measurement is quaternion based. It works the same in FK and IK because it reads the blended FK/IK result. It reads the pose, not the history, so a hand that turns past 180 degrees against the forearm reads as -180 on the next frame and the twist bones jump by 360 times their share (ForeArm3: 241.6 degrees). The same happens when `FKIKBlend` moves between an FK and an IK hand whose shortest path passes 180. Use the wrap fix below on such animation.

What you can do:

* `FKIKArm_L/R.autoForearmTwist` and `autoUpperArmTwist`: keyable on/off. Off means the twist bones follow their parent bone rigidly.
* `twistOffset` on each ring: keyable degrees added to the bone's twist. Positive turns the bone in the positive direction about its own axis, the axis that points down the arm toward the hand, on both sides. Equal values on left and right are therefore not mirror images: for a mirrored pose use the opposite sign on the other arm.
* Rotate the ring about X with the rotate tool. It adds to `twistOffset`. The ring has one spoke so you can see how far it is turned. The ring shows only your manual rotation, the automatic part happens below it.
* `twistWeight` on each ring: keyable, the share of the twist the bone takes.

`Main.twistVis` hides the rings.

To copy twist from an animation instead of computing it (an importer's "bake" mode): switch both automatic toggles off, leave the rings' rotateX at 0, and key `twistOffset` with the value `fo4_rig_tools.bone_twist(ring, bone_world_matrix, base_world_matrix)` returns for the source bones. Do not put an orient constraint on a ring. A ring turns about one axis only, and the constraint can land 180 degrees off.

### Twist through 180 degrees

```python
import fo4_rig_tools as frt
frt.fix_twist_wrap("R", (0, 120))            # arm "L" or "R", or any control of that arm: "B:FKIKArm_L"
frt.remove_twist_wrap_fix("R")               # takes the fix back
frt.find_twist_wraps("R", (0, 120))          # where the wraps are, changes nothing
```

`fix_twist_wrap` finds every moment in the frame range where an arm's automatic twist (forearm or upper arm) wraps, and keys each ring's `twistOffset` with 360 times the ring's share from that moment on: a key 0.001 frames before the crossing holds the old value with a stepped tangent, the next key carries the compensation. Existing `twistOffset` keys are kept and shifted, with their tangents frozen so the curve keeps its shape. The twist bones then stay continuous on every frame and half frame (checked to 350 degrees in FK and IK, through the upper arm wrap, and across an animated FK/IK blend). It writes nothing when there is no wrap, it replaces an earlier fix of the same arm, and each call is one undo step. Run it again after you change the arm's animation over a wrap. The F4 Toolkit importer calls it after a rig import. If you animate `twistWeight` or the toggles across a fixed span, the fix keys every frame there and the bones are exact on frames and close between them.

A wrap cannot be avoided in the rig itself without history: a hand at 350 degrees and a hand at -10 degrees are the same pose, and a Maya node graph that remembered the previous frame would give different results when you scrub, play backwards, cache or export frames out of order.

Upper arm: the measurement has one bad direction, with the arm swung 180 degrees away from its rest direction (up and inward through the neck). In 300 vanilla third person clips (36,472 frames per arm) no arm came closer than 58 degrees to it (largest swing 122 degrees, sensitivity 1.8). Near it the twist bones can spin. Turn `autoUpperArmTwist` off for such a pose and set the twist by hand.

First person clips: vanilla first person upper arm twist follows no single rule. Over 150 first person clips the best rule misses by 17 degrees rms on `UpperTwist1` and 8 on `UpperTwist2`, and fitted per clip the share of `UpperTwist1` ranges from -0.4 to 0.9 (third person: 6 and 3.4 degrees, -0.1 to 0.36). It looks keyed by hand per clip. The forearm follows thirds in both views (0.7 and 1.3 degrees rms). So import first person clips with twist bake (the importer's "Exact copy" preset, or twist "bake"), at least for the upper arm, and keep the automatic twist for animation made on the rig.

## Main attributes

| Attribute | Default | Effect |
|---|---|---|
| `bodyMesh` | male | Shows the male or the female meshes |
| `rootMotionVis`, `weaponVis`, `animObjectsVis`, `cameraVis`, `helpersVis`, `twistVis` | on | Show or hide the FO4 control groups |
| `weaponPartsVis` | off | Shows the 17 weapon part controls |
| `jointVis` | off | Shows the AS joints. They are not the skin joints here. |
| `weaponRest` | ThirdPerson | What zero means on 13 weapon part controls, see "First person weapon rest" |

The AS visibility switches (`fkVis`, `ikVis`, `fingerVis` and so on) work as before.

## Exporting

* The export joints are in the set `FO4_ExportJoints`: exactly the 95 bones of the vanilla third person `skeleton.hkx`.
* First person clips use the same rig. `fo4RigInfo.exportJointsFirstPerson` and `exportBoneNamesFirstPerson` list the 94 first person bones in order (the same joints without `CamTarget`). The exporter picks the skeleton. `frt.export_joints(first_person=True)` returns the list.
* `fo4AllowTranslate` on each game joint, and `fo4RigInfo.translateBones`, say which 37 bones may carry translation. The exporter writes the rest value for every other bone, plus the joint's `fo4BoneOffset` when it has one (see Bone lengths a clip holds).
* A set has no order. The HKX bone order is on the node `fo4RigInfo`: `exportJoints[i]` is the Maya joint for HKX bone `i`, and `exportBoneNames[i]` is its exact HKX spelling (`Spine1`, `Head`, `Weapon`, `Camera Control`). `frt.export_joints()` returns the list and `frt.select_export_joints()` selects it.
* The skeleton layer `fo4_skeleton_lyr` is hidden. Selecting through the set or the helper works on hidden joints.
* A joint's local matrix under `fo4_game_space` is the game local transform in game units and game axes. Bake the 95 joints and read translate and rotate, there is nothing to convert.
* `CamTarget` is a child of `CamTargetParent` in Maya and a child of `Root` in the HKX. `CamTargetParent` is locked at identity, so the joint's local values are already relative to `Root`.
* `fo4RigInfo` also holds the rig version, the AS version, the SHA-256 of the base scene the rig was built from, and two JSON maps: bone to driver node, and FO4 control to bone.

## AdvancedSkeleton tools on this rig

The full matrix, with every AS feature in each scene form and the reasons, is `docs\rig\AdvancedSkeleton_Compatibility.md`. In short:

* The Selector, the Picker, Select All, Key, Reset (Go to Build Pose), T-pose, Copy and Paste pose and animation, Clean, FK/IK switch and align, the IK/FK bake over a range, Controls to and from ExtraControls, QuickIK, SwitchPivot, PivotControl, Add parent constraint, Controller dynamics, GimbalLock, the controls visibility hotkey, WalkDesigner, HumanIK and Publish work as on any AS rig, with or without a namespace.
* AS Mirror works; the twist rings' `twistOffset` needs its sign turned (AS copies custom attributes unchanged), and in Swap mode the FO4 centre controls (`RootMotion_M`, `AnimObjectA_M`, `CamTarget_M` ...) need a mirror in their own axes. `frt.mirror_pose("R2L" | "L2R" | "swap")` runs AS's Mirror and does both. IK hands, feet, poles and the weapon follow the rules in "Mirror and the IK spaces", from every entry point. Zero pose groups (2.2.8) change none of the results: R2L and L2R move the IK hands in world space and leave the weapon controls, and `mirror_pose("swap")` reflects a centre control with a group (`AnimObjectA_M`, `AnimObjectB_M`) in its rest frame with the group at zero, as on 2.2.7. Measured: the same world pose on every control with a group, whether its pose sat in the group or on the control (largest difference 1.1e-13 units).
* The left leg FK/IK switch moves the left foot by about 0.15 units (foot lock residual, see "Foot lock"). `frt.switch_limb_exact("leg_L", "ik")` is exact.
* JointChain dynamics: AS needs fit joints the rig scene cannot hold. `frt.as_dyn_add([...FK controls])` puts temporary stand-ins in place for the call.
* AS's Control Panel (rig 1.4.0; the "panel" button on the AS5 shelf): its biped layout and menus work as on any AS rig. For the FO4 controls, Load Layout, "[ Scene ] |Panel3D" (`<ns>:Panel3D` for a rig with a namespace): tabs Body, FO4, Spaces (matched space switch per button), View (the `View_M` switches, `Main.weaponRest`, foot lock, auto twist, root motion, master and sub) and FKIK (exact FK and IK per limb, and Dynamics for the selected FK controls). The buttons run `tools\fo4_panel.py`. AS's own Dynamics menu stops on this rig (no fit joints); use the layout's Dynamics button. Details and the per-function results: `docs\rig\AdvancedSkeleton_Compatibility.md`, "Control Panel".
* AS's Picker shows the FO4 controls (rig 1.3.0). Open it from AS's shelf as usual: besides AS's own `biped` tab it has a `fo4` tab (`fo4pa` on the power armor rig) with an item for each of the 46 FO4 controls (61 on power armor): weapon and its 17 parts by the right hand, the left hand pieces and Pip-Boy bone by the left, twist rings per arm, view and camera, root motion and anim objects, rib helpers, `FKSpine2_M`, `IKToes`. Click and shift-click as on AS's own tabs; pick the rig in the namespace menu. Both tabs live in the rig scene (namespaces `picker_biped`, `picker_fo4`), so they come along with every reference.
* A Selector page in AS's own format: drag `as_selector\fo4rig\install.mel` (power armor `as_selector\fo4pa\install.mel`) onto a viewport once for a "Selector:fo4rig" shelf button, or `source` `as_selector\fo4rig.mel`. It needs AS's Selector procedures in the session (open AS's biped Selector or Picker first; the page says so if they are missing).
* `import fo4_selector; fo4_selector.show()` stays as the Python page with Key, LinearKey, space switching with match and the exact FK/IK switch in its menus. Details and limits: `docs\rig\AdvancedSkeleton_Compatibility.md`, "Selector and Picker".
* Not for this rig: AS root motion (the FO4 rig has its own `RootMotion_M`; AS uses that name for its joint and refuses), AS FBX export (it takes `RootMotion_M` as its top joint; export with the FO4 Hax exporter), Unreal mannequin joints (rebuilds the rig), Rename to Unreal (AS refuses offset parent matrix rigs), Partial and Custom Orient joints (the export reads the game skeleton), Face tools (no AS face).

### Editing the fit (AS Rebuild)

The rig scene holds no fit joints, because three of them (`Root`, `Chest`, `Neck`) would share names with game joints, and the exporter and the tools find game joints by name. The fit lives in `FO4_Rig_Fit.ma` next to the rig: the AS fit skeleton with its finger driving system, and the base scene referenced in namespace `base` to fit against. Every AS Fit tool works there, including Build AdvancedSkeleton for a preview, Toggle Fit/Adv and Delete Adv.

To change the fit and rebuild the FO4 rig:

1. `import fo4_rig_tools as frt; frt.open_fit_scene()` (or open `FO4_Rig_Fit.ma`).
2. Adjust the fit with the AdvancedSkeleton window. Delete any preview rig (Delete Adv) and save.
3. `frt.rebuild_rig_from_fit()` runs the scripted build from that file in a separate, minimized Maya, staged in `work\rebuild\`, with every check. `frt.rebuild_rig_from_fit(promote=True)` also replaces the live rig files when every check passed (backups in `work\rebuild\backup`). The log path is printed.

Pressing Build AdvancedSkeleton in the rig scene itself stops with a message that names the fit scene and leaves the rig as it was (`FitSkeleton.preRebuildScript`, AS's own hook). Delete Adv in the rig scene removes the AS rig as on any AS rig; undo it.

## Known limits

* The left foot is exact in IK with `footLock` on. In FK, or with the lock off, it sits up to 0.31 units off the AS ankle, and an FK/IK switch moves the left game leg by that offset. See "Foot lock". The left hand is within 0.012 units of the AS wrist and has no lock.
* I checked the look of the controls in one viewport image only.

## Rebuilding

```
set MAYA_DISABLE_CER=1
python "<toolkit folder>\tools\build_fo4_rig.py" --output-dir work\stage
python "<toolkit folder>\tools\build_fo4_rig.py" --promote work\stage --backup-dir work\backup
```

Any Python 3 works, `mayapy` included. The script starts a minimized Maya for the AdvancedSkeleton build (AS cannot build without the GUI), then runs stage 2 under `mayapy`, the control axes step in a second minimized Maya, the bone length offsets step (`tools\fo4rig_boneoffsets.py`, rig 2.2.7) and the zero pose step (`tools\fo4rig_zeropose.py`, rig 2.2.8) under `mayapy`, then the final scene, the verifier and a GUI open check. It takes about 12 minutes.

Building from the finished rig, `--from-rig <rig folder>` (rig 2.2.7): for a change that does not touch the AdvancedSkeleton build. Stage 1, stage 2 and the control axes step do not run. The rig scene, manifest, textures, selector page and build records of that folder are copied into the output folder, the steps the scene lacks run on the copy (for 2.2.8 the zero pose step, which also sets the version stamps; the copied 2.2.7 rig already has the bone length offsets), then the final scene, the verifier and the GUI open check as in a full build. The reason to have it: a full rebuild runs AdvancedSkeleton again, and its numbers come out a little different each time (measured for 2.2.7: world matrices at rest differ from the 2.2.6 rig by up to 1.5e-7 units on this rig and 1e-6 on the power armor rig, and exports of the same scene differ in a few bytes). Built from the finished rig, the new rig is the old rig plus the change, value for value. Example: `python tools\build_fo4_rig.py --from-rig "<toolkit folder>" --output-dir work\stage`. `--promote` takes such a staged build like any other. `--from-rig` refuses a source rig whose version is not in the config's `from_rig_versions` (2.2.7 for this version), so the new version is never stamped on another rig.

`--promote` checks more than the logs since 2.2.7 (`tools\test_promote_safety.py` runs every case on throwaway copies): it refuses when the live rig changed since a `--from-rig` build was staged from it (sha256 in `rig_from_rig.log`), and when a staged scene is newer than the log of the step that checked or made it. It replaces all or nothing: when one file cannot be replaced, every file already replaced is put back from the backup it just made, and no `.promote_tmp` is left; if the way back fails too, it lists each file that is still the new one and where its old copy is. The shared `FO4_Environment.ma` is kept when the staged one differs only in timestamp and ids, which is the case for 2.2.7.

The build needs two measurement files in `work`: `vanilla_translation_stats.json` (which bones translate, from `python tools\measure_vanilla_translation.py`, about four minutes) and `vanilla_twist_stats.json`. `--no-verify` skips the checks.

The build never touches a Maya you have open. It starts its own process and stops only that one, and only on a timeout.

Since 2026-11-16 the script is strict (`tools\fo4rig_buildargs.py`, test `tools\test_build_safety.py`):
- An unknown or misspelt option is an error, and nothing runs.
- A build needs `--output-dir` and never writes or deletes in the live rig folder. The folder must sit under `work\` or outside the rig folder.
- Only `--promote` changes the live files. It writes each one to a temporary file beside it and renames it, so the live rig is never missing.
- Checks need a target: `--verify-only` or `--as-tools-check`, with `--output-dir <staged build>` or `--live`. A check runs no build stage and writes only logs and reports.
- `--rebuild-base` is refused, because it would rewrite the live `FO4_BaseScene.ma`. Run `tools\build_fo4_base_scene.py` yourself if you mean to.
- The power armor script takes the same options.
- No Maya starts without a sandbox prefs folder (rig 2.2.2, `tools\fo4rig_mayasandbox.py`): both builds and visual QA refuse when `MAYA_APP_DIR` is unset or names your own `Documents\maya`. Set it to a folder of your own, for example `set MAYA_APP_DIR=<rig folder>\work\mayaapp`.

`--promote` refuses unless the staged stage 2, verifier, GUI check and final scene logs show success, and copies the files it replaces to the backup folder first. The build reads the fit from `FO4_Rig_Fit.ma` when it exists (`--fit <scene>` names another, `--fit-generate` makes it from the Skyrim fit again); `--promote` copies a fit scene only when the rig folder has none, or with `--promote-fit`. `--config <module or .py>` builds another rig from its config (see `tools\README_rig_config.md`). `--as-tools-check` runs the AdvancedSkeleton tools on the final scene and on a namespaced reference in GUI Maya. `--accept-interface-change` accepts a manifest change.

To change proportions, names or AS options, edit `tools\fo4rig_config_human.py` and rebuild. The rig scene holds the `FitSkeleton` node with its options but not the fit joints, so AS "Rebuild" from the AS window does not work in this scene. The fit joints clash by name with the game joints `Root`, `Chest` and `Neck`, and two nodes with one name break name based tools. The fitted skeleton of the last build is saved as `work\FO4_FitSkeleton.ma`, with `FitSkeleton` as its top node: the canonical fit for reuse.

Twist weight defaults come from `work\vanilla_twist_stats.json`. Regenerate it with `python tools\measure_vanilla_twist.py`. Without the file the build uses 1/3, 2/3, 0 and 0.5.
