"""Bone tables of the vanilla skeletons: human and power armor, third and first person. Pure Python.

Four kinds:
    "3rd"    human third person, 95 bones (data/skeleton_3rd.json)
    "1st"    human first person, 94 bones (data/skeleton_1st.json)
    "pa3rd"  power armor third person, 110 bones (data/skeleton_pa3rd.json)
    "pa1st"  power armor first person, 94 bones. The game's file equals the human first person
             skeleton (names, parents, reference pose), so it is read from skeleton_1st.json.

The files hold the bone names, the parent indices and the reference pose of the vanilla
characterassets/skeleton.hkx files. The HKX parent table in these files drives every
"local to the HKX parent" computation in the Maya tools.

Bones 0 to 91 have the same names in all four skeletons. From 92 on they differ: the human
skeletons have L_RibHelper and R_RibHelper (and CamTarget at 94 in third person), the power armor
third person skeleton has 17 armor bones and CamTarget at 109.
"""
import json
import os

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
_cache = {}

KINDS = ("3rd", "1st", "pa3rd", "pa1st")
HUMAN_KINDS = ("3rd", "1st")
_FILES = {"3rd": "skeleton_3rd.json", "1st": "skeleton_1st.json", "pa3rd": "skeleton_pa3rd.json", "pa1st": "skeleton_1st.json"}
SHARED_BONES = 92            # bones 0..91 are the same bones in every kind
HUMAN_THIRD_BONES = 95       # a bone index at or past this exists in the power armor third person skeleton only
# Bones of a kind for which the rig of that family has no joint. The power armor rig is built on the third person
# armor skeleton, which has no rib helpers; a first person export from it writes them at their reference pose.
BONES_WITHOUT_JOINT = {"pa1st": ("L_RibHelper", "R_RibHelper")}
# Kinds whose skeleton has other bone lengths than the rig that plays them: the power armor rig has the armor's third
# person lengths, the game's first person armor skeleton the human ones (forearm to hand 18.5 units against 27.0), and
# the hand hangs below ForeArm3 there and below ForeArm1 on the rig. The importer bakes such a clip with the rig's own
# lengths on the bones the rig drives in rotation only (importer._fit_locked_translations).
RIG_PROPORTIONS_DIFFER = ("pa1st",)


def is_first(kind):
    """True for the first person kinds."""
    return kind in ("1st", "pa1st")


def is_pa(kind):
    """True for the power armor kinds."""
    return kind in ("pa3rd", "pa1st")


def view(kind):
    """"1st" or "3rd" for any kind (None stays None)."""
    if kind is None:
        return None
    return "1st" if is_first(kind) else "3rd"


def family(kind):
    """"pa" or "human"."""
    return "pa" if is_pa(kind) else "human"


def kind_for(family_name, view_or_kind):
    """The kind of a family ("human" or "pa") with the view of view_or_kind."""
    first = is_first(view_or_kind)
    if family_name == "pa":
        return "pa1st" if first else "pa3rd"
    return "1st" if first else "3rd"


def person(kind):
    """"first" or "third", for messages."""
    return "first" if is_first(kind) else "third"


def label(kind):
    """A short name for messages: "3rd person (95 bones)", "power armor 1st person (94 bones)"."""
    return "%s%s person (%d bones)" % ("power armor " if is_pa(kind) else "", view(kind), len(get(kind)))


class Skeleton(object):
    def __init__(self, kind, data):
        self.kind = kind
        self.name = data["name"]
        self.bones = list(data["bones"])
        self.parents = list(data["parents"])
        self.reference_pose = [(tuple(t), tuple(r), tuple(s)) for t, r, s in data["reference_pose"]]
        self._lower = {b.lower(): i for i, b in enumerate(self.bones)}

    def index(self, bone_name):
        """Bone index by name. The game matches bone names without case, so this does too."""
        return self._lower.get(bone_name.lower(), -1)

    def __len__(self):
        return len(self.bones)


def get(kind):
    """kind is "3rd", "1st", "pa3rd" or "pa1st"."""
    if kind not in KINDS:
        raise ValueError("skeleton kind must be one of %s, got %r" % (", ".join(repr(k) for k in KINDS), kind))
    if kind not in _cache:
        with open(os.path.join(DATA_DIR, _FILES[kind]), "r") as fh:
            _cache[kind] = Skeleton(kind, json.load(fh))
    return _cache[kind]


def _is_pa_path(path):
    """True for a path under the power armor actor's folder (actors\\powerarmor). A folder that is only named
    powerarmor does not count: the human actor has one (character\\animations\\furniture\\powerarmor, the clips of
    getting into the armor), and those clips are on the human skeleton (audit of 2026-11-19)."""
    return "\\actors\\powerarmor\\" in (path or "").replace("/", "\\").lower()


def guess_kind(path=None, bone_indices=None):
    """Which skeleton a clip addresses. The file itself does not say, so use the binding, then the path.

    A bone index past the human third person skeleton means power armor third person, whatever the
    path says (the vanilla human _1stperson submachinegun reload is such a file). A path under
    powerarmor gives the power armor kinds."""
    if bone_indices and max(bone_indices) >= HUMAN_THIRD_BONES:
        return "pa3rd"
    pa = _is_pa_path(path)
    if path and "_1stperson" in path.replace("/", "\\").lower():
        return "pa1st" if pa else "1st"
    if bone_indices and max(bone_indices) >= 94:
        return "pa3rd" if pa else "3rd"
    if path and "\\animations\\" in path.replace("/", "\\").lower():
        return "pa3rd" if pa else "3rd"
    return None


# Content evidence for first or third person (integration pass). Measured on vanilla clips: the
# mean rotation of Neck away from the reference pose is 80 to 179 degrees in 43 of 43 first
# person clips (the first person body bends the neck out of view) and 0 to 32 degrees in 95
# percent of 122 third person clips. The user's own first person consumable clips, which sit
# outside _1stperson, have 114 degrees.
NECK_FIRST_PERSON_DEG = 60.0
NECK_THIRD_PERSON_DEG = 40.0


def _neck_mean_deg(clip, reference_kind="3rd"):
    sk = get(reference_kind)
    i = sk.index("Neck")
    if i not in (clip.get("bone_indices") or []):
        return None
    t = clip["bone_indices"].index(i)
    ref = sk.reference_pose[i][1]
    import math
    total = 0.0
    frames = clip.get("frames") or []
    for row in frames:
        q = row[t][1]
        d = abs(sum(a * b for a, b in zip(q, ref)))
        total += math.degrees(2.0 * math.acos(min(1.0, d)))
    return total / len(frames) if frames else None


def guess_kind_detail(path=None, clip=None, reference_kind="3rd"):
    """(view, confidence, reason) for a clip whose skeleton the user left on Auto. view is "1st" or "3rd";
    the family (human or power armor) comes from the rig the clip goes onto (kind_for).
    reference_kind names the skeleton whose Neck reference the content check uses ("pa3rd" on a power armor rig).

    Order: the binding (a CamTarget track means third person, certain), the path (_1stperson),
    then the clip's content (the Neck pose). confidence is "certain", "strong", "weak" or
    "conflict"; with "weak" or "conflict" the caller should ask instead of choosing silently."""
    indices = list((clip or {}).get("bone_indices") or [])
    low = (path or "").replace("/", "\\").lower()
    if indices and max(indices) >= 94:
        return "3rd", "certain", "the clip animates CamTarget, a third person bone"
    # An additive clip stores differences, not a pose, so its Neck says nothing about the view.
    neck = _neck_mean_deg(clip, reference_kind) if clip and not int(clip.get("blend_hint", 0) or 0) else None
    content = None
    if neck is not None:
        if neck >= NECK_FIRST_PERSON_DEG:
            content = ("1st", "the neck is turned %.0f degrees from the reference pose, as in first person clips" % neck)
        elif neck <= NECK_THIRD_PERSON_DEG:
            content = ("3rd", "the neck is within %.0f degrees of the reference pose, as in third person clips" % neck)
    by_path = "1st" if "_1stperson" in low else ("3rd" if "\\animations\\" in low else None)
    if by_path and content and content[0] != by_path:
        return content[0], "conflict", ("the path says %s person but %s" % ("first" if by_path == "1st" else "third", content[1]))
    if by_path == "1st":
        return "1st", "certain" if content else "strong", "the file sits under _1stperson" + (" and " + content[1] if content else "")
    if content:
        return content[0], "strong" if by_path else "weak", content[1] + (" and the path agrees" if by_path else "")
    if by_path:
        return by_path, "weak", "only the path says so (the clip has no Neck track to check)"
    return "3rd", "weak", "nothing in the path or the clip decides it"
