"""The "Fallout 4" export process of HaxGameExporter: settings and the two entry points.

ExportProcess_Fallout4.py is a thin file that the exporter re-executes on every export.
The work is here, in a module that stays loaded:

    clip_step(context)        called per clip inside the export loop (needs the hook patch).
                              Samples the character's own live game joints while the clip's
                              layers and time unit are set, and parks the result in _pending.
                              The exporter's temporary duplicates (sequence group, namespace-free
                              copy) are never sampled; a sequence is rebuilt from the live rig.
    process_files(fbx_paths)  called once after the loop. Turns each parked clip into an HKX:
                              weapon IK targets, align, root motion, additive, partial tracks,
                              annotations from timeline bookmarks, validation, write, verify.

Settings live in the scene, as one JSON string attribute on the exporter's settings node.
Errors stop a clip from being written; warnings are written to the log and the summary.
"""
import json
import math
import os
import re
import sys
import time
import traceback

import maya.cmds as cmds
import maya.mel as mel

from . import annotations as annmod
from . import clip as clipmod
from . import hkx_backend
from . import import_record
from . import motion
from . import qsmath as qm
from . import sampling
from . import scene as scenemod
from . import skeleton_data
from . import verify

PROCESS_ID = "fallout4"
PROCESS_NAME = "Fallout 4"
SETTINGS_NODE = "haxExportProcessSettings"
SETTINGS_ATTR = "fallout4ProcessSettings"
EXPORTER_DATA_NODE = "haxGameExporterData"
SEQUENCE_ROOT_KEY = "continuousRoot"          # HaxGameExporter.SEQUENCE_ROOT_KEY
SEQUENCE_SIDECAR_SUFFIX = ".sequence.json"
PRESETS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "export_presets.json")

# fo4_game_space in the base scene and rig: rotate (-90, 180, 0), xyz order, no translation, scale 1.
# It turns game axes (Z up, the character facing +Y) into Maya's Y up world. A paired clip's
# offset is the Root joint's Maya world matrix taken back through this rotation.
GAME_SPACE_REST_ROTATE = (-90.0, 180.0, 0.0)

DEFAULT_SETTINGS = {
    # "auto" values are resolved per clip from the import metadata (see resolve_settings), and
    # for a newly authored clip from newClipDefaults (the preset's) or NEW_CLIP_DEFAULTS.
    "skeleton": "auto",                 # "auto", "3rd", "1st" (the rig decides human or power armor)
    "animationKind": "auto",            # "auto", "normal", "additive_first_frame", "additive_reference_pose",
                                        # "additive_keyed" (the scene holds deltas, blend hint 2),
                                        # "additive_deprecated_keyed" (deltas in parent space, blend hint 1)
    "newClipDefaults": {},
    "preset": "vanilla_3rd",
    "compression": "spline",            # "spline", "lossless", "interleaved" (uncompressed, for debugging)
    "rotationQuantization": "auto",     # "auto": the imported clip's (a kit clip keeps THREECOMP40), else newClipDefaults
    "translationTolerance": 0.001,
    "rotationTolerance": 0.00001,
    "scaleTolerance": 0.001,
    "degree": 3,
    "maxFramesPerBlock": 256,
    "splineFit": "havok",               # "havok" (tolerance driven), "linear" (one knot per frame)
    "splineFaithful": False,            # Havok's own error accounting, no enforcement
    "identityBinding": "auto",          # "auto", "keep", "prune"
    "containerName": "auto",            # "auto" or a name
    "resourceData": "auto",             # "auto", True, False
    "alignToRoot": True,                # Root identity on the first frame: no vanilla clip keeps an offset there
    "alignZ": True,                     # also remove the height (the Blender and kit presets do)
    "moveToOrigin": False,              # Move To Origin X, Y, Z on the Root track (after the alignment)
    "rootMotion": "auto",               # "auto", "off", "extract", "zero"
    "upAxis": "Z",
    "forwardAxis": "Y",
    "allowFrontBack": True,
    "allowRightLeft": True,
    "allowUpDown": True,
    "allowTurning": True,
    "numSamples": -1,                   # -1 one per frame, else a count of 2 or more
    "motionSource": "root",             # "root", "com"
    "pairedClip": "auto",               # "auto": an imported paired clip keeps its SyncAnimOffset (untouched: byte for byte;
                                        # edited: moved with the clip's Root on the first frame); "on" (or True): from the
                                        # scene, Root's world matrix on the first frame; "off" (or False): none
    "bakeWeaponIKTargetL": "off",       # "off", "on": opt in per clip, never by default
    "bakeWeaponIKTargetLMirror": "off",
    "embedAnnotations": True,
    "writeBoneNames": False,            # each track's bone name into the clip (hkaAnnotationTrack.trackName), full and
                                        # partial clips. The game does not read it; Open Animation Replacer's planned
                                        # dynamic bones use it to match tracks to bones by name
    "annotationTimeOffset": "auto",     # "auto", or seconds added to each event time; HCT adds 1e-5
    "partialExport": "auto",            # "auto", True (only partialBones), False (every bone)
    "partialBones": [],                 # HKX bone names
    "outputMode": "beside_fbx",         # "beside_fbx", "folder"
    "outputFolder": "",
    "askBeforeReplacing": True,         # folder mode: ask before replacing an HKX from an earlier export
    "keepFbx": True,
    "verifyAfterExport": True,
    "verifyWithPreviewer": False,
    "previewerScript": "",              # tools\\verify_hkx.ps1 of the project; empty: FO4_PREVIEWER_SCRIPT, else no check
    "missingBones": "rest",             # "rest", "error"
    "lockRestTranslations": True,       # joints with fo4AllowTranslate off get an exact constant translation
    "lockedTranslationSource": "hkx_reference",   # "hkx_reference", "nif_rest"
    "showSummaryDialog": True,
}
RETIRED_SETTINGS = ("samplerMode",)

# Clips sampled by clip_step, waiting for process_files. Keyed by the normalised FBX path.
_pending = {}
_last_results = []


# --------------------------------------------------------------------------- logging

def log(message):
    """Print, and also write to the exporter's own log file when the exporter module is loaded."""
    text = "[Fallout 4 Export] " + str(message)
    main = sys.modules.get("HaxGameExporter")
    fn = getattr(main, "log_message", None) if main else None
    if fn:
        try:
            fn(text)
            return
        except Exception:
            pass
    print(text)


def warn(log_fn, message):
    """A warning goes to the export log and, when Maya is there, to the script editor as a warning."""
    log_fn("  WARNING: " + message)
    try:
        cmds.warning("[Fallout 4 Export] " + message)
    except Exception:
        pass


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def new_report():
    return {"errors": [], "warnings": [], "notes": []}


# --------------------------------------------------------------------------- settings

def _settings_node():
    if not cmds.objExists(SETTINGS_NODE):
        cmds.createNode("script", name=SETTINGS_NODE, skipSelect=True)
    return SETTINGS_NODE


def load_settings():
    out = dict(DEFAULT_SETTINGS)
    try:
        if cmds.objExists(SETTINGS_NODE) and cmds.attributeQuery(SETTINGS_ATTR, node=SETTINGS_NODE, exists=True):
            text = cmds.getAttr(SETTINGS_NODE + "." + SETTINGS_ATTR)
            if text:
                out.update(json.loads(text))
    except Exception as e:
        log("Error loading settings: %s" % e)
    for k in RETIRED_SETTINGS:
        out.pop(k, None)
    return out


HAX_PRESET_LINKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "hax_preset_links.json")


def hax_preset_name():
    """The preset chosen in the Hax Game Exporter's own Preset list for this scene ("" for none)."""
    try:
        if cmds.objExists(EXPORTER_DATA_NODE) and cmds.attributeQuery("currentPreset", node=EXPORTER_DATA_NODE, exists=True):
            name = cmds.getAttr(EXPORTER_DATA_NODE + ".currentPreset") or ""
            return "" if name == "<None>" else name
    except Exception:
        pass
    return ""


def hax_preset_link(name=None):
    """What a Hax Game Exporter preset also sets in the Fallout 4 settings (data\\hax_preset_links.json, by preset name):
    {"settings": {...}, "says": text}, or None for a preset without a link."""
    name = hax_preset_name() if name is None else name
    if not name:
        return None
    try:
        with open(HAX_PRESET_LINKS, "r", encoding="utf-8") as fh:
            return (json.load(fh).get("links") or {}).get(name)
    except Exception:
        return None


def export_settings_now(log_fn=None):
    """The Fallout 4 settings an export uses: the scene's (load_settings), with the settings a linked Hax Game Exporter
    preset names laid over them (the paired presets). The settings dialog keeps showing the scene's own."""
    settings = load_settings()
    link = hax_preset_link()
    if link and link.get("settings"):
        settings.update(link["settings"])
        (log_fn or log)("Exporter preset \"%s\": %s (%s)." % (hax_preset_name(), link.get("says") or "Fallout 4 settings set",
                                                            ", ".join("%s=%s" % kv for kv in sorted(link["settings"].items()))))
    return settings


def save_settings(settings):
    try:
        node = _settings_node()
        if not cmds.attributeQuery(SETTINGS_ATTR, node=node, exists=True):
            cmds.addAttr(node, longName=SETTINGS_ATTR, dataType="string")
        clean = {k: v for k, v in settings.items() if k not in RETIRED_SETTINGS}
        cmds.setAttr(node + "." + SETTINGS_ATTR, json.dumps(clean, sort_keys=True), type="string")
        return True
    except Exception as e:
        log("Error saving settings: %s" % e)
        return False


def load_presets():
    try:
        with open(PRESETS_FILE, "r") as fh:
            return json.load(fh).get("presets", {})
    except Exception as e:
        log("Could not read %s: %s" % (PRESETS_FILE, e))
        return {}


def apply_preset(settings, preset_id):
    """Return settings with the preset's fields laid over them."""
    out = dict(settings)
    preset = load_presets().get(preset_id)
    if preset:
        out.update(preset.get("settings", {}))
        out["preset"] = preset_id
        # The preset's rotation quantization is what a new clip gets; an imported clip keeps its own (auto).
        q = out.get("rotationQuantization")
        if q and q != "auto":
            defaults = dict(out.get("newClipDefaults") or {})
            defaults["rotationQuantization"] = q
            out["newClipDefaults"] = defaults
            out["rotationQuantization"] = "auto"
    return out


def exporter_settings(problems=None):
    """The exporter's own exportSettings dict from its data node, or {} when the scene has none.

    Text that is not a JSON object also gives {}, and is reported: a line goes to the log, and with a
    list as problems the same line is added to it (exporter_option_errors refuses the export then,
    because it cannot see whether Move To Origin or Rotation Offset is on)."""
    try:
        if not (cmds.objExists(EXPORTER_DATA_NODE) and cmds.attributeQuery("exportSettings", node=EXPORTER_DATA_NODE, exists=True)):
            return {}
        raw = cmds.getAttr(EXPORTER_DATA_NODE + ".exportSettings") or "{}"
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("it holds a %s, not an object" % type(data).__name__)
        return data
    except Exception as exc:
        line = ("The Hax Game Exporter's settings on %s.exportSettings could not be read (%s: %s). Open the exporter and save its "
                "settings again (or delete the attribute to start from its defaults)." % (EXPORTER_DATA_NODE, type(exc).__name__, exc))
        log("  WARNING: " + line)
        if problems is not None:
            problems.append(line)
    return {}


def exporter_bake_from_constraints_is_on():
    """True if the exporter's own Bake from Constraints option is ticked in this scene."""
    return bool(exporter_settings().get("bakeFromConstraints"))


def exporter_option_errors(context=None):
    """Messages for exporter options the Fallout 4 process refuses (Move To Origin, Rotation Offset).

    Both put an additive layer on the game Root before the FBX is written. The Fallout 4
    process samples the scene while that layer is live, and the result is wrong: up to 43.8
    units and 26 degrees with Move To Origin, 112.9 degrees with a rotation offset of 90, and
    on Main the offset tilts the character (audit A4, defect 4). The FO4 settings do the same
    jobs on the game data instead. Settings that cannot be read are refused too, unless the
    context states both options, because the check cannot be made.
    """
    ctx = context or {}
    problems = []
    ex = exporter_settings(problems)
    out = []
    if problems and not ("move_to_origin" in ctx and "rotation_offset" in ctx):
        out.append(problems[0] + " The Fallout 4 process refuses the export until then: it cannot see whether 'Move To "
                                 "Origin' or 'Rotation Offset' is on.")
    mto = ctx.get("move_to_origin") if "move_to_origin" in ctx else ex.get("moveToOrigin")
    rot = ctx.get("rotation_offset") if "rotation_offset" in ctx else bool((ex.get("rotationOffset") or {}).get("enabled"))
    if mto:
        out.append("The exporter's 'Move To Origin' is ticked. The Fallout 4 process refuses it: it adds a layer on the game "
                   "Root and the HKX would come out wrong. Untick it in the exporter and use 'Align to Root at the first "
                   "frame' (and, if you want it, 'Move to origin') in the Fallout 4 settings.")
    if rot:
        out.append("The exporter's 'Rotation Offset' is on. The Fallout 4 process refuses it: it rotates the game Root in "
                   "Maya axes and the HKX would come out wrong. Turn it off in the exporter. 'Align to Root at the first "
                   "frame' in the Fallout 4 settings removes the character's facing, and the root motion axes set the "
                   "forward direction.")
    return out


def write_options(settings):
    """Backend write options from the process settings."""
    deg = int(settings.get("degree", 3))
    if any(settings.get(k) == "auto" for k in AUTO_KEYS):
        fallback = dict(NEW_CLIP_DEFAULTS)
        fallback.update(settings.get("newClipDefaults") or {})
        settings = dict(settings)
        for k in AUTO_KEYS:
            if settings.get(k) == "auto":
                settings[k] = fallback[k]
    return {
        "compression": settings["compression"],
        "rotation_quantization": settings["rotationQuantization"],
        "translation_tolerance": float(settings["translationTolerance"]),
        "rotation_tolerance": float(settings["rotationTolerance"]),
        "scale_tolerance": float(settings["scaleTolerance"]),
        "translation_degree": deg, "rotation_degree": deg, "scale_degree": deg,
        "max_frames_per_block": int(settings["maxFramesPerBlock"]),
        "identity_binding": settings["identityBinding"],
        "container_name": settings["containerName"],
        "resource_data": bool(settings["resourceData"]),
        "track_names": bool(settings.get("writeBoneNames")),
        "spline_fit": settings.get("splineFit") or None,
        "spline_faithful": bool(settings.get("splineFaithful")),
    }


# --------------------------------------------------------------------------- which character

def _short(path):
    return path.split("|")[-1]


def resolve_character(context, settings=None):
    """Work out the character to sample for one clip. Returns (namespace or None, exclude list, notes).

    The exporter may hand over a temporary duplicate as its root: a copy under
    haxSequenceExport_GRP for a sequence, or a namespace-free copy for Remove Namespaces.
    Those are excluded. The namespace comes from, in order: the exporter's Namespace menu,
    the root the exporter started from (context "original_root", or the root itself when it
    is not a copy), the copy's own name, then the only character in the scene. With a copy
    around and several characters, there is no safe answer and this raises. None is returned
    only when nothing above applies and no copy is involved; the sampler then uses the only
    character or the selection, and raises when neither decides.
    """
    ctx = context or {}
    notes = []
    exclude = []
    remove_ns = ctx.get("remove_namespaces")
    if remove_ns is None:
        remove_ns = bool(exporter_settings().get("removeNamespaces"))
    root = ctx.get("root")
    root_long = (cmds.ls(root, long=True) or [None])[0] if root and cmds.objExists(root) else None
    original = ctx.get("original_root")
    original_long = (cmds.ls(original, long=True) or [None])[0] if original and cmds.objExists(original) else None
    temp_root = None
    if root_long and scenemod.is_temporary(root_long):
        temp_root = root_long
    elif root_long and original_long and root_long != original_long:
        temp_root = root_long
    elif root_long and remove_ns and ":" not in _short(root_long):
        twins = [n for n in (cmds.ls(_short(root_long), recursive=True, long=True) or [])
                 if not scenemod.is_temporary(n) and ":" in _short(n)]      # the same name in any namespace, any depth
        if twins:
            temp_root = root_long
            if not original_long and len(set(scenemod.namespace_of(t) for t in twins)) == 1:
                original_long = twins[0]
    if temp_root:
        exclude.append(temp_root)
        notes.append("The exporter exported a temporary copy (%s). The Fallout 4 process samples the character's own "
                     "joints instead." % _short(temp_root))
    menu = ctx.get("namespace")
    if menu:
        return menu, exclude, notes
    if original_long and not scenemod.is_temporary(original_long):
        return scenemod.namespace_of(original_long), exclude, notes
    if root_long and not temp_root:
        return scenemod.namespace_of(root_long), exclude, notes
    if temp_root and ":" in _short(temp_root):
        return scenemod.namespace_of(temp_root), exclude, notes
    characters = scenemod.rig_namespaces()
    if len(characters) == 1:
        return characters[0], exclude, notes
    if temp_root and len(characters) > 1:
        raise RuntimeError("The scene holds %d characters (%s) and the exporter handed over a temporary copy, so the "
                           "Fallout 4 process cannot tell which character this clip belongs to. Pick the namespace in "
                           "the exporter's Namespace menu, or install the current hook patch (hax_fo4/patches)."
                           % (len(characters), ", ".join(repr(c) for c in characters)))
    return None, exclude, notes


# --------------------------------------------------------------------------- per clip step

def _read_sidecar(fbx_path):
    path = os.path.splitext(fbx_path)[0] + SEQUENCE_SIDECAR_SUFFIX
    if not os.path.exists(path):
        return None
    with open(path, "r") as fh:
        return json.load(fh).get("segments") or None


def _sample_kwargs(settings, namespace, exclude):
    return {"namespace": namespace, "exclude": exclude, "strict_namespace": namespace is not None,
            "skeleton": settings["skeleton"], "missing": settings["missingBones"], "log": log,
            "lock_translation": settings.get("lockRestTranslations", True),
            "lock_source": settings.get("lockedTranslationSource", "hkx_reference"), "fix_offsets": True}


def compose_sequence(parts, segments, continuous):
    """One clip from per range samples of a sequence, with the root carried across the seams as
    HaxGameExporter._build_sequence_export does (see motion.sequence_root_offsets)."""
    import maya.api.OpenMaya as om
    out = clipmod.copy_clip(parts[0])
    out["frames"] = [list(r) for p in parts for r in p["frames"]]
    root_world = [list(m) for p in parts for m in p["scene"]["root_world"]]
    space_world = [list(m) for p in parts for m in p["scene"]["space_world"]]
    # The seams use Root without each member's master placement (exporter.remove_master_placement), when it was taken out.
    seam_world = [list(m) for p in parts for m in (p["scene"].get("root_world_no_master") or p["scene"]["root_world"])]
    offsets = motion.sequence_root_offsets([m[12:15] for m in seam_world], segments, continuous)
    worst = 0.0
    for f, off in enumerate(offsets):
        if off == (0.0, 0.0, 0.0):
            continue
        local = om.MVector(*off) * om.MMatrix(space_world[f]).inverse()
        T, R, S = out["frames"][f][0]
        out["frames"][f][0] = ((T[0] + local.x, T[1] + local.y, T[2] + local.z), R, S)
        root_world[f][12:15] = [root_world[f][12 + i] + off[i] for i in range(3)]
        worst = max(worst, qm.v_len(off))
    out["duration"] = (len(out["frames"]) - 1) / float(out["fps"])
    out["scene"] = {"times": [t for p in parts for t in p["scene"]["times"]], "root_world": root_world, "space_world": space_world}
    out["source"]["frames"] = len(out["frames"])
    out["source"]["sequence"] = {"segments": [list(s) for s in segments], "continuous_root": bool(continuous),
                                 "largest_root_shift": worst}
    clipmod.make_quaternions_continuous(out)
    return out


def _compare_copy_with_live(copy_root, gs, clip, sample_index, copy_time, skip_root):
    """Worst difference between the exporter's temporary copy and the sampled live joints, or None."""
    import maya.api.OpenMaya as om
    copies = {}
    for j in scenemod.skeleton_joints(cmds.listRelatives(copy_root, allDescendents=True, type="joint", fullPath=True) or []):
        if cmds.attributeQuery(scenemod.INDEX_ATTR, node=j, exists=True):
            i = int(cmds.getAttr(j + "." + scenemod.INDEX_ATTR))
            if i >= 0:
                copies.setdefault(i, j)
    if cmds.nodeType(copy_root) == "joint" and cmds.attributeQuery(scenemod.INDEX_ATTR, node=copy_root, exists=True):
        copies.setdefault(int(cmds.getAttr(copy_root + "." + scenemod.INDEX_ATTR)), cmds.ls(copy_root, long=True)[0])
    if not copies:
        return None
    nodes = list(copies.values()) + [gs.game_space]
    mats = sampling.world_matrices(nodes, copy_time)
    skel = skeleton_data.get(gs.kind)
    world = {i: om.MMatrix(mats[j]) for i, j in copies.items() if i < len(skel)}
    locals_ = sampling.hkx_locals_from_world(world, om.MMatrix(mats[gs.game_space]), skel)
    row = clip["frames"][sample_index]
    wt = wr = 0.0
    bone = ""
    for i, m in locals_.items():
        if skip_root and i == 0:
            continue
        (T, R, _S), _ = sampling._decompose(m)
        dt = qm.v_len(qm.v_sub(T, row[i][0])) if not scenemod.is_translation_locked(gs.joints.get(i, "")) else 0.0
        dr = qm.q_angle_deg(R, row[i][1])
        if dt > wt or dr > wr:
            bone = skel.bones[i]
        wt, wr = max(wt, dt), max(wr, dr)
    return wt, wr, bone


def _check_indices(n):
    """First, middle and last frame of a range (fewer when the range is shorter)."""
    return sorted(set([0, n // 2, n - 1])) if n > 0 else []


def clip_step(context):
    """Sample the character for one clip. Called by the exporter inside its clip loop."""
    path = context.get("fbx_path", "")
    try:
        entry = sample_for_context(context)
        try:
            entry["fbx_mtime"] = os.path.getmtime(path)
        except OSError:
            entry["fbx_mtime"] = None
        _pending[_key(path)] = entry
        return True
    except Exception as e:
        log("ERROR sampling %s: %s" % (os.path.basename(path), e))
        log(traceback.format_exc())
        _pending[_key(path)] = {"error": str(e), "context": dict(context), "fbx_mtime": None, "stamp": time.time()}
        return False


def sample_for_context(context, settings=None):
    """The sampling half of clip_step, without touching _pending. Returns the entry dict. A refusal leaves the scene's
    modified flag as it was before the export (audit A13 item 5: sampling moves the time slider, which flagged an
    unmodified scene as modified even when nothing was written)."""
    try:
        was_modified = bool(cmds.file(query=True, modified=True))
    except Exception:
        was_modified = True
    from . import session
    try:
        with session.busy("export"):        # an installer started now waits (maya_fo4.session)
            entry = _sample_for_context(context, settings)
    except Exception:
        _restore_modified(was_modified)
        raise
    # export_one restores the flag too when it refuses after sampling (audit A14: a refusal raised in export_one, after a
    # successful sampling, left an unmodified scene flagged modified).
    if isinstance(entry, dict) and isinstance(entry.get("context"), dict):
        entry["context"]["_scene_was_modified"] = was_modified
    return entry


def _restore_modified(was_modified):
    """Put the scene's modified flag back to unmodified when it was unmodified before the export."""
    if was_modified is False:
        try:
            cmds.file(modified=False)
        except Exception:
            pass


def _sample_for_context(context, settings=None):
    settings = settings or export_settings_now(lambda m: None)
    path = context.get("fbx_path", "")
    refused = exporter_option_errors(context)
    if refused:
        raise RuntimeError(" ".join(refused))
    namespace, exclude, notes = resolve_character(context, settings)
    for n in notes:
        log("  " + n)
    kw = _sample_kwargs(settings, namespace, exclude)
    gs = scenemod.find_game_skeleton(namespace=namespace, kind=settings["skeleton"], exclude=exclude,
                                     strict_namespace=namespace is not None)
    is_seq = bool(context.get("is_sequence"))
    # Which import record describes the keys in this range (import_record.match): checked against the
    # keys themselves, not only the range, and followed when the keys moved or the time unit changed.
    records = import_record.load_records(gs.joint_for(0))
    for w in import_record.LAST_WARNINGS:
        warn(log, "Damaged import record: " + w)
    fps_now = sampling.scene_fps()
    if is_seq:
        match = {"state": "none", "record": None, "shift": 0.0, "same_range": False, "compare": None, "range": None,
                 "others": [], "records": len(records),
                 "message": "sequence clip: import records are not applied to a sequence"}
    else:
        match = import_record.match(records, gs.namespace, float(context.get("start", 0)), float(context.get("end", 0)), fps_now)
    rec = match["record"] if match["state"] in ("untouched", "edited") else None
    if settings["skeleton"] == "auto":
        want = (rec or {}).get("skeleton")
        if want in skeleton_data.KINDS and skeleton_data.kind_for(gs.family, want) != gs.kind:
            gs = scenemod.find_game_skeleton(namespace=gs.namespace, kind=want, exclude=exclude, strict_namespace=True)
            log("  Skeleton %s, from the imported clip's metadata" % gs.kind)
    kw["game_skeleton"] = gs
    mism = scenemod.rig_info_joint_mismatches(gs)
    if mism:
        raise RuntimeError("The joints found for %r are not the ones its fo4RigInfo names (bone %d: %s instead of %s). "
                           "Refusing to export from them." % (gs.namespace, mism[0][0], mism[0][1], mism[0][2]))
    if is_seq:
        segments = context.get("sequence_segments")
        if not segments:
            side = _read_sidecar(path)
            segments = [tuple(s["from"]) for s in side] if side else None
        if not segments:
            raise RuntimeError("sequence clip without member ranges: neither the hook nor the sidecar file "
                               "(%s) gave them" % (os.path.splitext(os.path.basename(path))[0] + SEQUENCE_SIDECAR_SUFFIX))
        segments = [(int(round(s)), int(round(e))) for s, e in segments]
        continuous = context.get("continuous_root")
        if continuous is None:
            continuous = (context.get("clip") or {}).get(SEQUENCE_ROOT_KEY, True)
        parts = []
        for s, e in segments:
            if e - s < 1:
                # A one frame member: sample it with the next frame and keep the first row.
                part = sampling.sample_clip(s, s + 1, **kw)
                part["frames"] = part["frames"][:1]
                for k in ("times", "root_world", "space_world"):
                    part["scene"][k] = part["scene"][k][:1]
            else:
                part = sampling.sample_clip(s, e, **kw)
            parts.append(part)
        checks = [(p, i, p["scene"]["times"][i]) for p in parts for i in _check_indices(len(p["frames"]))]
        # Each member is in the master's frame at its own first frame (audit A12 N6): a master moved or turned between
        # members (to place each one) does not become a jump; with "continuous root" the members then join end to start.
        parts = [remove_master_placement(p, gs) for p in parts]
        clip = compose_sequence(parts, segments, bool(continuous))
        clip["source"]["master_removed_per_member"] = True
        log("  Sequence of %d ranges (%s) sampled from the live rig, continuous root %s, largest root shift %.4f units"
            % (len(segments), ", ".join("%d-%d" % s for s in segments), "on" if continuous else "off",
               clip["source"]["sequence"]["largest_root_shift"]))
    else:
        times = record_sample_times(rec, match, fps_now)
        if times:
            clip = sampling.sample_clip(times=times[0], fps=times[1], **kw)
            log("  Sampled at the imported clip's own rate: %d frames at %g fps (%s)" % (len(times[0]), times[1], times[2]))
        else:
            clip = sampling.sample_clip(context["start"], context["end"], **kw)
        checks = [(clip, i, clip["scene"]["times"][i]) for i in _check_indices(len(clip["frames"]))]
    clip["source"]["import_match"] = match
    # Every bone of the skeleton kind (95 third person, 94 first person) needs its joint: a bone written at its reference
    # pose instead is a wrong clip (audit A11, defect 2: a tagged Root wrote zero root motion and 113.9 units of error).
    filled = (clip.get("source") or {}).get("filled_from_rest") or []
    # The one exception: bones the rig of this family has no joint for by design (the power armor rig has no rib helpers,
    # and the game's power armor first person skeleton lists them). They are written at their reference pose.
    by_design = [b for b in filled if b in skeleton_data.BONES_WITHOUT_JOINT.get(gs.kind, ())]
    filled = [b for b in filled if b not in by_design]
    if by_design:
        log("  %s: no joint on this rig, written at the reference pose of the %s skeleton"
            % (", ".join(by_design), skeleton_data.label(gs.kind)))
    if filled:
        skel_n = len(skeleton_data.get(gs.kind))
        raise RuntimeError("Refusing to write: the %s person skeleton has %d bones and %d of them have no joint in the scene (%s). "
                           "The clip would hold their reference pose. Check that these joints exist, carry %s, and are not "
                           "tagged %s or in the rig's ControlSet." % (skeleton_data.person(gs.kind), skel_n, len(filled),
                                                                      ", ".join(filled[:8]), scenemod.INDEX_ATTR,
                                                                      scenemod.CONTROL_JOINT_ATTR))
    # Hard guard: the sampled skeleton must equal the live game joints, found and read another way,
    # on the first, middle and last frame of every range.
    worst = (0.0, 0.0)
    for part, idx, t in checks:
        wt, wr, bone, problems = sampling.live_check(gs, part, idx, t)
        if problems:
            raise RuntimeError("Refusing to write: " + problems[0])
        worst = (max(worst[0], wt), max(worst[1], wr))
    log("  Live check on %d frames (%s): sampled skeleton equals the game joints (%.2e units, %.2e degrees)"
        % (len(checks), ", ".join("%g" % c[2] for c in checks), worst[0], worst[1]))
    # Tell the user when the exporter's own copy (and so its FBX) is wrong.
    for temp in exclude:
        try:
            if scenemod.is_temporary(temp):
                side = _read_sidecar(path)
                if side:
                    seg0 = side[0]
                    mid = (seg0["to"][1] - seg0["to"][0]) // 2
                    res = _compare_copy_with_live(temp, gs, clip, mid, seg0["to"][0] + mid, True)
                else:
                    res = None
            else:
                mid = len(clip["frames"]) // 2
                res = _compare_copy_with_live(temp, gs, clip, mid, clip["scene"]["times"][mid], False)
            if res and (res[0] > 1e-3 or res[1] > 0.01):
                warn(log, "The exporter's temporary copy differs from the rig by %.3f units and %.2f degrees (worst bone %s): "
                          "its constraints fail on the rig's locked channels. The HKX comes from the rig and is right; the FBX "
                          "the exporter wrote is not." % res)
            elif res:
                log("  The exporter's temporary copy matches the rig (%.2e units, %.2e degrees)" % (res[0], res[1]))
        except Exception as e:
            log("  Could not compare the exporter's temporary copy with the rig: %s" % e)
    clip = remove_master_placement(clip, gs)
    return {"clip": clip, "context": dict(context), "stamp": time.time()}


def remove_master_placement(clip, gs):
    """Take the rig's master placement (rig 1.4.0 Master_M: where the character stands, Root included) out of the Root
    track, for every clip kind, so the clip is in the master's own frame. The placement taken out is the master's on the
    clip's first frame, held for the whole clip: a master keyed to travel during the clip keeps that travel as root
    motion. Normal clips were already free of it after Align to Root; additive clips, which are not aligned, carried it
    into the Root delta (audit A11, defect 1: Root 50 units and 45 degrees off). clip["scene"]["root_world"] is left as
    sampled, so a paired clip's SyncAnimOffset still places the partner where its master stands. A master with a scale
    other than 1 is refused: the clip cannot hold it and the root motion would be lost."""
    import maya.api.OpenMaya as om
    from . import rig_utils
    ns = gs.namespace or ""
    # A scaled Master_M or Main (the rig locks both), or any scaled group above the character or fo4_game_space, is
    # refused for every clip, Root track or not, rig or bare skeleton (audit A11 item 7, audit A12 N2).
    problem = rig_utils.master_problem(ns)
    if problem:
        raise RuntimeError("Refusing to write: " + problem)
    if (clip.get("source") or {}).get("master_removed_per_member"):
        return clip           # a sequence: each member had its own placement removed before the members were joined
    if 0 not in clip.get("bone_indices", []) or not clip.get("frames"):
        return clip
    if rig_utils.master_control(ns) is None:
        return clip
    times = (clip.get("scene") or {}).get("times") or []
    animated = rig_utils.master_animated(ns)
    now = cmds.currentTime(query=True)
    p_end = None
    try:
        if times:
            cmds.currentTime(times[0], edit=True, update=True)
        p = rig_utils.master_placement(ns)
        if animated and len(times) > 1:
            cmds.currentTime(times[-1], edit=True, update=True)
            p_end = rig_utils.master_placement(ns)
    finally:
        cmds.currentTime(now, edit=True)
    if p_end is not None:
        # A master that moves during the clip: its travel stays in Root and becomes root motion (audit A12 N10: noted at
        # import only before).
        d = p.inverse() * p_end
        dt = om.MTransformationMatrix(d)
        tv = dt.translation(om.MSpace.kWorld)
        ang = math.degrees(2.0 * math.acos(min(1.0, abs(dt.rotation(asQuaternion=True).w))))
        log("  The rig's master control is animated during the clip (%s): its travel from the first to the last frame, "
            "%.3f units and %.2f degrees, is written as root motion" % (", ".join(animated), tv.length(), ang))
        clip.setdefault("source", {})["master_travel"] = (tv.length(), ang)
    if rig_utils.is_identity(p):
        return clip
    scale = om.MTransformationMatrix(p).scale(om.MSpace.kWorld)
    if max(abs(s - 1.0) for s in scale) > 1e-4:
        raise RuntimeError("Refusing to write: the rig's master control (%s) has a scale of %.4f, %.4f, %.4f. An HKX holds no "
                           "scale on the character's placement (the root motion would be lost). Set its scale back to 1."
                           % (rig_utils.master_control(ns).split("|")[-1], scale[0], scale[1], scale[2]))
    g = om.MMatrix(cmds.getAttr(gs.game_space + ".worldMatrix[0]")) if gs.game_space else om.MMatrix()
    q = g * p.inverse() * g.inverse()
    out = clipmod.copy_clip(clip)
    t = out["bone_indices"].index(0)
    for f, row in enumerate(out["frames"]):
        T, R, S = row[t]
        tm = om.MTransformationMatrix()
        tm.setRotation(om.MQuaternion(*R))
        tm.setTranslation(om.MVector(*T), om.MSpace.kTransform)
        res = om.MTransformationMatrix(tm.asMatrix() * q)
        tv, rq = res.translation(om.MSpace.kTransform), res.rotation(asQuaternion=True)
        row = list(row)
        row[t] = ((tv.x, tv.y, tv.z), (rq.x, rq.y, rq.z, rq.w), S)
        out["frames"][f] = row
    clipmod.make_quaternions_continuous(out)
    # Root world with the placement taken out (W * P^-1), for joining sequence members at their seams.
    pinv = p.inverse()
    out.setdefault("scene", {})["root_world_no_master"] = [list(om.MMatrix(m) * pinv) for m in (out["scene"].get("root_world") or [])]
    out.setdefault("source", {})["master_placement_removed"] = [list(p)[12:15], om.MTransformationMatrix(p).rotation().asVector()[1]]
    log("  The rig's master control is away from the origin: its placement on the first frame was taken out of Root "
        "(%.3f, %.3f, %.3f), so the clip is in the master's frame" % (p[12], p[13], p[14]))
    return out


def record_sample_times(rec, match, fps_now):
    """(scene times, fps, reason) to sample an imported clip at its own rate, or None.

    A clip imported with its own timing (a rate Maya has no time unit for, or "keep the clip's
    timing") is sampled at its own frames, so it goes back with its own rate and frame count.
    A clip the importer resampled is sampled at its original rate and frame count; that is an
    interpolation of the resampled keys, said so in the reason."""
    if not rec or not match.get("same_range") or match["state"] not in ("untouched", "edited") or not match.get("range"):
        return None
    start = match["range"][0]
    if rec.get("keepTiming"):
        fps = float(rec.get("fps") or 0)
        n = int(rec.get("numFrames") or 0)
        reason = "keyed with its own timing at import"
    elif rec.get("fpsOriginal"):
        fps = float(rec["fpsOriginal"])
        n = int(rec.get("numFramesOriginal") or 0)
        reason = "resampled at import; the original frames are interpolated from the resampled keys"
    else:
        return None
    if fps <= 0 or n < 2 or abs(fps - fps_now) < 1e-6:
        return None
    # The record's own frames must fit its range at that rate (audit A12 N3: a damaged frame count must not make the
    # export sample a million frames); a count that does not is not this clip's.
    span = float(match["range"][1]) - float(start)
    if n > int(span * fps / fps_now + 1e-6) + 2:
        return None
    return [start + i * fps_now / fps for i in range(n)], fps, reason


def _sample_without_hook(fbx_path, settings):
    """Fallback for an exporter without the hook patch: sample after the export loop.

    The clip range comes from the exporter's data node and is converted to clip frames the way
    the exporter does it (rounded inward), so no sample falls outside the typed range. The
    clip's own animation layers and sequence clips are not seen this way, and the log says so.
    """
    name = os.path.splitext(os.path.basename(fbx_path))[0]
    data = {}
    try:
        clips = json.loads(cmds.getAttr(EXPORTER_DATA_NODE + ".clipData") or "[]")
        prefix = exporter_settings().get("clipPrefix", "")
        for c in clips:
            if prefix + c.get("name", "") == name:
                data = c
                break
    except Exception:
        pass
    if not data:
        raise RuntimeError("no clip named %r in the exporter data, and the per-clip hook is not installed" % name)
    if data.get("sequence"):
        raise RuntimeError("sequence clips need the per-clip hook patch (see hax_fo4/patches)")
    fps = float(data.get("fps", 30))
    sfps = sampling.scene_fps()
    scale = fps / sfps
    a = int(math.ceil(float(data.get("start", 0)) * scale - 1e-6))
    b = int(math.floor(float(data.get("end", 1)) * scale + 1e-6))
    if b <= a:
        b = a + 1
    times = [k / scale for k in range(a, b + 1)]
    log("WARNING: the exporter has no per-clip hook. Sampling %s after the export loop: the clip's own "
        "animation layers are not applied." % name)
    if data.get("layers"):
        warn(log, "Clip %s has its own animation layers (%s), which only the per-clip hook can apply. Install the hook patch."
             % (name, ", ".join(data["layers"])))
    namespace, exclude, _notes = resolve_character({"root": None}, settings)
    kw = _sample_kwargs(settings, namespace, exclude)
    clip = sampling.sample_clip(times=times, fps=fps, **kw)
    gs = scenemod.find_game_skeleton(namespace=clip["source"]["namespace"], kind=clip["skeleton"])
    for i in _check_indices(len(times)):
        _wt, _wr, _b, problems = sampling.live_check(gs, clip, i, times[i])
        if problems:
            raise RuntimeError("Refusing to write: " + problems[0])
    return {"clip": clip, "context": {"fbx_path": fbx_path, "start": a, "end": b, "fps": fps, "scene_fps": sfps,
                                      "is_sequence": False, "clip": dict(data)}}


# --------------------------------------------------------------------------- building the clip

ROOT_OFFSET_WARN = (0.001, 0.01)        # units, degrees


def root_first_frame_offset(clip):
    """(distance, angle in degrees) of the Root track from identity on the first frame, or None without a Root track."""
    if 0 not in clip["bone_indices"] or not clip["frames"]:
        return None
    T, R, _S = clip["frames"][0][clip["bone_indices"].index(0)]
    return (qm.v_len(T), qm.q_angle_deg(R, qm.IDENTITY_Q))


def weapon_rest_state(namespace=None):
    """Label of the character's weapon rest switch ("ThirdPerson", "FirstPerson"), or None when it has none.

    Reads only the fo4RigInfo of the given namespace; with None, only when the scene holds one."""
    try:
        if namespace is None:
            infos = cmds.ls(scenemod.RIG_INFO, recursive=True) or []
            if len(infos) != 1:
                return None
            info = infos[0]
        else:
            info = scenemod.rig_info_for(namespace)
            if not info:
                return None
        ns = scenemod.namespace_of(info)
        name = cmds.getAttr(info + ".weaponRestAttr") if cmds.attributeQuery("weaponRestAttr", node=info, exists=True) else "Main.weaponRest"
        plug = (ns + ":" if ns else "") + (name or "Main.weaponRest")
        if cmds.objExists(plug):
            node, attr = plug.rsplit(".", 1)
            names = (cmds.attributeQuery(attr, node=node, listEnum=True) or [""])[0].split(":")
            return names[int(cmds.getAttr(plug))]
    except Exception:
        pass
    return None


def weapon_part_warnings(clip, kind, namespace=None, imported_bones=None, written_bones=None):
    """Messages about weapon part bones and the weapon rest switch.

    In vanilla weapon clips the part bones hold per weapon values that are neither skeleton's
    reference pose. A clip that moves the weapon while every part is exactly at rest was
    most likely animated without setting the weapon up (F4 Toolkit, Weapon setup).

    imported_bones: lower case names of the bones an imported clip supplied for this range
    (import metadata). Part bones whose values came from the clip are the clip's own, so the
    rest pose checks do not apply to them: an untouched vanilla clip gives no such warning.
    The weapon rest switch checks stay, because they are about the rig, not the data.
    written_bones: lower case names of the bones a partial clip writes; parts it leaves out
    are not judged.
    """
    out = []
    skel3 = skeleton_data.get(skeleton_data.kind_for(skeleton_data.family(kind), "3rd"))
    supplied = set(imported_bones or [])
    written = set(written_bones) if written_bones else None
    parts = [(t, bone) for t, bone in enumerate(clip["bone_names"])
             if bone.lower().startswith("weapon") and bone.lower() not in ("weapon", "weaponleft") and "iktarget" not in bone.lower()
             and bone.lower() not in supplied and (written is None or bone.lower() in written)]

    def at_rest(t, bone, skel):
        i = skel.index(bone)
        if i < 0:
            return False
        rest = skel.reference_pose[i]
        for row in clip["frames"]:
            T, R, _S = row[t]
            if max(abs(a - b) for a, b in zip(T, rest[0])) > 1e-4 or qm.q_angle_deg(R, rest[1]) > 1e-2:
                return False
        return True

    weapon_moves = motion.track_moves(clip, "Weapon")
    all_third = bool(parts) and all(at_rest(t, bone, skel3) for t, bone in parts)
    if weapon_moves and all_third:
        out.append("The clip animates the Weapon bone while every weapon part bone sits exactly on the third person reference "
                   "pose. Vanilla weapon clips hold per weapon values there. Set the weapon up first (F4 Toolkit, Weapon setup).")
    state = weapon_rest_state(namespace)
    if skeleton_data.is_first(kind):
        if all_third and not weapon_moves:
            out.append("First person export, and the weapon part bones hold the third person rest pose. First person rest "
                       "differs on 13 of them. Use Weapon setup, or set Main.weaponRest to FirstPerson.")
        if state == "ThirdPerson":
            out.append("First person export while the rig's weapon rest switch (Main.weaponRest) is on ThirdPerson. Part "
                       "controls left at zero then export third person rest values. Set it to FirstPerson, or export with "
                       "the third person skeleton.")
    elif state == "FirstPerson":
        out.append("Third person export while the rig's weapon rest switch (Main.weaponRest) is on FirstPerson. Part "
                   "controls left at zero then export first person rest values. Set it to ThirdPerson, or export with "
                   "the first person skeleton.")
    return out


def _clip_name(context):
    return os.path.splitext(os.path.basename((context or {}).get("fbx_path", "") or ""))[0]


def ik_bake_choice(settings):
    """(bake WeaponIKTargetL, bake LMirror). Only an explicit "on" bakes; there is no automatic mode.

    The rule behind the bake (docs/research/14, rule 6) holds for weapon specific fire, reload
    and assembly clips: 33 of 36 weapon specific player rifle clips within 0.5 units and 3
    degrees for L, assembly poses 9 of 9 for LMirror. It does not hold for locomotion and
    other non weapon clips (walkforward, turn_left90, a Nuka Cola clip: 38 to 55 units and 179
    degrees away), so it never overwrites a track unless the user asks for it on this clip.
    """
    return settings.get("bakeWeaponIKTargetL") == "on", settings.get("bakeWeaponIKTargetLMirror") == "on"


def ik_bake_suggestion(clip, kind, imported_bones=None):
    """A suggestion to turn the WeaponIKTargetL bake on, or None.

    Only when: third person, the Weapon and the left hand are both animated, and
    WeaponIKTargetL sits exactly at its skeleton rest or at identity on every frame, and the
    track was not supplied by an imported clip."""
    if skeleton_data.is_first(kind) or not motion.track_moves(clip, "Weapon") or not motion.track_moves(clip, "LArm_Hand"):
        return None
    if "weaponiktargetl" in set(imported_bones or []):
        return None
    skel = skeleton_data.get(kind)
    rest = skel.reference_pose[skel.index("WeaponIKTargetL")]
    low = "weaponiktargetl"
    for t, n in enumerate(clip["bone_names"]):
        if n.lower() == low:
            vals = [row[t] for row in clip["frames"]]
            at_identity = all(qm.v_len(T) <= 1e-4 and qm.q_angle_deg(R, qm.IDENTITY_Q) <= 1e-3 for T, R, _S in vals)
            at_rest = all(qm.v_len(qm.v_sub(T, rest[0])) <= 1e-4 and qm.q_angle_deg(R, rest[1]) <= 1e-3 for T, R, _S in vals)
            if at_identity or at_rest:
                return ("Third person clip where the weapon and the left hand move while WeaponIKTargetL stays at its rest. "
                        "Vanilla third person weapon fire, reload and assembly clips hold the left hand in Weapon space "
                        "there, which the game's left hand IK reads. If this is such a clip, turn on 'Bake WeaponIKTargetL "
                        "from the left hand' for it.")
            return None
    return None


def imported_root_motion(clip):
    """The reference frame an imported clip left on the Root joint (fo4ImportedRootMotion), when it
    belongs to this clip (same duration within 0.1 ms), else None."""
    rm = (clip.get("source") or {}).get("imported_root_motion")
    if not rm or not rm.get("samples"):
        return None
    dur = clip.get("duration") or 0.0
    own = rm.get("clip_duration", rm.get("duration", -1.0))
    if abs(float(own) - dur) > 1e-4:
        return None
    return {"up": tuple(rm["up"]), "forward": tuple(rm["forward"]), "duration": float(rm["duration"]),
            "samples": [tuple(s) for s in rm["samples"]]}


# --------------------------------------------------------------------------- import metadata ("auto")

# Settings that take "auto": resolved per clip from the import metadata the F4 Toolkit importer
# writes on the character's game Root joint (fo4ImportedClipInfo), when the exported range lies
# inside an imported range. Without metadata, or with an explicit value, nothing changes.
AUTO_KEYS = ("animationKind", "partialExport", "rootMotion", "annotationTimeOffset", "resourceData",
             "containerName", "identityBinding", "rotationQuantization")
# What "auto" means for a newly authored clip. A preset may override these in "newClipDefaults".
NEW_CLIP_DEFAULTS = {"animationKind": "normal", "partialExport": False, "rootMotion": "extract",
                     "annotationTimeOffset": 0.0, "resourceData": True, "containerName": "Merged Animation Container",
                     "identityBinding": "keep", "rotationQuantization": "THREECOMP40"}
ROTATION_QUANTIZATIONS = ("POLAR32", "THREECOMP40", "THREECOMP48", "THREECOMP24", "STRAIGHT16", "UNCOMPRESSED")


def find_import_record(records, first, last):
    """(record, same_range) of the newest import whose range holds scene frames first..last, or (None, False).
    Range only; the exporter itself uses import_record.match, which also checks the keys."""
    if isinstance(records, dict):
        records = [records]
    lo, hi = min(first, last), max(first, last)
    for rec in reversed(records or []):
        try:
            s, e = float(rec["startFrame"]), float(rec["endFrame"])
        except (KeyError, TypeError, ValueError):
            continue
        if lo >= s - 0.5 and hi <= e + 0.5:
            return rec, abs(lo - s) < 0.5 and abs(hi - e) < 0.5
    return None, False


def import_match_for(sampled, context=None):
    """The import_record.match result for a sampled clip (computed now when the sampler did not)."""
    src = sampled.get("source") or {}
    if src.get("import_match") is not None:
        return src["import_match"]
    times = (sampled.get("scene") or {}).get("times") or []
    raw = src.get("imported_clip_info") or []
    records = []
    for r in (raw if isinstance(raw, list) else [raw]):
        good, warns = import_record.validate_record(r, "imported clip info")
        for w in warns:
            warn(log, "Damaged import record: " + w)
        if good is not None:
            records.append(good)
    if not times or not records:
        return {"state": "none", "record": None, "shift": 0.0, "same_range": False, "compare": None, "range": None,
                "others": [], "records": len(records), "message": import_record.describe({"state": "none", "records": len(records)},
                                                                                         min(times or [0]), max(times or [0]))}
    fps_now = float(src.get("unit_fps") or sampling.scene_fps())
    return import_record.match(records, src.get("namespace") or "", min(times), max(times), fps_now)


def import_record_for(sampled, context=None):
    """(record, untouched and on its own range) of the import record that applies to this sampled clip."""
    m = import_match_for(sampled, context)
    rec = m["record"] if m["state"] in ("untouched", "edited") else None
    return rec, bool(rec and m["state"] == "untouched" and m["same_range"])


def _record_facts(rec):
    """[(what an ignored import record would have set, how to set it in the FO4 export settings)]."""
    rec = rec or {}
    out = []
    hint = int(rec.get("blendHint") or 0)
    if hint:
        kind = "Additive, keyed deltas (blend hint 2)" if hint == 2 else "Additive deprecated, keyed deltas (blend hint 1)"
        add = rec.get("additive") or {}
        if add.get("mode") == "base" and add.get("base") == "reference":
            kind = "'Additive, reference pose' (the rig shows the clip composed onto the reference pose)"
        elif add.get("mode") == "base":
            kind = ("'Additive, first frame' only if frame %s of %s matches the clip's first frame; the base clip frame itself "
                    "has no setting" % (add.get("baseFrame", 0), os.path.basename(str(add.get("baseClip") or "the base clip"))))
        else:
            kind = "'%s'" % kind
        out.append(("blend hint %d" % hint, "Animation kind %s" % kind))
    bones = rec.get("trackBones") or []
    if bones and rec.get("skeleton") in skeleton_data.KINDS:
        full = len(skeleton_data.get(rec["skeleton"]))
        if len(bones) != full:
            out.append(("the track list (%d tracks)" % len(bones),
                        "Tracks 'Only the bones listed below' with %s" % ", ".join(bones[:6]) + (" and %d more" % (len(bones) - 6)
                                                                                                    if len(bones) > 6 else "")))
    if rec.get("syncOffset"):
        out.append(("the paired clip's SyncAnimOffset",
                    "Paired clip 'On' (it takes Root's first frame in this scene, not the stored offset)"))
    if rec.get("skeleton") in skeleton_data.KINDS:
        out.append(("the %s person skeleton" % skeleton_data.person(rec["skeleton"]),
                    "Skeleton '%s'" % ("1st person" if skeleton_data.is_first(rec["skeleton"]) else "3rd person")))
    return out


def resolve_settings(settings, sampled, context=None, log_fn=None):
    """A copy of settings with every "auto" value resolved for this clip.

    The import record that applies (import_record.match) decides: untouched, every value it
    records; edited (the same clip with changes), its structural facts (animation kind from the
    blend hint and the additive base, the track list, skeleton, variants, binding, annotation
    offset, rotation quantization, reference frame axes and sample count); unrelated or none,
    the preset's new clip defaults (newClipDefaults, then NEW_CLIP_DEFAULTS). A value set by hand
    always wins. Always logs one line naming the case and what was applied; warnings for an
    ignored record, records that exist but none applies, and ranges that cover other clips are
    kept in "_import_warnings" for build_clip's report."""
    if settings.get("_resolved"):
        return settings
    log_fn = log_fn or log
    out = dict(settings)
    m = import_match_for(sampled, context)
    state = m["state"]
    rec = m["record"] if state in ("untouched", "edited") else None
    untouched = state == "untouched"
    fallback = dict(NEW_CLIP_DEFAULTS)
    fallback.update(settings.get("newClipDefaults") or {})
    kind = sampled.get("skeleton") or "3rd"
    skel = skeleton_data.get(kind)
    used = []
    for key in AUTO_KEYS:
        if out.get(key) != "auto":
            continue
        val = None
        if rec is not None:
            if key == "animationKind" and "blendHint" in rec:
                val = {0: "normal", 1: "additive_deprecated_keyed", 2: "additive_keyed"}.get(int(rec["blendHint"]))
            elif key == "partialExport" and rec.get("trackBones"):
                bones = list(rec["trackBones"])
                if all(skel.index(b) >= 0 for b in bones):
                    full = [b.lower() for b in bones] == [b.lower() for b in skel.bones]
                    val = not full
                    if not full:
                        out["partialBones"] = bones
            elif key == "rootMotion" and "hasReferenceFrame" in rec:
                if rec["hasReferenceFrame"]:
                    val = "extract"
                    n = int(rec.get("referenceFrameSamples") or 0)
                    # At most four samples per sampled frame (audit A12 N3), whatever the record says.
                    n = min(n, 4 * max(2, len(sampled.get("frames") or [])))
                    out["numSamples"] = -1 if n == int(rec.get("numFrames") or -1) else max(2, n)
                    fwd = rec.get("referenceFrameForward")
                    if fwd:
                        out["forwardAxis"] = "XYZ"[max(range(3), key=lambda i: abs(fwd[i]))]
                    up = rec.get("referenceFrameUp")
                    if up:
                        out["upAxis"] = "XYZ"[max(range(3), key=lambda i: abs(up[i]))]
                    comps = rec.get("referenceFrameComponents")
                    if isinstance(comps, dict) and set(comps) >= {"x", "y", "z", "yaw"}:
                        # An untouched or edited clip extracts the same components its reference frame had: a clip that
                        # kept its vertical travel (or its turn) in Root gets it back in Root, not moved into the reference
                        # frame. Edited clips too (audit A12 N5): an edited clip with a Root sweeping 150 to 210 degrees
                        # had its sweep moved into the reference frame yaw (1.05 rad), a tilted-root clip moved 8.3 units.
                        # The yaw extracted is the twist about the up axis only, unwrapped across the clip; the rest of a
                        # tilted Root stays in the Root track (motion.extract_motion).
                        f_ax, u_ax = out.get("forwardAxis", "Y"), out.get("upAxis", "Z")
                        side = [a for a in "XYZ" if a not in (f_ax, u_ax)][0]
                        comp_of = {"X": "x", "Y": "y", "Z": "z"}
                        out["allowFrontBack"] = bool(comps[comp_of[f_ax]])
                        out["allowRightLeft"] = bool(comps[comp_of[side]])
                        out["allowUpDown"] = bool(comps[comp_of[u_ax]])
                        out["allowTurning"] = bool(comps["yaw"])
                        used.append("reference frame components %s" % "".join(k for k in ("x", "y", "z", "yaw") if comps[k]))
                else:
                    val = "off"
            elif key == "annotationTimeOffset" and "annotationTimeOffset" in rec:
                val = float(rec["annotationTimeOffset"] or 0.0)
            elif key == "resourceData" and rec.get("variants"):
                val = "Resource Data" in rec["variants"]
            elif key == "containerName" and rec.get("variants"):
                val = rec["variants"][0]
            elif key == "identityBinding" and "bindingStored" in rec:
                val = "keep" if rec["bindingStored"] else "prune"
            elif key == "rotationQuantization" and str(rec.get("rotationQuant") or "").upper() in ROTATION_QUANTIZATIONS:
                val = str(rec["rotationQuant"]).upper()
        if val is None:
            val = fallback[key]
        else:
            used.append("%s=%s" % (key, val if key != "partialExport" or not val else "%d tracks" % len(out["partialBones"])))
        out[key] = val
    paired = out.get("pairedClip", "auto")
    if paired == "auto":
        if rec is not None and rec.get("syncOffset"):
            out["pairedClip"] = "record"
            used.append("pairedClip=%s" % ("the stored SyncAnimOffset" if untouched and m["same_range"] else "SyncAnimOffset moved with Root"))
        else:
            out["pairedClip"] = False
    elif paired in ("on", True):
        out["pairedClip"] = True
    elif paired in ("off", False, None):
        out["pairedClip"] = False
    out["_resolved"] = True
    out["_import_record"] = rec
    out["_import_state"] = state
    out["_import_same_range"] = bool(untouched and m["same_range"])
    out["_import_range_same"] = bool(m.get("same_range"))          # the imported range, untouched or edited
    out["_import_match"] = m
    warnings = []
    line = "  Import record: " + m["message"]
    if used:
        line += ". Applied: " + ", ".join(used)
    log_fn(line)
    # The record names another rig than the scene has: a log line while the two rigs behave alike, a warning when they
    # differ in whether the controls follow bone lengths.
    try:
        from . import bone_offsets as _bo2
        made_on = (m.get("record") or {}).get("rigVersion")
        rig_now = import_record.rig_version(((sampled.get("source") or {}).get("namespace")) or "") if made_on else None
        changed = _bo2.rig_change_line(made_on, rig_now) if (made_on and rig_now and made_on != rig_now) else ""
        if changed:
            warnings.append(changed)
    except Exception:
        pass
    if state == "unrelated":
        lost = _record_facts(m.get("record"))
        warnings.append("The import record for this range does not match its keys any more (%s), so it was ignored. Not "
                        "applied from it: %s. The clip is written as a new clip (blend hint 0, every track, no paired offset). "
                        "If this is still the imported clip, set those in the FO4 export settings: %s."
                        % (m["message"].split(": ", 1)[-1], "; ".join(f for f, _how in lost) or "nothing beyond the defaults",
                           "; ".join(how for _f, how in lost) or "nothing to set"))
    elif state == "edited" and not m.get("same_range") and m.get("range"):
        # The record covers other frames than the export (a second imported clip keyed over the first, or a range that
        # reaches into another clip): its facts are applied, so say whose they are.
        times = (sampled.get("scene") or {}).get("times") or [0]
        warnings.append("The import record of %s (frames %g to %g) was applied to frames %g to %g, which it does not cover "
                        "exactly: its blend hint %d and its track list (%d tracks) were used, as for an edited clip. If these "
                        "frames hold another clip, set the animation kind and the tracks in the FO4 export settings."
                        % (os.path.basename(str((m.get("record") or {}).get("sourcePath") or "an imported clip")),
                           m["range"][0] - m.get("shift", 0.0), m["range"][1] - m.get("shift", 0.0), min(times), max(times),
                           int((m.get("record") or {}).get("blendHint") or 0), len((m.get("record") or {}).get("trackBones") or [])))
    elif state == "none" and m.get("records"):
        warnings.append("This character holds %d import record(s), but none describes frames %g to %g, so the clip is exported "
                        "as a new clip (blend hint 0, every track, preset defaults). If it is an imported clip whose keys you "
                        "moved, export its own range, or set the animation kind and tracks by hand."
                        % (m["records"], min((sampled.get("scene") or {}).get("times") or [0]),
                           max((sampled.get("scene") or {}).get("times") or [0])))
    if m.get("others"):
        warnings.append("The exported range also covers frames of other imported clips (%s); their settings are not used."
                        % ", ".join(os.path.basename(str(r.get("sourcePath") or "")) or "a clip" for r in m["others"][:4]))
    out["_import_warnings"] = warnings
    return out


def scaled_nodes(path):
    """Nodes from path up to the world whose own scale is not 1 within 1e-4: [(name, (sx, sy, sz))]."""
    out = []
    node = path
    while node:
        try:
            s = cmds.getAttr(node + ".scale")[0]
            if max(abs(v - 1.0) for v in s) > 1e-4:
                out.append((node.split("|")[-1], tuple(round(v, 6) for v in s)))
        except Exception:
            pass
        parent = cmds.listRelatives(node, parent=True, fullPath=True) or []
        node = parent[0] if parent else None
    return out


def paired_offset(clip, written_root=None):
    """The 16 stored floats of SyncAnimOffset: where the actor stands in the space the pair shares, in game axes, rigid.

    The game places an actor with offset x root motion x tracks and applies the offset to the lead as well (exe read of
    1.10.163 by the previewer session, 2026-11-17; the runtime copy is ResolvedSyncAnimData.txt). So the offset is what
    puts the written Root track where Root stands in the scene: inverse(written Root on the first frame) x Root's
    world matrix. written_root is that first frame (translation, quaternion) of the clip as written; None or a Root
    aligned to the origin gives Root's world matrix itself.

    clip["scene"]["root_world"][0] is the Maya world matrix of the character's game Root
    joint before any alignment. It is taken back through the fixed game axes rotation
    (GAME_SPACE_REST_ROTATE), so two characters in one scene get offsets in one shared
    space, whatever their own game space nodes are doing.

    The matrix must be rigid: a determinant below zero (mirror) or an axis length off 1 by
    more than 1e-4 (any scale, uniform or not) is refused, naming the scaled nodes, because
    the offset cannot hold scale and the paired actors would no longer meet.
    """
    import maya.api.OpenMaya as om
    scene = clip.get("scene") or {}
    if not scene.get("root_world"):
        raise RuntimeError("a paired clip needs the Root joint's world matrix, which this clip has not recorded")
    root = om.MMatrix(scene["root_world"][0])
    axes = [math.sqrt(sum(root[4 * r + c] ** 2 for c in range(3))) for r in range(3)]
    det = sampling._det3([root[i] for i in range(16)])
    if det < 0.0 or max(abs(a - 1.0) for a in axes) > 1e-4:
        joints = (clip.get("source") or {}).get("joints") or {}
        names = scaled_nodes(joints.get(0) or joints.get("0") or "")
        raise RuntimeError("Paired clip refused: the Root joint's world matrix is %s (axis lengths %.6f, %.6f, %.6f, "
                           "determinant %.6f). SyncAnimOffset holds a rigid placement only. Scaled node%s: %s. Set the "
                           "scale back to 1." % ("mirrored" if det < 0 else "scaled", axes[0], axes[1], axes[2], det,
                                                 "s" if len(names) != 1 else "",
                                                 ", ".join("%s %s" % n for n in names) or "none found above Root (check its inputs)"))
    rx, ry, rz = [math.radians(a) for a in GAME_SPACE_REST_ROTATE]
    g0 = om.MEulerRotation(rx, ry, rz, om.MEulerRotation.kXYZ).asMatrix()
    game = root * g0.inverse()
    if written_root is not None:
        wt, wq = written_root[0], written_root[1]
        tm = om.MTransformationMatrix()
        tm.setRotation(om.MQuaternion(wq[0], wq[1], wq[2], wq[3]))
        tm.setTranslation(om.MVector(wt[0], wt[1], wt[2]), om.MSpace.kWorld)
        game = tm.asMatrix().inverse() * game
    m = om.MTransformationMatrix(game)
    q = m.rotation(asQuaternion=True)
    t = m.translation(om.MSpace.kWorld)
    rigid = om.MTransformationMatrix()
    rigid.setRotation(q)
    rigid.setTranslation(t, om.MSpace.kWorld)
    flat = [rigid.asMatrix()[i] for i in range(16)]
    return hkx_backend.sync_offset_from_maya_matrix(flat), (t.x, t.y, t.z), math.degrees(2.0 * math.atan2(q.z, q.w))


def build_clip(sampled, settings, context=None, log_fn=None, report=None):
    """Apply the process settings to a sampled clip. Returns the clip that gets written.

    Order: weapon IK targets (only when turned on), Align to Root, Move to origin, root
    motion, additive, partial tracks. report, when given, collects "errors", "warnings" and
    "notes". A clip imported and exported with the vanilla preset for its view and no edits
    comes back the same (tests/test_export_rig.py, section "untouched").

    Root motion rules:
      - Extract Motion runs only when track 0 of the written clip is Root.
      - A reference frame an imported clip left on the Root joint (fo4ImportedRootMotion, same
        duration) is written back unchanged, unless root motion is "off".
      - Otherwise a clip whose track 0 is not Root gets no reference frame, unless the user
        picks "zero".
      - Additive clips never get travel: "extract" writes the all zero reference frame that
        vanilla additive clips carry.
    Animation kinds "additive_keyed" (blend hint 2) and "additive_deprecated_keyed" (blend
    hint 1) write the scene's values as the stored deltas: nothing aligns, moves or subtracts.
    """
    log_fn = log_fn or log
    report = report if report is not None else new_report()
    settings = resolve_settings(settings, sampled, context, log_fn)

    def warning(msg):
        report["warnings"].append(msg)
        warn(log_fn, msg)

    for msg in settings.get("_import_warnings") or []:
        warning(msg)
    clip = sampled
    kind = clip.get("skeleton") or "3rd"
    skel = skeleton_data.get(kind)
    namespace = (clip.get("source") or {}).get("namespace")
    rec = settings.get("_import_record")
    state = settings.get("_import_state")
    imported_bones = [b.lower() for b in (rec or {}).get("trackBones") or []]
    kind_anim = settings.get("animationKind", "normal")
    keyed_hint = {"additive_keyed": clipmod.BLEND_ADDITIVE, "additive_deprecated_keyed": clipmod.BLEND_ADDITIVE_DEPRECATED}.get(kind_anim)
    additive = kind_anim in ("additive_first_frame", "additive_reference_pose") or keyed_hint is not None
    if kind_anim not in ("normal", "additive_first_frame", "additive_reference_pose", "additive_keyed", "additive_deprecated_keyed"):
        raise RuntimeError("Unknown animation kind %r" % kind_anim)

    # Weapon IK targets: opt in per clip (docs/research/14 rule 6 holds for weapon clips only)
    if len(clip["bone_indices"]) == len(skel) and skel.index("Weapon") >= 0:
        bake_l, bake_m = ik_bake_choice(settings)
        if bake_l or bake_m:
            clip = motion.bake_weapon_ik_targets(clip, skel, bake_l, bake_m)
            log_fn("  Weapon IK targets baked from the hands (turned on for this clip): %s" % ", ".join(
                n for n, on in (("WeaponIKTargetL", bake_l), ("WeaponIKTargetLMirror", bake_m)) if on))
        elif not additive:
            hint = ik_bake_suggestion(clip, kind, imported_bones)
            if hint:
                warning(hint)

    # Root on the first frame. The travel that Extract Motion measures starts from the
    # aligned first frame, because the alignment runs first. Stored deltas are not poses.
    offset = root_first_frame_offset(clip)
    target = alignment_target(rec, state)
    first_edit = first_frame_edit(clip, recorded_first_frame(rec, state), rec, bool(settings.get("_import_range_same")))
    if keyed_hint is not None:
        pass
    elif settings.get("alignToRoot") and first_edit is not None:
        # The animator moved Root (or RootMotion_M) on the first frame of an imported clip: that edit is the intent and
        # is kept, not put back to the imported first frame (audit A12 N6).
        log_fn("  Align to Root: Root on the first frame was moved from the imported clip's own first frame (%.4f units, %.3f "
               "degrees); that edit is kept, so Root is written as it is in the scene" % first_edit)
    elif settings.get("alignToRoot") and target is not None:
        clip = motion.align_to_root(clip, 0, True, True, True, True)
        clip = pre_multiply_root(clip, target)
        log_fn("  Align to Root: Root on the first frame set to the imported clip's own first frame (%.4f units, %.3f degrees from "
               "the origin), so a constant the source keeps in Root (a paired lead) stays" % (qm.v_len(target[0]), qm.q_angle_deg(target[1], qm.IDENTITY_Q)))
    elif settings.get("alignToRoot"):
        if offset and (offset[0] > 1e-9 or offset[1] > 1e-9):
            T0 = clip["frames"][0][clip["bone_indices"].index(0)][0]
            log_fn("  Align to Root: removed an offset of %.4f units (%.4f, %.4f, %.4f) and %.3f degrees from the first frame%s"
                   % (offset[0], T0[0], T0[1], T0[2], offset[1], "" if settings.get("alignZ", True) else " (height kept)"))
        clip = motion.align_to_root(clip, 0, True, True, bool(settings.get("alignZ", True)), True)
    elif offset and (offset[0] > ROOT_OFFSET_WARN[0] or offset[1] > ROOT_OFFSET_WARN[1]):
        warning("Root is %.4f units and %.3f degrees away from the origin on the first frame and 'Align to Root' is off. The "
                "offset stays in the Root track as a constant. Vanilla clips have none, except the lead actor of some paired "
                "clips. Turn the option on unless you want that." % offset)
    written = [b.lower() for b in settings.get("partialBones") or []] if settings.get("partialExport") is True else None
    for message in weapon_part_warnings(clip, kind, namespace, imported_bones, written):
        warning(message)
    if settings.get("moveToOrigin") and keyed_hint is None:
        clip = motion.move_to_origin(clip, True, True, True)

    partial = bool(settings.get("partialExport"))
    bones = list(settings.get("partialBones") or [])
    if partial and not bones:
        raise RuntimeError("Partial export is on but no bones are listed in the settings")
    track0_is_root = (not partial) or bones[0].lower() == "root"
    rm = settings.get("rootMotion", "off")
    # The reference frame that came with an imported clip goes back unchanged only when that clip is
    # untouched, or when it was edited but has no Root track to extract travel from.
    keep_ok = state == "untouched" or (state == "edited" and not track0_is_root)
    kept = imported_root_motion(sampled) if (rm != "off" and keep_ok) else None
    if kept is not None:
        clip = clipmod.copy_clip(clip)
        clip["root_motion"] = kept
        log_fn("  Root motion: the reference frame that came with the imported clip is written unchanged (%d samples)"
               % len(kept["samples"]))
        rm = "kept"
    elif additive and rm == "extract":
        log_fn("  Additive clip: no travel is extracted; an all zero reference frame is written, as vanilla additive clips "
               "with a reference frame carry.")
        rm = "zero"
    elif rm == "extract" and not track0_is_root:
        log_fn("  Track 0 of this partial clip is %s, not Root: Extract Motion does not run and no reference frame is written. "
               "Choose 'Write a zero reference frame' to add one." % bones[0])
        rm = "off"
    if rm == "extract":
        clip = motion.extract_motion(clip, {
            "up_axis": settings["upAxis"], "forward_axis": settings["forwardAxis"],
            "allow_front_back": settings["allowFrontBack"], "allow_right_left": settings["allowRightLeft"],
            "allow_up_down": settings["allowUpDown"], "allow_turning": settings["allowTurning"],
            "num_samples": int(settings["numSamples"]), "source": settings["motionSource"]})
        dist, yaw = motion.motion_summary(clip)
        log_fn("  Root motion: %d samples, travel %.3f units, yaw %.2f degrees" % (len(clip["root_motion"]["samples"]), dist, yaw))
    elif rm == "zero":
        clip = motion.zero_motion(clip, int(settings["numSamples"]), settings["upAxis"], settings["forwardAxis"])
    if kind_anim == "additive_first_frame":
        clip = motion.make_additive(clip, "first_frame")
    elif kind_anim == "additive_reference_pose":
        clip = motion.make_additive(clip, "reference_pose", skel)
    elif keyed_hint is not None:
        base = additive_base_rows(rec, clip, skel)
        if base is not None:
            clip = motion.remove_additive_base(clip, base[0], keyed_hint)
            log_fn("  Additive: the import composed this clip onto %s; that base is removed again and the differences are written "
                   "with blend hint %d" % (base[1], keyed_hint))
        else:
            clip = clipmod.copy_clip(clip)
            clip["blend_hint"] = keyed_hint
            log_fn("  Additive, keyed deltas: the scene's values are written as stored deltas with blend hint %d" % keyed_hint)
    if partial:
        clip = motion.select_tracks(clip, bones)
        log_fn("  Partial clip: %d tracks, binding %s" % (len(bones), clip["bone_indices"]))
    paired = settings.get("pairedClip")
    if paired:
        if additive:
            raise RuntimeError("A paired clip cannot be additive. Turn off 'Paired clip' or set the animation kind to Normal.")
        if paired == "record":
            stored, how = recorded_sync_offset(rec, clip, settings.get("_import_same_range"))
            clip["sync_offset"] = stored
            log_fn("  Paired clip: SyncAnimOffset %s, translation (%.3f, %.3f, %.3f)" % (how, stored[12], stored[13], stored[14]))
        else:
            written = clip["frames"][0][list(clip["bone_indices"]).index(0)] if 0 in clip["bone_indices"] and clip["frames"] else None
            stored, t, yaw = paired_offset(sampled, written)
            clip["sync_offset"] = stored
            log_fn("  Paired clip: SyncAnimOffset = where the actor stands on the first frame (Root in the scene, less the Root track as "
                   "written), translation (%.3f, %.3f, %.3f), yaw %.2f degrees" % (t[0], t[1], t[2], yaw))
    return clip


def alignment_target(rec, state):
    """The imported clip's own Root on the first frame (T, R, S), when its record applies and it is not identity.

    A paired lead keeps its placement as a constant in Root, which the offset relies on, and some clips start with
    Root turned: riflecrouchwalkbackcoverright (synth, gripriflestraight, pistol) holds a constant half turn about up,
    and its reference frame is measured against that frame. Aligning such a clip to an unturned Root wrote Root
    identity and a negated reference frame (audit A11, defect 6). So any imported clip gets its own first frame back
    after the alignment; a new clip (no record) is aligned to the origin as before."""
    target = recorded_first_frame(rec, state)
    if target is None or (qm.v_len(target[0]) < 1e-9 and qm.q_angle_deg(target[1], qm.IDENTITY_Q) < 1e-9):
        return None
    return target


def recorded_first_frame(rec, state):
    """The imported clip's own Root on the first frame (T, R, unit S) from its record, identity included, or None."""
    if rec is None or state not in ("untouched", "edited") or not rec.get("rootFirstFrame"):
        return None
    T, R, S = [tuple(float(x) for x in v) for v in rec["rootFirstFrame"]]
    return (T, R, (1.0, 1.0, 1.0))


# units, degrees. A first frame within this of the imported one is the imported one; only a move beyond it is an edit
# (and only a first-frame move beyond it relative to the last frame is an edit rather than a placement). An untouched
# import matches its record to about 1e-6, two orders below, so the decision never rests on float noise (audit A13 item 5).
FIRST_FRAME_EDIT_TOL = (0.02, 0.1)


def first_frame_edit(clip, target, rec=None, same_range=False):
    """(units, degrees) by which Root on the clip's first frame was edited away from the imported clip's own first frame
    (target, from the record), else None.

    The record's rootFirstFrame is the Root the import keyed on frame 0 (root motion included), so an untouched import
    matches it to float precision. A larger difference is either a placement of the whole clip (Root moved alike on every
    frame, how a bare skeleton is put somewhere in the scene) or an edit of the start of the motion. The two are told
    apart by the record's rootLastFrame on an export of the imported range: when the first frame moved the same way as
    the last one, it is a placement, which Align to Root removes as it always did (audit A6); when the first frame moved
    relative to the rest of the clip, it is an edit, kept (audit A12, N6). Without rootLastFrame (records written before
    it) or on another range, the difference counts as a placement."""
    if target is None or 0 not in clip.get("bone_indices", []) or not clip.get("frames"):
        return None
    t = clip["bone_indices"].index(0)
    T, R, _S = clip["frames"][0][t]
    d = qm.v_len(qm.v_sub(tuple(T), tuple(target[0])))
    a = qm.q_angle_deg(tuple(R), tuple(target[1]))
    if not (d > FIRST_FRAME_EDIT_TOL[0] or a > FIRST_FRAME_EDIT_TOL[1]):
        return None
    last = (rec or {}).get("rootLastFrame")
    if not (same_range and last):
        return None
    rec_last = (tuple(float(x) for x in last[0]), tuple(float(x) for x in last[1]), (1.0, 1.0, 1.0))
    cur0 = (tuple(T), tuple(R), (1.0, 1.0, 1.0))
    curN = (tuple(clip["frames"][-1][t][0]), tuple(clip["frames"][-1][t][1]), (1.0, 1.0, 1.0))
    move0 = qm.qs_mul(cur0, qm.qs_inverse(target))
    moveN = qm.qs_mul(curN, qm.qs_inverse(rec_last))
    if qm.v_len(qm.v_sub(move0[0], moveN[0])) <= FIRST_FRAME_EDIT_TOL[0] and qm.q_angle_deg(move0[1], moveN[1]) <= FIRST_FRAME_EDIT_TOL[1]:
        return None                       # the whole clip moved alike: a placement, removed by the alignment
    return (d, a)


def pre_multiply_root(clip, target):
    """Root track = target * Root on every frame (Havok's transform product, scale kept apart)."""
    from fo4hkx import mathutil
    out = clipmod.copy_clip(clip)
    if 0 not in out["bone_indices"]:
        return out
    t = out["bone_indices"].index(0)
    for row in out["frames"]:
        T, R, S = mathutil.tmul(target, tuple(row[t]))
        row[t] = (tuple(T), qm.q_normalize(R), tuple(S))
    clipmod.make_quaternions_continuous(out)
    return out


def additive_base_rows(rec, clip, skel):
    """(base transform per track of clip, description) when the import composed an additive clip onto a base, else None."""
    add = (rec or {}).get("additive") or {}
    if add.get("mode") != "base" or not add.get("basePose"):
        return None
    names = [b.lower() for b in rec.get("trackBones") or []]
    pose = add["basePose"]
    rows = []
    for name in clip["bone_names"]:
        low = name.lower()
        if low in names and names.index(low) < len(pose):
            T, R, S = pose[names.index(low)]
            rows.append((tuple(T), tuple(R), tuple(S)))
        else:
            rows.append(skel.reference_pose[skel.index(name)])
    where = ("the reference pose" if add.get("base") == "reference"
             else "frame %s of %s" % (add.get("baseFrame"), os.path.basename(str(add.get("baseClip")))))
    return rows, where


def recorded_sync_offset(rec, clip, untouched_same_range):
    """(16 stored floats, description) of an imported paired clip's SyncAnimOffset for this export.

    Untouched on its own range: the recorded floats, byte for byte. Otherwise the actor's placement
    the source implies (Off times the inverse of the source's Root on the first frame) is kept and
    applied to the Root this export writes on its first frame, so the two actors still meet."""
    stored = tuple(float(v) for v in rec["syncOffset"])
    if untouched_same_range or not rec.get("rootFirstFrame") or 0 not in clip["bone_indices"]:
        return stored, "written back as the imported clip had it"
    import maya.api.OpenMaya as om
    from fo4hkx import api

    def trs_matrix(trs):
        T, R, _S = trs
        tm = om.MTransformationMatrix()
        tm.setRotation(om.MQuaternion(*R))
        tm.setTranslation(om.MVector(*T), om.MSpace.kTransform)
        return tm.asMatrix()
    rows = api.matrix_from_sync_offset(stored)
    off = om.MMatrix([rows[j][i] for i in range(4) for j in range(4)])
    src0 = trs_matrix([tuple(v) for v in rec["rootFirstFrame"]])
    new0 = trs_matrix(clip["frames"][0][clip["bone_indices"].index(0)])
    m = new0 * src0.inverse() * off
    out = tuple(api.sync_offset_from_matrix([m[i] for i in range(16)]))
    moved = max(abs(a - b) for a, b in zip(out, stored))
    if moved < 1e-6:
        return stored, "written back as the imported clip had it (Root on the first frame is unchanged)"
    return out, "moved with Root on the first frame (the imported placement kept, largest change %.4f)" % moved


# --------------------------------------------------------------------------- annotations

def _bookmarks_in_creation_order(report=None):
    """Every timeline bookmark with the importer's marks, in creation order.

    A bookmark whose frame or text cannot be read cannot be written: with a report, that is an error naming
    the bookmark (the export stops instead of losing the event without a word). A mark that cannot be read
    (track, source time, source text) is a warning, and the event is written without it."""
    try:
        if not cmds.pluginInfo("timeSliderBookmark", query=True, loaded=True):
            cmds.loadPlugin("timeSliderBookmark", quiet=True)
    except Exception:
        pass
    out = []
    errors, warnings = [], []
    for order, node in enumerate(cmds.ls(type="timeSliderBookmark") or []):
        try:
            frame = float(cmds.getAttr(node + ".timeRangeStart"))
            text = cmds.getAttr(node + ".name") or ""
        except Exception as exc:
            errors.append("Bookmark %s could not be read (%s: %s), so its event cannot be written. Fix or delete the bookmark, "
                          "then export again." % (node, type(exc).__name__, exc))
            continue
        track, source, kept = annmod.read_bookmark_marks(node, text, warnings)
        out.append({"frame": frame, "text": text, "node": node, "order": order, "track": track, "source_seconds": source,
                    "kept": kept, "imported_empty": kept, "rig": annmod.bookmark_rig(node)})
    if report is not None:
        report["errors"] += errors
        report["warnings"] += warnings
    else:
        for line in errors + warnings:
            log("  WARNING: " + line)
    return out


ANNOTATION_TRACK_ATTR = "fo4AnnotationTrack"   # annotations.TRACK_ATTR: the HKX annotation track an imported event sat on
ANNOTATION_SOURCE_TIME_ATTR = "fo4AnnotationSourceTime"   # annotations.SOURCE_TIME_ATTR: the event's exact source time


def collect_annotations(clip_start, frame_count, clip_fps, scene_fps, segments=None, offset=0.0, bookmarks=None, report=None,
                        tracks=None, keep_offgrid=False, events_out=None):
    """Timeline bookmarks to [(seconds, text)] for one clip, through annotations.bookmarks_to_events,
    the one conversion the toolkit uses as well (rounding half up, creation order on one frame,
    the importer's exact source times restored also past the end or between frames, bookmarks
    just outside the clip named in a warning). Its warnings and notes go to report and describe
    what was written. Returns the events of track 0; pass a dict as tracks to receive
    {track index: [(seconds, text)]} for the other tracks, and a list as events_out to receive the
    event dicts (for the validator's exemptions)."""
    report = report if report is not None else new_report()
    if bookmarks is None:
        bookmarks = _bookmarks_in_creation_order(report)
    events, msgs = annmod.bookmarks_to_events(clip_start, frame_count, clip_fps, scene_fps, bookmarks, segments, offset, keep_offgrid)
    report["warnings"] += msgs["warnings"]
    report["notes"] += msgs["notes"]
    if events_out is not None:
        events_out.extend(events)
    out = []
    for ev in events:
        if ev["track"] and tracks is not None:
            tracks.setdefault(ev["track"], []).append((ev["time"], ev["text"]))
        else:
            out.append((ev["time"], ev["text"]))
    return out


def validate_annotations(annotations, duration, clip_name="", report=None, fps=30.0, skeleton="3rd", tracks=None, exempt=None):
    """Exporter side check of annotations: the toolkit's rule set (annotations.validate_clip_annotations).

    Rules the table marks blocksExport (empty text, whitespace anywhere, a time outside the clip,
    an event that needs a parameter without one) are errors and stop the write; other errors and
    warnings are warnings; hints and notes go to the notes. Text the file cannot store (outside
    Latin-1) is an error as well. exempt: annotations.exemptions() for events the importer
    recorded (kept empty events, source times past the end or between frames)."""
    report = report if report is not None else new_report()
    res = annmod.validate_clip_annotations(annotations, duration, clip_name, fps=fps, skeleton=skeleton, tracks=tracks, exempt=exempt)
    for it in res["items"]:
        where = ("%.4f s %s: " % (it["time"], it["text"])) if it.get("time") is not None else ""
        line = "%s%s (%s)" % (where, it.get("message", ""), it.get("id", ""))
        if it.get("blocks"):
            report["errors"].append(line)
        elif it.get("severity") in ("error", "warning"):
            report["warnings"].append(line)
        else:
            report["notes"].append(line)
    every = list(annotations) + [a for v in (tracks or {}).values() for a in v]
    for t, text in every:
        try:
            str(text).encode("latin1")
        except UnicodeEncodeError:
            report["errors"].append("Annotation %r at %.4f s holds characters the file cannot store (only Latin-1 fits). "
                                    "Use plain ASCII letters." % (text, t))
    return report


def blocking_rules():
    """Rule ids that stop a write, read from the rules table (annotations.blocking_rules)."""
    return annmod.blocking_rules()


# Kept for callers: the blocking rule ids as the table had them when this module loaded.
BLOCKING_RULES = tuple(sorted(blocking_rules()))


def _external_annotation_check(annotations, duration, clip_name, report, clip=None, tracks=None, exempt=None):
    """Kept for callers: validate_annotations with the clip's rate and skeleton. Returns True."""
    validate_annotations(annotations, duration, clip_name, report, fps=float(clip["fps"]) if clip else 30.0,
                         skeleton=(clip or {}).get("skeleton") or "3rd", tracks=tracks, exempt=exempt)
    return True


# --------------------------------------------------------------------------- validation

def clip_warnings(clip, sampled, settings, report):
    """Warnings and errors about the finished clip and the sampling, added to report."""
    try:
        from fo4hkx import limits as _limits
        errs, warns = _limits.check_bone_set(clip.get("bone_names") or [])
        report["errors"].extend(errs)
        report["warnings"].extend(warns)
    except ImportError:
        pass
    src = sampled.get("source") or {}
    fps = float(clip["fps"])
    rec = settings.get("_import_record") or {}
    own = rec and abs(float(rec.get("fpsOriginal") or rec.get("fps") or 0) - fps) < 1e-3
    if not fps > 0:
        report["errors"].append("The clip's frame rate is %g fps; it must be positive." % fps)
    elif not (1.0 <= fps <= 240.0) and not own:
        report["errors"].append("The clip's frame rate is %g fps. Use 30 (vanilla) or another rate between 1 and 240." % fps)
    elif not (1.0 <= fps <= 240.0):
        report["notes"].append("The clip keeps the imported clip's own rate of %g fps." % fps)
    elif abs(fps - 30.0) > 1e-6:
        report["notes"].append("The clip is %g fps. Times are in seconds, so any rate plays; vanilla clips are 30 fps." % fps)
    n = len(clip["frames"])
    if n > 30 * 60 * 5:
        report["warnings"].append("The clip has %d frames (%.1f minutes). Check the clip range." % (n, n / fps / 60.0))
    scaled = []
    for t, name in enumerate(clip["bone_names"]):
        worst = max(max(abs(s - 1.0) for s in row[t][2]) for row in clip["frames"])
        if worst > 1e-3:
            scaled.append("%s (%.4f)" % (name, worst))
    if scaled:
        report["warnings"].append("Tracks with scale other than 1: %s. Vanilla clips keep scale 1, and the game scales the "
                                  "whole actor itself." % ", ".join(scaled[:8]) + (" and %d more" % (len(scaled) - 8) if len(scaled) > 8 else ""))
    if src.get("max_nonuniform_scale", 0.0) > sampling.NONUNIFORM_WARN:
        report["warnings"].append("Non-uniform scale %.4f on %s, which has child bones. Havok scales a child's translation "
                                  "only, not its shape, so the children will not look as in Maya."
                                  % (src["max_nonuniform_scale"], src.get("max_nonuniform_scale_bone")))
    if src.get("max_shear", 0.0) > sampling.SHEAR_WARN:
        report["warnings"].append("Shear %.5f on %s is dropped (often inherited non-uniform scale from a parent)."
                                  % (src["max_shear"], src.get("max_shear_bone")))
    gss = src.get("game_space_scale")
    if gss and max(abs(s - 1.0) for s in gss) > sampling.SPACE_SCALE_WARN:
        report["warnings"].append("The game space node (%s) is scaled %s. Root is measured against it, so its scale divides "
                                  "the Root track. Set its scale back to 1 and scale nothing above the game skeleton."
                                  % (src.get("game_space"), tuple(round(s, 4) for s in gss)))
    # Bone lengths (bone_offsets): an offset on a game joint is written into the clip. Right for the imported clip it
    # came from, wrong for anything else, so every export that writes one says so, in the warnings and the summary.
    try:
        from . import bone_offsets as _bo
        lengths = _bo.export_warning(src.get("bone_offsets") or {}, src.get("bone_offsets_broken") or [])
        if lengths:
            report["warnings"].append(lengths)
        # A scene made on a rig whose controls did not follow bone lengths, now on one whose controls do: a limb that
        # was imported in IK with an offset on it has changed pose. Said here, in the warnings and the summary.
        old_ik = _bo.old_rig_ik_warning(src.get("namespace") or "")
        if old_ik:
            report["warnings"].append(old_ik)
    except Exception:
        pass
    if src.get("filled_from_rest"):
        by_design = skeleton_data.BONES_WITHOUT_JOINT.get(sampled.get("skeleton"), ())
        report["warnings"].append("No joint for %d bone(s); their reference pose was written: %s%s"
                                  % (len(src["filled_from_rest"]), ", ".join(src["filled_from_rest"][:8]),
                                     " (this rig has no joint for them; a clip imported with other values there does not get them back)"
                                     if all(b in by_design for b in src["filled_from_rest"]) else ""))


# --------------------------------------------------------------------------- writing

def hkx_path_for(fbx_path, settings):
    name = os.path.splitext(os.path.basename(fbx_path))[0] + ".hkx"
    folder = settings.get("outputFolder", "").strip()
    if settings.get("outputMode") == "folder" and folder:
        if not os.path.isdir(folder):
            os.makedirs(folder)
        return os.path.join(folder, name).replace("\\", "/")
    return (os.path.splitext(fbx_path)[0] + ".hkx").replace("\\", "/")


def write_atomic(path, data):
    """Write to a temporary file beside path, then replace path with it. A failed write leaves the old file."""
    tmp = "%s.tmp%d" % (path, os.getpid())
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _dialogs_allowed(settings):
    return settings.get("showSummaryDialog", True) and not cmds.about(batch=True) and not os.environ.get("HAX_FO4_NO_DIALOG")


def export_one(fbx_path, entry, settings, session=None):
    """Build, check, write and verify one clip. Returns a result dict. When it refuses (raises, or writes no HKX) the scene's
    modified flag goes back to what it was before sample_for_context ran."""
    was = ((entry or {}).get("context") or {}).get("_scene_was_modified") if isinstance(entry, dict) else None
    from . import session as _session
    try:
        with _session.busy("export"):       # an installer started now waits (maya_fo4.session)
            result = _export_one(fbx_path, entry, settings, session)
    except Exception:
        _restore_modified(was)
        raise
    if not (result or {}).get("hkx"):
        _restore_modified(was)
    return result


def _export_one(fbx_path, entry, settings, session=None):
    session = session if session is not None else {"written": {}, "replace_all": False}
    result = {"fbx": fbx_path, "hkx": None, "ok": False, "messages": [], "warnings": [], "errors": []}
    report = new_report()
    ctx = entry["context"]
    settings = resolve_settings(settings, entry["clip"], ctx)
    clip = build_clip(entry["clip"], settings, ctx, report=report)
    logged = len(report["warnings"])          # build_clip logs its own warnings
    if settings.get("embedAnnotations", True):
        side = None
        if ctx.get("is_sequence"):
            side = _read_sidecar(fbx_path)
        scene_fps = float(ctx.get("scene_fps") or sampling.scene_fps())
        start = float(ctx.get("start", 0))
        unit = float(((entry["clip"].get("source") or {}).get("unit_fps")) or clip["fps"])
        if abs(unit - float(clip["fps"])) > 1e-6:
            # Sampled at the imported clip's own rate (keep timing): the range start is in the time unit the
            # export ran in, the events are counted at the clip's rate.
            start = start * float(clip["fps"]) / unit
        others = {}
        events = []
        # Several rigs in one scene (a paired clip): each export writes its own rig's imported events and the ones made by
        # hand, not the events another rig's import made.
        marks = annmod.for_rig(_bookmarks_in_creation_order(report), (entry["clip"].get("source") or {}).get("namespace") or "")
        clip["annotations"] = collect_annotations(start, len(clip["frames"]), clip["fps"], scene_fps, segments=side, bookmarks=marks,
                                                  offset=float(settings.get("annotationTimeOffset") or 0.0), report=report,
                                                  tracks=others, keep_offgrid=settings.get("_import_record") is not None,
                                                  events_out=events)
        nt = len(clip["bone_names"])
        kept = {}
        for track, items in sorted(others.items()):
            if 0 < track < nt:
                kept[track] = items
            else:
                report["warnings"].append("%d event(s) belong to annotation track %d, which this clip of %d tracks does not have; "
                                          "they were written on track 0." % (len(items), track, nt))
                clip["annotations"] = sorted(clip["annotations"] + items, key=lambda a: a[0])
        if kept:
            clip["annotation_tracks"] = kept
        log("  Annotations from timeline bookmarks: %d%s" % (len(clip["annotations"]), "".join(
            ", %d on track %d" % (len(v), k) for k, v in sorted(kept.items()))))
        dur = (len(clip["frames"]) - 1) / float(clip["fps"])
        exempt = annmod.exemptions(events)
        validate_annotations(clip["annotations"], dur, _clip_name(ctx), report, fps=float(clip["fps"]),
                             skeleton=clip.get("skeleton") or "3rd", tracks=kept, exempt=exempt)
        if exempt["E004"]:
            clip["_annotation_times"] = "keep"
    clip_warnings(clip, entry["clip"], settings, report)
    out_path = hkx_path_for(fbx_path, settings)
    norm = _key(out_path)
    if norm in session["written"]:
        report["errors"].append("Another clip of this export (%s) already wrote %s. Two clips with the same name would "
                                "overwrite each other in the output folder; rename one."
                                % (os.path.basename(session["written"][norm]), out_path))
    for w in report["warnings"][logged:]:
        warn(log, w)
    for n in report["notes"]:
        log("  Note: " + n)
    result["warnings"] = list(report["warnings"])
    if report["errors"]:
        for e in report["errors"]:
            log("  ERROR: " + e)
        result["errors"] = list(report["errors"])
        result["messages"] = list(report["errors"])
        return result
    opts = write_options(settings)
    if clip.get("sync_offset") is not None:
        opts["sync_offset"] = clip["sync_offset"]
    if clip.get("_annotation_times"):
        opts["annotation_times"] = clip["_annotation_times"]
    data = hkx_backend.write_clip(clip, opts)
    for note in hkx_backend.notes_from_last_write():
        log("  Note: " + note)
    result["backend"] = hkx_backend.backend_used()
    for line in hkx_backend.report_warnings():
        msg = "Compression: " + line
        result["warnings"].append(msg)
        warn(log, msg)
    for line in hkx_backend.report_notes():
        log("  Compression note: " + line)
    result["frames"] = len(clip["frames"])
    result["tracks"] = len(clip["bone_names"])
    # Check the bytes before they replace anything: a file that fails is never written.
    if settings.get("verifyAfterExport", True):
        rm = clip.get("root_motion")
        nann = len(clip.get("annotations") or []) + sum(len(v) for v in (clip.get("annotation_tracks") or {}).values())
        problems = verify.structural(data, {"frames": result["frames"], "tracks": result["tracks"], "annotations": nann,
                                            "motion_samples": len(rm["samples"]) if rm else 0,
                                            "blend_hint": clip.get("blend_hint", 0),
                                            # an imported event restored past the end on purpose (annotation_times "keep")
                                            "annotations_outside_ok": clip.get("_annotation_times") == "keep"})
        if problems:
            for p in problems:
                log("  VERIFY PROBLEM: " + p)
            result["errors"] = ["the structural check failed, nothing was written%s: %s"
                                % (" and the existing file was kept" if os.path.exists(out_path) else "", "; ".join(problems[:3]))]
            result["messages"] = list(result["errors"]) + problems
            return result
        log("  Structural check passed")
    if settings.get("verifyWithPreviewer"):
        check_path = "%s.check%d.hkx" % (os.path.splitext(out_path)[0], os.getpid())
        try:
            write_atomic(check_path, data)
            passed, text = verify.previewer(check_path, verify.game_path_for(out_path, clip.get("skeleton")),
                                            settings.get("previewerScript") or None)
        finally:
            if os.path.exists(check_path):
                try:
                    os.remove(check_path)
                except OSError:
                    pass
        for line in (text or "").splitlines():
            log("  previewer: " + line)
        if passed is False:
            result["errors"] = ["the previewer check failed, nothing was written%s" % (
                " and the existing file was kept" if os.path.exists(out_path) else "")]
            result["messages"] = list(result["errors"]) + [(text or "").strip()[:300]]
            return result
    if os.path.exists(out_path) and settings.get("outputMode") == "folder" and settings.get("askBeforeReplacing", True) \
            and not session["replace_all"] and _dialogs_allowed(settings):
        answer = cmds.confirmDialog(title="Fallout 4 HKX Export", message="%s already exists. Replace it?" % out_path,
                                    button=["Replace", "Replace all", "Skip"], defaultButton="Replace",
                                    cancelButton="Skip", dismissString="Skip")
        if answer == "Skip":
            result["errors"].append("skipped: %s exists and was kept" % out_path)
            result["messages"] = list(result["errors"])
            return result
        if answer == "Replace all":
            session["replace_all"] = True
    if os.path.exists(out_path):
        log("  Replacing %s" % out_path)
    write_atomic(out_path, data)
    session["written"][norm] = fbx_path
    result["hkx"] = out_path
    result["bytes"] = len(data)
    result["ms_per_frame"] = (entry["clip"].get("source") or {}).get("ms_per_frame")
    log("  Wrote %s: %d frames, %d tracks, %s, %.1f KB (%s backend)"
        % (out_path, result["frames"], result["tracks"], settings["compression"], len(data) / 1024.0, result["backend"]))
    ok = True
    result["ok"] = ok
    if ok and not settings.get("keepFbx", True):
        try:
            os.remove(fbx_path)
            side = os.path.splitext(fbx_path)[0] + SEQUENCE_SIDECAR_SUFFIX
            if os.path.exists(side):
                os.remove(side)
            log("  Deleted the intermediate FBX")
        except Exception as e:
            log("  Could not delete %s: %s" % (fbx_path, e))
    return result


def _entry_is_stale(entry, fbx_path):
    """True when a parked entry does not belong to the FBX the exporter just wrote."""
    want = entry.get("fbx_mtime")
    if want is None:
        return False
    try:
        return abs(os.path.getmtime(fbx_path) - want) > 1e-3
    except OSError:
        return False


def process_files(fbx_paths):
    """Entry point after the export loop. Returns True when every clip was written and verified."""
    del _last_results[:]
    log("=" * 60)
    settings = export_settings_now()
    log("FALLOUT 4 HKX EXPORT: %d clip(s), %s, skeleton %s, kind %s"
        % (len(fbx_paths or []), settings["compression"], settings["skeleton"], settings["animationKind"]))
    if exporter_bake_from_constraints_is_on():
        log("NOTE: Bake from Constraints is ticked in the exporter. The Fallout 4 process never needs it. "
            "With the hook patch it is skipped; without the patch it has already baked the scene's joints.")
    refused = exporter_option_errors()
    t0 = time.time()
    session = {"written": {}, "replace_all": False}
    wanted = set(_key(p) for p in fbx_paths or [])
    for path in fbx_paths or []:
        log("-" * 40)
        log("CLIP: %s" % os.path.basename(path))
        entry = _pending.pop(_key(path), None)
        try:
            if refused:
                raise RuntimeError(" ".join(refused))
            if entry is not None and _entry_is_stale(entry, path):
                log("  The sample parked for this file belongs to an earlier export (the FBX changed since); sampling again.")
                entry = None
            if entry is None:
                entry = _sample_without_hook(path, settings)
            if "error" in entry:
                raise RuntimeError("sampling failed in the export loop: %s" % entry["error"])
            _last_results.append(export_one(path, entry, settings, session))
        except Exception as e:
            log("  FAILED: %s" % e)
            log(traceback.format_exc())
            _last_results.append({"fbx": path, "hkx": None, "ok": False, "messages": [str(e)], "warnings": [], "errors": [str(e)]})
    leftovers = [k for k in _pending if k not in wanted]
    if leftovers:
        log("Dropped %d parked sample(s) of clips this export did not finish." % len(leftovers))
    _pending.clear()
    good = [r for r in _last_results if r["ok"]]
    bad = [r for r in _last_results if not r["ok"]]
    nwarn = sum(len(r.get("warnings") or []) for r in _last_results)
    log("=" * 60)
    log("FALLOUT 4 HKX EXPORT COMPLETE: %d written, %d failed, %d warning(s), %.2f s"
        % (len(good), len(bad), nwarn, time.time() - t0))
    backends = sorted(set(r.get("backend") for r in good if r.get("backend")))
    if backends:
        log("BACKEND: %s" % ", ".join(backends))
    _show_summary(good, bad, settings)
    return not bad


def last_results():
    return list(_last_results)


def _show_summary(good, bad, settings):
    if not _dialogs_allowed(settings):
        return
    lines = ["Fallout 4 HKX export", "", "Written: %d" % len(good), "Failed: %d" % len(bad)]
    for r in bad:
        lines.append("")
        lines.append("%s: %s" % (os.path.basename(r["fbx"]), "; ".join(r["messages"][:2])))
    warned = [r for r in good if r.get("warnings")]
    for r in warned[:6]:
        lines.append("")
        lines.append("%s, %d warning(s): %s" % (os.path.basename(r["fbx"]), len(r["warnings"]), r["warnings"][0][:200]))
        # The bone length warning is always shown: it changes what the clip looks like in game.
        for w in r["warnings"][1:]:
            if w.startswith("Bone lengths:"):
                lines.append(w[:320])
    try:
        cmds.confirmDialog(title="Fallout 4 HKX Export", message="\n".join(lines), button=["OK"],
                           defaultButton="OK", cancelButton="OK", dismissString="OK",
                           icon="warning" if (bad or warned) else "information")
    except Exception:
        pass


def selected_bone_names():
    """HKX bone names of the selected game joints, in skeleton order (for the partial export list)."""
    out = []
    for j in scenemod.skeleton_joints(cmds.ls(selection=True, type="joint", long=True) or []):
        if cmds.attributeQuery("fo4HkxIndex", node=j, exists=True) and cmds.getAttr(j + ".fo4HkxIndex") >= 0:
            out.append((cmds.getAttr(j + ".fo4HkxIndex"), cmds.getAttr(j + ".fo4HkxBoneName") or j.split("|")[-1].split(":")[-1]))
    return [n for _i, n in sorted(set(out))]
