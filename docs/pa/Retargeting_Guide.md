# Retargeting human animation to power armor

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

Library: `<toolkit folder>\hax_fo4\maya_fo4_pa\`. The core (`skeletons.py`, `retarget.py`, `validate.py`) is plain Python on top of the HKX library `hax_fo4\fo4hkx` and runs in mayapy, Maya's script editor or a plain interpreter. `rig_apply.py` and the Maya functions in `retarget.py` need Maya. `retarget_ui.py` is a PySide6 widget a toolkit can host.

## Quick start

![The Power armor retarget panel.|480](../../hax_fo4/docs/images/tool_pa_retarget.png)

Script editor in Maya:

```python
import sys
sys.path.insert(0, r"<toolkit folder>\hax_fo4")
sys.path.append(r"<toolkit folder>\tools")      # fo4names, fo4_rig_tools (after hax_fo4)
from maya_fo4_pa import retarget as rt

res = rt.retarget_file(r"<extracted animations>\Data\meshes\actors\character\animations\mt\neutral\walkforward.hkx",
                       rt.Options(arm_margin_deg=20))
rt.apply_to_pa_rig(res, namespace="", mode="mixed")    # open FO4_PA_Rig_Final.ma first
rt.export_hkx(res, r"E:\out\pa_walk.hkx")               # straight to a PA clip
```

Dialog: `from maya_fo4_pa import retarget_ui; retarget_ui.show()`.

Plain Python (no Maya), for batches:

```
cd "<toolkit folder>\hax_fo4"
python -c "from maya_fo4_pa import retarget as rt; rt.export_hkx(rt.retarget_file(r'IN.hkx'), r'OUT.hkx')"
```

## Inputs and outputs

| Input | Function |
|---|---|
| A human HKX clip, vanilla or exported | `load_source(path)`, `retarget_file(path, options)` |
| A human rig scene (baked or live controls) | `source_from_human_rig(namespace, start, end)`: samples the rig's 95 game joints per frame, reads its time slider bookmarks as annotations |
| Any frames on the human skeleton | `Source(frames, fps, annotations, skeletons.load("human"))` |

| Output | Function |
|---|---|
| PA rig controls, FK, IK or mixed bake | `apply_to_pa_rig(res, namespace, mode)`, returns a check that samples the game joints back |
| PA game joints with no drivers (the base scene) | `apply_to_pa_skeleton(res, namespace)` |
| A PA `.hkx` file | `export_hkx(res, path, preset=None)`: vanilla third person preset, root motion extracted from the Root track |

Additive clips are refused. First person clips map one to one: the PA first person skeleton is the human first person skeleton (verified: names, parents and reference pose of the HKX, and every node of the skeleton.nif), so `retarget` copies the frames and `export_hkx` writes them with the first person preset.

## Options

| Option | Default | Effect |
|---|---|---|
| `hand_mode` | `body` | `body`: hands follow body proportions. `weapon`: the weapon is placed relative to the shoulders scaled by the arm ratio, keeps its world aim, and both hands are solved onto it (right hand by the clip's own Weapon local, left hand at its offset in weapon space). `left_follows`: right arm as body, the left hand keeps its offset to the right hand. |
| `feet` | `ik` | `ik`: feet solved onto the scaled source paths, planted spans locked. `fk`: rotations only. |
| `lock_contacts`, `contact_speed`, `contact_height`, `contact_min_frames`, `contact_blend_frames` | on, 12 units/s, 3 units, 3, 3 | Planted span detection on the source feet and the blend in and out |
| `pelvis_drop` | on | Lowers COM just enough where a foot target is out of the PA leg's reach, smoothed over 5 frames |
| `leg_ratio`, `arm_ratio` | auto, 1.367 and 1.277 | PA leg (thigh to calf to foot) and arm lengths over the human ones |
| `arm_margin_deg` | 0 | Turns both upper arms outward about the chest's forward axis before any solve. 20 suits unarmed locomotion (see the numbers). |
| `rest_alignment` | `direction` | `direction`: limb bones are turned at rest so they point where the human limb points, then follow the human's rest delta. `delta`: pure rest delta. |
| `twist_mode` | `pa_weights` | Upper arm twist bones get the measured PA weights; `copy` transfers the human twist bones |
| `elbow_hinge` | off | Elbows as hinges. Needed for exact IK arm bakes; the forearm twist then goes to the wrist. |
| `naive` | off | Validation baseline: local rotations copied as they are |

## How it handles the differences

1. Root motion goes back into the Root track first, so world positions include travel. Root and COM move by the source's change from rest times the leg ratio, so stride, crouch depth and travel match the longer legs. Camera and CamTarget move by the same ratio.
2. Rotations are never copied. A body bone takes the source bone's world rotation change from its rest and applies it to the PA bone's rest world rotation, then becomes a local under the PA parent. That absorbs the different rest frames (PA thighs differ by 72 degrees in their local frames, the PA hand hangs off ForeArm1). Limb bones are first turned at rest to the human limb direction (20.7 degrees on the upper arms, 28.5 on the forearms, 6 to 9 on the legs), because the PA rest pose holds the arms at 28 degrees from the body against the human's 50. Fingers and toes apply the change in their own frame.
3. Feet: each source foot, relative to the source Root, moves from its rest by the leg ratio and is added to the PA foot's rest position, then carried by the scaled Root. That keeps the PA's wider stance (ankles 39 units apart against 25). Planted spans (foot slower than 12 units/s and within 3 units of its lowest point) are locked to one position with smooth blends. A two bone solve with the PA leg lengths reaches the target; the knee bends toward the knee direction carried by the thigh, and the calf has no twist of its own against the thigh (a hinge, as in the AS IK leg).
4. Hands by mode, as in the table. `arm_margin_deg` handles the wider torso and thicker limbs.
5. Weapon, weapon part, IK target, hand anim object and AnimObjectA/B bones keep the clip's own locals (weapon space data). Armor helper bones and the PA forearm twist bones stay at rest, as in vanilla PA clips. Pipboy stays at rest. Annotations are copied.

## Baking onto the rig

`apply_to_pa_rig` sets each control so its bone lands on the target: `ctrl_target = ctrl_rest * inverse(bone_rest) * bone_target` (Maya row-vector order), parents first, frame by frame, keyed, Euler values continuous. Spaces go to their defaults first, `weaponRest` to ThirdPerson, automatic twist off with the twist written to `twistOffset`. Modes: `fk` (all FK, exact), `mixed` (legs IK with foot lock, arms FK), `ik` (arms and legs IK). In IK the poles sit 40 units out from the knee or elbow, in the bend direction.

## Accuracy (numbers, nothing rendered)

Five vanilla pairs, each human clip retargeted and compared with the vanilla PA clip of the same action at the same normalised phase (60 samples; walk cycles aligned on FootLeft). "Local angle" is the angle between the retargeted and the vanilla PA local rotation over 19 body bones; "character space" is the same relative to Root. Effectors are RMS distances relative to Root. `retarget` is the library default (`body` hands for unarmed pairs, `weapon` for armed ones), `fk_only` has no foot or hand solve, `naive` copies local rotations.

| Pair | Method | Local angle mean / max (deg) | Character space mean (deg) | Feet RMS | Hands RMS | Weapon RMS | Foot slide L / R | Travel | Vanilla PA travel |
|---|---|---|---|---|---|---|---|---|---|
| walk | retarget | 18.6 / 53.6 | 24.8 | 11.43 | 22.45 | 25.35 | 0.000 / 0.000 | 155.7 | 180.0 |
| walk | naive | 33.0 / 110.8 | 35.6 | 14.36 | 20.93 | 22.80 | 2.850 / 2.186 | 155.7 | 180.0 |
| run | retarget | 18.8 / 54.6 | 25.9 | 15.69 | 25.22 | 28.37 | 0.000 / 0.000 | 322.8 | 311.7 |
| run | naive | 41.2 / 167.7 | 36.7 | 22.83 | 23.57 | 25.40 | 0.000 / 0.000 | 322.8 | 311.7 |
| rifle idle | retarget | 22.6 / 66.1 | 27.2 | 17.74 | 9.71 | 7.03 | 0.000 / 0.000 | 0 | 0 |
| rifle idle | naive | 43.2 / 96.4 | 41.9 | 19.74 | 12.09 | 7.72 | 0.288 / 0.338 | 0 | 0 |
| rifle walk | retarget | 17.1 / 57.4 | 21.6 | 14.41 | 12.21 | 9.40 | 0.000 / 0.000 | 188.5 | 180.0 |
| rifle walk | naive | 41.2 / 120.2 | 39.4 | 11.32 | 17.18 | 15.62 | 1.636 / 3.598 | 188.5 | 180.0 |
| hunting rifle reload | retarget | 22.6 / 170.2 | 27.8 | 14.59 | 20.58 | 19.32 | 0.000 / 0.000 | 0 | 0 |
| hunting rifle reload | naive | 40.4 / 112.2 | 40.9 | 20.31 | 25.65 | 22.64 | 0.919 / 1.481 | 0 | 0 |

Units are game units. Full table with `fk_only`: `work\pa\retarget_validation.md`; all numbers: `work\pa\retarget_validation_full.json`.

What the numbers say:

* Foot slide over planted spans is 0.000 units after the retarget (to 1e-13), against 2.2 to 2.9 units for the naive copy on the walk. Vanilla PA clips themselves slide 0.04 to 0.11 units.
* Joint angles: the retarget halves the naive error (18 to 23 degrees mean against 33 to 43). The remainder is style: PA clips are a different performance (heavier gait, arms held out). The best bones are the spine (3 to 9 degrees), the worst the arms and hands (30 to 72).
* Hands: in weapon mode both hands sit on the weapon exactly (miss below 1e-13 units) and the weapon path is within 7 to 9 units RMS of vanilla on the idle and the rifle walk. Unarmed, with the default `arm_margin_deg` 0 the hands are 22 to 25 units RMS from vanilla; with 20 degrees they are 15.0 (walk) and 20.7 (run), because PA clips keep the arms away from the torso.
* Stride: travel scales by the leg ratio (walk 113.9 to 155.7 units per cycle). The vanilla PA walk covers 180 units in 1.6 s against the human's 1.23 s cycle, so the retargeted walk moves at 126 units/s against vanilla 112.5. The run is the clear miss: 510 units/s against vanilla 312, because PA runs use a slower, longer cycle (1.0 s) and the retarget keeps the human timing. A time scale option is not built yet.
* Pelvis drop: up to 4.9 units on the walk and run, 5.9 on the rifle walk, 2.0 on the reload, because the PA rest legs are nearly straight.

Exports: each retargeted clip goes through `fo4hkx.export_clip` (preset Vanilla3rdPerson), decodes back within 0.001 units and 0.046 degrees of the frames that went in, and passes `tools\verify_hkx.ps1` at a PA game path against the private fixture `work\pa\previewer\Data` (110 tracks, rig fits, 17 poses finite). The first person reload passes at a `powerarmor\_1stperson` path. Limit: the previewer also passes a raw 95 track human clip at a PA path, because it binds tracks by index; previewer acceptance does not prove a clip is a PA clip, the numbers above do.

Rig bakes of the retargeted walk, sampled back from the game joints (`pa\tools\verify_fo4_pa_rig.py`): FK within 0.079 degrees and 0.010 units; mixed within 0.0014 degrees on the feet, thighs and calves turned 1.3 to 1.6 degrees about their own axes; IK with `elbow_hinge` within 2.5 degrees on the arms.

## Annotation notes for PA clips

Vanilla PA clips (1,856 decoded) use 222 distinct annotation texts. PA specific ones include `PowerArmorHardLanding`, `CameraShake.<args>` (167 in one form), `SoundPlay.WPNHandPowerArmorAttackA` to `D`, `SoundPlay.FSTNPCArmorPowerWalkL/R`, `PathTweenerStart/End`. `EnablePACameraAdd` and `DisablePACameraAdd` are behavior graph events (per the camera research, doc 13); none of the 1,856 clips here carries them. Human clip annotations are copied unchanged; foot events stay at their human times.

## Validation commands

```
python "<toolkit folder>\pa\tools\run_retarget_validation.py"
set MAYA_DISABLE_CER=1
mayapy "<toolkit folder>\pa\tools\test_retarget_maya.py"
```
