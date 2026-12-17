# AdvancedSkeleton compatibility of the FO4 rigs

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

Date: 2026-11-14, Picker and Selector section updated 2026-11-15. Rigs: human 1.2.0 (`FO4_AdvancedSkeleton_Rig.ma`), power armor 1.1.0-pa (`FO4_PA_AdvancedSkeleton_Rig.ma`); the matrix was measured on those. Human 1.3.0 and power armor 1.2.0-pa add head parts, textures and the AS picker tabs and Selector page (see "Selector and Picker"); the AS tools check repeats the core rows on them. AdvancedSkeleton 6.945 (`<AdvancedSkeleton folder>\AdvancedSkeleton.mel`; the Selector, picker and panel files embed the same 285 tool procedures, version 6.9406, identical to the main file's). Maya 2025.

The question: do AdvancedSkeleton's own tools still work on these rigs after the FO4 layer (game skeleton driven by constraints and matrix nodes, swing-twist rings in place of the AS arm twist, left leg foot lock, 42 FO4 controls with proxy `space` attributes, camera and view control, fit joints removed, `Main` scale and `Group` locked, 837 dead channels non-keyable)?

Short answer: yes for everything an animator uses day to day. Four AS features broke because of the FO4 layer and are fixed in the build (Rebuild in the rig scene, Bake Controls to ExtraControls, Remove Unused Attributes, and on power armor the shared twist tools). Four need a small wrapper in `fo4_rig_tools` (Mirror's twist ring sign, Mirror Swap on the FO4 centre controls, JointChain dynamics, the exact left leg switch). AS's FBX export, root motion and Unreal mannequin tools do not apply to these rigs, with the reason below. AS's Fit and Rebuild work in the new fit scene.

## How it was tested

`tools\fo4rig_as_compat.py` runs every feature below in GUI Maya (started minimized, `MAYA_DISABLE_CER=1`, ended through `hard_exit`, heartbeat stall watchdog in the launcher), on three rigs and in four scene forms:

* direct: the rig file opened; final: the final scene, rig referenced with no namespace; ns: a new scene with the rig referenced in namespace `B`; two: the final scene plus a second rig in namespace `B`, tools run on `B`, and the rig without a namespace must not move.
* The stock rig is a plain AS 6.945 biped built from AS's own `bipedGame` fit with the same options (game engine, offset parent matrix, sub and extra controllers): `work\as_gui_test.ma`. A failure that happens there too is AdvancedSkeleton's, not ours.
* Outcomes are measured on the game skeleton (the 95 or 110 export bones), not only on controls. Dialogs were answered by a Qt timer that existed only in the test session and logged every dialog with its text and the button pressed (`work\as_compat\final\dialogs.json`).
* The fit scene form opens `FO4_Rig_Fit.ma` and `FO4_PA_Rig_Fit.ma`.

Results: `work\as_compat\final\results.jsonl` (526 rows, rigs as promoted), the run on rig 1.1.0 before the fixes `work\as_compat\baseline\results.jsonl`. Rerun: `python tools\fo4rig_as_compat.py --rigs stock,human,pa --forms direct,final,ns,two,fit --out <folder>` (about ten minutes).

Legend: W works as on a stock AS rig; D works, with the difference in the notes; B broken by the FO4 layer; A fails on the stock AS rig too (AdvancedSkeleton); N not applicable; U not tested; - not run in that form (AS window tools that build or change the rig run on the rig file only; on a reference Maya refuses most of them on any rig).

## Matrix

| Feature | Where | AS procedure | Human direct | Human final | Human ns | Human two | PA direct | PA final | PA ns | PA two | Stock AS rig |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Selector opens, lists the rig's controls | Selector:biped shelf button | `asSelectorbiped` | W | W | W | W | W | W | W | W | W |
| Selector All button selects ControlSet | Selector | `asSelect "biped" {"ControlSet"}` | W | W | W | W | W | W | W | W | W |
| Selector button select, Key, LinearKey, highlight | Selector button and its right-click menu | `asSelect, asKey, asLinearKey, asSelChange` | W | W | W | W | W | W | W | W | W |
| Selector namespace menu and set | Selector, set button | `asSetNameSpaceFromSelection, asPopulateNameSpaceMenu` | W | W | W | W | W | W | W | W | W |
| Picker opens, loads the biped tab, selects | picker shelf button | `asPicker, asPickerLoad, asSelChange` | W | W | W | W | W | W | W | W | W |
| FO4 controls Selector (addition) | tools/fo4_selector.py | `asSelect, asKey, frt.switch_space` | W | W | W | W | W | W | W | W | - |
| Key all controls | Selector All right-click > Key | `asKey "biped" {"ControlSet"}` | W | W | W | W | W | W | W | W | W |
| Pose > Reset (Go to Build Pose) | Selector or Picker Pose menu | `asGoToBuildPose <ui>` | W | W | W | W | W | W | W | W | W |
| Go to Build Pose button | AS window, bottom and Publish | `asGoToBuildPose bodySetup` | W | W | W | W | W | W | W | W | W |
| Pose > Tpose | Selector Pose menu | `asGoToTPose` | W | W | W | W | W | W | W | W | W |
| Pose > Copy and Paste | Selector Pose menu | `asCopyToClipBoard 0, asPasteFromClipBoard 0` | W | W | W | W | W | W | W | W | W |
| Pose > Mirror, right to left | Selector Pose menu, options box | `asMirror, asMirrorOptions` | D | D | D | D | D | D | D | D | W |
| Pose > Mirror, swap | Selector Pose menu, options box | `asMirror (asMOSideFlip)` | W | W | W | W | W | W | W | W | W |
| Mirror swap on FO4 centre and unpaired controls | Selector Pose menu | `asMirror` | D | D | D | D | D | D | D | D | - |
| Mirror with the twist ring fix (addition) | fo4_rig_tools.mirror_pose | `asMirror + twistOffset sign` | W | W | W | W | W | W | W | W | - |
| Mirror swap with the centre control fix (addition) | fo4_rig_tools.mirror_pose('swap') | `asMirror + world mirror` | W | W | W | W | W | W | W | W | - |
| Anim > Copy and Paste | Selector Anim menu | `asCopyToClipBoard 1, asPasteFromClipBoard 1` | W | W | W | W | W | W | W | W | W |
| Anim > Clean (delete static channels) | Selector Anim menu | `asDeleteStaticChannels` | W | W | W | W | W | W | W | W | W |
| FK/IK Switch (with align) | Selector FKIK button right-click > Switch | `asSwitchFK2IK, asSwitchIK2FK` | D | D | D | D | D | D | D | D | W |
| Anim > SwitchFKIK | Selector Anim menu | `asAutoSwitchFKIK` | D | D | D | D | D | D | D | D | W |
| FK/IK Align | Selector FKIK button right-click > Align | `asAlignFK2IK, asAlignIK2FK` | D | D | D | D | D | D | D | D | W |
| Anim > Bake, FK to IK and IK to FK over the range | Selector Anim > Bake window | `asAnimBakeFKIK` | D | D | D | D | W | W | W | W | W |
| Anim > Bake, Controls to ExtraControls and back | Selector Anim > Bake window | `asAnimBakeToExtra, asAnimBakeExtra` | W | W | W | W | W | W | W | W | W |
| Anim > QuickIK and its bake | Selector Anim menu, Bake window | `asQuickIK, asAnimBakeQuickIK` | W | W | W | W | W | W | W | W | W |
| Anim > SwitchPivot | Selector Anim menu | `asAutoSwitchPivot` | W | W | W | W | W | W | W | W | W |
| Anim > PivotControl | Selector Anim menu | `asPivotControl` | W | W | W | W | W | W | W | W | W |
| Parent > Add parent constraint | Selector Parent menu | `asParentAdd` | W | W | W | W | W | W | W | W | W |
| Dynamics > Add Controller-Dynamics, Remove | Selector Dynamics menu | `asCtrlDynAdd, asDynRemove` | W | W | W | A | W | W | W | A | W |
| Dynamics > Add JointChain-Dynamics | Selector Dynamics menu | `asDynAdd` | B | B | A | A | B | B | A | A | W |
| Dynamics > Add JointChain-Dynamics (HairSystem) | Selector Dynamics menu | `asDynAddHairSystem` | B | B | A | A | B | B | A | A | W |
| JointChain-Dynamics through the wrapper (addition) | fo4_rig_tools.as_dyn_add | `asDynAdd` | W | W | A | A | W | W | A | A | - |
| Display > GimbalLock | Selector Display menu | `asVisualizeGimbalLock` | W | W | W | A | W | W | W | A | W |
| Display > Controls (and the ` hotkey) | Selector Display menu | `asControlsVisibilityToggle` | W | W | W | W | W | W | W | W | W |
| Display > FaceCtrls detach | Selector Display menu | `asFaceCtrlsDetach` | N | N | N | N | N | N | N | N | N |
| Windows: Bake, Mirror options, TimeEcho, Deformable, HumanIK, Filter, Reference Editor, Replace | Selector menus | `asAnimBake, asMirrorOptions, asTimeEchoUI, asDeformableUI, asHumanIKUI ...` | W | W | W | W | W | W | W | W | W |
| File > Export Fbx | Selector File menu, AS Export section | `asExportFbxBrowser` | W | B | A | B | W | B | A | B | W |
| File > Create Reference | Selector File menu | `asReferenceBrowser` | W | W | W | W | W | W | W | W | W |
| WalkDesigner (start, mix, bake) | AS window > Tools | `asWalkDesigner, asWDStart, asWDBake` | W | W | W | W | W | W | W | W | W |
| AnimationTester | AS window > Tools | `asAnimationTesterUI` | W | W | W | W | W | W | W | W | W |
| SelectorDesigner, PoserDesigner, NameMatcher, ML tools | AS window > Tools | `asSelectorDesigner, asPoserDesigner ...` | W | W | W | W | W | W | W | W | W |
| Game Engine > RootMotion Create, Delete | AS window > Body > Game Engine | `asCreateGameEngineRootMotion` | N | - | N | - | N | - | N | - | W |
| RootMotion with AS's old 'root' name | AS window > Body > Game Engine | `asCreateGameEngineRootMotion` | N | - | - | - | N | - | - | - | - |
| Game Engine > Scaling Enable, Disable | AS window > Body > Game Engine | `asGameEngineScaling` | W | - | - | - | W | - | - | - | W |
| Unreal Joints > Create (mannequin) | AS window > Body > Unreal Joints | `asCreateUnrealMannequinJoints` | B | - | - | - | B | - | - | - | D |
| Rename to Unreal, Restore | AS window > Body > Unreal Joints | `asExportRenameToUnreal` | A | - | - | - | A | - | - | - | A |
| Partial Joints Create, Delete | AS window > Body > Partial Joints | `asCreatePartialJoints` | N | - | - | - | N | - | - | - | W |
| Custom Orient joints Create, Delete | AS window > Body > Game Engine | `asCustomOrientJointsCreate` | N | - | - | - | N | - | - | - | W |
| Squash Controller Create, Delete | AS window > Body > Squash Controller | `asCreateSquashController` | A | - | - | - | A | - | - | - | B |
| Control Curves: mirror, scale, colour, swap, auto scale | AS window > Body > Control Curves | `asMirrorControlCurves, asScaleControlCurves ...` | W | - | - | - | W | - | - | - | W |
| Display and Publish buttons | AS window > Display, Publish | `asJointsVisibility, asDisplayRigRLA, asSetDisplayLayersToR, asTagAllControllers` | W | - | D | - | W | - | D | - | W |
| Optimize > Delete Unused joints | AS window > Optimize, Export | `asDeleteUnusedJoints` | W | - | - | - | W | - | - | - | W |
| Optimize > Remove Unused Attributes | AS window > Optimize | `asRemoveAllUnusedAttributes` | W | - | - | - | W | - | - | - | W |
| Optimize > Remove Unused Influences, Prune Small Weights; Rebuild dagPose | AS window > Optimize, Export | `asRemoveAllUnusedInfluences, asPruneSmallWeights, asReBuildDagPose` | W | - | - | - | W | - | - | - | W |
| Publish | AS window > Publish | `asPublish` | W | - | - | - | W | - | - | - | W |
| BodyRig export | AS window > Export | `asExportBodyRig` | W | - | - | - | W | - | - | - | W |
| Motion System > Create, Delete HumanIK | AS window > Body > Motion System | `asCreateHumanIK` | W | - | - | - | W | - | - | - | W |
| Build AdvancedSkeleton (Rebuild) in the rig scene | AS window > Body > Build | `asReBuildAdvancedSkeleton` | D | - | - | - | D | - | - | - | W |
| Toggle Fit/Adv and Fit Mode in the rig scene | AS window > Body > Build, Fit | `asToggleFitAdvancedSkeleton, asFitMode` | N | - | - | - | N | - | - | - | W |
| Delete Adv | AS window > Body > Build | `asDeleteAdvanced` | W | - | - | - | W | - | - | - | W |
| Fit scene: FitSkeleton, driving curves, base scene reference | FO4_Rig_Fit.ma, FO4_PA_Rig_Fit.ma | `(addition)` | W | - | - | - | W | - | - | - | - |
| Fit scene: Fit Mode, Build AdvancedSkeleton, Toggle, Delete Adv | AS window in the fit scene | `asFitMode, asReBuildAdvancedSkeleton, asToggleFitAdvancedSkeleton, asDeleteAdvanced` | W | - | - | - | W | - | - | - | - |

Counts (cells over all forms): human {"A": 11, "B": 7, "D": 26, "N": 10, "W": 129}; power armor {"A": 11, "B": 7, "D": 22, "N": 10, "W": 133}

### Measured notes per feature (human, power armor; direct form)

| Feature | Human | Power armor |
|---|---|---|
| Selector opens, lists the rig's controls | 82 buttons, all resolve; 193 rig controls are not on the biped Selector | 82 buttons, all resolve; 208 rig controls are not on the biped Selector |
| Selector All button selects ControlSet | selects exactly the 271 ControlSet members | selects exactly the 286 ControlSet members |
| Selector button select, Key, LinearKey, highlight | button selects, Key and LinearKey key the control | button selects, Key and LinearKey key the control |
| Selector namespace menu and set | namespace menu ':' (items [':']) | namespace menu ':' (items [':']) |
| Picker opens, loads the biped tab, selects | picker tab loads, clicking an item selects the rig control (namespace :) | picker tab loads, clicking an item selects the rig control (namespace :) |
| FO4 controls Selector (addition) | 43 FO4 controls listed, select and key through AS's asSelect and asKey, space switch with match from the menu | 58 FO4 controls listed, select and key through AS's asSelect and asKey, space switch with match from the menu |
| Key all controls | 1206 curves, none on non-keyable channels, pose unchanged | 2088 curves, none on non-keyable channels, pose unchanged |
| Pose > Reset (Go to Build Pose) | game bones at zero; 3 keyable channels not at their default (e.g. ['IKSpine3_M.followRoot', 'FKIKLeg_R.FKIKBlend', 'FKIKLeg_L.FKIKBlend']) | game bones at zero; 3 keyable channels not at their default (e.g. ['IKSpine3_M.followRoot', 'FKIKLeg_L.FKIKBlend', 'FKIKLeg_R.FKIKBlend']) |
| Go to Build Pose button | zero pose 3.6e-07 | zero pose 4.9e-07 |
| Pose > Tpose | T-pose applied, hand 0.00 units from shoulder height | T-pose applied, hand 0.00 units from shoulder height |
| Pose > Copy and Paste | pasted pose differs by 0 units 3.42e-06 deg | pasted pose differs by 0 units 3.42e-06 deg |
| Pose > Mirror, right to left | arm 0.0103 units 40.00 deg, leg 0 units 0.00 deg | arm 0.00602 units 40.00 deg, leg 0 units 0.00 deg |
| Pose > Mirror, swap | swap: 0.00992 and 0.00423 units | swap: 0.00602 and 0.00489 units |
| Mirror swap on FO4 centre and unpaired controls | unpaired _M FO4 controls: AnimObjectA_M 19.78 off the mirror, CamTarget_M 13.83 off the mirror, RootMotion_M 10.00 off the mirror; Weapon_R (no _L partner) left as it was | unpaired _M FO4 controls: AnimObjectA_M 19.09 off the mirror, CamTarget_M 13.83 off the mirror, RootMotion_M 10.00 off the mirror; Weapon_R (no _L partner) left as it was |
| Mirror with the twist ring fix (addition) | left arm on the mirror image within 0.011 units, 2.41e-06 deg (AS alone: twist off by twice the offset) | left arm on the mirror image within 0.00602 units, 2.41e-06 deg (AS alone: twist off by twice the offset) |
| Mirror swap with the centre control fix (addition) | centre FO4 controls on the mirror image within 9.25e-06 units | centre FO4 controls on the mirror image within 3.13e-15 units |
| Anim > Copy and Paste | frame 5 after paste differs by 0 units | frame 5 after paste differs by 0 units |
| Anim > Clean (delete static channels) | 1206 curves before, 1 after, animated curve kept True | 2088 curves before, 1 after, animated curve kept True |
| FK/IK Switch (with align) | arms and right leg exact (4e-05 units); left leg pops 0.150 units (foot lock residual) | arms and right leg exact (5.2e-05 units); left leg pops 0.011 units (foot lock residual) |
| Anim > SwitchFKIK | arms and right leg exact (4e-05 units); left leg pops 0.150 units (foot lock residual) | arms and right leg exact (5.2e-05 units); left leg pops 0.011 units (foot lock residual) |
| FK/IK Align | after Align, FK and IK give the same game pose within 4.05e-05 units (left leg 0.15) | after Align, FK and IK give the same game pose within 5.19e-05 units (left leg 0.0101) |
| Anim > Bake, FK to IK and IK to FK over the range | over frames 0 to 10 the game bones move 0.000291 units (left leg 0.167) | over frames 0 to 10 the game bones move 0.000658 units (left leg 0.00896) |
| Anim > Bake, Controls to ExtraControls and back | game bones move 0 and 3.22e-14 | game bones move 0 and 5.22e-14 |
| Anim > QuickIK and its bake | QuickIK drives the FK arm (game arm moved 11.48), bake removes it | QuickIK drives the FK arm (game arm moved 9.52), bake removes it |
| Anim > SwitchPivot | pivot moved to the target, game foot moved 0 | pivot moved to the target, game foot moved 0 |
| Anim > PivotControl | pivot locator IKLeg_R_PivotControl created and connected | pivot locator IKLeg_R_PivotControl created and connected |
| Parent > Add parent constraint | IKArm_L follows the new parent (hand moved 8.00), attribute ['parentToasc_parent'] | IKArm_L follows the new parent (hand moved 8.00), attribute ['parentToasc_parent'] |
| Dynamics > Add Controller-Dynamics, Remove | controller dynamics added | controller dynamics added |
| Dynamics > Add JointChain-Dynamics | file: <AdvancedSkeleton folder>/AdvancedSkeletonFiles/picker/picker.mel line 3877: Unable to find FitJoint for:"FKSpine1_M". | file: <AdvancedSkeleton folder>/AdvancedSkeletonFiles/picker/picker.mel line 3877: Unable to find FitJoint for:"FKSpine1_M". |
| Dynamics > Add JointChain-Dynamics (HairSystem) | file: <AdvancedSkeleton folder>/AdvancedSkeletonFiles/picker/picker.mel line 3877: Unable to find FitJoint for:"FKSpine1_M". | file: <AdvancedSkeleton folder>/AdvancedSkeletonFiles/picker/picker.mel line 3877: Unable to find FitJoint for:"FKSpine1_M". |
| JointChain-Dynamics through the wrapper (addition) | joint chain dynamics added through fo4_rig_tools.as_dyn_add (markers removed) | joint chain dynamics added through fo4_rig_tools.as_dyn_add (markers removed) |
| Display > GimbalLock | ran | ran |
| Display > Controls (and the ` hotkey) | hides and shows the controls (Main stays, as on any AS rig) | hides and shows the controls (Main stays, as on any AS rig) |
| Display > FaceCtrls detach | the rig has no AS face setup (ran, nothing to do) | the rig has no AS face setup (ran, nothing to do) |
| Windows: Bake, Mirror options, TimeEcho, Deformable, HumanIK, Filter, Reference Editor, Replace | all opened | all opened |
| File > Export Fbx | opens the FBX export file browser (cancelled here); AS exports its own deformation joints, the FO4 pipeline exports the game skeleton with the Hax exporter | opens the FBX export file browser (cancelled here); AS exports its own deformation joints, the FO4 pipeline exports the game skeleton with the Hax exporter |
| File > Create Reference | opens the file browser (cancelled here) | opens the file browser (cancelled here) |
| WalkDesigner (start, mix, bake) | walk baked onto 63 curves, right foot travels 20.7 units, lowest foot at y 2.83 | walk baked onto 63 curves, right foot travels 32.9 units, lowest foot at y -10.98 |
| AnimationTester | window opens | window opens |
| SelectorDesigner, PoserDesigner, NameMatcher, ML tools | open | open |
| Game Engine > RootMotion Create, Delete | AS names its root motion joint RootMotion_M, the name of the FO4 control that already drives the game Root; AS refuses (file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 63406: "RootMotion_M" already exists) | AS names its root motion joint RootMotion_M, the name of the FO4 control that already drives the game Root; AS refuses (file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 63406: "RootMotion_M" already exists) |
| RootMotion with AS's old 'root' name | with AS's old-name option it builds joint 'root' under the AS deformation system; it moves the game bones 0.00 units through the AS joints, but the game Root bone (exported root motion) follows RootMotion_M, not this joint | with AS's old-name option it builds joint 'root' under the AS deformation system; it moves the game bones 0.00 units through the AS joints, but the game Root bone (exported root motion) follows RootMotion_M, not this joint |
| Game Engine > Scaling Enable, Disable | zero pose 3.4e-08 after enable, 3.4e-08 after disable | zero pose 3e-08 after enable, 3e-08 after disable |
| Unreal Joints > Create (mannequin) | file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 60989: setAttr: A child attribute of 'Main.scale' is locked or connected and cannot be modified. | file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 60989: setAttr: A child attribute of 'Main.scale' is locked or connected and cannot be modified. |
| Rename to Unreal, Restore | AS refuses on any rig built with offset parent matrix: file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 24574: This rig is using OPM (OffsetParentMatrix), this can not be renamed to Unreal | AS refuses on any rig built with offset parent matrix: file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 24574: This rig is using OPM (OffsetParentMatrix), this can not be renamed to Unreal |
| Partial Joints Create, Delete | partial joints created and deleted; they drive nothing in the FO4 export (the game skeleton has no such bones) | partial joints created and deleted; they drive nothing in the FO4 export (the game skeleton has no such bones) |
| Custom Orient joints Create, Delete | creates and deletes AS custom orient joints; the FO4 export reads the game skeleton, not these | creates and deletes AS custom orient joints; the FO4 export reads the game skeleton, not these |
| Squash Controller Create, Delete | file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 58647: No object(s) to duplicate | file: <AdvancedSkeleton folder>/AdvancedSkeleton.mel line 58647: No object(s) to duplicate |
| Control Curves: mirror, scale, colour, swap, auto scale | mirror, scale, colour and swap ran, zero pose 3.4e-08; Auto Scale needs the Preparation > Rig skin field | mirror, scale, colour and swap ran, zero pose 3e-08; Auto Scale needs the Preparation > Rig skin field |
| Display and Publish buttons | ran | ran |
| Optimize > Delete Unused joints | 0 joints removed, no game bone lost | 0 joints removed, no game bone lost |
| Optimize > Remove Unused Attributes | no control attribute removed | no control attribute removed |
| Optimize > Remove Unused Influences, Prune Small Weights; Rebuild dagPose | ran; zero pose 3.4e-08; these edit the meshes' skinClusters on the game skeleton | ran; zero pose 3e-08; these edit the meshes' skinClusters on the game skeleton |
| Publish | published; FitSkeleton kept True; FK/IK switch after publish ok | published; FitSkeleton kept True; FK/IK switch after publish ok |
| BodyRig export | ran (writes a JSON for other engines) | ran (writes a JSON for other engines) |
| Motion System > Create, Delete HumanIK | HumanIK definition created from the AS joints, then deleted | HumanIK definition created from the AS joints, then deleted |
| Build AdvancedSkeleton (Rebuild) in the rig scene | AS Rebuild is stopped with a message and the rig is left intact: FO4 rig: AdvancedSkeleton Rebuild cannot run in this scene, which is built by script and holds no fit joints. The rig is unchanged. To edit the fit and rebuild: open FO4_Rig_Fit.ma next to this f | AS Rebuild is stopped with a message and the rig is left intact: FO4 rig: AdvancedSkeleton Rebuild cannot run in this scene, which is built by script and holds no fit joints. The rig is unchanged. To edit the fit and rebuild: open FO4_PA_Rig_Fit.ma next to thi |
| Toggle Fit/Adv and Fit Mode in the rig scene | the rig scene holds no fit joints (they clash with game joint names); Toggle hides and shows the rig, Fit Mode has nothing to edit | the rig scene holds no fit joints (they clash with game joint names); Toggle hides and shows the rig, Fit Mode has nothing to edit |
| Delete Adv | removes the AS rig (as on any AS rig); 95 game bones left, no longer driven | removes the AS rig (as on any AS rig); 110 game bones left, no longer driven |
| Fit scene: FitSkeleton, driving curves, base scene reference | 37 fit joints in the root namespace, 34 driving curves, base scene referenced in namespace base, no short name clash | 37 fit joints in the root namespace, 34 driving curves, base scene referenced in namespace base, no short name clash |
| Fit scene: Fit Mode, Build AdvancedSkeleton, Toggle, Delete Adv | Fit Mode, Build AdvancedSkeleton (228 controls), Toggle Fit/Adv and Delete Adv ran; the fit came back unchanged | Fit Mode, Build AdvancedSkeleton (228 controls), Toggle Fit/Adv and Delete Adv ran; the fit came back unchanged |

## What the FO4 layer broke, and the fixes

Each fix is in the build scripts, applies to both rigs, and has a check that failed on rig 1.1.0 (1.0.0-pa) and passes now. Failing runs: `work\as_compat\before_fix_verifier.txt`, `work\as_compat\before_pa\pa_verify_before.txt`, harness `work\as_compat\baseline\results.jsonl`.

| Feature | Before | Cause | Fix | Check |
|---|---|---|---|---|
| Build AdvancedSkeleton in the rig scene | AS lifted `FitSkeleton` out of `Group`, stopped on "FitSkeleton has no joints parented to it" and left the scene changed | the build deletes the fit joints (`tools\fo4rig_stage1_gui.py` and `pa\tools\pa_stage1_gui.py`): `Root`, `Chest`, `Neck` share names with game joints | `tools\fo4rig_fitscene.install_guard`: `FitSkeleton.preRebuildScript`, AS's own hook, restores what AS changed and stops with a message naming the fit scene. The fit workflow moves to the fit scene (next section). | `verify_fo4_rig.py` "AS Rebuild guard"; `fo4rig_as_tools_check.py` "AS Build AdvancedSkeleton in the rig scene stops ... leaves the rig intact" |
| Anim > Bake > Controls to ExtraControls | stopped half way: "No object matches name: Weapon1_R.tx" | AS takes every ControlSet member with "Extra" in its name for an extra controller and drops "Extra" to find its control; `WeaponExtra1_R` to `WeaponExtra3_R` are named after their game bones | `tools\fo4rig_ascompat.add_extra_name_guards`: hidden, locked, unconnected `Weapon1_R` to `Weapon3_R` (power armor the same) answer the lookup | "AS Bake Controls to ExtraControls runs to the end" (AS's procedure run by the verifier) |
| Optimize > Remove Unused Attributes | deleted `IKArm_L/R.Fatness1`, `Fatness2`, `volume` (keyable, in the interface manifest) and the `fo4Bone` records | the AS arm twist network that read the IKArm attributes is replaced by the FO4 twist system; the records have no connection | `fo4rig_ascompat.connect_orphan_attributes`: a reader node for values (AS still sets them), records locked (AS skips locked attributes) | "AS Remove Unused Attributes deletes no control attribute" |
| Shared twist tools on power armor (`fo4_rig_tools.bone_twist`, `fix_twist_wrap`) | raised on the forearm rings | `pa_stage2.py` wrote no `fo4RigInfo.twist` | `pa_stage2.build_twist_side` writes the table with axis pairs | `verify_fo4_pa_rig.py` "fo4RigInfo.twist ..." (worst 9.4e-7 degrees) |

Broken by the FO4 layer and not fixed in the rig, because the fix would change the interface or fork AdvancedSkeleton; each has a workaround:

| Feature | What happens | Cause | Workaround |
|---|---|---|---|
| Mirror (all modes) | arms, legs, fingers and ring `rotateX` mirror correctly; ring `twistOffset` is copied with the same sign, so the mirrored side's twist is wrong by twice the offset | both arms' rings twist about the axis toward the hand, so a mirror needs the opposite sign; AS copies custom attributes unchanged | `frt.mirror_pose("R2L" / "L2R" / "swap")` |
| Mirror Swap on FO4 centre controls | `RootMotion_M`, `AnimObjectA_M`, `CamTarget_M` land 10 to 20 units off the mirror image (AS negates tz, rx, ry, its rule for AS control axes) | these controls follow their game bones' axes | `frt.mirror_pose("swap")` reflects them in their own rest frames (within 1e-5 units). Unpaired `_R` or `_L` controls (`Weapon_R`, `WeaponLeft_L`, `PipboyBone_L`, anim objects) are left alone by AS, as on any AS rig. |
| Dynamics > Add JointChain-Dynamics (and HairSystem) | "Unable to find FitJoint" | AS sorts the selection by fit joint depth; the rig scene has no fit joints | `frt.as_dyn_add([FK controls])` (temporary depth markers for the call). On a namespaced reference AS fails on the stock rig too. |
| FK/IK switch, align and IK/FK bake, left leg | the left foot moves 0.150 units (power armor 0.011) | FK follows the AS leg, IK solves the game leg to the AS ankle; the vanilla left leg is not the mirror of the right | `frt.switch_limb_exact("leg_L", "ik" / "fk")`, also in the FO4 Selector. AS's align cannot be made exact without editing AS: it has no hook, redefining its global procedures would fork AS (and the Selector re-sources them), and solving the leg in FK would end the exact FK follow the importer relies on. |
| File > Export Fbx | on the rig file it would export the FO4 `RootMotion_M` control as the top joint; on a reference it stops ("Referenced objects parented to referenced objects may not be reparented") | AS picks `RootMotion_M` as the top joint when that name exists | not for these rigs: AS's FBX holds AS deformation joints. Export with the FO4 Hax exporter. |
| Unreal Joints > Create | "A child attribute of 'Main.scale' is locked" | `Main` scale is locked (audit A3) | not applicable: the tool rebuilds the rig for the Unreal mannequin |

## Control axes and AS Mirror (rig 2.0.0, 2.0.0-pa)

The game axes come from AS's own Control Orient (Detach and Attach, `CustomOrient*` nodes, `customAxis`). The table below is measured in GUI Maya; the files are `work\rig_rev7\axes_gui2` and the verifiers.

| AS feature | Result |
|---|---|
| Go to Build Pose | rest pose, 4.5e-7 |
| CustomOrient Disable/Enable | round trip, zero pose unchanged |
| FK/IK switch with align, arms and legs | as on 1.4.0 (the GUI check uses an elbow and knee bend about AS's hinge) |
| Select all | 272 of 272 |
| Picker and Control Panel | unchanged: they select controls by name |
| Mirror (Pose > Mirror) | see below |

AS Mirror copies the channels of `FK*_L/_R` controls, flipping only their translations. It does not read `customAxis`, and I found no per-control hook.

With `control_axes_left` set to `game`, the right-to-left error per control class is:

| Class | Error |
|---|---|
| FK arm | 23.3 units |
| Fingers | 2.18 units |
| FK leg | 39.6 units |
| IK arm | 0.008 units |
| IK leg | 0.54 units, the vanilla asymmetry |
| Pole | 0.012 units |

Flip mode on spine, neck and head stays right (below 0.001). So under `game`, AS Mirror is valid for IK arms and legs, poles, roll controls and Flip of middle controls. It is not valid for FK limbs and fingers; use the panel's MIRROR buttons or `fo4_rig_tools.mirror_pose`.

With `as_mirror`, AS Mirror is right for every class.

## Joint-based IK controls (rig 2.1.0, 2.1.0-pa)

`IKArm_L/R`, `IKLeg_L/R`, `IKExtraArm_L/R` and `IKExtraLeg_L/R` are joints: rotate about the game hand or foot axes (`jointOrient`), translate in world X, Y, Z at rest. Mechanism: `docs\rig\FO4_Rig_Guide.md`, "IK hand and foot controls"; build step `tools\fo4rig_ikjoint.py`. AdvancedSkeleton needs no wrapper for them. Work files are in `work\rig_ikjoint\`.

### Why the 2.0.0 probe failed, and what fixed it (Verified)

The probe (`tools\research\ik_joint_probe.py`) rebuilt the controls as joints and saw AS's FK to IK misplace the hand by 1.47 units. The inferred cause, that `xform -ws -ro` ignores `jointOrient`, is wrong: Maya sets and reads a joint's world rotation correctly with `jointOrient`, with and without `offsetParentMatrix` (`work\rig_ikjoint\xform_jo_test.txt`). After AS's switch the IK control matched its `AlignIKTo` target exactly, and the IK wrist was 147 degrees off (`work\rig_ikjoint\diag\diag.json`). The cause is in `asAlignFKIK`, AdvancedSkeleton.mel lines 10784 to 10791. Before aligning, AS zeroes the translate and rotate channels of every ControlSet member under the IK control. The probe re-parented `IKSubArm_R` with its world position kept, so Maya wrote the frame change into IKSub's rotate channels. AS zeroed them, and everything under IKSub (IK handle, foot roll) turned by the joint orient.

The fix needs no change to AS's code path (approach a). The frame change goes into the children's `offsetParentMatrix`, never their channels, the way AS's own `CustomOrientReverse` node keeps the sub control in AS's frame. `AlignIKTo` is re-aimed onto the control with `delete orientConstraint`, as `asControlOrientAttach` does. The extra control is a joint as well. AS's T-pose copies `IKLeg` object-space channels onto `IKExtraLeg` (line 12848), and Bake to ExtraControls moves IK curves channel for channel, so the two must share a frame. The IK control's own `offsetParentMatrix` keeps it the direct child of `IKExtra*`, which `asAutoSwitchPivot` and Control Orient Detach expect.

### Measured on the staged rigs (GUI Maya; 2.0.0 is the live rig run through the same script)

| Feature | Human 2.1.0 | Power armor 2.1.0-pa | Against 2.0.0 |
|---|---|---|---|
| AS tools check (Go to Build Pose, switch with align on 4 limbs, Mirror, select all, Picker, Selector pages, Control Panel; rig file, final scene, namespace B, two rigs) | 74 of 74 | 72 of 72 | same totals; every number equal or lower |
| FK to IK with align, 4 poses per limb (rest, planar bend, walk, weapon hold or crouch), both arms and legs, plus IK to FK and back from 2 IK poses | 48 cases | | equal to 2.0.0 to 5 decimals in every case (`diag_s`, `diag_b`) |
| The same 24 cases on a namespaced rig B and on the rig without namespace, both in one scene | 48 cases | | difference 0.0; the other rig moved 0.0 |
| Foot roll, roll angles, swivel, stretchy, anti-pop, Lenght1/2, follow attributes, fatness, volume, IKSub, IKLocal, poles and pole follow, RollHeel/Toes/ToesEnd, IKToes, foot lock (8 random poses, IK control at 2.0.0's world matrix) | game bones within 2.3e-13 | 1.3e-3 in one pose (right calf near full reach), others 1.2e-5 or less | rotate channel values identical (Euler compared as matrices, 0.0); translate = 2.0.0 value times O within 5.5e-14 (`equiv_*.json`) |
| Go to T-Pose | game bones within 1.2e-13 of 2.0.0 | | |
| Bake Controls to ExtraControls with IK keys | game bones move 6.3e-10 | | 2.0.0: 8.9e-15 |
| Select all (Selector All) | 272 of 272 | | same |
| Parent > Add parent constraint on IKArm_L | no pop (2.8e-14), the hand follows the new parent | | same |
| Anim > SwitchPivot on IKLeg_R | game bones move 3.2e-10, IKExtraLeg on the target | | same |
| Anim > PivotControl on IKLeg_R | created and connected to rotatePivot and scalePivot; a joint rotates about its rotatePivot exactly like a transform (drift 0.0, `pivot_test.txt`) | | same connections |
| CustomOrient Disable and Enable | round trip, zero pose 4.5e-7, jointOrient untouched | | same |
| Mirror right to left, left to right and Flip with the FO4 wrapper (`tools\research\as_mirror_wrapper_test.py`) | IK arm 0.0104, 0.0072, 0.0104; IK leg 0.503; pole 0.008 | IK arm 0.0018; IK leg 0.0119 | 2.0.0: IK arm 0.0113, IK leg 0.54 |
| Skyrim stock AS rig (`Skyrim_Basemesh.0037.ma`, referenced read only) with and without the wrapper | channels identical, difference 0 over 277 controls (R2L and Flip) | same | |
| MoCap Matcher through the toolkit helpers, two UE5 clips | 2 of 2 pass, effector max 0.015 and 0.014 | 2 of 2 pass | equal to 2.0.0 to 3 decimals |
| Show > Joints off, X-ray joints (IKArm_R, IKLeg_L, viewport pixels; limbs in IK, since AS hides IK controls in FK) | curves stay visible (4,421 and 4,315 pixels, joints on and off), 0 pixels change, X-ray 0; a click on the curve selects the control 12 of 12 times with joints off, on all four IK controls | | the same pixel counts and clicks as 2.0.0. That only proves 2.1.0 drew what 2.0.0 drew; both drew 53 curves turned with their frames, fixed in 2.1.1 |

### Node type tests in AS 6.945 (read from AdvancedSkeleton.mel)

211 procedures hold a `nodeType`, `objectType` or `-type joint|transform` test, most of them fit, face and build tools that never run on these rigs. The ones an animator reaches:
- `asAlignFKIK`, `asSwitchFKIK` (`listRelatives -ad -type transform` under the IK control): zero the control's descendants. Joints count as transforms there. This is the failure mode above, avoided by keeping the children's channels at zero.
- `asSelChange` (`ls -type transform`): Picker and Selector highlighting. Joints are included, so the controls highlight.
- Joint collections (`listRelatives -type joint` under `DeformationSystem`, `FitSkeleton`, `Dynamics`, `Root_M`, a MoCap top node, `ls -type joint "FKX*"`): `asCreateMoCap`, `asMappingUIFunction` (MoCap Matcher), `asGetDeformJointsByDistance`, `asDeleteUnusedJoints`, `asDetachMotionSystem`, `asCopyAnimationToClipBoard`, `asSegmentScaleCompensate`, `asExportControlRig`, `asBodyRigJson*`, `asCreateJointGroups`. The controls sit under `MotionSystem`, so none of these see them. "Select deform joints" and every DeformSet test read `DeformSet`, which does not hold them.
- `asFBXRig` (`ls -l -type joint` over the whole scene): stops at once on a scene with `|Group`, `AllSet`, `ControlSet` or `DeformSet`, so it never runs on these rigs.
- `asParentConstraint` zeroes `jointOrient` on a joint child, but only face and build procedures call it. Parent > Add parent constraint (`asParentAdd`) uses Maya's `parentConstraint`, which handles `jointOrient` (row above).
- `asCustomOrientEnable` zeroes nodes named `CustomOrient*` only; `jointOrient` stays.

## IK hand and foot spaces (rig 2.2.0, 2.2.0-pa)

The IK hand and foot controls have a `space` enum (hands COG, World, other hand; feet World, COG) in place of AS's follow attributes. AS's follow `blendMatrix` and attributes stay in the scene, out of the channel box, and drive nothing (details: `docs\rig\FO4_Rig_Guide.md`, "IK hand and foot spaces"; build report "Rig 2.2.0").

| AS feature | Result (GUI Maya, staged 2.2.0) |
|---|---|
| FK to IK and IK to FK with align, every space, all four limbs | the same numbers as 2.1.0 in every space; AS's FK to IK resets `space` to its default (`asSetCustomAttrToDefault`), as it reset the follow attributes |
| Go to Build Pose | rest pose in every space (all spaces hold the rest) |
| Mirror and Flip (with the FO4 wrapper) | the space index comes across, so the mirrored side gets the mirrored hand space; a right to left mirror that would leave both hands following each other gives the destination its default space on the mirrored pose; hands land within 0.0085 of the mirrored poses |
| Stock AS rig (Skyrim) with and without the wrapper | identical, difference 0 over 277 controls |
| MoCap Matcher | 4 of 4 clips; it constrains the IK controls in world space and only zeroes `IKSpine3_M.followRoot` |
| Picker, Selector, Control Panel | AS tools check 75 of 75 and 73 of 73; the panel has an "IK Spaces" tab with matched switch buttons |
| Poles | unchanged: AS's own follow attributes |

## Fit and Rebuild (the fit scene)

AS's Fit and Rebuild tools need the fit joints in the root namespace under `FitSkeleton`. The rig scene cannot have them: `Root`, `Chest` and `Neck` would share short names with game joints, and the exporter (`hax_fo4\maya_fo4\scene.py` looks joints up by name with `cmds.ls(name, type="joint")`), the toolkit, the presets and `fo4_rig_tools` find game joints by name. A namespace does not help (AS reads `FitSkeleton` and the fit joints in the root namespace), renaming fit joints renames AS's controls, renaming game joints changes every lane's interface, and AS Rebuild could not keep the FO4 layer anyway.

So the fit has its own scene, `FO4_Rig_Fit.ma` (`FO4_PA_Rig_Fit.ma`): `FitSkeleton` with 37 fit joints and 34 finger driving system curves in the root namespace, the base scene referenced in namespace `base` to fit against. Every build writes it and, when the rig folder has one, builds from it. In it, AS's Fit Mode, Build AdvancedSkeleton (a preview, 228 controls), Toggle Fit/Adv and Delete Adv work as on any AS rig (matrix, last rows).

Workflow: `frt.open_fit_scene()`, edit the fit in the AS window, Delete Adv any preview, save, `frt.rebuild_rig_from_fit()` (staged build with every check; `promote=True` replaces the live rig only when every check passed). In the rig scene AS's Build button stops with that instruction and leaves the rig as it was.

Round trip proven on the human rig: a build from the fit scene gives an identical manifest and the same 223 passing checks as the build that wrote it (fit joints within 1e-13, zero pose identical to every digit); after moving the heel fit joint 2 units back in the fit scene and rebuilding, `RollHeel_R`'s pivot moved by exactly 2 units, the heel roll changed accordingly, all 223 checks passed and the 95 export joint names were unchanged (`work\as_compat\fit_round_trip.json`). Power armor: builds from the generated fit and from its fit scene give identical manifests and 49 of 49.

## Selector and Picker

Both open with the rigs in every scene form, select, key and highlight through AS's own code, follow the namespace menu, and run their Pose, Anim, Dynamics and Parent menus (rows above). The stock biped page and tab show the AS body controls only. Since human rig 1.3.0 and power armor rig 1.2.0-pa, AS's own Picker and a Selector page in AS's own format also show every FO4 control, without any change to AdvancedSkeleton.

### How AS gets its content (read from AS 6.945)

* Picker (`AdvancedSkeletonFiles\picker\picker.mel`, `asPickerUI`): the tabs are the scenes in `picker\pickerFiles\scenes\` (biped, face), loaded on demand as a reference in namespace `picker_<tab>`, unless the open scene holds an embedded picker. AS treats any namespace that matches `*picker_*`, has a node `<namespace>:cam` and is not itself a reference namespace as an embedded tab, labels it with the name after `picker_`, and then offers no folder tabs. This is the data layout of AS's own Embed Picker menu item, which imports the picker scenes into the character file (it also adds a script node with its picker code and a `Main.picker` switch).
* A picker item is a transform in the tab's namespace named like a control. When the item is selected, AS's SelectionChanged job (`asSelChange`) swaps it for `<character namespace><item name>`, the namespace being the one chosen in the picker's namespace menu (`asPickerOptionMenu`, which lists every namespace whose `Main` has AS's `version` attribute). Click toggles, shift-click adds. Nothing else decides which controls exist: no ControlSet lookup, no tags.
* Selector pages are MEL files. AS's SelectorDesigner saves a page as `<name>.mel` plus a `<name>\` folder with its images and an `install.mel` that adds a shelf button; the page can live in any folder. AS's own Selector code (`asSelect`, `asKey`, `asSelChange`, `asPopulateNameSpaceMenu`) works on any window named `asSelector<name>` with that layout. AS's own pages each carry a copy of AS's tool procedures.

### What the build adds (`tools\fo4rig_aspicker.py`, config `CONFIG["as_picker"]`)

* Embedded picker tabs in each rig scene: `picker_biped`, imported from AS's own `biped.ma` picker scene (so the stock body tab stays: an embedded picker hides the folder tabs), and the rig's own tab, `picker_fo4` (human, 46 items) or `picker_fo4pa` (power armor, 61 items, the 17 armor controls in their own region). One flat item per FO4 control, named after it, grouped by region: right hand (weapon, right hand anim objects) and weapon parts on the screen's left like AS's right side, left hand (weapon left, Pip-Boy bone, left anim objects) on the right, twist rings per arm, view and camera at the top, body helpers, feet, root and centre anim objects at the bottom. Labels are pixel-font meshes drawn as reference objects, so a click passes through them to the item. The tabs sit 200 units (power armor 260) below the floor, out of the way of the character; AS's own Isolate Picker menu hides them in the other viewports. No script node and no `Main.picker` (a script node raises Maya's security prompt on every open): open the Picker from AS's shelf as usual.
* A Selector page in AS's page format next to the rig: `as_selector\fo4rig.mel` (human) and `as_selector\fo4pa.mel` (power armor), each with `as_selector\<page>\install.mel` (drag it onto a viewport to get a "Selector:<page>" shelf button that sources the page from the rig folder, wherever it is). Buttons call AS's `asSelect`, `asKey` and `asLinearKey` with the control name; the Pose and Anim menus call AS's Copy, Paste, Reset, Mirror, Clean and Bake. The page carries no copy of AS's procedures and uses those the user's AS has loaded.
* Generated by every build from the rig's ControlSet and the config regions, so it survives a rebuild. `fo4RigInfo.asPicker` records the tabs, the FO4 controls and the page file.

### Checked (AS tools check, GUI Maya, unattended)

On the human rig in four forms (rig file opened, final scene, rig referenced in namespace `B`, final scene plus a second rig in `B`) and on the power armor rig (rig file, and referenced in namespace `PA` into the human final scene): AS's Picker opened by sourcing `picker.mel` (what the shelf button does) lists this rig's embedded tabs; every FO4 item, selected as a click selects it, becomes its control through AS's `asSelChange`; click then shift-click selects both; AS's embedded biped tab still selects body controls; with two rigs, the namespace menu turns the same tab onto the other rig. The Selector page opens by sourcing it; each button's own command selects its control; AS's multi-object select and the Key menu item work. 70 checks, 0 failed. Stills: `progress\rig_rev7\rig_file_picker_tab.png`, `namespace_B_picker_tab.png`, `pa_rig_file_picker_tab.png`, the biped tab beside them, and `*_selector_page.png`.

### What AS's design prevents, and the limits

* Two rigs of the same kind in one scene: both carry a tab labelled `fo4`. AS names a tab's view panel after its label, so the second tab's view replaces the first one's. Selection still works from either tab, and the namespace menu picks the rig, so one set of tabs serves both rigs. A human and a power armor rig have different labels and keep separate views.
* An embedded picker makes AS offer no folder tabs in that scene, so AS's face tab would not show; these rigs have no AS face.
* The Picker's view needs a picker window of reasonable size for the labels to read; the item names are the control names in any case.
* Shift-click multi-select on the Selector page goes through AS's `getModifiers`, which a script cannot press; the same procedure with an array of names was tested.
* AS offers no hook to add a menu item to its Picker window, so `fo4_selector.show()` cannot be reached from there. It stays as the Python complement (space switching with match and the exact FK/IK switch in its menus); since rig 1.3.0 it also lists `WeaponExtra1_R` to `WeaponExtra3_R`, which its old filter dropped.
* Another AS version: the picker tabs rely on AS's embedded picker detection, the page on `asSelect`, `asKey`, `asSelChange` and `asPopulateNameSpaceMenu`. The page checks that these exist and stops with a warning naming the cause when they do not (AS's procedures load with AS's own Selector or Picker), and prints a note when the loaded AS tools version differs from 6.9406, the version it was built against. If a future AS changes its embedded picker rule, the tabs stop showing and `fo4_selector.show()` still works.

### Other notes

* AS's MoCap Matcher (reported by the mocap lane): it sets `IKSpine3_M.followRoot` and `ikHybridVis` to 0 and leaves them. Those are scene edits of the referenced rig; reset them by hand or with Go to Build Pose after matching.
* The files `FO4_AdvancedSkeleton_Rig.mb` and `FO4_PA_AdvancedSkeleton_Rig.mb` in the rig folder (22:46 and 22:48 on 2026-11-14) and the `incrementalSave\` folder are byproducts of the Publish row of the compatibility harness: AS's Publish saves a published copy as `.mb` next to the open file (`work\as_compat\final\scripteditor.txt`, "Published: ..."). Nothing references them; they can be deleted.

## Control Panel (rig 1.4.0, power armor 1.3.0-pa)

### What it is

The user's "AS5 Control Panel" is AdvancedSkeleton's own Control Panel: `<AdvancedSkeleton folder>\AdvancedSkeletonFiles\panel\panel.py` (header "AdvancedSkeleton : Control Panel", last modified 07/06/2026, part of AdvancedSkeleton 6.945 by Animation Studios), opened by the "panel" button on the user's AS5 shelf (`shelf_AS5.mel`), which sources `panel\panel.mel`. `panel.mel` carries AS's ASTools procedures, byte for byte the same 6.9406 copy as the Selector and the Picker, and starts `panel.show()`. It is part of AS, not a separate tool, so a package needs nothing beyond the user's AS.

How it finds a rig and its controls (read from `panel.py`):

* Namespace menu: every namespace whose `Main` (or `FaceGroup`) has AS's `version` attribute, filtered by AS's reference filter; the chosen one goes into the MEL global `$gAsPanelNamespace`, which AS's tools read for the UI name `asPanel`.
* Buttons, checkboxes, sliders and number fields come from a layout: AS's `panelFiles\scenes\biped.ma` (loaded on open; 85 selection buttons, all of them targets that exist on both rigs) or a `Panel3D` group in the scene (Load Layout, "[ Scene ] <path>"). A layout item is a transform under `Panel3D` (tabs are `Tab_<name>` groups) with `panelSelect` (control names, or `<node>.<attr>` for a widget), `panelLabel`, `panelCommand` (MEL the button runs instead of selecting), `widgetType` (checkbox, slider, floatField) with `minValue`, `maxValue`, `currentValue`; position and size are its translate and scale, colour its shader. Names get the menu's namespace in front. Nothing hard-codes FO4 or biped controls beyond the stock layout.
* Menus run AS's tools with `asPanel`: Pose (Copy, Paste, Reset, Tpose, Mirror), Anim (Copy, Paste, Clean, Bake, SwitchFKIK, SwitchPivot, PivotControl, QuickIK, HumanIK, MoCapMatcher, MoCapLibrary, Connect ARKit, Connect MocapX, MetaHumanAnimator, VideoMoCap, Auto lipsync), Dynamics, Parent, File (reference, FBX export), Display. Its control set lookup for `asPanel` is the namespace's `ControlSet`.

### What the build adds (`tools\fo4rig_panel.py`, config `CONFIG["panel"]`)

A hidden `Panel3D` group in each rig scene, in the panel's own data format, generated by every build (so Rebuild regenerates it): `Tab_Body` (AS's biped layout imported as data), `Tab_FO4` (a selection button per FO4 control with the AS picker tab's short label, such as WEAPON, AO R1, MAG C1, FORE 2 R, under the picker's region headers), `Tab_Armor` (power armor only: the 17 armor controls), `Tab_Spaces` (per switched control: its short label, and one button per space, WEAPON, R HAND, L HAND, WORLD, COG, that runs the matched switch), `Tab_View` (checkboxes for the two-state switches: female body, Vault 111 suit, hair, Pip-Boy, AnimObject curves, auto twist, root motion curve; number fields for FOV and foot lock; enum buttons for mesh mode, hair colour and weapon rest; buttons for root motion, master and Main), `Tab_FKIK` (per limb, FK and IK with exact match, and a Dynamics button for selected FK controls). Every tab is scaled into the same box, so the panel frames whichever tab shows at full size; labels are sized to fit at the panel's default window (728 x 592) by a width estimate measured on the panel's own text (bold Segoe UI 11 px: 12 pixels per capital or digit, 10 per lower case letter), and a button whose label needs more room spans two cells; the verifiers check that no label of the generated tabs clips by that estimate and that the FO4 labels are all different. AS's Body tab is imported as it is. Command buttons run one bootstrap string stored on `Panel3D.fo4Bootstrap`, which finds the rig's `tools` folder (`FO4RIG_ROOT`, else the folder of the file holding the node) and calls `tools\fo4_panel.py` with the panel's namespace. To use it: open the panel from the shelf, then Load Layout, "[ Scene ] |Panel3D" (or `<ns>:Panel3D` for a referenced rig with a namespace). Human: 229 items; power armor: 219. No script node: AS's "Embed Panel in Scene" would write one with a copy of its code and add `Main.panel`, which raises Maya's security prompt on every open.

### Per function, before (rig 1.3.0, 1.2.0-pa) and after (1.4.0, 1.3.0-pa)

Run on the rig file, the final scene, the rig in namespace `B`, two rigs in one scene, and the power armor rig (file and in namespace `PA`), by the AS tools check (`tools\fo4rig_as_tools_check.py`, `panel_check`), clicking each item through the panel's own code. Modal dialogs are cancelled by a watchdog and recorded.

| Function | Before | After |
|---|---|---|
| Namespace menu lists the rigs (no picker namespaces) | pass | pass |
| AS biped layout, 85 selection buttons | pass | pass |
| The rig's own layout (human: 158 selection buttons, 130 commands, 10 checkboxes, 3 number fields; power armor 173, 109, 6, 3) | not present | pass in every scene form |
| The layout's Dynamics button (FK/IK tab), on the shoulder, elbow and wrist FK controls | not present | pass on the rig file, the final scene and power armor; on a reference with a namespace AS's dynamics stops as on a stock AS rig |
| File > Create Reference | opens AS's file browser (cancelled) | the same |
| File > Reference Editor, Edit > Filter, Display > Controls, GimbalLock, FaceCtrls detach | pass | pass |
| File > Export Fbx | stops: "You Must Load the fbxmaya plugin" (the session had it off) | with fbxmaya loaded: opens AS's browser (cancelled) |
| Display > Set HotKey, Anim > Clean, Dynamics > Bake | ask with a confirmDialog (cancelled) | the same |
| Pose > Copy, Paste, Reset, Tpose, Mirror, Mirror Options | pass | pass |
| Anim > Copy, Paste, Bake, SwitchFKIK, PivotControl, HumanIK, MoCapMatcher, MoCapLibrary, Connect ARKit, MetaHumanAnimator, VideoMoCap, Auto lipsync, Audio2Face | pass | pass |
| Anim > SwitchPivot, QuickIK | stopped: the test gave them one control ("Select 1 target object + 1 control", "Select Start control + End control") | pass with the selection they ask for |
| Anim > Connect MocapX | stops: "Required object MocapX does not exist" | the same: needs the third-party MocapX plugin, not installed here |
| Dynamics > Add Standard, Add HairSystem | stop: "Unable to find FitJoint" | the same, see below; the layout's Dynamics button works |
| Parent > Add parent constraint | pass | pass |
| Panel Editor (Auto-Build, Push, Pull, Create, Mirror, Delete, Export, Arrange, Tabs, Options, Embed) | not run: they edit the layout or open dialogs | not run |

### Exact FK/IK against the panel's SwitchFKIK

The panel's Anim > SwitchFKIK is AS's `asAutoSwitchFKIK`, the same align as the Selector's switch: on the vanilla left leg it leaves the known pop (0.164 units going to FK, 0.240 going to IK at LLeg_Toe1, visual QA `fkik_switch`). The layout's FK and IK buttons call `fo4_rig_tools.switch_limb_exact`, which keeps the hand or foot in place (verifier: arm_R FK button, hand moved under 0.001). The panel offers no hook to change the method of its own switch, so both are there.

### What its design prevents

* Sliders: AS 6.945's slider widget draws with `QFontMetrics.width`, which Qt 6 (PySide6 in Maya 2025) removed, so any slider fails to draw. The layout uses number fields instead.
* AS's Dynamics menu needs fit joints in the rig scene to sort the chain (`useOffsetParentMatrix` rigs). The rig scene cannot hold them (`Root`, `Chest`, `Neck` would share names with game joints). The layout's Dynamics button runs `fo4_rig_tools.as_dyn_add`, which puts stand-ins in place for the call.
* Enum attributes have no widget in the panel; they are buttons, one per value.
* Load Layout replaces the open layout, so the FO4 layout includes AS's biped layout as its Body tab. Duplicate opens a second window when both are wanted side by side.

Stills of the panel on both rigs, at its default window size: `progress\rig_rev7\r7d_human_panel_<tab>.png`, `r7d_pa_panel_<tab>.png` (tabs body, fo4, armor on power armor, spaces, view, fkik).

## AS space and follow attributes against the FO4 `space` attributes

AS's own follow attributes (`IKArm.follow`, `PoleArm.follow`, `FKHead_M.Global`, `FKShoulder.Global`, IK spine follows) are untouched by the FO4 layer and behave as on any AS rig (Go to Build Pose resets them, Mirror copies them, the walk designer zeroes `Global`). The FO4 `space` attribute on `Weapon_R`, `WeaponLeft_L` and the 17 weapon parts is a proxy enum: AS keys it with Key All, resets it with Go to Build Pose (to its default space, from `buildPose.udExtraAttr`), copies it with Copy and Paste, and Mirror leaves it alone because none of those controls has a mirror partner. Changing it with a match needs `frt.switch_space` or the FO4 Selector, because AS has no match for a custom enum.

## Not applicable, and why

| Feature | Reason |
|---|---|
| AS root motion (Body > Game Engine > RootMotion) | the FO4 rig has its own `RootMotion_M`, which drives the game `Root` bone (the exported root motion). AS names its own root motion joint `RootMotion_M` and refuses; with AS's old-name option it builds a `root` joint under the AS deformation system that no game bone follows. Still: `progress\as_compat\fo4_root_motion_control_40_units.png`. |
| Rename to Unreal | AS refuses every rig built with offset parent matrix (stock rig too) |
| Partial Joints, Custom Orient joints | they add AS joints; the export reads the game skeleton, so they would drive nothing that exports |
| Face (Pre, Fit, Build, Layers, Tweaks, DeltaMush, HeadSquash, WrinkleMap, BlendShapes, Custom Controllers), FaceCtrls detach, Reduce EyeLid and Lip joints, FaceRig export, Connect ARKit, MocapX, MetaHumanAnimator, Auto lipsync, Audio2Face, FaceFittingUpdate | the rigs have no AS face setup; FO4 faces use FaceGen, not the animation skeleton |
| Deform option 1 to 4, Shapers, DeltaMush, Geometry (Skeleton, Muscular, PolyBoxes, Boolean, Warp, BoxSkin, Mannequin, Skin Cut-Up), Copy weights, Groin tools, Sliders, Skin cage | AS skinning of the model onto AS joints; the FO4 meshes are skinned to the game skeleton with game weights, and AS skinning would not reach the export |
| Preparation (Model Clean, Model Check, New Scene, Reference, One joint prop, FBX rig) | model preparation before an AS build; the FO4 build is scripted from the base scene |
| Control Mesh, Control Orient (Set Axis, Detach and Attach controllers) | rig authoring; changing control orientation changes what existing keys mean, so it belongs in the fit scene and a rebuild, not in the rig scene |
| HumanIK motion system Create, Delete (tested, works), Bake HumanIK | works; HIK retargeting onto the AS joints does not reach game bones beyond what the AS controls drive, so treat it as an AS tool for the controls |
| Export: Roblox Dynamic Head, ControlRig export, Playground, Flow Studio, Mannequin, zip export | exports for other engines and services |

## Not tested here, and why

| Feature | Reason |
|---|---|
| MoCap Matcher | tested by the mocap lane (`work\mocap\`), inventory only here |
| MoCap Library (CMU download), VideoMoCap, Google GNM, NVIDIA MotionBricks, ML tools, Check for updates, Demo files | need network downloads or external programs and video input |
| TimeEcho and Deformable apply, Dynamics Set Initial State, Interactive Playback and Dynamics Bake | windows open and the add commands run (rows above); applying needs a shot with motion and was not judged |
| Driving Systems, Corrective Shapes, Pose Functions (Add, Store) | rig authoring tools that need an artist's target; they edit the rig, so on these rigs they belong in a fit scene rebuild |
| PoserDesigner pose library files, SelectorDesigner pages | windows open; making pages writes into the AS install folder, which this pass does not edit |
| Picker: Embed Picker, Isolate, Brightness, Colors from Geometry | Embed Picker adds a script node to the rig file (a Maya security prompt on every open) and is left to the user; since rig 1.3.0 the rig carries embedded tabs without the script node (see "Selector and Picker") |
| Ctrl+Shift click on a Selector menu (shelf button maker, `asHotKeyCheck`) and the ` visibility hotkey setup | need real modifier keys; the commands they wrap are tested |

## AdvancedSkeleton issues seen on the stock rig too (upstream)

* Dynamics on a namespaced reference: "The source attribute 'B:Spine1_M_parentConstraint1.constraintTranslate' cannot be found" (JointChain and HairSystem).
* Controller dynamics and GimbalLock with two rigs in a scene, one without a namespace: AS uses bare names ("More than one object matches name: FKHead_M", "Object 'FKHead_MShape' not found").
* FBX export from a namespaced reference fails ("FBX export failed").
* `asDisplayRigRLA` (Display > Rig local axes) on a reference: "No object matches name: DeformationSystem".
* Squash Controller Create: "No object(s) to duplicate" without a selection; the message does not say what to select.
* Rename to Unreal refuses offset parent matrix rigs.
* Unreal Joints > Create on the stock rig leaves duplicate short names.
* Loading a picker tab prints "Cannot find procedure cleanupModelPanelBar" (Maya 2025).
* QuickIK bake warns "Could not find controller FKShoulderPart1_R" (the part joints have no FK control).
* Go to Build Pose from the Selector leaves `FKIKLeg_L/R.FKIKBlend` at 10 and `IKSpine3_M.followRoot` on: AS's build pose, not a fault, noted because a "reset to defaults" check sees it.
* The TwistFlip tool (`asTwistFlipUI`) is commented out in 6.945 and not reachable.

## Media

`progress\as_compat\`: `contact_sheet.png`; Pip-Boy (`pipboy_third_person_male.png`, `pipboy_third_person_female.png`, `pipboy_hidden.png`, `pipboy_full_body_third_person.png`, `pipboy_first_person_cam.png`, `pipboy_first_person_cam_female.png`); IK/FK bake (`ikfk_bake_before_fk_frame5.png`, `ikfk_bake_after_ik_frame5.png`: the same pose before and after the bake); Mirror (`mirror_before.png`, `mirror_after_r2l.png`); `as_picker_with_rig.png`; `walk_designer_frame8.png`, `walk_designer_frame20.png`; `fo4_root_motion_control_40_units.png`; Selector and FO4 Selector pages and the AS preview build in the fit scene on the contact sheet. Made by `python tools\fo4rig_as_compat_media.py`.

## Inventory of AdvancedSkeleton 6.945

Read from `AdvancedSkeleton.mel` (1,102 procedures; the window is the `AdvancedSkeleton` procedure, lines 17 to 3418) and the Selector, picker and panel files. Grouped as the AS window and the Selector group them. "Needs" is what the procedure reads from the rig; "UI" says whether it reads its window's controls (those tools only run with that window open, which is why the tests open it first).

| Group | Features (entry procedures) | Needs from the rig | UI |
|---|---|---|---|
| Body > Fit, Edit, Build | Import or Export fit (`asFitSkeletonImport`, `asFitSkeletonExport`), auto scale and place, labels and fit attributes, Snap, non-symmetry joints, ReSample, Fit Mode (`asFitMode`), Toggle Fit/Adv, Delete Adv, Build AdvancedSkeleton (`asReBuildAdvancedSkeleton`) with the Keep options | `FitSkeleton` with fit joints in the root namespace, its option attributes (`gameEngine`, `useOffsetParentMatrix`, ...), `preRebuildScript` and `postRebuildScript`, no other node called Group, Main, Geometry, MotionSystem or DeformationSystem | yes (checkboxes, Keep options) |
| Body > Deform, Geometry | skin cage, skin sub, skin loops, Shapers, DeltaMush, Skeleton, Muscular, PolyBoxes, Boolean, Warp, BoxSkin, Mannequin, Cut-Up | the model named in Preparation > Rig, AS deform joints | yes |
| Body > Custom and Squash Controllers | `asCreateSquashController`, cluster and soft mod controls | a selection, AS joints | yes |
| Body > Motion System | `asCreateHumanIK`, `asDeleteHumanIK`, `asBakeHumanIK`, Delete MotionSystem | AS joint names | no |
| Body > Control Curves, Control Orient, Control Mesh | `asMirrorControlCurves`, `asScaleControlCurves`, `asAutoScaleControlCurve`, `asSwapCurve`, `asSetCurveColor`, `asSelectCurve`, `asSetControlOrient`, `asCreateControlMesh` | `ControlSet`, `_L`/`_R`/`_M` names; Auto Scale needs the skin field | yes |
| Body > Game Engine, Unreal Joints, Partial Joints | `asCreateGameEngineRootMotion` (joint named `RootMotion_M`), `asGameEngineScaling`, custom orient joints, `asCreateUnrealMannequinJoints` (rebuilds the rig), `asExportRenameToUnreal`, `asCreatePartialJoints` | `DeformationSystem`, `RootSystem`, `RootMM_M`, `buildPose.udExtraAttr`, AS joint names, unlocked `Main` scale for the mannequin | partly |
| Face | the whole Face section | an AS face setup (`FaceFitSkeleton`, `FaceControlSet`) | yes |
| Pose | Driving Systems (`asDsCreate`), Corrective Shapes, Pose Functions (`asPoseAdd`, `asPoseStore`) | controls, `DrivingSystem`, meshes for correctives | yes |
| Tools | SelectorDesigner, PoserDesigner, WalkDesigner (`asWalkDesigner`, `asWDStart`, `asWDBake`), AnimationTester, NameMatcher, ML tools, Google GNM, NVIDIA MotionBricks, AnimationsUnreal | FK control names (`FKShoulder_R` ...), `RootX_M`, `Main.height`; WalkDesigner reads the fit joint `Ankle` for grounding when it exists | yes |
| Display, Optimize, Updates, Publish, Export | The tools of these five sections. *Full list below the table.* | `ControlSet`, `buildPose.udAttr` and `udExtraAttr`, `DeformationSystem`, skinClusters, `RootMotion_M` (FBX top joint) | partly |
| Selector and picker: File, Edit | Create Reference (`asReferenceBrowser`), Reference Editor, Replace, Export Fbx, Refresh and Filter of the namespace menu, set (`asSetNameSpaceFromSelection`) | `<ns>:Main.version` (the namespace menu lists rigs by it), `<ns>:Group` (namespace from selection) | yes (option menu) |
| Selector and picker: buttons and right-click menus | select (`asSelect`), Key (`asKey`), LinearKey, FKIK Align and Switch (`asAlignFK2IK`, `asSwitchFK2IK` ...), selection and keyed highlighting (`asSelChange`) | control names; FKIK controls' `startJoint`, `middleJoint`, `endJoint`; `FKX`/`IKX` joints; `FitSkeleton.useOffsetParentMatrix` | yes |
| Selector and picker: Display | Controls (`asControlsVisibilityToggle`, also the ` hotkey), Set HotKey, GimbalLock, FaceCtrls detach | `MotionSystem` of every rig | no |
| Selector and picker: Pose | Copy, Paste (`asCopyToClipBoard 0`), Reset (`asGoToBuildPose`), Tpose (`asGoToTPose`, needs FKExtra and IKExtra controls), Mirror and options (`asMirror`, optionVars `asMOSide`, `asMOSpace`, `asMOAxis`, `asMOSelOnly`) | `ControlSet`, `buildPose`, `FitSkeleton.run`, keyable attributes, `_R`/`_L` partners, name patterns (FK*, IK*, Pole*, Roll*, RootX_M) that pick each control's mirror rule | yes |
| Selector and picker: Anim | Copy, Paste, Clean, the Bake window, SwitchFKIK and the other Anim tools. *Full list below the table.* | `ControlSet` members whose names contain "Extra" (and their controls), FK control to AS joint names, FKIK controls, the playback range | yes |
| Selector and picker: Dynamics, Parent | Controller dynamics, JointChain dynamics (needs fit joints for depth on offset parent matrix rigs), HairSystem, Remove, Set Initial State, Interactive Playback, Bake; Add parent constraint (`asParentAdd`) | FK controls and AS joints, `FitSkeleton.useOffsetParentMatrix`, fit joints | yes |
| Picker only | Load and Unload tabs (references `pickerFiles\scenes\biped.ma` in namespace `picker_biped`), Embed Picker (script node and `Main.picker`), Isolate, Brightness, Colors from Geometry | control names equal to picker item names | yes |
| Hotkeys and menus | Ctrl+Shift click on a Selector menu item makes a shelf button (`asHotKeyCheck`); the ` key toggles controls; AS adds no right-click or marking menu on controls in the viewport (the right-click menus are on the Selector buttons) | none | - |

#### Display, Optimize, Updates, Publish, Export

The features (entry procedures):

* MotionSystem show and hide, `asJointsVisibility`, `asDisplayRigRLA`.
* Delete Unused Nodes, `asRemoveAllUnusedInfluences`, `asRemoveAllUnusedAttributes`, `asPruneSmallWeights`, `asDeleteUnusedJoints`.
* `asTagAllControllers`, Green-fix, NaN-fix, `asSetDisplayLayersToR`, `asGoToBuildPose bodySetup`.
* `asPublish`, `asReBuildDagPose`.
* `asExportFbxBrowser`, `asExportBodyRig`, ControlRig, Playground, Flow Studio, Mannequin, zip export.

#### Selector and picker: Anim

The features (entry procedures):

* **Copy, Paste** (`asCopyToClipBoard 1`).
* **Clean** (`asDeleteStaticChannels`).
* **Bake window** (`asAnimBake`): Extra to Controls, Controls to Extra, QuickIK to FK, FK to IK and IK to FK per limb.
* **SwitchFKIK** (`asAutoSwitchFKIK`), SwitchPivot, PivotControl, QuickIK.
* HumanIK, MoCapMatcher, MoCapLibrary, ARKit, MocapX, MetaHumanAnimator, VideoMoCap.
* Auto lipsync, Audio2Face, Deformable, TimeEcho.
