"""Vanilla weapon meshes in Maya: assemble a receiver NIF and its parts, show it on a rig.

The assembly follows the engine rules recorded in docs\\research\\13 (weapon bone binding,
read from the executable) and docs\\research\\14 (weapon bone study):

  * The receiver root sits on the game WEAPON bone with identity. Its own NIF local is
    ignored (inferred by the study).
  * A part plugs in by its connect points (BSConnectPoint::Children). The plug name without
    its first two characters must equal a socket name (BSConnectPoint::Parents) without its
    first two characters, case-sensitively. Sockets of the most recently placed part are
    searched first, the receiver last. A part with no matching socket is not shown.
  * The part root goes to the socket's transform under the socket's parent node (the
    providing file's root when the parent name is empty). The part root's own local is
    replaced by the socket transform.
  * A socket whose name (without two characters) names an existing node (or that name with
    "C" or "C-" in front, as iron sight parts name their front sight), and that no part plugs
    into, moves that node to the socket position. Rotation stays (remapNode moves position
    only). Later parts win. The C prefix form is inferred from the files, not from the game.
  * Each Havok weapon bone drives the first node of its name in depth-first pre-order of
    the assembled weapon. Its local transform is replaced by the bone's local. Other nodes
    of the same name and the *Trans duplicates stay static.

The display is a top-level group per rig, never part of the rig hierarchy and never in a set
other than its shading group. Removing it removes everything it created.

Pure functions (assemble, static_layout, mesh_data, the mesh library) run in any Python 3.
The Maya functions import maya.cmds when called.

    from maya_fo4 import weapon_assembly as wa
    wa.import_weapon("10mm_pistol", namespace="")          # catalogue id, default parts
    wa.import_weapon("10mm_pistol", parts={"Barrel": "meshes\\\\weapons\\\\10mmpistol\\\\10mmlongbarrel.nif"})
    wa.remove_weapon(namespace="")
"""
import json
import math
import os
import re

from . import nif_reader as nr

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data", "weapons")
CATALOGUE = os.path.join(DATA_DIR, "catalogue.json")
SOURCES_VAR = "fo4WeaponMeshSources"      # optionVar: mesh folders and archives, separated by ";"

# Havok weapon bones that can drive a NIF node. "Weapon" is the receiver root.
DRIVEN_BONES = ("WeaponLeft", "WeaponBolt", "WeaponExtra1", "WeaponExtra2", "WeaponExtra3", "WeaponMagazine",
                "WeaponMagazineChild1", "WeaponMagazineChild2", "WeaponMagazineChild3", "WeaponMagazineChild4",
                "WeaponMagazineChild5", "WeaponOptics1", "WeaponOptics2", "WeaponTrigger", "WeaponIKTargetL",
                "WeaponIKTargetR", "WeaponIKTargetLMirror", "WeaponIKTargetRMirror")
# The 13 part bones whose zero Main.weaponRest changes, and that a seated pose sets.
PART_BONES = ("WeaponBolt", "WeaponExtra1", "WeaponExtra2", "WeaponExtra3", "WeaponMagazine", "WeaponMagazineChild1",
              "WeaponMagazineChild2", "WeaponMagazineChild3", "WeaponMagazineChild4", "WeaponMagazineChild5",
              "WeaponOptics1", "WeaponOptics2", "WeaponTrigger")
GROUP_ATTR = "fo4WeaponDisplay"


class AssemblyError(Exception):
    pass


# --------------------------------------------------------------------------- mesh sources

def _game_data_folders():
    """[the Fallout 4 Data folder] from the user settings (user_paths.location("game_data_folder")),
    or [] when it is unset or does not exist."""
    from . import user_paths
    data = user_paths.location("game_data_folder")
    return [data] if data and os.path.isdir(data) else []


ARCHIVES = ("Fallout4 - Meshes.ba2", "Fallout4 - MeshesExtra.ba2", "DLCRobot - Main.ba2", "DLCCoast - Main.ba2",
            "DLCNukaWorld - Main.ba2", "DLCworkshop01 - Main.ba2", "DLCworkshop02 - Main.ba2", "DLCworkshop03 - Main.ba2")


def default_sources():
    """(folders, archives) searched for meshes, in order. Every entry is a user setting (user_paths):

      mesh_folders      folders of extracted meshes (FO4_MESH_SOURCES overrides it; .ba2 entries
                        there count as archives); also the folders added with the older optionVar
                        fo4WeaponMeshSources
      archives          more .ba2 files
      mod_folders       mod folders (prop meshes, for example Immersive Animation Framework)
      game_data_folder  the game's Data folder, then its mesh archives
    """
    from . import user_paths
    entries = list(user_paths.location("mesh_folders"))
    entries += [e.strip() for e in (_option_var(SOURCES_VAR) or "").split(";") if e.strip()]
    entries += user_paths.location("archives")
    entries += user_paths.location("mod_folders")
    folders, archives = [], []
    for e in entries:
        target = archives if e.lower().endswith(".ba2") else folders
        if os.path.normcase(e) not in [os.path.normcase(x) for x in target]:
            target.append(e)
    for data in _game_data_folders():
        folders.append(data)
        archives += [os.path.join(data, a) for a in ARCHIVES]
    return folders, archives


def add_mesh_folder(folder):
    """Add a folder to the user's mesh_folders setting. Returns the new list."""
    from . import user_paths
    cur = user_paths.location("mesh_folders")
    if os.path.normcase(os.path.normpath(folder)) not in [os.path.normcase(c) for c in cur]:
        cur = cur + [folder]
    return user_paths.set_location("mesh_folders", cur)


def _option_var(name):
    try:
        import maya.cmds as cmds
        return cmds.optionVar(q=name) if cmds.optionVar(exists=name) else ""
    except Exception:
        return ""


_LIBRARY = {}


def library(refresh=False, extra=()):
    """The shared MeshLibrary over default_sources(), with extra folders (a mod folder of a user
    weapon) searched first. Archives directly inside the extra folders are searched before the game's."""
    folders, archives = default_sources()
    extra = [e for e in (extra or ()) if e]
    if extra:
        from . import materials
        folders = extra + folders
        archives = [a for e in extra for a in materials.archives_in(e)] + archives
    key = json.dumps([folders, archives])
    if refresh or key not in _LIBRARY:
        if refresh or len(_LIBRARY) > 6:
            _LIBRARY.clear()
        _LIBRARY[key] = nr.MeshLibrary(folders, archives)
    return _LIBRARY[key]


def entry_folders(entry):
    """Extra source folders of a catalogue entry (user weapons name their mod folders)."""
    return [f for f in (entry.get("mod_folders") or []) if f and os.path.isdir(f)]


def first_person_path(lib, path):
    """The first person model of a file: <name>_1st.nif, else <name>_1.nif, else the file itself."""
    if not path:
        return path
    if os.path.isabs(path):
        stem = path[:-4]
        for cand in (stem + "_1st.nif", stem + "_1.nif"):
            if os.path.isfile(cand):
                return cand
        return path
    stem = nr.game_path(path)[:-4]
    for cand in (stem + "_1st.nif", stem + "_1.nif"):
        if lib.exists(cand):
            return cand
    return nr.game_path(path)


# --------------------------------------------------------------------------- catalogue

_CAT = {}


def load_catalogue(path=None):
    path = path or CATALOGUE
    mtime = os.path.getmtime(path) if os.path.isfile(path) else None
    if _CAT.get("path") != path or _CAT.get("mtime") != mtime:
        if mtime is None:
            raise AssemblyError("The weapon catalogue is missing: %s" % path)
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        _CAT.clear()
        _CAT.update(path=path, mtime=mtime, data=data, by_id={w["id"]: w for w in data["weapons"]})
    return _CAT["data"]


def catalogue_entry(weapon_id):
    """A built-in catalogue entry, or a user library entry (ids of user weapons start with "user:")."""
    load_catalogue()
    entry = _CAT["by_id"].get(weapon_id)
    if entry is None:
        from . import weapon_library
        entry = weapon_library.get(weapon_id)
    if entry is None:
        raise AssemblyError("No weapon with id %r in the catalogue or the user library." % weapon_id)
    return entry


def all_weapons():
    """Built-in catalogue weapons followed by the user library's, each with "origin": "built-in" or "user"."""
    out = [dict(w, origin="built-in") for w in load_catalogue()["weapons"]]
    try:
        from . import weapon_library
        out += [dict(w, origin="user") for w in weapon_library.entries()]
    except Exception:
        pass
    return out


def thumbnail_path(entry, grey=False):
    """The picture of an entry. grey=True gives the grey look picture of a built-in weapon
    (thumbnails_grey), when there is one."""
    rel = entry.get("thumbnail")
    if not rel:
        return None
    if os.path.isabs(rel):
        return rel
    if entry.get("user") or entry.get("origin") == "user":
        from . import user_paths
        return os.path.join(user_paths.weapon_library_folder(create=False), rel)
    if grey:
        g = os.path.join(DATA_DIR, rel.replace("thumbnails/", "thumbnails_grey/"))
        if os.path.isfile(g):
            return g
    return os.path.join(DATA_DIR, rel)


# --------------------------------------------------------------------------- assembly

class ANode(object):
    """One node of the assembled weapon."""
    __slots__ = ("name", "local", "parent", "children", "shapes", "source", "kind", "nif", "block", "bone")

    def __init__(self, name, local, parent=None, source=None, kind="node", nif=None, block=None):
        self.name = name
        self.local = local
        self.parent = parent
        self.children = []
        self.shapes = []          # [(nif, shape block)]
        self.source = source      # data path of the file it came from
        self.kind = kind          # "receiver", "part" (a part root) or "node"
        self.nif = nif
        self.block = block
        self.bone = None          # Havok bone that drives this node, when it is the first of its name
        if parent is not None:
            parent.children.append(self)

    def walk(self):
        """Depth-first pre-order."""
        yield self
        for c in self.children:
            for n in c.walk():
                yield n

    def world(self):
        w = self.local
        p = self.parent
        while p is not None:
            w = p.local * w
            p = p.parent
        return w


class Assembly(object):
    def __init__(self, root, report):
        self.root = root
        self.report = report

    def nodes(self):
        return list(self.root.walk())

    def driven(self):
        """{bone name: ANode} for every weapon bone that has a node."""
        return {n.bone: n for n in self.root.walk() if n.bone}


def _subtree(nif, block, parent, source, kind):
    node = ANode(block.name or "", block.local.copy(), parent, source, kind, nif, block)
    for child in nif.children_of(block):
        if isinstance(child, nr.Node):
            _subtree(nif, child, node, source, "node")
        else:
            node.shapes.append((nif, child))
    return node


def _find_named(top, name):
    """The first node of that name in depth-first pre-order (an explicit stack: the swap plan calls this millions of
    times on a weapon with many options, and the generator walk was a third of its time)."""
    stack = [top]
    while stack:
        n = stack.pop()
        if n.name == name:
            return n
        if n.children:
            stack.extend(reversed(n.children))
    return None


def _socket_transform(cp):
    return nr.Transform.from_quat_wxyz(cp["q_wxyz"], cp["t"], cp.get("s", 1.0))


def assemble(lib, receiver, parts=(), first_person=False, use=None):
    """Assemble a receiver and parts (data paths) the way the engine does. Returns an Assembly.

    parts is a list of data paths in the order they are applied. A part whose plugs match no
    socket of the receiver or of a part placed before it is left out and listed in
    report["skipped"]. first_person uses each file's _1st or _1 sibling where one exists.
    use: the function that gives a part's file for this view, when the caller keeps one (the swap plan does: looking
    for the first person siblings on disk in each of its thousands of assemblies took most of their time).
    """
    use = use or ((lambda p: first_person_path(lib, p)) if first_person else nr.game_path)
    rec_path = use(receiver)
    report = {"receiver": rec_path, "first_person": bool(first_person), "attached": [], "skipped": [],
              "remaps": [], "warnings": [], "skinned": []}
    rnif = lib.nif(rec_path)
    rroot = rnif.root()
    if rroot is None:
        raise AssemblyError("%s has no root node." % rec_path)
    root = _subtree(rnif, rroot, None, rec_path, "receiver")
    if max(abs(x) for x in rroot.local.t) > 1e-4 or nr.transform_error(rroot.local, nr.Transform())[1] > 0.01:
        report["warnings"].append("receiver root local ignored (t %s)" % [round(x, 4) for x in rroot.local.t])
    root.local = nr.Transform()
    providers = [{"path": rec_path, "nif": rnif, "top": root}]
    used = set()                                   # (provider index, socket name)
    pending = [p for p in parts if p]
    progress = True
    while pending and progress:
        progress = False
        for part in list(pending):
            ppath = use(part)
            try:
                pnif = lib.nif(ppath)
            except Exception as exc:
                report["skipped"].append({"part": ppath, "reason": "cannot read: %s" % exc})
                pending.remove(part)
                progress = True
                continue
            hit = None
            for plug in pnif.connect_children:
                tail = plug[2:]
                for pi in range(len(providers) - 1, -1, -1):
                    for cp in providers[pi]["nif"].connect_parents:
                        if cp["name"][2:] == tail and (pi, cp["name"]) not in used:
                            hit = (pi, cp, plug)
                            break
                    if hit:
                        break
                if hit:
                    break
            if hit is None:
                continue
            pi, cp, plug = hit
            prov = providers[pi]
            parent = prov["top"] if not cp["parent"] else (_find_named(prov["top"], cp["parent"]) or _find_named(root, cp["parent"]))
            if parent is None:
                report["warnings"].append("%s: socket parent %r not found, used the file's root" % (cp["name"], cp["parent"]))
                parent = prov["top"]
            proot = pnif.root()
            top = _subtree(pnif, proot, parent, ppath, "part")
            top.local = _socket_transform(cp)
            used.add((pi, cp["name"]))
            providers.append({"path": ppath, "nif": pnif, "top": top, "socket": cp["name"]})
            report["attached"].append({"part": ppath, "plug": plug, "socket": cp["name"], "on": prov["path"],
                                       "parent": parent.name})
            pending.remove(part)
            progress = True
    for part in pending:
        pnif = None
        try:
            pnif = lib.nif(use(part))
        except Exception:
            pass
        report["skipped"].append({"part": use(part), "reason": "no socket matches its plugs %s" % (pnif.connect_children if pnif else "?")})
    # Moved attach points: a socket P-<X>Move that carries no part, on another part than the one
    # that offers P-<X>, moves that attach point, so the part plugged into P-<X> goes to the Move
    # socket's place (a long barrel's P-MuzzleMove puts the muzzle on the end of the barrel instead of
    # on the stock that offers P-Muzzle). A Move socket on the same file as its attach point is left
    # alone (the gauss rifle's receiver offers P-Scope and P-ScopeMove). Later parts win.
    report["moved"] = []
    owner = {}
    for a in report["attached"]:
        owner[a["part"]] = a["on"]
    for pi, prov in enumerate(providers):
        for cp in prov["nif"].connect_parents:
            name = cp["name"]
            if (pi, name) in used or not name.endswith("Move") or len(name) <= 6:
                continue
            tail = name[2:-4]
            parent = prov["top"] if not cp["parent"] else (_find_named(prov["top"], cp["parent"]) or prov["top"])
            target = parent.world() * _socket_transform(cp)
            for pj, other in enumerate(providers):
                if pj == 0 or other.get("socket", "")[2:] != tail or owner.get(other["path"]) == prov["path"]:
                    continue
                if any(c["name"] == "P-" + tail for c in prov["nif"].connect_parents):
                    continue
                top = other["top"]
                top.local = top.parent.world().inverse() * target if top.parent is not None else target
                report["moved"].append({"part": other["path"], "attach_point": "P-" + tail, "by": name, "from": prov["path"]})
    # Remapped nodes: sockets that name a node and carry no part.
    # The first node of each name in depth-first pre-order, found once: the tree no longer changes shape from here on
    # (the remaps below move nodes, they do not reparent them), and searching it per socket was a third of the time of
    # the thousands of trial assemblies a weapon with many options needs.
    first_named = {}
    stack = [root]
    while stack:
        n = stack.pop()
        if n.name not in first_named:
            first_named[n.name] = n
        if n.children:
            stack.extend(reversed(n.children))
    for pi, prov in enumerate(providers):
        for cp in prov["nif"].connect_parents:
            if (pi, cp["name"]) in used:
                continue
            # The node is named after the socket tail, or after the plug form of it (CFrontSight,
            # C-FrontSight for P-FrontSight: iron sight parts carry their front sight that way).
            tail = cp["name"][2:]
            node = first_named.get(tail) or first_named.get("C" + tail) or first_named.get("C-" + tail)
            if node is None or node.name in DRIVEN_BONES or node.parent is None:
                continue
            parent = prov["top"] if not cp["parent"] else (_find_named(prov["top"], cp["parent"]) or prov["top"])
            pos = (parent.world() * _socket_transform(cp)).t
            inv = node.parent.world().inverse() if node.parent else nr.Transform()
            node.local.t = inv.apply(pos)
            report["remaps"].append({"node": node.name, "socket": cp["name"], "from": prov["path"]})
    # Bone binding: first node of each name in depth-first pre-order.
    seen = set()
    for n in root.walk():
        if n.name in DRIVEN_BONES and n.name not in seen:
            n.bone = n.name
            seen.add(n.name)
    root.bone = "Weapon"
    for n in root.walk():
        for nif, shape in n.shapes:
            if shape.skin_ref >= 0:
                report["skinned"].append("%s in %s" % (shape.name, n.source))
    return Assembly(root, report)


def static_layout(assembly):
    """{bone: Transform of its node relative to the root} with every node at its NIF local."""
    return {bone: node.world() for bone, node in assembly.driven().items()}


def mesh_data(nif, shape, node):
    """Mesh arrays of a shape: (positions, normals, uvs, triangles, local Transform).

    Rigid shapes keep their vertices and their own local. A skinned shape is posed at its
    file's rest pose (linear blend over its own NIF bones) and expressed in the space of its
    parent node, with an identity local.
    """
    pos, nrm, uvs, tris = shape.positions, shape.normals, shape.uvs, shape.triangles
    skin = nif.skin(shape) if shape.skin_ref >= 0 else None
    if not skin or not shape.weights:
        return pos, nrm, uvs, tris, shape.local
    names, skin_to_bone, bones = skin
    parent_inv = nif.world(node.block).inverse() if node.block is not None else nr.Transform()
    mats = [parent_inv * (nif.world(b) * stb) for b, stb in zip(bones, skin_to_bone)]
    out_p, out_n = [], []
    for vi, v in enumerate(pos):
        w = shape.weights[vi]
        ids = shape.bone_indices[vi]
        acc = [0.0, 0.0, 0.0]
        accn = [0.0, 0.0, 0.0]
        total = 0.0
        for k in range(4):
            if w[k] <= 0.0 or ids[k] >= len(mats):
                continue
            p = mats[ids[k]].apply(v)
            for a in range(3):
                acc[a] += w[k] * p[a]
            if nrm:
                rn = mats[ids[k]].rotate(nrm[vi])
                for a in range(3):
                    accn[a] += w[k] * rn[a]
            total += w[k]
        if total <= 0.0:
            out_p.append(list(v))
            out_n.append(list(nrm[vi]) if nrm else [0.0, 1.0, 0.0])
            continue
        out_p.append([a / total for a in acc])
        ln = math.sqrt(sum(a * a for a in accn)) or 1.0
        out_n.append([a / ln for a in accn])
    return out_p, (out_n if nrm else []), uvs, tris, nr.Transform()


def available_sockets(assembly):
    """Socket names (without their two-character prefix) that a part could still plug into."""
    out = []
    used = {(a["on"], a["socket"]) for a in assembly.report["attached"]}
    seen = set()
    for n in assembly.root.walk():
        if n.kind in ("receiver", "part") and n.nif is not None:
            for cp in n.nif.connect_parents:
                tail = cp["name"][2:]
                if (n.source, cp["name"]) in used or tail in seen:
                    continue
                seen.add(tail)
                out.append(tail)
    return out


# --------------------------------------------------------------------------- Maya: names and rigs

def _cmds():
    import maya.cmds as cmds
    return cmds


def _ns_prefix(namespace):
    return (namespace + ":") if namespace else ""


def group_name(namespace):
    return "fo4Weapon_%s" % (namespace or "root")


def find_group(namespace=""):
    """The display group of the rig in this namespace, or None."""
    cmds = _cmds()
    for g in cmds.ls("fo4Weapon_*", type="transform", long=True) or []:
        if cmds.attributeQuery(GROUP_ATTR, node=g, exists=True) and (cmds.getAttr(g + ".fo4WeaponRig") or "") == (namespace or ""):
            return g
    return None


def list_weapons():
    """[{group, namespace, id, name, view, parts, control}] for every weapon display in the scene. With
    a weapon bench, parts is the bench's current choice and control its WeaponBench_ control."""
    cmds = _cmds()
    out = []
    for g in cmds.ls("fo4Weapon_*", type="transform", long=True) or []:
        if not cmds.attributeQuery(GROUP_ATTR, node=g, exists=True):
            continue
        parts = json.loads(cmds.getAttr(g + ".fo4WeaponParts") or "{}")
        control = None
        if cmds.attributeQuery("fo4WeaponBench", node=g, exists=True):
            from . import weapon_control
            control = weapon_control.control_of(g)
            if control:
                parts = {k: v for k, v in weapon_control.get_models(control).items() if v}
        out.append({"group": g, "namespace": cmds.getAttr(g + ".fo4WeaponRig") or "", "id": cmds.getAttr(g + ".fo4WeaponId") or "",
                    "name": cmds.getAttr(g + ".fo4WeaponName") or "", "view": cmds.getAttr(g + ".fo4WeaponView") or "",
                    "parts": parts, "control": control})
    return out


def rig_bones(namespace=""):
    """{HKX bone name: Maya joint} for the rig in this namespace, from fo4RigInfo."""
    cmds = _cmds()
    info = _ns_prefix(namespace) + "fo4RigInfo"
    if not cmds.objExists(info):
        raise AssemblyError("No FO4 rig in namespace %r (no %s)." % (namespace or "", info))
    n = cmds.getAttr(info + ".exportJoints", size=True)
    out = {}
    for i in range(n):
        joint = _ns_prefix(namespace) + cmds.getAttr("%s.exportJoints[%d]" % (info, i))
        out[cmds.getAttr("%s.exportBoneNames[%d]" % (info, i))] = joint
    return out


def weapon_control(namespace=""):
    """The rig's weapon control (the one that moves WEAPON), from fo4RigInfo.weaponControl; for an
    older rig, the control controlBoneMap maps to the Weapon joint. Never found by a name pattern, so
    the hidden stand-ins Weapon1_R to Weapon3_R (FO4Extras|fo4ASNameGuards) are never taken for it."""
    cmds = _cmds()
    pre = _ns_prefix(namespace)
    info = pre + "fo4RigInfo"
    if cmds.objExists(info) and cmds.attributeQuery("weaponControl", node=info, exists=True):
        name = cmds.getAttr(info + ".weaponControl")
        if name and cmds.objExists(pre + name):
            return pre + name
    joint = {k.lower(): v for k, v in rig_bones(namespace).items()}.get("weapon", "").split(":")[-1]
    for control, j in json.loads(cmds.getAttr(info + ".controlBoneMap") or "{}").items():
        if j == joint and cmds.objExists(pre + control):
            return pre + control
    raise AssemblyError("The rig in namespace %r names no weapon control." % (namespace or ""))


def weapon_rest(namespace=""):
    """"ThirdPerson" or "FirstPerson" from the rig's weapon rest switch, or "ThirdPerson"."""
    cmds = _cmds()
    info = _ns_prefix(namespace) + "fo4RigInfo"
    try:
        names = cmds.getAttr(info + ".weaponRestNames").split(":")
        return names[int(cmds.getAttr(_ns_prefix(namespace) + cmds.getAttr(info + ".weaponRestAttr")))]
    except Exception:
        return "ThirdPerson"


# --------------------------------------------------------------------------- Maya: build

_SAFE = re.compile(r"[^A-Za-z0-9_]")


def _unique(cmds, name):
    base = _SAFE.sub("_", name) or "node"
    if base[0].isdigit():
        base = "n" + base
    cand, i = base, 1
    while cmds.objExists(cand):
        cand = "%s%d" % (base, i)
        i += 1
    return cand


DISPLAY_MATERIALS = ("fo4WeaponDisplay_MAT", "fo4WeaponDisplayGlass_MAT", "fo4WeaponDisplayFx_MAT")


def _material(cmds, glass=False, kind=None):
    """The shared grey ("grey"), see-through glass ("glass") or nearly clear effect ("fx") material."""
    kind = kind or ("glass" if glass else "grey")
    mat = {"grey": "fo4WeaponDisplay_MAT", "glass": "fo4WeaponDisplayGlass_MAT", "fx": "fo4WeaponDisplayFx_MAT"}[kind]
    sg = mat.replace("_MAT", "_SG")
    if not cmds.objExists(mat):
        cmds.shadingNode("lambert", asShader=True, name=mat)
        if kind == "fx":
            cmds.setAttr(mat + ".color", 0.7, 0.8, 0.9, type="double3")
            cmds.setAttr(mat + ".transparency", 0.92, 0.92, 0.92, type="double3")
        elif kind == "glass":
            cmds.setAttr(mat + ".color", 0.55, 0.65, 0.7, type="double3")
            cmds.setAttr(mat + ".transparency", 0.7, 0.7, 0.7, type="double3")
        else:
            cmds.setAttr(mat + ".color", 0.5, 0.5, 0.5, type="double3")
            cmds.setAttr(mat + ".diffuse", 0.9)
    if not cmds.objExists(sg):
        cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=sg)
        cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)
    return sg


def _set_local(cmds, node, t):
    cmds.xform(node, matrix=t.to_rows4(), objectSpace=True)


def shading_for(cmds, nif, shape, shading, sg_grey, sg_glass):
    """(shading group, mesh settings) for a shape: textured through a materials.ShadingContext,
    or the grey and glass materials when shading is None."""
    if shading is not None:
        return shading.shading_group(cmds, nif, shape, sg_grey, sg_glass)
    return (sg_glass if nif.shader_info(shape)["effect"] else sg_grey), {}


PROGRESS = None      # callable(stage text, count or None): set by a panel for the length of one job (see tick)


def tick(stage, count=None):
    """Tell the panel that started the job where it is: a stage name, and for the mesh stage how many are built."""
    fn = PROGRESS
    if fn is not None:
        try:
            fn(stage, count)
        except Exception:
            pass


_MESHES = [0]


def _make_mesh(cmds, om, parent, name, nif, shape, anode, sg_grey, sg_glass, shading=None):
    _MESHES[0] += 1
    tick("Building meshes", _MESHES[0])
    pos, nrm, uvs, tris, local = mesh_data(nif, shape, anode)
    sg, settings = shading_for(cmds, nif, shape, shading, sg_grey, sg_glass)
    return mesh_from_arrays(cmds, om, parent, name, pos, nrm, uvs, tris, local, sg,
                            hidden=bool(shape.flags & nr.APP_CULLED), nif_name=shape.name, settings=settings)


def mesh_from_arrays(cmds, om, parent, name, pos, nrm, uvs, tris, local, sg, hidden=False, nif_name="", settings=None):
    """A Maya mesh under a new transform: vertices, NIF normals (locked), UVs (v flipped). Returns the transform."""
    # Maya drops triangles that repeat a vertex, which would put the UV list out of step: leave them out.
    tris = [t for t in tris if t[0] != t[1] and t[1] != t[2] and t[0] != t[2]]
    if not pos or not tris:
        return None
    xf = cmds.createNode("transform", name=_unique(cmds, name), parent=parent, skipSelect=True)
    _set_local(cmds, xf, local)
    sel = om.MSelectionList()
    sel.add(xf)
    xobj = sel.getDependNode(0)
    points = om.MPointArray([om.MPoint(p[0], p[1], p[2]) for p in pos])
    counts = om.MIntArray([3] * len(tris))
    connects = om.MIntArray([i for t in tris for i in t])
    fn = om.MFnMesh()
    if uvs and len(uvs) == len(pos):
        us = om.MFloatArray([u[0] for u in uvs])
        vs = om.MFloatArray([1.0 - u[1] for u in uvs])
        fn.create(points, counts, connects, us, vs, parent=xobj)
        try:
            fn.assignUVs(counts, connects)
        except RuntimeError:
            # Maya left out some faces (duplicates): assign by the faces it kept (UV id = vertex id).
            fcounts, fverts = fn.getVertices()
            fn.assignUVs(fcounts, fverts)
    else:
        fn.create(points, counts, connects, parent=xobj)
    if nrm and len(nrm) == len(pos):
        try:
            fn.setVertexNormals(om.MVectorArray([om.MVector(*n) for n in nrm]), om.MIntArray(range(len(nrm))))
        except Exception:
            pass
    shape_node = om.MFnDagNode(fn.object()).fullPathName()
    shape_node = cmds.rename(shape_node, xf.split("|")[-1] + "Shape")
    cmds.sets(shape_node, edit=True, forceElement=sg)
    # Every shape stays double sided in the viewport. A one-sided game material is culled in the
    # game; keeping both sides avoids holes where a part's node has a mirroring scale.
    if hidden:
        cmds.setAttr(xf + ".visibility", 0)
    cmds.addAttr(xf, longName="fo4NifName", dataType="string")
    cmds.setAttr(xf + ".fo4NifName", nif_name or "", type="string")
    return xf


def make_tree(cmds, om, anode, parent, tag, shading, sg_grey, sg_glass, made=None, prune_parts=False, _top=True):
    """Create the Maya transforms and meshes of an assembled node and its children under parent.
    Returns the long name of the top transform. made ({id(ANode): Maya node}) collects every node.
    prune_parts leaves out the part subtrees below the top node (the weapon bench builds the
    receiver alone and every part option on its own)."""
    made = made if made is not None else {}
    xf = cmds.createNode("transform", name=_unique(cmds, tag + (anode.name or "node")), parent=parent, skipSelect=True)
    _set_local(cmds, xf, anode.local)
    cmds.addAttr(xf, longName="fo4NifName", dataType="string")
    cmds.setAttr(xf + ".fo4NifName", anode.name or "", type="string")
    if anode.bone:
        cmds.addAttr(xf, longName="fo4WeaponBone", dataType="string")
        cmds.setAttr(xf + ".fo4WeaponBone", anode.bone, type="string")
    if anode.kind in ("receiver", "part"):
        cmds.addAttr(xf, longName="fo4NifFile", dataType="string")
        cmds.setAttr(xf + ".fo4NifFile", anode.source or "", type="string")
    if anode.block is not None and anode.block.flags & nr.APP_CULLED:
        cmds.setAttr(xf + ".visibility", 0)
    xf = cmds.ls(xf, long=True)[0]
    made[id(anode)] = xf
    for nif, shape in anode.shapes:
        _make_mesh(cmds, om, xf, tag + (shape.name or "shape"), nif, shape, anode, sg_grey, sg_glass, shading)
    for c in anode.children:
        if prune_parts and c.kind == "part":
            continue
        make_tree(cmds, om, c, xf, tag, shading, sg_grey, sg_glass, made, prune_parts, False)
    return xf


def build(assembly, namespace="", title="", weapon_id="", view="3rd", parts=None, group=None, shading=None,
          prune_parts=False, made=None):
    """Create the display group and the node tree in Maya. Returns the group's long name.

    The group stays at the origin and is locked. Nodes are named fo4w_<rig>_<nif name>.
    Nothing is driven yet: see drive(). shading: a materials.ShadingContext for textures, or
    None for the grey look. prune_parts builds the receiver alone (the weapon bench adds the
    parts); made ({id(ANode): Maya node}) receives every node made.
    """
    cmds = _cmds()
    import maya.api.OpenMaya as om
    tag = "fo4w_%s_" % (namespace or "root")
    grp = cmds.createNode("transform", name=_unique(cmds, group or group_name(namespace)), skipSelect=True)
    for attr, value in (("fo4WeaponRig", namespace or ""), ("fo4WeaponId", weapon_id), ("fo4WeaponName", title),
                        ("fo4WeaponView", view), ("fo4WeaponReceiver", assembly.report["receiver"]),
                        ("fo4WeaponParts", json.dumps(parts or {})), ("fo4WeaponReport", json.dumps(assembly.report))):
        cmds.addAttr(grp, longName=attr, dataType="string")
        cmds.setAttr("%s.%s" % (grp, attr), value, type="string")
    # The mod folders the parts came from, saved with the scene: Fix texture paths finds them even when the library
    # entry is renamed, removed or on another computer (materials.FOLDERS_ATTR).
    try:
        mod_folders = list(catalogue_entry(weapon_id).get("mod_folders") or []) if weapon_id else []
    except Exception:
        mod_folders = []
    cmds.addAttr(grp, longName="fo4ModFolders", dataType="string")
    cmds.setAttr(grp + ".fo4ModFolders", json.dumps(mod_folders), type="string")
    cmds.addAttr(grp, longName=GROUP_ATTR, attributeType="bool", defaultValue=True)
    cmds.addAttr(grp, longName="fo4WeaponUtility", attributeType="message", multi=True)
    cmds.addAttr(grp, longName="fo4WeaponRoot", attributeType="message")
    sg_grey = _material(cmds)
    sg_glass = _material(cmds, glass=True)
    root = make_tree(cmds, om, assembly.root, grp, tag, shading, sg_grey, sg_glass, made, prune_parts)
    cmds.connectAttr(root + ".message", grp + ".fo4WeaponRoot")
    for a in ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz"):
        cmds.setAttr("%s.%s" % (grp, a), lock=True)
    cmds.setAttr(grp + ".overrideEnabled", 1)
    cmds.setAttr(grp + ".overrideDisplayType", 2)      # reference: drawn, not selectable in the viewport
    return grp


def _utility(cmds, grp, node_type, name):
    node = cmds.createNode(node_type, name=_unique(cmds, name), skipSelect=True)
    return _register(cmds, grp, node)


def _register(cmds, grp, node):
    """Record a node a display group owns (deleted with the group by remove())."""
    used = cmds.getAttr(grp + ".fo4WeaponUtility", multiIndices=True) or []
    idx = (max(used) + 1) if used else 0
    cmds.connectAttr(node + ".message", "%s.fo4WeaponUtility[%d]" % (grp, idx))
    return node


def drive(grp, namespace=""):
    """Drive the display from the rig: the root rides the game WEAPON joint, each bound node
    takes its bone's local transform (bone world matrix times the game parent's inverse)."""
    cmds = _cmds()
    from . import skeleton_data
    skel = skeleton_data.get("3rd")
    bones = rig_bones(namespace)
    lower = {k.lower(): v for k, v in bones.items()}
    root = (cmds.listConnections(grp + ".fo4WeaponRoot", source=True, destination=False) or [None])[0]
    root = cmds.ls(root, long=True)[0]
    weapon_joint = lower.get("weapon")
    if not weapon_joint:
        raise AssemblyError("The rig has no Weapon bone.")
    mm = _utility(cmds, grp, "multMatrix", "fo4wRoot_mm")
    cmds.connectAttr(weapon_joint + ".worldMatrix[0]", mm + ".matrixIn[0]")
    cmds.connectAttr(grp + ".worldInverseMatrix[0]", mm + ".matrixIn[1]")
    cmds.xform(root, matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], objectSpace=True)
    cmds.connectAttr(mm + ".matrixSum", root + ".offsetParentMatrix", force=True)
    driven = {}
    undriven = []
    for node in cmds.listRelatives(root, allDescendents=True, type="transform", fullPath=True) or []:
        if not cmds.attributeQuery("fo4WeaponBone", node=node, exists=True):
            continue
        bone = cmds.getAttr(node + ".fo4WeaponBone")
        i = skel.index(bone)
        joint = lower.get(bone.lower())
        if i < 0 or not joint:
            # A bone the skeleton (or this rig) does not have: the part is shown and rides the weapon, but nothing
            # can animate it. undriven_bones() reports it.
            if bone and bone.lower() != "weapon" and bone not in undriven:
                undriven.append(bone)
            continue
        parent_joint = lower.get(skel.bones[skel.parents[i]].lower())
        if not parent_joint:
            continue
        mm = _utility(cmds, grp, "multMatrix", "fo4w%s_mm" % bone)
        cmds.connectAttr(joint + ".worldMatrix[0]", mm + ".matrixIn[0]")
        cmds.connectAttr(parent_joint + ".worldInverseMatrix[0]", mm + ".matrixIn[1]")
        cmds.xform(node, matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], objectSpace=True)
        cmds.connectAttr(mm + ".matrixSum", node + ".offsetParentMatrix", force=True)
        driven[bone] = node
    if not cmds.attributeQuery("fo4WeaponUndrivenBones", node=grp, exists=True):
        cmds.addAttr(grp, longName="fo4WeaponUndrivenBones", dataType="string")
    cmds.setAttr(grp + ".fo4WeaponUndrivenBones", ",".join(sorted(undriven)), type="string")
    return driven


def undriven_bones(grp):
    """Bones this weapon's parts name that the skeleton does not have (mod weapons built for an extended skeleton).
    Their parts are shown but cannot be animated."""
    cmds = _cmds()
    if not grp or not cmds.objExists(grp) or not cmds.attributeQuery("fo4WeaponUndrivenBones", node=grp, exists=True):
        return []
    return [b for b in (cmds.getAttr(grp + ".fo4WeaponUndrivenBones") or "").split(",") if b]


def remove(grp):
    """Delete a display group with its utility nodes. Materials go when nothing uses them."""
    cmds = _cmds()
    if not grp or not cmds.objExists(grp):
        return False
    # shapes=True: a registered shape under a rig control (the part pick boxes) must come back as the shape, never as
    # the control it sits under.
    utils = cmds.listConnections(grp + ".fo4WeaponUtility", source=True, destination=False, shapes=True) or []
    restore = []
    if cmds.attributeQuery("fo4WeaponRestore", node=grp, exists=True):
        try:
            import json
            restore = json.loads(cmds.getAttr(grp + ".fo4WeaponRestore") or "[]")
        except Exception:
            restore = []
    reconnect = []
    if cmds.attributeQuery("fo4WeaponReconnect", node=grp, exists=True):
        try:
            import json
            reconnect = json.loads(cmds.getAttr(grp + ".fo4WeaponReconnect") or "[]")
        except Exception:
            reconnect = []
    cmds.delete([u for u in utils if cmds.objExists(u) and not cmds.referenceQuery(u, isNodeReferenced=True)] + [grp])
    for src, dst in reconnect:                 # the rig's own connections the weapon's offset control took over
        try:
            if not cmds.isConnected(src, dst):
                cmds.connectAttr(src, dst, force=True)
        except Exception as e:
            cmds.warning("[F4 Toolkit] could not put back the rig connection %s -> %s: %s" % (src, dst, e))
    for plug, value in restore:                # what the weapon changed on the rig (part control visibility, an offset parent)
        try:
            if isinstance(value, (list, tuple)) and len(value) == 16:
                cmds.setAttr(plug, value, type="matrix")
            else:
                cmds.setAttr(plug, value)
        except Exception:
            pass
    for mat in DISPLAY_MATERIALS:
        sg = mat.replace("_MAT", "_SG")
        if cmds.objExists(sg) and not (cmds.sets(sg, q=True) or []):
            cmds.delete([n for n in (sg, mat) if cmds.objExists(n)])
    from . import materials
    materials.delete_unused(cmds)
    return True


def display_nodes(grp, active_only=True):
    """{bone: Maya node} of the bound nodes in a display group, plus "Weapon" for the root. With a
    weapon bench (every option built), only nodes of the options shown now count (active_only); the
    first one of a bone in pre-order wins, as in the game."""
    cmds = _cmds()
    root = cmds.ls((cmds.listConnections(grp + ".fo4WeaponRoot", source=True, destination=False) or [None])[0], long=True)[0]
    out = {"Weapon": root}
    if active_only and cmds.attributeQuery("fo4WeaponBench", node=grp, exists=True):
        from . import weapon_control
        nodes = weapon_control.active_nodes(grp)[1:]
    else:
        nodes = cmds.listRelatives(root, allDescendents=True, type="transform", fullPath=True) or []
        nodes = sorted(nodes, key=lambda n: n.count("|"))
    for node in nodes:
        if cmds.attributeQuery("fo4WeaponBone", node=node, exists=True):
            out.setdefault(cmds.getAttr(node + ".fo4WeaponBone"), node)
    return out


# --------------------------------------------------------------------------- one step import

def resolve_parts(entry, parts=None):
    """Ordered list of part paths for a catalogue entry: the defaults, with parts overriding by
    socket. A socket set to "" or None in parts is left empty."""
    chosen = dict(entry.get("default_parts") or {})
    if parts:
        chosen.update(parts)
    order = [s["name"] for s in entry.get("sockets", [])]
    ordered = [chosen[k] for k in order if chosen.get(k)]
    ordered += [v for k, v in chosen.items() if v and k not in order]
    return ordered, {k: v for k, v in chosen.items() if v}


def receiver_for(entry, view):
    """The receiver file for a view: the entry's own first person receiver when it names one."""
    if view == "1st" and entry.get("receiver_1st"):
        return entry["receiver_1st"]
    return entry["receiver"]


def texture_source_message():
    """One line when the weapon tools have no texture source at all (no shipped or fetched textures, no game files
    found), naming the setting and the Locations button; "" when some source exists."""
    from . import materials, user_paths
    if materials.shipped_folders():
        return ""
    gfolders, garchives = materials.game_folders_and_archives()
    # A source is a game Data folder (Fallout4.esm), an archive, or an extracted folder that holds textures or materials.
    tex_folders = list(user_paths.location("texture_folders"))
    if any(os.path.isfile(os.path.join(f, "Fallout4.esm")) for f in gfolders) or any(os.path.isfile(a) for a in garchives) \
            or any(os.path.isdir(os.path.join(f, sub)) for f in tex_folders for sub in ("textures", "Textures", "materials", "Materials")):
        return ""
    return ("Weapons show grey: this package has no shipped weapon textures (the Lite form) and no game files were found. Set "
            "'%s' (setting game_data_folder) with the Locations button, or fetch the textures once with 'Fetch all catalogue "
            "weapons' after setting it." % user_paths.LABELS["game_data_folder"])


def shading_context(entry=None, textured=None, log=None):
    """A materials.ShadingContext for an entry (its mod folders are searched first), or None for grey."""
    from . import materials
    textured = materials.textured_default() if textured is None else textured
    if not textured:
        return None
    return materials.ShadingContext(materials.asset_library(entry_folders(entry or {})), textured=True, log=log)


def animated_bones(namespace, bones):
    """The bones (of `bones`) whose rig controls carry animation: an animation curve, an animation
    layer blend or a pair blend on a translate or rotate channel. The seated pose leaves those
    controls alone, so a weapon imported after a clip never changes the clip."""
    cmds = _cmds()
    pre = _ns_prefix(namespace)
    info = pre + "fo4RigInfo"
    joints = {k.lower(): v.split(":")[-1] for k, v in rig_bones(namespace).items()}
    control_of = {j: pre + c for c, j in json.loads(cmds.getAttr(info + ".controlBoneMap") or "{}").items()}
    out = []
    for bone in bones:
        ctrl = control_of.get(joints.get(bone.lower(), ""))
        if not ctrl or not cmds.objExists(ctrl):
            continue
        for a in ("tx", "ty", "tz", "rx", "ry", "rz"):
            src = cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, skipConversionNodes=True) or []
            if any(cmds.objectType(s, isAType="animCurve") or cmds.objectType(s, isAType="animBlendNodeBase")
                   or cmds.nodeType(s) == "pairBlend" for s in src):
                out.append(bone)
                break
    return out


def import_weapon(weapon, namespace="", view=None, parts=None, set_pose=True, pose_source="clip", key=False,
                  grip=False, replace=False, log=None, textured=None, bench=True):
    """Assemble a weapon and show it on a rig in one step. One undo step.

    weapon      catalogue id (built-in or "user:..."), or an entry dict
    namespace   the rig's namespace ("" for the rig without one)
    view        "1st" or "3rd"; None follows the rig's Main.weaponRest
    parts       {socket: data path or ""} on top of the catalogue's default assembly
    set_pose    set the 13 weapon part controls to the weapon's seated pose; controls that carry
                animation (keys or other inputs) are never touched, so a clip imported before the
                weapon stays as it is
    pose_source "clip" (the study's clip seat where it exists, else the NIF) or "nif"
    key         key those controls on the current frame instead of a held pose
    grip        also set Weapon_R to the family's grip from its clip preset (not when Weapon_R is animated)
    replace     remove a weapon this rig already shows first
    textured    True: game textures; False: the grey look; None: the saved choice (optionVar
                fo4WeaponTextured, on by default)
    bench       True (default): every attachment option is built and the weapon gets its
                WeaponBench_<weapon> control, which swaps them live (weapon_control); parts sets the
                starting choice. False: only the chosen parts, no control.
    Returns a report dict ("materials" holds the texture report, "control" the bench control).
    """
    cmds = _cmds()
    log = log or (lambda m: None)
    entry = catalogue_entry(weapon) if isinstance(weapon, str) else weapon
    namespace = namespace or ""
    rig_bones(namespace)                      # raises when there is no rig
    if view is None:
        view = "1st" if weapon_rest(namespace) == "FirstPerson" else "3rd"
    old = find_group(namespace)
    if old and not replace:
        raise AssemblyError("This rig already shows %s. Use Replace, or Remove it first." % (cmds.getAttr(old + ".fo4WeaponName") or "a weapon"))
    _MESHES[0] = 0
    tick("Reading the weapon's files")
    ordered, chosen = resolve_parts(entry, parts)
    lib = library(extra=entry_folders(entry))
    tick("Finding materials and textures")
    shading = shading_context(entry, textured, log)
    cmds.undoInfo(openChunk=True, chunkName="FO4 import weapon")
    selection = cmds.ls(selection=True, long=True) or []
    try:
        if old:
            remove(old)
        bench_report = control = None
        if bench:
            from . import weapon_control
            grp, control, plan, bench_report = weapon_control.build_bench(entry, namespace, view, parts, shading, lib, log)
            asm = plan.base
        else:
            asm = assemble(lib, receiver_for(entry, view), ordered, first_person=(view == "1st"))
            grp = build(asm, namespace, entry["name"], entry["id"], view, chosen, shading=shading)
        driven = drive(grp, namespace)
        extra = undriven_bones(grp)
        if extra:
            log("%d part bone(s) of this weapon are not in the game skeleton: %s. Those parts are shown and move with "
                "the weapon, but they cannot be animated or exported. The weapon was made for an extended skeleton."
                % (len(extra), ", ".join(extra[:12]) + (" and %d more" % (len(extra) - 12) if len(extra) > 12 else "")))
        report = {"group": grp, "assembly": asm.report, "driven": sorted(driven), "undriven_bones": extra, "pose": None,
                  "materials": shading.report if shading else {"textured": False}, "control": control, "bench": bench_report}
        if shading and shading.report["missing"]:
            message = texture_source_message()
            if message:
                # No shipped, fetched or game textures at all (a Lite package without game paths): one line that says
                # what to set, instead of a list of missing files.
                shading.report["message"] = message
                log(message)
            else:
                log("Textures or materials not found (shown grey): %s" % ", ".join(shading.report["missing"][:6]))
        if set_pose or grip:
            from . import weapon_pose
            tick("Seating the weapon on the rig")
            pose = weapon_pose.seat_pose(entry, view, pose_source if set_pose else None, grip=grip, assembly=asm)
            # A clip imported before the weapon animates these controls: seating them would change
            # the clip (a held pose on a keyed channel becomes a key on the current frame).
            skipped = animated_bones(namespace, list(pose["bones"]))
            bones = {b: v for b, v in pose["bones"].items() if b not in skipped}
            if skipped:
                log("Seated pose left %d animated controls alone (%s)." % (len(skipped), ", ".join(sorted(skipped))))
            if bones:
                report["pose"] = weapon_pose.set_bone_locals(bones, namespace=namespace, key=key, log=log)
                report["pose"]["source"] = pose["source"]
            if skipped:
                report["pose"] = dict(report["pose"] or {}, skipped_animated=sorted(skipped))
        if control:
            try:
                tick("Adding the part controls")
                report["part_controls"] = weapon_control.add_part_controls(grp, control, namespace, log,
                                                                           offset=entry.get("control_offset"),
                                                                           scale=entry.get("control_scale"))
            except Exception as e:
                log("NOTE: the pick shapes for the weapon part controls were not added: %s" % e)
        try:
            from . import prop_attach
            prop_attach.refresh_visibility(namespace, log=log)      # the scene's cull events, on the new weapon
        except Exception as e:
            log("NOTE: the scene's show and hide events were not keyed on the weapon: %s" % e)
        log("Imported %s (%s person) on %s: %d parts attached, %d skipped, %d nodes driven."
            % (entry["name"], "first" if view == "1st" else "third", namespace or "the rig without a namespace",
               len(asm.report["attached"]), len(asm.report["skipped"]), len(driven)))
        return report
    finally:
        if selection:
            cmds.select([s for s in selection if cmds.objExists(s)], replace=True)
        else:
            cmds.select(clear=True)
        cmds.undoInfo(closeChunk=True)


def viewport_textures(on=None):
    """Texture display of the scene's model panels (the viewport's hotkey 6). on=None only reports.
    Returns {panel: True or False} after any change."""
    cmds = _cmds()
    out = {}
    for panel in cmds.getPanel(type="modelPanel") or []:
        try:
            if on is not None:
                cmds.modelEditor(panel, edit=True, displayTextures=bool(on))
            out[panel] = bool(cmds.modelEditor(panel, query=True, displayTextures=True))
        except Exception:
            pass
    return out


def remove_weapon(namespace=""):
    """Remove the weapon display of the rig in this namespace. One undo step. Returns True when one was there."""
    cmds = _cmds()
    grp = find_group(namespace or "")
    if not grp:
        return False
    cmds.undoInfo(openChunk=True, chunkName="FO4 remove weapon")
    try:
        done = remove(grp)
        try:
            # The view control's Weapon Bench switch goes with the last control it drove (no dead switch stays behind).
            from . import rig_utils, weapon_control
            view = rig_utils.view_control(namespace or "")
            if view and cmds.attributeQuery(weapon_control.VIEW_ATTR, node=view, exists=True) and not cmds.listConnections(
                    "%s.%s" % (view, weapon_control.VIEW_ATTR), source=False, destination=True):
                cmds.deleteAttr("%s.%s" % (view, weapon_control.VIEW_ATTR))
        except Exception:
            pass
        return done
    finally:
        cmds.undoInfo(closeChunk=True)


def build_static(weapon, view="3rd", parts=None, name=None, textured=None, report=None):
    """Build a weapon with no rig, every node at its NIF local (thumbnails, inspection, the
    builder's preview). Returns (group, assembly). report (dict) receives the texture report."""
    cmds = _cmds()
    entry = catalogue_entry(weapon) if isinstance(weapon, str) else weapon
    ordered, chosen = resolve_parts(entry, parts)
    asm = assemble(library(extra=entry_folders(entry)), receiver_for(entry, view), ordered, first_person=(view == "1st"))
    shading = shading_context(entry, textured)
    grp = build(asm, "", entry["name"], entry["id"], view, chosen, group=name or "fo4WeaponStatic_%s" % _SAFE.sub("_", entry["id"]),
                shading=shading)
    cmds.setAttr(grp + ".fo4WeaponRig", "<static>", type="string")
    if report is not None:
        report.update(shading.report if shading else {"textured": False})
    return grp, asm
