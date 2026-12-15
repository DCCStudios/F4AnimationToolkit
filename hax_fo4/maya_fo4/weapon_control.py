"""The weapon bench: one control per imported weapon that swaps its attachments live.

    from maya_fo4 import weapon_control as wc
    wc.list_weapons()                        # [{"control", "group", "namespace", "id", "loadout"}]
    node = wc.list_weapons()[0]["control"]
    wc.get_loadout(node)                     # {"Barrel": "Long Barrel", "Grip": "Short Stock", ...}
    wc.set_loadout(node, {"Barrel": "Long Barrel", "Scope": "Reflex Sight"})

The control, WeaponBench_<weapon> (named after the game's weapons workbench, where attachments
are swapped), is a small amber gear above the weapon. It follows the weapon root and is display
only: its attributes are not keyable, it is in no set, and the exporter never sees it. It holds one
enum attribute per attachment slot (Barrel, Grip, Mag, Scope, Muzzle and any slot a weapon has),
each option labelled with the game's name for the mod ("Short Barrel", "Reflex Sight", ...).

How a swap works. At import, every option of every slot is built once, hidden, under the weapon's
display group, and plain DG nodes (condition, multDoubleLinear, plusMinusAverage, wtAddMatrix)
connect the enums to each option's visibility and placement. A swap is a visibility change: no
reimport, no Python callback, no scriptNode, so it works in a Maya session without the toolkit and
survives save, reopen and file referencing.

The game's dependencies between slots come from running the assembly rules (weapon_assembly.assemble)
for each combination of the slots an option depends on:
  * an option's placement follows the part it plugs into (a muzzle sits on the end of whichever
    barrel is chosen, or on the stock when the barrel is the stock's own short one);
  * an option shows only when it can attach in that combination;
  * nodes that empty sockets move (a front sight that goes to the end of a long barrel) follow;
  * each option's nodes named after a weapon bone are driven by that bone by the same first-in-order
    rule as a single build, so a swapped magazine still rides the magazine bone and its animation.
A slot takes "None" (or the game's name of a mod with no model, such as the hunting rifle's "Short
Barrel", whose geometry is part of the short stock) only where the game can leave it empty: the
catalogue's slot_empty entry, written from the game's mods by update_catalogue(); without it, a slot
the default build fills has no empty option and any other slot has "None".

Records: the control's fo4WeaponInfo (JSON: weapon id, view, rig, slots with their options, labels,
source files and the default) and the enums (the current choice).
"""
import itertools
import math
import json
import os

from . import nif_reader as nr

NAME_PREFIX = "WeaponBench_"
INFO_ATTR = "fo4WeaponInfo"
EXCLUDE_SLOTS = ("Casing",)       # ejected shell casings are not attachments
NONE_LABEL = "None"
COLOR = (1.0, 0.72, 0.1)          # amber, unlike the rig's controls
OFFSET = (0.0, 2.0, 11.0)         # in the weapon root's space (game axes: Y forward, Z up), above the receiver
RADIUS = 2.2
MAX_COMBOS = 600                  # combinations of upstream slots explored for one option


# --------------------------------------------------------------------------- slots and options (pure)

def _stem(path):
    return os.path.splitext(os.path.basename(path or ""))[0]


def _enum_safe(label):
    out = "".join(c if (c.isalnum() or c in " -_()'.,&+") else "_" for c in (label or "")).strip()
    return out or "option"


def slot_options(entry):
    """[{"slot", "options": [{"label", "model"}], "default"}] of a catalogue or user library entry,
    in the entry's socket order. Options are the socket's candidates (labels from part_names, else
    the file name) and, where the slot can be empty, an empty option first."""
    defaults = entry.get("default_parts") or {}
    names = dict(entry.get("part_names") or {})
    for s in entry.get("sockets") or []:
        for k, v in (s.get("names") or {}).items():      # a user library entry keeps the plugin's mod names per socket
            names.setdefault(k, v)
    empty = entry.get("slot_empty") or {}
    out = []
    for s in entry.get("sockets") or []:
        slot = s["name"]
        if slot in EXCLUDE_SLOTS or not s.get("candidates"):
            continue
        opts = []
        if slot in empty or not defaults.get(slot):
            opts.append({"label": empty.get(slot) or NONE_LABEL, "model": ""})
        seen, named, plain = set(), [], []
        for m in s["candidates"]:
            key = nr.game_path(m).lower()
            if key in seen:
                continue
            seen.add(key)
            (named if names.get(m) else plain).append(m)
        # Game mods first (labelled with the mod's name), then files no mod names; a file that only
        # repeats a named one from another folder (the hunting rifle folder's own copies of the .308
        # magazines) is left out.
        named_stems = {_stem(m).lower() for m in named}
        default_model = nr.game_path(defaults.get(slot) or "").lower()
        for m in named:
            opts.append({"label": names[m], "model": m})
        for m in plain:
            if _stem(m).lower() in named_stems and nr.game_path(m).lower() != default_model:
                continue
            opts.append({"label": _stem(m), "model": m})
        used = set()
        for o in opts:
            base = _enum_safe(o["label"])
            lab, i = base, 2
            while lab.lower() in used:
                lab = "%s (%d)" % (base, i)
                i += 1
            used.add(lab.lower())
            o["label"] = lab
        want = nr.game_path(defaults.get(slot) or "").lower()
        default = next((i for i, o in enumerate(opts) if nr.game_path(o["model"]).lower() == want), 0) if want else 0
        out.append({"slot": slot, "options": opts, "default": default})
    return out


def _ordered_parts(entry, slots, choice):
    """Part paths in the entry's socket order for {slot: option index}."""
    order = [s["name"] for s in entry.get("sockets") or []]
    by = {s["slot"]: s for s in slots}
    parts = []
    for name in order:
        s = by.get(name)
        if s is not None:
            m = s["options"][choice[name]]["model"]
            if m:
                parts.append(m)
    return parts


class Plan(object):
    """Everything the Maya side needs: the default assembly (its receiver tree), and per option
    the part tree, the receiver node it hangs under, and its value in every combination of the slots
    it depends on."""

    def __init__(self, entry, lib, view, choice=None):
        from . import weapon_assembly as wa
        self.entry, self.lib, self.view = entry, lib, view
        self.slots = slot_options(entry)
        self.by_slot = {s["slot"]: s for s in self.slots}
        self.default = {s["slot"]: s["default"] for s in self.slots}
        if choice:
            self.default.update(choice)
        self.receiver = wa.receiver_for(entry, view)
        self.first_person = view == "1st"
        self.use = self._resolver(lib, self.first_person)
        self._asm = {}
        self.base = self.asm(self.default)
        self.rec_path = self.base.report["receiver"]
        self.rec_nodes = self._receiver_nodes(self.base)
        self.options = {}
        self.receiver_values = None
        self.warnings = []
        self.dropped = []
        self.assemblies = 0
        self.exhaustive = os.environ.get("FO4_PLAN_EXHAUSTIVE", "0") == "1"      # every slot tried for every option
        self.long_way = []          # options whose filtered table disagreed with an assembly and were done the long way
        self._cand = None

    @staticmethod
    def _resolver(lib, first_person):
        """The file of a part for this view, each answer kept for the life of the plan: the first person sibling of a
        file is looked for on disk and in the archives, and the plan asks for the same few hundred files thousands of
        times."""
        from . import weapon_assembly as wa
        if not first_person:
            return nr.game_path
        memo = {}

        def use(path):
            if path not in memo:
                memo[path] = wa.first_person_path(lib, path)
            return memo[path]
        return use

    # ---- assemblies
    def asm(self, choice):
        from . import weapon_assembly as wa
        # Keyed by the parts themselves, not by option numbers: two choices that give the same parts share one
        # assembly, and the assemblies stay valid when options are dropped and renumbered (build_tables runs its
        # tables twice then; the second run reuses the first run's assemblies).
        parts = tuple(_ordered_parts(self.entry, self.slots, choice))
        if parts not in self._asm:
            a = wa.assemble(self.lib, self.receiver, list(parts), first_person=self.first_person, use=self.use)
            # looked up once per assembly, not once per option that asks about it
            a.rec_list = self._receiver_nodes(a)
            a.rec_index = {id(n): i for i, n in enumerate(a.rec_list)}
            roots = {}
            for n in a.root.walk():
                if n.kind == "part":
                    roots.setdefault((n.source or "").lower(), n)
            a.part_roots = roots
            self._asm[parts] = a
        return self._asm[parts]

    def _receiver_nodes(self, asm):
        """Receiver nodes in pre-order, part subtrees left out."""
        out = []

        def walk(n):
            out.append(n)
            for c in n.children:
                if c.kind != "part":
                    walk(c)
        walk(asm.root)
        return out

    def _part_root(self, asm, model):
        path = self.use(model).lower()
        for n in asm.root.walk():
            if n.kind == "part" and (n.source or "").lower() == path:
                return n
        return None

    @staticmethod
    def _subtree(n):
        out = []

        def walk(x):
            out.append(x)
            for c in x.children:
                if c.kind != "part":
                    walk(c)
        walk(n)
        return out

    @staticmethod
    def _key(t):
        return tuple(round(v, 4) for v in t.to_rows4())

    def _anchor(self, asm, root):
        """The receiver node a part tree hangs from (first ancestor that is a receiver node)."""
        rec = {id(n) for n in self._receiver_nodes(asm)}
        p = root.parent
        while p is not None and id(p) not in rec:
            p = p.parent
        return p

    # ---- values
    def option_value(self, slot, idx, choice):
        """(attached, anchor index, root local relative to the anchor, {subtree index: local}, root world, follow) of
        one option in one combination; attached False when it cannot plug in.

        follow is None, or ("Bone1/Bone2", ((parent of Bone1 relative to the anchor, Bone1 rest local), (parent of Bone2
        relative to Bone1, Bone2 rest local), ...), root relative to the last bone) when the option hangs below bone
        nodes of another part (the SCAR-H's charging handle plugs into a socket on the lower receiver's WeaponBolt): in
        game that part rides those bones, so the bench builds it below nodes the bones drive. An option whose own root
        is a bone node is placed by weapon_assembly.drive as before."""
        c = dict(choice)
        c[slot] = idx
        asm = self.asm(c)
        model = self.by_slot[slot]["options"][idx]["model"]
        root = asm.part_roots.get(self.use(model).lower())
        if root is None:
            return (False, None, None, None, None, None)
        anchor = root.parent
        while anchor is not None and id(anchor) not in asm.rec_index:
            anchor = anchor.parent
        aidx = asm.rec_index[id(anchor)]
        rel = anchor.world().inverse() * root.world()
        locals_ = {i: self._key(n.local) for i, n in enumerate(self._subtree(root)) if i and not n.bone}
        follow = None
        chain = []
        b = root.parent
        while b is not None and b is not anchor:
            if b.bone and b.parent is not None:
                chain.append(b)
            b = b.parent
        if chain and not root.bone:
            chain.reverse()                      # outermost bone first
            steps, prev = [], anchor
            for bn in chain:
                steps.append((self._key(prev.world().inverse() * bn.parent.world()), self._key(bn.local)))
                prev = bn
            follow = ("/".join(bn.bone for bn in chain), tuple(steps), self._key(prev.world().inverse() * root.world()))
        return (True, aidx, self._key(rel), locals_, self._key(root.world()), follow)

    def receiver_value(self, choice):
        asm = self.asm(choice)
        return {i: self._key(n.local) for i, n in enumerate(self._receiver_nodes(asm)) if i and not n.bone}

    # ---- which slots can matter to an option at all
    def _candidates(self, slot):
        """Slots that can change where an option of this slot sits or what is inside it, from the names in the files
        alone (no assembly). An option's value is its place relative to the receiver node it hangs from, and the
        locals of its own nodes, so what can change it is:
          * what places it or one of the parts it hangs from: for it and for every slot it can hang from (they offer a
            socket for its plugs; and the slots those hang from, and so on): the slots that offer such a socket or a
            "<X>Move" socket for the attach point, the slots that plug into the same socket name (they compete for
            it), and the slots that plug into that "<X>Move" socket;
          * what changes its own nodes: slots that offer a socket named after one of its nodes (an unused socket
            remaps that node), the slots that plug into such a socket, and slots holding a node of the same name
            that is a driven bone or a remapped node (the first of a name wins).
        This is a filter, not a proof: _tables checks every table it makes this way against assemblies of random
        combinations and works an option out the long way when one disagrees."""
        if getattr(self, "_cand", None) is None:
            from . import weapon_assembly as wa
            info = {}
            for s in self.slots:
                plugs, socks, names = set(), set(), set()
                for o in s["options"]:
                    if not o["model"]:
                        continue
                    try:
                        nif = self.lib.nif(self.use(o["model"]))
                    except Exception:
                        continue
                    plugs |= {p[2:] for p in nif.connect_children}
                    socks |= {c["name"][2:] for c in nif.connect_parents}
                    names |= {b.name for b in nif.blocks if isinstance(b, nr.Node) and b.name}
                info[s["slot"]] = (plugs, socks, names)
            keys = list(info)
            driven = set(wa.DRIVEN_BONES)
            all_socks = set().union(*[v[1] for v in info.values()]) if info else set()

            def node_names(tails):
                return tails | {"C" + t for t in tails} | {"C-" + t for t in tails}

            special = node_names(all_socks) | driven
            parents, moves, inner = {}, {}, {}
            for a in keys:
                pa, sa, na = info[a]
                move_tails = {t + "Move" for t in pa}
                par, mv, inn = set(), set(), set()
                for b in keys:
                    if b == a:
                        continue
                    pb, sb, nb = info[b]
                    if sb & pa:
                        par.add(b)
                    if (sb & (pa | move_tails)) or (pb & (pa | move_tails)):
                        mv.add(b)
                    naming = {t for t in sb if na & node_names({t})}          # b's sockets that name a node of a
                    if naming or (na & nb & special):
                        inn.add(b)
                    if naming:
                        inn |= {c for c in keys if c != a and info[c][0] & naming}
                parents[a], moves[a], inner[a] = par, mv, inn
            cand = {}
            for a in keys:
                anc, stack = set(), list(parents[a])
                while stack:
                    x = stack.pop()
                    if x not in anc and x != a:
                        anc.add(x)
                        stack.extend(parents[x])
                c = set(moves[a]) | set(inner[a]) | anc
                for x in anc:
                    c |= moves[x]
                c.discard(a)
                cand[a] = c
            self._cand = cand
        return self._cand.get(slot, set())

    def _agrees(self, fn, slot, idx, deps, table, tries=3):
        """True when the table of an option gives what an assembly gives in a few random combinations of every slot."""
        import random
        import zlib
        rng = random.Random(zlib.crc32(("%s|%d" % (slot, idx)).encode()))
        tried = self._candidates(slot)
        left_out = [s for s in self.slots if s["slot"] != slot and s["slot"] not in tried and len(s["options"]) > 1]
        if not left_out:
            return True
        want = table.get(tuple(self.default[d] for d in deps))
        for _ in range(tries):
            # Every slot the filter left out takes a random option at once, the others stay at their default: the
            # value must be the default one. (Random options on the tried slots too would also trip on what the
            # one-at-a-time search cannot see, with or without the filter.)
            c = dict(self.default)
            for s in left_out:
                c[s["slot"]] = rng.randrange(len(s["options"]))
            c[slot] = idx
            if fn(c) != want:
                return False
        return True

    def _deps(self, fn, own_slot=None, only=None):
        """Slots whose options change fn(choice), varied one at a time from the default; with only, just those slots."""
        base = fn(self.default)
        deps = []
        for s in self.slots:
            if s["slot"] == own_slot or (only is not None and s["slot"] not in only):
                continue
            for i in range(len(s["options"])):
                if i == self.default[s["slot"]]:
                    continue
                c = dict(self.default)
                c[s["slot"]] = i
                if fn(c) != base:
                    deps.append(s["slot"])
                    break
        return deps

    def _table(self, fn, deps):
        """{combination of deps (tuple of option indexes): fn(choice)} over the product of deps,
        then the deps reduced to those that change the value."""
        sizes = [len(self.by_slot[d]["options"]) for d in deps]
        total = 1
        for n in sizes:
            total *= n
        if total > MAX_COMBOS:
            self.warnings.append("dependencies %s give %d combinations; only single changes are covered" % (deps, total))
            combos = [tuple(self.default[d] for d in deps)]
            for k, d in enumerate(deps):
                for i in range(sizes[k]):
                    c = list(combos[0])
                    c[k] = i
                    combos.append(tuple(c))
        else:
            combos = list(itertools.product(*[range(n) for n in sizes]))
        table = {}
        for combo in combos:
            c = dict(self.default)
            c.update(zip(deps, combo))
            table[combo] = fn(c)
        # drop deps that never change the value
        keep = list(range(len(deps)))
        for k in range(len(deps)):
            groups = {}
            for combo, v in table.items():
                rest = combo[:k] + combo[k + 1:]
                groups.setdefault(rest, set()).add(repr(v))
            if all(len(g) == 1 for g in groups.values()):
                keep.remove(k)
        if len(keep) < len(deps):
            new = {}
            for combo, v in table.items():
                new[tuple(combo[k] for k in keep)] = v
            return [deps[k] for k in keep], new
        return deps, table

    def build_tables(self):
        """Fill self.options {(slot, index): {...}} and self.receiver_values. Options that attach in
        no combination are taken out of the slots (they would show nothing) and the tables made again."""
        self._tables()
        dead = [(s["slot"], i) for s in self.slots for i, o in enumerate(s["options"]) if o["model"] and (s["slot"], i) not in self.options]
        if dead:
            self.dropped = [(slot, self.by_slot[slot]["options"][i]["label"]) for slot, i in dead]
            keep_default = {s["slot"]: s["options"][self.default[s["slot"]]] for s in self.slots}
            for s in self.slots:
                s["options"] = [o for i, o in enumerate(s["options"]) if (s["slot"], i) not in dead or o is keep_default[s["slot"]]]
                self.default[s["slot"]] = s["options"].index(keep_default[s["slot"]])
            self.slots = [s for s in self.slots if len(s["options"]) > 1 or s["options"][0]["model"]]
            self.by_slot = {s["slot"]: s for s in self.slots}
            self.default = {k: v for k, v in self.default.items() if k in self.by_slot}
            self.options = {}
            self.warnings = []
            self.long_way = []
            self._cand = None
            self.base = self.asm(self.default)
            self.rec_nodes = self._receiver_nodes(self.base)
            self._tables()
        return self

    def _tables(self):
        for s in self.slots:
            for idx, o in enumerate(s["options"]):
                if not o["model"]:
                    continue
                fn = (lambda choice, slot=s["slot"], i=idx: self.option_value(slot, i, choice))
                if self.exhaustive:
                    deps = self._deps(fn, s["slot"])
                    deps, table = self._table(fn, deps)
                else:
                    # Only the slots that can matter by name are tried (a weapon with 185 options needed 14,000
                    # trial assemblies the long way); the result is checked, and done the long way when it fails.
                    deps = self._deps(fn, s["slot"], only=self._candidates(s["slot"]))
                    deps, table = self._table(fn, deps)
                    if not self._agrees(fn, s["slot"], idx, deps, table):
                        self.long_way.append((s["slot"], o["label"]))
                        deps = self._deps(fn, s["slot"])
                        deps, table = self._table(fn, deps)
                attached = [v for v in table.values() if v[0]]
                if not attached:
                    continue
                # One tree per receiver node the option hangs from (a magazine can sit on the magazine
                # bone's node with one grip and on another socket with another): each instance shows
                # only in its own combinations.
                # An option that rides a bone of another part in some combinations gets its own tree there too.
                instances = []
                for key in sorted({_instance_key(v) for v in attached}):
                    first = next(c for c, v in table.items() if v[0] and _instance_key(v) == key)
                    c = dict(self.default)
                    c.update(zip(deps, first))
                    c[s["slot"]] = idx
                    root = self._part_root(self.asm(c), o["model"])
                    sub = {combo: (v if (v[0] and _instance_key(v) == key) else (False,) + tuple(v[1:])) for combo, v in table.items()}
                    instances.append({"anchor": key[0], "follow": key[1], "root": root, "table": sub})
                self.options[(s["slot"], idx)] = {"slot": s["slot"], "index": idx, "label": o["label"], "model": o["model"],
                                                  "deps": deps, "table": table, "instances": instances}
        deps = self._deps(self.receiver_value)
        deps, table = self._table(self.receiver_value, deps)
        self.receiver_values = {"deps": deps, "table": table}
        self.assemblies = len(self._asm)


# --------------------------------------------------------------------------- the plan, kept on disk
# A weapon with many options needs thousands of trial assemblies for its tables (the SCAR-H: 14,877, half a minute).
# The finished plan depends only on the entry, the view, the chosen parts and the NIF files, so it is kept in the
# toolkit's data folder (plancache\<key>.pkl, safe to delete) and read back on the next import of the same weapon.
PLAN_CACHE_VERSION = 3          # 3: options below another part's bone node follow that bone
PLAN_KEY_SKIP = ("id", "name", "thumbnail", "created", "modified", "status", "review", "user", "category", "presets",
                 "control_offset", "control_scale", "source_folder", "default_notes", "pose")


def _plan_cache_folder():
    from . import user_paths
    p = os.path.join(user_paths.data_folder(), "plancache")
    if not os.path.isdir(p):
        os.makedirs(p)
    return p


def _plan_key(entry, lib, view, choice):
    """A digest of everything the plan is made from: the entry (without the fields that do not reach it), the view,
    the chosen parts, the bytes of every NIF it reads and the code that makes it."""
    import hashlib
    from . import weapon_assembly as wa
    h = hashlib.sha1()
    h.update(("v%d|%s|" % (PLAN_CACHE_VERSION, view)).encode())
    h.update(json.dumps({k: v for k, v in entry.items() if k not in PLAN_KEY_SKIP}, sort_keys=True, default=str).encode())
    h.update(json.dumps(sorted((choice or {}).items())).encode())
    for mod in (__file__, wa.__file__, nr.__file__):
        src = mod[:-1] if mod.endswith(".pyc") else mod
        st = os.stat(src)
        h.update(("%s|%d|%d|" % (os.path.basename(src), st.st_size, int(st.st_mtime))).encode())
    first = view == "1st"
    files = {wa.receiver_for(entry, view)}
    for s in slot_options(entry):
        for o in s["options"]:
            if o["model"]:
                files.add(o["model"])
    for f in sorted(x for x in files if x):
        path = wa.first_person_path(lib, f) if first else nr.game_path(f)
        h.update(path.lower().encode())
        try:
            h.update(hashlib.sha1(lib.read(path)).digest())
        except Exception:
            h.update(b"missing")
    return h.hexdigest()


def _plan_save(plan, path):
    import pickle
    import sys
    from . import weapon_assembly as wa
    ids = {}

    def note(node):
        for n in node.walk():
            if n.nif is not None and n.block is not None:
                ids[id(n.block)] = (n.nif.path, n.block.index)
            for nif, blk in n.shapes:
                ids[id(blk)] = (nif.path, blk.index)

    def top(n):
        while n.parent is not None:
            n = n.parent
        return n

    note(plan.base.root)
    for op in plan.options.values():
        for inst in op["instances"]:
            note(top(inst["root"]))

    class P(pickle.Pickler):
        def persistent_id(self, obj):
            if isinstance(obj, nr.NifFile):
                return ("nif", obj.path)
            got = ids.get(id(obj))
            if got is not None and isinstance(obj, nr.Block):
                return ("blk", got[0], got[1])
            return None

    data = {"base": plan.base, "options": plan.options, "receiver_values": plan.receiver_values, "slots": plan.slots,
            "default": plan.default, "rec_path": plan.rec_path, "warnings": plan.warnings, "dropped": plan.dropped,
            "assemblies": plan.assemblies}
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, 100000))
    try:
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            P(fh, protocol=pickle.HIGHEST_PROTOCOL).dump(data)
        os.replace(tmp, path)
    finally:
        sys.setrecursionlimit(limit)


def _plan_load(path, entry, lib, view):
    import pickle
    import sys
    from . import weapon_assembly as wa

    class U(pickle.Unpickler):
        def persistent_load(self, pid):
            if pid[0] == "nif":
                return lib.nif(pid[1])
            blk = lib.nif(pid[1]).blocks[pid[2]]
            if blk.index != pid[2]:
                raise ValueError("block numbering changed")
            return blk

    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, 100000))
    try:
        with open(path, "rb") as fh:
            data = U(fh).load()
    finally:
        sys.setrecursionlimit(limit)
    plan = Plan.__new__(Plan)
    plan.entry, plan.lib, plan.view = entry, lib, view
    plan.receiver = wa.receiver_for(entry, view)
    plan.first_person = view == "1st"
    plan.use = Plan._resolver(lib, plan.first_person)
    plan._asm = {}
    for k, v in data.items():
        setattr(plan, k, v)
    plan.by_slot = {s["slot"]: s for s in plan.slots}
    plan.rec_nodes = plan._receiver_nodes(plan.base)
    return plan


def cached_plan(entry, lib, view, choice=None, log=None):
    """(plan, from_cache). The plan of a weapon, read from the plan cache when this weapon, view and choice of parts
    were planned before with the same files and code; made and stored otherwise. FO4_PLAN_CACHE=0 turns the cache off.
    Any failure of the cache falls back to making the plan."""
    log = log or (lambda m: None)
    path = None
    if os.environ.get("FO4_PLAN_CACHE", "1") != "0":
        try:
            path = os.path.join(_plan_cache_folder(), _plan_key(entry, lib, view, choice) + ".pkl")
            if os.path.isfile(path):
                return _plan_load(path, entry, lib, view), True
        except Exception as e:
            log("NOTE: the stored attachment plan was not used (%s); working it out again." % e)
    plan = Plan(entry, lib, view, choice).build_tables()
    if path:
        try:
            _plan_save(plan, path)
        except Exception as e:
            log("NOTE: the attachment plan was not stored (%s); the next import works it out again." % e)
    return plan, False


# --------------------------------------------------------------------------- Maya side

def _cmds():
    import maya.cmds as cmds
    return cmds


def _instance_key(v):
    """(anchor index, bone the option rides or "") of an attached option value."""
    return (v[1], v[5][0] if len(v) > 5 and v[5] else "")


def _matrix_from_key(key):
    return [float(v) for v in key]


class _Graph(object):
    """Plain DG nodes from the enums: conditions, products and sums, made once and shared."""

    def __init__(self, cmds, control, grp, register):
        self.cmds, self.control, self.grp, self.reg = cmds, control, grp, register
        self.cond = {}
        self.prod = {}

    def condition(self, slot, idx):
        key = (slot, idx)
        if key not in self.cond:
            c = self.reg(self.cmds.createNode("condition", name="fo4wb_%s_%d_cond" % (slot, idx), skipSelect=True))
            self.cmds.connectAttr("%s.%s" % (self.control, slot), c + ".firstTerm")
            self.cmds.setAttr(c + ".secondTerm", idx)
            self.cmds.setAttr(c + ".operation", 0)
            self.cmds.setAttr(c + ".colorIfTrueR", 1.0)
            self.cmds.setAttr(c + ".colorIfFalseR", 0.0)
            self.cond[key] = c + ".outColorR"
        return self.cond[key]

    def product(self, terms):
        """A plug equal to the product of the (slot, index) conditions, 1.0 for no terms (None)."""
        terms = tuple(terms)
        if not terms:
            return None
        if terms in self.prod:
            return self.prod[terms]
        if len(terms) == 1:
            plug = self.condition(*terms[0])
        else:
            m = self.reg(self.cmds.createNode("multDoubleLinear", name="fo4wb_and_mdl", skipSelect=True))
            self.cmds.connectAttr(self.product(terms[:-1]), m + ".input1")
            self.cmds.connectAttr(self.condition(*terms[-1]), m + ".input2")
            plug = m + ".output"
        self.prod[terms] = plug
        return plug

    def total(self, plugs):
        if len(plugs) == 1:
            return plugs[0]
        p = self.reg(self.cmds.createNode("plusMinusAverage", name="fo4wb_or_pma", skipSelect=True))
        for i, x in enumerate(plugs):
            self.cmds.connectAttr(x, "%s.input1D[%d]" % (p, i))
        return p + ".output1D"

    def select_matrix(self, deps, table, node, value_of, valid_only=True):
        """Drive node's offsetParentMatrix from the value_of(v) matrix of each combination (constant
        when there is one value). Returns the distinct values."""
        groups = {}
        for combo, v in table.items():
            if valid_only and not v[0]:
                continue
            m = value_of(v)
            if m is None:
                continue
            groups.setdefault(m, []).append(combo)
        if not groups:
            return 0
        cmds = self.cmds
        if len(groups) == 1:
            cmds.xform(node, matrix=_matrix_from_key(next(iter(groups))), objectSpace=True)
            return 1
        w = self.reg(cmds.createNode("wtAddMatrix", name="fo4wb_place_wam", skipSelect=True))
        for j, (m, combos) in enumerate(sorted(groups.items())):
            cmds.setAttr("%s.wtMatrix[%d].matrixIn" % (w, j), _matrix_from_key(m), type="matrix")
            plugs = [self.product(list(zip(deps, c))) for c in combos]
            plugs = [p for p in plugs if p]
            if plugs:
                cmds.connectAttr(self.total(plugs), "%s.wtMatrix[%d].weightIn" % (w, j))
            else:
                cmds.setAttr("%s.wtMatrix[%d].weightIn" % (w, j), 1.0)
        cmds.xform(node, matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], objectSpace=True)
        cmds.connectAttr(w + ".matrixSum", node + ".offsetParentMatrix", force=True)
        return len(groups)


def _gear_points(radius=RADIUS, teeth=8):
    import math
    pts = []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        r = radius if (i // 2) % 2 == 0 else radius * 0.72
        pts.append((0.0, math.cos(a) * r, math.sin(a) * r))     # in the root's YZ plane (side view)
    pts.append(pts[0])
    return pts


def control_name(entry, namespace):
    from . import weapon_assembly as wa
    return "%s%s%s" % (NAME_PREFIX, (namespace + "_") if namespace else "", wa._SAFE.sub("_", entry["id"].split(":")[-1]))


def make_control(cmds, grp, root, entry, namespace, plan, register):
    """The control curve: an amber gear above the weapon, following the weapon root."""
    from . import weapon_assembly as wa
    name = wa._unique(cmds, control_name(entry, namespace))
    ctrl = cmds.curve(degree=1, point=_gear_points(), name=name)
    inner = cmds.circle(normal=(1, 0, 0), radius=RADIUS * 0.3, degree=1, sections=12, constructionHistory=False)[0]
    shape = cmds.listRelatives(inner, shapes=True, fullPath=True)[0]
    cmds.parent(shape, ctrl, shape=True, relative=True)
    cmds.delete(inner)
    for s in cmds.listRelatives(ctrl, shapes=True, fullPath=True) or []:
        cmds.setAttr(s + ".overrideEnabled", 1)
        cmds.setAttr(s + ".overrideRGBColors", 1)
        cmds.setAttr(s + ".overrideColorRGB", *COLOR)
    # Follow the weapon root: world = offset x root world (the control sits at the top of the scene).
    mm = register(cmds.createNode("multMatrix", name=name + "_follow_mm", skipSelect=True))
    off = nr.Transform(t=list(OFFSET)).to_rows4()
    cmds.setAttr(mm + ".matrixIn[0]", off, type="matrix")
    cmds.connectAttr(root + ".worldMatrix[0]", mm + ".matrixIn[1]")
    cmds.connectAttr(mm + ".matrixSum", ctrl + ".offsetParentMatrix")
    for a in ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz", "v"):
        cmds.setAttr("%s.%s" % (ctrl, a), lock=True, keyable=False, channelBox=False)
    cmds.addAttr(ctrl, longName=INFO_ATTR, dataType="string")
    cmds.addAttr(ctrl, longName="fo4WeaponGroup", attributeType="message")
    cmds.connectAttr(grp + ".message", ctrl + ".fo4WeaponGroup")
    if not cmds.attributeQuery("fo4WeaponBench", node=grp, exists=True):
        cmds.addAttr(grp, longName="fo4WeaponBench", attributeType="message")
    for s in plan.slots:
        labels = [o["label"] for o in s["options"]]
        cmds.addAttr(ctrl, longName=s["slot"], attributeType="enum", enumName=":".join(labels), defaultValue=plan.default[s["slot"]])
        cmds.setAttr("%s.%s" % (ctrl, s["slot"]), plan.default[s["slot"]])
        cmds.setAttr("%s.%s" % (ctrl, s["slot"]), keyable=False, channelBox=True)
    link_view_switch(cmds, ctrl, namespace)
    return cmds.ls(ctrl, long=True)[0]



# --------------------------------------------------------------------------- pick shapes for the weapon part controls

# The rig has a control for every weapon bone (WeaponMagazine_R, WeaponBolt_R ...), small shapes that sit at the bone and
# are hidden by default. With a weapon in the scene each of them gets a second shape: a wire box around the meshes its
# bone moves, so the part can be picked on the gun itself.
# Every attachment option has its own box, shown with the option, so the box follows a swap on the bench control. The shape belongs to the rig's own control, so picking the box
# selects the control clips are imported onto and exported from. A bone that moves no mesh of this weapon keeps the rig's
# own small shape. Each group has a Hidden, Shown switch on the WeaponBench control, which shows and hides both kinds.
# The rig hides all its weapon part controls by default (Main.weaponPartsVis): the import turns that on and the bench
# switches take over. Removing the weapon puts every value it changed back (fo4WeaponRestore on the display group).
PART_GROUPS = (
    ("Magazine", ("WeaponMagazine", "WeaponMagazineChild1", "WeaponMagazineChild2", "WeaponMagazineChild3",
                  "WeaponMagazineChild4", "WeaponMagazineChild5"), (1.0, 0.85, 0.2)),
    ("Action", ("WeaponBolt", "WeaponTrigger"), (0.3, 0.9, 1.0)),
    ("Extras", ("WeaponExtra1", "WeaponExtra2", "WeaponExtra3", "WeaponLeft"), (0.6, 1.0, 0.4)),
    ("Optics", ("WeaponOptics1", "WeaponOptics2"), (1.0, 0.5, 0.9)),
    ("IKTargets", ("WeaponIKTargetL", "WeaponIKTargetR", "WeaponIKTargetLMirror", "WeaponIKTargetRMirror"), (1.0, 0.45, 0.3)),
)
PART_ATTR = "controls%s"          # enum on the bench control per group: Hidden, Shown
PART_SHAPE = "fo4PartPick_%s"


def _box_points(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    c = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    return [c[i] for i in (0, 1, 2, 3, 0, 4, 5, 1, 5, 6, 2, 6, 7, 3, 7, 4)]


def _sphere_lines(centre, radius, segments=24):
    """Three circles about a point, one per plane: the sphere gizmo of a control."""
    cx, cy, cz = centre
    out = []
    for plane in range(3):
        line = []
        for i in range(segments + 1):
            a = 2.0 * math.pi * i / segments
            u, v = radius * math.cos(a), radius * math.sin(a)
            line.append(((cx + u, cy + v, cz), (cx, cy + u, cz + v), (cx + u, cy, cz + v))[plane])
        out.append(line)
    return out


def _visible_bounds(cmds, om, grp, inv):
    """(lo, hi) of the meshes shown now under grp, in the space of the matrix inv (a control's world inverse), or None."""
    top = cmds.ls(grp, long=True)[0]
    lo, hi = [1e30] * 3, [-1e30] * 3
    for mesh in cmds.listRelatives(grp, allDescendents=True, type="mesh", fullPath=True) or []:
        if cmds.getAttr(mesh + ".intermediateObject"):
            continue
        node, shown = mesh, True
        while node and node != top:
            if not cmds.getAttr(node + ".visibility") or not cmds.getAttr(node + ".lodVisibility"):
                shown = False
                break
            parent = cmds.listRelatives(node, parent=True, fullPath=True)
            node = parent[0] if parent else None
        if not shown:
            continue
        parent = cmds.listRelatives(mesh, parent=True, fullPath=True)[0]
        m = om.MMatrix(cmds.getAttr(parent + ".worldMatrix[0]")) * inv
        a, b = cmds.getAttr(mesh + ".boundingBoxMin")[0], cmds.getAttr(mesh + ".boundingBoxMax")[0]
        for x in (a[0], b[0]):
            for y in (a[1], b[1]):
                for z in (a[2], b[2]):
                    p = om.MPoint(x, y, z) * m
                    for k, v in enumerate((p.x, p.y, p.z)):
                        if abs(v) < 1e5:
                            lo[k], hi[k] = min(lo[k], v), max(hi[k], v)
    return (lo, hi) if lo[0] < 1e29 else None


def _add_curves(cmds, wa, grp, ctrl, lines, name, color, visibility_plug=None):
    """Curves (point lists) as shapes under a rig control, owned by the display group grp. Returns the shapes."""
    made = []
    for line in lines:
        tmp = cmds.curve(degree=1, point=line)
        shape = cmds.listRelatives(tmp, shapes=True, fullPath=True)[0]
        shape = cmds.parent(shape, ctrl, shape=True, relative=True)[0]
        cmds.delete(tmp)
        shape = cmds.rename(shape, wa._unique(cmds, name) + "Shape")
        cmds.setAttr(shape + ".overrideEnabled", 1)
        cmds.setAttr(shape + ".overrideRGBColors", 1)
        cmds.setAttr(shape + ".overrideColorRGB", *color)
        try:
            cmds.setAttr(shape + ".lineWidth", 2)
        except Exception:
            pass
        if visibility_plug:
            cmds.connectAttr(visibility_plug, shape + ".visibility", force=True)
        wa._register(cmds, grp, shape)
        made.append(shape)
    return made


def _control_of_bone(namespace, bone):
    from . import weapon_pose
    cmds = _cmds()
    joints, control_of = weapon_pose._rig_maps(namespace or "")
    pre = (namespace + ":") if namespace else ""
    joint = joints.get(bone.lower())
    if not joint:
        return None
    ctrl = control_of.get(joint[len(pre):] if pre and joint.startswith(pre) else joint) or control_of.get(joint)
    return ctrl if ctrl and cmds.objExists(ctrl) else None


WEAPON_PICK_COLOR = (0.35, 1.0, 0.35)


OFFSET_CONTROL = "WeaponOffset"          # the offset control's name (with the rig's namespace in front, as bench controls have)
OFFSET_ATTR = "fo4WeaponOffsetControl"   # message attribute on the display group: its offset control


def offset_control_of(grp):
    """The weapon's offset control (the sphere), or None."""
    cmds = _cmds()
    if grp and cmds.attributeQuery(OFFSET_ATTR, node=grp, exists=True):
        found = cmds.listConnections("%s.%s" % (grp, OFFSET_ATTR), source=True, destination=False) or []
        return cmds.ls(found[0], long=True)[0] if found else None
    return None


def offset_controls(namespace=""):
    """The weapon offset controls of the rig in this namespace."""
    from . import weapon_assembly as wa
    grp = wa.find_group(namespace or "")
    c = offset_control_of(grp) if grp else None
    return [c] if c else []


class offsets_at_rest(object):
    """Context manager: the rig's weapon offset controls at zero, their animation curves disconnected, for the duration,
    then values and curves put back. The importer bakes a clip inside it, so the clip lands on Weapon_R as if there were
    no offset and the offset stays what it is: a layer on top of the clip."""

    def __init__(self, namespace=""):
        self.namespace = namespace or ""
        self.saved = []
        self.rig_grip = {}      # {channel: value} the rig's weapon control held as a plain pose before the import

    def __enter__(self):
        cmds = _cmds()
        for ctrl in offset_controls(self.namespace):
            # The grip an earlier bake left on the rig's weapon control as a plain value (bake_to_offset needs it when
            # this import appends a clip: the import overwrites it).
            rig_ctrl = (cmds.listRelatives(ctrl, parent=True, fullPath=True) or [None])[0]
            if rig_ctrl and not any(cmds.keyframe("%s.%s" % (rig_ctrl, a), query=True, keyframeCount=True)
                                    for a in ("tx", "ty", "tz", "rx", "ry", "rz")):
                self.rig_grip = {a: cmds.getAttr("%s.%s" % (rig_ctrl, a)) for a in ("tx", "ty", "tz", "rx", "ry", "rz")}
            for a in ("tx", "ty", "tz", "rx", "ry", "rz"):
                plug = "%s.%s" % (ctrl, a)
                src = cmds.listConnections(plug, source=True, destination=False, plugs=True) or []
                value = cmds.getAttr(plug)
                if src:
                    cmds.disconnectAttr(src[0], plug)
                if src or abs(value) > 1e-12:
                    self.saved.append((plug, value, src[0] if src else None))
                    cmds.setAttr(plug, 0.0)
        return self

    def moved(self):
        return bool(self.saved)

    def __exit__(self, kind, value, tb):
        cmds = _cmds()
        for plug, v, src in self.saved:
            try:
                if src:
                    cmds.connectAttr(src, plug, force=True)
                else:
                    cmds.setAttr(plug, v)
            except Exception:
                pass
        return False


def bake_to_offset(namespace="", start=None, end=None, log=None, old_grip=None):
    """Move the weapon's animation from the rig's weapon control (Weapon_R) onto the weapon controller (the sphere).

    The weapon follows  WeaponOffset.matrix x Weapon_R.matrix.  On every frame in start..end where Weapon_R has a key,
    its matrix is read; its translate and rotate keys in the range are removed and it holds the pose it has on the
    first of those frames (the grip the clip starts in); the sphere is keyed with what is left, so that the weapon is
    where Weapon_R alone had it. The sphere is therefore at zero on the clip's first frame, and its channels are the
    weapon's own axes there: rotate X pitches it, rotate Y rolls it about the barrel, rotate Z turns it left and
    right; translate Y is along the barrel. Had the whole hand-to-weapon rotation gone onto the sphere (as it first
    did, with Weapon_R at zero), its middle rotation would sit near 60 to 90 degrees on most grips, where the other
    two turn about almost the same axis and no channel does one thing (gimbal lock).
    The sphere's own values and keys inside the range are replaced, like those of any control a clip is imported onto:
    composing them would carry the end of an earlier clip into the next one. Its keys outside the range stay. The
    sphere turns about its pivot at the middle of the weapon, which is what makes the curves pleasant to edit.
    Returns {"control", "rig_control", "frames", "largest_change", "replaced"} (largest_change: how far the weapon is
    from where Weapon_R alone had it, over the keyed frames, 0 within float noise; replaced: the sphere had values or
    keys in the range) or None when there is no weapon controller or Weapon_R has no keys there."""
    # old_grip: {channel: value} Weapon_R held as a plain pose before this clip was imported (offsets_at_rest.rig_grip),
    # for a clip appended to a timeline: see the comment at sphere_out below.
    import maya.api.OpenMaya as om
    cmds = _cmds()
    log = log or (lambda m: None)
    found = offset_controls(namespace or "")
    if not found:
        return None
    ctrl = found[0]
    rig_ctrl = (cmds.listRelatives(ctrl, parent=True, fullPath=True) or [None])[0]
    if not rig_ctrl:
        return None
    chans = ("tx", "ty", "tz", "rx", "ry", "rz")
    for node in (ctrl, rig_ctrl):
        for a in chans:
            plug = "%s.%s" % (node, a)
            if cmds.getAttr(plug, lock=True):
                log("Weapon controller: %s is locked, the weapon's animation stays on %s." % (plug, rig_ctrl.split("|")[-1]))
                return None
            src = cmds.listConnections(plug, source=True, destination=False) or []
            if src and not cmds.nodeType(src[0]).startswith("animCurve"):
                log("Weapon controller: %s is driven by %s, the weapon's animation stays on %s."
                    % (plug, src[0], rig_ctrl.split("|")[-1]))
                return None
    span = {} if start is None or end is None else {"time": (float(start), float(end))}
    rig_times = set()
    for a in chans:
        rig_times.update(cmds.keyframe("%s.%s" % (rig_ctrl, a), query=True, timeChange=True, **span) or [])
    if not rig_times:
        return None
    times = sorted(rig_times)
    replaced = any(cmds.keyframe("%s.%s" % (ctrl, a), query=True, keyframeCount=True, **span) for a in chans) or \
        any(abs(cmds.getAttr("%s.%s" % (ctrl, a), time=times[0])) > 1e-9 for a in chans)

    def product(t):
        a = om.MMatrix(cmds.getAttr(ctrl + ".matrix", time=t))
        b = om.MMatrix(cmds.getAttr(rig_ctrl + ".matrix", time=t))
        return a * b

    before = [om.MMatrix(cmds.getAttr(rig_ctrl + ".matrix", time=t)) for t in times]
    grip = {a: cmds.getAttr("%s.%s" % (rig_ctrl, a), time=times[0]) for a in chans}     # the pose the clip starts in
    for a in chans:
        cmds.cutKey(rig_ctrl, attribute=a, clear=True, **span)
    rig_keyed = any(cmds.keyframe("%s.%s" % (rig_ctrl, a), query=True, keyframeCount=True) for a in chans)
    # Another clip's keys outside this range, on Weapon_R or on the sphere: an earlier bake left Weapon_R without keys,
    # holding that clip's grip as a plain value, and its animation on the sphere. Setting a new plain grip here would
    # move that clip's weapon (31 units on a rifle reload followed by a pistol reload, 2026-12-14). The old grip is
    # keyed where that clip's sphere keys start, and this clip's grip is held with stepped keys across its range.
    sphere_out = sorted(t for a in chans for t in (cmds.keyframe("%s.%s" % (ctrl, a), query=True, timeChange=True) or [])
                        if t < times[0] - 1e-6 or t > times[-1] + 1e-6)
    outside = rig_keyed or bool(sphere_out)
    if sphere_out and not rig_keyed and old_grip:
        for a in chans:
            cmds.setKeyframe(rig_ctrl, attribute=a, time=sphere_out[0], value=old_grip[a], inTangentType="linear", outTangentType="step")
    for a in chans:
        if outside:                 # keys of another clip remain outside this range: hold the grip across this one
            for t in (times[0], times[-1]):
                cmds.setKeyframe(rig_ctrl, attribute=a, time=t, value=grip[a], inTangentType="linear", outTangentType="step")
        else:
            cmds.setAttr("%s.%s" % (rig_ctrl, a), grip[a])
    cmds.dgdirty(rig_ctrl)          # a stepped key set at the current time is not read until the node is told (measured)
    rest_inv = om.MMatrix(cmds.getAttr(rig_ctrl + ".matrix", time=times[0])).inverse()
    pivot = om.MVector(*cmds.getAttr(ctrl + ".rotatePivot")[0])
    order = cmds.getAttr(ctrl + ".rotateOrder")
    for a in chans:
        cmds.cutKey(ctrl, attribute=a, clear=True, **span)
    for t, m in zip(times, before):
        n = m * rest_inv
        tm = om.MTransformationMatrix(n)
        e = tm.rotation(asQuaternion=False).reorder(order)
        rot = om.MEulerRotation(e.x, e.y, e.z, order).asMatrix()
        tr = om.MVector(n[12], n[13], n[14]) + om.MVector(om.MPoint(pivot) * rot) - pivot
        for a, v in zip(chans, (tr.x, tr.y, tr.z, math.degrees(e.x), math.degrees(e.y), math.degrees(e.z))):
            cmds.setKeyframe(ctrl, attribute=a, time=t, value=v)
    curves = [c for a in ("rx", "ry", "rz")
              for c in (cmds.listConnections("%s.%s" % (ctrl, a), source=True, destination=False, type="animCurve") or [])]
    if len(curves) == 3:
        cmds.filterCurve(curves, filter="euler")
    worst = 0.0
    for t, m in zip(times, before):
        now = product(t)
        worst = max(worst, max(abs(now[i] - m[i]) for i in range(16)))
    out = {"control": ctrl.split("|")[-1], "rig_control": rig_ctrl.split("|")[-1], "frames": len(times),
           "largest_change": round(worst, 6), "replaced": bool(replaced)}
    log("Weapon controller: the weapon's animation is on %s (%d keyed frames), %s holds the grip of the first frame "
        "(within %.5f of the clip).%s"
        % (out["control"], out["frames"], out["rig_control"], worst,
           " The values and keys %s had on these frames were replaced; untick the option on import to keep them as a layer "
           "on top of the clip." % out["control"] if replaced else ""))
    return out


def _weapon_control_place(cmds, om, grp, rig_ctrl, offset, scale):
    """(centre, radius, offset as a list, scale factor) of the weapon controller's sphere in the rig weapon control's
    space, or None when the weapon shows no mesh."""
    inv = om.MMatrix(cmds.getAttr(rig_ctrl + ".worldInverseMatrix[0]"))      # the pivot lives in the weapon control's space
    bounds = _visible_bounds(cmds, om, grp, inv)
    if not bounds:
        return None
    lo, hi = bounds
    centre = [0.5 * (lo[k] + hi[k]) for k in range(3)]
    off = [float(v) for v in (offset or (0.0, 0.0, 0.0))][:3]
    root = (cmds.listConnections(grp + ".fo4WeaponRoot", source=True, destination=False) or [None])[0]
    if root and any(off):
        v = om.MVector(*off) * (om.MMatrix(cmds.getAttr(root + ".worldMatrix[0]")) * inv)
        centre = [centre[0] + v.x, centre[1] + v.y, centre[2] + v.z]
    size = math.sqrt(sum((hi[k] - lo[k]) ** 2 for k in range(3)))
    factor = float(scale) if scale else 1.0
    radius = min(9.0, max(2.5, 0.1 * size)) * max(0.05, factor)
    return centre, radius, off, factor


def retune_weapon_control(grp, offset=None, scale=None):
    """Move the pivot and resize the sphere of a weapon's controller in place, without touching the weapon: the Weapon
    builder calls it when its pivot or size numbers change. The sphere's curve points and the control's pivots are set;
    no node is made or deleted. Returns {"control", "pivot", "radius"} or None when the group has no controller."""
    import maya.api.OpenMaya as om
    cmds = _cmds()
    ctrl = offset_control_of(grp)
    if not ctrl:
        return None
    rig_ctrl = (cmds.listRelatives(ctrl, parent=True, fullPath=True) or [None])[0]
    place = _weapon_control_place(cmds, om, grp, rig_ctrl, offset, scale) if rig_ctrl else None
    if not place:
        return None
    centre, radius, _off, _factor = place
    cmds.setAttr(ctrl + ".rotatePivot", *centre)
    cmds.setAttr(ctrl + ".scalePivot", *centre)
    shapes = cmds.listRelatives(ctrl, shapes=True, fullPath=True, type="nurbsCurve") or []      # in the order made
    for shape, line in zip(shapes, _sphere_lines(centre, radius)):
        for i, pt in enumerate(line):
            cmds.setAttr("%s.controlPoints[%d]" % (shape, i), *pt)
    return {"control": ctrl.split("|")[-1], "pivot": [round(v, 3) for v in centre], "radius": round(radius, 2)}


def add_weapon_control(grp, bench, namespace="", offset=None, log=None, scale=None):
    """The weapon's offset control: a sphere gizmo with its own pivot that rides the weapon and offsets it.

    WeaponOffset is a control of its own, a child of the rig's weapon control (the control of the WEAPON bone,
    Weapon_R) that rests exactly on it. What the weapon does is offset x Weapon_R x the rest:
      * the sphere and its pivot sit at the middle of the weapon (plus "control_offset": x right, y forward, z up in the
        weapon's own space) and travel with the weapon when a clip animates Weapon_R;
      * moving or turning it moves the weapon about that pivot, in the weapon's own axes, with everything that reads the
        weapon's place: the WEAPON bone, the weapon part controls in their Weapon space and the hands in Weapon space;
      * with its channels at zero the rig behaves exactly as without it, so an imported clip, which keys Weapon_R, plays
        the same, and the offset's keys sit on top of the clip.
    For that, everything that read Weapon_R's matrix is connected to WeaponOffset instead (worldMatrix as it is; the
    local matrix as WeaponOffset's times Weapon_R's). The display group remembers those connections
    (fo4WeaponReconnect) and weapon_assembly.remove puts them back.
    No cycle is possible: nothing of Weapon_R depends on WeaponOffset, so a constraint on Weapon_R (the importer puts
    one there while it bakes) evaluates as before. Feeding the offset into Weapon_R's offsetParentMatrix, which would
    also carry Weapon_R's own cube, was tried and dropped: its parent matrix then depends on its local matrix, and a
    constraint on Weapon_R closes the loop (a second import keyed Weapon_R 33 units off, 2026-11-19). So Weapon_R's cube
    stays where Weapon_R is when the offset moves the weapon.
    scale multiplies the sphere's size ("control_scale" of a library weapon). Switch on the bench control: controlsWeapon.
    Returns {"control", "rig_control", "pivot", "radius", "offset", "scale", "rewired"} or None without a weapon control."""
    import json as _json
    import maya.api.OpenMaya as om
    from . import weapon_assembly as wa
    cmds = _cmds()
    log = log or (lambda m: None)
    rig_ctrl = _control_of_bone(namespace, "Weapon")
    if not rig_ctrl:
        return None
    rig_ctrl = cmds.ls(rig_ctrl, long=True)[0]
    place = _weapon_control_place(cmds, om, grp, rig_ctrl, offset, scale)
    if not place:
        return None
    centre, radius, off, factor = place

    name = wa._unique(cmds, ((namespace + "_") if namespace else "") + OFFSET_CONTROL)
    ctrl = cmds.createNode("transform", name=name, parent=rig_ctrl, skipSelect=True)
    ctrl = cmds.ls(ctrl, long=True)[0]
    cmds.setAttr(ctrl + ".rotatePivot", *centre)
    cmds.setAttr(ctrl + ".scalePivot", *centre)
    for a in ("sx", "sy", "sz", "v"):
        cmds.setAttr("%s.%s" % (ctrl, a), lock=True, keyable=False, channelBox=False)
    cmds.addAttr(ctrl, longName="fo4WeaponOffset", attributeType="bool", defaultValue=True)
    wa._register(cmds, grp, ctrl)
    if not cmds.attributeQuery(OFFSET_ATTR, node=grp, exists=True):
        cmds.addAttr(grp, longName=OFFSET_ATTR, attributeType="message")
    cmds.connectAttr(ctrl + ".message", "%s.%s" % (grp, OFFSET_ATTR), force=True)

    # Everything that read the weapon's place from the rig's weapon control reads it from the offset control now.
    local_mm = wa._register(cmds, grp, cmds.createNode("multMatrix", name="fo4wOffsetLocal_mm", skipSelect=True))
    cmds.connectAttr(ctrl + ".matrix", local_mm + ".matrixIn[0]")
    cmds.connectAttr(rig_ctrl + ".matrix", local_mm + ".matrixIn[1]")
    sources = {"worldMatrix": ctrl + ".worldMatrix[0]", "matrix": local_mm + ".matrixSum"}
    rewired = []
    for attr, new_src in sources.items():
        cons = cmds.listConnections("%s.%s" % (rig_ctrl, attr), source=False, destination=True, plugs=True, connections=True) or []
        for k in range(0, len(cons), 2):
            src, dst = cons[k], cons[k + 1]
            node = dst.split(".")[0]
            if node == local_mm or cmds.nodeType(node) not in ("multMatrix", "decomposeMatrix", "blendMatrix", "wtAddMatrix",
                                                               "pickMatrix", "aimMatrix"):
                continue
            cmds.disconnectAttr(src, dst)
            cmds.connectAttr(new_src, dst, force=True)
            rewired.append([src, dst])
    if not cmds.attributeQuery("fo4WeaponReconnect", node=grp, exists=True):
        cmds.addAttr(grp, longName="fo4WeaponReconnect", dataType="string")
    cmds.setAttr(grp + ".fo4WeaponReconnect", _json.dumps(rewired), type="string")

    attr = PART_ATTR % "Weapon"
    if not cmds.attributeQuery(attr, node=bench, exists=True):
        cmds.addAttr(bench, longName=attr, niceName="Controls Weapon", attributeType="enum", enumName="Hidden:Shown", defaultValue=1)
        cmds.setAttr("%s.%s" % (bench, attr), 1)
        cmds.setAttr("%s.%s" % (bench, attr), keyable=False, channelBox=True)
    _add_curves(cmds, wa, grp, ctrl, _sphere_lines(centre, radius), PART_SHAPE % "Weapon", WEAPON_PICK_COLOR, "%s.%s" % (bench, attr))
    out = {"control": ctrl.split("|")[-1], "rig_control": rig_ctrl.split("|")[-1], "pivot": [round(v, 3) for v in centre],
           "radius": round(radius, 2), "offset": off, "scale": factor, "rewired": len(rewired)}
    log("Weapon offset control %s: a sphere with its own pivot at the middle of the weapon%s. It rides %s and offsets the weapon "
        "on top of it (switch Controls Weapon on %s)." % (out["control"], (", offset %s" % off) if any(off) else "",
                                                          out["rig_control"], bench.split("|")[-1]))
    return out


def add_prop_control(grp, namespace="", bone="", log=None):
    """The same sphere for a prop, on the rig control of the bone the prop rides (an AnimObject control), at the middle of
    the prop. Removed with the prop. Returns {"control", "centre", "radius"} or None when that bone has no control."""
    import maya.api.OpenMaya as om
    from . import weapon_assembly as wa
    cmds = _cmds()
    ctrl = _control_of_bone(namespace, bone)
    if not ctrl:
        return None
    inv = om.MMatrix(cmds.getAttr(ctrl + ".worldInverseMatrix[0]"))
    bounds = _visible_bounds(cmds, om, grp, inv)
    if not bounds:
        return None
    lo, hi = bounds
    centre = [0.5 * (lo[k] + hi[k]) for k in range(3)]
    size = math.sqrt(sum((hi[k] - lo[k]) ** 2 for k in range(3)))
    radius = min(9.0, max(1.5, 0.25 * size))
    _add_curves(cmds, wa, grp, ctrl, _sphere_lines(centre, radius), PART_SHAPE % "Prop", WEAPON_PICK_COLOR)
    out = {"control": ctrl.split("|")[-1], "centre": [round(v, 3) for v in centre], "radius": round(radius, 2)}
    (log or (lambda m: None))("Prop control: a sphere on %s at the middle of the prop." % out["control"])
    return out


def _hull(points):
    """Convex hull of 2D points (monotone chain), counter clockwise, without the repeated first point."""
    pts = sorted(set((round(x, 3), round(y, 3)) for x, y in points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _outlines(points, pad=0.2):
    """The part's outline seen along each axis of the control: up to three closed polylines (3D point lists), each the
    silhouette of the points on one plane (their convex hull, pushed out by pad), placed at the middle of the part along
    the axis it is seen from. Together they trace the part from the side, the top and the front."""
    if len(points) < 3:
        return []
    lo = [min(p[k] for p in points) for k in range(3)]
    hi = [max(p[k] for p in points) for k in range(3)]
    out = []
    for k in range(3):
        i, j = [a for a in range(3) if a != k]
        hull = _hull([(p[i], p[j]) for p in points])
        if len(hull) < 3:
            continue
        cx = sum(h[0] for h in hull) / len(hull)
        cy = sum(h[1] for h in hull) / len(hull)
        mid = 0.5 * (lo[k] + hi[k])
        line = []
        for x, y in hull:
            dx, dy = x - cx, y - cy
            d = math.sqrt(dx * dx + dy * dy) or 1.0
            p = [0.0, 0.0, 0.0]
            p[i], p[j], p[k] = x + pad * dx / d, y + pad * dy / d, mid
            line.append(tuple(p))
        out.append(line + [line[0]])
    return out


def add_part_controls(grp, bench, namespace="", log=None, offset=None, scale=None):
    """Give the rig's weapon part controls their pick shapes for the weapon shown (see PART_GROUPS) and the bench
    control its group switches. Removed with the weapon.

    One set of outlines per bone and per attachment option that moves with it: each set shows when its meshes show
    (the same visibility the bench gives the option) and its group switch is on, so a swap on the bench control swaps
    the outline too, with no script running. To measure an option that is hidden now, the bench is stepped through its
    slots one option at a time and put back.
    Returns {"outlines", "sets", "unfitted", "markers", "groups": {group: {"shown", "controls"}}, "missing"}."""
    import json as _json
    import maya.api.OpenMaya as om
    from . import weapon_assembly as wa
    from . import weapon_pose
    cmds = _cmds()
    log = log or (lambda m: None)
    joints, control_of = weapon_pose._rig_maps(namespace or "")
    pre = (namespace + ":") if namespace else ""
    top = cmds.ls(grp, long=True)[0]

    def connected(plug):
        return bool(cmds.listConnections(plug, source=True, destination=False))

    # every mesh: the bone node it moves with, and the nodes above it whose visibility something drives (the gates)
    sets = {}
    for mesh in cmds.listRelatives(grp, allDescendents=True, type="mesh", fullPath=True) or []:
        if cmds.getAttr(mesh + ".intermediateObject"):
            continue
        node, bone, gates, dead = mesh, None, [], False
        while node and node != top:
            if connected(node + ".visibility"):
                gates.append(node)
            elif not cmds.getAttr(node + ".visibility"):
                dead = True                   # hidden for good (a shape the game culls)
                break
            if bone is None and cmds.attributeQuery("fo4WeaponBone", node=node, exists=True) and connected(node + ".offsetParentMatrix"):
                bone = cmds.getAttr(node + ".fo4WeaponBone")
            parent = cmds.listRelatives(node, parent=True, fullPath=True)
            node = parent[0] if parent else None
        if not dead and bone and bone != "Weapon":
            sets.setdefault((bone, tuple(sorted(gates))), []).append(mesh)

    control = {}
    report = {"outlines": 0, "sets": 0, "unfitted": 0, "markers": 0, "groups": {}, "missing": []}
    for _g, bones, _c in PART_GROUPS:
        for bone in bones:
            joint = joints.get(bone.lower())
            ctrl = None
            if joint:
                ctrl = control_of.get(joint[len(pre):] if pre and joint.startswith(pre) else joint) or control_of.get(joint)
            if ctrl and cmds.objExists(ctrl):
                control[bone] = ctrl
            else:
                report["missing"].append(bone)

    # measure each set in its control's space while its meshes are shown
    fitted = {}
    all_gates = sorted({g for _b, gates in sets for g in gates})

    def measure():
        shown = {g: bool(cmds.getAttr(g + ".visibility")) for g in all_gates}
        for key, meshes in sets.items():
            bone, gates = key
            if key in fitted or bone not in control or not all(shown[g] for g in gates):
                continue
            inv = om.MMatrix(cmds.getAttr(control[bone] + ".worldInverseMatrix[0]"))
            pts = []
            for mesh in meshes:
                parent = cmds.listRelatives(mesh, parent=True, fullPath=True)[0]
                m = om.MMatrix(cmds.getAttr(parent + ".worldMatrix[0]")) * inv
                sel = om.MSelectionList()
                sel.add(mesh)
                for p in om.MFnMesh(sel.getDagPath(0)).getPoints(om.MSpace.kObject):
                    q = p * m
                    pts.append((q.x, q.y, q.z))
            if pts and all(abs(v) < 1e5 for p in pts[:50] for v in p):
                fitted[key] = pts

    measure()
    pending = [k for k in sets if k not in fitted and k[0] in control]
    if pending:
        slots = [a for a in (cmds.listAttr(bench, userDefined=True) or [])
                 if cmds.attributeQuery(a, node=bench, attributeType=True) == "enum" and not a.startswith("controls")]
        before = {a: cmds.getAttr("%s.%s" % (bench, a)) for a in slots}
        try:
            for a in slots:
                count = len((cmds.attributeQuery(a, node=bench, listEnum=True) or [""])[0].split(":"))
                for i in range(count):
                    if i == before[a]:
                        continue
                    cmds.setAttr("%s.%s" % (bench, a), i)
                    measure()
                cmds.setAttr("%s.%s" % (bench, a), before[a])
                if all(k in fitted for k in pending):
                    break
        finally:
            for a, v in before.items():
                cmds.setAttr("%s.%s" % (bench, a), v)
    report["unfitted"] = len([k for k in sets if k not in fitted and k[0] in control])

    restore = []

    def remember(plug):
        try:
            restore.append([plug, cmds.getAttr(plug)])
        except Exception:
            pass

    def unhide_above(ctrl):
        """The rig hides the part controls above the control (an offset group driven by a switch): show it."""
        node = (cmds.listRelatives(ctrl, parent=True, fullPath=True) or [None])[0]
        while node:
            if not cmds.getAttr(node + ".visibility"):
                src = cmds.listConnections(node + ".visibility", source=True, destination=False, plugs=True) or []
                plug = src[0] if src else node + ".visibility"
                try:
                    if not cmds.getAttr(plug):
                        remember(plug)
                        cmds.setAttr(plug, 1)
                except Exception:
                    pass
            parent = cmds.listRelatives(node, parent=True, fullPath=True)
            node = parent[0] if parent else None

    for group, bones, color in PART_GROUPS:
        ctrls = [control[b] for b in bones if b in control]
        if not ctrls:
            continue
        attr = PART_ATTR % group
        keys = [k for k in fitted if k[0] in bones]
        shown = bool(keys)
        if not cmds.attributeQuery(attr, node=bench, exists=True):
            cmds.addAttr(bench, longName=attr, niceName="Controls %s" % group, attributeType="enum", enumName="Hidden:Shown",
                         defaultValue=1 if shown else 0)
            cmds.setAttr("%s.%s" % (bench, attr), 1 if shown else 0)
            cmds.setAttr("%s.%s" % (bench, attr), keyable=False, channelBox=True)
        switch = "%s.%s" % (bench, attr)
        for bone in bones:
            ctrl = control.get(bone)
            if not ctrl:
                continue
            unhide_above(ctrl)
            own = [s for s in (cmds.listRelatives(ctrl, shapes=True, fullPath=True) or [])
                   if not connected(s + ".visibility") and not connected(s + ".lodVisibility")]
            mine = [k for k in keys if k[0] == bone]
            always = any(not k[1] for k in mine)          # an outline that no option gates: it is always there
            if not mine:
                report["markers"] += 1
            set_plugs = []
            for key in mine:
                pts = fitted[key]
                lo = [min(q[k] for q in pts) for k in range(3)]
                hi = [max(q[k] for q in pts) for k in range(3)]
                pad = [max(0.25, 0.06 * (hi[k] - lo[k])) for k in range(3)]
                lines = [_box_points([lo[k] - pad[k] for k in range(3)], [hi[k] + pad[k] for k in range(3)])]
                # visibility: the group switch, and every gate above the meshes (the option chosen and attachable)
                plug = switch
                for gate in key[1]:
                    m = wa._register(cmds, grp, cmds.createNode("multDoubleLinear", name="fo4wb_pick_mdl", skipSelect=True))
                    cmds.connectAttr(plug, m + ".input1")
                    cmds.connectAttr(gate + ".visibility", m + ".input2")
                    plug = m + ".output"
                report["sets"] += 1
                set_plugs.append(plug)
                for line in lines:
                    tmp = cmds.curve(degree=1, point=line)
                    shape = cmds.listRelatives(tmp, shapes=True, fullPath=True)[0]
                    shape = cmds.parent(shape, ctrl, shape=True, relative=True)[0]
                    cmds.delete(tmp)
                    shape = cmds.rename(shape, wa._unique(cmds, PART_SHAPE % bone) + "Shape")
                    cmds.setAttr(shape + ".overrideEnabled", 1)
                    cmds.setAttr(shape + ".overrideRGBColors", 1)
                    cmds.setAttr(shape + ".overrideColorRGB", *color)
                    try:
                        cmds.setAttr(shape + ".lineWidth", 2)
                    except Exception:
                        pass
                    cmds.connectAttr(plug, shape + ".visibility", force=True)
                    wa._register(cmds, grp, shape)
                    report["outlines"] += 1
            # The rig's own small shape: shown with the group while no outline of this bone shows (a bone that moves
            # nothing of the chosen parts), hidden when one does.
            # lodVisibility, never visibility: with a control's first shape hidden through visibility, Maya's Frame
            # Selected puts the camera thousands of units away (measured 9178 against 8.9).
            for s in own:
                remember(s + ".lodVisibility")
            if own and always:
                for s in own:
                    cmds.setAttr(s + ".lodVisibility", 0)
            elif own and set_plugs:
                total = wa._register(cmds, grp, cmds.createNode("plusMinusAverage", name="fo4wb_pick_pma", skipSelect=True))
                for n, sp in enumerate(set_plugs):
                    cmds.connectAttr(sp, "%s.input1D[%d]" % (total, n))
                cond = wa._register(cmds, grp, cmds.createNode("condition", name="fo4wb_pick_cnd", skipSelect=True))
                cmds.setAttr(cond + ".operation", 2)                 # greater than
                cmds.connectAttr(total + ".output1D", cond + ".firstTerm")
                cmds.setAttr(cond + ".secondTerm", 0.5)
                cmds.setAttr(cond + ".colorIfTrueR", 0)
                cmds.connectAttr(switch, cond + ".colorIfFalseR")
                for s in own:
                    cmds.connectAttr(cond + ".outColorR", s + ".lodVisibility", force=True)
            else:
                for s in own:
                    cmds.connectAttr(switch, s + ".lodVisibility", force=True)
        report["groups"][group] = {"shown": shown, "controls": [c.split("|")[-1] for c in ctrls]}
    if not cmds.attributeQuery("fo4WeaponRestore", node=grp, exists=True):
        cmds.addAttr(grp, longName="fo4WeaponRestore", dataType="string")
    cmds.setAttr(grp + ".fo4WeaponRestore", _json.dumps(restore), type="string")
    try:
        report["weapon_control"] = add_weapon_control(grp, bench, namespace, offset, log, scale=scale)
    except Exception as e:
        log("NOTE: the weapon control sphere was not added: %s" % e)
    log("Weapon part controls: %d boxes in %d sets (one per bone and attachment option), %d bones with the rig's own shape%s; "
        "groups %s (switches on %s)." % (report["outlines"], report["sets"], report["markers"],
                                         (", %d sets not measured" % report["unfitted"]) if report["unfitted"] else "",
                                         ", ".join(report["groups"]), bench.split("|")[-1]))
    return report


VIEW_ATTR = "weaponBenchControl"   # enum on the rig's view control (View_M): Hidden, Shown. Shows or hides every WeaponBench curve.


def link_view_switch(cmds, ctrl, namespace=""):
    """The rig's view control gets the switch weaponBenchControl (Hidden, Shown; Shown when first made) the first time a
    WeaponBench control is built for that rig, and this control's curves follow it. Returns the plug, or None when the
    scene has no view control (the control then stays visible)."""
    try:
        from . import rig_utils
        view = rig_utils.view_control(namespace or "")
        if not view:
            return None
        if not cmds.attributeQuery(VIEW_ATTR, node=view, exists=True):
            cmds.addAttr(view, longName=VIEW_ATTR, niceName="Weapon Bench Control", attributeType="enum", enumName="Hidden:Shown", defaultValue=1)
            cmds.setAttr("%s.%s" % (view, VIEW_ATTR), 1)
            cmds.setAttr("%s.%s" % (view, VIEW_ATTR), keyable=False, channelBox=True)
        for s in cmds.listRelatives(ctrl, shapes=True, fullPath=True) or []:
            cmds.connectAttr("%s.%s" % (view, VIEW_ATTR), s + ".visibility", force=True)
        return "%s.%s" % (view, VIEW_ATTR)
    except Exception as e:
        cmds.warning("[F4 Toolkit] the view control's Weapon Bench switch was not set up: %s" % e)
        return None


def build_bench(entry, namespace="", view="3rd", parts=None, shading=None, lib=None, log=None):
    """Build a weapon with every option of every slot on the rig in `namespace` and its control.
    Returns (group, control, plan, report). Called by weapon_assembly.import_weapon inside its undo chunk."""
    import time
    import maya.api.OpenMaya as om
    from . import weapon_assembly as wa
    cmds = _cmds()
    log = log or (lambda m: None)
    t0 = time.time()
    lib = lib or wa.library(extra=wa.entry_folders(entry))
    choice = {}
    if parts:
        slots = slot_options(entry)
        for s in slots:
            if s["slot"] in parts:
                want = nr.game_path(parts[s["slot"]] or "").lower()
                choice[s["slot"]] = next((i for i, o in enumerate(s["options"]) if nr.game_path(o["model"]).lower() == want), 0)
    plan, plan_cached = cached_plan(entry, lib, view, choice, log)
    t_plan = time.time() - t0
    chosen = {s["slot"]: s["options"][plan.default[s["slot"]]]["model"] for s in plan.slots if s["options"][plan.default[s["slot"]]]["model"]}
    made = {}
    grp = wa.build(plan.base, namespace, entry["name"], entry["id"], view, chosen, shading=shading, prune_parts=True, made=made)
    root = cmds.ls((cmds.listConnections(grp + ".fo4WeaponRoot", source=True, destination=False) or [None])[0], long=True)[0]
    rec_maya = [made[id(n)] for n in plan.rec_nodes]

    def register(node):
        return wa._register(cmds, grp, node)

    ctrl = make_control(cmds, grp, root, entry, namespace, plan, register)
    cmds.connectAttr(ctrl + ".message", grp + ".fo4WeaponBench", force=True)
    register(ctrl)                    # removed with the weapon (weapon_assembly.remove)
    g = _Graph(cmds, ctrl, grp, register)
    # Receiver nodes that empty sockets move.
    rv = plan.receiver_values
    moved = 0
    if rv["deps"]:
        for ni in sorted({i for v in rv["table"].values() for i in v}):
            vals = {repr(v.get(ni)) for v in rv["table"].values()}
            if len(vals) > 1:
                moved += 1
                g.select_matrix(rv["deps"], {c: (True, v.get(ni)) for c, v in rv["table"].items()}, rec_maya[ni],
                                lambda v: v[1], valid_only=True)
    tag = "fo4w_%s_" % (namespace or "root")
    sg_grey = wa._material(cmds)
    sg_glass = wa._material(cmds, glass=True)
    n_opts = n_switch = 0
    for (slot, idx), op in sorted(plan.options.items()):
        deps = op["deps"]
        for inst in op["instances"]:
            table = inst["table"]
            sub = {}
            parent = rec_maya[inst["anchor"]]
            follow = inst.get("follow")
            if follow:
                # per bone: the bone's parent at rest -> a node the bone drives (weapon_assembly.drive), starting at
                # the bone's rest local (what stays when the rig has no such bone) -> ... -> the option
                for k, bone in enumerate(follow.split("/")):
                    fp = cmds.createNode("transform", name=wa._unique(cmds, tag + "Follow" + bone), parent=parent, skipSelect=True)
                    fp = cmds.ls(fp, long=True)[0]
                    g.select_matrix(deps, table, fp, lambda v, k=k: v[5][1][k][0] if v[5] else None)
                    bp = cmds.createNode("transform", name=wa._unique(cmds, tag + bone + "Follow"), parent=fp, skipSelect=True)
                    bp = cmds.ls(bp, long=True)[0]
                    g.select_matrix(deps, table, bp, lambda v, k=k: v[5][1][k][1] if v[5] else None)
                    cmds.addAttr(bp, longName="fo4WeaponBone", dataType="string")
                    cmds.setAttr(bp + ".fo4WeaponBone", bone, type="string")
                    cmds.addAttr(bp, longName="fo4NifName", dataType="string")
                    cmds.setAttr(bp + ".fo4NifName", bone, type="string")
                    parent = bp
            top = wa.make_tree(cmds, om, inst["root"], parent, tag, shading, sg_grey, sg_glass, sub, prune_parts=True)
            for a, v in (("fo4WeaponSlot", slot), ("fo4WeaponOption", op["label"])):
                cmds.addAttr(top, longName=a, dataType="string")
                cmds.setAttr("%s.%s" % (top, a), v, type="string")
            n_opts += 1
            if not inst["root"].bone:
                n_switch += g.select_matrix(deps, table, top, (lambda v: v[5][2]) if follow else (lambda v: v[2])) > 1
            # nodes inside the option that empty sockets move (a front sight to the end of a long barrel)
            nodes = Plan._subtree(inst["root"])
            for ni in sorted({i for v in table.values() if v[0] for i in v[3]}):
                vals = {v[3].get(ni) for v in table.values() if v[0]}
                if len(vals) > 1 and ni < len(nodes) and id(nodes[ni]) in sub:
                    # a combination where the option does not attach has no locals (None): it holds no value there
                    g.select_matrix(deps, {c: (v[0], v[3].get(ni) if v[3] else None) for c, v in table.items()}, sub[id(nodes[ni])],
                                    lambda v: v[1])
            # visibility: chosen, and attachable here in the current combination of its dependencies
            cond = g.condition(slot, idx)
            if any(not v[0] for v in table.values()):
                valid = [g.product(list(zip(deps, c))) for c, v in table.items() if v[0]]
                valid = [p for p in valid if p]
                m = register(cmds.createNode("multDoubleLinear", name="fo4wb_vis_mdl", skipSelect=True))
                cmds.connectAttr(cond, m + ".input1")
                if valid:
                    cmds.connectAttr(g.total(valid), m + ".input2")
                cmds.connectAttr(m + ".output", top + ".visibility", force=True)
            else:
                cmds.connectAttr(cond, top + ".visibility", force=True)
    info = {"weapon": entry["id"], "name": entry["name"], "view": view, "namespace": namespace or "",
            "receiver": plan.rec_path, "slots": [{"slot": s["slot"], "default": plan.default[s["slot"]],
                                                   "options": [{"label": o["label"], "model": o["model"]} for o in s["options"]]}
                                                  for s in plan.slots],
            "warnings": plan.warnings, "dropped": plan.dropped}
    cmds.setAttr(ctrl + "." + INFO_ATTR, json.dumps(info), type="string")
    report = {"slots": len(plan.slots), "options": sum(len(s["options"]) for s in plan.slots), "option_trees": n_opts,
              "assemblies": plan.assemblies, "moved_receiver_nodes": moved, "seconds_plan": round(t_plan, 3),
              "plan_from_cache": plan_cached,
              "seconds": round(time.time() - t0, 3), "warnings": plan.warnings, "control": ctrl}
    log("Weapon bench %s: %d slots, %d options, %d option trees built (%.2f s)." % (ctrl.split("|")[-1], report["slots"],
                                                                                   report["options"], n_opts, report["seconds"]))
    return grp, ctrl, plan, report


# --------------------------------------------------------------------------- queries and changes

def _info(node):
    cmds = _cmds()
    return json.loads(cmds.getAttr(node + "." + INFO_ATTR) or "{}")


def control_of(group):
    cmds = _cmds()
    if group and cmds.attributeQuery("fo4WeaponBench", node=group, exists=True):
        c = cmds.listConnections(group + ".fo4WeaponBench", source=True, destination=False) or []
        return cmds.ls(c[0], long=True)[0] if c else None
    return None


def group_of(node):
    cmds = _cmds()
    c = cmds.listConnections(node + ".fo4WeaponGroup", source=True, destination=False) or []
    return cmds.ls(c[0], long=True)[0] if c else None


def list_weapons():
    """[{"control", "group", "namespace", "id", "name", "view", "loadout"}] for every bench control."""
    cmds = _cmds()
    out = []
    for n in cmds.ls(NAME_PREFIX + "*", type="transform", long=True) or []:
        if not cmds.attributeQuery(INFO_ATTR, node=n, exists=True):
            continue
        info = _info(n)
        out.append({"control": n, "group": group_of(n), "namespace": info.get("namespace", ""), "id": info.get("weapon"),
                    "name": info.get("name"), "view": info.get("view"), "loadout": get_loadout(n)})
    return out


def get_loadout(node):
    """{slot: option label} of a bench control (its enums are the current choice)."""
    cmds = _cmds()
    info = _info(node)
    out = {}
    for s in info.get("slots", []):
        i = int(cmds.getAttr("%s.%s" % (node, s["slot"])))
        out[s["slot"]] = s["options"][i]["label"] if 0 <= i < len(s["options"]) else None
    return out


def get_models(node):
    """{slot: part file or ""} of the current choice."""
    cmds = _cmds()
    info = _info(node)
    return {s["slot"]: s["options"][int(cmds.getAttr("%s.%s" % (node, s["slot"])))]["model"] for s in info.get("slots", [])}


def set_loadout(node, loadout):
    """Choose options: {slot: label, index or part file}. Unknown slots or options raise KeyError.
    One undo step. Returns the new loadout."""
    cmds = _cmds()
    info = _info(node)
    slots = {s["slot"]: s for s in info.get("slots", [])}
    plan = []
    for slot, want in loadout.items():
        s = slots.get(slot)
        if s is None:
            raise KeyError("%s has no slot %r (slots: %s)" % (node.split("|")[-1], slot, ", ".join(slots)))
        if isinstance(want, int):
            idx = want
        else:
            w = str(want or "").lower()
            idx = next((i for i, o in enumerate(s["options"]) if o["label"].lower() == w or (o["model"] and nr.game_path(o["model"]).lower() == nr.game_path(w).lower())
                        or (not o["model"] and w in ("", "none"))), None)
        if idx is None or not 0 <= idx < len(s["options"]):
            raise KeyError("slot %s has no option %r (options: %s)" % (slot, want, ", ".join(o["label"] for o in s["options"])))
        plan.append((slot, idx))
    cmds.undoInfo(openChunk=True, chunkName="FO4 weapon loadout")
    try:
        for slot, idx in plan:
            cmds.setAttr("%s.%s" % (node, slot), idx)
    finally:
        cmds.undoInfo(closeChunk=True)
    return get_loadout(node)


def active_nodes(group):
    """Long names of the transforms of a weapon group that are shown with the current choice
    (every option root visible up the chain)."""
    cmds = _cmds()
    out = []
    root = cmds.ls((cmds.listConnections(group + ".fo4WeaponRoot", source=True, destination=False) or [None])[0], long=True)[0]

    def walk(n, on):
        if cmds.attributeQuery("fo4WeaponOption", node=n, exists=True) and not cmds.getAttr(n + ".visibility"):
            on = False
        if on:
            out.append(n)
        for c in cmds.listRelatives(n, children=True, type="transform", fullPath=True) or []:
            walk(c, on)
    walk(root, True)
    return out


# --------------------------------------------------------------------------- catalogue data

def update_catalogue(path=None, log=print):
    """Write slot_empty into the catalogue from the game's mods: for each plugin weapon, the slots the
    game can leave without a mesh (a mod with no model on that attach point, such as
    mod_HuntingRifle_Barrel_Short or mod_Null_Muzzle), labelled with that mod's name (the default
    template's mod first). Needs the game's plugins (user setting game_data_folder).

        python -m maya_fo4.weapon_control --update-catalogue
    """
    from . import plugin_reader as pr, weapon_assembly as wa
    path = path or wa.CATALOGUE
    data = (wa._game_data_folders() or [""])[0]
    masters = [os.path.join(data, m) for m in ("Fallout4.esm", "DLCRobot.esm", "DLCworkshop01.esm", "DLCCoast.esm", "DLCworkshop02.esm",
                                               "DLCworkshop03.esm", "DLCNukaWorld.esm") if data and os.path.isfile(os.path.join(data, m))]
    if not masters:
        raise RuntimeError("Set the Fallout 4 Data folder (game_data_folder) first.")
    strings = [os.path.join(data, "Fallout4 - Interface.ba2")]
    lo = pr.LoadOrder(masters, strings_sources=[s for s in strings if os.path.isfile(s)])
    index = lo.mod_index()
    cat = json.load(open(path, encoding="utf-8"))
    changed = 0
    for e in cat["weapons"]:
        p = e.get("plugin") or {}
        rec = lo.edid.get(("WEAP", (p.get("weapon") or "").lower()))
        if rec is None:
            continue
        setup = lo.weapon_setup(rec, index)
        template = set(m.lower() for m in p.get("mods") or [])
        slots = {s["name"] for s in e.get("sockets") or []}
        empty = {}
        for ap, mods in setup["mods"].items():
            tail = ap.replace("ap_gun_", "").replace("ap_", "")
            slot = next((s for s in slots if s.lower() == tail.lower()), None)
            if slot is None or slot in EXCLUDE_SLOTS:
                continue
            nomodel = [m for m in mods if not m["model"]]
            if not nomodel:
                continue
            nomodel.sort(key=lambda m: (m["edid"].lower() not in template, m["edid"]))
            empty[slot] = nomodel[0]["name"] or NONE_LABEL
        if e.get("slot_empty") != empty:
            e["slot_empty"] = empty
            changed += 1
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cat, fh, indent=1)
    log("slot_empty written for %d weapons (%d changed)" % (sum(1 for e in cat["weapons"] if e.get("slot_empty")), changed))
    return changed


if __name__ == "__main__":
    import sys
    if "--update-catalogue" in sys.argv:
        update_catalogue()
    else:
        print(__doc__)
