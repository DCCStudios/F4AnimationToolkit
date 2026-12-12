"""Read-only reader for Fallout 4 plugin files (.esm, .esp, .esl): the records the weapon tools use.

    from maya_fo4 import plugin_reader as pr
    lo = pr.LoadOrder([r"...\\Fallout4.esm", r"...\\DLCCoast.esm", r"...\\MyGuns.esp"])
    for w in lo.weapons():                 # every WEAP record, later plugins win
        setup = lo.weapon_setup(w)         # receiver model, mods per attach point, default mods

Format, as read here (and checked on Fallout4.esm, the DLC masters and the test mods):
  file     a TES4 record (header), then top level groups
  record   char[4] type, u32 data size, u32 flags, u32 form ID, u32 version control,
           u16 form version, u16 unknown; data (zlib after a u32 size when flag 0x40000 is set)
  group    "GRUP", u32 group size (with its 24-byte header), char[4] label, u32 group type, ...
  field    char[4] tag, u16 size; an XXXX field gives the next field's u32 size
  form ID  top byte indexes the plugin's master list (MAST fields in TES4); an index equal to
           the number of masters means the plugin itself. Records are keyed globally by
           (file name in lower case, low 24 bits).
  strings  a localized plugin (TES4 flag 0x80) stores names as u32 string IDs into
           Strings\\<plugin>_en.STRINGS (loose, or in the plugin's archives: Fallout4 - Interface.ba2,
           the DLC Main archives, <plugin> - Main.ba2)

Records parsed: WEAP, OMOD, KYWD, STAT (first person model objects), MISC (loose mods), COBJ is
not needed. Nothing is ever written to a plugin.

WEAP fields used: EDID, FULL, MODL (third person model), WNAM (first person model object, a
STAT), KWDA (keywords; the "ma_" ones say which mods fit), APPR (attach parent slots), DNAM
(animation type at byte 54), OBTE/OBTF/FULL/OBTS/STOP (object templates; the one with the
Default flag is what the game spawns for the base form), NNAM (embedded weapon mod).
OMOD fields used: EDID, FULL, MODL (the part model), DATA (include count, property count, form
type, attach point keyword, attach parent slots, includes), MNAM (target keywords), LNAM (loose
mod), FLTR (filter keyword name).
"""
import os
import struct
import zlib

ANIM_TYPES = {0: "HandToHandMelee", 1: "OneHandSword", 2: "OneHandDagger", 3: "OneHandAxe", 4: "OneHandMace",
              5: "TwoHandSword", 6: "TwoHandAxe", 7: "Bow", 8: "Staff", 9: "Gun", 10: "Grenade", 11: "Mine"}
WANT = ("WEAP", "OMOD", "KYWD", "STAT", "MISC")
COUNT_FIXES = []        # records whose stored include count disagreed with their data (reported by tests)


class PluginError(Exception):
    pass


def fields(data):
    """[(tag, bytes)] of a record's data."""
    out, p, big = [], 0, None
    n = len(data)
    while p + 6 <= n:
        tag = data[p:p + 4].decode("latin-1")
        size = struct.unpack_from("<H", data, p + 4)[0]
        p += 6
        if tag == "XXXX":
            big = struct.unpack_from("<I", data, p)[0]
            p += size
            continue
        if big is not None:
            size, big = big, None
        out.append((tag, data[p:p + size]))
        p += size
    return out


def zstr(b):
    return b.split(b"\0")[0].decode("cp1252", "replace")


class Record(object):
    __slots__ = ("type", "flags", "raw_id", "plugin", "fields", "key")

    def __init__(self, rtype, flags, raw_id, plugin, flds):
        self.type = rtype
        self.flags = flags
        self.raw_id = raw_id
        self.plugin = plugin
        self.fields = flds
        self.key = plugin.resolve(raw_id)

    def get(self, tag, default=None):
        for t, v in self.fields:
            if t == tag:
                return v
        return default

    def all(self, tag):
        return [v for t, v in self.fields if t == tag]

    @property
    def edid(self):
        v = self.get("EDID")
        return zstr(v) if v else ""

    def form_id_text(self):
        return "%s:%06X" % (self.key[0], self.key[1])

    def ref(self, raw):
        """Global key of a form ID read from this record's data."""
        return self.plugin.resolve(raw)


class Plugin(object):
    """One plugin file. records[type] -> [Record] for the types in WANT."""

    def __init__(self, path, types=WANT, strings_sources=()):
        self.path = path
        self.name = os.path.basename(path)
        self.lname = self.name.lower()
        self.records = {t: [] for t in types}
        self.masters = []
        self._strings = None
        self._strings_sources = list(strings_sources)
        with open(path, "rb") as f:
            head = f.read(24)
            if head[:4] != b"TES4":
                raise PluginError("%s is not a Fallout 4 plugin" % path)
            size, flags = struct.unpack_from("<II", head, 4)
            self.flags = flags
            self.localized = bool(flags & 0x80)
            self.light = bool(flags & 0x200) or self.lname.endswith(".esl")
            hdr = f.read(size)
            for tag, val in fields(hdr):
                if tag == "MAST":
                    self.masters.append(zstr(val).lower())
            want = set(t.encode() for t in types)
            while True:
                gh = f.read(24)
                if len(gh) < 24:
                    break
                if gh[:4] != b"GRUP":
                    raise PluginError("%s: expected a group at %d" % (path, f.tell() - 24))
                gsize = struct.unpack_from("<I", gh, 4)[0]
                label = gh[8:12]
                if label not in want:
                    f.seek(gsize - 24, 1)
                    continue
                self._read_group(f, f.tell() + gsize - 24, label.decode())

    def _read_group(self, f, end, label):
        while f.tell() < end:
            rh = f.read(24)
            rtype = rh[:4]
            dsize, flags, raw = struct.unpack_from("<III", rh, 4)
            if rtype == b"GRUP":
                continue                      # nested groups: their records follow inline
            data = f.read(dsize)
            if flags & 0x40000:
                try:
                    data = zlib.decompress(data[4:])
                except zlib.error:
                    continue
            t = rtype.decode("latin-1")
            if t in self.records:
                self.records[t].append(Record(t, flags, raw, self, fields(data)))

    def resolve(self, raw):
        idx = raw >> 24
        obj = raw & 0xFFFFFF
        if idx < len(self.masters):
            return (self.masters[idx], obj)
        if self.light:
            obj &= 0xFFF
        return (self.lname, obj)

    # ---- strings
    def string(self, value):
        """The text of a FULL-like field (a string ID in a localized plugin)."""
        if value is None:
            return ""
        if not self.localized:
            return zstr(value)
        if len(value) < 4:
            return ""
        sid = struct.unpack_from("<I", value, 0)[0]
        if sid == 0:
            return ""
        return self._load_strings().get(sid, "")

    def _load_strings(self):
        if self._strings is None:
            self._strings = {}
            base = os.path.splitext(self.lname)[0]
            name = "strings\\%s_en.strings" % base
            data = None
            loose = os.path.join(os.path.dirname(self.path), "Strings", "%s_en.STRINGS" % base)
            if os.path.isfile(loose):
                with open(loose, "rb") as fh:
                    data = fh.read()
            else:
                from . import ba2_reader as ba
                for arc_path in self._strings_sources:
                    try:
                        arc = ba.open_archive(arc_path)
                    except Exception:
                        continue
                    if name in arc.entries:
                        data = arc.read(name)
                        break
            if data:
                count, _size = struct.unpack_from("<II", data, 0)
                base_off = 8 + 8 * count
                for i in range(count):
                    sid, off = struct.unpack_from("<II", data, 8 + 8 * i)
                    p = base_off + off
                    e = data.index(b"\0", p)
                    self._strings[sid] = data[p:e].decode("cp1252", "replace")
        return self._strings


# --------------------------------------------------------------------------- parsed views

def _ids(b, plugin):
    return [plugin.resolve(struct.unpack_from("<I", b, 4 * i)[0]) for i in range(len(b) // 4)]


def parse_omod_data(b, plugin):
    """OMOD DATA: {"form_type", "attach_point", "attach_parent_slots", "includes", "property_count"}.

    Layout: u32 include count, u32 property count, u8 unknown, u8 unknown, char[4] form type,
    u8 max rank, u8 level tier offset, u32 attach point keyword, u32 count + attach parent
    slot keywords, u32 count + items of 8 bytes, includes of 7 bytes (u32 mod, u8 attach point
    index, u8 optional, u8 don't use all), properties of 24 bytes.
    """
    inc_n, prop_n = struct.unpack_from("<II", b, 0)
    form_type = b[10:14].decode("latin-1")
    ap = struct.unpack_from("<I", b, 16)[0]
    p = 20
    n = struct.unpack_from("<I", b, p)[0]
    p += 4
    slots = [plugin.resolve(struct.unpack_from("<I", b, p + 4 * i)[0]) for i in range(n)]
    p += 4 * n
    n_items = struct.unpack_from("<I", b, p)[0]
    p += 4 + 8 * n_items
    if p + 7 * inc_n + 24 * prop_n != len(b):
        rest = len(b) - p - 24 * prop_n
        if rest >= 0 and rest % 7 == 0:
            COUNT_FIXES.append("OMOD DATA: %d includes counted, %d stored" % (inc_n, rest // 7))
            inc_n = rest // 7                  # a mod plugin's include count that disagrees with the data
    includes = []
    for _ in range(inc_n):
        mod, api, opt, dua = struct.unpack_from("<IBBB", b, p)
        includes.append({"mod": plugin.resolve(mod), "optional": bool(opt)})
        p += 7
    props = []
    for _ in range(prop_n):
        props.append(b[p:p + 24])
        p += 24
    if p != len(b):
        raise PluginError("OMOD DATA parsed %d of %d bytes" % (p, len(b)))
    return {"form_type": form_type, "attach_point": plugin.resolve(ap) if ap else None, "attach_parent_slots": slots,
            "includes": includes, "property_count": prop_n, "properties": props}


def parse_templates(rec):
    """Object templates of a WEAP: [{"name", "default", "includes": [{"mod", "optional"}], "keywords", "levels"}]."""
    out = []
    cur = None
    for tag, val in rec.fields:
        if tag == "OBTE":
            continue
        if tag == "OBTF":
            cur = {"name": "", "editor_only": True}
        elif tag == "FULL" and cur is not None and "includes" not in cur:
            cur["name"] = rec.plugin.string(val)
        elif tag == "OBTS":
            cur = cur or {"name": ""}
            b = val
            inc_n, prop_n = struct.unpack_from("<II", b, 0)
            lmin, lmax = b[8], b[10]
            default = bool(b[14])
            # keyword count: u8 at 15 (checked against the record size), keywords, then two bytes
            kw_n = b[15]
            p = 16
            if p + 4 * kw_n + 2 + 7 * inc_n + 24 * prop_n != len(b):
                # Some mod plugins carry an include count that disagrees with the data (seen: 7
                # counted, 6 stored). Trust the field size when it divides evenly.
                rest = len(b) - (p + 4 * kw_n + 2) - 24 * prop_n
                if rest >= 0 and rest % 7 == 0:
                    COUNT_FIXES.append("OBTS %s: %d includes counted, %d stored" % (rec.edid, inc_n, rest // 7))
                    inc_n = rest // 7
                else:
                    raise PluginError("OBTS of %s does not add up" % rec.edid)
            kws = [rec.plugin.resolve(struct.unpack_from("<I", b, p + 4 * i)[0]) for i in range(kw_n)]
            p += 4 * kw_n + 2
            includes = []
            for _ in range(inc_n):
                mod, api, opt, dua = struct.unpack_from("<IBBB", b, p)
                includes.append({"mod": rec.plugin.resolve(mod), "optional": bool(opt)})
                p += 7
            cur.update(default=default, includes=includes, keywords=kws, levels=[lmin, lmax], property_count=prop_n)
            out.append(cur)
            cur = None
        elif tag == "STOP":
            cur = None
    return out


class LoadOrder(object):
    """Plugins in load order (masters first). Later plugins override earlier records."""

    def __init__(self, paths, strings_sources=None, types=WANT):
        self.plugins = []
        self.by_key = {}
        self.edid = {}
        for path in paths:
            arcs = list(strings_sources or [])
            folder = os.path.dirname(path)
            stem = os.path.splitext(os.path.basename(path))[0]
            for f in os.listdir(folder) if os.path.isdir(folder) else []:
                fl = f.lower()
                if fl.endswith(".ba2") and fl.startswith(stem.lower()):
                    arcs.append(os.path.join(folder, f))
            pl = Plugin(path, types, arcs)
            self.plugins.append(pl)
            for t, recs in pl.records.items():
                for r in recs:
                    self.by_key[r.key] = r
                    if r.edid:
                        self.edid[(t, r.edid.lower())] = r

    def get(self, key):
        return self.by_key.get(key)

    def records(self, rtype):
        seen = {}
        for pl in self.plugins:
            for r in pl.records.get(rtype, []):
                seen[r.key] = self.by_key[r.key]
        return list(seen.values())

    def keyword(self, key):
        r = self.by_key.get(key)
        return r.edid if r is not None else ("%s:%06X" % key if key else "")

    def name(self, rec):
        v = rec.get("FULL")
        return rec.plugin.string(v) if v is not None else ""

    def model(self, rec):
        v = rec.get("MODL")
        return model_path(zstr(v)) if v else ""

    # ---- weapons and mods
    def weapons(self):
        return [r for r in self.records("WEAP")]

    def omods(self):
        return [r for r in self.records("OMOD")]

    def omod_info(self, rec):
        data = rec.get("DATA")
        info = {"edid": rec.edid, "name": self.name(rec), "model": self.model(rec), "key": rec.key,
                "plugin": rec.plugin.name, "form_type": None, "attach_point": "", "attach_parent_slots": [],
                "includes": [], "targets": [], "loose_mod": None}
        if data:
            try:
                d = parse_omod_data(data, rec.plugin)
                info.update(form_type=d["form_type"], attach_point=self.keyword(d["attach_point"]) if d["attach_point"] else "",
                            attach_parent_slots=[self.keyword(k) for k in d["attach_parent_slots"]], includes=d["includes"],
                            property_count=d["property_count"])
            except (PluginError, struct.error) as e:
                info["error"] = str(e)
        m = rec.get("MNAM")
        if m:
            info["targets"] = [self.keyword(k) for k in _ids(m, rec.plugin)]
        ln = rec.get("LNAM")
        if ln and len(ln) >= 4:
            info["loose_mod"] = rec.plugin.resolve(struct.unpack_from("<I", ln, 0)[0])
        return info

    def weapon_info(self, rec):
        info = {"edid": rec.edid, "name": self.name(rec), "model": self.model(rec), "key": rec.key, "plugin": rec.plugin.name,
                "model_1st": "", "keywords": [], "attach_parent_slots": [], "anim_type": None, "templates": []}
        w = rec.get("WNAM")
        if w and len(w) >= 4:
            st = self.by_key.get(rec.plugin.resolve(struct.unpack_from("<I", w, 0)[0]))
            if st is not None:
                info["model_1st"] = self.model(st)
        k = rec.get("KWDA")
        if k:
            info["keywords"] = [self.keyword(x) for x in _ids(k, rec.plugin)]
        a = rec.get("APPR")
        if a:
            info["attach_parent_slots"] = [self.keyword(x) for x in _ids(a, rec.plugin)]
        d = rec.get("DNAM")
        if d and len(d) > 54:
            info["anim_type"] = ANIM_TYPES.get(d[54], d[54])
        try:
            info["templates"] = parse_templates(rec)
        except (PluginError, struct.error, IndexError) as e:
            info["template_error"] = str(e)
        n = rec.get("NNAM")
        if n and len(n) >= 4:
            info["embedded_mod"] = rec.plugin.resolve(struct.unpack_from("<I", n, 0)[0])
        return info

    def expand_mods(self, keys, depth=0):
        """OMOD keys with their included mods, depth first, without repeats."""
        out = []
        for k in keys:
            if k in out:
                continue
            out.append(k)
            r = self.by_key.get(k)
            if r is None or r.type != "OMOD" or depth > 6:
                continue
            inc = [i["mod"] for i in self.omod_info(r)["includes"]]
            for x in self.expand_mods(inc, depth + 1):
                if x not in out:
                    out.append(x)
        return out

    def weapon_setup(self, rec, mod_index=None):
        """What a weapon is made of, from its records:
        {"weapon": weapon_info, "default_mods": [omod_info], "mods": {attach point: [omod_info]},
         "templates": [{"name", "default", "mods": [omod_info]}]}.
        mods per attach point: the WEAP-type OMODs whose target keywords meet the weapon's keywords.
        """
        info = self.weapon_info(rec)
        kws = set(info["keywords"])
        mod_index = mod_index if mod_index is not None else self.mod_index()
        per_ap = {}
        for om in mod_index:
            if om["form_type"] != "WEAP" or not (set(om["targets"]) & kws):
                continue
            per_ap.setdefault(om["attach_point"] or "(none)", []).append(om)
        templates = []
        for t in info["templates"]:
            keys, random = self.template_mods([i["mod"] for i in t["includes"]])
            mods = [self.omod_info(self.by_key[k]) for k in keys if k in self.by_key]
            templates.append({"name": t.get("name", ""), "default": t.get("default", False), "mods": mods,
                              "levels": t.get("levels"), "random": random})
        default = next((t for t in templates if t["default"]), templates[0] if templates else None)
        chosen = default
        if default is not None and default["random"]:
            # The Default template picks parts at random (mod collections). Use the fixed setup the
            # plugin offers: a template called Standard, else the first one with no collection.
            fixed = [t for t in templates if not t["random"]]
            chosen = next((t for t in fixed if t["name"].lower() == "standard"), fixed[0] if fixed else default)
        return {"weapon": info, "mods": per_ap, "templates": templates, "default_mods": chosen["mods"] if chosen else [],
                "default_template": chosen["name"] if chosen else "", "default_flagged": default["name"] if default else "",
                "default_random": bool(default and default["random"]), "chosen_random": bool(chosen and chosen["random"])}

    def template_mods(self, keys, depth=0):
        """(OMOD keys a template applies, whether any is a random pick). A mod collection (an OMOD
        with no model that includes two or more mods) gives one mod at random in the game; its first
        mod is used here and the template counts as random."""
        out, random = [], False
        for k in keys:
            r = self.by_key.get(k)
            if r is None or r.type != "OMOD":
                continue
            info = self.omod_info(r)
            inc = [i["mod"] for i in info["includes"]]
            if not info["model"] and len(inc) >= 2:
                random = True
                inc = inc[:1]
            elif k not in out:
                out.append(k)
            if depth < 6 and inc:
                sub, rnd = self.template_mods(inc, depth + 1)
                random = random or rnd
                out += [x for x in sub if x not in out]
        return out, random

    def mod_index(self):
        if not hasattr(self, "_mod_index"):
            self._mod_index = [self.omod_info(r) for r in self.omods()]
        return self._mod_index


def model_path(m):
    """A model field as a data path 'meshes\\...' in lower case."""
    m = (m or "").replace("/", "\\").strip().strip("\\").lower()
    if not m:
        return ""
    return m if m.startswith("meshes\\") else "meshes\\" + m


def masters_of(path):
    """The master files a plugin names, in order (lower case)."""
    with open(path, "rb") as f:
        head = f.read(24)
        if head[:4] != b"TES4":
            raise PluginError("%s is not a plugin" % path)
        size = struct.unpack_from("<I", head, 4)[0]
        return [zstr(v).lower() for t, v in fields(f.read(size)) if t == "MAST"]


def load_order_for(plugin_paths, data_folders, extra_archives=()):
    """Paths of the plugins with their masters first, masters found in the data folders.
    Returns (paths, missing master names)."""
    order, missing = [], []

    def find(name):
        for d in data_folders:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        return None

    def add(path):
        if any(os.path.normcase(path) == os.path.normcase(x) for x in order):
            return
        for m in masters_of(path):
            mp = find(m)
            if mp:
                add(mp)
            elif m not in missing:
                missing.append(m)
        order.append(path)

    for p in plugin_paths:
        add(p)
    return order, missing
