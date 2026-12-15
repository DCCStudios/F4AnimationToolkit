"""Weapon builder: turn a folder of weapon NIFs (a mod's Meshes\\Weapons\\<Name>) into weapon
entries for the import library, from what the NIFs contain and, optionally, from plugin records.

    from maya_fo4 import weapon_builder as wb
    result = wb.analyse(r"<mods folder>\\M14\\Meshes\\Weapons\\M14", plugins=[r"<mods folder>\\M14\\M14.esp"])
    for p in result["proposals"]:          # one per weapon found
        print(p["name"], p["receiver"], p["default_parts"], p["warnings"])
    entry = wb.build_entry(result["proposals"][0])     # catalogue format, ready for the user library

Pure functions: no Maya. The panel (f4_toolkit\\tools\\weapon_builder.py) shows a proposal, lets
the user correct it, previews it on the rig and saves it with weapon_library.save().

How a file is classified (the reason is kept with each file):
  first person  the name ends in _1 or _1st (or starts with 1stperson): the engine's first
                person model of the file without the suffix
  part          it plugs into a socket (BSConnectPoint::Children, "C-..." names)
  receiver      it offers sockets ("P-..." names) and plugs into none, best with weapon bone
                nodes (WeaponBolt, WeaponMagazine, WeaponTrigger, ...). With no such file in
                the folder, the largest mesh without plugs is taken (melee weapons, grenades).
  ammo          the name says ammo, casing, shell, bullet, round, cartridge or projectile and
                it has no connect points
  world         the name says world, static, ground, lod or display and it has no connect points
  dummy         a file with no shapes (vanilla dummy receivers)
  unknown       anything else
With plugins, a model named by an OMOD is a receiver when its attach point is ap_gun_receiver
(or ap_Receiver) and a part otherwise, and the plugin's names and defaults replace the guess.

Socket graph: a part fits a socket when its plug name without two characters equals the socket
name without two characters (the engine's rule). Sockets that parts bring are followed. Parts
are grouped per socket. The default assembly takes one part on each socket a complete weapon
needs (Barrel, Grip, Mag, Stock, Handguard, Receiver, ... see REQUIRED), and iron sights on Scope
when there are some, ranking names: standard, default, base, iron, 01, short, small, medium,
then the shortest name.
"""
import json
import os
import re
import time

from . import nif_reader as nr

DRIVEN = ("WeaponLeft", "WeaponBolt", "WeaponExtra1", "WeaponExtra2", "WeaponExtra3", "WeaponMagazine",
          "WeaponMagazineChild1", "WeaponMagazineChild2", "WeaponMagazineChild3", "WeaponMagazineChild4",
          "WeaponMagazineChild5", "WeaponOptics1", "WeaponOptics2", "WeaponTrigger", "WeaponIKTargetL",
          "WeaponIKTargetR", "WeaponIKTargetLMirror", "WeaponIKTargetRMirror")
REQUIRED = ("barrel", "grip", "mag", "magazine", "stock", "handguard", "receiver", "upper", "lower", "slide",
            "frame", "meleemod", "blade", "magf", "barrelf", "cylinder", "bolt", "body", "handle")
RANK_WORDS = ("standard", "default", "std", "base", "iron", "01", "short", "small", "medium")
AMMO_RE = re.compile(r"(ammo|casing|shell|bullet|round|cartridge|projectile|_proj|tracer|^ls_|cartrige)")
WORLD_RE = re.compile(r"(world|static|ground|_lod|lod_|display|_gnd|inventory|_3p$)")
EFFECT_RE = re.compile(r"(explosion|_fx|fx_|effect|impact|trail|spray|smoke|splash|muzzleflash)")
RECEIVER_PLUGS = ("receiver", "reciever")
ROLES = ("receiver", "part", "first_person", "ammo", "world", "dummy", "unknown")
CATEGORIES = ("pistol", "rifle", "automatic", "shotgun", "heavy", "launcher", "energy", "melee", "thrown")


# --------------------------------------------------------------------------- files

def mod_root_of(folder):
    """The folder holding 'Meshes' above a NIF folder, or None."""
    p = os.path.normpath(folder)
    while True:
        head, tail = os.path.split(p)
        if tail.lower() == "meshes":
            return head
        if not tail or head == p:
            return None
        p = head


def resolve_mod_root(folder, mod_root=None):
    """The mod folder (the one that holds Meshes) for a NIF folder and what the user gave as the mod folder, which may
    be a folder inside Meshes (it is cut back to the folder above Meshes), the mod folder itself, or empty (found from
    the NIF folder: above its Meshes, or the NIF folder when it holds Meshes). Returns (root or None, changed)."""
    given = os.path.normpath(mod_root) if mod_root else None
    for cand in (given, os.path.normpath(folder)):
        if not cand:
            continue
        up = mod_root_of(cand)
        if up:
            return up, bool(given) and os.path.normcase(up) != os.path.normcase(given)
        if os.path.isdir(os.path.join(cand, "meshes")):
            return cand, bool(given) and os.path.normcase(cand) != os.path.normcase(given)
    return given, False


def data_path(path, mod_root):
    """'meshes\\...' for a file under mod_root\\Meshes, else the absolute path."""
    if mod_root:
        rel = os.path.relpath(path, mod_root)
        if not rel.startswith(".."):
            return rel.replace("/", "\\").lower()
    return os.path.normpath(path)


def is_first_person_name(stem):
    s = stem.lower()
    return s.endswith("_1") or s.endswith("_1st") or s.startswith("1stperson")


def base_of_first_person(stem):
    s = stem.lower()
    if s.endswith("_1st"):
        return s[:-4]
    if s.endswith("_1"):
        return s[:-2]
    if s.startswith("1stperson"):
        return s[len("1stperson"):]
    return s


def scan_file(path, key, nif=None):
    """Facts about one NIF: {"key", "path", "name", "sockets", "plugs", "bones", "dup_bones", "skinned",
    "shapes", "tris", "size", "materials", "error"}."""
    info = {"key": key, "path": path, "name": os.path.basename(path), "sockets": [], "plugs": [], "bones": [],
            "dup_bones": [], "skinned": False, "shapes": 0, "tris": 0, "size": [0.0, 0.0, 0.0], "materials": [], "error": None}
    try:
        nif = nif or nr.NifFile(path, geometry=False)
    except Exception as e:
        info["error"] = str(e)
        return info, None
    info["sockets"] = [cp["name"] for cp in nif.connect_parents]
    info["socket_t"] = {cp["name"][2:]: [round(x, 3) for x in cp["t"]] for cp in nif.connect_parents}
    info["plugs"] = list(nif.connect_children)
    seen = {}
    for node, _parent in nif.hierarchy():
        if node.name in DRIVEN:
            seen[node.name] = seen.get(node.name, 0) + 1
    info["bones"] = sorted(seen)
    info["dup_bones"] = sorted(b for b, n in seen.items() if n > 1)
    lo, hi = [1e9] * 3, [-1e9] * 3
    mats = []
    for sh in nif.shapes():
        info["shapes"] += 1
        info["tris"] += getattr(sh, "num_tris", len(sh.triangles))
        if sh.skin_ref >= 0:
            info["skinned"] = True
        try:
            # The shape's bounding sphere (center, radius) in the file's root space.
            w = nif.world(sh)
            c = w.apply(sh.bound[:3])
            rad = sh.bound[3] * w.s
            for i in range(3):
                lo[i] = min(lo[i], c[i] - rad)
                hi[i] = max(hi[i], c[i] + rad)
        except Exception:
            pass
        m = nif.shader_info(sh).get("material") or ""
        if m and m not in mats:
            mats.append(m)
    if info["shapes"]:
        info["size"] = [round(hi[i] - lo[i], 3) for i in range(3)]
        info["bounds"] = [[round(x, 3) for x in lo], [round(x, 3) for x in hi]]
    info["materials"] = mats
    return info, nif


def _tick(stage, count=None):
    from . import weapon_assembly as wa
    wa.tick(stage, count)


def scan_folder(folder, mod_root=None, recursive=True):
    """[file info] for every .nif under folder (recursively)."""
    mod_root = mod_root if mod_root is not None else mod_root_of(folder)
    out = []
    for dirpath, dirs, files in os.walk(folder):
        dirs.sort()
        for f in sorted(files):
            if f.lower().endswith(".nif"):
                p = os.path.join(dirpath, f)
                info, _nif = scan_file(p, data_path(p, mod_root))
                out.append(info)
                _tick("Reading NIF files", len(out))
        if not recursive:
            break
    return out


# --------------------------------------------------------------------------- classification

def classify(files):
    """Give each file a role, a confidence (0..1) and a reason. Changes the dicts in place."""
    stems = {os.path.splitext(f["name"])[0].lower(): f for f in files}
    for f in files:
        stem = os.path.splitext(f["name"])[0].lower()
        f["first_person_of"] = None
        if f["error"]:
            f.update(role="unknown", confidence=0.1, reason="cannot read: %s" % f["error"])
        elif is_first_person_name(stem) and stems.get(base_of_first_person(stem)):
            # Only a sibling of a file without the suffix is a first person variant. A mod that names
            # every file _1 has no third person files: those are ordinary files, classified below.
            base = stems[base_of_first_person(stem)]
            f["first_person_of"] = base["key"]
            f.update(role="first_person", confidence=0.95, reason="first person model of %s (name ends in _1 or _1st)" % base["name"])
        elif f["shapes"] == 0:
            f.update(role="dummy", confidence=0.8, reason="no shapes in the file")
        elif f["plugs"] and all(t.lower() in RECEIVER_PLUGS for t in tails(f["plugs"])) and (f["sockets"] or f["bones"]):
            f.update(role="receiver", confidence=0.9 if f["bones"] else 0.75,
                     reason="plugs only into a Receiver socket (the game's dummy receiver) and offers %d sockets%s"
                     % (len(f["sockets"]), ", has weapon bone nodes" if f["bones"] else ""))
        elif f["plugs"]:
            f.update(role="part", confidence=0.9, reason="plugs into %s" % ", ".join(p[2:] for p in f["plugs"]))
        elif AMMO_RE.search(stem) and not f["sockets"]:
            f.update(role="ammo", confidence=0.75, reason="the name says ammo, casing or projectile and it has no connect points")
        elif f["sockets"] and f["bones"]:
            f.update(role="receiver", confidence=0.95,
                     reason="offers %d sockets, plugs into none, has weapon bone nodes (%s)" % (len(f["sockets"]), ", ".join(f["bones"][:4])))
        elif f["sockets"]:
            f.update(role="receiver", confidence=0.7, reason="offers %d sockets and plugs into none, but has no weapon bone nodes" % len(f["sockets"]))
        elif WORLD_RE.search(stem):
            f.update(role="world", confidence=0.6, reason="the name says world, static, ground, lod or display, no connect points")
        elif f["bones"]:
            f.update(role="receiver", confidence=0.65, reason="has weapon bone nodes but no connect points")
        else:
            f.update(role="unknown", confidence=0.3, reason="no connect points and no weapon bone nodes")
    # A part that offers sockets but whose plugs match no socket of any file here is the root of a
    # weapon (melee hilts plug into the game's dummy weapon object).
    offered = {t for f in files for t in tails(f["sockets"])}
    for f in files:
        if f["role"] == "part" and f["sockets"] and not (set(tails(f["plugs"])) & offered):
            f.update(role="receiver", confidence=0.7,
                     reason="offers %d sockets; its plug %s matches no socket in the folder, so it is the root"
                     % (len(f["sockets"]), ", ".join(tails(f["plugs"]))))
    # Standalone meshes (no connect points) are single-mesh weapons: grenades, mines, plain melee.
    # In a folder that has a gun receiver (sockets and weapon bone nodes) they are left unknown:
    # there they are mostly accessories or statics.
    gun_folder = any(f["role"] == "receiver" and f["confidence"] >= 0.9 for f in files)
    for f in files:
        stem = os.path.splitext(f["name"])[0].lower()
        if f["role"] != "unknown" or not f["shapes"]:
            continue
        if EFFECT_RE.search(stem):
            f.update(role="world", confidence=0.6, reason="the name says explosion, effect or trail: not a weapon")
        elif gun_folder:
            f["reason"] += "; the folder has a gun receiver, so it is not taken as a weapon of its own"
        elif f["tris"] >= 60:
            f.update(role="receiver", confidence=0.45,
                     reason="a mesh without connect points: a single-mesh weapon (grenade, mine, plain melee) or a static model")
    return files


# --------------------------------------------------------------------------- socket graph and defaults

def tails(names):
    return [n[2:] for n in names]


def socket_graph(receiver, files):
    """{"sockets": {tail: [part keys]}, "reached": [part keys], "order": [tails in discovery order]}
    for the parts that can hang on this receiver (directly or through other parts)."""
    by_key = {f["key"]: f for f in files}
    rec = by_key[receiver]
    available = list(dict.fromkeys(tails(rec["sockets"])))
    reached, groups = [], {}
    parts = [f for f in files if f["role"] == "part" and not f.get("excluded")]
    changed = True
    while changed:
        changed = False
        for p in parts:
            hits = [t for t in tails(p["plugs"]) if t in available]
            if not hits:
                continue
            for t in hits:
                if p["key"] not in groups.setdefault(t, []):
                    groups[t].append(p["key"])
            if p["key"] not in reached:
                reached.append(p["key"])
                for t in tails(p["sockets"]):
                    if t not in available:
                        available.append(t)
                        changed = True
    for t in groups:
        groups[t].sort(key=lambda k: os.path.basename(k).lower())
    order = [t for t in available if t in groups]
    return {"sockets": groups, "reached": reached, "order": order, "available": available}


def rank(key, socket):
    s = os.path.splitext(os.path.basename(key))[0].lower()
    kw = next((i for i, k in enumerate(RANK_WORDS) if k in s), 99)
    if socket.lower() == "scope" and any(k in s for k in ("night", "reflex", "glow", "scope", "recon", "holo")):
        kw = 99
    return (kw, len(s), s)


def is_iron(key):
    s = os.path.splitext(os.path.basename(key))[0].lower()
    return ("iron" in s or s.endswith("sights") or s.endswith("sight")) and not any(
        k in s for k in ("night", "reflex", "glow", "scope", "holo", "dot", "red", "acog", "optic"))


def needed(socket):
    return socket.lower() in REQUIRED


def guess_defaults(receiver, files, graph):
    """{socket: part key} following the rule in the module text, walking sockets parts bring."""
    by_key = {f["key"]: f for f in files}
    chosen = {}
    available = list(dict.fromkeys(tails(by_key[receiver]["sockets"])))
    for _ in range(8):
        added = False
        for sock in list(available):
            if sock in chosen or sock not in graph["sockets"]:
                continue
            cands = [k for k in graph["sockets"][sock] if k not in chosen.values()]
            pick = None
            if needed(sock):
                pick = sorted(cands, key=lambda k: rank(k, sock))[0] if cands else None
            elif sock.lower() in ("scope", "sights", "sight"):
                irons = [k for k in cands if is_iron(k)]
                pick = sorted(irons, key=lambda k: rank(k, sock))[0] if irons else None
            if pick:
                chosen[sock] = pick
                added = True
                for t in tails(by_key[pick]["sockets"]):
                    if t not in available:
                        available.append(t)
        if not added:
            break
    return chosen


def guess_category(name, rec, files, plugin_info=None, defaults=None):
    """(category, reason)."""
    if plugin_info:
        kws = [k.lower() for k in plugin_info.get("keywords", [])]
        anim = plugin_info.get("anim_type") or ""
        for kw, cat in (("weapontypegrenade", "thrown"), ("weapontypemine", "thrown"), ("weapontypemelee1h", "melee"),
                        ("weapontypemelee2h", "melee"), ("weapontypeunarmed", "melee"), ("weapontypeheavygun", "heavy"),
                        ("weapontypeexplosive", "launcher"), ("weapontypeshotgun", "shotgun"), ("weapontypelaser", "energy"),
                        ("weapontypeplasma", "energy"), ("weapontypeautomatic", "automatic"), ("weapontypepistol", "pistol"),
                        ("weapontyperifle", "rifle")):
            if kw in kws:
                return cat, "plugin keyword %s" % kw
        if anim in ("Grenade", "Mine"):
            return "thrown", "plugin animation type %s" % anim
        if anim and anim != "Gun":
            return "melee", "plugin animation type %s" % anim
    for n in [x.lower() for x in (name if isinstance(name, (list, tuple)) else [name or ""])]:
        for words, cat in NAME_WORDS:
            hit = next((w for w in words if w in n), None)
            if hit:
                return cat, "the name contains %s" % hit
    socks = set(t.lower() for t in tails(rec["sockets"]))
    gun_bones = set(rec.get("bones") or []) & {"WeaponTrigger", "WeaponMagazine", "WeaponBolt"}
    if (not socks or socks <= {"meleemod", "hilt"}) and not gun_bones:
        return "melee", "no gun sockets and no trigger, magazine or bolt nodes"
    length = assembled_length(rec, files, defaults or {})
    if length and length < PISTOL_LENGTH:
        return "pistol", "the default assembly is about %.0f units long" % length
    return "rifle", "the default assembly is about %.0f units long" % length


PISTOL_LENGTH = 40.0
# Words in a weapon's file or folder name, checked in this order. General gun vocabulary.
NAME_WORDS = ((("grenade", "mine", "molotov", "flashbang", "bomb"), "thrown"),
              (("launcher", "rpg", "fatman", "bazooka"), "launcher"),
              (("minigun", "gatling", "flamer", "flamethrower", "junkjet", "cryolator", "broadsider", "harpoon", "lmg",
                "rpd", "m60", "m249", "cannon"), "heavy"),
              (("laser", "plasma", "gamma", "alien", "blaster", "tesla", "lightning", "zapper", "institute", "gauss"), "energy"),
              (("shotgun", "shot gun", "12ga", "triple", "sawnoff", "sawed"), "shotgun"),
              (("smg", "submachine", "tgun", "tommy", "ppsh", "mp5", "mp7", "uzi", "vector", "assault", "automatic", "machinegun",
                "hmar", "handmade", "stg44", "ak74", "ak47", "aks74"), "automatic"),
              (("pistol", "revolver", "handgun", "glock", "deagle", "1911", "mp443", "deliverer", "sidearm", "flaregun", "44"), "pistol"),
              (("rifle", "sniper", "carbine", "musket", "kar98", "m14", "svu", "dmr", "levergun", "syringer"), "rifle"),
              (("knife", "sword", "blade", "axe", "bat", "hammer", "machete", "club", "baton", "pipe wrench", "wrench", "cane", "pin",
                "cue", "hook", "board", "fist", "glove", "knuckle", "gauntlet", "sledge", "ripper", "shishkebab", "spear", "whacker"),
               "melee"))


def assembled_length(rec, files, defaults):
    """Rough length (NIF Y, the barrel axis) of the receiver with its default parts on their sockets
    (part bounds moved by the socket translation, rotations ignored)."""
    by_key = {f["key"]: f for f in files}
    b = rec.get("bounds")
    if not b:
        return max(rec.get("size") or [0])
    lo, hi = b[0][1], b[1][1]
    st = dict(rec.get("socket_t") or {})
    pending = dict(defaults)
    for _ in range(4):
        for sock, key in list(pending.items()):
            part = by_key.get(key)
            if not part or sock not in st or not part.get("bounds"):
                continue
            y = st[sock][1]
            lo = min(lo, y + part["bounds"][0][1])
            hi = max(hi, y + part["bounds"][1][1])
            for s2, t2 in (part.get("socket_t") or {}).items():
                st.setdefault(s2, [st[sock][0] + t2[0], y + t2[1], st[sock][2] + t2[2]])
            pending.pop(sock)
    return hi - lo


def first_person_map(files):
    return {f["first_person_of"]: f["key"] for f in files if f["role"] == "first_person" and f.get("first_person_of")}


def make_proposal(receiver, files, folder, mod_root, plugins=(), name=None):
    """A reviewable proposal for one receiver (no plugin data). The proposal has its own copy of the files."""
    files = json.loads(json.dumps(files))
    by_key = {f["key"]: f for f in files}
    rec = by_key[receiver]
    graph = socket_graph(receiver, files)
    defaults = guess_defaults(receiver, files, graph)
    stem = os.path.splitext(rec["name"])[0]
    folder_name = os.path.basename(os.path.normpath(os.path.dirname(rec["path"])))
    nm = name or nice_name(folder_name if stem.lower().startswith(("receiver", "reciever")) else stem)
    cat, why = guess_category([stem, nm, folder_name], rec, files, defaults=defaults)
    fp = first_person_map(files)
    p = {"name": nm, "category": cat, "category_reason": why, "source_folder": folder, "mod_root": mod_root,
         "mod_folders": [mod_root] if mod_root else [], "plugins": list(plugins), "source": "nif",
         "files": files, "receiver": receiver, "receiver_1st": fp.get(receiver),
         "sockets": [{"name": t, "candidates": graph["sockets"][t], "default": defaults.get(t), "required": needed(t), "names": {}}
                     for t in graph["order"]],
         "default_parts": defaults, "reached": graph["reached"], "available_sockets": graph["available"],
         "pose": {"source": "nif", "clip": "", "frame": 0, "store_grip": False}, "plugin_weapon": None}
    p["warnings"] = warnings(p)
    p["confidence"] = proposal_confidence(p)
    return p


def nice_name(stem):
    s = re.sub(r"[_\-]+", " ", stem).strip()
    s = re.sub(r"(?i)\b(receiver|reciever)\b", "", s).strip()
    return s[:1].upper() + s[1:] if s else stem


def proposal_confidence(p):
    by_key = {f["key"]: f for f in p["files"]}
    rec = by_key.get(p["receiver"])
    c = rec["confidence"] if rec else 0.0
    if p["source"] == "plugin":
        c = max(c, 0.95)
    hard = [w for w in p["warnings"] if w["level"] == "problem"]
    c -= 0.15 * len(hard)
    return round(max(0.0, min(1.0, c)), 2)


def warnings(p):
    """Problems the builder can see: [{"level": "problem" or "note", "text"}]."""
    out = []
    by_key = {f["key"]: f for f in p["files"]}
    receivers = [f for f in p["files"] if f["role"] == "receiver" and not f.get("excluded")]
    if len(receivers) > 1:
        out.append({"level": "note", "text": "%d receivers in the folder: %s. Each gets its own proposal; pick one here."
                    % (len(receivers), ", ".join(f["name"] for f in receivers[:5]))})
    reached = set(p.get("reached") or [])
    for f in p["files"]:
        if f["role"] == "part" and not f.get("excluded") and f["key"] not in reached:
            out.append({"level": "note", "text": "%s plugs into %s, which no part of this weapon offers" % (f["name"], ", ".join(tails(f["plugs"])))})
    rec = by_key.get(p["receiver"])
    if rec is None:
        out.append({"level": "problem", "text": "no receiver"})
        return out
    if not p.get("receiver_1st"):
        out.append({"level": "note", "text": "%s has no first person model (_1 or _1st): first person uses the same mesh" % rec["name"]})
    used = [p["receiver"]] + [k for k in p["default_parts"].values() if k]
    for k in used:
        f = by_key.get(k)
        if not f:
            continue
        if f["dup_bones"]:
            out.append({"level": "note", "text": "%s has more than one node named %s: only the first in depth-first order is driven"
                        % (f["name"], ", ".join(f["dup_bones"]))})
        if f["skinned"]:
            out.append({"level": "note", "text": "%s has skinned shapes: shown rigid at the file's rest pose" % f["name"]})
        for m in f.get("missing") or []:
            out.append({"level": "problem", "text": "%s: material or texture not found: %s" % (f["name"], m)})
    for s in p["sockets"]:
        if s["required"] and not p["default_parts"].get(s["name"]) and s["candidates"]:
            out.append({"level": "note", "text": "socket %s has parts but none is chosen" % s["name"]})
    return out


def check_materials(files, mod_folders, lib=None):
    """Fill f["missing"] with material and texture paths that cannot be found (mod folder first, then the game)."""
    from . import materials as mt
    lib = lib or mt.asset_library(mod_folders)
    for f in files:
        f["missing"] = []
        if f["role"] not in ("receiver", "part", "first_person") or f.get("error"):
            continue
        try:
            nif = nr.NifFile(f["path"], geometry=False)
        except Exception:
            continue
        for sh in nif.shapes():
            spec = mt.shape_material(nif, sh, lib)
            for m in spec["missing"]:
                if m not in f["missing"]:
                    f["missing"].append(m)
    return files


# --------------------------------------------------------------------------- plugins

_LO_CACHE = {}


def game_data_folders():
    from . import weapon_assembly as wa
    return wa._game_data_folders()


def load_plugins(plugin_paths, mod_root=None):
    """A plugin_reader.LoadOrder with the plugins' masters first. Masters are looked up in the
    game's Data folder, the mod folder and the other folders beside it (a mod manager's mods folder)."""
    from . import plugin_reader as pr
    folders = list(game_data_folders())
    for p in plugin_paths:
        folders.append(os.path.dirname(p))
    if mod_root:
        folders.append(mod_root)
        parent = os.path.dirname(os.path.normpath(mod_root))
        try:
            folders += [os.path.join(parent, d) for d in sorted(os.listdir(parent)) if os.path.isdir(os.path.join(parent, d))]
        except OSError:
            pass
    order, missing = pr.load_order_for(plugin_paths, folders)
    key = tuple((os.path.normcase(p), os.path.getmtime(p)) for p in order)
    if key not in _LO_CACHE:
        if len(_LO_CACHE) > 4:
            _LO_CACHE.clear()
        strings = []
        for d in game_data_folders():
            strings += [os.path.join(d, a) for a in ("Fallout4 - Interface.ba2", "DLCRobot - Main.ba2", "DLCCoast - Main.ba2",
                                                     "DLCNukaWorld - Main.ba2", "DLCworkshop01 - Main.ba2",
                                                     "DLCworkshop02 - Main.ba2", "DLCworkshop03 - Main.ba2")]
        lo = pr.LoadOrder(order, strings_sources=[s for s in strings if os.path.isfile(s)])
        _LO_CACHE[key] = lo
    lo = _LO_CACHE[key]
    lo.missing_masters = missing
    lo.own = [os.path.basename(p).lower() for p in plugin_paths]
    return lo


def receiver_of(setup, nif_of=None):
    """The receiver model of a weapon setup: its default receiver mod's model; else (with nif_of)
    the first default mod model that looks like a receiver in its NIF (sockets, weapon bone nodes,
    no plug but Receiver: some mods swap the whole gun through a "skin" mod); else the model most of
    its receiver mods use; else the WEAP model."""
    for m in setup["default_mods"]:
        if m["attach_point"].lower() in ("ap_gun_receiver", "ap_receiver") and m["model"]:
            return m["model"]
    if nif_of is not None:
        for m in setup["default_mods"]:
            if not m["model"]:
                continue
            try:
                n = nif_of(m["model"])
            except Exception:
                continue
            plugs = [t.lower() for t in tails(n.connect_children)]
            if n.connect_parents and all(p in RECEIVER_PLUGS for p in plugs) and any(x.name in DRIVEN for x in n.nodes()):
                return m["model"]
    # No receiver model in the default setup: the model most receiver mods of the weapon use.
    counts = {}
    for m in receiver_mods(setup):
        if m["model"]:
            counts[m["model"]] = counts.get(m["model"], 0) + 1
    if counts:
        return max(sorted(counts), key=lambda k: counts[k])
    return setup["weapon"]["model"]


def receiver_mods(setup):
    return [m for ap, mods in setup["mods"].items() if ap.lower() in ("ap_gun_receiver", "ap_receiver") for m in mods]


def plugin_setups(lo, only_own=True, nif_of=None):
    """[setup] for the WEAP records of the load order (only those of the plugins given, by default)."""
    idx = lo.mod_index()
    out = []
    for rec in lo.weapons():
        if only_own and rec.plugin.lname not in lo.own:
            continue
        s = lo.weapon_setup(rec, idx)
        s["receiver"] = receiver_of(s, nif_of)
        out.append(s)
    return out


def part_socket(lib_nif, model):
    """The socket tails a part model plugs into (from its NIF), or []."""
    try:
        return tails(lib_nif(model).connect_children)
    except Exception:
        return []


def setup_to_parts(setup, nif_of, receiver):
    """From a plugin setup: (defaults {socket: model}, candidates {socket: [models]}, names {model: OMOD name},
    unplaced [model]). Receiver mods and mods without a model are left out."""
    defaults, cands, names, unplaced = {}, {}, {}, []
    rec_aps = ("ap_gun_receiver", "ap_receiver")
    for ap, mods in setup["mods"].items():
        for m in mods:
            if not m["model"] or ap.lower() in rec_aps or m["model"] == receiver:
                continue
            names.setdefault(m["model"], m["name"] or m["edid"])
            for t in part_socket(nif_of, m["model"])[:1]:
                if m["model"] not in cands.setdefault(t, []):
                    cands[t].append(m["model"])
    for m in setup["default_mods"]:
        if not m["model"] or m["attach_point"].lower() in rec_aps or m["model"] == receiver:
            continue
        names.setdefault(m["model"], m["name"] or m["edid"])
        ts = part_socket(nif_of, m["model"])
        if not ts:
            unplaced.append(m["model"])
            continue
        if ts[0] in defaults:
            continue                          # the first mod for a socket wins
        defaults[ts[0]] = m["model"]
        if m["model"] not in cands.setdefault(ts[0], []):
            cands[ts[0]].append(m["model"])
    return defaults, cands, names, unplaced


def receiver_slot(setup, lib):
    """When the plugin gives the weapon several receiver meshes (receiver mods with different models) that plug into
    the weapon's own model (the game's dummy receiver): (root model, socket name, [receiver models], {model: mod
    name}), so the receiver becomes a slot like any other. None when there is one receiver mesh or they do not plug
    into the weapon's model."""
    models, names = [], {}
    for m in receiver_mods(setup):
        if m["model"] and m["model"] not in models:
            models.append(m["model"])
            names[m["model"]] = m["name"] or m["edid"]
    root = setup["weapon"].get("model") or ""
    if len(models) < 2 or not root or root in models:
        return None
    try:
        offered = [c["name"][2:] if isinstance(c, dict) else c[2:] for c in lib.nif(root).connect_parents]
    except Exception:
        return None
    fits = {m: [t for t in part_socket(lib.nif, m) if t in offered] for m in models}
    first = setup["receiver"] if fits.get(setup["receiver"]) else next((m for m in models if fits[m]), None)
    if first is None:
        return None
    tail = fits[first][0]
    keep = [m for m in models if tail in fits[m]]
    if len(keep) < 2:
        return None
    return root, tail, keep, names


def apply_plugin(p, setup, lib, plugin_receivers_only=True):
    """Replace a proposal's guesses with a plugin setup (in place). Files of the folder named by the
    plugin get roles from it; parts outside the folder (vanilla parts) join the candidates.

    A weapon with several receiver meshes in the plugin (receiver_slot) is built on the weapon's own model, with the
    receiver as the slot "Receiver": it can then be swapped like a barrel. plugin_receivers_only (default) leaves the
    folder's other receiver-like NIFs (backups, test files) out of the weapon; off, they join that slot's choices."""
    by_key = {f["key"]: f for f in p["files"]}
    receiver = setup["receiver"]
    defaults, cands, names, unplaced = setup_to_parts(setup, lib.nif, receiver)
    w = setup["weapon"]
    slot = receiver_slot(setup, lib)
    plugin_receivers = set(m["model"] for m in receiver_mods(setup) if m["model"]) | {receiver}
    others = [f for f in p["files"] if f["role"] == "receiver" and f["key"] not in plugin_receivers]
    real_receiver = receiver
    if slot:
        root, tail, rec_models, rec_names = slot
        extra = [] if plugin_receivers_only else [f["key"] for f in others if tail in tails(f["plugs"])]
        cands = dict({tail: rec_models + extra}, **cands)
        defaults = dict({tail: receiver}, **defaults)
        names.update(rec_names)
        for k in rec_models + extra:
            if k in by_key:
                by_key[k].update(role="part", confidence=1.0 if k in rec_names else by_key[k]["confidence"],
                                 reason=("receiver mod %s of the plugin, a choice of the %s slot" % (rec_names[k], tail)) if k in rec_names
                                 else "receiver-like file the plugin does not name, a choice of the %s slot" % tail)
        if root not in by_key:
            where = lib.locate(root)
            info, _n = scan_file(where[1] if where and where[0] == "file" else "%s|%s" % (where[1] if where else "", root), root, nif=lib.nif(root))
            info.update(role="dummy", confidence=1.0, reason="model of %s in %s: the receiver mods plug into it" % (w["edid"], w["plugin"]),
                        first_person_of=None, missing=[])
            p["files"].append(info)
            by_key[root] = info
        receiver = root
        p["receiver_slot"] = tail
    for f in others:
        if plugin_receivers_only and f["role"] == "receiver":
            f["excluded"] = True
            f["reason"] = "left out: no weapon or receiver mod of the plugin names it. " + (f.get("reason") or "")
    if receiver in by_key and not slot:
        by_key[receiver].update(role="receiver", confidence=1.0, reason="receiver model of %s in %s" % (w["edid"], w["plugin"]))
    for model in names:
        if model in by_key and by_key[model]["role"] not in ("receiver",):
            by_key[model].update(role="part", confidence=1.0, reason="model of the mod %s in the plugin" % names[model])
    p["receiver"] = receiver
    p["source"] = "plugin"
    p["name"] = w["name"] or w["edid"] or p["name"]
    fp = first_person_map(p["files"])
    p["receiver_1st"] = w.get("model_1st") or fp.get(receiver)
    if p["receiver_1st"] == receiver:
        p["receiver_1st"] = None
    order = [s["name"] for s in p["sockets"]]
    for t in cands:
        if t not in order:
            order.append(t)
    if slot:
        order = [slot[1]] + [t for t in order if t != slot[1]]     # the receiver first: every other part hangs on it
    sockets = []
    for t in order:
        old = next((s for s in p["sockets"] if s["name"] == t), None)
        c = list(cands.get(t, []))
        for k in (old["candidates"] if old else []):
            if k not in c:
                c.append(k)
        sockets.append({"name": t, "candidates": c, "default": defaults.get(t), "required": t in defaults,
                        "names": {k: names[k] for k in c if k in names}})
    p["sockets"] = sockets
    p["default_parts"] = dict(defaults)
    p["plugin_weapon"] = {"edid": w["edid"], "name": w["name"], "plugin": w["plugin"], "template": setup.get("default_template", ""),
                          "default_template_random": setup.get("default_random", False),
                          "anim_type": w["anim_type"], "keywords": [k for k in w["keywords"] if k.lower().startswith(("weapontype", "ma_"))],
                          "unplaced_default_mods": unplaced}
    cat, why = guess_category(p["name"], by_key.get(real_receiver) or {"sockets": [], "size": [0, 0, 0]}, p["files"], w, defaults)
    p["category"], p["category_reason"] = cat, why
    p["warnings"] = warnings(p)
    for u in unplaced:
        p["warnings"].append({"level": "note", "text": "default mod model %s plugs into no socket" % u})
    p["confidence"] = proposal_confidence(p)
    return p


# --------------------------------------------------------------------------- analysis

def analyse(folder, plugins=(), mod_root=None, check_textures=True, log=None, plugin_receivers_only=True):
    """Scan a folder of NIFs and propose one weapon per receiver (or per plugin weapon).
    Returns {"folder", "mod_root", "files", "proposals", "plugin_report", "seconds"}."""
    from . import weapon_assembly as wa
    log = log or (lambda m: None)
    t0 = time.time()
    folder = os.path.normpath(folder)
    given = mod_root
    mod_root, changed = resolve_mod_root(folder, mod_root)
    if changed:
        log("Mod folder: %s is not the folder that holds Meshes. Using %s." % (given, mod_root))
    files = classify(scan_folder(folder, mod_root))
    mod_folders = [mod_root] if mod_root else []
    if check_textures:
        check_materials(files, mod_folders)
    proposals = []
    for f in files:
        if f["role"] == "receiver":
            proposals.append(make_proposal(f["key"], files, folder, mod_root, plugins))
    plugin_report = None
    if plugins:
        _tick("Reading the plugin")
        lo = load_plugins(list(plugins), mod_root)
        lib = wa.library(extra=mod_folders)
        setups = plugin_setups(lo, only_own=True, nif_of=lib.nif)
        keys = {f["key"] for f in files}
        matched = [s for s in setups if s["receiver"] in keys]
        # A receiver the plugin names that is not loose in the folder but in the mod (its archives, another
        # folder of the mod): read it from there and add it to the files.
        for s in setups:
            if s in matched or not s["receiver"] or s["receiver"] in keys:
                continue
            where = lib.locate(s["receiver"])
            in_mod = where is not None and mod_root and os.path.normcase(where[1]).startswith(os.path.normcase(mod_root))
            if in_mod:
                info, _n = scan_file(where[1] if where[0] == "file" else "%s|%s" % (where[1], s["receiver"]), s["receiver"],
                                     nif=lib.nif(s["receiver"]))
                info.update(role="receiver", confidence=1.0, reason="receiver model of %s, read from %s" % (s["weapon"]["edid"], where[1]),
                            first_person_of=None, missing=[])
                files.append(info)
                keys.add(s["receiver"])
                matched.append(s)
        if not matched:
            # A replacer mod: the plugin may be a master (Fallout4.esm) whose weapons use these files.
            setups = plugin_setups(lo, only_own=False, nif_of=lib.nif)
            matched = [s for s in setups if s["receiver"] in keys]
        if not matched:
            log("The plugin's weapons use none of the NIF files of this folder, so the list below is a guess per receiver-like "
                "file. Check that the NIF folder is inside the mod the plugin belongs to.")
        plugin_report = {"plugins": [os.path.basename(x) for x in plugins], "load_order": [pl.name for pl in lo.plugins],
                         "missing_masters": lo.missing_masters, "weapons_in_plugins": len(setups), "weapons_matching_folder": len(matched)}
        seen = set()
        by_receiver = {p["receiver"]: p for p in proposals}
        plugin_props = []
        for s in matched:
            d, c, n, u = setup_to_parts(s, lib.nif, s["receiver"])
            sig = (s["receiver"], tuple(sorted(d.items())))
            if sig in seen:
                continue
            seen.add(sig)
            base = by_receiver.get(s["receiver"]) or make_proposal(s["receiver"], files, folder, mod_root, plugins)
            q = json.loads(json.dumps(base))
            q["guess"] = {"receiver": base["receiver"], "default_parts": dict(base["default_parts"]),
                          "sockets": {x["name"]: list(x["candidates"]) for x in base["sockets"]}}
            plugin_props.append(apply_plugin(q, s, lib, plugin_receivers_only))
        if plugin_props:
            # The plugin says which weapons there are. Other receiver-like NIFs of the folder (alternate receivers,
            # backups, test files) are parts or leftovers, not weapons of their own: they are not proposed.
            covered = {q["receiver"] for q in plugin_props}
            for q in plugin_props:
                covered.update(k for s in q["sockets"] if s["name"] == q.get("receiver_slot") for k in s["candidates"])
                covered.update(v for v in (q.get("guess") or {}).get("receiver") and [q["guess"]["receiver"]] or [])
            left_out = [p["receiver"] for p in proposals if p["receiver"] not in covered]
            proposals = plugin_props
            plugin_report["receivers_not_proposed"] = left_out
            if left_out:
                log("The plugin names %d %s. %d other receiver-like NIF files in the folder are not listed as weapons (remove the "
                    "plugin from the list to see a guess for each)." % (len(plugin_props), "weapon" if len(plugin_props) == 1 else "weapons",
                                                                         len(left_out)))
    for i, p in enumerate(proposals):
        p["index"] = i
    log("Scanned %d files, %d %s proposed in %.1f s." % (len(files), len(proposals), "weapon" if len(proposals) == 1 else "weapons",
                                                         time.time() - t0))
    return {"folder": folder, "mod_root": mod_root, "files": files, "proposals": proposals, "plugin_report": plugin_report,
            "seconds": round(time.time() - t0, 2)}


def refresh(p):
    """Recompute a proposal's socket graph, warnings and confidence after the user changed roles,
    exclusions or the receiver. Chosen parts that still fit are kept."""
    if p["source"] == "plugin":
        graph = socket_graph(p["receiver"], p["files"])
        for s in p["sockets"]:
            for k in graph["sockets"].get(s["name"], []):
                if k not in s["candidates"]:
                    s["candidates"].append(k)
        excluded = {f["key"] for f in p["files"] if f.get("excluded")}
        for s in p["sockets"]:
            s["candidates"] = [k for k in s["candidates"] if k not in excluded]
        p["default_parts"] = {k: v for k, v in p["default_parts"].items() if v and v not in excluded}
        p["reached"] = graph["reached"]
    else:
        old = dict(p["default_parts"])
        graph = socket_graph(p["receiver"], p["files"])
        guess = guess_defaults(p["receiver"], p["files"], graph)
        keep = {s: k for s, k in old.items() if k and k in graph["sockets"].get(s, [])}
        guess.update(keep)
        for s, k in old.items():
            if not k:
                guess[s] = ""                 # emptied by hand: stays empty
        p["default_parts"] = guess
        p["sockets"] = [{"name": t, "candidates": graph["sockets"][t], "default": guess.get(t), "required": needed(t), "names": {}}
                        for t in graph["order"]]
        p["reached"] = graph["reached"]
        p["available_sockets"] = graph["available"]
    p["receiver_1st"] = p.get("receiver_1st") if p.get("receiver_1st") else first_person_map(p["files"]).get(p["receiver"])
    p["warnings"] = warnings(p)
    p["confidence"] = proposal_confidence(p)
    return p


def set_role(p, key, role):
    for f in p["files"]:
        if f["key"] == key:
            f.update(role=role, confidence=1.0, reason="set by hand")
    return refresh(p)


def set_receiver(p, key):
    for f in p["files"]:
        if f["key"] == key:
            f.update(role="receiver", confidence=1.0, reason="picked by hand")
    p["receiver"] = key
    p["receiver_1st"] = None
    p["default_parts"] = {}
    return refresh(p)


def exclude(p, key, excluded=True):
    for f in p["files"]:
        if f["key"] == key:
            f["excluded"] = bool(excluded)
    return refresh(p)


def assign(p, socket, key):
    """Put a part on a socket by hand ("" or None leaves the socket empty)."""
    s = next((x for x in p["sockets"] if x["name"] == socket), None)
    if s is None:
        s = {"name": socket, "candidates": [], "default": None, "required": False, "names": {}}
        p["sockets"].append(s)
    if key and key not in s["candidates"]:
        s["candidates"].append(key)
    p["default_parts"][socket] = key or ""
    s["default"] = key or None
    p["warnings"] = warnings(p)
    return p


# --------------------------------------------------------------------------- entries

def _tf_json(t):
    return {"t": [round(x, 5) for x in t.t], "q_wxyz": [round(x, 6) for x in t.quat_wxyz()], "s": round(t.s, 6)}


def bone_nodes(asm):
    out = {}
    for bone, node in sorted(asm.driven().items()):
        if bone == "Weapon":
            continue
        out[bone] = {"local": _tf_json(node.local), "parent": node.parent.name if node.parent else None,
                     "file": node.source, "toRoot": _tf_json(node.world())}
    return out


def build_entry(p, entry_id=None):
    """A catalogue-format entry from a proposal (the user library adds id and thumbnail)."""
    from . import weapon_assembly as wa
    lib = wa.library(extra=p.get("mod_folders") or [])
    sockets = []
    for s in p["sockets"]:
        if not s["candidates"]:
            continue
        sockets.append({"name": s["name"], "required": bool(p["default_parts"].get(s["name"])), "candidates": list(s["candidates"]),
                        "default": p["default_parts"].get(s["name"]) or None, "names": s.get("names") or {}})
    defaults = {k: v for k, v in p["default_parts"].items() if v}
    order = [s["name"] for s in sockets]
    ordered = [defaults[k] for k in order if k in defaults] + [v for k, v in defaults.items() if k not in order]
    asm3 = wa.assemble(lib, p["receiver"], ordered)
    rec1 = p.get("receiver_1st") or p["receiver"]
    asm1 = wa.assemble(lib, rec1, ordered, first_person=True)
    res = {}
    for view, asm in (("3rd", asm3), ("1st", asm1)):
        r = asm.report
        res[view] = {"attached": len(r["attached"]), "skipped": r["skipped"], "remaps": [x["node"] for x in r["remaps"]],
                     "warnings": r["warnings"], "skinned": r["skinned"], "nodes": sum(1 for _ in asm.root.walk()),
                     "shapes": sum(len(n.shapes) for n in asm.root.walk())}
    presets = {}
    pose = p.get("pose") or {}
    if pose.get("source") == "clip" and pose.get("clip"):
        presets = dict(pose.get("presets") or {})
    entry = {"id": entry_id or p.get("entry_id") or "", "name": p["name"], "category": p["category"],
             "source": "User" + (" (%s)" % p["plugin_weapon"]["plugin"] if p.get("plugin_weapon") else ""),
             "receiver": p["receiver"], "receiver_1st": p.get("receiver_1st"), "thumbnail": p.get("thumbnail") or "",
             "sockets": sockets, "default_parts": defaults, "default_rule": "plugin" if p["source"] == "plugin" else "builder guess",
             "default_notes": [w["text"] for w in p["warnings"]][:20], "bone_nodes": {"3rd": bone_nodes(asm3), "1st": bone_nodes(asm1)},
             "assembly": res, "all_sockets_resolved": not res["3rd"]["skipped"] and res["3rd"]["attached"] == len(defaults),
             "skinned": bool(res["3rd"]["skinned"]), "presets": presets,
             "status": "clip pose from the mod" if presets else "from NIF only", "shapes_3rd": res["3rd"]["shapes"],
             "user": True, "source_folder": p["source_folder"], "mod_folders": p.get("mod_folders") or [],
             "plugins": p.get("plugins") or [], "plugin_weapon": p.get("plugin_weapon"),
             "control_offset": [float(v) for v in (p.get("control_offset") or (0.0, 0.0, 0.0))][:3],
             "control_scale": float(p.get("control_scale") or 1.0),
             "review": review_of(p)}
    if entry["skinned"]:
        entry["skinned_note"] = "Skinned to its own NIF bones, which no weapon bone drives. Shown rigid at the file's rest pose."
    return entry


def review_of(p):
    """The decisions a user can change, stored with the entry so it can be reopened."""
    return {"roles": {f["key"]: f["role"] for f in p["files"]}, "excluded": [f["key"] for f in p["files"] if f.get("excluded")],
            "receiver": p["receiver"], "receiver_1st": p.get("receiver_1st"), "default_parts": dict(p["default_parts"]),
            "category": p["category"], "name": p["name"], "pose": p.get("pose"), "source": p["source"],
            "confidence": p.get("confidence"), "plugin_weapon": p.get("plugin_weapon")}


def reopen(entry, rescan=True, log=None):
    """A proposal from a saved user entry: the folder is scanned again and the stored decisions
    are applied where the files still exist. Returns (proposal, changes [text])."""
    rv = entry.get("review") or {}
    folder = entry.get("source_folder")
    if not folder or not os.path.isdir(folder):
        raise IOError("The weapon's source folder is missing: %s" % folder)
    res = analyse(folder, plugins=[x for x in entry.get("plugins") or [] if os.path.isfile(x)],
                  mod_root=(entry.get("mod_folders") or [None])[0], check_textures=rescan, log=log)
    props = res["proposals"]
    p = next((x for x in props if x["receiver"] == rv.get("receiver")), props[0] if props else None)
    if p is None:
        raise IOError("No weapon found in %s any more." % folder)
    keys = {f["key"] for f in p["files"]}
    changes = []
    old_keys = set((rv.get("roles") or {}).keys())
    for k in sorted(keys - old_keys):
        changes.append("new file: %s" % k)
    for k in sorted(old_keys - keys):
        changes.append("file gone: %s" % k)
    for f in p["files"]:
        if f["key"] in (rv.get("roles") or {}) and rv["roles"][f["key"]] != f["role"]:
            f.update(role=rv["roles"][f["key"]], confidence=1.0, reason="kept from the saved review")
        if f["key"] in (rv.get("excluded") or []):
            f["excluded"] = True
    if rv.get("receiver") in keys:
        p["receiver"] = rv["receiver"]
    refresh(p)
    for s, k in (rv.get("default_parts") or {}).items():
        if not k or k in keys or p["source"] == "plugin" or not os.path.isabs(k):
            if not k or any(k in x["candidates"] for x in p["sockets"]) or k in keys:
                assign(p, s, k)
            else:
                changes.append("part no longer available on %s: %s" % (s, k))
    if rv.get("receiver_1st"):
        p["receiver_1st"] = rv["receiver_1st"]
    p["name"] = entry.get("name") or p["name"]
    p["category"] = entry.get("category") or p["category"]
    p["pose"] = rv.get("pose") or p["pose"]
    if entry.get("presets"):
        p["pose"] = dict(p["pose"] or {}, presets=entry["presets"])
    p["entry_id"] = entry.get("id")
    p["thumbnail"] = entry.get("thumbnail")
    p["control_offset"] = list(entry.get("control_offset") or (0.0, 0.0, 0.0))
    p["control_scale"] = float(entry.get("control_scale") or 1.0)
    p["warnings"] = warnings(p)
    return p, changes


def clip_presets(path, frame=0, store_grip=False):
    """Seated pose presets from one of the mod's clips: {view: {"source", "bones", ...}}. Needs Maya
    (reads the clip with hkx_backend)."""
    from . import weapon_pose
    pose = weapon_pose.pose_from_clip(path, frame)
    bones = {b: v for b, v in pose["bones"].items() if b in PART_BONES_SET or (store_grip and b == "Weapon")}
    view = "1st" if pose.get("skeleton") == "1st" else "3rd"
    return {view: {"source": "%s, frame %d" % (path, frame), "bones": bones, "seat_differs_from_nif": []}}


PART_BONES_SET = {"WeaponBolt", "WeaponExtra1", "WeaponExtra2", "WeaponExtra3", "WeaponMagazine", "WeaponMagazineChild1",
                  "WeaponMagazineChild2", "WeaponMagazineChild3", "WeaponMagazineChild4", "WeaponMagazineChild5",
                  "WeaponOptics1", "WeaponOptics2", "WeaponTrigger"}


# --------------------------------------------------------------------------- comparisons (tests, reports)

def compare(guess, truth):
    """Agreement of a no-plugin guess with a reference setup. Both are {"receiver", "default_parts",
    "sockets": {socket: [parts]}}. Returns receiver, per socket group and per default agreement."""
    out = {"receiver": guess["receiver"] == truth["receiver"]}
    gs, ts = guess.get("sockets") or {}, truth.get("sockets") or {}
    common = sorted(set(gs) | set(ts))
    jac = []
    for s in common:
        a, b = set(gs.get(s, [])), set(ts.get(s, []))
        jac.append(len(a & b) / float(len(a | b) or 1))
    out["socket_group_agreement"] = round(sum(jac) / len(jac), 3) if jac else 1.0
    gd = {k: v for k, v in (guess.get("default_parts") or {}).items() if v}
    td = {k: v for k, v in (truth.get("default_parts") or {}).items() if v}
    keys = sorted(set(gd) | set(td))
    same = [k for k in keys if gd.get(k) == td.get(k)]
    out["defaults_same"] = len(same)
    out["defaults_total"] = len(keys)
    out["defaults_match"] = len(same) == len(keys)
    out["default_differences"] = {k: [gd.get(k), td.get(k)] for k in keys if gd.get(k) != td.get(k)}
    pool = {c for v in gs.values() for c in v}
    # reference defaults the guess could not pick: the part is not among the folder's candidates
    out["defaults_outside_folder"] = sorted(k for k in td if td[k] not in pool)
    return out


# --------------------------------------------------------------------------- Maya side

def preview(p, namespace=None, view="3rd", replace=True, textured=None, log=None):
    """Show a proposal: on the rig in namespace (assembled live, in its seated pose) or, when
    namespace is None, as a static weapon at the origin. Returns the display group."""
    from . import weapon_assembly as wa
    import maya.cmds as cmds
    wa._MESHES[0] = 0
    _tick("Assembling the weapon")
    entry = build_entry(p, entry_id=p.get("entry_id") or "builder_preview")
    remove_preview()
    if namespace is None:
        grp, _asm = wa.build_static(entry, view=view, name="fo4WeaponBuilderPreview", textured=textured)
        cmds.addAttr(grp, longName="fo4BuilderPreview", attributeType="bool", defaultValue=True)
        return grp
    # The seated pose is set as a library import sets it: without it the magazine, bolt, trigger and the other pieces
    # on their own bones stand where the rig's bones rest, off the weapon, and the weapon controller's sphere, which
    # is put at the middle of what shows, lands off it too. Controls that carry animation are left alone.
    rep = wa.import_weapon(entry, namespace=namespace, view=view, set_pose=True, replace=replace, log=log, textured=textured)
    cmds.addAttr(rep["group"], longName="fo4BuilderPreview", attributeType="bool", defaultValue=True)
    return rep["group"]


def remove_preview():
    from . import weapon_assembly as wa
    import maya.cmds as cmds
    n = 0
    for g in cmds.ls("fo4Weapon*", type="transform", long=True) or []:
        if cmds.objExists(g) and cmds.attributeQuery("fo4BuilderPreview", node=g, exists=True):
            wa.remove(g)
            n += 1
    return n


def render_thumbnail(entry, path, size=256, textured=None):
    """Picture of an entry for the library (interactive Maya with a viewport), made like the
    built-in pictures: the entry is assembled anew at the origin (never taken from the scene or a
    preview), a temporary window with its own camera isolates it, the camera frames its bounding
    box from the same three-quarter direction, and the capture light rig and the un-tone-mapped
    view are used. The background color, the view transform and the selection are restored, the
    lights and the assembly deleted. Returns the path, or None when there is no viewport (mayapy)."""
    import maya.cmds as cmds
    import maya.api.OpenMaya as om
    if cmds.about(batch=True):
        return None
    from . import weapon_assembly as wa
    old_bg = cmds.displayRGBColor("background", q=True)
    window = cmds.window(title="F4 weapon picture", widthHeight=(size + 20, size + 20))
    form = cmds.paneLayout()
    panel = cmds.modelPanel(parent=form, menuBarVisible=False)
    cmds.showWindow(window)
    holder = cam = grp = None
    lights = []
    old_view = None
    try:
        cmds.displayRGBColor("background", 0.30, 0.31, 0.33)
        grp, _asm = wa.build_static(entry, view="3rd", name="fo4WeaponPicture", textured=textured)
        holder = cmds.createNode("transform", name="fo4WeaponPictureHolder", skipSelect=True)
        cmds.parent(grp, holder, relative=True)
        cmds.setAttr(holder + ".rotateX", -90.0)
        cam, shape = cmds.camera(name="fo4WeaponPictureCam", orthographic=True)
        cmds.setAttr(shape + ".nearClipPlane", 0.1)
        cmds.lookThru(panel, cam)
        cmds.modelEditor(panel, edit=True, allObjects=False)
        cmds.modelEditor(panel, edit=True, polymeshes=True, lights=False, grid=False, displayAppearance="smoothShaded",
                         headsUpDisplay=False, displayTextures=True, displayLights="all", selectionHiliteDisplay=False)
        _aim(cmds, om, cam, shape, grp)
        lights = capture_lights(cmds, om, cam)
        old_view = set_view_transform(cmds, PLAIN_VIEW)
        # Only the weapon: the rig, the floor and anything else in the scene stay out of the picture.
        # The capture lights are in the isolated set so they still light it.
        selection = cmds.ls(selection=True, long=True) or []
        cmds.select([grp] + lights, replace=True)
        cmds.isolateSelect(panel, state=True)
        cmds.isolateSelect(panel, addSelected=True)
        if selection:
            cmds.select(selection, replace=True)
        else:
            cmds.select(clear=True)
        cmds.playblast(frame=cmds.currentTime(q=True), format="image", compression="png", completeFilename=path, viewer=False,
                       showOrnaments=False, percent=100, widthHeight=(size, size), offScreen=True, forceOverwrite=True,
                       editorPanelName=panel)
        if not os.path.isfile(path):
            return None
        flatten_picture(path)
        return path
    finally:
        cmds.displayRGBColor("background", *old_bg)
        if old_view:
            set_view_transform(cmds, old_view)
        for n in [holder, cam] + list(lights):
            if n and cmds.objExists(n):
                cmds.delete(n)
        from . import materials
        materials.delete_unused(cmds)
        if cmds.window(window, exists=True):
            cmds.deleteUI(window)


PICTURE_BG = (77, 79, 84)       # the built-in pictures' background (render_thumbnails.BG)


def flatten_picture(path, bg=PICTURE_BG):
    """Put a playblast PNG (transparent where nothing is drawn) onto the pictures' grey background,
    as the built-in pictures are, rows from the top. Uses Maya's MImage to read."""
    import ctypes
    import maya.api.OpenMaya as om
    from . import dds_reader as dr
    img = om.MImage()
    img.readFromFile(path)
    w, h = img.getSize()
    n = w * h * 4
    ptr = img.pixels()
    data = bytes(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ubyte * n)).contents) if isinstance(ptr, int) else bytes(ptr)
    out = bytearray(n)
    for y in range(h):
        src = (h - 1 - y) * w * 4                       # MImage rows start at the bottom
        dst = y * w * 4
        for x in range(w):
            o = src + 4 * x
            a = data[o + 3] / 255.0
            for c in range(3):
                out[dst + 4 * x + c] = int(round(data[o + c] * a + bg[c] * (1.0 - a)))
            out[dst + 4 * x + 3] = 255
    dr.write_png(path, w, h, bytes(out), channels=3)
    return path


CAPTURE_LIGHTS = (("key", (-0.35, 0.45, 0.85), 1.4), ("fill", (0.75, -0.1, 0.65), 0.7), ("rim", (0.15, 0.55, -0.85), 0.8))
CAPTURE_AMBIENT = 0.45
PLAIN_VIEW = "Un-tone-mapped (sRGB)"


def set_view_transform(cmds, name):
    """Set the color management view transform when it exists. Returns the previous one (or None)."""
    try:
        if not cmds.colorManagementPrefs(q=True, cmEnabled=True):
            return None
        old = cmds.colorManagementPrefs(q=True, viewTransformName=True)
        if name and name in (cmds.colorManagementPrefs(q=True, viewTransformNames=True) or []) and name != old:
            cmds.colorManagementPrefs(edit=True, viewTransformName=name)
        return old
    except Exception:
        return None


def capture_lights(cmds, om, cam):
    """A neutral light rig for pictures, placed from the camera: a key from upper left, a fill from
    the right, a rim from behind, and a flat ambient. Returns the nodes, for deleting afterwards.
    The panel must draw with displayLights="all"."""
    m = om.MMatrix(cmds.xform(cam, q=True, matrix=True, worldSpace=True))
    right = om.MVector(m[0], m[1], m[2]).normal()
    up = om.MVector(m[4], m[5], m[6]).normal()
    back = om.MVector(m[8], m[9], m[10]).normal()          # from the subject toward the camera
    nodes = []
    for name, (a, b, c), intensity in CAPTURE_LIGHTS:
        z = (right * a + up * b + back * c).normal()       # a directional light shines along its -Z
        x = (up ^ z).normal() if abs(up * z) < 0.99 else (right ^ z).normal()
        y = (z ^ x).normal()
        shape = cmds.directionalLight(name="fo4Capture_%s" % name, intensity=intensity, rgb=(1, 1, 1))
        xf = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
        cmds.xform(xf, worldSpace=True, matrix=[x.x, x.y, x.z, 0, y.x, y.y, y.z, 0, z.x, z.y, z.z, 0, 0, 0, 0, 1])
        nodes.append(xf)
    amb = cmds.ambientLight(name="fo4Capture_ambient", intensity=CAPTURE_AMBIENT, ambientShade=0.0)
    nodes.append(cmds.listRelatives(amb, parent=True, fullPath=True)[0])
    return nodes


def _aim(cmds, om, cam, shape, grp):
    d = om.MVector(1.0, 0.34, -0.32).normal()
    up = om.MVector(0, 1, 0)
    right = (up ^ d).normal()
    upv = (d ^ right).normal()
    bb = cmds.exactWorldBoundingBox(grp, ignoreInvisible=True)
    corners = [om.MVector(a, b, c) for a in (bb[0], bb[3]) for b in (bb[1], bb[4]) for c in (bb[2], bb[5])]
    center = om.MVector((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)
    xs = [(q - center) * right for q in corners]
    ys = [(q - center) * upv for q in corners]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    center = center + right * ((max(xs) + min(xs)) / 2) + upv * ((max(ys) + min(ys)) / 2)
    radius = max((q - center).length() for q in corners) or 1.0
    eye = center + d * (radius * 4.0 + 10.0)
    cmds.xform(cam, worldSpace=True, matrix=[right.x, right.y, right.z, 0, upv.x, upv.y, upv.z, 0, d.x, d.y, d.z, 0, eye.x, eye.y, eye.z, 1])
    cmds.setAttr(shape + ".orthographicWidth", max(w, h, 0.5) * 1.12)
    cmds.setAttr(shape + ".farClipPlane", radius * 10.0 + 100.0)
