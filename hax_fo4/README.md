# fo4hkx

> **Development files.** This guide also mentions build scripts (`build_fo4_rig.py`, `build_fo4_pa_rig.py`), research notes (`docs\research`), tests and `work` folders. Those are for developing the toolkit and are not part of this download. You do not need them to use it.

Reads and writes Fallout 4 animation `.hkx` files (hk_2014.1.0-r1 packfiles, 64-bit) and runs the animation filters of Havok Content Tools 2014 without Havok. Pure Python 3.11, standard library only. It never imports `maya`, so it runs in `mayapy`, in Maya's script editor and in a plain interpreter alike.

The package is `hax_fo4\fo4hkx`. Put `hax_fo4` on `sys.path` and `import fo4hkx`.

Evidence for every format and algorithm claim is in `docs\research\07_hkx_library_report.md`.

## Quick start

```python
import fo4hkx

skeleton = fo4hkx.load_skeleton(r"meshes\actors\character\characterassets\skeleton.hkx")

# frames[f][bone] = ((tx, ty, tz), (qx, qy, qz, qw), (sx, sy, sz)), local to the parent bone,
# one entry per skeleton bone in skeleton order, game units, Z up, character facing +Y.
data = fo4hkx.export_clip(frames, skeleton, "Vanilla3rdPerson",
                          annotations=[(0.1, "FootLeft"), (0.5, "weaponFire")])
open("walkforward.hkx", "wb").write(data)

clip = fo4hkx.load("walkforward.hkx")
print(clip.animation.num_frames, clip.animation.fps, clip.animation.root_motion.samples[-1])
```

Command line:

```
mayapy -m fo4hkx info clip.hkx
mayapy -m fo4hkx dump clip.hkx -o clip.json            (or --xml)
mayapy -m fo4hkx build clip.json -o rebuilt.hkx
mayapy -m fo4hkx convert clip.hkx -o out.hkx --class lossless
mayapy -m fo4hkx convert clip.hkx -o out.hkx --fps 60 --rot THREECOMP48 --rot-tol 0.00001
mayapy -m fo4hkx verify folder_or_file
mayapy -m fo4hkx diff a.hkx b.hkx --skeleton skeleton.hkx
mayapy -m fo4hkx census folder
```

Run them from `hax_fo4`, or with `hax_fo4` on `PYTHONPATH`. Set `MAYA_DISABLE_CER=1` in shells that start `mayapy.exe`.

## Rules the output follows

These came out of the research and hold for every file the library writes.

- A spline component that is not stored means identity (translation 0, rotation 0 0 0 1, scale 1), never the skeleton's reference pose. The encoder stores every constant that is not identity.
- Weapon bone tracks (`rigdata.WEAPON_BONES`) are absolute local transforms. Their skeleton rest values are unrelated. Pass their real locals in `frames`.
- `CamTarget` (third person bone 94) is relative to `Root`.
- Root motion samples are x, y, z in game units plus yaw in radians in w. Up is (0, 0, 1). Forward is (0, 1, 0) in vanilla files.
- Duration is `(frames - 1) / fps` for every class.
- One annotation track per transform track, all with empty names, text on track 0, sorted by time.
- The animation variant is named "Merged Animation Container" unless a preset says otherwise.

## API reference

### Entry points

| Function | What it does | Example |
|---|---|---|
| `export_clip(source, skeleton, preset, annotations, root_motion_options, sync_offset, fps, encoding, spline_options, ...)` | Runs a preset on frames, a `Scene` or an `Animation` and returns `.hkx` bytes | `fo4hkx.export_clip(frames, sk, "Vanilla1stPerson")` |
| `run_preset(source, preset, skeleton, ...)` | Same pipeline, returns an `ExportResult` (clip, encoding, options, warnings) without bytes | `res = fo4hkx.run_preset(scene, "3rdPHMotion", sk)` |
| `load(path_or_bytes)` | Decodes an animation file into a `Clip` | `clip = fo4hkx.load("idle.hkx")` |
| `save(clip, path, encoding, spline_options)` | Writes a `Clip`. Returns the `EncodeReport` for spline output | `fo4hkx.save(clip, "out.hkx", "lossless")` |
| `save_bytes(clip, encoding, spline_options)` | Same, returns bytes | `raw = fo4hkx.save_bytes(clip, "spline")` |
| `convert(clip, encoding, fps, spline_options, retime_only)` | Re-encodes a clip to another class or frame rate | `fo4hkx.convert(clip, "interleaved")` |
| `diff(a, b, skeleton)` | Per-bone worst translation and rotation error between two clips | `fo4hkx.diff(a, b)["max_rotation_degrees"]` |
| `verify(path_or_bytes, notes)` | Structural self check. Returns a list of problems, empty when clean. Things real files do (annotations out of time order or outside the duration) go to the optional `notes` list | `assert not fo4hkx.verify(raw)` |
| `sync_offset_from_matrix(matrix)`, `matrix_from_sync_offset(stored)` | Paired clip offset to and from its 16 stored floats | `fo4hkx.sync_offset_from_matrix(m)` |
| `load_skeleton(path_or_bytes, index)` | Reads an `hkaSkeleton` into a `Skeleton` | `sk = fo4hkx.load_skeleton("skeleton.hkx")` |
| `build_skeleton_file(skeleton)` | Writes a skeleton file | `raw = fo4hkx.build_skeleton_file(sk)` |
| `read_file(bytes)`, `load_file(path)`, `write_file(hkx)` | The raw object graph, byte exact both ways | `fo4hkx.write_file(fo4hkx.load_file(p))` |
| `build_file(clip, encoding, spline_options)` | `Clip` to object graph plus encode report | `hkx, report = fo4hkx.build_file(clip)` |

`export_clip` arguments worth knowing:

- `preset`: a name from `fo4hkx.preset_names()` or a `Preset` (for example from `load_hko`).
- `annotations`: `(seconds, text)` pairs or `Annotation` objects. They land on the Root track.
- `root_motion_options`: a dict of Extract Motion options with HCT's names (`allowTurning`, `forwardAxis`, `numSamples`, ...). It overrides the preset's values, or adds the filter if the preset has none. `False` removes motion extraction.
- `sync_offset`: the rigid transform of a paired clip's "SyncAnimOffset". Either four rows of four numbers in the column-vector convention with the translation in column 3 (three rows are enough; a fourth row must be 0, 0, 0, 1), or a flat list of 16 numbers in Maya's row-vector order (what `MMatrix` or `cmds.xform(q=True, matrix=True, worldSpace=True)` return, translation in elements 12 to 14, elements 3, 7 and 11 equal to 0 and element 15 equal to 1). The convention is checked within 1e-6, so a row-major list with the translation in elements 3, 7 and 11 raises `EncodeError` instead of losing its translation. Scale, shear or mirroring raise `EncodeError` too. Adds the "Resource Data" and "SyncAnimOffset" variants. See "Paired clips" below.
- `annotation_times`: what to do with an annotation time outside `[0, duration]`. `"clamp"` (default) moves it to the nearest end, as HCT's Create Animations does. `"keep"` writes it as given (the Blender pipeline lets an event sit one frame past the end). `"error"` raises `EncodeError`.
- `scene_in_game_axes`: `True` (default) says the scene is already in Fallout 4's axes: Z up, character facing +Y, game units. A preset's CUSTOM Transform Scene filter is then skipped and a note is added to `warnings`. See "Blender presets from Maya" below.
- `encoding`: `"spline"`, `"lossless"` or `"interleaved"`, to override what the preset implies.
- `missing_bones`: `"error"` (default) stops when a listed bone is not in the scene. `"hct"` skips it as HCT does, which shifts every later track by one.
- `full_result=True` returns the `ExportResult` with `data`, `clip`, `report` and `warnings`. `warnings` holds the pipeline's notes plus one summary line per kind of channel that ended over its tolerance. `report.warnings` has them per track.

### Data classes (`fo4hkx.model`)

| Class | Fields | Example |
|---|---|---|
| `Skeleton` | `name`, `bones`, `parents`, `reference_pose`, `lock_translation`, `float_slots`, `reference_floats`, `partitions` | `sk.index("WeaponBolt")` |
| `Animation` | `frames`, `fps`, `duration`, `track_to_bone`, `float_frames`, `float_to_slot`, `annotations` (per track), `track_names`, `blend_hint`, `root_motion`, `skeleton_name`, `partition_indices` | `a = fo4hkx.Animation(frames=frames, fps=30.0)` |
| `RootMotion` | `samples` (x, y, z, yaw), `up`, `forward`, `duration`, `frame_type` | `a.root_motion.samples[-1]` |
| `Annotation` | `time` (seconds), `text` | `fo4hkx.Annotation(0.5, "weaponFire")` |
| `Clip` | `animation`, `container_name`, `resource_data`, `sync_offset`, `prune_identity_binding`, `extra_variants`, `annotation_times`, `keep_annotation_order` | `fo4hkx.Clip(a, resource_data=True)` |
| `Scene`, `SceneNode` | Nodes with a parent name, one local transform per frame and annotations | `fo4hkx.Scene.from_frames(frames, sk, 30.0)` |

`Clip.extra_variants` carries unknown variants of a loaded file through to the next save, as long as they do not point at further objects. A loaded "Resource Data" container sets `resource_data`, and saving writes it back.

A clip read from a file has `annotation_times="keep"` and `keep_annotation_order=True`, so saving it writes the annotations as they were. 146 vanilla clips store annotations out of time order. A new `Clip` sorts by time and clamps.

What the writer refuses, always with `EncodeError`: NaN or infinite numbers anywhere, text outside Latin-1 or with a NUL character, `annotations` that is not a list with one list (or tuple) per track, annotation lists for tracks that do not exist, a blend hint that is not the integer 0, 1 or 2 (`1.0` is refused), root motion samples that are not 3 or 4 numbers (3 are padded with a 0 yaw), a root motion `frame_type` that is not the integer 0, 1 or 2 (Havok's unknown, default, parametric; every vanilla file has 0), a negative root motion duration, a `sync_offset` that is not 16 numbers, frame counts over the caps.

### Caps

Reading and writing refuse clips with more than 262,144 frames, more than 32,767 tracks, or more than 8,000,000 frames times tracks (`fo4hkx.limits`). A damaged or crafted file can claim any frame count, and without a cap the decoder would allocate until memory ran out. The largest real clip in the vanilla game and the HCT kit exports is `idle_traintrain_song05.hkx`, 3,685 frames on 95 tracks; next is `furniture\kelloggwifescene\npc2\syncidle.hkx`, 3,201 frames on 95 tracks. Spline block offsets must also rise, be 16-aligned and lie inside the data.

Under the caps a file can still claim frames its data does not back: an all-static lossless clip stores no per-frame values at all. The decoders build each part that does not move once and put the same immutable tuple in every frame's row, so a 6.9 KB lossless file claiming 100,000 frames of 80 tracks loads in 0.2 seconds with a peak of about 100 MB (it took 12 seconds and 1.65 GB before). Spline tracks that are constant within a block are shared the same way. Rows stay separate lists, so changing one frame leaves the others alone; never modify a transform tuple in place (tuples cannot be modified anyway).

Blend hints: `fo4hkx.NORMAL` 0, `fo4hkx.ADDITIVE_DEPRECATED` 1, `fo4hkx.ADDITIVE` 2.

### Spline codec (`fo4hkx.spline`)

| Function or class | What it does | Example |
|---|---|---|
| `SplineOptions(palette, track_palette, float_palette, max_frames_per_block, enable_sample_single_tracks, fit, solver, bound, rounding, verify, continuity, half_frames, tail_guard)` | Encoder options | `o = fo4hkx.SplineOptions(fit="linear")` |
| `TrackCompressionParams(...)` | Tolerance, degree and quantization per channel, Havok's defaults | `fo4hkx.TrackCompressionParams(rotation_tolerance=1e-5)` |
| `SplineOptions.with_params(**kw)` | Copy with the default palette entry changed | `o.with_params(rotation_quantization=spline.THREECOMP48)` |
| `SplineOptions.havok()` | The fidelity mode: encode as HCT 2014 does | `o = fo4hkx.SplineOptions.havok()` |
| `encode(frames, duration, float_frames, options)` | Returns `(SplineAnimation, EncodeReport)` | `an, rep = spline.encode(frames, 1.0)` |
| `EncodeReport` | True errors, violations, quantization limited channels, per-track warnings | `rep.violations, rep.summary()` |
| `degrees_from_4d(d)`, `rotation_angle(a, b)` | Rotation tolerance as an angle; angle between two rotations | `spline.degrees_from_4d(0.001)` |
| `decode(an)` | Returns `(frames, float_frames)` | `frames, floats = spline.decode(an)` |
| `sample(an, frame_position)` | One pose at a fractional frame | `row, floats = spline.sample(an, 12.5)` |
| `describe(an)` | Masks, degree, knots and point counts per channel | `spline.describe(an)[0]["tracks"][3]` |
| `pack_rotation(type, q)`, `unpack_rotation(type, bytes, offset)` | One quaternion in any of the six formats | `spline.pack_rotation(spline.THREECOMP40, q)` |

Encoder options:

- `fit="havok"` runs the tolerance-driven knot removal fit ported from `hkaNURBS` (The NURBS Book A9.10). `fit="linear"` is the safe mode: degree 1, one control point per frame.
- `solver="cg"` is Havok's conjugate gradient with 50 iterations. `solver="direct"` solves the least squares system exactly.
- `bound="exact"` charges each knot removal its true error and accepts a least squares fit only inside the tolerance. `bound="havok"` reproduces Havok's accounting, which can exceed the tolerance, and its 1.1 acceptance factor.
- `rounding="nearest"` halves the quantization error. `rounding="truncate"` is what HCT does: float32 arithmetic cut toward zero.
- `verify=True` enforces the tolerance (next section). `verify=False` writes each channel once, as Havok does, and only measures.
- `half_frames=True` also checks the curve halfway between frames.
- `tail_guard=False`. `True` appends 16 zero bytes after a final THREECOMP40 quaternion, as the Havok 2018 source does. No HCT 2014 or vanilla file has them.
- Rotation types: `POLAR32`, `THREECOMP40`, `THREECOMP48`, `THREECOMP24`, `STRAIGHT16`, `UNCOMPRESSED`. Scalar types: `BITS8`, `BITS16`.

Input is validated first. NaN, infinite or out-of-float32-range values in transforms, float tracks, tolerances or the duration, and float rows of the wrong count or length, raise `EncodeError`. Quaternions are normalised; a zero quaternion becomes the identity.

#### What the tolerance means and how it is enforced

A tolerance is a distance: scene units for translation, plain numbers for scale and float tracks, and for rotation the 4D distance between unit quaternions, as in Havok. `degrees_from_4d` turns that into an angle: 0.001 is 0.1146 degrees, 0.00001 is 0.00115 degrees.

The report measures what playback sees, by decoding the bytes it just wrote:

- rotation: the angle in degrees between the normalised decoded sample and the normalised input;
- translation and scale: the full 3D distance, static and omitted axes included.

A channel is a **violation** when that error is over `tolerance + slack`, whatever the cause. Slack is 2e-5 degrees for rotations and `2.5e-7 * largest input value + 1e-9` for vectors (four float32 steps), nothing more.

With `verify=True` a channel over tolerance is redone at half the tolerance, then a quarter (both the static test and the fit), then with one knot per frame. The first attempt inside the tolerance is kept. If none is, the loosest attempt that is as good as the best one is kept and the channel is reported.

Some channels cannot meet their tolerance because the quantization type cannot resolve it. THREECOMP40 stores 12 bits per component, a step of 3.45e-4, so a rotation tolerance of 0.00001 is out of reach whatever the fit does. The encoder decides this by measurement, not by the size of the error. A channel is quantization limited only when all three hold: the written control points, decoded, are already over tolerance; the samples themselves, packed with the same type and decoded, are over it too (that is the whole-frame error of a knot-per-frame fit); and the excess is within the type's worst case. Then no tighter fit is tried, because none can help. Such a channel counts in `violations` and in `quantization_limited`, and `report.warnings` gets one `ChannelWarning` per track and channel kind (`channel`, `track`, `cause`, `error`, `tolerance`, `quantization`, `knot_per_frame`, `message`). Every other violation has cause `"tolerance"`: the fit is the cause. Its message says "even with a knot per frame" only when a knot-per-frame fit was tried (`knot_per_frame=True`); with `verify=False` it says that enforcement was off. `report.summary()` groups them into a few lines for a UI and never says a quantization type cannot meet a tolerance that a knot-per-frame fit meets. `report.tolerance_violations` counts the violations quantization does not explain. In the default mode it is zero unless the input itself defeats the format, for example rotations that flip sign with `continuity=False`. In fidelity mode it also counts the channels whose Havok-style fit missed.

Half-frame check: the reference halfway between two frames is the midpoint of the two inputs, and the limit there is the tolerance plus a quarter of the larger second difference of the input at the two frames (for rotations, half the larger bend angle). A smooth curve through the samples leaves the chord midpoint by about an eighth of the second difference, so this allows twice that. It catches cubic overshoot and sign flips, which the whole-frame check cannot see. Degree 1 vector channels are skipped, since a line between two frames cannot overshoot, and degree 1 rotations are checked only where two neighbouring decoded quaternions have a negative dot product. Cost: see the report, section 8.

#### Default mode and fidelity mode

Both modes write the same structure, which every real HCT 2014 and vanilla file has: header timing fields in float32 in Havok's order, the quantization byte on every track, BITS16 ranges equal to the control point range, no bytes after the last block, per-component rotation mask bits, and the highest index dropped when two quaternion components tie for largest.

| | Default `SplineOptions()` | Fidelity `SplineOptions.havok()` |
|---|---|---|
| Used by | every preset except the kit ones | `F4Animation`, `F4Animation_1stPerson`, `CAT_1stPersonAdditive`, and presets loaded from a 3ds Max kit `.hko` |
| Quantizer | round to nearest | truncate toward zero in float32, as HCT |
| BITS16 scaling | exact division | reciprocal with one Newton step in float32, as HCT |
| Knot removal accounting | true error (`bound="exact"`) | Havok's (`bound="havok"`) |
| Least squares acceptance | inside the tolerance | 1.1 times the tolerance |
| Tolerance enforced | yes: refit at 1/2, 1/4, then a knot per frame | no: one pass, measured and reported |
| Static test | Havok's, redone tighter if the 3D or angle error is over tolerance | Havok's, per component |

HCT's own bytes cannot be reproduced exactly. Its BITS16 scaling starts from the `rcpps` instruction, whose low bits depend on the CPU make; its curve fit runs in float32 and this one in float64; and the original scene samples of existing exports are gone. The float32 fit was not implemented: every arithmetic step of the fit would need a float32 round trip in pure Python, and the result would still differ from HCT for the first two reasons.

Costs, measured on 270 vanilla clips (report section 8):

| Setting | Spline bytes, default | Spline bytes, fidelity | Worst rotation error, default / fidelity | Worst translation error, default / fidelity |
|---|---|---|---|---|
| Vanilla and kit presets: rotation tolerance 0.00001, THREECOMP40 | 5,114,976 | 5,106,384 (0.17% smaller) | 0.0495 / 0.1210 degrees | 0.0040 / 0.0160 units |
| Rotation tolerance 0.001, each clip's own type | 3,841,872 | 3,664,960 (4.6% smaller) | 0.1146 / 1.859 degrees | 0.0040 / 0.0160 units |

At the presets' tolerance the two modes give the same size, because quantization, not the fit, limits every moving rotation there; the default mode's error is lower because it rounds. At a tolerance the format can meet, enforcing it costs about 5% in size and holds every channel to it. Enforcement costs 2% of encode CPU time at tolerance 0.00001 and 23% at 0.001; the half-frame check costs 3 to 5%.

### Other codecs

| Function | What it does | Example |
|---|---|---|
| `lossless.decode(an)`, `lossless.encode(frames, duration)` | `hkaLosslessCompressedAnimation` (Bethesda's class) | `an = lossless.encode(frames, 1.0)` |
| `interleaved.decode(an)`, `interleaved.encode(frames, duration)` | `hkaInterleavedUncompressedAnimation` | `frames, floats = interleaved.decode(an)` |

### Filters (`fo4hkx.ops`)

Every function returns a new object and leaves its input alone.

| Function | Example |
|---|---|
| `transform_scene(scene, matrix, preset)` | `ops.transform_scene(scene, preset="MIRROR_X")` |
| `align_scene_to_node(scene, node, keyframe, invert, position, rotation, scale)` | `ops.align_scene_to_node(scene, "Root", position=(True, True, False))` |
| `add_root_to_skeleton(scene, root_name, current_root, bones_to_average, up_axis, include_rotation_about_up)` | `ops.add_root_to_skeleton(scene, "Root", "COM", ["LLeg_Foot", "RLeg_Foot"])` |
| `parse_rig_file(text)` | `ops.parse_rig_file(open("Fallout4Rig3rd.txt").read())["bones"]` |
| `create_skeleton(scene, bone_names, skeleton_name, use_order_in_file, ...)` | `sk, warnings = ops.create_skeleton(scene, names)` |
| `create_animation(scene, skeleton, bones, move_to_origin, name_tracks, sub_range, float_tracks)` | `a = ops.create_animation(scene, sk, move_to_origin=(True, True, True), name_tracks=False)` |
| `extract_motion(anim, allow_front_back, allow_right_left, allow_up_down, allow_turning, ignore_*, num_samples, up_axis, forward_axis, reference_track)` | `a = ops.extract_motion(a, True, True, True, True, forward_axis="Y")` |
| `restore_motion(anim)` | `full = ops.restore_motion(clip.animation)` |
| `sample_root_motion(motion, time, duration)` | `ops.sample_root_motion(a.root_motion, 0.5, a.duration)` |
| `rotate_animation(anim, world_up, root_forward, alignment_axis, forward_method, first_frame, second_frame)` | `a = ops.rotate_animation(a, alignment_axis="Y")` |
| `create_additive(anim, base_pose, skeleton, blend_hint, base_frames)` | `add = ops.create_additive(a, "FIRST_FRAME")` |
| `apply_additive(pose, delta, blend_hint)` | `ops.apply_additive(base, delta)` |
| `loop_animation(anim, num_frames)`. Needs `2 * num_frames < frames`, as Havok asserts | `a = ops.loop_animation(a, 3)` |
| `select_tracks(anim, bones, skeleton, dropped_annotations)`. Annotations on removed tracks move to track 0 with a warning (`"drop"` and `"error"` are the other choices). An empty bone list raises `EncodeError`. Annotation and track name lists shorter than the track count are allowed: a missing entry counts as no annotations and an empty name | `cam = ops.select_tracks(a, ["Camera"], sk)` |
| `create_partitioned_animation(anim, skeleton, partition_names)` | `ops.create_partitioned_animation(a, sk, ["UpperBody"])` |
| `resample(anim, fps)`. The duration never changes; if `duration * fps` is not whole, the rate becomes the nearest that fits. `fps` must be a finite positive number and the result must fit the caps, else `EncodeError` before any frame is built | `a60 = ops.resample(a, 60.0)` |
| `retime(anim, fps)` | `fast = ops.retime(a, 60.0)` |
| `footstep_analysis(anim, skeleton, feet, position_tolerance, velocity_tolerance, ...)` | `ops.footstep_analysis(a, sk, {"Left": ["LLeg_Foot"]}, 1.0, 30.0)` |
| `prune_types(clip, prune_identity_binding_indices, prune_animation_tracks, prune_annotations, prune_resource_data, custom_classes)` | `clip = ops.prune_types(clip, prune_identity_binding_indices=True)` |
| `write_to_platform(clip, preset)` | `raw = ops.write_to_platform(clip, "MSVC_AMD64")` |

Transform algebra (`fo4hkx.mathutil`) follows the Havok source line by line: `tmul` is `hkQsTransform::setMul`, which keeps scale apart (the parent's scale does not scale the child's translation), `tinverse` is `setInverse`, and `twist_angle` is `hkQuaternion::decomposeRestAxis`. Scene filters accumulate node transforms with `tmul_scaled` (`setMulScaled`), which is the matrix product HCT uses there. With all scales 1 the two agree.

Motion extraction in one sentence: the motion comes from track 0, each sample is `(x, y, z, yaw)` relative to frame 0 projected onto the allowed axes, and track 0 then becomes `motion^-1 * track0` on every frame. Other tracks are untouched.

### Presets (`fo4hkx.presets`)

| Function | Example |
|---|---|
| `preset_names()` | `fo4hkx.preset_names()` |
| `get_preset(name)` | `p = fo4hkx.get_preset("F4Animation_1stPerson")` |
| `load_hko(path_or_text)` | `mine = fo4hkx.load_hko("MyPreset.hko")[0]` |
| `Preset.options(filter_name)`, `Preset.replace_options(filter_name, **changes)` | `p.replace_options("Extract Motion", forwardAxis="AXIS_Y")` |
| `spline_options_from(filter_options, track_bone_names)` | `o = presets.spline_options_from(p.options("Spline Compression"))` |

Built-in presets. Values were compared option by option with the real `.hko` files.

| Name | Source | Middle of the stack | Rotation | Motion |
|---|---|---|---|---|
| `Vanilla3rdPerson` | this library | Extract Motion, Spline | THREECOMP40, tolerance 0.00001 | forward Y, turning, one sample per frame |
| `Vanilla1stPerson` | this library | Extract Motion, Spline | THREECOMP48, tolerance 0.00001 | forward Y, turning, 2 samples |
| `F4Animation`, `F4Animation_3rdPerson` | F4AK kit `F4Animation.hko` | Extract Motion, Spline | THREECOMP40, 0.00001 | forward X, no turning, per frame |
| `F4Animation_1stPerson` | same file | Extract Motion, Spline | THREECOMP40, 0.00001 | forward X, no turning, 2 samples |
| `CAT_1stPersonAdditive` | F4BipedCAT `Additive.hko` | Create Additive, Spline with 4 bone sets | POLAR32 and THREECOMP48 | none |
| `1stP`, `3rdPH`, `3rdPPA` | Blender rig addon | Spline | THREECOMP48, 0.00001 | none |
| `1stPMotion`, `1stPPaired`, `3rdPHMotion`, `3rdPPAMotion` | Blender rig addon | Extract Motion, Spline | THREECOMP48, 0.00001 | forward Y, turning, per frame |
| `1stPAdd`, `3rdPHAdditive`, `3rdPPAAdditive` | Blender rig addon | Create Additive (FIRST_FRAME), Spline | THREECOMP48, 0.00001 | none |
| `1stPUc`, `1stPMotionUC` | Blender rig addon | no compression (interleaved output) | n/a | none, or as `1stPMotion` |

All use BITS16 scalars, 256 frames per block, degree 3, Move To Origin on X, Y and Z, and empty track names. The two `Vanilla` presets keep the identity binding and write the empty "Resource Data" container, as Bethesda's files do. The others prune both, as HCT does.

#### Blender presets from Maya

The Blender presets start with a Transform Scene filter whose matrix undoes the axes of that pipeline's FBX importer. Applied to a scene that is already in game axes it maps (x, y, z) to (y, -z, -x): a walk along +Y comes out along +X and the extracted turn is lost. A Maya exporter always delivers game axes, so `export_clip` and `run_preset` skip that filter by default (`scene_in_game_axes=True`) and say so in `warnings`. Call them as they are: `fo4hkx.export_clip(frames, skeleton, "3rdPHMotion")`. Pass `scene_in_game_axes=False` only for a scene that really is in the FBX importer's axes.

#### Paired clips

A paired clip is an ordinary clip with two more root variants: "Resource Data" (an empty `hkMemoryResourceContainer` with a real 16-byte empty name) and "SyncAnimOffset" (an `hkSimpleLocalFrame` with a null name and one rigid transform). `export_clip(..., sync_offset=matrix)` adds both, after the binding, in that order.

`fo4hkx.sync_offset_from_matrix(matrix)` turns a rigid matrix into the 16 stored floats and `fo4hkx.matrix_from_sync_offset(stored)` goes back. The stored layout is rotation column 0, column 1, column 2, then the translation, four floats each, with every fourth float 0.0 as in vanilla. A flat Maya matrix is already in that order (its row i is column i of the column-vector matrix); only the fourth floats change. A file that is read and saved keeps its stored floats untouched, including the stray -0.0 and 1.0 a few vanilla files have there.

What to pass (inferred from 240 vanilla files, not tested in game): the world matrix of this actor's `Root` joint at the first exported frame, in the scene both actors share, in game axes.

The power armor presets (`3rdPPA*`) have the same option values as the human third person ones. Only their bone list differs, and the bone list comes from the `skeleton` you pass.

### Annotations (`fo4hkx.annotations`)

| Function | Example |
|---|---|
| `known_events()`, `suggest(prefix)`, `is_known(text)` | `annotations.suggest("weap")` |
| `split_event(text)` | `annotations.split_event("SoundPlay.WPNReload")` |
| `frame_to_time(frame, fps)`, `time_to_frame(time, fps)`, `snap_time(time, fps)` | `annotations.frame_to_time(12, 30.0)` |
| `make(items, fps, frames=True)` | `annotations.make([(12, "weaponFire")], 30.0, frames=True)` |
| `normalize(items, duration, fps)` | `annotations.normalize(items, clip.animation.duration)` |
| `sort_annotations(items)` | `annotations.sort_annotations(items)` |
| `check_text(text)` | `annotations.check_text(" weaponFire")` |
| `place(anim, items, track)` | `a = annotations.place(a, [(0.5, "weaponFire")])` |

`VANILLA_EVENTS` holds the 315 event names found in vanilla annotations with their counts. `OTHER_EVENTS` holds 421 more names from the community list. Any text is accepted; the lists are for auto-complete.

### Dump and build (`fo4hkx.xmldump`), the View XML equivalent

| Function | Example |
|---|---|
| `dump(path_or_bytes, fmt, frames, encoding_details)` | `text = xmldump.dump("clip.hkx", "xml")` |
| `build(text, encoding, spline_options)` | `raw = xmldump.build(text)` |
| `build_clip(text)` | `clip = xmldump.build_clip(text)` |
| `file_to_dict(hkx)`, `parse_dump(text)` | `d = xmldump.parse_dump(text)` |

The dump is this library's own JSON or XML with decoded values. It is not Havok's XML packfile format. A lossless clip, an interleaved clip's values and a skeleton rebuild exactly from their dump. A spline clip is re-encoded.

Every string reads back exactly from both forms. XML 1.0 forbids C0 control characters other than tab, line feed and carriage return, even as character references, so a string that holds one is written with `t="esc"`: the character as `\uXXXX` and a backslash as two backslashes. Carriage returns are written as `&#13;`. Strings without such characters are written as before.

### Errors

Every failure on bad input is a subclass of `fo4hkx.HkxError`:

| Exception | Raised for |
|---|---|
| `NotAPackfileError` | empty files, XML, tagfiles, anything without the packfile magic |
| `UnsupportedVersionError` | another Havok version, for example Skyrim's hk_2010.2.0-r1 |
| `UnsupportedLayoutError` | 32-bit or big-endian packfiles. The message names the layout bytes |
| `TruncatedFileError` | a file shorter than its headers and fixups describe |
| `CorruptFileError` | a layout rule broken inside an object, damaged spline data |
| `EncodeError` | a clip that cannot be written with the requested options |

## HCT 2014 filter to function table

| HCT filter | Function | Notes |
|---|---|---|
| Transform Scene | `ops.transform_scene` | Matrix or named preset. Upper 3x3 only, as in HCT |
| Align Scene To Node | `ops.align_scene_to_node` | No skew option: transforms are T, R, S |
| Create Skeletons | `ops.create_skeleton`, `ops.parse_rig_file`, `build_skeleton_file` | File and manual modes |
| Create Animations | `ops.create_animation` | Bone selection, Move To Origin per axis, track names, sub range, float tracks |
| Extract Motion | `ops.extract_motion` | MET_DEFAULT |
| Rotate Animation | `ops.rotate_animation` | |
| Create Additive Animations | `ops.create_additive` | FIRST_FRAME and REFERENCE_POSE, hint 2 as HCT 2014 writes |
| Create Partitioned Animations | `ops.create_partitioned_animation`, `ops.select_tracks` | Vanilla partial clips use explicit bindings, which is `select_tracks` |
| Loop Animations | `ops.loop_animation` | |
| Footstep Analysis | `ops.footstep_analysis` | Ported. Not checked against HCT output |
| Add Root To Skeleton | `ops.add_root_to_skeleton` | No up axis retargeting |
| Spline Compression | `spline.encode`, `SplineOptions` | Per-bone palette, per-track offsets, all quantization types |
| Prune Types | `ops.prune_types` | Scene, mesh and skeleton options are satisfied by construction |
| Write to Platform | `save`, `save_bytes`, `ops.write_to_platform` | MSVC_AMD64 binary packfile only |
| View XML | `xmldump.dump`, `xmldump.build` | Own readable format |
| Merge Asset | `load` | |
| (not HCT) uncompressed-with-folding output | `lossless.encode` | Bethesda's `hkaLosslessCompressedAnimation` |
| (not HCT) frame rate change | `ops.resample`, `ops.retime` | |

## Out of scope

| Item | Reason |
|---|---|
| Write to Platform targets other than MSVC_AMD64 (MSVC_WIN32, consoles, GCC) | The 64-bit game cannot load them. A 32-bit writer needs a second set of struct layouts and has no file to prove it against |
| Reading 32-bit, big-endian or non-2014 packfiles | Rejected with an error that names what the file is |
| Binary tagfiles (`.hkt`) and Havok XML packfiles | Fallout 4 loads packfiles. Use `xmldump` for a readable form |
| Quantized Compression, Predictive Compression | No Fallout 4 file uses these classes |
| Extract Motion types MET_MOVE_TURN and MET_DIRECTIONAL_MOVEMENT | No preset uses them and every vanilla motion object has frame type 0 |
| Extract Cyclic Animation (beta) | Not in the manual and no Fallout 4 preset uses it. The 2018 source exists (`hctExtractCyclicAnimationFilter.cpp`, `hkaComparePoseUtils.cpp`) and was not ported |
| Create Skins, Create Tangents, Alter Mesh, Find Mesh Instances, Rigid Skin, Bake Scale | Mesh filters. An animation file holds no mesh |
| Texture filters (Compress, Embed, Gather And Convert, Convert to PNG, Remove Texture Paths) | Texture work. An animation file holds no texture |
| Create Rigid Bodies, Create Constraints, Optimize Shape Hierarchy, Set Radius, Shrink Shapes | Physics |
| Create Mapping, Create Rag Doll | Ragdoll and retargeting data. Skeleton files that hold them are carried through byte for byte but not edited |
| Preview Tool, Preview Scene, Execute Command | Viewers and shell commands |
| Skew in transforms | hkQsTransform has no skew. HCT warns about skewed bones too |
| Create Skeletons modes automatic, skin bindings and selected | They need meshes or a selection. Pass the bone list instead |

## Tests

```
set MAYA_DISABLE_CER=1
mayapy hax_fo4\tests\run_tests.py              quick suite (51 tests, audit regressions included), about 20 seconds
mayapy hax_fo4\tests\run_tests.py --corpus     adds the vanilla and HCT corpus tests, about 15 minutes
mayapy hax_fo4\tests\run_tests.py --loader     adds the independent loader runs, about 4 minutes
mayapy hax_fo4\tests\run_tests.py --all
mayapy hax_fo4\tests\run_tests.py -k extract   one test by name
```

The run prints one line per test and a summary table. The quick suite needs only `hax_fo4\tests\data`. The corpus tests read three folders you name with environment variables: the game's animations extracted from its archives (`FO4HKX_VANILLA`, the `meshes` folder), clips exported with Havok Content Tools (`FO4HKX_HCT_EXPORTS`) and 32-bit conversions of vanilla clips (`FO4HKX_32BIT`). A test skips when its folder is missing. The loader test needs the animation previewer, named with `FO4HKX_PREVIEWER`, and the project's `tools\verify_hkx.ps1`; it skips without them.

## Module map

| Module | Content |
|---|---|
| `packfile` | Header, sections, class names, fixup tables |
| `objects` | One class per Havok class with its byte layout, opaque carry-through for the rest |
| `model` | `Skeleton`, `Animation`, `Clip`, `RootMotion`, `Annotation`, `Scene` |
| `spline`, `nurbs` | Spline codec and the curve fit |
| `lossless`, `interleaved`, `skeleton` | The other classes |
| `ops` | HCT filter equivalents |
| `presets` | Built-in stacks, `.hko` loader, pipeline runner, `export_clip` |
| `annotations`, `annotation_data` | Annotation helpers and event names |
| `limits` | Frame and track caps |
| `rigdata` | Vanilla human bone order and the weapon bone list |
| `xmldump` | Dump and build |
| `api` | `load`, `save`, `diff`, `verify`, `convert` |
| `cli` | `python -m fo4hkx` |
| `mathutil` | Quaternion and hkQsTransform arithmetic |
