"""Import Fallout 4 HKX animation into Maya.

Two targets:

    import_to_skeleton(path_or_clip, options)   keys on the game skeleton joints, exact per frame.
                                                For a bare skeleton (the base scene). On a rig the
                                                game joints are driven, and driven channels are skipped.
    import_to_rig(path_or_clip, mapping, options)  keys on rig controls. Builds a temporary keyed
                                                skeleton, constrains controls to it through a JSON
                                                mapping table, bakes the controls and deletes the
                                                temporary skeleton, all in one undo chunk.

    verify_rig_import(path_or_clip, ...)        imports onto the rig, samples the game joints back
                                                and reports the per bone error. Run this when the
                                                rig is ready.

The Qt window is in importer_ui.py (show_import_ui).

Undo: one Ctrl+Z removes an import, and redo brings it back. The keys are written
with setKeyframe on the curve nodes, which is an ordinary undoable command. It is slower
than writing through the API and it needs no plugin.

Progress and cancel: options["progress"] is a callable(fraction, text). When it returns
False the import stops with ImportCancelled and what it did so far is undone.
"""
import json
import math
import os

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import maya.cmds as cmds
import maya.mel as mel

from . import annotations as annmod
from . import bone_offsets
from . import clip as clipmod
from . import hkx_backend
from . import import_record
from . import motion
from . import qsmath as qm
from . import rig_twist
from . import scene as scenemod
from . import skeleton_data
from . import space_switch
from . import zero_pose

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DEFAULT_MAPPING = os.path.join(DATA_DIR, "control_map_advancedskeleton.json")
TEMP_GROUP = "fo4_import_tmp_GRP"
ROOT_MOTION_ATTR = "fo4ImportedRootMotion"

DEFAULT_OPTIONS = {
    "skeleton": "auto",           # "auto", "3rd", "1st" (the target decides human or power armor)
    "namespace": None,            # None: work it out
    "start_frame": 0.0,           # scene frame of the clip's first frame
    "fps_mode": "set",            # "set": switch the scene to the clip rate when it is a common rate (STANDARD_RATES);
                                  # for any other rate (6, 28.8, 300.43 fps) the scene rate stays and the clip's own
                                  # frames are keyed at their exact times, as "keep_timing" does, with a note. Never
                                  # resamples. "resample": resample the clip to target_fps (the scene is set to it) or,
                                  # without target_fps, to the scene rate. "keep_timing": keep the scene rate and key
                                  # each clip frame at its own time (28.8 fps keys at 0, 1.0417, 2.0833 ...); the
                                  # exporter writes such a clip back at its own rate and frame count
    "target_fps": None,           # rate for fps_mode "resample"; None means the scene rate
    "translation": "animated",    # "animated": key axes that move, set the others once. "always". "never"
    "scale": "animated",
    "root_motion": "bake",        # "bake": put the reference frame onto Root. "in_place": leave Root as stored
    "additive": "auto",           # additive clips (blend hint 1 or 2) store deltas, not a pose. "auto": "base" on a rig,
                                  # "raw" on the bare skeleton. "base": compose the deltas onto a base pose with the
                                  # library's formula for the hint, so the rig shows a pose; the import record keeps
                                  # the base and the exporter removes it again. "raw": key the stored deltas (bare
                                  # skeleton only; a rig cannot hold them and the import refuses). "on_rest" is the
                                  # older name of "base" with the reference pose
    "additive_base": "reference", # base pose for "base": "reference" (the skeleton.hkx reference pose of the clip's
                                  # skeleton) or "clip" (additive_base_clip at additive_base_frame: vanilla additive
                                  # clips are first frame deltas of the matching non additive clip)
    "additive_base_clip": None,
    "additive_base_frame": 0,
    "empty_annotations": "keep",  # events with empty text (Havok Content Tools writes some): "keep" (bookmarks with no
                                  # name, exported again as they came) or "drop" (left out, listed in the notes)
    "key_reduction": "static",    # after a rig import: "off"; "static" (a channel that holds one value over the clip
                                  # keeps a key at each end, exact); "extras" (also removes keys within 0.001 units and 0.01
                                  # degrees on the FO4 extra controls: anim objects, weapon parts, camera)
    "skeleton_ask": None,         # callable(kind, confidence, reason) -> "1st", "3rd" or None (cancel), asked when the
                                  # skeleton is "auto" and the evidence is weak or conflicts
    "annotations": True,          # create timeline bookmarks
    "replace_bookmarks": False,   # delete bookmarks inside the clip range first
    "bake_weapon_control": True,  # with a weapon in the scene: the weapon's animation goes onto the weapon controller
                                  # (the sphere, weapon_control.bake_to_offset) and Weapon_R stays at rest
    "zero_pose": True,            # rigs with zero pose groups (human 2.2.8, power armor 2.2.6-pa): the pose each weapon
                                  # control, anim object control and IK hand has on the clip's first frame goes into the
                                  # control's group, so the control's keys start at zero and stay away from gimbal lock
                                  # (zero_pose). False: the groups go to zero and the controls are keyed in their rest
                                  # frames, as on older rigs. The game bones are the same either way
    "exporter_clip": True,        # add a clip entry (the file's name, the imported range) to the Hax Game Exporter's list
    "paired_placement": True,     # rig import of a paired clip: stand the character where its SyncAnimOffset puts it, with
                                  # the master control (only when that control is at rest and has no keys)
    "missing_tracks": "leave",    # bones the clip does not animate: "leave" or "rest"
    "set_playback_range": True,
    # rig import only
    "mode": "mixed",              # preset for every limb: "fk" (all FK), "ik" (all IK), "mixed" (the mapping's
                                  # default per limb: arms FK, legs IK)
    "limb_modes": {},             # per limb, on top of the preset: {"arm_L": "ik", "arm_R": "fk", "leg_L": "ik",
                                  # "leg_R": "fk"}. See LIMBS. The spine is always FK, see SPINE_NOTE.
    "bake_other_mode": False,     # also key the controls of the mode a limb is not in (FK controls when it is in
                                  # IK and the reverse), so the limb can be switched on any frame without a pop
    "twist": "zero_autotwist",    # "zero_autotwist": zero twist controls, leave autotwist on.
                                  # "bake": autotwist off, key each ring's twistOffset from the clip's twist bones
    "weapon_space": "default",    # space of the space-switchable controls for the bake: "default" (each control's
                                  # default, where its channels equal the clip's local tracks), a space name such
                                  # as "World" for the weapon controls (parts stay on their default), or "keep"
    "restore_weapon_space": False,  # afterwards, move each control back to the space it had, world motion kept
    "hands_follow_weapon": "off", # rig 2.2.2: IK hands in Weapon space after the bake, so the weapon control carries them.
                                  # "off", "both", "right", "left", or "grip" (the hands that grip the weapon in the clip,
                                  # weapon_grip.measure). An arm in FK keeps its hand as it is. The weapon control is baked
                                  # in COG (or World when weapon_space says World); a hand space there is refused.
    "weapon_rest": "auto",        # Main.weaponRest, which decides what zero means on the weapon part controls:
                                  # "auto" (first person for a first person clip, else third person), "keep",
                                  # or an enum name
    "progress": None,             # callable(fraction, text). Return False to cancel.
    "zero_controls_first": True,  # put mapped controls at zero before measuring constraint offsets
    "reset_rig_state": True,      # controls that move game bones without being baked (HipSwinger_M, FKSub and
                                  # IKSub controls, finger curls, IK length and stretch) go to their manifest default
    "fixup_pass": True,           # after the bake, re-match controls whose game bone is still off the clip, frame
                                  # by frame (an IK chain can evaluate late inside the bake, see _fixup_pass)
    "fix_twist_wrap": True,       # call fo4_rig_tools.fix_twist_wrap on both arms when the rig tools have it
    "bone_offsets": True,         # a bone the clip holds off its skeleton's rest pose, and the rig cannot translate, gets
                                  # that offset on its game joint (bone_offsets). False: the rig's own lengths, as before
    "fidelity": True,             # sample the game joints afterwards and compare them with the clip
    "preset": None,               # "exact" or "animator", see PRESETS. Options given explicitly win.
    "control_namespace": None,
    "keep_temp": False,
}

# Two ways to bring a clip onto the rig. The text is what the importer panel shows.
PRESETS = {
    "exact": {
        "label": "Exact copy of the clip",
        "options": {"mode": "fk", "limb_modes": {}, "twist": "bake", "bake_other_mode": False, "key_reduction": "static"},
        "expect": ("Every limb in FK and twist keyed from the clip: game bones match the clip to about 0.001 degrees, "
                   "hands and feet to about 0.006 units. footLock stays at the rig default. A bone the clip holds at another "
                   "length than the rig's rest pose gets a Bone Offset on its game joint, listed after the import. Bone "
                   "scale is not reproduced."),
    },
    "animator": {
        "label": "Animator friendly",
        "options": {"mode": "ik", "limb_modes": {}, "twist": "zero_autotwist", "bake_other_mode": False, "key_reduction": "extras"},
        "expect": ("Every limb in IK and autotwist on, so the clip is easy to edit. Hands and feet stay within 0.02 units. "
                   "Arm roll matches the clip closely: first person arms within 0.2 degrees on 95 percent of frames, third "
                   "person within 18 (52 at worst, where the IK chain sets the roll of a bent arm), and on frames where a "
                   "limb is fully straight the pole is turned until the upper bone's roll matches the clip (within 0.01 degrees on "
                   "the 60 clip check, arms and legs). "
                   "The upper arm twist bones are left to the rig's rule: about 19 degrees off on a typical third person clip "
                   "and 25 to 30 on a first person one. Use Exact copy when the export must match the clip, and for first "
                   "person clips."),
    },
}

LIMBS = ("arm_L", "arm_R", "leg_L", "leg_R")
LIMB_LABELS = {"arm_L": "Left arm", "arm_R": "Right arm", "leg_L": "Left leg", "leg_R": "Right leg"}
SPINE_NOTE = ("The spine is imported in FK. The AdvancedSkeleton IK spine places three bones from a curve "
              "between two controls, so it cannot reproduce three independent bone rotations from a clip.")

# Rig state the import sets explicitly, so the result does not depend on what the scene had.
# A mapping file may override any of these under the same key in lower case.
FIXED_BLENDS = [{"attr": "FKIKSpine_M.FKIKBlend", "value": 0}]          # spine in FK
IK_ZERO_ATTRS = ("roll", "swivel")                                       # on IK controls: foot roll and swivel off
IK_ZERO_CONTROLS = {"leg_L": ["RollHeel_L", "RollToes_L", "RollToesEnd_L"],
                    "leg_R": ["RollHeel_R", "RollToes_R", "RollToesEnd_R"]}
IK_SPACE_PREFIXES = ("follow", "lock")                                   # AS follow attributes, set to their defaults
LIMB_DEFAULT_ATTRS = ("footLock",)                                       # on the FKIK switch node, left at the rig default


def weapon_rest_plug(namespace=""):
    """The rig's weapon rest switch (Main.weaponRest on the FO4 rig), named by fo4RigInfo.weaponRestAttr. None when absent."""
    for info in (_ctrl_name(namespace, scenemod.RIG_INFO), scenemod.RIG_INFO):
        if cmds.objExists(info) and cmds.attributeQuery("weaponRestAttr", node=info, exists=True):
            name = cmds.getAttr(info + ".weaponRestAttr") or ""
            for cand in (_ctrl_name(namespace, name), name):
                if "." in cand and cmds.objExists(cand):
                    return cand
    for cand in (_ctrl_name(namespace, "Main.weaponRest"), "Main.weaponRest"):
        if cmds.objExists(cand):
            return cand
    return None


def resolve_limb_modes(mapping, opts):
    """{"arm_L": "fk" or "ik", ...} from the preset in opts["mode"] and the per limb choices."""
    out = {}
    for limb, info in mapping.get("limbs", {}).items():
        if opts["mode"] in ("fk", "ik"):
            mode = opts["mode"]
        else:
            mode = info.get("default_mode", "fk")
        mode = (opts.get("limb_modes") or {}).get(limb, mode)
        out[limb] = "ik" if str(mode).lower() == "ik" else "fk"
    return out


def _default_value(plug):
    node, attr = plug.rsplit(".", 1)
    try:
        return (cmds.attributeQuery(attr, node=node, listDefault=True) or [None])[0]
    except Exception:
        return None


# Append mode (batch import): (first, last) scene frame of the clip being imported. Key removal is
# then limited to that range and curves are added to instead of replaced, so clips imported
# earlier on the same timeline stay. None means an ordinary import, which replaces the animation.
_APPEND = {"range": None}


def _cut(plug):
    """Remove a plug's keys: all of them, or in append mode only those inside the clip's range."""
    rng = _APPEND["range"]
    if rng is None:
        cmds.cutKey(plug, clear=True)
    else:
        cmds.cutKey(plug, time=(rng[0] - 1e-3, rng[1] + 1e-3), clear=True)


def _set_and_key(plug, value, time, report_list=None, label=None, failures=None):
    """Remove the plug's keys, set it, and key it once when it is a keyable channel.

    A setting that is not keyable (Main.weaponRest is a channel box setting) is set, not keyed,
    and the report line says so. Returns False when it cannot be set; failures, when given,
    receives the reason."""
    try:
        if not cmds.getAttr(plug, settable=True):
            if failures is not None:
                failures.append("%s is locked or driven" % plug.split("|")[-1])
            return False
        _cut(plug)
        cmds.setAttr(plug, value)
        node, attr = plug.rsplit(".", 1)
        # A proxy attribute (the IK controls' antiPop drives IKdistance*Shape.antiPop) would put the key on
        # a node that is not a control: set it, do not key it.
        try:
            proxy = bool(cmds.addAttr(plug, query=True, usedAsProxy=True))
        except Exception:
            proxy = False
        keyed = bool(cmds.getAttr(plug, keyable=True)) and not proxy
        if keyed:
            cmds.setKeyframe(plug, time=time, value=value)
        if report_list is not None:
            report_list.append("%s = %g%s" % (label or plug.split("|")[-1], value, "" if keyed else " (a setting, not keyed)"))
        return True
    except Exception as e:
        if failures is not None:
            failures.append("%s: %s" % (plug.split("|")[-1], e))
        return False


_TIME_UNITS = {15: "game", 24: "film", 25: "pal", 30: "ntsc", 48: "show", 50: "palf", 60: "ntscf"}
# Rates fps_mode "set" switches the scene to. Any other rate keeps the scene rate and the clip's exact timing:
# a 6 fps clip must not turn the whole scene into 6 fps without the user choosing it.
STANDARD_RATES = (24.0, 25.0, 30.0, 48.0, 50.0, 60.0, 120.0)


class ImportCancelled(RuntimeError):
    """Raised when the progress callback asks to stop. The import undoes its own work."""


def _tick(opts, fraction, text):
    cb = opts.get("progress")
    if cb is not None and cb(max(0.0, min(1.0, fraction)), text) is False:
        raise ImportCancelled("Import cancelled")


def _roll_back(log):
    """Undo the chunk a cancelled import just closed."""
    try:
        if cmds.undoInfo(query=True, state=True):
            cmds.undo()
            log("Cancelled. The scene is back to where it was.")
        else:
            log("Cancelled. Undo is off in this session, so the partial import stays in the scene.")
    except Exception as e:
        log("Cancelled, and the roll back failed: %s" % e)


def _commit_key_records():
    """Kept for callers. Key writes are ordinary undoable commands now, so there is nothing to commit."""
    return True


_KEY_RECORDS = []


def merged_options(options=None):
    """Defaults, then the preset's options when options["preset"] names one, then the options given."""
    out = dict(DEFAULT_OPTIONS)
    preset = (options or {}).get("preset")
    if preset:
        if preset not in PRESETS:
            raise ValueError("unknown import preset %r, use one of %s" % (preset, ", ".join(sorted(PRESETS))))
        out.update(PRESETS[preset]["options"])
    out.update(options or {})
    return out


def _scene_fps():
    try:
        fps = float(mel.eval("currentTimeUnitToFPS"))
        return fps if fps > 0 else 30.0
    except Exception:
        return 30.0


MAX_SCENE_FPS = 240.0


def _set_scene_fps(fps):
    """Switch the scene to a frame rate. Returns False when Maya has no such time unit (28.8 fps, 0.73 fps)."""
    unit = _TIME_UNITS.get(int(round(fps))) if abs(fps - round(fps)) < 1e-6 else None
    try:
        cmds.currentUnit(time=unit or ("%gfps" % fps))
        return abs(_scene_fps() - fps) < 1e-6
    except Exception:
        return False


def load_clip(path):
    return hkx_backend.read_clip(path)


class ImportRefused(ValueError):
    """The clip cannot be brought onto this target as asked. Nothing is changed (the import undoes itself)."""


def _first_frame_match(clip, reference_pose):
    """How many of the clip's tracks hold their bone's reference translation (within 0.05 units) on frame 0."""
    if not clip.get("frames"):
        return 0
    row, n = clip["frames"][0], 0
    for t, b in enumerate(clip["bone_indices"]):
        if b < len(reference_pose) and qm.v_len(qm.v_sub(tuple(row[t][0]), tuple(reference_pose[b][0]))) < 0.05:
            n += 1
    return n


def target_family(opts):
    """"pa" when the character the import goes onto (opts["namespace"]) is on the power armor skeleton, else "human".
    opts["skeleton_family"] overrides the scene (tests, callers without a scene)."""
    forced = (opts or {}).get("skeleton_family")
    if forced in ("human", "pa"):
        return forced
    try:
        return scenemod.find_game_skeleton(namespace=(opts or {}).get("namespace")).family
    except Exception:
        return "human"


def wrong_family_message(clip, view):
    """A refusal for a human third person clip that is about to go onto the power armor skeleton, else None.

    Bone indices 92 to 94 name other bones there (Back_Armor, Tank_Armor and Pauldron_Armor instead of the rib helpers and
    CamTarget) and the proportions differ, so the clip would be keyed onto the wrong bones. Judged by the first frame:
    a normal clip holds its skeleton's reference translations on most tracks. Additive clips (differences, no pose),
    first person clips (the two families share that skeleton) and clips of under 20 tracks are let through."""
    idx = clip.get("bone_indices") or []
    if view != "3rd" or int(clip.get("blend_hint", 0) or 0) or len(idx) < 20 or max(idx) >= skeleton_data.HUMAN_THIRD_BONES:
        return None
    human = _first_frame_match(clip, skeleton_data.get("3rd").reference_pose)
    armor = _first_frame_match(clip, skeleton_data.get("pa3rd").reference_pose)
    if human <= armor:
        return None
    return ("This is a human third person clip (on its first frame %d of %d tracks hold the human reference translations, %d the "
            "power armor ones) and the target is the power armor skeleton, which has other bones at 92 to 94 and other "
            "proportions. Use the power armor retarget tool to bring a human clip onto the armor. Nothing was changed."
            % (human, len(idx), armor))


def foreign_skeleton_message(clip):
    """A refusal when the clip animates bones the human skeletons do not have (an index past the third person skeleton's
    95 bones), naming the skeleton its first frame matches, else None. Asked only when the target is a human rig or
    skeleton; the power armor rig takes such clips. The vanilla
    _1stperson\\animations\\submachinegun\\submachinegun\\wpnreload.hkx is one: 109 tracks on the power armor skeleton (83 of
    109 tracks hold the power armor reference translations, 10 the human ones), so Auto read it as third person and the
    arms came out 18 units off."""
    idx = clip.get("bone_indices") or []
    human3 = skeleton_data.get("3rd").reference_pose
    if not idx or max(idx) < len(human3):
        return None
    counts = {"the human third person skeleton (95 bones)": _first_frame_match(clip, human3),
              "the human first person skeleton (94 bones)": _first_frame_match(clip, skeleton_data.get("1st").reference_pose)}
    pa = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "maya_fo4_pa", "data", "skeleton_pa_3rd.json")
    if os.path.isfile(pa):
        try:
            with open(pa) as fh:
                counts["the power armor skeleton (110 bones)"] = _first_frame_match(clip, json.load(fh)["reference_pose"])
        except Exception:
            pass
    best = max(counts, key=counts.get)
    what = ("it is a power armor clip" if "power armor" in best and counts[best] > len(idx) // 2
            else "it belongs to another skeleton")
    return ("This clip animates %d tracks with bone indices up to %d, and the human skeletons have 94 (first person) and 95 (third "
            "person) bones, so it cannot go onto the human rig or skeleton in either view: %s. On its first frame %s. A power "
            "armor clip imports onto the power armor rig (FO4_PA_Rig_Final.ma). Nothing "
            "was changed." % (len(idx), max(idx), what, ", ".join("%d of %d tracks hold the reference translations of %s"
                                                                  % (n, len(idx), k) for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))))


def resolve_skeleton(clip, path, opts, note):
    """The skeleton kind for this import. The family, human or power armor, is the target's (target_family); the view,
    first or third person, is an explicit choice when there is one, else Auto uses the binding, the path and then the
    clip's content (skeleton_data.guess_kind_detail), and asks through opts["skeleton_ask"] when the evidence is weak
    or conflicts (else it says so in the notes). A clip of the other family is refused."""
    want = opts.get("skeleton") or "auto"
    info = clip.setdefault("_import_info", {})
    fam = target_family(opts)
    if fam == "human":
        foreign = foreign_skeleton_message(clip)
        if foreign:
            raise ImportRefused(foreign)
    if want in skeleton_data.KINDS:
        kind, reason = skeleton_data.view(want), "chosen by hand"
    else:
        kind, conf, why = skeleton_data.guess_kind_detail(path or (clip.get("source") or {}).get("path"), clip,
                                                          skeleton_data.kind_for(fam, "3rd"))
        reason = why
        if conf in ("weak", "conflict"):
            ask = opts.get("skeleton_ask")
            if ask is not None:
                answer = ask(kind, conf, why)
                if answer not in ("1st", "3rd"):
                    raise ImportCancelled("Import cancelled at the skeleton question")
                kind, reason = answer, "chosen when asked (%s)" % why
            else:
                note("Skeleton: %s person, %s (%s). Set the skeleton by hand if that is wrong."
                     % ("first" if kind == "1st" else "third", "the evidence conflicts" if conf == "conflict" else "a weak guess", why))
    if fam == "pa":
        wrong = wrong_family_message(clip, kind)
        if wrong:
            raise ImportRefused(wrong)
        kind = skeleton_data.kind_for("pa", kind)
        if kind == "pa1st":
            note("Power armor first person: the game's first person armor skeleton is the human first person skeleton (94 "
                 "bones, human proportions). The clip's rotations and its free translations go onto the armor rig; bones the "
                 "rig drives in rotation only keep the armor's lengths in the scene, and an export writes the first person "
                 "skeleton's lengths. L_RibHelper and R_RibHelper have no joint on this rig: an export writes them at their "
                 "reference pose.")
    clip["skeleton"] = kind
    info["skeleton"] = kind
    info["skeletonReason"] = reason
    return kind


def _additive_base(clip, kind, opts):
    """(base row per track, description) for composing an additive clip. Raises ImportRefused."""
    skel = skeleton_data.get(kind)
    count = len(skel.reference_pose)
    if clip["bone_indices"] and max(clip["bone_indices"]) >= count:
        raise ImportRefused("This clip animates bone %d, and the %s person skeleton has bones 0 to %d only, so the clip belongs to "
                            "another skeleton. Set the skeleton to %s person or Auto." % (
                                max(clip["bone_indices"]), skeleton_data.person(kind), count - 1,
                                "third" if skeleton_data.is_first(kind) else "first"))
    base = "reference" if opts.get("additive") == "on_rest" else (opts.get("additive_base") or "reference")
    if base == "reference":
        return [skel.reference_pose[i] for i in clip["bone_indices"]], {"base": "reference"}
    if base != "clip":
        raise ImportRefused("Unknown additive base %r: use \"reference\" or \"clip\"." % (base,))
    path = opts.get("additive_base_clip")
    if not path:
        raise ImportRefused("Additive base \"clip\" needs a base clip (additive_base_clip). Pick the non additive clip this one "
                            "was made from, or use the reference pose.")
    try:
        bc = load_clip(path)
    except Exception as e:
        raise ImportRefused("The base clip %s could not be read (%s)." % (path, e))
    if int(bc.get("blend_hint", 0)):
        raise ImportRefused("The base clip %s is itself additive (blend hint %d). Pick a normal clip as the base."
                            % (os.path.basename(path), bc.get("blend_hint")))
    name = os.path.basename(path)
    if bc["bone_indices"] and max(bc["bone_indices"]) >= count:
        raise ImportRefused("The base clip %s is a third person clip: it animates bone %d, which the first person skeleton of "
                            "this clip does not have. Pick a first person base clip." % (name, max(bc["bone_indices"])))
    # The view of the base clip, judged like an Auto import judges a clip (binding, path, Neck pose). A clear mismatch
    # refuses; a weak or conflicting guess that differs is accepted with a warning that names the evidence.
    base_kind, conf, why = skeleton_data.guess_kind_detail(path, bc, skeleton_data.kind_for(skeleton_data.family(kind), "3rd"))
    view = {"1st": "first", "3rd": "third", "pa1st": "first", "pa3rd": "third"}
    warning = None
    if base_kind != skeleton_data.view(kind):
        if conf in ("certain", "strong"):
            raise ImportRefused("The base clip %s is a %s person clip (%s) and this clip is %s person. The rig would show a pose "
                                "built on the wrong base. Pick a %s person base clip." % (name, view[base_kind], why, view[kind], view[kind]))
        warning = ("The base clip %s may be a %s person clip (%s), and this clip is %s person. Check the pose on the rig; if it "
                   "looks wrong, pick a %s person base clip." % (name, view[base_kind], why, view[kind], view[kind]))
    raw = opts.get("additive_base_frame") or 0
    try:
        frame_f = float(raw)
    except (TypeError, ValueError):
        raise ImportRefused("Base frame %r is not a number. Give a whole frame of the base clip." % (raw,))
    if frame_f != int(frame_f):
        raise ImportRefused("Base frame %g is not a whole frame. The base pose is one stored frame of %s: give a whole number "
                            "from 0 to %d." % (frame_f, name, len(bc["frames"]) - 1))
    frame = int(frame_f)
    if not 0 <= frame < len(bc["frames"]):
        raise ImportRefused("Base frame %d is outside the base clip %s, which has frames 0 to %d."
                            % (frame, name, len(bc["frames"]) - 1))
    track_of = {b: t for t, b in enumerate(bc["bone_indices"])}
    row = bc["frames"][frame]
    out = [row[track_of[b]] if b in track_of else skel.reference_pose[b] for b in clip["bone_indices"]]
    desc = {"base": "clip", "baseClip": path, "baseFrame": frame}
    if warning:
        desc["warning"] = warning
    return out, desc


def compose_additive_for_import(clip, kind, opts, target, note):
    """Bring an additive clip (blend hint 1 or 2) into a form the target can show, or refuse.

    On a rig ("auto" or "base") the deltas are composed onto a base pose with the library's formula
    for the hint (fo4hkx.ops.apply_additive); the base goes into the import record so the
    exporter can remove it again. "raw" keys the deltas themselves, which only the bare skeleton
    can hold."""
    hint = int(clip.get("blend_hint", 0))
    info = clip.setdefault("_import_info", {})
    if hint == 0:
        return clip
    if hint not in (1, 2):
        raise ImportRefused("The clip's blend hint is %d; only 0 (normal), 1 and 2 (additive) exist." % hint)
    mode = opts.get("additive") or "auto"
    if mode == "auto":
        mode = "base" if target == "rig" else "raw"
    if mode == "on_rest":
        mode = "base"
    label = "blend hint %d, %s" % (hint, "differences in the bone's own space" if hint == 2 else "differences in the parent's space")
    if mode == "raw":
        if target == "rig":
            raise ImportRefused("This clip is additive (%s): it stores differences from a base pose, not a pose. The rig cannot "
                                "hold them as they are, so nothing was imported. Use \"Show on a base pose\" (the default) to "
                                "see it on the rig, or import onto the bare game skeleton to key the stored values." % label)
        info["additive"] = {"hint": hint, "mode": "raw"}
        note("Additive clip (%s): the stored differences are keyed as they are. They are not a pose; an export with the "
             "animation kind on auto writes them back unchanged with blend hint %d." % (label, hint))
        return clip
    if mode != "base":
        raise ImportRefused("Unknown additive option %r." % (mode,))
    base_row, desc = _additive_base(clip, kind, opts)
    if desc.get("warning"):
        note("WARNING: " + desc["warning"])
    out = motion.compose_additive(clip, base_row, hint)
    desc.update({"hint": hint, "mode": "base", "basePose": [[list(T), list(R), list(S)] for T, R, S in base_row]})
    info["additive"] = desc
    where = ("the reference pose" if desc["base"] == "reference"
             else "frame %d of %s" % (desc["baseFrame"], os.path.basename(desc["baseClip"])))
    note("Additive clip (%s): composed onto %s so the rig shows a pose. The import record keeps that base; an export with "
         "the animation kind on auto removes it again and writes differences with blend hint %d, so an untouched clip "
         "comes back as it was and an edit becomes an edited difference." % (label, where, hint))
    return out


def _empty_annotations(clip, opts, note):
    """Events with empty text: count and frames, then keep or drop them (opts["empty_annotations"])."""
    fps = float(clip["fps"])
    found = []
    tracks = [(0, clip.get("annotations") or [])] + sorted((clip.get("annotation_tracks") or {}).items(), key=lambda kv: int(kv[0]))
    for track, events in tracks:
        for t, text in events:
            if not str(text or "").strip():
                found.append((int(track), float(t)))
    info = clip.setdefault("_import_info", {})
    spaced = [(int(track), float(t), text) for track, events in tracks for t, text in events
              if str(text or "").strip() and any(ch.isspace() for ch in str(text))]
    if spaced:
        note("%d event(s) have spaces or line breaks in their text, as the source stores them (%s). They are kept as they came, and an "
             "export writes them back unchanged while you leave the text alone." % (len(spaced), ", ".join(repr(x) for _k, _t, x in spaced[:3])))
    if not found:
        return
    frames = sorted(set(int(round(t * fps)) for _k, t in found))
    drop = opts.get("empty_annotations", "keep") == "drop"
    info["emptyAnnotations"] = {"count": len(found), "frames": frames, "kept": not drop}
    if drop:
        clip["annotations"] = [(t, x) for t, x in clip.get("annotations") or [] if str(x or "").strip()]
        if clip.get("annotation_tracks"):
            clip["annotation_tracks"] = {k: [(t, x) for t, x in v if str(x or "").strip()] for k, v in clip["annotation_tracks"].items()}
        note("%d event(s) with empty text were dropped (frames %s). An export writes the clip without them."
             % (len(found), ", ".join(str(f) for f in frames)))
    else:
        note("%d event(s) have empty text (frames %s). They are kept as bookmarks without a name, and an export writes them "
             "back as they came. Tick \"Drop events with empty text\" to leave them out."
             % (len(found), ", ".join(str(f) for f in frames)))


def prepare_clip(clip_or_path, opts, log, notes=None, target="skeleton"):
    """Read the clip and apply the options that do not depend on the scene.

    notes, when given, collects the lines that change what the animator gets (skeleton guess,
    additive composition, resampling, zero scale holds, empty events); they are also logged.
    target is "rig" or "skeleton": additive clips are composed onto a base pose for a rig."""
    def note(text):
        log(text)
        if notes is not None:
            notes.append(text)
    path = clip_or_path if isinstance(clip_or_path, str) else None
    clip = load_clip(clip_or_path) if isinstance(clip_or_path, str) else clipmod.copy_clip(clip_or_path)
    if clip.get("annotation_tracks"):
        clip["annotation_tracks"] = {k: list(v) for k, v in clip["annotation_tracks"].items()}
    clip["_import_info"] = source_info(clip, path)
    kind = resolve_skeleton(clip, path, opts, note)
    info = clip["_import_info"]
    clip = compose_additive_for_import(clip, kind, opts, target, note)
    clip["_import_info"] = info
    if clip.get("root_motion"):
        rm = clip["root_motion"]
        dur = (len(clip["frames"]) - 1) / float(clip["fps"])
        if rm.get("duration") is not None and abs(float(rm["duration"]) - dur) > 1e-4:
            note("The clip's reference frame states %.4f s and the animation lasts %.4f s. An export writes %.4f s, unless the "
                 "imported reference frame is written back unchanged." % (float(rm["duration"]), dur, dur))
            info["referenceFrameDuration"] = float(rm["duration"])
        if opts["root_motion"] == "bake":
            if 0 in clip["bone_indices"]:
                clip = motion.apply_motion(clip)
            else:
                log("Root motion stays in place: the clip has no Root track to bake it onto")
        else:
            log("Root motion left in place (%d samples kept on the Root joint as %s)" % (len(clip["root_motion"]["samples"]), ROOT_MOTION_ATTR))
    if 0 in clip["bone_indices"] and clip["frames"]:
        T, R, S = clip["frames"][0][clip["bone_indices"].index(0)]
        info["rootFirstFrame"] = [list(T), list(R), list(S)]
        # Root on the last frame too: the exporter tells a placement of the whole clip (first and last frame moved alike,
        # removed by Align to Root) from an edit of the first frame (kept) by comparing both (audit A12, N6).
        T, R, S = clip["frames"][-1][clip["bone_indices"].index(0)]
        info["rootLastFrame"] = [list(T), list(R), list(S)]
    held = hold_rotation_on_zero_scale(clip)
    if held:
        note("%d track(s) scale a bone to zero on some frames (%s). A zero scale holds no rotation, so those frames keep "
             "the rotation of the frame before." % (len(held), ", ".join("%s: %d frames" % kv for kv in sorted(held.items())[:4])))
    _empty_annotations(clip, opts, note)
    if clip.get("sync_offset"):
        so = clip["sync_offset"]
        info["syncOffset"] = [float(v) for v in so]
        note("Paired clip: its SyncAnimOffset (translation %.3f, %.3f, %.3f) is kept in the import record. An export with "
             "\"Paired clip\" on auto writes it back unchanged when the clip is untouched, and adjusted to the edited Root "
             "otherwise." % (so[12], so[13], so[14]))
    clip = _apply_frame_rate(clip, opts, note)
    clipmod.make_quaternions_continuous(clip)
    return clip, kind


def hold_rotation_on_zero_scale(clip, eps=1e-6):
    """On frames where a track scales its bone to zero, use the rotation of the frame before.

    A zero matrix holds no rotation, so the decoder returns an arbitrary one (180 degrees off
    on the hidden prop of a vanilla pill clip). Frames before the first non zero frame take
    that frame's rotation. Changes the clip in place. Returns {bone name: frames changed}.
    """
    out = {}
    frames = clip["frames"]
    for t, name in enumerate(clip["bone_names"]):
        zero = [min(abs(s) for s in row[t][2]) < eps for row in frames]
        if not any(zero) or all(zero):
            continue
        first = zero.index(False)
        prev = frames[first][t][1]
        for f, row in enumerate(frames):
            T, R, S = row[t]
            if zero[f]:
                row[t] = (T, prev, S)
            else:
                prev = R
        out[name] = sum(zero)
    return out


def _apply_frame_rate(clip, opts, note):
    """Bring the clip to the frame rate the options ask for. Never raises for a positive rate, and
    never resamples unless fps_mode is "resample"."""
    fps = float(clip["fps"])
    if not fps > 0:
        raise ValueError("the clip has no positive frame rate (%r)" % fps)
    sfps = _scene_fps()
    mode = opts.get("fps_mode", "set")
    n = len(clip["frames"])
    if mode == "keep_timing":
        if abs(fps - sfps) > 1e-6:
            clip["_keep_timing"] = True
            note("The scene stays at %g fps. The clip's %d frames at %g fps are keyed at their own times, every %.4f scene frames; "
                 "an export writes them back at %g fps." % (sfps, n, fps, sfps / fps, fps))
        return clip
    if mode == "resample":
        target = float(opts.get("target_fps") or sfps)
        if abs(target - sfps) > 1e-6:
            before = cmds.currentUnit(query=True, time=True)
            if _set_scene_fps(target):
                note("Setting the scene to %g fps" % target)
            else:
                cmds.currentUnit(time=before)
                note("Maya has no time unit for %g fps. The clip is resampled to the scene's %g fps instead." % (target, _scene_fps()))
                target = _scene_fps()
        if abs(fps - target) > 1e-6:
            note("Resampling the clip from %g to %g fps, as asked. The clip's own frames are not kept." % (fps, target))
            clip = clipmod.resample(clip, target)
        return clip
    if abs(fps - sfps) <= 1e-6:
        return clip
    standard = any(abs(fps - r) < 1e-6 for r in STANDARD_RATES)
    if standard:
        before = cmds.currentUnit(query=True, time=True)
        if _set_scene_fps(fps):
            note("Setting the scene frame rate to the clip's %g fps" % fps)
            return clip
        cmds.currentUnit(time=before)
    clip["_keep_timing"] = True
    note("The clip runs at %g fps (%d frames), %s. The scene stays at %g fps and each clip frame is keyed at its own time, "
         "so the timing is exact; an export writes it back at %g fps with %d frames. To change the scene rate, pick "
         "\"Resample the clip to a rate\"." % (fps, n, "not a common rate" if not standard else "a rate Maya could not switch to",
                                              sfps, fps, n))
    return clip


# --------------------------------------------------------------------------- key writing

def _node(name):
    sel = om.MSelectionList()
    sel.add(name)
    return sel.getDependNode(0)


def _channel_state(node, attr):
    """"free", "curve" (driven by an anim curve we may replace) or "driven"/"locked"."""
    plug = "%s.%s" % (node, attr)
    if cmds.getAttr(plug, lock=True):
        return "locked", None
    src = cmds.listConnections(plug, source=True, destination=False, plugs=False) or []
    if not src:
        return "free", None
    if cmds.nodeType(src[0]).startswith("animCurveT"):
        return "curve", src[0]
    return "driven", src[0]


def _write_channel(node, attr, times, values, curve_type, report):
    """Replace the channel's animation with one key per frame. Returns True if written."""
    state, src = _channel_state(node, attr)
    if state in ("locked", "driven"):
        report["skipped_channels"].append("%s.%s (%s)" % (node.split("|")[-1], attr, state))
        return False
    unit = om.MTime.uiUnit()
    fresh = False
    if state == "curve" and _APPEND["range"] is not None and len(times):
        curve = src
        cmds.cutKey(curve, time=(times[0].asUnits(unit) - 1e-3, times[len(times) - 1].asUnits(unit) + 1e-3), clear=True)
    else:
        fresh = True
        if state == "curve":
            cmds.delete(src)
        curve = cmds.createNode(curve_type, name="%s_%s" % (node.split("|")[-1].split(":")[-1], attr), skipSelect=True)
        cmds.connectAttr(curve + ".output", "%s.%s" % (node, attr), force=True)
    if fresh and len(times):
        # A curve this import made with createNode: its keys go in through the API, one call for the whole channel
        # (1.6 million setKeyframe calls were a quarter of a 480 fps import). Undo removes the node and redo puts the
        # same node back, keys included (measured in Maya 2025), so the import stays one undo step.
        sel = om.MSelectionList()
        sel.add(curve)
        oma.MFnAnimCurve(sel.getDependNode(0)).addKeys(
            om.MTimeArray(list(times)), om.MDoubleArray([float(v) for v in values]),
            oma.MFnAnimCurve.kTangentLinear, oma.MFnAnimCurve.kTangentLinear)
        report["curves"] += 1
        return True
    # values arrive in Maya's internal units (radians, centimetres), as the API wants them.
    # setAttr reads the scene's units.
    if curve_type == "animCurveTA":
        scale = om.MAngle(1.0, om.MAngle.kRadians).asUnits(om.MAngle.uiUnit())
    elif curve_type == "animCurveTL":
        scale = om.MDistance(1.0, om.MDistance.kCentimeters).asUnits(om.MDistance.uiUnit())
    else:
        scale = 1.0
    for i in range(len(values)):
        cmds.setKeyframe(curve, time=times[i].asUnits(unit), value=values[i] * scale,
                         inTangentType="linear", outTangentType="linear")
    report["curves"] += 1
    return True


_CONSTRAINT_TYPES = ("pointConstraint", "orientConstraint", "parentConstraint", "aimConstraint", "scaleConstraint")

_TANGENTS = {"auto": "kTangentAuto", "spline": "kTangentSmooth", "clamped": "kTangentClamped", "linear": "kTangentLinear",
             "flat": "kTangentFlat", "step": "kTangentStep", "stepnext": "kTangentStepNext", "plateau": "kTangentPlateau",
             "fixed": "kTangentFixed"}


def _bake_by_reading(bake, start, end, step):
    """Bake every constrained channel in one pass over the clip's samples. Returns False, with the scene untouched,
    when a channel is not driven straight by a constraint (a pairBlend on a keyed control: bakeResults handles that).

    bakeResults walks the clip once per attribute group and evaluates the rig on every sample of every walk. Here time
    is stepped once and every channel is read on each sample while all the constraints are still connected, so the
    rig is evaluated once per sample and no channel is rewired before the last read. The keys are the same as
    bakeResults with simulation, a key on every sample and minimizeRotation (measured: every value within 2e-21 on
    the 480 fps SCAR-H idle). The curves are made with createNode and keyed through the API, one call per channel,
    so the import stays one undo step.
    """
    unit = om.MTime.uiUnit()
    count = int(round((end - start) / step)) + 1
    times = [start + i * step for i in range(count)]
    jobs = []
    for ctrl, attrs in bake.items():
        for a in attrs:
            plug_name = "%s.%s" % (ctrl, a)
            src = cmds.listConnections(plug_name, source=True, destination=False, skipConversionNodes=False) or []
            if len(src) != 1 or cmds.nodeType(src[0]) not in _CONSTRAINT_TYPES:
                return False
            sel = om.MSelectionList()
            sel.add(plug_name)
            plug = sel.getPlug(0)
            api = plug.attribute().apiType()
            if api in (om.MFn.kDoubleAngleAttribute, om.MFn.kFloatAngleAttribute):
                kind = "TA"
            elif api in (om.MFn.kDoubleLinearAttribute, om.MFn.kFloatLinearAttribute):
                kind = "TL"
            else:
                kind = "TU"
            jobs.append((ctrl, a, plug, kind, []))
    if not jobs:
        return True
    was = cmds.currentTime(query=True)
    try:
        for t in times:
            oma.MAnimControl.setCurrentTime(om.MTime(t, unit))
            for _c, _a, plug, kind, vals in jobs:
                if kind == "TA":
                    vals.append(plug.asMAngle().asRadians())
                elif kind == "TL":
                    vals.append(plug.asMDistance().asCentimeters())
                else:
                    vals.append(plug.asDouble())
    finally:
        cmds.currentTime(was, update=True)
    itt = (cmds.keyTangent(query=True, g=True, inTangentType=True) or ["auto"])[0]
    ott = (cmds.keyTangent(query=True, g=True, outTangentType=True) or ["auto"])[0]
    itt = getattr(oma.MFnAnimCurve, _TANGENTS.get(itt, "kTangentAuto"))
    ott = getattr(oma.MFnAnimCurve, _TANGENTS.get(ott, "kTangentAuto"))
    weighted = bool(cmds.keyTangent(query=True, g=True, weightedTangents=True))
    mtimes = om.MTimeArray([om.MTime(t, unit) for t in times])
    two_pi = 2.0 * math.pi
    # Every check and every curve before the first connection: a NaN or infinite sample (a degenerate constraint) or
    # a failure here deletes the new curves and leaves the constraints connected for bakeResults.
    if any(not math.isfinite(v) for _c, _a, _p, _k, vals in jobs for v in vals):
        return False
    made = []
    try:
        for ctrl, a, _plug, kind, vals in jobs:
            if kind == "TA":
                # minimizeRotation: each key the turn of the previous key's value nearest to it.
                for i in range(1, len(vals)):
                    vals[i] += round((vals[i - 1] - vals[i]) / two_pi) * two_pi
            long_attr = cmds.attributeQuery(a, node=ctrl, longName=True)
            curve = cmds.createNode("animCurve" + kind, name="%s_%s" % (ctrl.split("|")[-1].split(":")[-1], long_attr),
                                    skipSelect=True)
            made.append(curve)
            sel = om.MSelectionList()
            sel.add(curve)
            fn = oma.MFnAnimCurve(sel.getDependNode(0))
            if weighted:
                fn.setIsWeighted(True)
            fn.addKeys(mtimes, om.MDoubleArray(vals), itt, ott)
    except Exception:
        live = [c for c in made if cmds.objExists(c)]
        if live:
            cmds.delete(live)
        return False
    for (ctrl, a, _plug, _kind, _vals), curve in zip(jobs, made):
        cmds.connectAttr(curve + ".output", "%s.%s" % (ctrl, a), force=True)
    return True


def _set_static(node, attr, value, report):
    state, src = _channel_state(node, attr)
    if state in ("locked", "driven"):
        report["skipped_channels"].append("%s.%s (%s)" % (node.split("|")[-1], attr, state))
        return
    if state == "curve":
        cmds.delete(src)
    cmds.setAttr("%s.%s" % (node, attr), value)


def _euler_tracks(joint, quats):
    """Per frame joint rotate values (radians, in the joint's rotate order) for local rotations.

    Accounts for jointOrient and rotateAxis, and keeps the Euler solution continuous by
    taking the closest equivalent to the previous frame, which is what an Euler filter does.
    """
    order = cmds.getAttr(joint + ".rotateOrder")
    jo = (0.0, 0.0, 0.0)
    ra = (0.0, 0.0, 0.0)
    if cmds.nodeType(joint) == "joint":
        jo = cmds.getAttr(joint + ".jointOrient")[0]
    ra = cmds.getAttr(joint + ".rotateAxis")[0]
    plain = max(abs(v) for v in jo + ra) < 1e-12
    if not plain:
        jo_inv = om.MEulerRotation([math.radians(v) for v in jo]).asMatrix().inverse()
        ra_inv = om.MEulerRotation([math.radians(v) for v in ra]).asMatrix().inverse()
    xs, ys, zs = [], [], []
    prev = None
    for q in quats:
        mq = om.MQuaternion(q[0], q[1], q[2], q[3])
        if plain:
            e = mq.asEulerRotation()
        else:
            # matrix = [rotateAxis][rotate][jointOrient] in Maya's row vector order
            e = om.MTransformationMatrix(ra_inv * mq.asMatrix() * jo_inv).rotation(asQuaternion=False)
        if order:
            e = e.reorder(order)
        if prev is not None:
            e = space_switch.closest_euler(e, prev)   # MEulerRotation.closestSolution fails near gimbal lock
        prev = e
        xs.append(e.x)
        ys.append(e.y)
        zs.append(e.z)
    return xs, ys, zs


def _time_array(count, start_frame, step):
    unit = om.MTime.uiUnit()
    times = om.MTimeArray()
    for i in range(count):
        times.append(om.MTime(start_frame + i * step, unit))
    return times


def key_joints(clip, targets, start_frame, translation="animated", scale="animated", report=None, tick=None):
    """Write the clip onto joints. targets maps track index -> joint path (None to skip a track).

    tick is an optional callable(done, total), called after each joint."""
    report = report if report is not None else {}
    report.setdefault("skipped_channels", [])
    report.setdefault("curves", 0)
    frames = clip["frames"]
    times = _time_array(len(frames), start_frame, _scene_fps() / clip["fps"])
    keyed = 0
    for t, joint in targets.items():
        if joint is None:
            continue
        col = [row[t] for row in frames]
        rx, ry, rz = _euler_tracks(joint, [c[1] for c in col])
        for attr, vals in (("rotateX", rx), ("rotateY", ry), ("rotateZ", rz)):
            _write_channel(joint, attr, times, vals, "animCurveTA", report)
        for mode, which, names, ctype in ((translation, 0, ("translateX", "translateY", "translateZ"), "animCurveTL"),
                                          (scale, 2, ("scaleX", "scaleY", "scaleZ"), "animCurveTU")):
            if mode == "never":
                continue
            for ax, attr in enumerate(names):
                vals = [c[which][ax] for c in col]
                if mode == "animated" and max(vals) == min(vals):
                    _set_static(joint, attr, vals[0], report)
                else:
                    _write_channel(joint, attr, times, vals, ctype, report)
        keyed += 1
        if tick is not None:
            tick(keyed, len(targets))
    report["joints_keyed"] = keyed
    report["redo"] = bool(_commit_key_records())
    return report


def _set_local_pose(joint, trs, report):
    T, R, S = trs
    rx, ry, rz = _euler_tracks(joint, [R])
    for attr, v in zip(("translateX", "translateY", "translateZ"), T):
        _set_static(joint, attr, v, report)
    for attr, v in zip(("rotateX", "rotateY", "rotateZ"), (rx[0], ry[0], rz[0])):
        _set_static(joint, attr, math.degrees(v), report)
    for attr, v in zip(("scaleX", "scaleY", "scaleZ"), S):
        _set_static(joint, attr, v, report)


def _finish_timeline(clip, opts, start, log, report, namespace=None):
    step = _scene_fps() / clip["fps"]
    end = start + (len(clip["frames"]) - 1) * step
    if opts["set_playback_range"]:
        cmds.playbackOptions(min=start, max=end, animationStartTime=start, animationEndTime=end)
    other_tracks = clip.get("annotation_tracks") or {}
    report.setdefault("notes", [])
    report["annotation_clamped"] = []
    if opts["annotations"] and (clip.get("annotations") or other_tracks):
        # The clip's last frame in seconds. An event after it (Havok Content Tools writes such
        # events, vanilla never does) or before 0 is moved onto the clip and keeps its source
        # time on the bookmark. No event is dropped.
        duration = (len(clip["frames"]) - 1) / float(clip["fps"])
        made = []
        plan = annmod.import_bookmark_plan(clip)
        for ev in plan:
            if ev["clamped"]:
                report["annotation_clamped"].append({"text": ev["text"], "track": ev["track"],
                                                     "source_seconds": ev["source_seconds"], "seconds": ev["seconds"]})
        for track in [0] + sorted(set(ev["track"] for ev in plan) - {0}):    # track 0 first: it clears the range
            mine = [ev for ev in plan if ev["track"] == track]
            nodes = annmod.annotations_to_bookmarks([(ev["seconds"], ev["text"]) for ev in mine], start, clip["fps"],
                                                    frame_count=len(clip["frames"]), track=track,
                                                    replace_in_range=opts["replace_bookmarks"] and track == 0, rig=namespace)
            for node, ev in zip(nodes, mine):
                if ev["source_seconds"] is not None:
                    annmod.set_bookmark_source_time(node, ev["source_seconds"])
                # Every event keeps its source text. While the bookmark still holds it, no blocking rule about the
                # text refuses the export (vanilla has SoundStop and "SoundPlay." without a parameter).
                annmod.set_bookmark_source_text(node, "" if ev["text"] is None else str(ev["text"]))
                if not str(ev["text"] or "").strip():
                    annmod.set_bookmark_imported_empty(node)
            made += nodes
        report["bookmarks"] = len(made)
        log("Created %d timeline bookmarks from the clip's annotations" % len(made))
        if other_tracks:
            text = ("%d of them sit on annotation tracks other than 0 (%s). Each bookmark keeps its track in the attribute %s."
                    % (sum(len(v) for v in other_tracks.values()), ", ".join(str(t) for t in sorted(other_tracks, key=int)), annmod.TRACK_ATTR))
            log(text)
            report["notes"].append(text)
        for c in report["annotation_clamped"]:
            text = ("Annotation %s at %.4f s lies %s the clip (0 to %.4f s). Its bookmark sits on the %s frame and keeps the source time "
                    "in %s." % (c["text"], c["source_seconds"], "after" if c["source_seconds"] > 0 else "before", duration,
                                "last" if c["source_seconds"] > 0 else "first", annmod.SOURCE_TIME_ATTR))
            log("NOTE: " + text)
            report["notes"].append(text)
    report["start_frame"] = start
    report["end_frame"] = end
    report["fps"] = clip["fps"]
    report["frames"] = len(clip["frames"])
    if opts.get("exporter_clip", True):
        # The exporter's clip list gets the imported clip, so it can be exported again without typing its range.
        try:
            from . import exporter_clips
            name = os.path.splitext(os.path.basename((clip.get("_import_info") or {}).get("sourcePath") or ""))[0]
            if name:
                how = exporter_clips.add_clip(name, start, end, _scene_fps())
                report["exporter_clip"] = {"name": name, "result": how}
                if how != "unchanged":
                    log("Hax Game Exporter: clip entry \"%s\" %s (frames %g to %g)." % (name, how, start, end))
        except Exception as e:
            log("NOTE: the clip entry for the Hax Game Exporter was not added: %s" % e)



def place_paired(namespace, sync_offset, root_joint, start, log, report):
    """Stand a rig where a paired clip's SyncAnimOffset puts the actor, so two rigs in one scene meet as the game aims for.

    The game places every actor of a pair with offset x root motion x tracks, the lead included, although a vanilla
    lead keeps the same placement in its Root track as well (exe read of 1.10.163 by the previewer session, 2026-11-17).
    So the master control (Master_M) gets the offset as its placement for lead and partner alike; an export takes it
    out again. Only a master control at rest and without keys is moved: one already placed by hand stays. The result
    is in report["paired_placement"]."""
    import maya.api.OpenMaya as om
    from . import rig_utils
    note = lambda text: (log(text), report.setdefault("notes", []).append(text))
    master = rig_utils.master_control(namespace)
    if master is None:
        note("Paired clip: this rig has no master control, so the character is not placed by its SyncAnimOffset.")
        return None
    if rig_utils.master_animated(namespace) or not rig_utils.is_identity(rig_utils.master_placement(namespace), 1e-6):
        note("Paired clip: %s is already placed or keyed, so it stays where it is (the clip's SyncAnimOffset is not applied)."
             % master.split("|")[-1])
        return None
    flat = [float(v) for v in sync_offset]
    flat[15] = 1.0                                   # stored: rotation columns, translation, every fourth float 0
    g0 = om.MEulerRotation(math.radians(-90.0), math.radians(180.0), 0.0, om.MEulerRotation.kXYZ).asMatrix()   # game axes to Maya
    cmds.currentTime(start, edit=True)
    have = om.MMatrix(cmds.xform(root_joint, query=True, worldSpace=True, matrix=True))
    p = g0.inverse() * om.MMatrix(flat) * g0         # world = rest world * P for everything under the master
    want = have * p
    moved = om.MTransformationMatrix(p).translation(om.MSpace.kWorld).length()
    turned = math.degrees(om.MTransformationMatrix(p).rotation(asQuaternion=True).asAxisAngle()[1])
    out = {"master": master, "moved": moved, "turned_deg": turned, "applied": False, "error": 0.0}
    if moved > 1e-3 or turned > 1e-2:
        w = om.MMatrix(cmds.xform(master, query=True, worldSpace=True, matrix=True)) * p
        cmds.xform(master, worldSpace=True, matrix=[w[i] for i in range(16)])
        now = om.MMatrix(cmds.xform(root_joint, query=True, worldSpace=True, matrix=True))
        out["applied"] = True
        out["error"] = (om.MTransformationMatrix(now).translation(om.MSpace.kWorld) - om.MTransformationMatrix(want).translation(om.MSpace.kWorld)).length()
        note("Paired clip: %s stands the character where the game puts the actor, by the clip's SyncAnimOffset (moved %.2f units, "
             "turned %.1f degrees), so it meets its partner in the scene. An export takes the placement out again."
             % (master.split("|")[-1], moved, turned))
    report["paired_placement"] = out
    return out


BLEND_HINT_ATTR = "fo4ImportedBlendHint"   # long on the game Root joint: blend hint of the last imported clip (0, 1 or 2)
CLIP_INFO_ATTR = "fo4ImportedClipInfo"     # string on the game Root joint: JSON list of import records, newest last
_CLASS_NAMES = {"hkaSplineCompressedAnimation": "spline", "hkaLosslessCompressedAnimation": "lossless",
                "hkaInterleavedUncompressedAnimation": "interleaved"}


def source_info(clip, path=None):
    """What the source file holds, taken before the import changes the clip (root motion bake, resampling)."""
    src = clip.get("source") or {}
    rm = clip.get("root_motion")
    fps = float(clip["fps"])
    times = [float(t) for t, _x in (clip.get("annotations") or [])]
    for v in (clip.get("annotation_tracks") or {}).values():
        times += [float(t) for t, _x in v]
    # Havok Content Tools adds 1e-5 s to most event times (79 percent of vanilla times). Detect it.
    offset = 0.0
    if times:
        shifted = [t for t in times if abs(t * fps - round(t * fps)) > 1e-4 and abs((t - 1e-5) * fps - round((t - 1e-5) * fps)) < 1e-4]
        if len(shifted) * 2 > len(times):
            offset = 1e-5
    info = {"sourcePath": path or src.get("path") or "",
            "duration": float(clip.get("duration") or (len(clip["frames"]) - 1) / fps),
            "skeleton": clip.get("skeleton"),
            "blendHint": int(clip.get("blend_hint", 0)),
            "trackBones": list(clip["bone_names"]),
            "hasReferenceFrame": bool(rm),
            "referenceFrameSamples": len(rm["samples"]) if rm else 0,
            "referenceFrameForward": [float(x) for x in rm["forward"][:3]] if rm else None,
            # Which reference frame components move over the clip, so a clip extracted without turning or
            # without an axis can be extracted the same way again.
            "referenceFrameComponents": dict(zip(("x", "y", "z", "yaw"), [any(abs(float(smp[k])) > 1e-6 for smp in rm["samples"]) for k in range(4)])) if rm else None,
            # False when the source pruned an identity binding (no transformTrackToBoneIndices stored).
            "bindingStored": bool(src.get("identity_binding_stored", True)),
            "variants": list(src.get("variants") or []),
            "annotationTimeOffset": offset,
            "class": _CLASS_NAMES.get(src.get("class"), "interleaved" if src.get("class") else None),
            "_fps": fps, "_frames": len(clip["frames"])}
    for key in ("rotation_quantization", "rotationQuant"):
        if src.get(key):
            info["rotationQuant"] = src[key]
    if rm and rm.get("up"):
        info["referenceFrameUp"] = [float(x) for x in rm["up"][:3]]
    return info


def record_import_on_root(root, clip, report=None, start=None, nodes=None):
    """Write what the exporter needs to know about the last import onto the game Root joint.

    fo4ImportedRootMotion: the clip's reference frame as JSON when the import left it in place
    (root_motion "in_place", or a clip without a Root track), with "clip_duration",
    "sample_count", "frames" and "fps" added so the exporter can tell it belongs to the
    range it exports. Every import that does not store a frame removes the attribute, so a
    frame from an earlier clip is never exported with another one.
    fo4ImportedBlendHint: the clip's blend hint (2 additive, 1 additive deprecated, 0 normal).
    """
    if not root or not cmds.objExists(root):
        return
    rm = clip.get("root_motion")
    if rm:
        data = dict(rm)
        data["samples"] = [list(s) for s in rm["samples"]]
        data["sample_count"] = len(rm["samples"])
        data["clip_duration"] = (len(clip["frames"]) - 1) / float(clip["fps"])
        data["frames"] = len(clip["frames"])
        data["fps"] = float(clip["fps"])
        if not cmds.attributeQuery(ROOT_MOTION_ATTR, node=root, exists=True):
            cmds.addAttr(root, longName=ROOT_MOTION_ATTR, dataType="string")
        cmds.setAttr(root + "." + ROOT_MOTION_ATTR, json.dumps(data), type="string")
        if report is not None:
            report["root_motion_stored"] = data["sample_count"]
    elif cmds.attributeQuery(ROOT_MOTION_ATTR, node=root, exists=True):
        cmds.deleteAttr(root + "." + ROOT_MOTION_ATTR)
        if report is not None:
            report["root_motion_stored"] = 0
    info = dict(clip.get("_import_info") or source_info(clip))
    if not cmds.attributeQuery(BLEND_HINT_ATTR, node=root, exists=True):
        cmds.addAttr(root, longName=BLEND_HINT_ATTR, attributeType="long", defaultValue=0)
    cmds.setAttr(root + "." + BLEND_HINT_ATTR, int(info.get("blendHint", clip.get("blend_hint", 0))))
    fps_orig, frames_orig = info.pop("_fps", clip["fps"]), info.pop("_frames", len(clip["frames"]))
    start = float(start if start is not None else 0.0)
    step = _scene_fps() / float(clip["fps"])
    record = {"sourcePath": info.get("sourcePath", ""), "startFrame": start, "endFrame": start + (len(clip["frames"]) - 1) * step,
              "fps": float(clip["fps"]), "duration": info.get("duration"), "numFrames": len(clip["frames"]),
              "skeleton": info.get("skeleton") or clip.get("skeleton"), "blendHint": info.get("blendHint", 0),
              "trackBones": info.get("trackBones") or list(clip["bone_names"]), "hasReferenceFrame": info.get("hasReferenceFrame", False),
              "referenceFrameSamples": info.get("referenceFrameSamples", 0), "referenceFrameForward": info.get("referenceFrameForward"),
              "referenceFrameComponents": info.get("referenceFrameComponents"), "bindingStored": info.get("bindingStored", True),
              "variants": info.get("variants", []), "annotationTimeOffset": info.get("annotationTimeOffset", 0.0), "class": info.get("class"),
              "sceneFps": _scene_fps(), "keepTiming": bool(clip.get("_keep_timing"))}
    for key in ("rotationQuant", "skeletonReason", "additive", "syncOffset", "rootFirstFrame", "rootLastFrame", "emptyAnnotations",
                "referenceFrameDuration", "referenceFrameUp"):
        if info.get(key) is not None:
            record[key] = info[key]
    if clip.get("skeleton") in skeleton_data.KINDS:
        record["skeleton"] = clip["skeleton"]
    # The keys this import wrote, so the exporter can tell an untouched clip from an edited or unrelated one.
    if nodes:
        # The pose at the clip's own sample times as well: a bake of the same motion keeps the record.
        record["fingerprint"] = import_record.fingerprint(nodes, start, record["endFrame"],
                                                          samples=(1.0 / float(clip["fps"]), len(clip["frames"])))
        # Channel values mean another pose on another rig build; the game joints' pose does not. The pose itself is
        # added after the import's undo chunk closes (_attach_game_pose): the sampler turns undo off and on, which
        # must not happen inside the chunk, or one undo would no longer remove the import.
        version = import_record.rig_version(scenemod.namespace_of(root))
        if version:
            record["rigVersion"] = version
    if abs(float(fps_orig) - float(clip["fps"])) > 1e-6:
        record["fpsOriginal"] = float(fps_orig)
        record["numFramesOriginal"] = frames_orig
    records = []
    if cmds.attributeQuery(CLIP_INFO_ATTR, node=root, exists=True):
        try:
            old = json.loads(cmds.getAttr(root + "." + CLIP_INFO_ATTR) or "[]")
            records = old if isinstance(old, list) else [old]
        except Exception:
            records = []
    else:
        cmds.addAttr(root, longName=CLIP_INFO_ATTR, dataType="string")
    # A new import replaces only the records whose whole range it covers (a re-import). A neighbour it
    # overlaps keeps its record; the record's fingerprint tells the exporter whether its keys survived.
    def covered(r):
        # A damaged entry (not a record, no frame range) is dropped here (audit A11, defect 4).
        if not isinstance(r, dict):
            return True
        try:
            rk = _scene_fps() / float(r.get("sceneFps") or _scene_fps())
            return (float(r["startFrame"]) * rk >= record["startFrame"] - 0.5 and float(r["endFrame"]) * rk <= record["endFrame"] + 0.5)
        except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError):
            return True
    records = [r for r in records if not covered(r)]
    records.append(record)
    cmds.setAttr(root + "." + CLIP_INFO_ATTR, json.dumps(records), type="string")
    if report is not None:
        report["clip_info"] = record

# --------------------------------------------------------------------------- (a) onto the skeleton

def import_to_skeleton(clip_or_path, options=None, log=None):
    """Key an HKX clip onto the game skeleton joints. Returns a report dict.

    With options["fidelity"] the joints are sampled afterwards and compared with the clip
    (report["fidelity"], report["fidelity_lines"]), as after a rig import."""
    from . import session
    log = log or (lambda m: None)
    with session.busy("import"):
        report = _import_to_skeleton(clip_or_path, options, log)
        if merged_options(options).get("fidelity", True) and report.get("_clip") is not None:
            from .evalguard import dg_evaluation
            with dg_evaluation():
                _attach_fidelity(report, log)
    report.pop("_clip", None)
    return report


def _import_to_skeleton(clip_or_path, options=None, log=None):
    log = log or (lambda m: None)
    opts = merged_options(options)
    report = {"skipped_channels": [], "curves": 0, "unmatched_tracks": [], "bookmarks": 0, "notes": []}
    del _KEY_RECORDS[:]
    cancelled = False
    if opts["annotations"]:
        annmod._ensure_plugin()      # Maya's own bookmark plugin. Loading it inside the chunk would flush the undo queue.
    cmds.undoInfo(openChunk=True, chunkName="FO4 import HKX to skeleton")
    try:
        _tick(opts, 0.0, "Reading the clip")
        clip, kind = prepare_clip(clip_or_path, opts, log, report["notes"], target="skeleton")
        gs = scenemod.find_game_skeleton(namespace=opts["namespace"], kind=kind or "auto")
        from . import rig_utils as _ru
        problem = _ru.master_problem(gs.namespace or "")
        if problem:
            raise RuntimeError(problem)          # a scaled group above the skeleton (audit A12 N2); nothing keyed yet
        if gs.kind != kind and kind in skeleton_data.KINDS:
            report["notes"].append("The scene's skeleton is %s person; the clip is keyed onto it as a %s person clip."
                                   % (skeleton_data.person(gs.kind), skeleton_data.person(kind)))
        skel = skeleton_data.get(gs.kind)
        targets = {}
        for t, bone in enumerate(clip["bone_indices"]):
            joint = gs.joint_for(bone)
            if joint is None:
                report["unmatched_tracks"].append(clip["bone_names"][t])
            targets[t] = joint
        if opts["missing_tracks"] == "rest":
            animated = set(clip["bone_indices"])
            for i in range(len(skel)):
                if i not in animated and gs.joint_for(i):
                    _set_local_pose(gs.joint_for(i), skel.reference_pose[i], report)
        start = float(opts["start_frame"])
        key_joints(clip, targets, start, opts["translation"], opts["scale"], report,
                   tick=lambda done, total: _tick(opts, 0.05 + 0.9 * done / max(total, 1), "Keying joints"))
        record_import_on_root(gs.joint_for(0), clip, report, start, nodes=[j for j in targets.values() if j])
        _finish_timeline(clip, opts, start, log, report, namespace=gs.namespace or "")
        report["skeleton"] = gs.kind
        report["namespace"] = gs.namespace
        report["_clip"] = clip
        report["ignored_channels"] = [(name, "all", 0.0, "no joint in the scene for this track") for name in report["unmatched_tracks"]]
        report["tracks"] = len(clip["bone_names"])
        report["blend_hint"] = (clip.get("_import_info") or {}).get("blendHint", clip.get("blend_hint", 0))
        report["additive"] = (clip.get("_import_info") or {}).get("additive")
        log("Imported %d frames onto %d joints (%d curves). %d channels skipped, %d tracks without a joint."
            % (report["frames"], report["joints_keyed"], report["curves"], len(report["skipped_channels"]), len(report["unmatched_tracks"])))
        if report["skipped_channels"]:
            log("Skipped channels are locked or driven by a rig. Use the rig import for a constrained skeleton. First: %s"
                % ", ".join(report["skipped_channels"][:4]))
        _tick(opts, 1.0, "Done")
        return report
    except ImportCancelled:
        cancelled = True
        raise
    finally:
        cmds.undoInfo(closeChunk=True)      # first: nothing may run between the import and the chunk's close
        if cancelled:
            _roll_back(log)


# --------------------------------------------------------------------------- (b) onto rig controls

def load_mapping(path=None):
    with open(path or DEFAULT_MAPPING, "r") as fh:
        return json.load(fh)


def _bone_index(skel, name, namespace=""):
    """Skeleton index of a bone given its HKX name or the name of its Maya joint."""
    i = skel.index(name)
    if i >= 0:
        return i
    for cand in scenemod.skeleton_joints(cmds.ls(_ctrl_name(namespace, name), name, type="joint", long=True) or []):
        if cmds.attributeQuery(scenemod.HKX_NAME_ATTR, node=cand, exists=True):
            i = skel.index(cmds.getAttr(cand + "." + scenemod.HKX_NAME_ATTR) or "")
            if i >= 0:
                return i
    return -1


def augment_mapping_from_scene(mapping, namespace=""):
    """Add what the rig says about itself to a mapping.

    A rig built by tools/build_fo4_rig.py carries fo4RigInfo.controlBoneMap, a JSON object
    control -> joint for the controls AdvancedSkeleton does not know (weapon parts, camera,
    anim objects, root motion, twist). Controls already in the mapping are left alone.
    """
    out = dict(mapping)
    out["controls"] = list(mapping.get("controls", []))
    out["twist"] = list(mapping.get("twist", []))
    info = None
    for cand in (_ctrl_name(namespace, scenemod.RIG_INFO), scenemod.RIG_INFO):
        if cmds.objExists(cand) and cmds.attributeQuery("controlBoneMap", node=cand, exists=True):
            info = cand
            break
    if info is None:
        return out
    try:
        table = json.loads(cmds.getAttr(info + ".controlBoneMap") or "{}")
    except Exception:
        return out
    known = set(e["control"] for e in out["controls"]) | set(e["control"] for e in out["twist"])
    for control, bone in sorted(table.items()):
        if control in known:
            continue
        if control.startswith("Twist"):
            side = control.rsplit("_", 1)[-1]
            attr = "autoForearmTwist" if "ForeArm" in control else "autoUpperArmTwist"
            out["twist"].append({"control": control, "bone": bone, "autotwist_attr": "FKIKArm_%s.%s" % (side, attr),
                                 "on_value": 1, "off_value": 0, "offset_attr": "twistOffset", "from_rig_info": True})
        else:
            out["controls"].append({"control": control, "bone": bone, "constraint": "parent", "group": "body", "from_rig_info": True})
    return out


def _ctrl_name(namespace, name):
    return "%s:%s" % (namespace, name) if namespace else name


def _find_control(namespace, name):
    cand = _ctrl_name(namespace, name)
    found = cmds.ls(cand, long=True) or []
    return found[0] if len(found) == 1 else None


def _settable(node, attrs):
    return [a for a in attrs if cmds.attributeQuery(a, node=node, exists=True) and cmds.getAttr("%s.%s" % (node, a), settable=True)]


def _keyable(node, attrs):
    """Channels the import may key: settable and keyable. Rig revision 5 made 837 dead channels
    non-keyable (they stay unlocked), so settable alone is not enough."""
    return [a for a in _settable(node, attrs) if cmds.getAttr("%s.%s" % (node, a), keyable=True)]


def _full_rows(clip, skel):
    """Clip frames expanded to every skeleton bone, with the reference pose where the clip has no track."""
    track_of = {b: t for t, b in enumerate(clip["bone_indices"])}
    rows = []
    for row in clip["frames"]:
        rows.append([row[track_of[i]] if i in track_of else skel.reference_pose[i] for i in range(len(skel))])
    return rows


STRAIGHT_LIMB_DEG = 1.0     # a limb bent less than this has no usable bend plane (the source's elbow or knee direction is noise)


def _unit(v):
    n = qm.v_len(v)
    return qm.v_scale(v, 1.0 / n) if n > 1e-12 else None


def _limb_plane(world, upper, mid, end):
    """(a, b, c, bend degrees, plane normal in the upper bone's own frame or None, limb length) of a three bone limb."""
    a, b, c = world[upper][0], world[mid][0], world[end][0]
    ab, bc, ac = qm.v_sub(b, a), qm.v_sub(c, b), qm.v_sub(c, a)
    length = qm.v_len(ab) + qm.v_len(bc)
    u1, u2 = _unit(ab), _unit(bc)
    bend = math.degrees(math.acos(max(-1.0, min(1.0, qm.v_dot(u1, u2))))) if u1 and u2 else 0.0
    n = _unit(qm.v_cross(ab, ac))
    n_local = qm.q_rotate(qm.q_conj(world[upper][1]), n) if (n and bend >= STRAIGHT_LIMB_DEG) else None
    return a, b, c, bend, n_local, length


def pole_positions(rows, parents, upper, mid, end, distance_scale=1.0, rest_row=None):
    """Pole vector positions in game space, one per frame, from the plane of a three bone limb.

    The pole sits out from the middle joint, perpendicular to the line from the upper to the end joint and in the
    limb's bend plane, at the limb's length times distance_scale.

    A limb bent less than STRAIGHT_LIMB_DEG gives no bend plane. On such a frame the plane is carried by the source's
    own upper bone (upper arm or thigh): its normal, taken in the upper bone's frame from the nearest bent frame of the
    clip before or after the straight run, is turned by that frame's upper bone rotation. Of the two, the one with the
    smaller predicted roll error of the upper bone against the source on the straight frames is used (roll_from_rest). Only a limb straight for the whole clip uses the
    normal of the skeleton's rest pose (rest_row), measured on the actual skeleton, never a fixed axis. Audit 21 (D2):
    the old fallback, the mid bone's local +Y, points the arm pole the wrong way (-0.957 against the arm's rest pole
    direction in both skeletons) and turned a straight arm by up to 173 degrees; frames bent a few hundredths of a
    degree also set the plane from noise."""
    frames = []
    for row in rows:
        world = qm.world_transforms(row, parents)
        frames.append((world[upper][1],) + _limb_plane(world, upper, mid, end))
    bent = [i for i, f in enumerate(frames) if f[5] is not None]
    rest_n, axis = None, None
    if rest_row is not None:
        rw = qm.world_transforms(rest_row, parents)
        rest_n = _limb_plane(rw, upper, mid, end)[4]
        axis = _unit(qm.q_rotate(qm.q_conj(rw[upper][1]), qm.v_sub(rw[mid][0], rw[upper][0])))

    def roll_from_rest(n):
        """Predicted roll error of the upper bone, in degrees, when the pole plane carries normal n (in the upper bone's
        frame) on a straight frame: the IK chain rolls the upper bone until the rig's hinge, the rest pose's normal, lies
        in that plane, so the error is the angle between n and the rest normal about the bone. Measured on the 48 clip
        corpus: actual roll error on straight frames equals this prediction (correlation 1.000)."""
        if rest_n is None or axis is None:
            return 0.0
        u = qm.v_sub(n, qm.v_scale(axis, qm.v_dot(n, axis)))
        v = qm.v_sub(rest_n, qm.v_scale(axis, qm.v_dot(rest_n, axis)))
        u, v = _unit(u), _unit(v)
        return math.degrees(math.acos(max(-1.0, min(1.0, qm.v_dot(u, v))))) if u and v else 0.0
    out = []
    prev_dir = None
    for i, (q_up, a, b, c, bend, n_local, length) in enumerate(frames):
        if n_local is None:
            if bent:
                # The nearest bent frame before and after this straight run; the one whose plane gives the smaller roll
                # error on the straight frames wins (the same choice for the whole run, so the run does not flicker).
                before = [j for j in bent if j < i]
                after = [j for j in bent if j > i]
                cands = ([before[-1]] if before else []) + ([after[0]] if after else [])
                g = min(cands, key=lambda j: (roll_from_rest(frames[j][5]), abs(j - i)))
                n_local = frames[g][5]
            else:
                n_local = rest_n
        d = None
        if n_local is not None:
            n_world = qm.q_rotate(q_up, n_local)
            d = _unit(qm.v_cross(qm.v_sub(c, a), n_world))      # in the plane, toward the bend side
        if d is None:
            # No plane anywhere (a rest pose straight too): keep the previous direction, else the upper bone's
            # rest-measured perpendicular is unknown and the mid bone's local +Y is the last resort.
            d = prev_dir or _unit(qm.q_rotate(frames[i][0], (0.0, 1.0, 0.0)))
        prev_dir = d
        out.append(qm.v_add(b, qm.v_scale(d, length * distance_scale)))
    return out


def straight_frames(rows, parents, upper, mid, end):
    """Frame indices on which the limb bends less than STRAIGHT_LIMB_DEG in the source (no bend plane)."""
    out = []
    for f, row in enumerate(rows):
        w = qm.world_transforms(row, parents)
        if _limb_plane(w, upper, mid, end)[3] < STRAIGHT_LIMB_DEG:
            out.append(f)
    return out


def _world_trs(node):
    m = om.MMatrix(cmds.xform(node, q=True, worldSpace=True, matrix=True))
    tm = om.MTransformationMatrix(m)
    t = tm.translation(om.MSpace.kWorld)
    q = tm.rotation(asQuaternion=True)
    return (t.x, t.y, t.z), (q.x, q.y, q.z, q.w)


def _correct_straight_poles(pole_jobs, rows, skel, tmp, real_joints, start, step, log, game_group=None, tol_deg=0.01):
    """On the frames where a limb is straight in the clip, turn its pole about the limb until the rig's upper bone (upper
    arm, thigh) has the clip's roll about the limb, and key the pole there (audit A13 items 2 and 4).

    On a straight limb the positions give the IK chain no bend plane: the plane, and with it the upper bone's roll, is
    whatever the pole says. Turning the pole about the line from the upper to the end joint turns the chain and its upper
    bone about that line by the same angle, so the roll error read from the rig after the bake (source upper bone against
    the rig's, about the limb) is the turn the pole needs. Measured directly, for arms and legs alike, instead of inferred
    from a neighbouring frame or the rest pose (those set the starting pole, pole_positions). The turn is taken the short
    way (within 180 degrees) about an axis through the upper joint, so the pole keeps its distance from the limb. Two passes
    per frame; a turn that makes the error larger is taken back the other way. A limb in FK has no error to correct (its
    upper bone is keyed from the clip) and is left alone.

    The upper arm's twist bones follow the rig's automatic twist, not the pole. Measured on the corpus in world space (what
    the skin sees), the exact roll leaves them as far from the clip as before, or closer; in local space (as the HKX stores
    them, relative to the upper arm) their error grows by what the upper arm's error shrinks.

    Pole positions are compared in game space (game_group: the group that carries the game space and the master
    placement, the space of pole_positions), so the reported jumps are in the units of the starting poles.
    Returns {control: {"frames", "worst_before", "worst_after", "largest_pole_jump", "largest_pole_jump_start",
    "largest_jump_frame"}}."""
    to_game = None
    if game_group and cmds.objExists(game_group):
        to_game = om.MMatrix(cmds.xform(game_group, q=True, worldSpace=True, matrix=True)).inverse()

    def game_pos(p):
        if to_game is None:
            return tuple(p)
        v = om.MPoint(p[0], p[1], p[2]) * to_game
        return (v.x, v.y, v.z)

    def largest_jump(ps):
        best, at = 0.0, None
        for k in range(len(ps) - 1):
            d = qm.v_len(qm.v_sub(ps[k + 1], ps[k]))
            if d > best:
                best, at = d, k + 1
        return best, at

    out = {}
    for name, ctrl, idx, pts, attrs in pole_jobs:
        up, mid, end = idx[0], idx[1], idx[2]
        if not all(real_joints.get(i) for i in (up, end)) or max(up, end) >= len(tmp):
            continue
        frames = straight_frames(rows, skel.parents, up, mid, end)
        final = [tuple(p) for p in pts]
        jump0, at0 = largest_jump(final)
        if not frames:
            out[name] = {"frames": 0, "worst_before": 0.0, "worst_after": 0.0, "largest_pole_jump": round(jump0, 3),
                         "largest_pole_jump_start": round(jump0, 3), "largest_jump_frame": at0}
            continue
        worst_b = worst_a = 0.0
        for f in frames:
            t = start + f * step
            cmds.currentTime(t, edit=True, update=True)

            def roll_error():
                a, q_rig = _world_trs(real_joints[up])
                c, _q = _world_trs(real_joints[end])
                _a2, q_src = _world_trs(tmp[up])
                axis = _unit(qm.v_sub(c, a))
                if axis is None:
                    return 0.0, a, axis
                rel = qm.q_mul(q_src, qm.q_conj(q_rig))
                e = math.degrees(qm.twist_angle(rel, axis))
                return (e + 180.0) % 360.0 - 180.0, a, axis
            e, a, axis = roll_error()
            worst_b = max(worst_b, abs(e))
            if axis is None or abs(e) < tol_deg:
                worst_a = max(worst_a, abs(e))
                continue
            for _pass in range(2):
                p = _world_trs(ctrl)[0]
                turn = qm.q_from_axis_angle(axis, math.radians(e))
                p_new = qm.v_add(a, qm.q_rotate(turn, qm.v_sub(p, a)))
                cmds.xform(ctrl, worldSpace=True, translation=p_new)
                cmds.setKeyframe(ctrl, attribute=attrs, time=t)
                cmds.currentTime(t, edit=True, update=True)
                e2, a, axis2 = roll_error()
                if abs(e2) > abs(e):
                    # The turn went the wrong way: undo it and turn the other way.
                    turn = qm.q_from_axis_angle(axis, math.radians(-2.0 * e))
                    p_new = qm.v_add(a, qm.q_rotate(turn, qm.v_sub(p_new, a)))
                    cmds.xform(ctrl, worldSpace=True, translation=p_new)
                    cmds.setKeyframe(ctrl, attribute=attrs, time=t)
                    cmds.currentTime(t, edit=True, update=True)
                    e2, a, axis2 = roll_error()
                final[f] = game_pos(p_new)
                e = e2
                if abs(e) < tol_deg or axis2 is None:
                    break
                axis = axis2
            worst_a = max(worst_a, abs(e))
        cmds.currentTime(start, edit=True, update=True)
        jump, at = largest_jump(final)
        out[name] = {"frames": len(frames), "worst_before": round(worst_b, 3), "worst_after": round(worst_a, 3),
                     "largest_pole_jump": round(jump, 3), "largest_pole_jump_start": round(jump0, 3), "largest_jump_frame": at}
    fixed = {k: v for k, v in out.items() if v["frames"]}
    if fixed:
        log("Straight limbs: on frames where a limb is straight in the clip its pole was turned until the upper bone's roll "
            "matches the clip: %s." % "; ".join("%s %d frame(s), roll %.2f -> %.2f degrees" % (k, v["frames"], v["worst_before"], v["worst_after"])
                                               for k, v in fixed.items()))
    return out


def _fit_locked_translations(clip, tmp, real_joints, decisions=None):
    """(a copy of the clip whose tracks of translation locked bones hold the rig's own local translation, the bones
    changed). The rig's value is read from the temporary skeleton, which stands in the rig's pose with the clip's
    parent table: for the armor's hand that is its place below ForeArm3, where the rig itself has it below ForeArm1.
    decisions (bone_offsets.analyse): a bone the clip holds off its own skeleton's rest pose keeps that offset on top
    of the rig's value, as the game joint will after the import."""
    fixed = {}
    decisions = decisions or {}
    for t, b in enumerate(clip["bone_indices"]):
        real = real_joints.get(b)
        if real and b < len(tmp) and scenemod.is_translation_locked(real):
            fixed[t] = tuple(cmds.getAttr(tmp[b] + ".translate")[0])
    if not fixed:
        return clip, []

    def value(t, f):
        d = decisions.get(clip["bone_indices"][t])
        if d is None:
            return fixed[t]
        off = bone_offsets.offset_at(d, f)
        return (fixed[t][0] + off[0], fixed[t][1] + off[1], fixed[t][2] + off[2])
    out = dict(clip)
    out["frames"] = [[(value(t, f), tr[1], tr[2]) if t in fixed else tr for t, tr in enumerate(row)]
                     for f, row in enumerate(clip["frames"])]
    return out, [clip["bone_names"][t] for t in sorted(fixed)]


def _add_ik_chain(temp_group, skel, tmp):
    """A second bare skeleton under the temporary group, joint for joint in the pose of the first: the rig's own chain
    while the game joints carry bone length offsets (bone_offsets.rig_model_rows). IK controls are matched to it."""
    joints = []
    for i, bone in enumerate(skel.bones):
        safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in bone)
        parent = temp_group if skel.parents[i] < 0 else joints[skel.parents[i]]
        j = cmds.createNode("joint", name="fo4tmpik_" + safe, parent=parent, skipSelect=True)
        j = cmds.ls(j, long=True)[0]
        cmds.setAttr(j + ".segmentScaleCompensate", 0)
        cmds.xform(j, worldSpace=True, matrix=cmds.xform(tmp[i], q=True, worldSpace=True, matrix=True))
        joints.append(j)
    return joints


def _build_temp_skeleton(skel, game_space, real_joints, placement=None):
    """A bare copy of the game skeleton under a group that carries the game space transform, times the
    rig's master placement when given (rig 1.4.0: Master_M moves the character, game Root included, while
    fo4_game_space stays at the origin; the clip plays where the master put the character)."""
    for stale in cmds.ls(TEMP_GROUP + "*", long=True) or []:
        cmds.delete(stale)
    grp = cmds.createNode("transform", name=TEMP_GROUP, skipSelect=True)
    if game_space or placement is not None:
        g = om.MMatrix(cmds.xform(game_space, q=True, worldSpace=True, matrix=True)) if game_space else om.MMatrix()
        if placement is not None:
            g = g * placement
        cmds.xform(grp, worldSpace=True, matrix=list(g))
    joints = []
    for i, bone in enumerate(skel.bones):
        safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in bone)
        parent = grp if skel.parents[i] < 0 else joints[skel.parents[i]]
        j = cmds.createNode("joint", name="fo4tmp_" + safe, parent=parent, skipSelect=True)
        j = cmds.ls(j, long=True)[0]
        cmds.setAttr(j + ".segmentScaleCompensate", 0)
        joints.append(j)
        real = real_joints.get(i)
        if real:
            cmds.xform(j, worldSpace=True, matrix=cmds.xform(real, q=True, worldSpace=True, matrix=True))
        else:
            T, R, S = skel.reference_pose[i]
            e = om.MQuaternion(*R).asEulerRotation()
            cmds.setAttr(j + ".translate", *T)
            cmds.setAttr(j + ".rotate", math.degrees(e.x), math.degrees(e.y), math.degrees(e.z))
    return cmds.ls(grp, long=True)[0], joints


# Controls that move game bones without being baked. The import puts them at their rig default
# (from the rig's manifest when it has one) and keys that on the start frame, so an old key on
# one of them cannot add to the baked pose. A mapping file may replace the list under "reset_controls".
RESET_CONTROLS = ["HipSwinger_M", "FKSub*", "IKSubArm_L", "IKSubArm_R", "IKSubLeg_L", "IKSubLeg_R", "Fingers_L", "Fingers_R"]
# Attributes of the IK limb controls that change the AS chain the game bones follow.
IK_RESET_ATTRS = ("Lenght1", "Lenght2", "stretchy", "antiPop", "volume", "Fatness1", "Fatness2")


def _reset_rig_state(mapping, namespace, report, time, both):
    """Put the controls in RESET_CONTROLS and the IK limb attributes at their defaults and key them."""
    manifest = None
    try:
        from . import rig_utils
        manifest = rig_utils.load_manifest(namespace)
    except Exception:
        manifest = None
    names = []
    for pattern in mapping.get("reset_controls", RESET_CONTROLS):
        found = cmds.ls(_ctrl_name(namespace, pattern), type="transform") or []
        names += [n for n in found if n not in names]
    plugs = []
    for node in names:
        for attr in cmds.listAttr(node, keyable=True, scalar=True) or []:
            if attr != "visibility":
                plugs.append((node, attr))
    for e in mapping.get("controls", []):
        if e.get("group") == "ik" and e.get("limb") and e.get("constraint") == "parent" and (both or report["limb_modes"].get(e["limb"]) == "ik"):
            node = _find_control(namespace, e["control"])
            if node:
                for attr in IK_RESET_ATTRS:
                    if cmds.attributeQuery(attr, node=node, exists=True):
                        plugs.append((node, attr))
    changed = []
    failures = []
    for node, attr in plugs:
        bare = node.split("|")[-1].rsplit(":", 1)[-1]
        default = None
        if manifest:
            default = ((manifest.get(bare) or {}).get("attributes") or {}).get(attr, {}).get("default")
        if default is None:
            default = _default_value("%s.%s" % (node, attr))
        if default is None:
            continue
        plug = "%s.%s" % (node, attr)
        try:
            keyed = bool(cmds.keyframe(plug, query=True, keyframeCount=True))
            if keyed or abs(float(cmds.getAttr(plug)) - float(default)) > 1e-9:
                why = []
                if _set_and_key(plug, default, time, failures=why):
                    changed.append("%s = %g%s" % (plug.split("|")[-1], default, "" if cmds.getAttr(plug, keyable=True) else " (not keyable, set)"))
                else:
                    failures.append("%s was not reset to %g: %s" % (plug.split("|")[-1], default, why[0] if why else "it cannot be set"))
        except Exception as e:
            failures.append("%s was not reset: %s" % (plug.split("|")[-1], e))
    if changed:
        report["rig_state"].append("%d channels of unbaked controls set to their rig default: %s" % (len(changed), ", ".join(changed[:6])))
    if failures:
        report["rig_state"].append("%d channel(s) could not be reset and may add to the pose: %s" % (len(failures), "; ".join(failures[:4])))
    report["reset_channels"] = changed
    report["reset_failures"] = failures
    return changed


def _ik_solved_bones(mapping, limb_modes, skel, bone_index):
    """Bone indices placed by an IK solve (upper and middle bone of each IK limb) and everything below them."""
    roots = set()
    for e in mapping.get("controls", []):
        if e.get("constraint") == "pole" and limb_modes.get(e.get("limb")) == "ik":
            for b in (e.get("bones") or [])[:2]:
                i = bone_index(b)
                if i >= 0:
                    roots.add(i)
    out = set()
    for i in range(len(skel)):
        j = i
        while j >= 0:
            if j in roots:
                out.add(i)
                break
            j = skel.parents[j]
    return out


def _fixup_pass(entries, bake, tmp, real_joints, skel, clip, start, step, limb_modes, mapping, tol=(1e-4, 1e-3), passes=3):
    """Re-match controls whose game bone is still off the clip after the bake, frame by frame.

    Inside one bakeResults call the rig's IK chains can be read before they are solved for
    the frame, so a control whose space hangs below an IK solved bone (PipboyBone on the
    forearm twist frame, fingers, the weapon in hand space) can be baked against a stale
    parent. Measured on the first person hunting rifle reload with IK arms: PipboyBone 54
    degrees and 0.95 units off. This pass visits every frame, compares the game bone with
    the source skeleton and moves the control by the world change that puts the bone back
    (the same step as the FK/IK match), parents before children, and keys it.
    Only controls below an IK solved bone are checked, so an all FK import costs nothing.
    """
    def bone_index(name):
        return _bone_index(skel, name, "")
    solved = _ik_solved_bones(mapping, limb_modes, skel, bone_index)
    out = {"controls": [], "frames": 0, "checked": 0, "worst_before": (0.0, 0.0), "worst_after": (0.0, 0.0)}
    if not solved:
        return out
    jobs = []
    for e, ctrl, idx in entries:
        kind_c = e.get("constraint", "orient")
        if ctrl not in bake or kind_c not in ("orient", "parent", "point") or e.get("group") == "ik":
            continue
        b = idx[0]
        if b not in solved or b in [i for x in mapping.get("controls", []) if x.get("constraint") == "pole"
                                    for i in [bone_index(y) for y in (x.get("bones") or [])[:2]]]:
            continue
        real = real_joints.get(b)
        if not real or b >= len(tmp):
            continue
        depth, j = 0, b
        while j >= 0:
            depth, j = depth + 1, skel.parents[j]
        jobs.append((depth, ctrl, real, tmp[b], bake[ctrl], kind_c))
    jobs.sort(key=lambda x: x[0])
    out["checked"] = len(jobs)
    if not jobs:
        return out
    fixed, frames_fixed = set(), set()
    n = len(clip["frames"])
    for f in range(n):
        t = start + f * step
        cmds.currentTime(t, edit=True)
        for _d, ctrl, real, src, attrs, kind_c in jobs:
            target = space_switch.world_matrix(src)
            d, r = space_switch.matrix_error(space_switch.world_matrix(real), target)
            out["worst_before"] = (max(out["worst_before"][0], d), max(out["worst_before"][1], r))
            if d <= tol[0] and r <= tol[1]:
                continue
            for _p in range(passes):
                delta = space_switch.world_matrix(real).inverse() * target
                want = space_switch.world_matrix(ctrl) * delta
                space_switch.set_world_matrix(ctrl, want, attrs)
                d, r = space_switch.matrix_error(space_switch.world_matrix(real), target)
                if d <= tol[0] and r <= tol[1]:
                    break
            cmds.setKeyframe(ctrl, attribute=attrs, time=t)
            out["worst_after"] = (max(out["worst_after"][0], d), max(out["worst_after"][1], r))
            fixed.add(ctrl.split("|")[-1])
            frames_fixed.add(f)
    out["controls"] = sorted(fixed)
    out["frames"] = len(frames_fixed)
    if fixed:
        curves = []
        for _d, ctrl, _r, _s, attrs, _k in jobs:
            if ctrl.split("|")[-1] in fixed:
                for a in attrs:
                    if a.startswith("r"):
                        curves += cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="animCurve") or []
        if curves:
            # Only this clip's keys: in a batch the curves also hold earlier clips, whose keys stay as they are.
            cmds.filterCurve(curves, startTime=start, endTime=start + (n - 1) * step)
    return out


REDUCE_TOLERANCE = (0.001, 0.01)      # units, degrees: key reduction on the FO4 extra controls


def _rdp(times, values, tol):
    """Indices to keep so straight lines between them stay within tol of every value."""
    keep = {0, len(values) - 1}
    stack = [(0, len(values) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        ta, tb, va, vb = times[a], times[b], values[a], values[b]
        worst, at = -1.0, None
        for i in range(a + 1, b):
            u = (times[i] - ta) / (tb - ta) if tb != ta else 0.0
            d = abs(values[i] - (va + (vb - va) * u))
            if d > worst:
                worst, at = d, i
        if worst > tol:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return sorted(keep)


def reduce_keys(entries, bake, start, end, extras=False):
    """Fewer keys after a rig import, without changing the result beyond a stated tolerance.

    Every baked channel that holds one value over the clip keeps a key at each end of the clip, with
    linear tangents: exact, also when a later import adds keys after the clip. With extras, the FO4 extra controls (the
    ones the rig describes in fo4RigInfo: anim objects, weapon parts, camera) also lose keys that
    a straight line between their neighbours reproduces within REDUCE_TOLERANCE; the kept keys get
    linear tangents and the error is measured on every frame after the change."""
    extra_ctrls = set(ctrl for e, ctrl, _i in entries if e.get("from_rig_info"))
    removed = channels = 0
    worst_t = worst_r = 0.0

    def static(ctrl, a):
        curves = cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="animCurve") or []
        if len(curves) != 1:
            return False
        v = cmds.keyframe(curves[0], query=True, time=(start - 1e-3, end + 1e-3), valueChange=True) or []
        return bool(v) and max(v) - min(v) <= 1e-9
    for ctrl, attrs in bake.items():
        # Rotation is thinned only when all three rotate channels hold one value. An Euler filter works on the
        # three channels together; with one of them reduced to two keys it could rewrite the others into a
        # solution the lone channel does not follow (a precaution, not an observed fault).
        rot_static = all(static(ctrl, a) for a in attrs if a.startswith("r"))
        for a in attrs:
            plug = "%s.%s" % (ctrl, a)
            curves = cmds.listConnections(plug, source=True, destination=False, type="animCurve") or []
            if len(curves) != 1:
                continue
            curve = curves[0]
            times = cmds.keyframe(curve, query=True, time=(start - 1e-3, end + 1e-3), timeChange=True) or []
            values = cmds.keyframe(curve, query=True, time=(start - 1e-3, end + 1e-3), valueChange=True) or []
            if len(times) < 3:
                continue
            if max(values) - min(values) <= 1e-9 and (not a.startswith("r") or rot_static):
                # A key at each end of the clip with linear tangents: the segment between them stays flat even when
                # a later import (a batch) adds keys after the clip, which a single key would not survive.
                drop = times[1:-1]
                if drop:
                    cmds.cutKey(curve, time=(drop[0] - 1e-4, drop[-1] + 1e-4), clear=True)
                cmds.keyTangent(curve, time=(times[0], times[-1]), inTangentType="linear", outTangentType="linear")
                removed += len(drop)
                channels += 1
                continue
            if not (extras and ctrl in extra_ctrls) or max(values) - min(values) <= 1e-9:
                continue
            rot = a.startswith("r")
            tol = REDUCE_TOLERANCE[1] if rot else REDUCE_TOLERANCE[0]
            kept = _rdp(times, values, tol * 0.5)
            drop = [t for i, t in enumerate(times) if i not in set(kept)]
            if not drop:
                continue
            for a_i, b_i in zip(kept[:-1], kept[1:]):
                if b_i > a_i + 1:      # one cut per run of removed keys
                    cmds.cutKey(curve, time=(times[a_i + 1] - 1e-4, times[b_i - 1] + 1e-4), clear=True)
            cmds.keyTangent(curve, time=(start - 1e-3, end + 1e-3), inTangentType="linear", outTangentType="linear")
            err = 0.0
            for t, v in zip(times, values):
                now = cmds.keyframe(curve, query=True, eval=True, time=(t, t), valueChange=True)[0]
                err = max(err, abs(now - v))
            if rot:
                worst_r = max(worst_r, err)
            else:
                worst_t = max(worst_t, err)
            removed += len(drop)
            channels += 1
    line = ("Key reduction: %d keys removed on %d channels; channels that hold one value keep a key at each end (exact)%s."
            % (removed, channels, ", the FO4 extra controls changed by at most %.5f units and %.4f degrees on any frame" % (worst_t, worst_r)
               if extras else ""))
    return {"removed": removed, "channels": channels, "worst_translation": worst_t, "worst_rotation": worst_r, "line": line}


def rig_tools_module(namespace=None):
    """The rig lane's fo4_rig_tools module, or None: maya_fo4.user_paths.find_rig_tools, the one lookup the toolkit
    uses (the setting rig_tools_folder or FO4_RIG_TOOLS, the rig folder's tools, the tools folder beside or above
    the rig file a scene references, then beside the open scene)."""
    from . import user_paths
    try:
        return user_paths.find_rig_tools(namespace)
    except Exception:
        return None


def _call_fix_twist_wrap(namespace, start, end, log):
    """fo4_rig_tools.fix_twist_wrap on both arms over the imported range, when the rig tools have it."""
    mod = rig_tools_module()
    fn = getattr(mod, "fix_twist_wrap", None) if mod else None
    if fn is None:
        return {"called": False, "reason": "fo4_rig_tools.fix_twist_wrap is not available"}
    out = {"called": True, "arms": {}}
    for side in ("L", "R"):
        try:
            res = fn(side, (start, end), namespace=namespace or "")
            out["arms"][side] = {k: [(float(t), float(c)) for t, c in v] for k, v in (res or {}).items()}
        except Exception as e:
            out["arms"][side] = "failed: %s" % e
    hits = sum(len(v) for a in out["arms"].values() if isinstance(a, dict) for v in a.values())
    if hits:
        log("Twist wrap fix: %d crossing(s) of 180 degrees kept continuous on the twist rings." % hits)
    return out


WRAP_EVAL_FRAMES = 40       # frames sampled after a crossing to judge it (evenly spread up to the next crossing)


def wrap_window(frame_times, t0, t1, cap=WRAP_EVAL_FRAMES):
    """The whole frames a twist crossing at t0 decides: from the crossing up to the next crossing t1 (None: the clip's
    end), at most cap of them, evenly spread.

    Not wider: the crossings are decided in time order, each with the earlier decisions applied, so the next crossing's
    own decision restores the frames after it (a snap that comes back is unwound at both ends or at neither). Audit A13
    item 3 asked for at least five frames; tried on the 60 clip check, five frames reaching past the next crossing judged
    the arm after the return with only the first unwind applied, and left the kneeling grenade throw's crossing in place
    (forearm twist bones 104.6 degrees off at worst in local rotation, as with the wrap fix off, against 17.9 with this window;
    test_rig140 twist_wrap_source). A crossing whose next crossing comes
    within the same frame decides no whole frame and is left as the clip has it."""
    sel = [x for x in frame_times if x >= t0 - 1e-6 and (t1 is None or x < t1 - 1e-6)]
    if len(sel) > cap:
        sel = [sel[int(round(k * (len(sel) - 1) / float(cap - 1)))] for k in range(cap)]
    return sel


def wrap_score(per_frame):
    """How far a variant of the arm is from the clip over a crossing's window: the median of the per-frame distances, so
    one frame cannot outvote the rest of the window (audit A13 item 3: the mean let one frame decide). A window of one or
    two frames is all the crossing changes, and those frames decide."""
    v = sorted(per_frame)
    n = len(v)
    if not n:
        return 0.0
    return v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])


def _twist_wrap_against_source(namespace, start, end, step, tmp, real_joints, log, batch=None):
    """fo4_rig_tools.fix_twist_wrap on both arms, deciding each crossing against the source clip (audit 21, D1).

    The rig's automatic twist reads a jump of more than 180 degrees as a turn past 180 and the wrap fix would add a
    turn to the twist rings from there on. That is right only when the jump is the rig's own artefact (its IK solve or
    its Euler representation), with the clip's twist bones continuous across it. Vanilla clips flip their twist bones
    at plus or minus 180 instead, and several snap the hand across in one frame; unwinding those put the forearm twist
    bones a third of a turn off for the rest of the clip (missile launcher reload: 120.8 degrees from frame 63).

    For every crossing find_twist_wraps reports, in time order per arm segment, the arm is evaluated with and without
    that unwind (the crossings kept so far applied), and the twist bones of the segment are compared with the source
    skeleton (tmp, keyed with the clip) on up to WRAP_EVAL_FRAMES whole frames from the crossing to the next one. The
    variant closer to the clip is kept; a tie leaves the clip's own flip. Rig tools whose fix_twist_wrap takes no
    explicit crossings get the same test for the whole arm at once (all of its crossings, or none).

    batch (batch_import): {"prior": {"L": {segment: [(time, turns)]}, "R": ...}, "range_start": frame}. The crossings
    kept for earlier clips of the batch stay applied, and each clip's unwinds are closed by an opposite crossing half a
    frame after its last frame (in the gap before the next clip), so no compensation leaks into the next clip, whose
    twist is measured afresh. The kept lists are written back into batch["prior"]."""
    import inspect
    mod = rig_tools_module()
    fn = getattr(mod, "fix_twist_wrap", None) if mod else None
    find = getattr(mod, "find_twist_wraps", None) if mod else None
    remove = getattr(mod, "remove_twist_wrap_fix", None) if mod else None
    table = getattr(mod, "twist_table", None) if mod else None
    if fn is None or find is None or remove is None or table is None:
        return {"called": False, "reason": "fo4_rig_tools has no fix_twist_wrap with find_twist_wraps"}
    try:
        per_crossing = "wraps" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        per_crossing = False
    ns = namespace or ""
    prefix = (ns if ns.endswith(":") else ns + ":") if ns else ""
    index_of = {}
    for i, j in (real_joints or {}).items():
        if j:
            index_of[j.split("|")[-1].rsplit(":", 1)[-1]] = i
    quiet = lambda m: None
    out = {"called": True, "arms": {}, "decisions": [], "per_crossing": per_crossing}
    frame_times = []
    t = float(start)
    while t <= end + 1e-6:
        frame_times.append(t)
        t += step

    def error(bones, t0, t1):
        """wrap_score over wrap_window: the median, over the frames from the crossing to the next one, of the twist bones'
        mean distance to the clip."""
        sel = wrap_window(frame_times, t0, t1)
        if not sel or not bones:
            return 0.0
        per_frame = []
        for x in sel:
            cmds.currentTime(x, edit=True, update=True)
            per_frame.append(sum(space_switch.matrix_error(space_switch.world_matrix(real_joints[b]),
                                                           space_switch.world_matrix(tmp[b]))[1] for b in bones) / len(bones))
        return wrap_score(per_frame)

    if batch is not None and not per_crossing:
        return {"called": False, "reason": "the rig tools' fix_twist_wrap takes no explicit crossings, so a batch cannot keep "
                                           "each clip's decision; the twist wrap fix was not run"}
    lo = float(batch["range_start"]) if batch is not None else float(start)
    hi = float(end) + 1.0 if batch is not None else float(end)

    def merged(side, chosen):
        out_m = {}
        for s, h in ((batch or {}).get("prior", {}).get(side) or {}).items():
            out_m.setdefault(s, []).extend(h)
        for s, h in chosen.items():
            if h:
                out_m.setdefault(s, []).extend(h)
                total = sum(int(k) for _t, k in h)
                if batch is not None and total:
                    out_m[s].append((float(end) + 0.5, -total))
        return {s: sorted(h) for s, h in out_m.items() if h}

    def apply(side, chosen):
        m = merged(side, chosen)
        if not m:
            remove(side, namespace=ns)
            return {}
        if per_crossing:
            return fn(side, (lo, hi), namespace=ns, wraps=m, log=quiet) or {}
        return fn(side, (start, end), namespace=ns) or {}

    for side in ("L", "R"):
        try:
            cands = find(side, (start, end), namespace=ns) or {}
            if not cands:
                out["arms"][side] = {}
                continue
            bones = {}
            for ring, e in table(prefix).items():
                if ring.endswith("_" + side) and e.get("segment") in cands:
                    b = index_of.get(e.get("bone"))
                    if b is not None and b < len(tmp):
                        bones.setdefault(e["segment"], []).append(b)
            if per_crossing:
                kept = {seg: [] for seg in cands}
                for seg in sorted(cands):
                    hits = cands[seg]
                    for k, (tc, turns) in enumerate(hits):
                        t_next = hits[k + 1][0] if k + 1 < len(hits) else None
                        trial = dict(kept)
                        trial[seg] = kept[seg] + [(tc, turns)]
                        apply(side, trial)
                        e_with = error(bones.get(seg), tc, t_next)
                        apply(side, kept)
                        e_without = error(bones.get(seg), tc, t_next)
                        keep = e_with < e_without
                        if keep:
                            kept[seg] = trial[seg]
                        out["decisions"].append({"arm": side, "segment": seg, "time": round(float(tc), 4), "turns": int(turns),
                                                 "error_with": round(e_with, 3), "error_without": round(e_without, 3), "kept": keep})
                res = apply(side, kept)
                if batch is not None:
                    batch.setdefault("prior", {})[side] = merged(side, kept)
            else:
                first = min(h[0][0] for h in cands.values())
                res = apply(side, cands)
                e_with = sum(error(bones.get(seg), first, None) for seg in cands)
                apply(side, {})
                e_without = sum(error(bones.get(seg), first, None) for seg in cands)
                keep = e_with < e_without
                res = apply(side, cands) if keep else {}
                out["decisions"].append({"arm": side, "segment": "all", "time": round(float(first), 4), "turns": None,
                                         "error_with": round(e_with, 3), "error_without": round(e_without, 3), "kept": keep})
            out["arms"][side] = {k: [(float(a), float(c)) for a, c in v] for k, v in (res or {}).items()}
        except Exception as e:
            out["arms"][side] = "failed: %s" % e
    n_all = len(out["decisions"])
    n_kept = sum(1 for d in out["decisions"] if d["kept"])
    if n_all:
        log("Twist wrap fix: %d of %d crossing(s) of 180 degrees unwound (closer to the clip that way); %d left as the clip has "
            "them (the clip's own twist flips there)." % (n_kept, n_all, n_all - n_kept))
        for d in out["decisions"]:
            log("  %s arm, %s twist, frame %.2f: %s (twist bones %.1f degrees from the clip with the unwind, %.1f without)"
                % (d["arm"], d["segment"], d["time"], "unwound" if d["kept"] else "left", d["error_with"], d["error_without"]))
    return out


def import_to_rig(clip_or_path, mapping=None, options=None, log=None):
    """Bake an HKX clip onto rig controls, in DG evaluation (see evalguard.dg_evaluation). See _import_to_rig.

    With options["fidelity"] (the default) the game joints are sampled afterwards and
    report["fidelity"] compares them with the clip (import_fidelity.fidelity), and the
    summary lines go to the log and to report["fidelity_lines"].
    """
    from .evalguard import dg_evaluation
    from . import session
    log = log or (lambda m: None)
    # busy: an installer started now waits until the import has finished (maya_fo4.session)
    with session.busy("import"), dg_evaluation():
        # A weapon offset control (the sphere) stays a layer on top of the clip: the clip is baked with it at rest.
        from . import weapon_control
        ns = merged_options(options).get("namespace")
        if ns is None:
            try:
                from . import scene as _scene
                ns = _scene.find_game_skeleton(namespace=None).namespace or ""
            except Exception:
                ns = ""
        try:
            held = weapon_control.offsets_at_rest(ns)
        except Exception:
            held = None
        if held is not None:
            with held:
                report = _import_to_rig(clip_or_path, mapping, options, log)
            if held.moved() and not merged_options(options).get("bake_weapon_control", True):
                text = "The weapon offset control keeps its values and keys: they play on top of the imported clip."
                log(text)
                report.setdefault("notes", []).append(text)
        else:
            report = _import_to_rig(clip_or_path, mapping, options, log)
        if merged_options(options).get("bake_weapon_control", True):
            try:
                baked = weapon_control.bake_to_offset(ns, report.get("start_frame"), report.get("end_frame"), log,
                                                      old_grip=held.rig_grip if held is not None else None)
            except Exception as ex:
                baked = None
                log("Weapon controller: the animation stays on the rig's weapon control (%s)." % ex)
            if baked:
                report["weapon_control"] = baked
        _attach_game_pose(report)
        if merged_options(options).get("fidelity", True):
            _attach_fidelity(report, log)
        report.pop("_clip", None)
        report.pop("_coverage", None)
        return report


def summary_notes(report, clip):
    """Lines that explain results the per bone numbers do not: additive composition, the paired
    offset, the reference frame duration, events with empty text, key reduction."""
    info = clip.get("_import_info") or {}
    out = []
    add = info.get("additive")
    if add and add.get("mode") == "base":
        where = ("the reference pose" if add.get("base") == "reference"
                 else "frame %s of %s" % (add.get("baseFrame"), os.path.basename(str(add.get("baseClip")))))
        out.append("Additive clip (blend hint %d): the numbers below compare the rig with the clip composed onto %s, which is "
                   "what the rig shows. The export removes that base again and writes differences with blend hint %d."
                   % (add["hint"], where, add["hint"]))
    elif add and add.get("mode") == "raw":
        out.append("Additive clip (blend hint %d): the joints hold the stored differences, not a pose; the export writes them "
                   "back unchanged." % add["hint"])
    if info.get("syncOffset"):
        so = info["syncOffset"]
        out.append("Paired clip: SyncAnimOffset (translation %.3f, %.3f, %.3f) is in the import record and comes back on export "
                   "with \"Paired clip\" on auto." % (so[12], so[13], so[14]))
    if info.get("referenceFrameDuration") is not None:
        out.append("The source's reference frame states %.4f s against an animation of %.4f s; an export writes the animation's "
                   "length." % (info["referenceFrameDuration"], (len(clip["frames"]) - 1) / float(clip["fps"])))
    emp = info.get("emptyAnnotations")
    if emp:
        out.append("%d event(s) with empty text (frames %s): %s." % (emp["count"], ", ".join(str(f) for f in emp["frames"]),
                                                                     "kept, and exported again as they came" if emp["kept"] else "dropped"))
    if (report.get("key_reduction") or {}).get("removed"):
        out.append(report["key_reduction"]["line"])
    out += [n for n in report.get("notes") or [] if "master control" in n]
    ao = report.get("anim_object_controls")
    if ao:
        out.append("AnimObject controls shown (%s = Shown): the clip moves %s." % (ao["plug"].split("|")[-1], ", ".join(ao["bones"])))
    return out


HANDS_FOLLOW_WEAPON = {"off": (), "both": ("R", "L"), "right": ("R",), "left": ("L",), "grip": None}
HANDS_FOLLOW_WEAPON_LABELS = [("Off", "off"), ("Both hands", "both"), ("Right hand only", "right"), ("Left hand only", "left"),
                              ("Hands that grip the weapon", "grip")]


def hands_follow_weapon_available(namespace):
    """True when the rig in this namespace has a Weapon space on its IK hands (rig 2.2.2)."""
    try:
        return bool(space_switch.weapon_hand_entries(namespace or ""))
    except Exception:
        return False


def plan_hands_follow_weapon(opts, clip, skel, ctrl_ns, limb_modes, notes, log=None):
    """What the option hands_follow_weapon does for this clip, or None (off, or nothing to do; the reason goes to notes).
    Raises ImportRefused, before the scene changes, when the weapon control is asked to follow a hand: the weapon would
    follow a hand that follows the weapon."""
    from . import weapon_grip
    choice = opts.get("hands_follow_weapon") or "off"
    if choice == "off":
        return None
    if choice not in HANDS_FOLLOW_WEAPON:
        raise ImportRefused("Unknown hands_follow_weapon %r: use off, both, right, left or grip." % choice)
    known = space_switch.list_space_controls(namespace=ctrl_ns)
    hand_entries = space_switch.weapon_hand_entries(ctrl_ns, known)
    label = "Hands in IK follow the weapon"
    if not hand_entries:
        notes.append("%s: this rig's IK hands have no Weapon space (rig 2.2.2 adds it), so the hands stay in their default space." % label)
        return None
    if not weapon_grip.animates_weapon(clip, skel):
        notes.append("%s: the clip does not move the Weapon bone, so the hands stay in their default space." % label)
        return None
    grip = None
    if choice == "grip":
        grip = weapon_grip.measure(clip, skel)
        hands = list(grip["gripping"])
        notes.append(weapon_grip.describe(grip))
    else:
        hands = list(HANDS_FOLLOW_WEAPON[choice])
    for h in list(hands):
        arm = "arm_" + h
        if limb_modes.get(arm) != "ik":
            hands.remove(h)
            notes.append("%s: the %s arm is imported in FK, so its IK hand is left as it is." % (label, space_switch.HAND_NAMES[h]))
        elif h not in hand_entries:
            hands.remove(h)
            notes.append("%s: the %s IK hand has no Weapon space on this rig." % (label, space_switch.HAND_NAMES[h]))
    if not hands:
        notes.append("%s: no hand to put in Weapon space for this clip." % label)
        return None
    weapon = space_switch.weapon_entry(hand_entries, known)
    if weapon is None:
        notes.append("%s: the rig names no weapon control for its Weapon space, so the hands stay in their default space." % label)
        return None
    asked = opts.get("weapon_space") or "default"
    if asked == "keep":
        now = space_switch.current_space(weapon)
        ws = now if now in space_switch.WEAPON_FREE_SPACES else None
        if ws is None:
            raise ImportRefused("%s needs the weapon control (%s) in COG or World, and Keep the scene's spaces would keep it in "
                                "%s: the weapon would follow a hand that follows the weapon. Choose Weapon in COG or Weapon in World "
                                "under Weapon space, or turn the hand option off. Nothing was imported." % (label, weapon["name"], now))
    elif asked in ("default",):
        ws = "COG"
    elif asked in space_switch.WEAPON_FREE_SPACES:
        ws = asked
    else:
        raise ImportRefused("%s needs the weapon control (%s) in COG or World, but Weapon space asks for %s: the weapon would "
                            "follow a hand that follows the weapon. Choose Weapon in COG or Weapon in World, or turn the hand "
                            "option off. Nothing was imported." % (label, weapon["name"], asked))
    if ws not in weapon["spaces"]:
        notes.append("%s: the weapon control has no %s space, so the hands stay in their default space." % (label, ws))
        return None
    return {"hands": hands, "hand_entries": {h: hand_entries[h] for h in hands}, "weapon": weapon, "weapon_space": ws,
            "choice": choice, "grip": grip}


def apply_hands_follow_weapon(plan, ctrl_ns, start, end, log=None):
    """After the bake: the weapon control to COG or World, then the planned IK hands to Weapon space, each with its world
    motion kept on every frame. The weapon is baked in its usual space first (where its channels are the clip's own
    values, relative to the hand), so the game joints come out as without the option. The spaces are keyed on the start
    frame. Returns the report part."""
    entries = [plan["hand_entries"][h] for h in plan["hands"]]
    weapon = plan["weapon"]
    known = space_switch.list_space_controls(namespace=ctrl_ns)

    def to(group, space):
        if _APPEND["range"] is None:
            r = space_switch.switch_space(group, space, mode="all", every_frame=True, entries=known)
            for e in group:
                space_switch._key_space(e, start, space)
        else:
            r = space_switch.switch_space(group, space, mode="range", start=start, end=end, every_frame=True, entries=known)
        return r.get("controls") or []
    rows = []
    if space_switch.current_space(weapon, start) != plan["weapon_space"]:
        rows += to([weapon], plan["weapon_space"])
        known = space_switch.list_space_controls(namespace=ctrl_ns)
    rows += to(entries, space_switch.WEAPON_SPACE)
    rows = [r for r in rows if not r.get("skipped")]
    worst_t = max([r["max_position_error"] for r in rows] or [0.0])
    worst_r = max([r["max_rotation_error_deg"] for r in rows] or [0.0])
    names = " and ".join(space_switch.HAND_NAMES[h] for h in plan["hands"])
    line = ("Hands in IK follow the weapon: the %s IK hand%s in Weapon space, the weapon control (%s) in %s, keyed on the start "
            "frame; moving the weapon control carries the hand%s (largest change while switching %.1e units, %.1e degrees)."
            % (names, "s are" if len(plan["hands"]) > 1 else " is", plan["weapon"]["name"], plan["weapon_space"],
               "s" if len(plan["hands"]) > 1 else "", worst_t, worst_r))
    return {"hands": list(plan["hands"]), "weapon": plan["weapon"]["name"], "weapon_space": plan["weapon_space"],
            "choice": plan["choice"], "grip": plan.get("grip"), "max_position_error": worst_t,
            "max_rotation_error_deg": worst_r, "line": line}


def _attach_game_pose(report):
    """Add the game joints' pose (import_record.game_pose) to the record the import just wrote, outside its undo chunk
    and with undo off, as the fidelity check samples: undoing the import puts the record attribute back as it was."""
    rec = report.get("clip_info")
    if not rec:
        return
    now = cmds.currentTime(query=True)
    undo_on = cmds.undoInfo(query=True, state=True)
    if undo_on:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        ns = report.get("namespace") or ""
        root = scenemod.find_game_skeleton(namespace=ns).joints.get(0)
        if not root or not cmds.attributeQuery(CLIP_INFO_ATTR, node=root, exists=True):
            return
        records = json.loads(cmds.getAttr(root + "." + CLIP_INFO_ATTR) or "[]")
        for r in reversed(records if isinstance(records, list) else []):
            if not isinstance(r, dict):
                continue
            if r.get("startFrame") == rec.get("startFrame") and r.get("endFrame") == rec.get("endFrame") \
                    and r.get("sourcePath") == rec.get("sourcePath") and "gamePose" not in r:
                r["gamePose"] = import_record.game_pose(ns, float(r["startFrame"]), float(r["endFrame"]))
                rec["gamePose"] = r["gamePose"]
                cmds.setAttr(root + "." + CLIP_INFO_ATTR, json.dumps(records), type="string")
                break
    except Exception as e:
        report.setdefault("notes", []).append("The import record has no game pose (%s); the exporter compares it by its keys." % e)
    finally:
        cmds.currentTime(now, edit=True)
        if undo_on:
            cmds.undoInfo(stateWithoutFlush=True)


def _remove_placement(sampled, placement, namespace):
    """Take the master placement P back out of the sampled Root track, so the fidelity check compares the clip
    with the clip: Root in game space = sampled Root * G * inverse(P) * inverse(G), G the game space world matrix."""
    gs_node = scenemod.find_game_space(namespace)
    g = om.MMatrix(cmds.xform(gs_node, q=True, worldSpace=True, matrix=True)) if gs_node else om.MMatrix()
    q = g * om.MMatrix(placement).inverse() * g.inverse()
    frames = sampled.get("frames") or []
    for f, row in enumerate(frames):
        if not row:
            continue
        T, R, S = row[0]
        tm = om.MTransformationMatrix()
        tm.setRotation(om.MQuaternion(*R))
        tm.setTranslation(om.MVector(*T), om.MSpace.kTransform)
        out = om.MTransformationMatrix(tm.asMatrix() * q)
        t = out.translation(om.MSpace.kTransform)
        r = out.rotation(asQuaternion=True)
        row = list(row)
        row[0] = ((t.x, t.y, t.z), (r.x, r.y, r.z, r.w), S)
        frames[f] = row


def animated_anim_objects(clip, skel, pos_tol=0.01, rot_tol=0.5):
    """AnimObject bones the clip moves away from the skeleton's reference pose (more than pos_tol units or
    rot_tol degrees on some frame). Ordinary clips carry these tracks at rest (within 0.04 degrees)."""
    out = []
    for t, b in enumerate(clip.get("bone_indices") or []):
        if b >= len(skel.bones) or not skel.bones[b].startswith("AnimObject"):
            continue
        T0, R0, _S = skel.reference_pose[b]
        for row in clip["frames"]:
            T, R = row[t][0], row[t][1]
            if qm.v_len(qm.v_sub(T, T0)) > pos_tol or qm.q_angle_deg(R, R0) > rot_tol:
                out.append(skel.bones[b])
                break
    return out


def animates_cam_target(clip, skel, pos_tol=0.01, rot_tol=0.5):
    """True when the clip moves the CamTarget bone away from the reference pose (third person clips that aim the camera)."""
    for t, b in enumerate(clip.get("bone_indices") or []):
        if b >= len(skel.bones) or skel.bones[b] != "CamTarget":
            continue
        T0, R0, _S = skel.reference_pose[b]
        for row in clip["frames"]:
            T, R = row[t][0], row[t][1]
            if qm.v_len(qm.v_sub(T, T0)) > pos_tol or qm.q_angle_deg(R, R0) > rot_tol:
                return True
    return False


FIDELITY_FPS = 60.0


def _attach_fidelity(report, log):
    """Sample the game joints over the imported range and compare them with the clip the import used."""
    from . import import_fidelity as fidmod
    from . import sampling
    clip = report.pop("_clip", None)
    if clip is None:
        return
    now = cmds.currentTime(query=True)
    # Looking is not something to undo: with undo on, the sampler's time changes would become the
    # last entries of the undo queue, and one Ctrl+Z would no longer remove the import.
    undo_on = cmds.undoInfo(query=True, state=True)
    if undo_on:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        # A clip above FIDELITY_FPS is checked on every k-th frame (and its last): each sample steps the scene, and
        # the 2801 frames of a 480 fps clip took 30 seconds to visit. Neighbouring frames of such a clip differ by
        # less than the error the check looks for.
        count = len(clip["frames"])
        stride = max(1, int(clip["fps"] // FIDELITY_FPS))
        picks = list(range(0, count, stride))
        if picks[-1] != count - 1:
            picks.append(count - 1)
        if stride > 1:
            step = _scene_fps() / clip["fps"]
            sampled = sampling.sample_clip(times=[report["start_frame"] + i * step for i in picks], fps=clip["fps"] / stride,
                                           namespace=report.get("namespace"), skeleton=report["skeleton"], log=lambda m: None)
            checked = dict(clip, frames=[clip["frames"][i] for i in picks])
        else:
            sampled = sampling.sample_clip(report["start_frame"], report["end_frame"], fps=clip["fps"], namespace=report.get("namespace"),
                                           skeleton=report["skeleton"], log=lambda m: None)
            checked = clip
        if report.get("master_placement"):
            _remove_placement(sampled, report["master_placement"], report.get("namespace") or "")
        fid = fidmod.fidelity(checked, sampled, report["skeleton"], report.get("_coverage"), report.get("ignored_channels"))
        fid["stride"] = stride
        fid["context"] = {"kind": report["skeleton"],
                          "ik_arms": any(report.get("limb_modes", {}).get(l) == "ik" for l in ("arm_L", "arm_R"))}
        report["fidelity"] = fid
        report["fidelity_lines"] = summary_notes(report, clip) + fidmod.summary_lines(fid)
        if stride > 1:
            report["fidelity_lines"].append("Fidelity measured on %d of the %d clip frames: one in %d (%g per second) and the last."
                                            % (len(picks), count, stride, clip["fps"] / stride))
        for line in report["fidelity_lines"]:
            log(line)
    except Exception as e:
        report["fidelity"] = None
        report["fidelity_lines"] = ["The fidelity check could not run: %s" % e]
        log(report["fidelity_lines"][0])
    finally:
        report.pop("_coverage", None)
        cmds.currentTime(now, edit=True)
        if undo_on:
            cmds.undoInfo(stateWithoutFlush=True)


def _import_to_rig(clip_or_path, mapping=None, options=None, log=None):
    """Bake an HKX clip onto rig controls through a mapping table. Returns a report dict.

    mapping is a dict or the path of a JSON file (default: the AdvancedSkeleton table).
    """
    log = log or (lambda m: None)
    opts = merged_options(options)
    if mapping is None or isinstance(mapping, str):
        mapping = load_mapping(mapping)
    report = {"skipped_channels": [], "curves": 0, "constrained": [], "missing_controls": [], "missing_bones": [],
              "limb_modes": {}, "twist": [], "bookmarks": 0, "rotation_only": [],
              "spaces": [], "twist_swing": {}, "twist_notes": [], "notes": [], "preset": opts.get("preset"),
              "coverage_gaps": [], "ignored_channels": [], "fixup": {}, "twist_wrap": None}
    del _KEY_RECORDS[:]
    cancelled = False
    offset_state = {}       # the bone length offsets as they were, to put back when the import fails
    if opts["annotations"]:
        annmod._ensure_plugin()      # Maya's own bookmark plugin. Loading it inside the chunk would flush the undo queue.
    cmds.undoInfo(openChunk=True, chunkName="FO4 import HKX to rig")
    gui = not cmds.about(batch=True)
    temp_group = None
    made = []
    try:
        _tick(opts, 0.0, "Reading the clip")
        clip, kind = prepare_clip(clip_or_path, opts, log, report["notes"], target="rig")
        try:
            gs = scenemod.find_game_skeleton(namespace=opts["namespace"], kind=kind or "auto")
            real_joints, game_space, ns, kind = gs.joints, gs.game_space, gs.namespace, gs.kind
        except RuntimeError:
            real_joints, game_space, ns, kind = {}, scenemod.find_game_space(opts["namespace"] or ""), opts["namespace"] or "", kind or "3rd"
        ctrl_ns = opts.get("control_namespace")
        if ctrl_ns is None:
            ctrl_ns = ns
        # A scaled Master_M or Main is refused before anything in the scene changes (audit A11, item 7).
        from . import rig_utils as _ru
        problem = _ru.master_problem(ctrl_ns)
        if problem:
            raise RuntimeError(problem)
        skel = skeleton_data.get(kind)
        if opts.get("use_rig_info", True):
            mapping = augment_mapping_from_scene(mapping, ctrl_ns)
        # Hands in IK follow the weapon: decided (or refused) before anything in the scene changes.
        n_notes = len(report["notes"])
        hands_plan = plan_hands_follow_weapon(opts, clip, skel, ctrl_ns, resolve_limb_modes(mapping, opts), report["notes"], log)
        for line in report["notes"][n_notes:]:
            log(line)
        start = float(opts["start_frame"])
        step = _scene_fps() / clip["fps"]
        end = start + (len(clip["frames"]) - 1) * step
        if gui:
            cmds.refresh(suspend=True)
        cmds.currentTime(start, edit=True)

        # limb modes
        # Each limb's FK/IK switch is set and keyed on the first frame, so the rig shows the
        # controls that receive the keys.
        limbs = mapping.get("limbs", {})
        report["limb_modes"] = resolve_limb_modes(mapping, opts)
        report["rig_state"] = []
        for limb, info in limbs.items():
            limb_mode = report["limb_modes"][limb]
            attr = info.get("blend_attr")
            if attr:
                plug = _ctrl_name(ctrl_ns, attr)
                if cmds.objExists(plug):
                    value = info.get("ik_value", 10) if limb_mode == "ik" else info.get("fk_value", 0)
                    _set_and_key(plug, value, start, report["rig_state"], attr)
                    node = plug.rsplit(".", 1)[0]
                    for extra in mapping.get("limb_default_attrs", LIMB_DEFAULT_ATTRS):
                        if cmds.attributeQuery(extra, node=node, exists=True):
                            default = _default_value("%s.%s" % (node, extra))
                            if default is not None:
                                _set_and_key("%s.%s" % (node, extra), default, start, report["rig_state"],
                                             "%s.%s (rig default)" % (attr.split(".")[0], extra))
        for fixed in mapping.get("fixed_blends", FIXED_BLENDS):
            plug = _ctrl_name(ctrl_ns, fixed["attr"])
            if cmds.objExists(plug):
                _set_and_key(plug, fixed["value"], start, report["rig_state"], fixed["attr"])
        both = bool(opts.get("bake_other_mode"))
        # IK controls: foot roll and swivel at zero, follow attributes at their defaults, keyed.
        for e in mapping.get("controls", []):
            if e.get("group") != "ik" or not e.get("limb"):
                continue
            if not both and report["limb_modes"].get(e["limb"]) != "ik":
                continue
            ctrl = _find_control(ctrl_ns, e["control"])
            if ctrl is None:
                continue
            for attr in cmds.listAttr(ctrl, userDefined=True) or []:
                plug = "%s.%s" % (ctrl, attr)
                if attr in mapping.get("ik_zero_attrs", IK_ZERO_ATTRS):
                    _set_and_key(plug, 0.0, start, report["rig_state"], "%s.%s" % (e["control"], attr))
                elif attr.startswith(tuple(mapping.get("ik_space_prefixes", IK_SPACE_PREFIXES))):
                    default = _default_value(plug)
                    if default is not None:
                        _set_and_key(plug, default, start, report["rig_state"], "%s.%s" % (e["control"], attr))
        for limb, names in mapping.get("ik_zero_controls", IK_ZERO_CONTROLS).items():
            if not both and report["limb_modes"].get(limb) != "ik":
                continue
            for name in names:
                ctrl = _find_control(ctrl_ns, name)
                if ctrl is None:
                    continue
                for a in _settable(ctrl, ("tx", "ty", "tz", "rx", "ry", "rz")):
                    _cut("%s.%s" % (ctrl, a))
                    cmds.setAttr("%s.%s" % (ctrl, a), 0.0)
        if opts.get("reset_rig_state", True):
            _reset_rig_state(mapping, ctrl_ns, report, start, both)
            for line in report.get("reset_failures") or []:
                log("NOTE: " + line)

        # What zero means on the weapon part controls follows the clip's skeleton.
        if opts.get("weapon_rest", "auto") != "keep":
            rest_plug = weapon_rest_plug(ctrl_ns)
            if rest_plug:
                names = (cmds.attributeQuery(rest_plug.rsplit(".", 1)[1], node=rest_plug.rsplit(".", 1)[0], listEnum=True) or [""])[0].split(":")
                want = opts.get("weapon_rest", "auto")
                if want == "auto":
                    want = "FirstPerson" if skeleton_data.is_first(kind) else "ThirdPerson"
                if want in names and _set_and_key(rest_plug, names.index(want), start):
                    keyable = cmds.getAttr(rest_plug, keyable=True)
                    report["rig_state"].append("%s = %s%s" % (rest_plug.split("|")[-1], want,
                                                              "" if keyable else " (a setting for the whole scene, not keyed)"))

        # Spaces. In its default space a weapon control's channels are the clip's own local
        # track, because the game bone is a child of the hand or of the weapon. The space is
        # set here, before the offsets are measured, and keyed on the first frame.
        space_before = []
        # Rig 2.2.0 adds a space enum to the IK hand and foot controls (fo4RigInfo.spaceSwitch): those are always set to
        # the rig's default for the bake, also with "Keep the scene's spaces", which keeps the weapon controls' spaces.
        ik_prefixes = ("IKArm_", "IKLeg_", "IKHand_", "IKFoot_")
        ik_set = []
        for entry in space_switch.list_space_controls(namespace=ctrl_ns):
            if entry.get("default") in (entry.get("spaces") or []):      # a usable default (every rig table has one)
                is_ik = str(entry.get("name") or entry.get("control") or "").split("|")[-1].rsplit(":", 1)[-1].startswith(ik_prefixes)
                if opts["weapon_space"] == "keep" and not is_ik:
                    continue
                want = entry["default"]
                if opts["weapon_space"] != "default" and entry["group"] == "weapon" and opts["weapon_space"] in entry["spaces"]:
                    want = opts["weapon_space"]
                try:
                    had = space_switch.current_space(entry, start)
                    if _APPEND["range"] is None:
                        space_switch.set_space_static(entry, want, key_time=start)
                    else:
                        _cut(entry["key_plug"])
                        cmds.setAttr(entry["key_plug"], entry["values"][want])
                        space_switch._key_space(entry, start, want)
                except Exception as exc:
                    report["spaces"].append("%s: space not set (%s)" % (entry["name"], exc))
                    continue
                report["spaces"].append("%s: %s" % (entry["name"], want))
                if is_ik:
                    ik_set.append("%s %s" % (entry.get("label") or entry["name"], want))
                if had != want and not is_ik:
                    # "Return the weapon controls to their old spaces" is about the weapon controls: the IK hands and
                    # feet keep the space the import gives them (a hand put back in Weapon space while the weapon
                    # follows that hand again would be refused as a loop).
                    space_before.append((entry, had))
        if ik_set:
            report["notes"].append("IK hands and feet baked in the rig's default spaces, keyed on the start frame: %s. COG suits "
                                   "most clips (the hands move with the body); for a hand that holds still in the world, switch "
                                   "it afterwards with the Space switcher, which keeps the pose." % ", ".join(ik_set))
        _tick(opts, 0.05, "Preparing the controls")

        # which entries apply
        entries = []
        for e in mapping.get("controls", []):
            limb = e.get("limb")
            group = e.get("group", "body")
            if limb and group in ("fk", "ik") and report["limb_modes"].get(limb, "fk") != group and not both:
                continue
            if e.get("root_motion_only") and not (opts["root_motion"] == "bake"):
                continue
            ctrl = _find_control(ctrl_ns, e["control"])
            if ctrl is None:
                report["missing_controls"].append(e["control"])
                continue
            bones = e.get("bones") or [e.get("bone")]
            idx = [_bone_index(skel, b, ns) for b in bones]
            if min(idx) < 0:
                report["missing_bones"].append("%s -> %s" % (e["control"], ", ".join(bones)))
                continue
            entries.append((e, ctrl, idx))
        twist_entries = []
        for e in mapping.get("twist", []):
            ctrl = _find_control(ctrl_ns, e["control"])
            if ctrl is None:
                report["missing_controls"].append(e["control"])
                continue
            twist_entries.append((e, ctrl))

        # Every bone the clip animates either has a path through a control or is listed with the reason.
        from . import import_fidelity as fidmod
        coverage = fidmod.bone_coverage(mapping, real_joints, kind, report["limb_modes"], opts["twist"], ctrl_ns,
                                        find_control=lambda name: _find_control(ctrl_ns, name),
                                        bone_index=lambda name: _bone_index(skel, name, ns))
        report["coverage_gaps"], report["ignored_channels"] = fidmod.coverage_gaps(coverage, clip, kind)
        report["_coverage"] = coverage
        # Bones the rig cannot translate from a clip: rotation only joints, and a free joint no control translates
        # (the power armor's Pelvis). What the clip holds there off the rest pose becomes an offset on the game joint
        # (bone_offsets), so those bones leave the lists of what the rig ignores or cannot reproduce.
        carried = set(b for b in real_joints if b in coverage and coverage[b]["translation"] is None)
        decisions = bone_offsets.analyse(clip, skel, carried) if opts.get("bone_offsets", True) else {}
        if decisions:
            names = set(d["bone"] for d in decisions.values())
            report["ignored_channels"] = [x for x in report["ignored_channels"] if not (x[0] in names and x[1] == "translation")]
            report["coverage_gaps"] = [g for g in report["coverage_gaps"] if not (g.split(":")[0] in names and "the clip moves it" in g)]
        for gap in report["coverage_gaps"]:
            log("NOT REPRODUCED: " + gap)

        # Zero pose groups (zero_pose): at zero over the clip's range while the constraint offsets are measured and the
        # controls are baked, so the rig is at rest; after the bake each takes its control's pose on the first frame.
        # Before the controls are rested: this dirties the controls (their parent matrix changes), and a control that
        # keeps keys of an earlier clip would read those again; the block below puts it at zero for the measuring.
        zp_handled = {}
        try:
            offset_state["zero_pose"] = zero_pose.snapshot(zero_pose.holders(ctrl_ns))
        except Exception:
            pass
        if opts["zero_controls_first"]:
            try:
                if zero_pose.supported(ctrl_ns):
                    zp_handled = zero_pose.import_begin(
                        [ctrl for e, ctrl, _i in entries if e.get("constraint", "orient") in ("orient", "parent")], start, end,
                        _APPEND["range"] is not None)
                elif opts.get("zero_pose", True) and any(str(e.get("bone") or "").lower().startswith("weapon") for e, _c, _i in entries):
                    report["notes"].append(zero_pose.unsupported_message(ctrl_ns))
                    log("ZERO POSE: " + zero_pose.unsupported_message(ctrl_ns))
            except Exception as ex:
                zp_handled = {}
                log("ZERO POSE: not used for this import (%s)." % ex)
        # rest the controls, then measure offsets against a temp skeleton in the same pose
        if opts["zero_controls_first"]:
            for _e, ctrl, _i in entries:
                for a in _settable(ctrl, ("tx", "ty", "tz", "rx", "ry", "rz")):
                    _cut("%s.%s" % (ctrl, a))
                    cmds.setAttr("%s.%s" % (ctrl, a), 0.0)
        for e, ctrl in twist_entries:
            for a in _settable(ctrl, ("rx", "ry", "rz") + ((e["offset_attr"],) if e.get("offset_attr") else ())):
                _cut("%s.%s" % (ctrl, a))
                cmds.setAttr("%s.%s" % (ctrl, a), 0.0)
            attr = e.get("autotwist_attr")
            if attr and cmds.objExists(_ctrl_name(ctrl_ns, attr)):
                # Keyed on the start frame, so the twist mode belongs to this clip.
                _set_and_key(_ctrl_name(ctrl_ns, attr), e.get("on_value", 1) if opts["twist"] == "zero_autotwist" else e.get("off_value", 0), start)
            report["twist"].append("%s: %s" % (e["control"], opts["twist"]))
        placement = None
        from . import rig_utils
        try:
            p = rig_utils.master_placement(ctrl_ns, start)
            if not rig_utils.is_identity(p):
                placement = p
                report["master_placement"] = list(p)
                report["notes"].append("The rig's master control (%s) is away from the origin: the clip plays where it puts "
                                       "the character." % rig_utils.master_control(ctrl_ns).split("|")[-1])
            animated = rig_utils.master_animated(ctrl_ns)
            if animated:
                report["notes"].append("The rig's master control is animated (%s): the import used its placement on frame %g, the "
                                       "clip's first frame, for the whole clip." % (", ".join(animated), start))
        except Exception:
            placement = None
        # Bone length offsets (bone_offsets): every one the rig has goes to zero first, so the rig is measured at its
        # own lengths; the clip's own are written further down, just before the bake.
        # Every joint of the rig's namespace that has one, not only this clip's joint set: a first person clip has no
        # armor bones, and an offset a third person clip left on one must not stay behind. What was there is kept
        # (offset_state) and put back if the import fails or is cancelled.
        appending = _APPEND["range"] is not None
        # A scene whose offsets were made at import time on an older rig, opened against a rig that has them built in:
        # hand the joints back to the rig's own nodes and drop the scene's failed addAttr edits (bone_offsets.adopt).
        try:
            bone_offsets.adopt(ns, log)          # it logs what it did, with its counts
        except Exception:
            pass
        # Rigs from human 2.2.7 and power armor 2.2.5-pa on: the controls follow the offsets (FK groups, IK chains, leg
        # solve), so IK controls are matched to the clip's own hands and feet.
        controls_follow = bone_offsets.rig_follows(ns)
        in_set = set(cmds.ls(list(real_joints.values()), long=True) or [])
        offset_others = [j for j in bone_offsets.offset_joints(ns) if j not in in_set]
        offset_state["snapshot"] = bone_offsets.snapshot(bone_offsets.offset_joints(ns))
        offset_state["namespace"] = ns
        had_offsets, offsets_locked = bone_offsets.clear_for_import(list(real_joints.values()) + offset_others, start, appending)
        temp_group, tmp = _build_temp_skeleton(skel, game_space, real_joints, placement)
        # What the controls are baked from. A clip of a skeleton with other bone lengths than the rig (power armor first
        # person) is played with the rig's lengths on the bones the rig drives in rotation only, so a free bone below one
        # (the weapon in the hand) keeps the clip's own local values. The record and the fidelity check keep the clip.
        bake_clip = clip
        if kind in skeleton_data.RIG_PROPORTIONS_DIFFER:
            bake_clip, fitted = _fit_locked_translations(clip, tmp, real_joints, decisions)
            if fitted:
                log("%d rotation only bones keep the rig's own lengths for the bake (%s ...): the %s skeleton has other "
                    "proportions than this rig." % (len(fitted), ", ".join(fitted[:4]), skeleton_data.label(kind)))

        # With offsets on the game joints of a rig whose controls do not follow them (before 2.2.7 and 2.2.5-pa), the
        # rig's own joints stand elsewhere than the bones: IK controls and poles are matched to the rig's chain (same
        # rotations, the rig's lengths), so the IK solve gives the clip's rotations and the offsets then put the bones
        # where the clip has them. A rig that follows solves at the clip's lengths: its IK controls go on the clip's
        # own hands and feet, like every other clip.
        ik_tmp, ik_rows = tmp, None
        if decisions and not controls_follow and any(e.get("group") == "ik" for e, _c, _i in entries):
            rig_t = {b: tuple(cmds.getAttr(tmp[b] + ".translate")[0]) for b in carried if b < len(tmp)}
            ik_rows = bone_offsets.rig_model_rows(_full_rows(bake_clip, skel), skel.parents, carried, rig_t)
            ik_tmp = _add_ik_chain(temp_group, skel, tmp)

        bake = {}   # control -> list of attributes
        rows = None
        pole_jobs = []   # (control name, control, bone indices, pole positions, translate attributes) for the straight-frame pass
        for e, ctrl, idx in entries:
            kind_c = e.get("constraint", "orient")
            if kind_c == "parent" and e.get("group", "body") != "ik":
                # A bone the rig drives in rotation only cannot take translation from the clip.
                real = real_joints.get(idx[0])
                if real and scenemod.locked_translation(real) is not None:
                    kind_c = "orient"
                    report["rotation_only"].append(e["control"])
            free_t = _keyable(ctrl, ("tx", "ty", "tz"))
            free_r = _keyable(ctrl, ("rx", "ry", "rz"))
            skip_t = [a[1] for a in ("tx", "ty", "tz") if a not in free_t]
            skip_r = [a[1] for a in ("rx", "ry", "rz") if a not in free_r]
            attrs = []
            src = ik_tmp if e.get("group") == "ik" else tmp
            if kind_c == "pole":
                if rows is None:
                    rows = _full_rows(bake_clip, skel)
                pts = pole_positions(ik_rows or rows, skel.parents, idx[0], idx[1], idx[2], e.get("distance_scale", 1.0),
                                     rest_row=skel.reference_pose)
                loc = cmds.createNode("transform", name="fo4tmp_pole_" + e["control"], parent=temp_group, skipSelect=True)
                loc = cmds.ls(loc, long=True)[0]
                pole_times = _time_array(len(pts), start, step)
                for ax, attr in enumerate(("translateX", "translateY", "translateZ")):
                    _write_channel(loc, attr, pole_times, [p[ax] for p in pts], "animCurveTL", report)
                if len(skip_t) < 3:
                    made += cmds.pointConstraint(loc, ctrl, maintainOffset=False, skip=skip_t or "none")
                    attrs = free_t
                    pole_jobs.append((e["control"], ctrl, idx, pts, free_t))
            elif kind_c == "parent":
                if len(skip_t) < 3 or len(skip_r) < 3:
                    made += cmds.parentConstraint(src[idx[0]], ctrl, maintainOffset=True,
                                                  skipTranslate=skip_t or "none", skipRotate=skip_r or "none")
                    attrs = free_t + free_r
            elif kind_c == "point":
                if len(skip_t) < 3:
                    made += cmds.pointConstraint(src[idx[0]], ctrl, maintainOffset=True, skip=skip_t or "none")
                    attrs = free_t
            else:
                if len(skip_r) < 3:
                    made += cmds.orientConstraint(src[idx[0]], ctrl, maintainOffset=True, skip=skip_r or "none")
                    attrs = free_r
            if attrs:
                bake[ctrl] = attrs
                report["constrained"].append("%s <- %s (%s)" % (e["control"], ", ".join(e.get("bones") or [e["bone"]]), kind_c))
            else:
                report["skipped_channels"].append("%s (all channels locked)" % e["control"])
        if opts["twist"] == "bake":
            # A ring turns about one axis, so it is not constrained. Its twistOffset gets the
            # twist of the clip's twist bone against its base bone, measured from rest, with
            # the ring's own rotation left at 0 and the automatic twist off.
            if rows is None:
                rows = _full_rows(bake_clip, skel)
            twist_times = _time_array(len(rows), start, step)
            for e, ctrl in twist_entries:
                attr = e.get("offset_attr") or "twistOffset"
                info = rig_twist.ring_info(ctrl, ns)
                chain = [_bone_index(skel, b, ns) for b in info["chain"]] if info else []
                if info is None or not chain or min(chain) < 0 or not cmds.attributeQuery(attr, node=ctrl, exists=True):
                    report["twist_notes"].append("%s: not a twist ring this rig describes, left at zero" % e["control"])
                    continue
                values = []
                swing = 0.0
                for row in rows:
                    rel = om.MMatrix()
                    for bi in chain:
                        q = row[bi][1]
                        rel = rel * om.MQuaternion(q[0], q[1], q[2], q[3]).asMatrix()
                    tw, sw = rig_twist.twist_from_relative(info, rel)
                    values.append(tw)
                    swing = max(swing, sw)
                if _write_channel(ctrl, attr, twist_times, rig_twist.unwrap(values), "animCurveTU", report):
                    report["twist_swing"][e["control"]] = swing
            if report["twist_swing"]:
                worst = max(report["twist_swing"].items(), key=lambda kv: kv[1])
                log("Twist rings keyed from the clip. Largest swing a ring cannot reproduce: %.2f degrees (%s)" % (worst[1], worst[0]))
        _tick(opts, 0.15, "Keying the source skeleton")

        # key the temp skeleton, then bake the controls
        key_joints(bake_clip, {t: tmp[b] for t, b in enumerate(clip["bone_indices"]) if b < len(tmp)}, start, "always", "never", report,
                   tick=lambda done, total: _tick(opts, 0.15 + 0.25 * done / max(total, 1), "Keying the source skeleton"))
        if ik_rows is not None:
            model = clipmod.new_clip(clip["fps"], skel.bones, list(range(len(skel))), ik_rows, kind)
            key_joints(model, {b: ik_tmp[b] for b in range(len(skel))}, start, "always", "never", {})
        if not bake:
            raise RuntimeError("No control of the mapping exists in this scene (namespace %r). Nothing to bake." % ctrl_ns)
        # The clip's bone lengths onto the game joints, before the bake: the constraints above were measured with the rig
        # at its own lengths, and a control whose space hangs below a game joint (the weapon in the hand) has to be baked
        # with that joint where the clip puts it, or the weapon would trail the hand by the offset.
        written, not_shown = bone_offsets.apply(decisions, real_joints, {b: real_joints.get(skel.parents[b]) for b in decisions},
                                                start, step, len(clip["frames"]), appending, others=offset_others)
        # A channel the import could not write (locked, or driven by a layer or a driver) is named, never an error.
        not_shown = not_shown + [x for x in offsets_locked if x[0] not in [n for n, _w in not_shown]]
        # An offset that stays in use on a joint of this clip is wired in the frame of this clip's skeleton (the armor's
        # hand: ForeArm3 for a first person clip, its scene parent for a third person one).
        rewired = []
        for b, joint in sorted(real_joints.items()):
            if bone_offsets.has(joint) and skel.parents[b] >= 0:
                state = bone_offsets.check_wiring(joint, real_joints.get(skel.parents[b]), always=True)
                if state == "repaired":
                    rewired.append(skel.bones[b])
                elif state != "ok" and skel.bones[b] not in [n for n, _w in not_shown]:
                    not_shown.append((skel.bones[b], state[1]))
        line, per_bone = bone_offsets.warning_lines({b: d for b, d in decisions.items() if d["bone"] in written}, not_shown,
                                                    kind in skeleton_data.RIG_PROPORTIONS_DIFFER, follows=controls_follow)
        cleared = [n for n in had_offsets if n not in written]
        report["bone_offsets"] = {"line": line, "bones": per_bone, "written": written, "not_shown": not_shown,
                                  "cleared": cleared, "rewired": rewired, "controls_follow": controls_follow,
                                  "largest": max([d["largest"] for d in decisions.values()] or [0.0])}
        if line:
            report["notes"].append(line)
            log("BONE LENGTHS: " + line)
        if cleared:
            report["notes"].append(bone_offsets.cleared_line(cleared))
            log(bone_offsets.cleared_line(cleared))
        groups = {}
        for ctrl, attrs in bake.items():
            groups.setdefault(tuple(attrs), []).append(ctrl)
        # The bake is one Maya command. Baking in steps was tried and gives wrong keys, because
        # the first step already rewires the constrained channels.
        _tick(opts, 0.4, "Baking the controls")
        if not (opts.get("_fast_bake", True) and _bake_by_reading(bake, start, end, step)):
            for attrs, ctrls in groups.items():
                cmds.bakeResults(ctrls, time=(start, end), sampleBy=step, simulation=True, attribute=list(attrs),
                                 disableImplicitControl=True, preserveOutsideKeys=True, sparseAnimCurveBake=False,
                                 minimizeRotation=True)
        _tick(opts, 0.9, "Cleaning up")
        live = [c for c in made if cmds.objExists(c)]
        if live:
            cmds.delete(live)
        rot_curves = []
        for ctrl, attrs in bake.items():
            for a in attrs:
                if a.startswith("r"):
                    rot_curves += cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="animCurve") or []
        if rot_curves:
            cmds.filterCurve(rot_curves, startTime=start, endTime=end)
        # Straight limbs: the pole is turned about the limb on every straight frame until the upper bone's roll matches the
        # clip (audit A13 item 2). Before the wrap decision, which reads the automatic twist that follows that roll.
        if pole_jobs:
            if rows is None:
                rows = _full_rows(bake_clip, skel)
            report["straight_poles"] = _correct_straight_poles(pole_jobs, ik_rows or rows, skel, tmp, real_joints, start, step, log,
                                                               game_group=temp_group)
        # The wrap fix edits the twist rings, which move the forearm twist bones; it runs before
        # the fixup pass so the controls that hang below those bones are matched afterwards.
        if opts.get("fix_twist_wrap", True):
            report["twist_wrap"] = _twist_wrap_against_source(ctrl_ns, start, end, step, tmp, real_joints, log,
                                                              batch=opts.get("_twist_wrap_batch"))
        if opts.get("fixup_pass", True):
            _tick(opts, 0.92, "Checking the baked controls")
            report["fixup"] = _fixup_pass(entries, bake, tmp, real_joints, skel, clip, start, step, report["limb_modes"], mapping)
            if report["fixup"].get("controls"):
                log("Re-matched %d control(s) on %d frame(s) where the game bone was still off after the bake: %s"
                    % (len(report["fixup"]["controls"]), report["fixup"]["frames"], ", ".join(sorted(report["fixup"]["controls"])[:6])))
        if not opts["keep_temp"]:
            cmds.delete(temp_group)
            temp_group = None
        zp_done = []
        if zp_handled and opts.get("zero_pose", True):
            # Here every baked control has a key on every frame, so moving the first frame's pose into the group and
            # rewriting the keys on top of it is exact; the key reduction below then works on the zeroed curves.
            zp_done = zero_pose.import_finish({c: h for c, h in zp_handled.items() if c in bake}, start, end, appending, log)
        if hands_plan:
            # The weapon and the planned hands get their spaces from the plan below, never back to the old ones (a hand
            # back in Weapon space while the weapon still follows the hand would be the loop the plan avoids).
            planned = set([hands_plan["weapon"]["control"]] + [e["control"] for e in hands_plan["hand_entries"].values()])
            space_before = [(e, had) for e, had in space_before if e["control"] not in planned]
        if opts["restore_weapon_space"]:
            # Said in the summary, not done silently: the IK hands and feet keep the spaces this import gave them, and with
            # Hands in IK follow the weapon the weapon control keeps COG or World.
            line = ("Return the weapon controls to their old spaces: the IK hands and feet keep the spaces this import gave them%s; "
                    "the other weapon controls went back." % (
                        (", and the weapon control (%s) stays in %s because the hands follow it"
                         % (hands_plan["weapon"]["name"], hands_plan["weapon_space"])) if hands_plan else ""))
            report["notes"].append(line)
            log(line)
        if opts["restore_weapon_space"] and space_before:
            by_space = {}
            for entry, had in space_before:
                by_space.setdefault(had, []).append(entry)
            for had, group_entries in by_space.items():
                space_switch.switch_space(group_entries, had, mode="all", every_frame=True)
                for entry in group_entries:
                    space_switch._key_space(entry, start, had)
                    report["spaces"].append("%s: back to %s" % (entry["name"], had))
        reduction = opts.get("key_reduction", "static")
        if reduction and reduction != "off":
            report["key_reduction"] = reduce_keys(entries, bake, start, end, extras=(reduction == "extras"))
            if report["key_reduction"].get("removed"):
                log(report["key_reduction"]["line"])
        if hands_plan:
            # Last of the key edits: after the key reduction, so the curves are thinned exactly as without the option and
            # the switch then keeps their world motion on every frame (the game joints, and an export, come out the same).
            _tick(opts, 0.94, "Putting the hands in Weapon space")
            report["hands_follow_weapon"] = apply_hands_follow_weapon(hands_plan, ctrl_ns, start, end, log)
            report["notes"].append(report["hands_follow_weapon"]["line"])
            log(report["hands_follow_weapon"]["line"])
        if zp_handled and opts.get("zero_pose", True):
            # A space switch after the bake (the two blocks above) changes what a control reads: zero those again.
            kept_again, moved_again = [], []
            again = zero_pose.import_finish({c: h for c, h in zp_handled.items() if c in bake}, start, end, appending, log,
                                            kept=kept_again, moved=moved_again)
            kept = {k[0]: k for k in kept_again}            # the second pass decides: it sees the final spaces
            moved = {m[0]: m for m in moved_again}
            names = sorted((set(zp_done) | set(again)) - set(kept))
            first = [n for n in names if n not in moved]
            line = ("Zero pose: %d control(s) read zero on the clip's first frame; their groups (Zero<Control>) hold the pose "
                    "they have there, so their rotate channels are the object's own axes: %s."
                    % (len(first), ", ".join(first[:8]) + (" and %d more" % (len(first) - 8) if len(first) > 8 else ""))) if first else ""
            if moved:
                line += ((" " if line else "Zero pose: ") + "Zeroed on another frame of the clip, where clearly fewer frames sit "
                         "near gimbal lock (the frame is recorded on the group, fo4ZeroReference): %s."
                         % ", ".join("%s frame %g (%d frames near lock against %d from the first frame)" % m for m in sorted(moved.values())))
            if kept:
                line += ((" " if line else "Zero pose: ") + "Kept in their rest frame, where clearly fewer frames sit near gimbal "
                         "lock: %s." % ", ".join("%s (%d frames from the first frame against %d)" % (k[0], k[1], k[2]) for k in sorted(kept.values())))
            report["zero_pose"] = {"controls": names, "rezeroed": again, "kept": sorted(kept.values()),
                                   "moved": sorted(moved.values()), "line": line}
            if line:
                log(line)
        elif zp_handled:
            report["zero_pose"] = {"controls": [], "rezeroed": [], "line": "", "off": True}
        # Rig 1.4.0 hides the AnimObject control curves by default; a clip that moves those bones keyed them,
        # so they are shown (only Hidden -> Shown; nothing else changes the switch).
        moved = animated_anim_objects(clip, skel)
        if moved:
            try:
                from . import rig_utils
                shown = rig_utils.show_anim_object_controls(ctrl_ns)
            except Exception:
                shown = None
            if shown:
                report["anim_object_controls"] = {"plug": shown, "bones": moved}
                log("AnimObject controls shown (%s = Shown): the clip moves %s." % (shown.split("|")[-1], ", ".join(moved)))
        # Rig 2.2.0 hides the Cam Target control by default (View_M.camTargetControl); a clip that moves CamTarget keyed it.
        if animates_cam_target(clip, skel):
            try:
                from . import rig_utils
                shown = rig_utils.show_cam_target_control(ctrl_ns)
            except Exception:
                shown = None
            if shown:
                report["cam_target_control"] = {"plug": shown}
                log("Cam Target control shown (%s = Shown): the clip moves CamTarget." % shown.split("|")[-1])
        nodes = list(bake.keys()) + [ctrl for _e, ctrl in twist_entries]
        record_import_on_root(real_joints.get(0), clip, report, start, nodes=nodes)
        _finish_timeline(clip, opts, start, log, report, namespace=ns or "")
        try:
            # Show and hide events of the clip (CullWeapons, CullBone, AnimObj...) on a weapon or props already there.
            from . import prop_attach, weapon_assembly
            if weapon_assembly.find_group(ns or "") or prop_attach.find_props(ns or ""):
                prop_attach.refresh_visibility(ns or "", log=log)
        except Exception as e:
            log("NOTE: the clip's show and hide events were not keyed on the weapon and props: %s" % e)
        if opts.get("paired_placement", True) and clip.get("sync_offset") and real_joints.get(0):
            place_paired(ns or "", clip["sync_offset"], real_joints.get(0), start, log, report)
        report["skeleton"] = kind
        report["blend_hint"] = (clip.get("_import_info") or {}).get("blendHint", 0)
        report["additive"] = (clip.get("_import_info") or {}).get("additive")
        report["namespace"] = ns
        report["_clip"] = clip
        report["controls_baked"] = len(bake)
        log("Baked %d controls over frames %g..%g. %d mapped controls are not in the scene, %d entries name unknown bones."
            % (len(bake), start, end, len(report["missing_controls"]), len(report["missing_bones"])))
        _tick(opts, 1.0, "Done")
        return report
    except Exception as exc:
        cancelled = isinstance(exc, ImportCancelled)
        for c in made:
            if cmds.objExists(c):
                cmds.delete(c)
        # The offsets are written before the bake: a failure after that must not leave the bones moved with no animation.
        try:
            zero_pose.restore(offset_state.get("zero_pose"))
        except Exception:
            pass
        if "snapshot" in offset_state:
            try:
                bone_offsets.restore(offset_state["snapshot"], offset_state.get("namespace"))
            except Exception as e:
                log("WARNING: could not put the bone length offsets back after the failed import (%s). Check HKX importer, "
                    "Bone lengths." % e)
        raise
    finally:
        # Each clean-up step is guarded and the chunk closes in an inner finally: an error in a clean-up step must
        # never leave the undo chunk open (every later command would join it) or the viewport suspended.
        try:
            for step, call in (("delete the temporary group", lambda: temp_group and not opts["keep_temp"] and cmds.objExists(temp_group)
                                and cmds.delete(temp_group)),
                               ("resume the viewport", lambda: gui and cmds.refresh(suspend=False))):
                try:
                    call()
                except Exception as exc:
                    log("WARNING: could not %s after the import (%s: %s)" % (step, type(exc).__name__, exc))
        finally:
            cmds.undoInfo(closeChunk=True)
            if cancelled:
                _roll_back(log)


def verify_rig_import(clip_or_path, mapping=None, options=None, bones=None, log=None):
    """Self test for the rig import: import onto controls, sample the game joints, compare.

    Returns {"report": import report, "compare": clip.compare(...) result, "bones": compared bones}.
    bones limits the comparison to bones the rig is expected to reproduce (default: every bone
    a mapped, existing control drives).
    """
    from . import sampling
    log = log or (lambda m: None)
    opts = merged_options(options)
    if mapping is None or isinstance(mapping, str):
        mapping = load_mapping(mapping)
    report = import_to_rig(clip_or_path, mapping, opts, log)
    clip, kind = prepare_clip(clip_or_path, dict(opts, fps_mode="resample"), lambda m: None, target="rig")
    sampled = sampling.sample_clip(report["start_frame"], report["end_frame"], namespace=opts["namespace"], skeleton=report["skeleton"])
    if bones is None:
        bones = []
        for line in report["constrained"]:
            if "(pole)" in line:
                continue
            bones.append(line.split("<- ")[1].split(" (")[0])
    skel = skeleton_data.get(report["skeleton"])
    bones = [skel.bones[_bone_index(skel, b, opts["namespace"] or "")] for b in bones if _bone_index(skel, b, opts["namespace"] or "") >= 0]
    want = [b for b in bones if skel.index(b) in clip["bone_indices"]]
    a = motion.select_tracks(clip, want)
    b = motion.select_tracks(sampled, [skel.bones[skel.index(x)] for x in want])
    # Compare in game space, since a control only has to reproduce where a bone ends up.
    result = {"report": report, "bones": want, "local": clipmod.compare(a, b)}
    full_a = _full_rows(clip, skel)
    worst_pos = 0.0
    worst_rot = 0.0
    worst_bone = ""
    for f, row in enumerate(full_a):
        wa = qm.world_transforms(row, skel.parents)
        wb = qm.world_transforms(sampled["frames"][f], skel.parents)
        for name in want:
            i = skel.index(name)
            dp = qm.v_len(qm.v_sub(wa[i][0], wb[i][0]))
            dr = qm.q_angle_deg(wa[i][1], wb[i][1])
            if dp > worst_pos:
                worst_pos, worst_bone = dp, name
            worst_rot = max(worst_rot, dr)
    result["world"] = {"position": worst_pos, "rotation_deg": worst_rot, "worst_bone": worst_bone}
    # Every bone of the skeleton, driven by a mapped control or not: (local dT, local dR, world dP, world dR)
    table = {}
    track_of = {b: t for t, b in enumerate(clip["bone_indices"])}
    for f, row in enumerate(full_a):
        wa = qm.world_transforms(row, skel.parents)
        srow = sampled["frames"][f]
        wb = qm.world_transforms(srow, skel.parents)
        for i, name in enumerate(skel.bones):
            if i not in track_of:
                continue
            e = table.setdefault(name, [0.0, 0.0, 0.0, 0.0])
            e[0] = max(e[0], max(abs(x - y) for x, y in zip(row[i][0], srow[i][0])))
            e[1] = max(e[1], qm.q_angle_deg(row[i][1], srow[i][1]))
            e[2] = max(e[2], qm.v_len(qm.v_sub(wa[i][0], wb[i][0])))
            e[3] = max(e[3], qm.q_angle_deg(wa[i][1], wb[i][1]))
    result["all_bones"] = {k: tuple(v) for k, v in table.items()}
    result["driven_bones"] = list(want)
    log("Rig import check over %d bones: world position error %.4f units (%s), rotation error %.3f degrees"
        % (len(want), worst_pos, worst_bone, worst_rot))
    return result
