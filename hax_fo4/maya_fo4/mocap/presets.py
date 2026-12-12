"""Mapping presets for the AdvancedSkeleton MoCap Matcher. Pure Python, no Maya.

A preset is a JSON file in data/ (map_<name>.json, shipped) or in the user's own folder
<toolkit data folder>\\mocap_mappings (saved by the animator; outside the installed package, so a
reinstall keeps it; see maya_fo4.user_paths). Presets an older version saved in data/user/ are still
read. It uses the matcher's own terms, so it can be typed into the matcher window as it is:

    side      right, left and middle side tokens, whether the side goes before the name, and
              whether an underscore joins them (the matcher's "Side" section)
    joints    AdvancedSkeleton joint name (without side) -> source joint name (without side)
              (the matcher's "Joints" section)

and adds what the matcher has no field for:

    detect          joint names that identify the skeleton type
    rest            how to find the source's rest pose: "file" (a stored pose in data/), "bind"
                    (the skin cluster bind pose in the FBX), or nothing (the first frame)
    root_bone       the source joint that carries root motion, when it has one
    pole_children   the child the matcher must find first under the elbow and knee joints

The composition of a full source name copies asMappingUIFunction in AdvancedSkeleton.mel.
"""
import json
import os

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
USER = os.path.join(DATA, "user")          # older versions saved here (inside the package); still read
FORMAT = "fo4_mocap_mapping 1"
SIDES = ("_L", "_R", "_M")


def user_folder(create=False):
    """Where the animator's own presets are saved: <toolkit data folder>\\mocap_mappings."""
    from .. import user_paths
    p = os.path.join(user_paths.data_folder(), "mocap_mappings")
    if create:
        os.makedirs(p, exist_ok=True)
    return p


def _files():
    out = {}
    for folder in (DATA, USER, user_folder()):
        if not os.path.isdir(folder):
            continue
        for f in sorted(os.listdir(folder)):
            if f.startswith("map_") and f.endswith(".json"):
                out[f[4:-5]] = os.path.join(folder, f)
    return out


def list_presets():
    """[(name, label, path)] for the shipped presets and the user's saved ones (user wins on a name clash)."""
    out = []
    for name, path in sorted(_files().items()):
        try:
            with open(path) as fh:
                label = json.load(fh).get("label", name)
        except Exception:
            label = name + " (unreadable)"
        out.append((name, label, path))
    return out


def load(name_or_path):
    path = name_or_path if os.path.isfile(str(name_or_path)) else _files().get(name_or_path)
    if not path:
        raise KeyError("no mapping preset %r (have: %s)" % (name_or_path, ", ".join(sorted(_files()))))
    with open(path) as fh:
        p = json.load(fh)
    p.setdefault("name", os.path.basename(path)[4:-5])
    p["_path"] = path
    validate(p)
    return p


def validate(p):
    if not isinstance(p.get("joints"), dict) or not p["joints"]:
        raise ValueError("mapping preset %s has no joints" % p.get("name"))
    s = p.get("side") or {}
    for k in ("right", "left", "middle", "before_name", "underscore"):
        if k not in s:
            raise ValueError("mapping preset %s: side.%s is missing" % (p.get("name"), k))
    return True


def save_user(name, preset):
    """Save a mapping as <toolkit data folder>\\mocap_mappings\\map_<name>.json. Returns the path."""
    safe = "".join(c if c.isalnum() or c in "_-" else "_" for c in name).strip("_") or "mapping"
    p = dict(preset)
    p.pop("_path", None)
    p["name"] = safe
    p["format"] = FORMAT
    validate(p)
    path = os.path.join(user_folder(create=True), "map_%s.json" % safe)
    with open(path, "w") as fh:
        json.dump(p, fh, indent=1)
    return path


def from_matcher_text(text, name="imported"):
    """A preset from an AdvancedSkeleton moCapMatchers .txt file's content (the matcher's own format)."""
    side = {"right": "Right", "left": "Left", "middle": "", "before_name": True, "underscore": False}
    joints = {}
    section = 1
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            section += 1
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k == "sideRight":
            side["right"] = v
        elif k == "sideLeft":
            side["left"] = v
        elif k == "sideMiddle":
            side["middle"] = v
        elif k == "sideBeforeName":
            side["before_name"] = v.strip() == "1"
        elif k == "sideUnderScore":
            side["underscore"] = v.strip() == "1"
        elif section >= 2 and k not in ("tPoseType", "tPoseFile"):
            joints[k] = v
    return {"name": name, "label": name, "format": FORMAT, "side": side, "joints": joints, "detect": {},
            "rest": {}, "root_bone": None, "pole_children": {}}


def to_matcher_text(p):
    """The preset in AdvancedSkeleton's moCapMatchers .txt format."""
    s = p["side"]
    lines = ["sideRight=%s" % s["right"], "sideLeft=%s" % s["left"], "sideMiddle=%s" % s["middle"],
             "sideBeforeName=%d" % int(bool(s["before_name"])), "sideUnderScore=%d" % int(bool(s["underscore"])), ""]
    lines += ["%s=%s" % kv for kv in p["joints"].items()]
    return "\n".join(lines) + "\n"


def source_name(p, as_joint, namespace=""):
    """Full source joint name for an AdvancedSkeleton deform joint such as "Shoulder_R", built the
    way the matcher builds it. None when the preset does not map that joint."""
    base, side = as_joint[:-2], as_joint[-2:]
    if base not in p["joints"] or side not in SIDES:
        return None
    b = p["joints"][base]
    s = p["side"]
    us = "_" if s["underscore"] else ""
    tok = {"_R": s["right"], "_L": s["left"], "_M": s["middle"]}[side]
    if side == "_M" and tok == "":
        us = ""
    name = (tok + us + b) if s["before_name"] else (b + us + tok)
    if namespace:
        name = namespace.rstrip(":") + ":" + name
    return name


def pairs(p, deform_joints, namespace=""):
    """[(AS deform joint, source joint)] for every deform joint the preset maps."""
    out = []
    for j in deform_joints:
        short = j.split(":")[-1]
        s = source_name(p, short, namespace)
        if s:
            out.append((j, s))
    return out


def detect(joint_names):
    """Best preset for a set of joint names (namespace stripped). Returns (name, score, missing) with
    score the share of the preset's mapped joints present, or (None, 0, []) when nothing fits."""
    names = set(n.split(":")[-1] for n in joint_names)
    best = (None, 0.0, [])
    for name, _label, _path in list_presets():
        try:
            p = load(name)
        except Exception:
            continue
        d = p.get("detect") or {}
        if any(n not in names for n in d.get("all", [])):
            continue
        if d.get("any") and not any(n in names for n in d["any"]):
            continue
        if any(n in names for n in d.get("none", [])):
            continue
        wanted = []
        for base in p["joints"]:
            for side in ("_L", "_R") if base not in ("Root", "Spine1", "Spine2", "Spine3", "Chest", "Neck", "Head") else ("_M",):
                wanted.append(source_name(p, base + side))
        have = [w for w in wanted if w in names]
        score = len(have) / float(len(wanted) or 1)
        if score > best[1]:
            best = (name, score, sorted(set(wanted) - set(have)))
    return best
