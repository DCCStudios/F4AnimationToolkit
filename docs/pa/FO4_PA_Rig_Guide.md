# FO4 power armor rig guide

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

Scene: `<toolkit folder>\FO4_PA_AdvancedSkeleton_Rig.ma`. Animate in `FO4_PA_Rig_Final.ma`, which references the rig (no namespace) and the shared `FO4_Environment.ma` (namespace `ENV`). Maya 2025, AdvancedSkeleton 6.945, 30 fps, 1 Maya unit is 1 game unit. The suit stands y up, faces +Z, and its head joint is 138.2 units high.

This guide assumes you know the human rig (`docs\rig\FO4_Rig_Guide.md`). Control names are the human names wherever the function is the same, so your habits and tools carry over. The sections below list what differs.

## What differs from the human rig

| Topic | Human rig | Power armor rig |
|---|---|---|
| Skeleton | 95 HKX bones | 110 HKX bones: the human set without the two rib helpers, plus 17 armor helper bones |
| Hand parent | Hand under ForeArm3 | Hand under ForeArm1. ForeArm2 sits at the elbow, ForeArm3 10 units down the forearm |
| Forearm twist | `TwistForeArm2/3` take 0.335 and 0.671 of the hand twist | Default `twistWeight` 0 on both: vanilla PA clips never rotate ForeArm2 or ForeArm3 (1,585 clips) |
| Upper arm twist | 0.047 and 0.532 on both arms | Per side, measured: left 0.229 and 0.597, right 0.959 and 0.962 |
| Pelvis | Rotation only | Translates (603 of 1,585 vanilla PA clips move it, up to 10 units) |
| Armor bones | None | 17 armor controls, see below |
| Rib helpers | `RibHelper_L/R` | None, the PA skeleton has no rib helpers |
| Mesh switch | `Main.bodyMesh` male, female | `View_M.meshMode`: FullArmor, FrameOnly, FullArmorJetpack, FirstPerson, Hidden, HelmetHidden, HelmetOffHead |
| Hand spaces | Revision 3 followed the AS wrist | `RightHand` and `LeftHand` follow the game hand joints, as in human revision 4 |
| First person | Same rig, 94 bone export list | Author PA first person clips on the human rig. The PA first person skeleton is the human first person skeleton |

Everything else is the same: the AS body controls, FK/IK switches, foot lock (`FKIKLeg_L/R.footLock`, a float 0 to 1), weapon and weapon part controls with the same spaces, anim objects, camera bones, `Main.weaponRest`, export set and `fo4RigInfo`.

## Scene layout

```
Group
    FitSkeleton            AS option attributes only
    MotionSystem           AS controls, FO4Extras (FO4 controls, armor controls, camera), FO4TwistSystem
    DeformationSystem      AS joints, nothing is skinned to them
    Geometry
        frame              Frame.nif: frame, under suit, hands
        armor_T60          T-60 body, helmet, both arms, both legs
        jetpack_T60        Jetpack_T60.nif (FullArmorJetpack mode)
        firstPerson        1stPersonPowerArmor.nif and the T-60 _1st arms (FirstPerson mode)
fo4_game_space             the 163 game joints in game axes, hidden layer fo4_skeleton_lyr
```

The meshes are skinned to the game joints with the NIF weights. Every one of the 110 animated game joints is driven: the 36 that translate in vanilla PA clips by a matrix node chain with the parent joint as an explicit input (the human revision 4 fix for serial evaluation), the other 74 by an `orientConstraint` with their translate locked at rest.

## Body controls

Control axes as in the human rig (rig 2.0.0-pa and later): every FK control turns about its game joint's axes. Since rig 2.1.0-pa the IK hand and foot controls (`IKArm_L/R`, `IKLeg_L/R`) and their `IKExtra` controls are joints: they rotate about the game hand or foot axes and translate in world X, Y and Z at rest, so `IKLeg_L.translateY` is up. The mechanism, the AdvancedSkeleton results and the scene converter are in the human guide, "Control axes" and "IK hand and foot controls". Scenes with IK keys made on 2.0.0-pa need `frt.convert_scene_axes(namespace, source="2.0.0-pa")` once (the F4 Toolkit offers it). Scale stays keyable on the PA IK controls, as in 2.0.0-pa.

Rig 2.2.0-pa adds, as on the human rig: the IK hand and foot `space` attribute in place of AS's follow attributes (hands COG by default, World, the other hand; feet World by default, COG), `View_M.camTargetControl` (the CamTarget curve, hidden by default) and flat untextured tones (frame dark grey, armor pieces mid grey). See the human guide, "IK hand and foot spaces", "CamTarget control" and "Textures". Scenes with IK keys made on 2.1.x-pa or older: `frt.convert_scene_spaces(namespace)`.

As in the human rig. `RootX_M` moves the body (COM). `FKRoot_M` and `HipSwinger_M` turn and, in this rig, can also move the Pelvis bone, because PA clips translate it. Legs are IK by default with `footLock` on. The PA legs are almost straight at rest (hip to ankle 86.77 units against a leg length of 86.84), so an IK foot reaches full extension quickly; past full reach the leg stays straight and aimed at the target.

## FO4 controls

Same names, shapes and switches as the human rig: `RootMotion_M`, `Weapon_R`, `WeaponLeft_L`, the 17 weapon part controls, `AnimObjectA_M`, `AnimObjectB_M`, `AnimObjectL1_L` to `L3_L`, `AnimObjectR1_R` to `R3_R`, `PipboyBone_L`, `Camera_M`, `CameraControl_M`, `CamTarget_M`. Differences:

* `AnimObjectL*` and `AnimObjectR*` follow the game hands, `PipboyBone_L` follows the game `LArm_ForeArm1` (its parent in the PA skeleton). Vanilla PA clips never move the Pipboy bone.
* The weapon part rest is the PA skeleton's, which differs from the human one (WeaponBolt, the extras, the magazine and its children, both optics and the trigger sit elsewhere, the IK targets are not at the weapon origin). Weapon tracks are absolute locals, so this only matters for parts a clip leaves untouched.
* `Main.weaponRest` FirstPerson switches 12 part bones to the PA first person (human first person) reference: WeaponExtra1, WeaponExtra3, the five magazine children, WeaponOptics2 and the four IK targets.

## Armor controls

All 17 armor helper bones have a control under `FO4Extras`, shown with `Main.armorVis`. Each control follows the game parent joint of its bone, so at zero the bone keeps its rest local transform, which is the automatic behaviour vanilla clips show for most of them.

| Control | Bone | Follows | Channels | What vanilla PA clips do (1,585 clips) |
|---|---|---|---|---|
| `Pauldron_R`, `Pauldron_L` | `R_Pauldron`, `L_Pauldron` | `Pauldron_Armor` | translate and rotate | Animated per clip: up to 164 and 58 degrees and 45 and 17 units. Not a function of the upper arm: a linear fit from the upper arm rotation leaves a median residual of 5 to 8 degrees, so the rig gives you the controls instead of a driver. |
| `PelvisArmor_M` | `Pelvis_Armor` | `Pelvis` | translate and rotate | Moves in 131 clips (enter and exit style clips), up to 49 units and 180 degrees |
| `UpperArmArmor_L/R` | `LArm_UpperArm_Armor`, `RArm_UpperArm_Armor` | the upper arms | rotate | Rotate in 8 and 18 clips, up to 15 and 23 degrees |
| `ForeArmArmor_L/R` | `LArm_ForeArm_Armor`, `RArm_ForeArm_Armor` | `ForeArm1` | rotate | Left rotates in 1 clip (52 degrees), right never |
| `BackArmor_M`, `TankArmor_M`, `PauldronArmor_M`, `HelmetArmor_M`, `ThighArmor_L/R`, `CalfArmor1_L/R`, `CalfArmor2_L/R` | the bone of the name | parent bone | rotate | Never move (largest rotation 0.11 degrees, spline noise). Leave them at zero. |

There are no piston bones in the PA skeleton. The frame's pistons are part of `PAFrame01`, skinned to the limb bones, and follow them. The jetpack is skinned rigidly to `Tank_Armor`.

## Twist system

Same network as the human rig, same ring names (`TwistForeArm2/3_L/R`, `TwistUpperArm1/2_L/R`), same `autoForearmTwist`, `autoUpperArmTwist`, `twistOffset`, `twistWeight`. Defaults come from `work\pa\pa_vanilla_stats.json`:

| Ring | Default weight | Vanilla fit |
|---|---|---|
| `TwistForeArm2_L/R`, `TwistForeArm3_L/R` | 0 | the bones never rotate in vanilla PA clips (slope 2e-8, 73,164 and 89,321 frames) |
| `TwistUpperArm1_L` / `TwistUpperArm2_L` | 0.229 / 0.597 | 92,932 frames, rms residual 10.7 and 6.6 degrees |
| `TwistUpperArm1_R` / `TwistUpperArm2_R` | 0.959 / 0.962 | 97,384 frames, rms residual 4.0 and 3.4 degrees; the right twist bones rotate in only 47 and 29 clips |

The PA hand twists on its own against ForeArm1, and the forearm rings never move it.

## Camera and mesh modes

Built by the human rig lane's `tools\fo4rig_camera.py` with `pa\tools\fo4rig_config_pa.py`. `FirstPersonCam` rides the PA `Camera` bone with identity local (looks along the bone's local -Z, +Y up). PA `Camera` rest: translation (0, 2.6446, 141.2663) game units under `Root`, rotation rows [1 0 0; 0 0 -1; 0 1 0] in the column-vector convention of `tools\fo4nif.py`. `View_M` holds `fov` (80, horizontal at 16:9), `nearClip` (1.0), `meshMode`, the sighted preview offsets and the third person orbit camera (FOV 70, aimed at `CamTarget`, approximate distance 200). `Camera Control` translate Z adds degrees to the FOV, as in the game.

The FirstPerson mesh mode shows what the game draws in power armor first person:
- The frame's first person model `1stPersonPowerArmor.nif`, the MOD4 of every frame ARMA in `Fallout4.esm`.
- The arm armor's first person models, `Mods\PA_T60_LArm_1st.nif` and `Mods\PA_T60_RArm_1st.nif`. The game finds these by adding `_1st` to the OMOD model name. This is inferred: no record names them, but the files exist and `Fallout4.exe` holds the `_1st` string.

Only arms have `_1st` files, for T-45, T-51, T-60, X-01 and Raider. So in game first person there is no torso, helmet, leg, shoulder or upper arm armor, and the hands are the frame's human-sized hands. The rig shows the same set.

Rig 1.4.0-pa changed how these meshes are driven:
- The models are made for the first person skeleton, which is the human one. Its forearm-to-hand distance is 18.45 units against 26.96 on the PA skeleton, its upper arm 17.97 against 19.54, and its hand hangs from ForeArm3.
- Before 1.4.0-pa each piece rode its own longer PA bone. The frame hand sat 8.7 units off the forearm, finger segments floated and the forearm plate sat near the elbow.
- Now the meshes ride first person arm joints, `fo4fp_<bone>`, under the hidden group `FO4Extras|fo4FirstPersonArms` (`pa\tools\pa_first_person.py`). Each one takes the world rotation of the PA joint of the same name. Its position comes from the first person bone lengths, chained from the PA hand.
- The hands stay on the PA hands, and a held weapon stays with them. The forearm and upper arm hang behind at first person length.
- The `fo4fp_` joints are not controls and are not exported. Record: `fo4RigInfo.firstPersonArms`. Stills: `progress\rig_rev7\r7e_pa_first_person_*.png`.

Keep authoring first person clips on the human rig. This mode is for looking at the PA rig through `FirstPersonCam`.

### Helmet modes (rig 2.2.1-pa)

Two modes were appended to `meshMode`, so the old indices keep their meaning in existing scenes:

| Index | Mode | Frame | Armor (torso, arms, legs) | Helmet | Jetpack | First person meshes | Pilot head |
|---|---|---|---|---|---|---|---|
| 0 | FullArmor | shown | shown | shown | | | |
| 1 | FrameOnly | shown | | | | | |
| 2 | FullArmorJetpack | shown | shown | shown | shown | | |
| 3 | FirstPerson | | | | | shown | |
| 4 | Hidden | | | | | | |
| 5 | HelmetHidden | shown | shown | | | | |
| 6 | HelmetOffHead | shown | shown | | | | shown |

- The helmet is `armor_T60_PA_T60_Helmet` and its neck seal `armor_T60_HelmetNeck`, both from `PA_T60_Helmet.nif`. The T-60 helmet has no separate lamp mesh and no first person model.
- In `HelmetHidden` the frame's neck opening shows, because the rig has no pilot. That is expected.
- `HelmetOffHead` shows the pilot's own head: the human rig's default male head (face `BaseMaleHead.nif`, head rear, eyes, lashes, mouth), built by `tools\fo4rig_pilothead.py` with the human head part code. The parts are skinned with the NIFs' own weights to the PA bones of the same names, which is how the game shows a helmetless wearer. All ten bones they use exist on the PA skeleton, so nothing is folded.
- The neck ends inside the frame's suit collar; from the front, three-quarter, side and back views no gap shows (stills `progress\rig_rev7\r7h_pa_head_mode_*.png`).
- The head parts are display only, outside the export set, in the armor display layer. There is no hair and no hair colour switch on the power armor rig.
- `HelmetOffHead` is a third person mode. Through `FirstPersonCam` it shows the inside of the head; use `FirstPerson` there.

The table lives in `fo4RigInfo.meshVisibility` (`modes`: index, groups, the meshes each mode shows and hides; `pilotHead`). `fo4_rig_tools.set_mesh_mode("HelmetHidden")` sets a mode by name.

### Controls moved out of the armor (rig 2.2.1-pa)

- The collarbone arcs (`FKScapula_L/R`, `FKSubScapula_L/R`) float above the pauldrons, outside the helmet: no point buried and at least 2.6 units from the armor with the shoulders turned 20 degrees each way.
- The IK foot boxes are 1.9 times larger and centred on the boot. The leg still passes through the box's top face.
- 86 other controls that were more than half buried got a uniform scale of 1.25 to 2.5 about their own pivot.
- Controls that stay buried and are best picked in the AS Picker or the Control Panel: the armor piece controls, `FKIKArm`/`FKIKLeg`, the neck rings, `PipboyBone_L`, `Camera_M` and `CamTarget_M`.

Details: `docs\research\12_power_armor_report.md`, "Rig 2.2.1-pa".

Rig 2.2.2-pa adds what the human rig 2.2.2 adds (see the human guide): `Camera_M` behind the eye and above the helmet (out of the first person picture at every FOV), the head rings tilted out of the first person view, IK hand boxes in the hand joint's frame around the armored hand, rings turned onto their axes, and the hands' `Weapon` space with `frt.weapon_drives_hands` and `frt.hands_drive_weapon`.

Rig 2.2.3-pa: the IK hand boxes stay on the hand joint's axes but are centred on the wrist pivot, at their 1.4.0-pa size (a cube of edge 12.2903 units). The 2.2.2-pa box wrapped the armored hand (21.88 x 15.19 x 18.0 units, centre 8.1 units toward the fingers). A pivot-centred cube of edge 10 is 60 % inside the armor; the 1.4.0-pa size is at most 31 % inside in every mesh mode, so it did not have to grow. The power armor collarbone arcs did not change.

## Exporting

* `FO4_ExportJoints` holds the 110 bones of the vanilla PA third person `skeleton.hkx`; `fo4RigInfo.exportJoints[i]` is HKX bone `i`, `exportBoneNames[i]` its spelling. `fo4RigInfo.skeleton` is `PowerArmor`; `skeletonHkxGamePath` names the skeleton file.
* `fo4RigInfo.translateBones` lists the 36 translating bones. `fo4RigInfo.armorControls` and `spaceSwitch` are JSON tables.
* `exportBoneNamesFirstPerson` names the 94 bones of the PA first person skeleton; `L_RibHelper` and `R_RibHelper` have no joint here (empty entries, `firstPersonMissing`). See `firstPersonNote`.
* Use a power armor preset path, for example `meshes\actors\powerarmor\animations\...`. The HKX library's `3rdPPA*` and `Vanilla3rdPerson` presets take the bone list from the skeleton you pass.

## Tools

* `tools\fo4_rig_tools.py` (human rig lane) works on this rig: it reads only `fo4RigInfo`. Since rig 1.1.0-pa `fo4RigInfo.twist` gives every ring its axis pair (forearm rings ForeArm1 to Hand, because ForeArm2 sits on the elbow in power armor; upper arm rings UpperArm to ForeArm1), so `bone_twist`, `fix_twist_wrap` and `find_twist_wraps` work on all eight rings. The verifier checks `bone_twist` against its own measurement on both arms (within 1e-6 degrees).
* AdvancedSkeleton's tools: see `docs\rig\AdvancedSkeleton_Compatibility.md` (power armor columns) and "AdvancedSkeleton tools on this rig" in `docs\rig\FO4_Rig_Guide.md`; the same wrappers apply (`frt.mirror_pose`, `frt.as_dyn_add`, `frt.switch_limb_exact`) and `fo4_selector.show()` lists the 17 armor controls with the other FO4 controls.
* Mirror with IK spaces (hands in Weapon, COG, World or the other hand's space; feet in World or COG): the two rules in "Mirror and the IK spaces" in `docs\rig\FO4_Rig_Guide.md` apply unchanged. R2L and L2R give the destination the world mirror image of the source in the destination's own space and leave the weapon alone; Swap mirrors the whole pose, the weapon and its parts included. The power armor skeleton is close to symmetric (0.0015 units on the hands, 0.0004 on the feet at rest), so both sides land within 0.002 units of the reflection.
* AS's Picker (rig 1.2.0-pa): the rig carries AS's `biped` tab and its own `fo4pa` tab (namespaces `picker_biped`, `picker_fo4pa`, 260 units below the floor) with an item for each of the 61 FO4 controls, the 17 armor controls in a "Power armor" region. The Selector page is `as_selector\fo4pa.mel` (shelf button from `as_selector\fo4pa\install.mel`). With a human rig in the same scene each rig keeps its own tabs; the namespace menu picks the rig.
* Textures (rig 1.2.0-pa): the frame, the T-60 pieces, the jetpack and the first person models show their game textures (`textures\actors\powerarmor\...` in the rig folder, shared with the human rig), through the shared `tools\fo4rig_textures.py`. The three T-60 decal shapes use `T60BodyDecal_Blank.BGSM` and similar, which name no texture (paint jobs fill them through material swaps); they get a fully transparent material. Sources per mesh in `fo4RigInfo.meshSources`. Still: `progress\rig_rev7\pa_textured_front.png`, `pa_textured_threequarter.png`.
* Head: the pilot is not part of this rig (frame and armor only; the helmet covers the head in game), so the human rig's head parts do not apply here.
* `FO4_PA_Rig_Final.ma` references `$FO4RIG_ROOT/FO4_PA_AdvancedSkeleton_Rig.ma` and `$FO4RIG_ROOT/FO4_Environment.ma`; where animation scenes may live is in "Which file to open" of `docs\rig\FO4_Rig_Guide.md`.
* No Pip-Boy on this rig: the power armor frame records (`AAPowerArmorFrame` and its variants in `Fallout4.esm`) take biped slot 60, the Pip-Boy's slot, so the game removes the Pip-Boy in power armor in both views.
* `hax_fo4\maya_fo4_pa\` holds the retargeting library and the bake onto this rig, see `docs\pa\Retargeting_Guide.md`.

## Rebuilding and checking

```
set MAYA_DISABLE_CER=1
python "<toolkit folder>\pa\tools\build_fo4_pa_rig.py" --output-dir work\stage_pa
python "<toolkit folder>\pa\tools\build_fo4_pa_rig.py" --promote work\stage_pa --backup-dir work\backup_pa
```

The first command runs AdvancedSkeleton in a minimized Maya, then stage 2 under mayapy, the verifier and the final scene, all below the staging folder. The second replaces the live files when the staged logs show success. Neither touches a Maya you have open.

Since 2026-11-16 the script takes the same strict options as `tools\build_fo4_rig.py` (see the human guide, "Rebuilding"). An unknown option is an error. A build needs `--output-dir`. Checks run as `--verify-only --live` or `--as-tools-check --live` (or `--output-dir <staged build>`); the AS tools check runs the human script's check with the PA config. `--rebuild-base` is refused: run `pa\tools\build_fo4_pa_base_scene.py` and `verify_fo4_pa_base_scene.py` yourself to rebuild the base scene. `--config` and `--reference-test` exist only on the human script and fail here with a message.

Staged builds (rig 1.1.0-pa): `build_fo4_pa_rig.py --output-dir work\stage_pa` writes everything below that folder, the final scene included, and `build_fo4_pa_rig.py --promote work\stage_pa --backup-dir work\backup_pa` replaces the live rig, manifest and final scene only when the staged stage 2, verifier and final scene logs show success.

Fit and AS Rebuild: as on the human rig, the fit lives in `FO4_PA_Rig_Fit.ma` (fit skeleton in the root namespace, `FO4_PA_BaseScene.ma` referenced in namespace `base`), every AS Fit tool works there, and the build reads it when it exists (`--fit <scene>`, `--fit-generate`). `frt.open_fit_scene("pa")` and `frt.rebuild_rig_from_fit("pa")` are the one-click route. AS Build in the rig scene stops with a message and leaves the rig intact.

Measurement input: `work\pa\pa_vanilla_stats.json` from `python pa\tools\measure_pa_vanilla.py` (about one minute over 1,856 loose vanilla PA clips).

## Known limits

* The range space switch in `tools\fo4_rig_tools.switch_space` changes frames outside the range by up to 0.11 units on a keyed control (reported to the human rig lane; see the report).
* IK bakes of retargeted clips turn thighs and calves about their own axes by up to 1.6 degrees against the FK result (AS hinge knee); IK arm bakes need `elbow_hinge` and still differ by up to 2.5 degrees. FK bakes are exact to 0.08 degrees.
* Pauldrons have no automatic driver because vanilla gives none to copy.
* Not opened interactively; checks ran in mayapy and in minimized GUI Maya.
