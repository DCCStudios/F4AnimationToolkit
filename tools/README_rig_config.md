# Rig config: what a second rig must provide

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

The rig build reads one Python module with a dict called `CONFIG`. The human rig's is `tools\fo4rig_config_human.py`. Another rig (power armor) writes its own module or file with the same keys and selects it on the command line:

```
set MAYA_DISABLE_CER=1
python tools\build_fo4_rig.py --config pa\tools\fo4rig_config_pa.py --output-dir work\pa_stage
```

`--config` takes a module name on the tools path or a `.py` path (relative to the project folder or absolute). A file's folder goes on `sys.path` first, so the config can import its own helpers (`pa_common`). `--config` sets the environment variable `FO4RIG_CONFIG`, which `fo4rig_common.maya_env()` passes to every Maya process the build starts, and the mayapy scripts accept `--config` too. Without either, the human config is used.

`--output-dir` stages a build: the rig, final and environment scenes, the manifest, stage 1 files, logs and the build and verification JSON all go below that folder (`fo4rig_common.OUTPUT_ROOT` and `BUILD_WORK`). Copy the live manifest there first so the interface check compares against it. `--promote <staged folder> --backup-dir <folder>` copies a staged build over the live files, but only when its stage 2, verifier, GUI check and final scene logs all show success, and only after copying each replaced file to `<backup-dir>\<date_time>\`.

## State of the split (revision 5)

Every module of the build and both verifiers read rig names, tables and numbers from the config. Nothing in the build code names a human bone, an AS joint of the arm or leg, a mesh group or a pose value. Code that remains is generic to AdvancedSkeleton and Fallout 4: the AS root control `Main`, AS attribute names such as `FKIKBlend`, the AS node `buildPose`, the fo4 joint attributes (`fo4HkxIndex`, `fo4RestLocalMatrix`), and the build's own node names (`FO4Extras`, `fo4SpaceSwitch`, `fo4WeaponRest`, `fo4RigInfo`).

| Module | Reads from the config |
|---|---|
| `fo4rig_fit.py` (stage 1) | `fit`, `game_space` |
| `fo4rig_stage1_gui.py` (stage 1) | `base_scene`, `fit`, `geometry.root`, `game_space`, units |
| `fo4rig_stage2.py` | `sides`, `game_space`, `body_drive`, `direct_drives`, `translate_stats`, `twist_stats`, `twist`, `legs`, `arms`, `end_effector_sweeps`, `main_visibility`, `space_targets`, `space_switch`, `extras`, `first_person_rest`, `first_person_skeleton`, `geometry`, `locked_identity_nodes`, `export_bone_count`, `weapon_control`, `rig_version`, `base_scene`, `rig_scene`, `manifest`, `playback`, `time_unit`, and the camera keys through `fo4rig_camera` |
| `fo4rig_camera.py` | `camera`, `mesh_groups`, `mesh_modes` |
| `fo4rig_manifest.py` | the path in `manifest` (passed by stage 2) |
| `fo4rig_environment.py` | `environment`, `environment_scene`, units |
| `fo4rig_final_gui.py` | `rig_scene`, `final_scene`, `environment_scene`, `environment_namespace`, `rig_reference_node`, `playback`, units, `proof_dir`, `sides`, `arms`, `final_proof_ik_arms`, `final_as_switch` |
| `fo4rig_reference_test.py` | `rig_scene`, `final_scene`, `manifest`, `reference_test_keys`, `reference_test_steps`, `reference_test_frames`, `reference_test_probe`, `export_bone_count`, `translate_stats`, `first_person_rest`, `geometry.skeleton_layer`, `camera.control`, `verify.first_person_bone_count`, `proof_dir` |
| `verify_fo4_rig.py` | the build keys above, `third_person_skeleton`, and the whole `verify` section |
| `fo4rig_gui_check.py` | `rig_scene`, `main_visibility`, `verify.gui_fkik`, `verify.gui_build_pose_set` |
| `fo4_rig_tools.py` | nothing from the config: it reads the rig's own `fo4RigInfo` (`twist`, `weaponControl`, `spaceSwitch`, `view`, export lists), so it works on any rig in a scene, referenced or not |

Still hardcoded for the human rig: nothing.

`fo4rig_common.py` keeps machine paths (Maya and AdvancedSkeleton installs) and, for older scripts under `tools\research` only, aliases such as `C.FIT_TO_GAME` and `C.body_drive_map()` that resolve to the human config. The build does not use them.

## Keys a config must define

Name templates: a string with `{s}` takes the AS side suffix (`_L`, `_R`), a string with `{g}` the game side letter (`L`, `R`), as paired in `sides`.

### Paths, scene, units

`name`, `rig_version`, `base_scene` (input), `twist_weights_per_side`, `rig_scene`, `final_scene`, `environment_scene`, `manifest`, `proof_dir`, `rig_reference_node`, `environment_namespace`, `game_space` (group of the game joints), `first_person_skeleton`, `third_person_skeleton`, `translate_stats`, `twist_stats` (optional file), `time_unit`, `linear_unit`, `playback` (`min`, `max`, `animation_start`, `animation_end`). Build the output paths from `fo4rig_common.OUTPUT_ROOT` and `BUILD_WORK` so `--output-dir` stages them.

`control_axes_left` (rig 2.0.0, optional, default `game`) chooses the left side of the control axes step (`tools\fo4rig_axes.py`, run after stage 2 by both builds):
- `game`: game axes on both sides.
- `as_mirror`: AS's behaviour mirror on the left.

The environment variable `FO4RIG_CONTROL_AXES_LEFT` overrides it for one build.

`ik_control_joints` (rig 2.1.0, optional, default False; both shipped configs set True) makes the IK hand and foot controls and their `IKExtra` controls joints in the same axes step (`tools\fo4rig_ikjoint.py`): rotate about the game joint's axes, translate in world X, Y, Z at rest. False gives the 2.0.0 IK controls (Control Orient, game frame for both). The environment variable `FO4RIG_IK_CONTROL_JOINTS` (`0` or `1`) overrides it for one build. With `control_axes_left` `as_mirror` the left IK controls get AS's behaviour mirror of the right frame (not built or tested).

`export_bone_count`: number of HKX bones (indices 0 to n-1).

### Stage 1, fit skeleton (`fit`)

* `source`: the fit skeleton scene to start from (the Skyrim fit keeps the Skyrim rig's build options), `root` (its top node), `driving_system_source` (scene with the finger driving system).
* `to_game`: fit joint to game joint whose world position it takes (one side, AS mirrors the other), `delete` (fit joints removed with their children), `center` (fit joints set to x = 0), `fitted_side_sign` (-1 when the fitted side is at -X).
* `height`: (fit joint, game joint) whose heights give the scale ratio. `size_attributes`: fit joint attributes that are absolute lengths.
* `finger_tips`: (tip, segment start, segment end) per finger, `finger_tip_extension`.
* `foot`: `mesh`, `max_height`, fit joint names `ankle`, `toes`, `toes_end`, `heel`. `head_top`: `mesh`, `fit`, `head`.
* `twist_joints`: twistJoints per fit joint.
* `geometry_group` (base scene group that steps aside during the AS build) and `geometry_children` (moved under `geometry.root` afterwards).
* `side_prefix`: (fitted side letter, other side letter) of game joint names, for the symmetry report.
* `scene_name` (rig 1.2.0): file name of the editable fit scene (`FO4_Rig_Fit.ma`). Stage 1 writes it next to the rig every build (`fo4rig_fitscene.write_fit_scene`) and, when the rig folder already has one, builds from it instead of generating the fit (`--fit <scene>`, `--fit-generate`). Stage 1 also puts the AS Rebuild guard naming this file into `FitSkeleton.preRebuildScript`.

### Stage 2, game skeleton drive

* `sides`: ((AS suffix, game letter), ...) in build order.
* `body_drive`: game joint to the rig node (AS joint or control) that drives it. `direct_drives`: extra (game joint, rig node) pairs.
* `translate_stats`: JSON with `allow_translate` (HKX bone names that may translate), `allow_fraction`, `significant`. Other bones are rotation only.

### Twist (`twist`)

`fkik` (control with the toggles), `toggles` (`fore`, `up` attribute names), `vis` (Main switch), `matrices` (`up`, `fore`, `hand`: AS blended FK/IK matrix plugs), `clavicle` (AS joint), `segments` (`up`, `fore`: game bone pair spanning each segment), `game_clavicle`, `rings` (per ring: `name`, `bone`, `weight` key, `segment`, `fraction`, `as_joint` replaced or None, `radius`, and for the twist measurement `base` and `axis`, a pair of joints apart at rest; `axis_bone` is the older single-joint form), `rewire` (AS joint, source, parent), `as_twist_attributes`, `as_leftover_patterns`, `as_leftover_words`, `default_weights`.

### Legs, arms, sweeps

* `legs`: `fkik`, `ik`, `fk` (hip, knee, ankle controls), `as` (hip, knee, ankle joints), `game` (thigh, calf, foot), `hip_parent`, `foot_lock` (bool), `lock_attr`, `solve_reference_length`.
* `arms`: `fkik`, `ik`, `pole`, `fk` (clavicle, shoulder, elbow, wrist controls), `as_wrist`, `game_hand`.
* `end_effector_sweeps`: `side_sign` per AS suffix, `leg_ik`, `leg_fk`, `arm_fk`, `arm_ik` pose grids measured at build time.

### Controls and scene

* `main_visibility`: (attribute, default) pairs on `Main`.
* `extras`: list of dicts `name`, `bone`, `kind`, `size`, `colour` (a key of `fo4rig_util.COLOURS`), `vis`, `how` (`follow` or `child`), `parent`, `stage` (`early` or `late`), in build order.
* `space_targets` (label to transform) and `space_switch` (control to (labels, default label)). A label missing from `space_targets` means the control's own `parent`. A switched control's bone must translate.
* `weapon_control`: the control importers treat as the weapon.
* `first_person_rest`: `attr` on Main, `names`, `threshold` (bones whose first person reference differs by more get a rest switch).
* `geometry`: `root`, `variants` (mesh groups switched by `switch_attr` on Main), `reference_layers`, `skeleton_layer`. `locked_identity_nodes`: NIF-only parents locked at identity.
* `camera` (bone, control, placement, axes, FOVs, film aperture, clip planes, optional `third_person`), `mesh_groups`, `mesh_modes`, `environment`.
* `pipboy` (optional, rig 1.2.0, `fo4rig_pipboy.py`): `bone` (game joint the models attach to), `group`, `layer`, `attr` on the view control with `names` and `default`, `source` (where the model choice comes from), `models` (per key: `nif`, `name` of the mesh, `colour`), `skip_shapes`, `proxy_body_mesh` (also put a proxy of `Main.<geometry.switch_attr>` on the view control). Add the mesh names to `mesh_groups` and the groups to `mesh_modes` so meshMode picks the model. The power armor config has no `pipboy` (the frame takes the Pip-Boy's slot in game).
* `head_parts` (optional, rig 1.3.0, `fo4rig_headparts.py`): `source` (provenance text), `mesh_root` (folder holding `actors\...`), `parts` (per part: `name` of the mesh, `sex` (a `geometry.variants` group), `hdpt` EditorID, `type`, `nif` relative to `mesh_root`, `colour`, `hair` (goes under the hair group), `fold` ({bone pattern: skeleton joint} for bones the skeleton lacks and the file lists flat)), `skipped` (default parts not built, with `why`), `hair` (`attr` on the view control, `names`, `default`, `group` template with `{sex}`), `seams` ((face, rear, body) mesh names for the verifier). Add the part names to `mesh_groups` (`head`, `hair`) so meshMode drives them. `tools\fo4rig_head_data.py` re-derives the game facts from `Fallout4.esm`.
* Rig 1.4.0 keys (all optional):
  * `camera.control_shape`: the view control's curve kind from `fo4rig_util.shape_points` (`vaultGear`, default `frustum`).
  * `master` (`fo4rig_master.py`): `name`, `group`, `parent` (the AS group the master goes under), `carries` (the AS group it then holds, `MainSystem`), `shape`, `colour`, `height_mesh` (the mesh whose height sizes the controls), `diameter_of_height`. The extra that drives the game Root must follow `name` (`extras`: `RootMotion_M`).
  * `control_sizes` ({control: share of the character height across}), `line_widths` ((control patterns, width) pairs, first match wins), `fkik_defaults` ({plug: value}: attribute default and AS build pose; the final scene sets the value).
  * `hair_color` (`fo4rig_haircolor.py`): `attr`, `nice_name`, `default`, `palette` (game path), `source`, `colours` ((name, palette row) pairs). Needs the texture override `{"hair_color": True}` on each hair mesh.
  * `outfits` (`fo4rig_outfit.py`): `attr`, `names` (None first), `default`, `main_proxy`, `mesh_root`, `slot_meshes` ({biped slot: body meshes the slot replaces}), `entries` (per outfit: `name`, `armo`, `arma`, `slots`, `arma_slots`, `colour`, `models` (per sex: `third_person`, `first_person` NIF and `swap`, the material swap name), `material_swaps` ({swap name: {base BGSM: substitute}})). Add `<sex>_<name>_thirdPerson` and `_firstPerson` to `mesh_groups` (`outfit_third_person`, `outfit_first_person`).
  * `anim_object_controls` (`fo4rig_animobjects.py`): `attr`, `nice_name`, `names`, `default`, `from_main_vis` (the Main switch whose offsets hold the controls).
  * `panel` (`fo4rig_panel.py`): `name` (`Panel3D`), `as_layout` (AS's biped layout scene), `tools_module`. Uses `as_picker` for labels and regions.
* `textures` (optional, rig 1.3.0, `fo4rig_textures.py`): `folder` (below the rig folder; file nodes hold `<folder>/<game texture path>` relative to the rig scene), `game_data` (Data folder whose BA2 archives are read), `loose_folders`, `max_size`, `overrides` (per mesh `diffuse` for a head part texture set, `alpha_cut` to draw a blended material as a cut-out at that alpha), optional `viewport` (extra `hardwareRenderingGlobals` values; `alphaCutPrepass` 1 is always set). Materials are lambert with diffuse 1. Every mesh under `geometry.root` with `fo4SourceNif` and `fo4ShapeName` (or `fo4ShapeNames`, JSON, in face order) is textured and recorded in `fo4RigInfo.meshSources`. Converted files are written with the toolkit's `maya_fo4.materials.prepare_texture` and copied into the folder; promotion merges the folder file by file (both rigs share it).
* `as_picker` (optional, rig 1.3.0, `fo4rig_aspicker.py`): `as_tools_version`, `biped_picker_scene` (AS's own picker scene to embed), `biped_namespace`, `biped_placement`, `namespace` (the rig's tab, `picker_<label>`), `placement`, `selector_page`, `selector_folder`, `selector_scale`, `label_pixel`, `skip_patterns` (AS sub controls left out), `regions` (label, `patterns` in order, `origin`, `columns`, `item` size, optional `sizes`, `colour`), `other_region` (catches any control no region matched), `labels` ((regular expression, replacement), first match wins). The verifier allows exactly the two picker namespaces.
* Final scene references (rig 1.3.0): `fo4rig_final_gui.relative_references` writes `$FO4RIG_ROOT/<file>` (`fo4rig_common.RIG_ROOT_VAR`); `fo4rig_common.maya_env()` sets `FO4RIG_ROOT` to the build's output folder for every Maya process the build starts.
* Stage 2 of both rigs runs `fo4rig_ascompat.py` (no keys): `connect_orphan_attributes` and `add_extra_name_guards`, which keep AS's Remove Unused Attributes and Bake Controls to ExtraControls working.
* Rig 2.2.1 keys (all optional):
  * `control_reshape` (`fo4rig_reshape.py`, run in the axes step after the curves are put back on their AS-built shape): {control: {`translate` (world), `scale` (number or per axis), `pivot` (`centroid`, `bottom`, `control` or a point), `mirror` (an `_L` entry also makes the `_R` one with x negated)}}. CVs only. The reshaped shape becomes the approved reference; `fo4RigInfo.controlReshape` keeps the spec, the resolved pivot and the AS-built CVs, and the verifier proves each reference is that shape moved by that transform and that the reshaped set is exactly this table.
  * `control_clearance` (`fo4rig_axes_check.check_clearance`, measured with `fo4rig_clearance.py`): `states` ({name: {plug: value}} view states), `collar` and `collar_min` (no buried point, at least that far from the visible meshes, at rest and with the collarbones turned +-20 degrees about each axis), `feet` and `feet_min` (no buried point below the ankle, at least that far from the boot), `bulk_target` (the controls of `control_reshape` with pivot `control` at most that share buried). A point is buried when the visible meshes block it from all 13 view directions.
  * `pilot_head` (power armor, `fo4rig_pilothead.py`): `source`, `mesh_root`, `group` (template with `{sex}`), `sexes`, `display_layer`, `parts` (as `head_parts`). Built with `fo4rig_headparts.build_part` before the camera module, so add `pilot_head_<sex>: [group]` to `mesh_groups` and a mode that lists it. A female head is a config entry: its parts, `"female"` in `sexes`, a group and an appended mode.
  * Mesh modes are stored as integers in scenes: append new ones at the end of `mesh_modes`. The manifest treats appended enum values as additions.
* Rig 2.2.2 keys (all optional):
  * `control_reshape` also takes `rotate` (euler XYZ degrees about the pivot), `box` ({`min`, `max`} in the control's own frame at rest: a cube curve's CVs go to that box's corners, CV order kept) and `align_normal` (turn a flat curve about its pivot so its plane normal lies on the nearest local axis of the control; the rotation is computed from the AS-built CVs and recorded, and the verifier recomputes it).
  * `first_person_view` (`fo4rig_axes_check.check_first_person_view`, `fo4rig_fpview.py`): `camera_controls` (no point in the first person picture at the FOV minimum, default and maximum), `head_controls` (none at the default FOV), `clips` (vanilla first person clips, sampled at `frames` frames each), `sighted` ({plug: value} for the sighted preview).
  * `ik_hand_shape`: `controls`, `tolerance_deg` (box edges along the hand joint's axes), `turn_deg` (the control turned about each axis), optional `buried_max`.
  * `weapon_control` (the control the IK hands' Weapon space follows) and `weapon_space_test`: `clips` (vanilla third person clips), `frames`, `retarget` (power armor: take the clips through `maya_fo4_pa.retarget`).
  * `ik_spaces` hands may list `Weapon` (appended); `cycleGuard` names, per space, the control it follows (`{"RightHand": "IKArm_R", "Weapon": "Weapon_R"}`).
* `final_proof_ik_arms`, `final_as_switch`, `proof_mesh_modes` (`first_person`, `no_environment`): poses and mesh modes for the final scene's proof images and its AS switch check. Outside proof shots are framed on `geometry.root`.
* `reference_test_keys`, `reference_test_steps`, `reference_test_frames`, `reference_test_probe`.

### Verifier expectations (`verify`)

What a check cannot derive from the build keys: `first_person_bone_count`, `mesh_count`, `rest_switched_bones`, `vanilla_parents`, `skyrim_inspect`, `control_families`, `fingers_control`, `fingers_attrs`, `head_global`, `ik_feet_hold`, `responses`, `responses_late`, `extras_skip_response`, `space_old_attributes`, `space_pose`, `space_movers`, `space_parent_mover_step`, `space_depends`, `space_range` (control, bone, space, frames, key times, tangents, keyed values), `weapon_rest_pose`, `twist`, `twist_wrap`, `group_node`, `group_delta`, `group_pose`, `end_effectors`, `fk_follow_pairs`, `fk_follow_rotations`, `fk_blends`, `fk_blends_centre`, `ik_follow`, `hand_attachment`, `view_move`, `view_fov_bone_control`, `view_fovs`, `mesh_mode_visibility`, `manifest_mutations`, `bake_keys`, `bake_constants`, `bake_min_animated_bones`, `cluster_nodes`, `cluster_patterns`, `gui_fkik`, `gui_build_pose_set`. Each is commented in `fo4rig_config_human.py`. Derived from the build keys: the space switch table, which bones each extra control moves (its game descendants), the twist probes, the leg and arm names, the hidden visibility groups.

## Requirements proven by a second rig (power armor)

The power armor lane built `FO4_PA_AdvancedSkeleton_Rig.ma` (config `pa\tools\fo4rig_config_pa.py`, its own stage 2 copy `pa\tools\pa_stage2.py`) and reused the shared modules. What that second skeleton needed, and where the config carries it:

* Per-side twist weights. PA upper arm weights differ left and right. Set `twist_weights_per_side` to True and give the measurement file `per_side` entries (`LForeArm2`, `RUpperTwist1`, ...).
* A twist weight of 0. The PA forearm twist bones never rotate. A weight of 0 is valid: the ring's bone does not take part in the automatic twist, and `twistOffset` still works.
* Twist axes that do not come from a single rest offset. In power armor `ForeArm2` sits on the elbow (rest offset 0.00027 units), so an axis taken from its offset is meaningless and `bone_twist` read 0. Each ring's `axis` names two joints that are apart at rest (PA: `ForeArm1` to `Hand`). `fo4_rig_tools` reads the pair from `fo4RigInfo.twist` and raises a clear error on an axis shorter than 0.01 units. A rig built without `fo4RigInfo.twist` falls back to the human table and hits that error on such a skeleton, so a second rig's stage 2 must write the table.
* Hands parented to a different forearm bone (the PA hand is a child of `ForeArm1`). The axis pair and the per-ring `base` cover it; nothing assumes the hand hangs off the last twist bone.
* Extra armor bones with controls that follow a game parent joint: an `extras` entry with `how` `follow` and a game joint as `parent`.
* A translate set measured per skeleton: `translate_stats` points at that rig's own measurement.
* The PA first person skeleton is byte identical to the human one (113 NIF nodes, 94 HKX bones, same reference pose), so first person power armor clips belong on the human rig.

The PA lane's verifier `pa\tools\verify_fo4_pa_rig.py` passed 48 of 48 against the revision 5 shared modules, and 49 of 49 on rig 1.1.0-pa, whose stage 2 now writes `fo4RigInfo.twist` with axis pairs.

## Fit skeleton for reuse

Since rig 1.2.0 the editable fit is `FO4_Rig_Fit.ma` (power armor `FO4_PA_Rig_Fit.ma`) in the rig folder: it holds the fit with its finger driving system, and the build reads it. The older reference copy below is still written.

The canonical fit skeleton is `work\FO4_FitSkeleton.ma`, written by stage 1 of every human build (`fo4rig_common.FIT_REFERENCE`, staged builds write it below the output folder and `--promote` copies it). Since revision 5 it holds `FitSkeleton` as its top node: earlier files also held AS's `Group` parent, and AdvancedSkeleton refuses to build from a fit skeleton under a node called `Group`. Stage 1 checks the written file. The file has the joints, their attributes and the build options, not the finger driving system (exported without channels); take that from `fit.driving_system_source`, the AS stock `bipedGame.ma`.

## Rules the build enforces

* Control names end in `_L`, `_R` or `_M` so AS tools accept them, and no control shares a name with a game joint.
* The interface manifest: a rebuild that removes or changes a control, a keyable attribute, an enum list, a rotate order or a default is refused unless `--accept-interface-change` is given. Since rig 1.2.0 the manifest also lists the non-keyable attributes shown in the channel box (marked `"keyable": false`, such as `View_M.pipboy` and `Main.bodyMesh`), and a keyable attribute that becomes non-keyable counts as breaking.
* Names stored in `fo4RigInfo` carry no namespace.
