"""Skeleton data for retargeting human animation onto the power armor skeleton.

Pure Python (no Maya). The four vanilla skeletons (human and power armor, third and first person)
ship with the package as data\\skeleton_<kind>_<view>.json: every field of the fo4hkx Skeleton
(bones, parents, reference pose, locks, float slots, partitions, the stored fourth floats), read
once from the game's skeleton.hkx files with build_data(). An exported clip therefore needs no
game file. load(kind, first_person, path) reads a .hkx instead when `path` is given.

Transforms are hkQsTransform-like tuples (t, q) with t = (x, y, z) and q = (x, y, z, w),
column-vector convention: world(child) = world(parent) * local(child). Game units, Z up,
actor faces +Y.

    python -m maya_fo4_pa.skeletons --build <animation data folder>
        rebuilds data\\*.json from <folder>\\meshes\\actors\\{character,powerarmor}\\...\\skeleton.hkx
        (an extracted copy of the game's Fallout4 - Animations.ba2; default: the user setting
        animation_folder of maya_fo4.user_paths)
"""
import dataclasses
import json
import os

import fo4hkx
from fo4hkx import mathutil as mu
from fo4hkx.model import Skeleton as HkxSkeleton

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DATA_FILES = {
    ("human", False): "skeleton_human_3rd.json",
    ("human", True): "skeleton_human_1st.json",
    ("pa", False): "skeleton_pa_3rd.json",
    ("pa", True): "skeleton_pa_1st.json",
}
GAME_PATHS = {
    ("human", False): r"meshes\actors\character\characterassets\skeleton.hkx",
    ("human", True): r"meshes\actors\character\_1stperson\characterassets\skeleton.hkx",
    ("pa", False): r"meshes\actors\powerarmor\characterassets\skeleton.hkx",
    ("pa", True): r"meshes\actors\powerarmor\_1stperson\characterassets\skeleton.hkx",
}

IDENTITY = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))


class Skel(object):
    """Bone names, parents, rest locals and rest worlds of one skeleton."""

    def __init__(self, kind, first_person, sk):
        self.kind = kind
        self.first_person = first_person
        self.hkx = sk
        self.names = list(sk.bones)
        self.parents = list(sk.parents)
        self.rest_local = [(tuple(r[0]), mu.qnormalize(tuple(r[1]))) for r in sk.reference_pose]
        self.lower = {n.lower(): i for i, n in enumerate(self.names)}
        self.rest_world = fk(self, self.rest_local)

    def index(self, name):
        return self.lower[name.lower()]

    def has(self, name):
        return name.lower() in self.lower

    def __len__(self):
        return len(self.names)


_CACHE = {}


def hkx_skeleton(kind, first_person=False):
    """The fo4hkx Skeleton of a vanilla skeleton, from the package's data file (what export_clip takes)."""
    path = os.path.join(DATA_DIR, DATA_FILES[(kind, first_person)])
    with open(path, "r", encoding="utf-8") as fh:
        d = json.load(fh)
    d["reference_pose"] = [(tuple(t), tuple(r), tuple(s)) for t, r, s in d["reference_pose"]]
    d["partitions"] = [tuple(p) for p in d.get("partitions") or []]
    if d.get("reference_pose_w") is not None:
        d["reference_pose_w"] = [tuple(w) for w in d["reference_pose_w"]]
    fields = {f.name for f in dataclasses.fields(HkxSkeleton)}
    return HkxSkeleton(**{k: v for k, v in d.items() if k in fields})


def load(kind, first_person=False, path=None):
    """A Skel of a vanilla skeleton (the package's data), or of the .hkx at `path`."""
    key = (kind, first_person, path)
    if key not in _CACHE:
        sk = fo4hkx.load_skeleton(path) if path else hkx_skeleton(kind, first_person)
        _CACHE[key] = Skel(kind, first_person, sk)
    return _CACHE[key]


def build_data(animation_folder, out_dir=DATA_DIR):
    """Write data\\skeleton_*.json from the skeleton.hkx files under an extracted animation folder
    (the folder that holds meshes\\actors). Returns {file: bone count}."""
    os.makedirs(out_dir, exist_ok=True)
    out = {}
    for key, name in DATA_FILES.items():
        sk = fo4hkx.load_skeleton(os.path.join(animation_folder, GAME_PATHS[key]))
        d = dataclasses.asdict(sk)
        d["_comment"] = "fo4hkx Skeleton of %s, read with maya_fo4_pa.skeletons.build_data" % GAME_PATHS[key]
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
            json.dump(d, fh, separators=(",", ":"))
        out[name] = len(sk.bones)
    _CACHE.clear()
    return out


def tmul(a, b):
    return (mu.vadd(a[0], mu.qrotate(a[1], b[0])), mu.qnormalize(mu.qmul(a[1], b[1])))


def tinv(a):
    qi = mu.qconj(a[1])
    return (mu.vscale(mu.qrotate(qi, a[0]), -1.0), qi)


def fk(skel, locals_):
    """World transforms (relative to the skeleton's model space) from local transforms."""
    out = [None] * len(locals_)
    for i, loc in enumerate(locals_):
        p = skel.parents[i]
        out[i] = loc if p < 0 else tmul(out[p], loc)
    return out


def maya_safe_name(game_name):
    """Maya node name of a game bone name (the rig build's rule, vendored from tools\\fo4names.py so
    the package needs nothing from the rig's tools folder): letters, digits and underscores stay,
    space -> _s_, [ -> _ob_, ] -> _cb_, any other character -> _xHH_, a leading digit gets _n_."""
    escapes = {" ": "_s_", "[": "_ob_", "]": "_cb_"}
    out = []
    for ch in game_name:
        if ch == "_" or (ch.isascii() and ch.isalnum()):
            out.append(ch)
        elif ch in escapes:
            out.append(escapes[ch])
        else:
            out.append("_x%02X_" % (ord(ch) & 0xFF))
    name = "".join(out)
    return "_n_" + name if name[:1].isdigit() else name


def chain_length(skel, names):
    w = skel.rest_world
    total = 0.0
    for a, b in zip(names[:-1], names[1:]):
        d = mu.vsub(w[skel.index(b)][0], w[skel.index(a)][0])
        total += mu.vdot(d, d) ** 0.5
    return total


def first_person_identical():
    """True when the PA first person skeleton equals the human one (names, parents, rest)."""
    a, b = load("human", True), load("pa", True)
    if [n.lower() for n in a.names] != [n.lower() for n in b.names] or a.parents != b.parents:
        return False
    for (ta, qa), (tb, qb) in zip(a.rest_local, b.rest_local):
        if max(abs(x - y) for x, y in zip(ta, tb)) > 1e-5 or mu.qangle_degrees(qa, qb) > 1e-3:
            return False
    return True


if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 2 and sys.argv[1] == "--build":
        folder = sys.argv[2] if len(sys.argv) > 2 else ""
        if not folder:
            from maya_fo4 import user_paths
            folder = user_paths.location("animation_folder")
        if not folder:
            raise SystemExit("name the extracted animation folder (it holds meshes\\actors) or set animation_folder")
        print(build_data(folder))
    else:
        print(__doc__)
