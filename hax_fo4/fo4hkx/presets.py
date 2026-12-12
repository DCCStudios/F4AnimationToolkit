"""Filter stacks: the Fallout 4 presets, a .hko loader, and the runner that applies a stack.

A Preset is an ordered list of (filter display name, options). Option names and values are
the ones HCT serialises, so a preset read from a .hko file and a built-in one have the same
shape. Built-in values come from docs/research/02_havok_tools_2014_pipeline.md section 5.
"""
import os
import re
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import ops, spline
from .api import build_file, save_bytes, sync_offset_from_matrix
from .errors import EncodeError, HkxError
from .model import DEFAULT_CONTAINER_NAME, HCT_CONTAINER_NAME, Animation, Annotation, Clip, Scene, Skeleton
from .objects import write_file

IGNORED_FILTERS = ("View XML", "Preview Tool", "Preview Scene", "Execute Command", "Merge Asset",
                   "Create Skins", "Create Tangents", "Remove Texture Paths", "Bake Scale")


@dataclass
class Preset:
    name: str
    filters: list = field(default_factory=list)       # [(display name, options dict)]
    # What the HCT stack does not decide: the animation variant's name and the empty
    # "Resource Data" container. Max exports say "Animation Container"; files that went through
    # the standalone filter manager, vanilla included, say "Merged Animation Container".
    container_name: str = DEFAULT_CONTAINER_NAME
    resource_data: bool = False
    description: str = ""
    # Encode as HCT 2014 does (SplineOptions.havok(): truncating quantizers, Havok's error
    # accounting, no enforcement of the tolerance). Set on the kit presets, which exist to
    # reproduce HCT's output. Other presets use the library's default encoder.
    fidelity: bool = False

    def options(self, filter_name):
        for name, opts in self.filters:
            if name == filter_name:
                return opts
        return None

    def has(self, filter_name):
        return self.options(filter_name) is not None

    def replace_options(self, filter_name, **changes):
        """Copy of the preset with some options of one filter changed."""
        new = Preset(self.name, [(n, dict(o)) for n, o in self.filters], self.container_name,
                     self.resource_data, self.description, self.fidelity)
        for n, o in new.filters:
            if n == filter_name:
                o.update(changes)
                return new
        raise KeyError("preset %s has no filter %r" % (self.name, filter_name))


# --------------------------------------------------------------------------- built-in stacks

BLENDER_FBX_MATRIX = ((0.0, 1.0, 0.0), (0.0, 0.0, -1.0), (-1.0, 0.0, 0.0))    # (x, y, z) -> (y, -z, -x)


def _align(z=True, scale=True):
    return ("Align Scene To Node", {"nodeNameStr": "Root", "keyframe": 0, "invert": True, "transformPositionX": True,
                                    "transformPositionY": True, "transformPositionZ": z, "transformRotation": True,
                                    "transformScale": scale, "transformSkew": False})


def _skeleton(rig):
    return ("Create Skeletons", {"automatic": False, "selected": False, "skinBindings": False, "rigFile": rig,
                                 "rigNodes": "", "floatSlots": "", "useOrderInFile": True, "substringMatch": False,
                                 "skeletonName": "Root", "useRootBoneNameAsSkeletonName": False, "moveToOrigin": False,
                                 "partitions": "", "partitionStartBoneNames": "", "partitionEndBoneNames": ""})


def _animations():
    return ("Create Animations", {"moveToOriginX": True, "moveToOriginY": True, "moveToOriginZ": True,
                                  "subAnimation": False, "subAnimationStartFrame": 0, "subAnimationEndFrame": 0,
                                  "selected": False, "manual": False, "rigFilename": None, "partialAnimationNodes": "",
                                  "nameAnimationTracks": False, "floatTracks": ""})


def _motion(turning, forward, samples):
    return ("Extract Motion", {"allowUpDown": True, "allowFrontBack": True, "allowRightLeft": True,
                               "allowTurning": turning, "ignoreUpDown": False, "ignoreFrontBack": False,
                               "ignoreRightLeft": False, "customNumSamples": samples != -1, "numSamples": samples,
                               "upAxis": "AXIS_Z", "forwardAxis": forward, "alternateReferenceFrame": None,
                               "useFrameRange": False, "startFrame": 0, "endFrame": 0, "type": "MET_DEFAULT"})


def _track_params(rot_tol=0.00001, rot_type="THREECOMP40", trans_tol=0.001, scale_tol=0.001, float_tol=0.001,
                  degrees=(3, 3, 3, 3), trans_type="BITS16", scale_type="BITS16", float_type="BITS16"):
    return {"rotationTolerance": rot_tol, "translationTolerance": trans_tol, "scaleTolerance": scale_tol,
            "floatingTolerance": float_tol, "rotationDegree": degrees[0], "translationDegree": degrees[1],
            "scaleDegree": degrees[2], "floatingDegree": degrees[3], "rotationQuantizationType": rot_type,
            "translationQuantizationType": trans_type, "scaleQuantizationType": scale_type,
            "floatQuantizationType": float_type}


def _spline(params=None, set_names="Default;", bone_sets="^", single_tracks=False):
    return ("Spline Compression", {"trackParams": params or [_track_params()],
                                   "animationParams": {"maxFramesPerBlock": 256, "enableSampleSingleTracks": single_tracks},
                                   "setNames": set_names, "boneSets": bone_sets})


def _prune(environment=True, track_names=False, resource=True, identity=True):
    o = {k: False for k in ("pruneAnimationData", "pruneAnimationTracks", "pruneAnnotations", "pruneAllAnimationData",
                            "pruneAttributes", "pruneDestructionData", "pruneMeshUserChannels", "pruneSelectionSets")}
    o.update({k: True for k in ("pruneAllSceneData", "pruneSceneData", "pruneMeshData", "pruneSkeletonData",
                                "pruneQuantizedBindings", "pruneAttachments", "pruneMeshBindingData",
                                "pruneRagdollAndMapperData")})
    o.update({"pruneEnvironmentData": environment, "pruneResourceData": resource,
              "pruneIdentityBindingIndices": identity, "pruneAnimationTracks": track_names, "customClasses": ""})
    return ("Prune Types", o)


def _write():
    return ("Write to Platform", {"tagfile": False, "xmlFormat": False, "preset": "MSVC_AMD64", "bytesInPointer": 8,
                                  "littleEndian": 1, "reusePaddingOptimized": 0, "emptyBaseClassOptimized": 1,
                                  "removeMetadata": True, "userTag": 0, "saveEnvironmentData": False})


def _kit(person):
    first = person == "1st"
    return Preset("F4Animation_%sPerson" % person, [
        _align(z=False, scale=False), _skeleton(".\\Fallout4Rig%s.txt" % person), _animations(),
        _motion(False, "AXIS_X", 2 if first else -1), _spline(), _prune(), _write()],
        container_name=HCT_CONTAINER_NAME, fidelity=True,
        description="F4AK kit preset F4Animation.hko, configuration AnimationExport%sPerson" % person)


def _blender(name, rig, middle, uncompressed=False):
    stack = [("Transform Scene", {"preset": "CUSTOM", "applyToNodes": True, "applyToBuffers": True,
                                  "applyToFloatChannels": True, "applyToLights": True, "applyToCameras": True,
                                  "flipWinding": False, "matrix": BLENDER_FBX_MATRIX}),
             _align(), _skeleton(".\\..\\Bonelists\\%s.txt" % rig), _animations()]
    if middle == "motion":
        stack.append(_motion(True, "AXIS_Y", -1))
    elif middle == "additive":
        stack.append(("Create Additive Animations", {"basePose": "FIRST_FRAME"}))
    if not uncompressed:
        stack.append(_spline([_track_params(rot_type="THREECOMP48")]))
    stack += [_prune(environment=False), _write()]
    return Preset(name, stack, description="Blender rig addon preset %s.hko. Its Transform Scene matrix undoes the "
                  "FBX importer's axes; drop that filter for a scene already in game axes" % name)


def _vanilla(person):
    first = person == "1st"
    p = _track_params(rot_tol=0.00001, rot_type="THREECOMP48" if first else "THREECOMP40")
    return Preset("Vanilla%sPerson" % person, [
        _align(), _skeleton(None), _animations(), _motion(True, "AXIS_Y", 2 if first else -1), _spline([p]),
        _prune(resource=False, identity=False), _write()],
        resource_data=True,
        description="Matches what Bethesda shipped: %s rotations, BITS16 scalars, 256 frames per block, forward Y, "
                    "%s motion samples, identity binding kept, empty Resource Data container. Tolerances are not "
                    "stored in files. Rotation 0.00001 fits what the files show: vanilla stores static rotations "
                    "that sit one quantization step from identity, so the tolerance was below that step. "
                    "Translation 0.001 is the smallest static translation third person files store"
                    % ("THREECOMP48" if first else "THREECOMP40", "2" if first else "per-frame"))


def _cat_additive():
    sets = [_track_params(100.0, "POLAR32", 0.000001, 100.0, 100.0, (1, 3, 1, 1), "BITS16", "BITS8", "BITS8"),
            _track_params(0.00005, "THREECOMP48", 1.0, 1000.0, 1000.0, (3, 3, 1, 1), "BITS16", "BITS8", "BITS8"),
            _track_params(1.0, "POLAR32", 1.0, 1.0, 1.0, (1, 1, 1, 1), "BITS8", "BITS8", "BITS8"),
            _track_params(0.0001, "THREECOMP48", 0.0001, 1.0, 1.0, (2, 2, 1, 1), "BITS16", "BITS8", "BITS8")]
    def fingers(side):
        return ";".join("%sArm_Finger%d%d" % (side, a, b) for a in range(1, 6) for b in range(1, 4))

    important = "LArm_ForeArm3;LArm_Hand;RArm_UpperArm;RArm_Hand"
    discard = ("Pelvis;LLeg_Thigh;LLeg_Calf;LLeg_Foot;LLeg_Toe1;RLeg_Thigh;RLeg_Calf;RLeg_Foot;RLeg_Toe1;SPINE1;SPINE2;Chest;"
               "AnimObjectL1;AnimObjectL2;AnimObjectL3;" + fingers("L") + ";WeaponLeft;PipboyBone;Neck;"
               "AnimObjectR1;AnimObjectR2;AnimObjectR3;" + fingers("R"))
    semi = ("LArm_Collarbone;LArm_UpperArm;LArm_ForeArm1;LArm_ForeArm2;LArm_UpperTwist1;LArm_UpperTwist2;RArm_Collarbone;"
            "RArm_ForeArm1;RArm_ForeArm2;RArm_ForeArm3;WEAPON;RArm_UpperTwist1;RArm_UpperTwist2")
    return Preset("CAT_1stPersonAdditive", [
        _align(scale=False), _skeleton("..\\F4AK\\3dsMaxScenes\\Character\\CAT\\Fallout4Rig1st.txt"), _animations(),
        ("Create Additive Animations", {"basePose": "FIRST_FRAME"}),
        _spline(sets, "Default;Important;Discard;Semi-Important;", "^^;%s^;%s^;%s" % (important, discard, semi), True),
        _prune(environment=False, track_names=True), _write()],
        container_name=HCT_CONTAINER_NAME, fidelity=True,
        description="F4BipedCAT Additive.hko, configuration _1stPersonAdditive. Bone set names are matched case "
                    "sensitively, as in HCT, so SPINE1, SPINE2 and WEAPON only match a scene that spells them so")


def _build_registry():
    reg = {}
    for p in (_kit("1st"), _kit("3rd"), _vanilla("1st"), _vanilla("3rd"), _cat_additive(),
              _blender("1stP", "Human1stP", None), _blender("1stPMotion", "Human1stP", "motion"),
              _blender("1stPPaired", "Human1stP", "motion"), _blender("1stPAdd", "Human1stP", "additive"),
              _blender("1stPUc", "Human1stP", None, True), _blender("1stPMotionUC", "Human1stP", "motion", True),
              _blender("3rdPH", "Human3rdP", None), _blender("3rdPHMotion", "Human3rdP", "motion"),
              _blender("3rdPHAdditive", "Human3rdP", "additive"), _blender("3rdPPA", "PowerArmor", None),
              _blender("3rdPPAMotion", "PowerArmor", "motion"), _blender("3rdPPAAdditive", "PowerArmor", "additive")):
        reg[p.name] = p
    reg["F4Animation"] = reg["F4Animation_3rdPerson"]
    return reg


PRESETS = _build_registry()


def preset_names():
    return sorted(PRESETS)


def get_preset(name):
    """A built-in preset by name. "F4Animation" is the kit's third person configuration;
    "F4Animation_1stPerson" is the first person one."""
    if isinstance(name, Preset):
        return name
    try:
        return PRESETS[name]
    except KeyError:
        raise KeyError("no preset named %r. Known: %s" % (name, ", ".join(preset_names()))) from None


# --------------------------------------------------------------------------- .hko loader

_NUMBER = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")


def _value(text):
    if text is None:
        return ""
    t = text.strip()
    if t in ("\u2400", "\0"):
        return None
    if t == "true":
        return True
    if t == "false":
        return False
    if _NUMBER.match(t):
        return float(t) if any(c in t for c in ".eE") else int(t)
    if t.startswith("(") and t.endswith(")"):
        groups = re.findall(r"\(([^()]*)\)", t)
        try:
            return tuple(tuple(float(x) for x in g.split()) for g in groups)
        except ValueError:
            return t
    return t


def _object(elem):
    out = {}
    for p in elem.findall("hkparam"):
        kids = p.findall("hkobject")
        if kids:
            vals = [_object(k) for k in kids]
            out[p.get("name")] = vals if p.get("numelements") is not None else vals[0]
        else:
            out[p.get("name")] = _value(p.text)
    return out


def load_hko(path_or_text):
    """Read a .hko configuration set. Returns a list of Presets, one per configuration.

    A Transform Scene matrix is converted from Havok's column text to three rows."""
    if os.path.exists(str(path_or_text)):
        with open(path_or_text, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        base = os.path.splitext(os.path.basename(str(path_or_text)))[0]
    else:
        text, base = str(path_or_text), "hko"
    try:
        root = ET.fromstring(text.replace("&#9216;", "\u2400").encode("utf-8"))
    except ET.ParseError as exc:
        raise HkxError("not a valid .hko options file: %s" % exc) from None
    if root.tag != "hkoptions":
        raise HkxError("not a .hko options file: the root element is <%s>" % root.tag)
    presets = []
    cur = None
    pending = None
    for obj in root.findall("hkobject"):
        cls = obj.get("class", "")
        if cls in ("hctConfigurationSetData", "hkConfigurationSetData"):
            continue
        if cls in ("hctConfigurationData", "hkConfigurationData"):
            name = _object(obj).get("configurationName", "")
            cur = Preset("%s:%s" % (base, name), description="read from %s.hko" % base)
            presets.append(cur)
        elif cls in ("hctFilterData", "hkFilterData"):
            if cur is None:
                cur = Preset(base)
                presets.append(cur)
            pending = obj.get("name")
            if not _object(obj).get("hasOptions", True):
                cur.filters.append((pending, {}))
                pending = None
        elif pending is not None and cur is not None:
            opts = _object(obj)
            if obj.get("name") == "Transform Scene" and isinstance(opts.get("matrix"), tuple) and len(opts["matrix"]) >= 3:
                cols = opts["matrix"]
                opts["matrix"] = tuple(tuple(cols[c][r] for c in range(3)) for r in range(3))
            cur.filters.append((obj.get("name") or pending, opts))
            pending = None
    for p in presets:
        if p.has("Create Skeletons") and not p.has("Transform Scene"):
            # A stack without the FBX importer's Transform Scene is a 3ds Max kit preset.
            p.container_name = HCT_CONTAINER_NAME
            p.fidelity = True
    return presets


# --------------------------------------------------------------------------- runner

_ROT = {n: i for i, n in enumerate(spline.ROTATION_NAMES)}
_SCALAR = {n: i for i, n in enumerate(spline.SCALAR_NAMES)}


def _enum(value, table):
    return table[value] if isinstance(value, str) else int(value)


def spline_options_from(opts, track_bone_names=None, base=None, float_slot_names=None):
    """SplineOptions from the Spline Compression filter options. track_bone_names gives the
    bone name of each track and float_slot_names the slot name of each float track, for
    presets that assign bone sets to palette entries.

    As in hctSplineCompressionFilter::paletteIndexFromTrackIndex, sets 1 and up are searched
    in order and the first that lists the name wins. Set 0 is the default for every name that
    no other set lists, whatever set 0 itself lists."""
    palette = []
    for p in opts.get("trackParams") or [{}]:
        d = spline.TrackCompressionParams()
        palette.append(spline.TrackCompressionParams(
            rotation_tolerance=float(p.get("rotationTolerance", d.rotation_tolerance)),
            translation_tolerance=float(p.get("translationTolerance", d.translation_tolerance)),
            scale_tolerance=float(p.get("scaleTolerance", d.scale_tolerance)),
            float_tolerance=float(p.get("floatingTolerance", d.float_tolerance)),
            rotation_degree=int(p.get("rotationDegree", 3)), translation_degree=int(p.get("translationDegree", 3)),
            scale_degree=int(p.get("scaleDegree", 3)), float_degree=int(p.get("floatingDegree", 3)),
            rotation_quantization=_enum(p.get("rotationQuantizationType", "THREECOMP40"), _ROT),
            translation_quantization=_enum(p.get("translationQuantizationType", "BITS16"), _SCALAR),
            scale_quantization=_enum(p.get("scaleQuantizationType", "BITS16"), _SCALAR),
            float_quantization=_enum(p.get("floatQuantizationType", "BITS16"), _SCALAR)))
    ap = opts.get("animationParams") or {}
    o = base or spline.SplineOptions()
    o = spline.SplineOptions(palette=palette, max_frames_per_block=int(ap.get("maxFramesPerBlock", 256)),
                             enable_sample_single_tracks=bool(ap.get("enableSampleSingleTracks", False)),
                             fit=o.fit, solver=o.solver, bound=o.bound, rounding=o.rounding, verify=o.verify,
                             continuity=o.continuity, half_frames=o.half_frames, tail_guard=o.tail_guard)
    sets = [[b for b in s.split(";") if b] for s in str(opts.get("boneSets") or "^").split("^")[1:]]
    if len(palette) > 1:
        lookup = {}
        for i, names in enumerate(sets[:len(palette)]):
            if i == 0:
                continue
            for b in names:
                lookup.setdefault(b, i)
        if track_bone_names:
            o.track_palette = [lookup.get(b, 0) for b in track_bone_names]
        if float_slot_names:
            o.float_palette = [lookup.get(b, 0) for b in float_slot_names]
    return o


@dataclass
class ExportResult:
    clip: Clip
    encoding: str
    spline_options: object
    skeleton: Skeleton
    warnings: list
    report: object = None
    data: bytes = None


def _names(text):
    return [n for n in str(text or "").split(";") if n]


def run_preset(source, preset, skeleton=None, bone_names=None, annotations=None, annotation_node="Root",
               missing_bones="error", spline_base=None, scene_in_game_axes=True):
    """Apply a filter stack. source is a Scene (full pipeline) or an Animation (the scene
    filters and Create Animations are skipped). Returns an ExportResult without file bytes.

    skeleton: the game skeleton. Its bone list is the rig file. bone_names overrides it.
    missing_bones: "error" stops when a listed bone has no node. "hct" warns and skips it
        like HCT, which shifts the index of every later bone.
    scene_in_game_axes: True (default) means the scene is already in Fallout 4's axes (Z up,
        character facing +Y, game units), as a Maya exporter delivers it. A CUSTOM Transform
        Scene filter is then skipped and a note says so. The Blender rig presets carry such a
        filter to undo their FBX importer's axes; applied to a game-axes scene it would turn a
        +Y walk into +X and lose the extracted turn. Pass False only for a scene that really
        is in that importer's axes."""
    preset = get_preset(preset)
    notes = []
    scene = source.copy() if isinstance(source, Scene) else None
    anim = source.copy() if isinstance(source, Animation) else None
    if scene is None and anim is None:
        raise EncodeError("source must be a Scene or an Animation")
    if scene is not None and annotations:
        target = annotation_node if scene.has(annotation_node) else scene.nodes[0].name
        scene.node(target).annotations = [a if isinstance(a, Annotation) else Annotation(float(a[0]), a[1]) for a in annotations]
    elif anim is not None and annotations:
        from .annotations import place
        anim = place(anim, [a if isinstance(a, Annotation) else Annotation(float(a[0]), a[1]) for a in annotations])
    work_skeleton = skeleton
    encoding, sopts = "interleaved", None
    clip_opts = {"container_name": preset.container_name, "resource_data": preset.resource_data,
                 "prune_identity_binding": False}
    prune = None
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for name, o in preset.filters:
            if name == "Transform Scene":
                if scene is not None and scene_in_game_axes and o.get("preset", "IDENTITY") == "CUSTOM":
                    notes.append("Transform Scene (CUSTOM matrix) skipped: the scene is already in game axes. "
                                 "Pass scene_in_game_axes=False to apply it")
                elif scene is not None:
                    scene = ops.transform_scene(scene, o.get("matrix") if o.get("preset", "IDENTITY") == "CUSTOM" else None,
                                                o.get("preset", "IDENTITY") if o.get("preset") != "CUSTOM" else "IDENTITY")
            elif name == "Align Scene To Node":
                if scene is not None:
                    scene = ops.align_scene_to_node(
                        scene, o.get("nodeNameStr") or "", int(o.get("keyframe", 0)), bool(o.get("invert", True)),
                        (bool(o.get("transformPositionX", True)), bool(o.get("transformPositionY", True)),
                         bool(o.get("transformPositionZ", True))), bool(o.get("transformRotation", True)),
                        bool(o.get("transformScale", True)))
            elif name == "Add Root To Skeleton":
                if scene is not None:
                    scene = ops.add_root_to_skeleton(scene, o.get("rootName", "Root"), o.get("currentRoot", ""),
                                                     _names(o.get("bonesToAverage")), o.get("upAxis", "Z"),
                                                     bool(o.get("includeRotationAboutUp", False)))
            elif name == "Create Skeletons":
                if scene is None:
                    continue
                names = list(bone_names) if bone_names else (list(skeleton.bones) if skeleton else _names(o.get("rigNodes")))
                if not names:
                    raise EncodeError("Create Skeletons needs a bone list: pass skeleton= or bone_names= "
                                      "(the preset's rig file %r is not read)" % o.get("rigFile"))
                missing = [n for n in names if not scene.has(n)]
                if missing and missing_bones != "hct":
                    raise EncodeError("the scene lacks %d listed bone(s): %s. HCT would skip them and shift every "
                                      "later track; pass missing_bones='hct' to do the same"
                                      % (len(missing), ", ".join(missing[:8])))
                made, _ = ops.create_skeleton(
                    scene, names, o.get("skeletonName") or "Root", bool(o.get("useOrderInFile", False)),
                    bool(o.get("substringMatch", False)), _names(o.get("floatSlots")), bool(o.get("moveToOrigin", False)),
                    use_root_bone_name=bool(o.get("useRootBoneNameAsSkeletonName", True)))
                work_skeleton = made
            elif name == "Create Animations":
                if scene is None:
                    continue
                if work_skeleton is None:
                    raise EncodeError("Create Animations needs a skeleton (no Create Skeletons filter ran)")
                partial = _names(o.get("partialAnimationNodes")) if o.get("manual") else None
                sub = (int(o.get("subAnimationStartFrame", 0)), int(o.get("subAnimationEndFrame", 0))) if o.get("subAnimation") else None
                anim = ops.create_animation(
                    scene, work_skeleton, partial,
                    (bool(o.get("moveToOriginX", False)), bool(o.get("moveToOriginY", False)), bool(o.get("moveToOriginZ", False))),
                    bool(o.get("nameAnimationTracks", True)), sub, _names(o.get("floatTracks")))
            elif anim is None and name not in IGNORED_FILTERS and name not in ("Prune Types", "Write to Platform"):
                raise EncodeError("filter %r needs an animation; put Create Animations before it" % name)
            elif name == "Rotate Animation":
                anim = ops.rotate_animation(anim, o.get("worldUp", "AXIS_Z"), o.get("rootForward", "AXIS_Y"),
                                            o.get("alignmentAxis", "AXIS_X"), str(o.get("forwardMethod", "METHOD_ROOT_FORWARD")),
                                            int(o.get("firstFrame", 0)), int(o.get("secondFrame", 1)))
            elif name == "Extract Motion":
                if str(o.get("type", "MET_DEFAULT")) != "MET_DEFAULT":
                    raise EncodeError("Extract Motion type %s is not implemented; Fallout 4 uses MET_DEFAULT" % o.get("type"))
                if o.get("alternateReferenceFrame"):
                    raise EncodeError("Extract Motion from an alternate node needs ops.extract_motion(reference_track=...)")
                anim = ops.extract_motion(
                    anim, bool(o.get("allowFrontBack", True)), bool(o.get("allowRightLeft", False)),
                    bool(o.get("allowUpDown", False)), bool(o.get("allowTurning", False)), bool(o.get("ignoreFrontBack", False)),
                    bool(o.get("ignoreRightLeft", False)), bool(o.get("ignoreUpDown", False)), int(o.get("numSamples", -1)),
                    o.get("upAxis", "AXIS_Z"), o.get("forwardAxis", "AXIS_X"))
            elif name == "Create Additive Animations":
                anim = ops.create_additive(anim, str(o.get("basePose", "FIRST_FRAME")), work_skeleton)
            elif name == "Loop Animations":
                anim = ops.loop_animation(anim, int(o.get("numFrames", 1)))
            elif name == "Create Partitioned Animations":
                anim = ops.create_partitioned_animation(anim, work_skeleton, _names(o.get("partitionNames")))
            elif name == "Spline Compression":
                tb = None
                if work_skeleton is not None:
                    tb = [work_skeleton.bones[b] if 0 <= b < len(work_skeleton.bones) else "" for b in anim.track_to_bone]
                fs = None
                if work_skeleton is not None and anim.num_float_tracks:
                    fs = [work_skeleton.float_slots[i] if 0 <= i < len(work_skeleton.float_slots) else ""
                          for i in anim.float_to_slot]
                sopts = spline_options_from(o, tb, spline_base, fs)
                encoding = "spline"
            elif name in ("Quantized Compression", "Predictive Compression"):
                raise EncodeError("%s is out of scope: Fallout 4 ships no such animation" % name)
            elif name == "Prune Types":
                prune = o
            elif name == "Write to Platform":
                if o.get("tagfile") or o.get("xmlFormat") or str(o.get("preset", "MSVC_AMD64")) != "MSVC_AMD64":
                    raise EncodeError("Write to Platform target %s (tagfile=%s, xml=%s) is out of scope; "
                                      "Fallout 4 loads MSVC_AMD64 binary packfiles"
                                      % (o.get("preset"), o.get("tagfile"), o.get("xmlFormat")))
            elif name in IGNORED_FILTERS:
                notes.append("filter %r does not affect an animation file and was skipped" % name)
            else:
                notes.append("filter %r is not implemented and was skipped" % name)
        notes += [str(w.message) for w in caught]
    if anim is None:
        raise EncodeError("the preset has no Create Animations filter, so there is nothing to write")
    clip = Clip(animation=anim, **clip_opts)
    if prune is not None:
        clip = ops.prune_types(clip, bool(prune.get("pruneIdentityBindingIndices")), bool(prune.get("pruneAnimationTracks")),
                               bool(prune.get("pruneAnnotations")), bool(prune.get("pruneResourceData")),
                               _names(prune.get("customClasses")))
        clip.resource_data = preset.resource_data and not prune.get("pruneResourceData")
    return ExportResult(clip, encoding, sopts, work_skeleton, notes)


def export_clip(source, skeleton=None, preset="Vanilla3rdPerson", annotations=None, root_motion_options=None,
                sync_offset=None, fps=30.0, encoding=None, spline_options=None, bone_names=None,
                missing_bones="error", container_name=None, resource_data=None, full_result=False,
                annotation_times=None, scene_in_game_axes=True):
    """Run a preset on sampled joints and return the .hkx bytes.

    source: a Scene, an Animation, or frames[f][bone] = (T, R, S) local transforms in skeleton
        bone order (then ``skeleton`` is required and gives the hierarchy).
    preset: a name from preset_names(), or a Preset (for example from load_hko).
    annotations: (seconds, text) pairs or Annotation objects for the Root track.
    root_motion_options: dict of Extract Motion options (HCT names such as allowTurning,
        forwardAxis, numSamples) that override the preset's; False removes motion extraction;
        a dict adds the filter when the preset has none.
    sync_offset: the rigid transform of a paired clip's "SyncAnimOffset": a 4x4 as rows in the
        column-vector convention (translation in column 3), or a flat list of 16 numbers in
        Maya's row-vector order (translation in elements 12 to 14). See
        api.sync_offset_from_matrix. Scale or shear raises EncodeError. Adds the "Resource Data"
        and "SyncAnimOffset" variants.
    annotation_times: "clamp" (default, as HCT), "keep" or "error" for annotation times outside
        [0, duration].
    scene_in_game_axes: see run_preset. True skips a preset's CUSTOM Transform Scene filter.
    encoding: "spline", "lossless" or "interleaved" to override what the preset implies.
    spline_options: a SplineOptions whose encoder switches (fit, solver, bound, rounding,
        verify) are used with the preset's tolerances and types.
    full_result: return the ExportResult (clip, report, warnings, bytes) instead of bytes."""
    p = get_preset(preset)
    if root_motion_options is False:
        p = Preset(p.name, [(n, o) for n, o in p.filters if n != "Extract Motion"], p.container_name, p.resource_data,
                   p.description, p.fidelity)
    elif root_motion_options:
        if p.has("Extract Motion"):
            p = p.replace_options("Extract Motion", **root_motion_options)
        else:
            stack = list(p.filters)
            at = next((i for i, (n, _) in enumerate(stack) if n in ("Create Additive Animations", "Spline Compression",
                                                                     "Prune Types", "Write to Platform")), len(stack))
            opts = dict(_motion(False, "AXIS_Y", -1)[1])
            opts.update(root_motion_options)
            stack.insert(at, ("Extract Motion", opts))
            p = Preset(p.name, stack, p.container_name, p.resource_data, p.description, p.fidelity)
    if not isinstance(source, (Scene, Animation)):
        if skeleton is None:
            raise EncodeError("frames need a skeleton for the bone hierarchy")
        if not source or len(source[0]) != len(skeleton.bones):
            raise EncodeError("each frame needs one transform per skeleton bone (%d), got %d"
                              % (len(skeleton.bones), len(source[0]) if source else 0))
        source = Scene.from_frames(source, skeleton, fps)
    if spline_options is None and p.fidelity:
        spline_options = spline.SplineOptions.havok()
    res = run_preset(source, p, skeleton, bone_names, annotations, missing_bones=missing_bones,
                     spline_base=spline_options, scene_in_game_axes=scene_in_game_axes)
    if encoding is not None:
        res.encoding = encoding
        if encoding == "spline" and res.spline_options is None:
            res.spline_options = spline_options or spline.SplineOptions()
    if container_name is not None:
        res.clip.container_name = container_name
    if resource_data is not None:
        res.clip.resource_data = resource_data
    if sync_offset is not None:
        res.clip.sync_offset = sync_offset_from_matrix(sync_offset)
        res.clip.resource_data = True
    hkx, res.report = build_file(res.clip, res.encoding, res.spline_options, annotation_times=annotation_times)
    if res.report is not None:
        res.warnings += res.report.summary()
    res.data = write_file(hkx)
    return res if full_result else res.data
