"""Textures and materials of Fallout 4 shapes, shown in Maya's Viewport 2.0.

    from maya_fo4 import materials as mt
    lib = mt.asset_library()                       # loose folders first, then the game archives
    spec = mt.shape_material(nif, shape, lib)      # what the game would use for this shape
    ctx = mt.ShadingContext(lib)                   # one per import: reuses shaders, keeps a report
    sg = ctx.shading_group(cmds, spec)

Where a shape's look comes from:
  * the shader property's name, when it names a .bgsm or .bgem file: its textures and flags
  * otherwise the BSShaderTextureSet slots (0 diffuse, 1 normal, 2 glow, 7 smooth spec), the
    NiAlphaProperty (bit 0 blend, bit 9 test, threshold) and the shader's double sided flag

Sources, in order: folders given for this import (a mod folder), the folders of
weapon_assembly.default_sources() (mesh and mod folders of the user settings), the user's
extracted material and texture folders (user setting texture_folders), the game's Data folder,
the textures shipped with the package (data\\weapons\\textures, see ship_catalogue_textures),
then .ba2 files inside the given folders, then the game archives (materials in Fallout4 -
Materials and the DLC Main archives, textures in Fallout4 - Textures1..9 and the DLC Textures
archives, which are DX10 archives). Every location is a user setting (user_paths); everything
is read only. Loose folders come before archives, so the shipped copy wins over the game
archives, and a texture the shipped copy lacks comes from the game files.

Converted files go to the texture cache, user_paths.texture_cache_folder():
<toolkit data folder>\\texcache, by default Documents\\maya\\fo4_toolkit\\texcache, outside the
package. Shipped textures need no cache: a shipped DDS is used in place, and a shipped conversion
(normal map, cut-out, palette) is found through data\\weapons\\textures\\index.json.

Maya reads BC1, BC2, BC3, BC5, BC7 and BGRA DDS files itself (checked with MImage against our
decoders, see tests\\test_weapon_dds_maya.py), so most textures are used as DDS: a loose file in
place, an archive texture as a DDS rebuilt in the cache. Three cases are converted to PNG with
our decoders, top mip or the first mip under the size cap:
  * normal maps: Fallout 4 stores X and Y (BC5) with Z rebuilt by the shader. Z is rebuilt here
    and Y is inverted, because the game's tangent space has +Y toward the texture's bottom
    (the NIF's stored tangent follows +V of the file's UVs) while Maya, with V flipped on import,
    has +Y toward the top.
  * diffuse maps of alpha tested materials: alpha becomes 0 or 255 at the material's threshold,
    so Viewport 2.0 draws a cut-out instead of a blend
  * anything in a format Maya does not take (BC4, BC6H, R8, R8G8)
The cache key holds the source path, its size and modified time, the role and the size cap.

Shader per material path (shared by every shape using it): a lambert with diffuse 1, the diffuse
map as color, the normal map through bump2d (tangent space normals), incandescence from a glow
map (effect materials: the tinted texture, unlit), transparency from the diffuse alpha when the
material tests or blends alpha, UV offset and scale on a place2dTexture. The smooth spec map is not
used. Measured under Viewport 2.0's default light: the standardSurface used before drew weapons at
0.34 to 0.40 of this lambert in Maya 2025's default ACES view, so dark gun metal read as black. Glass, refraction and heat haze shapes keep the see-through grey material. A
shape whose diffuse texture cannot be found gets the grey material and is reported. The diffuse and
glow file nodes get the texture's mean color as defaultColor, so a weapon keeps its color with
textures off (texture_average; shipped textures carry the mean in index.json).
"""
import hashlib
import json
import os
import time

from . import ba2_reader as ba
from . import dds_reader as dr
from . import material_file as mf
from . import user_paths

VERSION = 3                         # bump to invalidate cached conversions
TEX_MAX_VAR = "fo4WeaponTextureMax"
TEXTURED_VAR = "fo4WeaponTextured"
DEFAULT_MAX = 1024
HERE = os.path.dirname(os.path.abspath(__file__))
# Textures and materials of the catalogue weapons shipped with the package (ship_catalogue_textures):
# game paths mirrored (materials\..., textures\...), plus converted\ and index.json.
PACKAGED = os.path.join(HERE, "data", "weapons", "textures")    # where ship_catalogue_textures writes them
SHIPPED_INDEX = "index.json"


def shipped_folder():
    """Where the shipped textures are read from: the setting weapon_textures_folder (the installer sets it when it
    leaves the textures in the release folder, --textures in-place), else the package's own copy."""
    try:
        folder = user_paths.location("weapon_textures_folder")
    except Exception:
        folder = ""
    return folder if folder and os.path.isdir(folder) else PACKAGED


SHIPPED = shipped_folder()


def shipped_folders():
    """The folders with textures in the shipped layout that exist now: the shipped folder (Full form, or
    weapon_textures_folder) and the textures fetched from the game into the toolkit data folder (Fetch buttons of the
    weapon browser). None of them is required: a Lite package has neither until the user fetches."""
    out = []
    for f in (shipped_folder(), user_paths.fetched_textures_folder()):
        # A folder counts once it holds the shipped layout (an index, or a textures or materials folder); an empty one
        # (a Lite package, nothing fetched yet) is no source.
        has = f and any(os.path.exists(os.path.join(f, x)) for x in (SHIPPED_INDEX, "textures", "materials"))
        if has and os.path.normcase(os.path.abspath(f)) not in [os.path.normcase(os.path.abspath(x)) for x in out]:
            out.append(f)
    return out
GAME_ARCHIVES = (["Fallout4 - Materials.ba2"] + ["Fallout4 - Textures%d.ba2" % i for i in range(1, 10)] +
                 ["%s - %s.ba2" % (d, k) for d in ("DLCRobot", "DLCCoast", "DLCNukaWorld", "DLCworkshop01",
                                                   "DLCworkshop02", "DLCworkshop03") for k in ("Main", "Textures")])
MAT_ATTR = "fo4WeaponMaterial"
# DXGI formats Maya's DDS reader takes as they are (BC1 to BC3, BC5, BC7 with their sRGB forms, BGRA, RGBA).
MAYA_DDS_FORMATS = (71, 72, 74, 75, 77, 78, 83, 84, 87, 88, 91, 98, 99, 28, 29)
# The viewport shader of textured shapes. Part of the shading group key, so a scene that still holds
# the older standardSurface groups gets new lambert groups on the next import instead of reusing them.
SHADER = "lambert"


def option(name, default):
    try:
        import maya.cmds as cmds
        if cmds.optionVar(exists=name):
            return cmds.optionVar(q=name)
    except Exception:
        pass
    return default


def texture_max():
    """The size cap for textures (largest side, pixels). 0 means no cap."""
    try:
        return int(os.environ.get("FO4_TEXTURE_MAX") or option(TEX_MAX_VAR, DEFAULT_MAX))
    except ValueError:
        return DEFAULT_MAX


def textured_default():
    return bool(int(option(TEXTURED_VAR, 1)))


# --------------------------------------------------------------------------- sources

def norm(path):
    return path.replace("/", "\\").strip().strip("\\").lower()


class AssetLibrary(object):
    """Finds 'materials\\...' and 'textures\\...' files in loose folders, then in archives."""

    def __init__(self, folders=(), archives=(), fallback=()):
        self.folders = []
        for f in folders:
            if f and os.path.isdir(f) and os.path.normcase(os.path.normpath(f)) not in [os.path.normcase(x) for x in self.folders]:
                self.folders.append(os.path.normpath(f))
        # Searched after the archives (texture_source_order "game_first": the shipped and fetched folders).
        self.fallback = []
        for f in fallback:
            if f and os.path.isdir(f) and os.path.normcase(os.path.normpath(f)) not in [os.path.normcase(x) for x in self.folders + self.fallback]:
                self.fallback.append(os.path.normpath(f))
        self.archive_paths = []
        for a in archives:
            if a and os.path.isfile(a) and os.path.normcase(a) not in [os.path.normcase(x) for x in self.archive_paths]:
                self.archive_paths.append(a)
        self._index = None
        self._materials = {}
        self._located = {}

    def _arch_index(self):
        if self._index is None:
            self._index = {}
            for path in self.archive_paths:
                try:
                    arc = ba.open_archive(path)
                except Exception:
                    continue
                for name in arc.entries:
                    if name.startswith(("materials\\", "textures\\")) and name not in self._index:
                        self._index[name] = arc
        return self._index

    def locate(self, path):
        """("file", full path) or ("ba2", Ba2Archive) or None."""
        if not path:
            return None
        if os.path.isabs(path):
            return ("file", path) if os.path.isfile(path) else None
        g = norm(path)
        if g in self._located:
            return self._located[g]
        rel = g.split("\\", 1)[1] if "\\" in g else g
        hit = None
        for folder in self.folders:
            for cand in (os.path.join(folder, g), os.path.join(folder, rel)):
                if os.path.isfile(cand):
                    hit = ("file", cand)
                    break
            if hit:
                break
        if hit is None:
            arc = self._arch_index().get(g)
            if arc is not None:
                hit = ("ba2", arc)
        if hit is None:
            for folder in self.fallback:
                for cand in (os.path.join(folder, g), os.path.join(folder, rel)):
                    if os.path.isfile(cand):
                        hit = ("file", cand)
                        break
                if hit:
                    break
        self._located[g] = hit
        return hit

    def source_id(self, path):
        """A string naming where a file comes from, with its size and time: the cache key's base."""
        where = self.locate(path)
        if where is None:
            return None
        if where[0] == "file":
            st = os.stat(where[1])
            return "file|%s|%d|%d" % (os.path.normcase(where[1]), st.st_size, int(st.st_mtime))
        return "ba2|%s|%s|%d" % (os.path.normcase(where[1].path), norm(path), int(where[1].mtime))

    def read(self, path, max_size=0):
        where = self.locate(path)
        if where is None:
            raise IOError("not found: %s" % path)
        if where[0] == "file":
            with open(where[1], "rb") as fh:
                return fh.read()
        return where[1].read(norm(path), max_size=max_size)

    def material(self, path):
        """Parsed material file (dict) or None when missing; raises MaterialError when it does not parse."""
        g = mf.mat_path(path)
        if g not in self._materials:
            where = self.locate(g)
            self._materials[g] = mf.read_material(self.read(g), g) if where else None
        return self._materials[g]


def game_folders_and_archives():
    from . import weapon_assembly as wa
    folders, archives = [], []
    for data in wa._game_data_folders():
        folders.append(data)
        archives += [os.path.join(data, a) for a in GAME_ARCHIVES]
    return folders, archives


def archives_in(folder):
    """The .ba2 files directly in a mod folder."""
    try:
        return [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.lower().endswith(".ba2")]
    except OSError:
        return []


_LIBS = {}


def asset_library(extra_folders=(), refresh=False, shipped=True, order=None):
    """The shared AssetLibrary: extra folders (and their .ba2 files) first, then the default sources in the order the
    setting texture_source_order names (order overrides it):
      shipped_first  the shipped and fetched folders (shipped_folders), then the game's loose folders, then archives
      game_first     the game's loose folders, then archives, then the shipped and fetched folders
      game_only      the game files alone
    shipped False leaves the shipped and fetched folders out (ship_catalogue_textures reads the game)."""
    from . import weapon_assembly as wa
    order = order or user_paths.texture_source_order()
    mesh_folders, mesh_archives = wa.default_sources()
    gfolders, garchives = game_folders_and_archives()
    extra = [f for f in extra_folders if f]
    loose = [f for f in mesh_folders if os.path.normcase(f) not in [os.path.normcase(g) for g in gfolders]]
    loose += list(user_paths.location("texture_folders")) + gfolders
    ship = shipped_folders() if shipped and order != "game_only" else []
    if order == "shipped_first":
        folders, fallback = extra + ship + loose, []
    else:
        folders, fallback = extra + loose, ship
    archives = [a for f in extra for a in archives_in(f)]
    archives += [a for f in mesh_folders if f not in gfolders for a in archives_in(f)]
    archives += [a for a in mesh_archives if a not in garchives]
    archives += garchives
    key = repr((folders, archives, fallback))
    if refresh or key not in _LIBS:
        if len(_LIBS) > 8:
            _LIBS.clear()
        _LIBS[key] = AssetLibrary(folders, archives, fallback)
    return _LIBS[key]


# --------------------------------------------------------------------------- what a shape uses

def shape_material(nif, shape, lib):
    """The look of a shape: {"key", "source", "material", "textures", flags, "missing", "glass"}."""
    info = nif.shader_info(shape)
    sh = info["shader"]
    spec = {"key": None, "source": "nif", "material": None, "textures": {}, "alpha_test": False, "alpha_ref": 128,
            "alpha_blend": False, "alpha": 1.0, "two_sided": info["two_sided"], "uv_offset": info["uv_offset"],
            "uv_scale": info["uv_scale"], "tile": [True, True], "effect": info["effect"], "glass": False,
            "specular_mult": 1.0, "smoothness": 1.0, "emit": 0.0, "emit_color": [0, 0, 0], "base_color": [1, 1, 1],
            "missing": [], "error": None}
    name = (info["material"] or "").strip()
    mat = None
    if name.lower().endswith((".bgsm", ".bgem")):
        spec["material"] = mf.mat_path(name)
        try:
            mat = lib.material(name)
        except mf.MaterialError as e:
            spec["error"] = str(e)
        if mat is None and not spec["error"]:
            spec["missing"].append(spec["material"])
    if mat is not None:
        spec["source"] = mat["kind"]
        t = mat["textures"]
        spec["textures"] = {k: t[k] for k in ("diffuse", "normal", "smooth_spec", "glow") if t.get(k)}
        spec["alpha_test"], spec["alpha_ref"] = mat["alpha_test"], mat["alpha_test_ref"]
        spec["alpha_blend"], spec["alpha"] = mat["alpha_blend"], mat["alpha"]
        spec["two_sided"] = mat["two_sided"]
        spec["uv_offset"], spec["uv_scale"] = mat["uv_offset"], mat["uv_scale"]
        spec["tile"] = [mat["tile_u"], mat["tile_v"]]
        spec["effect"] = mat["kind"] == "bgem"
        if mat.get("grayscale_to_palette") and t.get("greyscale") and mat["kind"] == "bgsm":
            spec["palette"] = [t["greyscale"], float(mat.get("grayscale_to_palette_scale", 1.0))]
        if mat["refraction"]:
            spec["glass"] = True
        if mat["kind"] == "bgsm":
            spec["specular_mult"], spec["smoothness"] = mat["specular_mult"], mat["smoothness"]
            if mat.get("emit_enabled") or mat.get("glowmap"):
                spec["emit"] = max(0.0, min(1.0, mat.get("emit_mult", 1.0)))
                spec["emit_color"] = mat.get("emit_color", [1, 1, 1])
        else:
            spec["base_color"] = mat["base_color"]
            spec["emit"] = 1.0
            if mat.get("glass"):
                spec["glass"] = True
        spec["key"] = spec["material"]
    else:
        slots = [mf.tex_path(x) if x else "" for x in info["textures"]]
        roles = ("diffuse", "normal", "glow", None, None, None, None, "smooth_spec")
        for i, role in enumerate(roles):
            if role and i < len(slots) and slots[i]:
                spec["textures"][role] = slots[i]
        a = info["alpha"]
        if a is not None:
            fl = getattr(a, "alpha_flags", 0)
            spec["alpha_blend"] = bool(fl & 1)
            spec["alpha_test"] = bool(fl & 0x200)
            spec["alpha_ref"] = getattr(a, "threshold", 128)
        if sh is not None:
            spec["alpha"] = getattr(sh, "alpha", 1.0)
            spec["specular_mult"] = getattr(sh, "specular_strength", 1.0)
            spec["smoothness"] = getattr(sh, "smoothness", 1.0)
        spec["key"] = "nif|" + "|".join([spec["textures"].get(r, "") for r in ("diffuse", "normal", "smooth_spec", "glow")] +
                                         [str(int(spec["alpha_test"])), str(spec["alpha_ref"]), str(int(spec["alpha_blend"])),
                                          str(int(spec["effect"])), "%g %g %g %g" % tuple(spec["uv_offset"] + spec["uv_scale"])])
    # Refraction shapes (heat haze, glass) and effect shapes with an effects texture stay see-through grey.
    diffuse = spec["textures"].get("diffuse", "")
    if info["effect"] and not spec["effect"]:
        spec["glass"] = True
    if spec["effect"] and (not diffuse or diffuse.startswith("textures\\effects\\") or "refraction" in (shape.name or "").lower()):
        spec["glass"] = True
    # Effect overlays (frost, sparks, glow ramps, fire) are faint in the game: they get a nearly
    # clear material instead of the glass one, so a frost shell does not whiten the whole weapon.
    spec["fx"] = bool(spec["glass"] and diffuse.startswith("textures\\effects\\") and "refraction" not in (shape.name or "").lower()
                      and not (mat is not None and mat.get("refraction")))
    for role, path in spec["textures"].items():
        if role in ("diffuse", "normal", "smooth_spec") and lib.locate(path) is None:
            spec["missing"].append(path)
    return spec


# --------------------------------------------------------------------------- texture cache

def _key(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def shipped_key(path, role, alpha_ref, max_size, palette):
    """The key of a shipped conversion: game path, role, cut-out threshold, size cap and palette.
    It holds no machine path, so the index works wherever the package is."""
    return "|".join([role, norm(path), "" if alpha_ref is None else str(int(alpha_ref)), str(int(max_size or 0)),
                     ("%s@%g" % (norm(palette[0]), float(palette[1]))) if palette else ""])


def shipped_root(path, roots=None):
    """The shipped or fetched folder that holds path, or None."""
    full = os.path.normcase(os.path.abspath(path))
    for root in (roots if roots is not None else shipped_folders() + [SHIPPED]):
        if root and full.startswith(os.path.normcase(os.path.abspath(root)) + os.sep):
            return root
    return None


def in_shipped(path, roots=None):
    return shipped_root(path, roots) is not None


_SHIP = {}


def shipped_index(root=None):
    """{"converted": {key: file relative to the folder}, ...} of a shipped or fetched folder (default the shipped one),
    {} when it has no index (a missing or partial folder is normal)."""
    p = os.path.join(root or SHIPPED, SHIPPED_INDEX)
    try:
        mtime = os.path.getmtime(p)
    except OSError:
        return {}
    cached = _SHIP.get(os.path.normcase(p))
    if not cached or cached[0] != mtime:
        import json
        try:
            with open(p, "r", encoding="utf-8") as fh:
                cached = (mtime, json.load(fh))
        except (OSError, ValueError):
            return {}
        _SHIP[os.path.normcase(p)] = cached
    return cached[1]


def prepare_texture(lib, path, role, alpha_ref=None, max_size=None, stats=None, palette=None, cache=None, extra_roots=None):
    """A file Maya can load for this texture, or None when it is missing.

    role: "diffuse", "normal", "smooth_spec", "glow". alpha_ref (diffuse only): threshold for a
    cut-out. palette (diffuse only): [palette texture, row 0..1] for greyscale-to-palette
    materials: each pixel's green value picks a color from that row of the palette.
    stats (dict) counts "reused", "converted", "dds_written", "loose", "shipped", "seconds_convert".
    cache: the folder for converted files (default user_paths.texture_cache_folder()).
    A texture found in the shipped copy (data\\weapons\\textures) is used in place, and its
    conversion comes from the shipped index when the index has it for this size cap.
    """
    stats = stats if stats is not None else {}
    max_size = texture_max() if max_size is None else max_size
    sid = lib.source_id(path)
    if sid is None:
        return None
    if palette and lib.source_id(palette[0]) is None:
        palette = None
    where = lib.locate(path)
    ship_root = shipped_root(where[1], extra_roots) if where[0] == "file" else None
    from_ship = ship_root is not None
    stem = os.path.splitext(os.path.basename(norm(path)))[0][:40]
    convert = role == "normal" or (role == "diffuse" and (alpha_ref is not None or palette))
    if not convert:
        head = lib.read(path, max_size=0)[:160] if where[0] == "file" else None
        fmt = None
        if head is not None:
            try:
                info = dr.parse(head)
                fmt = info.format
                big = max(info.width, info.height)
            except dr.DdsError:
                convert = True
        else:
            inf = where[1].info(norm(path))
            fmt, big = inf["format"], max(inf["width"], inf["height"])
        if fmt is not None and fmt not in MAYA_DDS_FORMATS:
            convert = True
        if not convert:
            if where[0] == "file" and (not max_size or big <= max_size):
                stats["shipped" if from_ship else "loose"] = stats.get("shipped" if from_ship else "loose", 0) + 1
                return where[1]
            cache = cache or user_paths.texture_cache_folder()
            out = os.path.join(cache, "%s_%s.dds" % (stem, _key(VERSION, sid, role, max_size)))
            if os.path.isfile(out):
                stats["reused"] = stats.get("reused", 0) + 1
                return out
            data = lib.read(path, max_size=max_size)
            if where[0] == "file" and max_size:
                data = _slice_dds(data, max_size)
            _write(out, data)
            stats["dds_written"] = stats.get("dds_written", 0) + 1
            return out
    if from_ship:
        idx = shipped_index(ship_root)
        conv = idx.get("converted") or {}
        rel = conv.get(shipped_key(path, role, alpha_ref, max_size, palette))
        ship_max = int(idx.get("max_size") or 0)
        if rel is None and ship_max and (not max_size or max_size >= ship_max):
            # the shipped DDS is no larger than ship_max, so a larger cap converts to the same pixels
            rel = conv.get(shipped_key(path, role, alpha_ref, ship_max, palette))
        if rel and os.path.isfile(os.path.join(ship_root, rel)):
            stats["shipped"] = stats.get("shipped", 0) + 1
            return os.path.join(ship_root, rel)
    cache = cache or user_paths.texture_cache_folder()
    pal_id = (lib.source_id(palette[0]), palette[1]) if palette else None
    out = os.path.join(cache, "%s_%s.png" % (stem, _key(VERSION, sid, role, alpha_ref, max_size, pal_id)))
    if os.path.isfile(out):
        stats["reused"] = stats.get("reused", 0) + 1
        return out
    t0 = time.time()
    data = lib.read(path, max_size=max_size)
    w, h, px = dr.decode(data, max_size=max_size)
    channels = 4
    if role == "normal":
        px = normal_rgb(px)
        channels = 3
    if palette:
        pw, ph, ppx = dr.decode(lib.read(palette[0]))
        px = apply_palette(px, pw, ph, ppx, palette[1])
    if alpha_ref is not None:
        px = threshold_alpha(px, alpha_ref)
    tmp = out + ".part"
    dr.write_png(tmp, w, h, px, channels=channels, level=3)
    os.replace(tmp, out)
    stats["converted"] = stats.get("converted", 0) + 1
    stats["seconds_convert"] = stats.get("seconds_convert", 0.0) + time.time() - t0
    return out


def _write(path, data):
    tmp = path + ".part"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _slice_dds(data, max_size):
    """A loose DDS cut to start at the first mip no larger than max_size."""
    info = dr.parse(data)
    if info.cube or max(info.width, info.height) <= max_size:
        return data
    level, w, h, off = dr.pick_level(info, max_size)
    return ba.dds_header(info.format, w, h, info.mips - level) + data[off:]


# --------------------------------------------------------------------------- average colors (textures off)

# With textures off (Viewport 2.0's untextured display, hotkey 5) a file node draws its defaultColor, 0.5 grey by
# default, which drew the hunting rifle at a mean of 216 against 72 textured. The shading groups set it to the
# texture's mean color instead. The mean comes from a small mip, or from the shipped index (key "average").
AVERAGE_MIP = 64
AVERAGE_ROLES = ("diffuse", "glow")
_AVG = {}


def average_color(rgba, alpha_ref=None):
    """Mean color of RGBA bytes as linear values 0..1 (each byte decoded as sRGB, as the diffuse file nodes read
    them; Maya's defaultColor is in the rendering space). With alpha_ref (a cut-out) only the pixels it keeps count."""
    try:
        import numpy as np
        a = np.frombuffer(rgba, dtype=np.uint8).reshape(-1, 4)
        c = a[:, :3].astype(np.float64) / 255.0
        lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
        if alpha_ref is not None:
            keep = a[:, 3] > alpha_ref
            if keep.any():
                lin = lin[keep]
        if not len(lin):
            return None
        return [round(float(v), 4) for v in lin.mean(axis=0)]
    except ImportError:
        table = [(i / 255.0) / 12.92 if i <= 10 else ((i / 255.0 + 0.055) / 1.055) ** 2.4 for i in range(256)]
        acc, n = [0.0, 0.0, 0.0], 0
        rows = [(rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]) for i in range(0, len(rgba) - 3, 4)]
        if alpha_ref is not None and any(p[3] > alpha_ref for p in rows):
            rows = [p for p in rows if p[3] > alpha_ref]
        for p in rows:
            n += 1
            for k in range(3):
                acc[k] += table[p[k]]
        return [round(v / n, 4) for v in acc] if n else None


def average_key(path, role, alpha_ref, palette):
    """The index key of a texture's mean color (shipped_key with no size cap: the mean does not depend on it)."""
    return shipped_key(path, role, alpha_ref, 0, palette)


def texture_average(lib, path, role="diffuse", alpha_ref=None, palette=None, extra_roots=None, use_index=True):
    """Mean linear color of a texture as its file node shows it, or None when the texture is missing: the shipped
    index's value when the texture is shipped and indexed, else computed from the first mip no larger than
    AVERAGE_MIP (palette and cut-out applied as prepare_texture applies them) and kept for the session."""
    sid = lib.source_id(path)
    if sid is None:
        return None
    if palette and lib.source_id(palette[0]) is None:
        palette = None
    cut = alpha_ref if role == "diffuse" else None
    pal = palette if role == "diffuse" else None
    key = average_key(path, role, cut, pal)
    if use_index:
        where = lib.locate(path)
        root = shipped_root(where[1], extra_roots) if where and where[0] == "file" else None
        if root is not None:
            got = (shipped_index(root).get("average") or {}).get(key)
            if got and len(got) == 3:
                return [float(v) for v in got]
    mem = (sid, key, lib.source_id(pal[0]) if pal else None)
    if mem not in _AVG:
        if len(_AVG) > 4096:
            _AVG.clear()
        disk = _averages_on_disk()
        dkey = "|".join(str(v) for v in mem)
        got = disk.get(dkey)
        if got is not None and (got is False or len(got) == 3):
            _AVG[mem] = None if got is False else [float(v) for v in got]
        else:
            data = lib.read(path, max_size=AVERAGE_MIP)
            px = None if pal else dr.sample_pixels(data, max_size=AVERAGE_MIP)      # a texture without small mips
            if px is None:
                _w, _h, px = dr.decode(data, max_size=AVERAGE_MIP)
                if pal:
                    pw, ph, ppx = dr.decode(lib.read(pal[0]))
                    px = apply_palette(px, pw, ph, ppx, pal[1])
            _AVG[mem] = average_color(px, cut)
            disk[dkey] = False if _AVG[mem] is None else _AVG[mem]
            _AVG_DISK["dirty"] = True
    return _AVG[mem]


# The means are also kept in the texture cache folder (averages.json), keyed by the texture's source, size and time:
# a weapon whose textures have no small mips costs seconds to average, and that is paid once per texture, not per import.
_AVG_DISK = {"data": None, "dirty": False}


def _averages_file():
    from . import user_paths
    return os.path.join(user_paths.texture_cache_folder(), "averages.json")


def _averages_on_disk():
    if _AVG_DISK["data"] is None:
        try:
            with open(_averages_file(), "r", encoding="utf-8") as fh:
                data = json.load(fh)
            _AVG_DISK["data"] = data if isinstance(data, dict) else {}
        except Exception:
            _AVG_DISK["data"] = {}
    return _AVG_DISK["data"]


def flush_averages():
    """Write the means found since the last call (weapon_assembly calls it at the end of an import)."""
    if not _AVG_DISK["dirty"] or _AVG_DISK["data"] is None:
        return False
    try:
        path = _averages_file()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(_AVG_DISK["data"], fh)
        os.replace(tmp, path)
        _AVG_DISK["dirty"] = False
        return True
    except Exception:
        return False


def set_default_color(cmds, file_node, color):
    """Give a file node a defaultColor (what it draws with textures off). Returns True when set."""
    if not color:
        return False
    cmds.setAttr(file_node + ".defaultColor", *[max(0.0, min(1.0, float(v))) for v in color], type="double3")
    return True


# --------------------------------------------------------------------------- shipped textures (packaging)

def catalogue_nifs(lib, weapons=None, all_parts=True):
    """Every NIF the browser can put on the rig for the catalogue weapons: receivers of both views,
    the default parts and (all_parts) every candidate part, each with its first person model."""
    from . import weapon_assembly as wa
    cat = wa.load_catalogue()
    out = []

    def add(p):
        if p and nr_game(p) not in out:
            out.append(nr_game(p))

    for w in cat["weapons"]:
        if weapons and w["id"] not in weapons:
            continue
        parts = list((w.get("default_parts") or {}).values())
        if all_parts:
            for s in w.get("sockets") or []:
                parts += list(s.get("candidates") or [])
        for p in [w.get("receiver"), w.get("receiver_1st")] + parts:
            if not p:
                continue
            add(p)
            add(wa.first_person_path(lib, p))
    return out


def nr_game(p):
    from . import nif_reader as nr
    return nr.game_path(p)


def _catalogue_jobs(mlib, glib, nifs, rep, tick):
    """(conversion jobs (role, path, alpha_ref, palette), material files, texture files) of the shapes in nifs, with
    materials read through glib. Adds to rep's "nifs_missing", "errors" and "missing"; stops when tick returns False."""
    jobs, mats, texs = [], set(), set()
    for i, path in enumerate(nifs):
        if not tick(0.3 * i / max(1, len(nifs)), "Reading %s" % os.path.basename(path)):
            break
        if not mlib.exists(path):
            rep["nifs_missing"].append(path)
            continue
        try:
            nif = mlib.nif(path)
        except Exception as e:
            rep["errors"].append("%s: %s" % (path, e))
            continue
        for shape in nif.shapes():
            spec = shape_material(nif, shape, glib)
            for m in spec["missing"]:
                if m not in rep["missing"]:
                    rep["missing"].append(m)
            if spec["material"] and glib.locate(spec["material"]):
                mats.add(spec["material"])
            # Textures of glass and effect shapes ship too (they show the glass material, but the
            # import's report would list them as missing without a game install).
            texs.update(t for t in spec["textures"].values() if t)
            if spec["glass"] or not spec["textures"].get("diffuse"):
                continue
            tex = spec["textures"]
            pal = tuple(spec["palette"]) if spec.get("palette") else None
            jobs.append(("diffuse", tex["diffuse"], spec["alpha_ref"] if spec["alpha_test"] else None, pal))
            texs.add(tex["diffuse"])
            if pal:
                texs.add(pal[0])
            for role in ("normal", "smooth_spec", "glow"):
                if tex.get(role):
                    jobs.append((role, tex[role], None, None))
                    texs.add(tex[role])
    return jobs, mats, texs


def _index_averages(slib, jobs, out, averages, rep, tick=None):
    """Store the mean color of every diffuse and glow job found in the shipped folder `out` into averages
    ({average_key: [r, g, b]}). Counts rep["averages"]."""
    todo = sorted(set(j for j in jobs if j[0] in AVERAGE_ROLES), key=lambda j: (j[1], j[0], str(j[2]), str(j[3])))
    for i, (role, path, alpha_ref, pal) in enumerate(todo):
        if tick is not None and not tick(0.95 + 0.05 * i / max(1, len(todo)), "Averaging %s" % os.path.basename(path)):
            break
        if slib.locate(path) is None:
            continue
        try:
            avg = texture_average(slib, path, role, alpha_ref, list(pal) if pal else None, extra_roots=[out], use_index=False)
        except Exception as e:
            rep["errors"].append("%s (%s average): %s" % (path, role, e))
            continue
        if avg:
            averages[average_key(path, role, alpha_ref if role == "diffuse" else None,
                                 (list(pal) if pal else None) if role == "diffuse" else None)] = avg
            rep["averages"] = rep.get("averages", 0) + 1


def extend_shipped_averages(out=None, weapons=None, all_parts=True, log=print):
    """Add the mean colors (index key "average") to an existing shipped or fetched folder's index.json without
    copying or converting anything: the shapes of the catalogue NIFs name the textures, alpha tests and palettes, and
    the textures are read from `out` itself. Other index entries are kept as they are. Returns the report."""
    import json
    from . import weapon_assembly as wa
    out = os.path.abspath(out or PACKAGED)
    p = os.path.join(out, SHIPPED_INDEX)
    with open(p, "r", encoding="utf-8") as fh:
        index = json.load(fh)
    t0 = time.time()
    mlib = wa.library(refresh=True)
    slib = AssetLibrary([out])
    nifs = catalogue_nifs(mlib, weapons, all_parts)
    rep = {"nifs": len(nifs), "nifs_missing": [], "errors": [], "missing": [], "averages": 0}
    jobs, _mats, _texs = _catalogue_jobs(mlib, slib, nifs, rep, lambda f, t: True)
    averages = dict(index.get("average") or {})
    _index_averages(slib, jobs, out, averages, rep)
    index["average"] = averages
    tmp = p + ".part"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=1, sort_keys=True)
    os.replace(tmp, p)
    _SHIP.clear()
    rep["seconds"] = round(time.time() - t0, 1)
    log("Mean colors in %s: %d stored (%d in the index), %d NIFs (%d missing), %d errors, %.0f s"
        % (p, rep["averages"], len(averages), rep["nifs"], len(rep["nifs_missing"]), len(rep["errors"]), rep["seconds"]))
    return rep


def ship_catalogue_textures(out=None, max_size=DEFAULT_MAX, weapons=None, all_parts=True, clean=False, log=print, progress=None):
    """Packaging step: store the materials and textures of the catalogue weapons inside the package,
    so a package can ship them and the weapon browser shows textures without a game install.

        python -c "from maya_fo4 import materials; materials.ship_catalogue_textures()"

    Reads the game files through the user's locations (game_data_folder, mesh_folders,
    texture_folders; the shipped copy itself is left out of the search). Writes into `out`
    (default data\\weapons\\textures of this package):
      materials\\...   every material file the catalogue's shapes name (as in the game)
      textures\\...    every texture, as a DDS starting at the first mip no larger than max_size
      converted\\      the conversions the browser would make for this size cap (normal maps,
                       cut-outs, palette colors, formats Maya does not read), as PNG
      index.json       the conversion index (keys hold game paths only), the mean color of every diffuse
                       and glow texture (key "average", drawn with textures off) and the counts
    At run time asset_library() searches this folder after the user's loose folders and before
    the game archives; prepare_texture() takes a shipped conversion from the index, so nothing is
    converted or cached for a catalogue weapon. A texture that is not shipped comes from the game
    files as before. clean True empties `out` first; otherwise an existing index made with the same
    size cap is kept and extended, so weapons can be fetched one at a time (the weapon browser's
    Fetch buttons write into user_paths.fetched_textures_folder()). progress, when given, is called
    as progress(fraction, text) and may return False to stop; what was written so far is indexed
    and the report says "cancelled". Returns the report (counts, bytes, missing)."""
    import json
    import shutil
    import tempfile
    from . import weapon_assembly as wa
    out = os.path.abspath(out or PACKAGED)
    t0 = time.time()
    if clean and os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out, exist_ok=True)
    mlib = wa.library(refresh=True)
    glib = asset_library(refresh=True, shipped=False)
    if not glib.folders and not glib.archive_paths:
        raise RuntimeError("No game files to read: set the Fallout 4 Data folder (user_paths game_data_folder) first.")
    nifs = catalogue_nifs(mlib, weapons, all_parts)
    rep = {"nifs": len(nifs), "nifs_missing": [], "materials": 0, "textures": 0, "converted": 0, "missing": [], "errors": [],
           "bytes": 0, "max_size": max_size, "cancelled": False}
    state = {"stop": False}

    def tick(fraction, text):
        if progress is not None and not state["stop"] and progress(max(0.0, min(1.0, fraction)), text) is False:
            state["stop"] = True
            rep["cancelled"] = True
        return not state["stop"]
    jobs, mats, texs = _catalogue_jobs(mlib, glib, nifs, rep, tick)
    for m in sorted(mats):
        if state["stop"]:
            break
        dst = os.path.join(out, norm(m))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        _write(dst, glib.read(m))
        rep["materials"] += 1
    for i, t in enumerate(sorted(texs)):
        if not tick(0.3 + 0.4 * i / max(1, len(texs)), "Copying %s" % os.path.basename(t)):
            break
        where = glib.locate(t)
        if where is None:
            continue
        try:
            data = glib.read(t, max_size=max_size)
            if where[0] == "file" and max_size:
                data = _slice_dds(data, max_size)
        except Exception as e:
            rep["errors"].append("%s: %s" % (t, e))
            continue
        dst = os.path.join(out, norm(t))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        _write(dst, data)
        rep["textures"] += 1
    # Conversions, made from the shipped DDS files exactly as the browser makes them.
    slib = AssetLibrary([out])
    index = {"version": 1, "max_size": max_size, "converted": {}, "average": {}}
    old_index = {}
    if not clean and os.path.isfile(os.path.join(out, SHIPPED_INDEX)):
        try:
            with open(os.path.join(out, SHIPPED_INDEX), "r", encoding="utf-8") as fh:
                old_index = json.load(fh)
        except (OSError, ValueError):
            old_index = {}
        if int(old_index.get("max_size") or 0) == int(max_size or 0):
            index["converted"].update(old_index.get("converted") or {})
        index["average"].update(old_index.get("average") or {})
    tmp = tempfile.mkdtemp(prefix="fo4_ship_")
    os.makedirs(os.path.join(out, "converted"), exist_ok=True)
    try:
        todo = sorted(set(jobs), key=lambda j: (j[1], j[0], str(j[2]), str(j[3])))
        for i, (role, path, alpha_ref, pal) in enumerate(todo):
            if not tick(0.7 + 0.25 * i / max(1, len(todo)), "Converting %s" % os.path.basename(path)):
                break
            if slib.locate(path) is None:
                continue
            try:
                got = prepare_texture(slib, path, role, alpha_ref, max_size, {}, list(pal) if pal else None, cache=tmp,
                                      extra_roots=[out])
            except Exception as e:
                rep["errors"].append("%s (%s): %s" % (path, role, e))
                continue
            if got is None or not got.lower().endswith(".png"):
                continue
            key = shipped_key(path, role, alpha_ref, max_size, list(pal) if pal else None)
            if in_shipped(got, [out]) or os.path.normcase(os.path.dirname(got)) == os.path.normcase(os.path.join(out, "converted")):
                rel = os.path.relpath(got, out)
            else:
                rel = os.path.join("converted", os.path.basename(got))
                shutil.copy2(got, os.path.join(out, rel))
            index["converted"][key] = rel.replace("\\", "/")
            rep["converted"] += 1
        if not state["stop"]:
            _index_averages(slib, jobs, out, index["average"], rep, tick)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for d, _ds, fs in os.walk(out):
        rep["bytes"] += sum(os.path.getsize(os.path.join(d, f)) for f in fs)
    done = sorted(set(old_index.get("weapon_ids") or []) | set(weapons or [w["id"] for w in wa.load_catalogue()["weapons"]])) \
        if not rep["cancelled"] else sorted(set(old_index.get("weapon_ids") or []))
    index["weapon_ids"] = done
    index.update({"created": time.strftime("%Y-%m-%d"), "weapons": len(done),
                  "nifs": rep["nifs"], "materials": rep["materials"], "textures": rep["textures"], "missing": rep["missing"],
                  "nifs_missing": rep["nifs_missing"]})
    with open(os.path.join(out, SHIPPED_INDEX), "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=1, sort_keys=True)
    _SHIP.clear()
    rep["seconds"] = round(time.time() - t0, 1)
    log("Shipped textures in %s: %d NIFs (%d missing), %d materials, %d textures, %d conversions, %.1f MB, %d missing files, "
        "%d errors, %.0f s" % (out, rep["nifs"], len(rep["nifs_missing"]), rep["materials"], rep["textures"], rep["converted"],
                               rep["bytes"] / 1048576.0, len(rep["missing"]), len(rep["errors"]), rep["seconds"]))
    return rep


def normal_rgb(rgba):
    """Rebuild Z from X and Y, invert Y (game +Y is down the texture, Maya's +Y is up). RGBA bytes."""
    try:
        import numpy as np
        a = np.frombuffer(rgba, dtype=np.uint8).reshape(-1, 4).astype(np.float32)
        x = a[:, 0] / 127.5 - 1.0
        y = a[:, 1] / 127.5 - 1.0
        z = np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0))
        out = np.empty_like(a, dtype=np.uint8)
        out[:, 0] = a[:, 0]
        out[:, 1] = 255 - a[:, 1].astype(np.uint8)
        out[:, 2] = np.clip(np.round((z * 0.5 + 0.5) * 255.0), 0, 255).astype(np.uint8)
        out[:, 3] = 255
        return out.tobytes()
    except ImportError:
        out = bytearray(rgba)
        for i in range(0, len(out), 4):
            x = out[i] / 127.5 - 1.0
            y = out[i + 1] / 127.5 - 1.0
            z = max(0.0, 1.0 - x * x - y * y) ** 0.5
            out[i + 1] = 255 - out[i + 1]
            out[i + 2] = int(round((z * 0.5 + 0.5) * 255.0))
            out[i + 3] = 255
        return bytes(out)


def apply_palette(rgba, pw, ph, palette, row):
    """Greyscale to palette color: each pixel's green value indexes a row of the palette (alpha kept)."""
    y = max(0, min(ph - 1, int(round(float(row) * (ph - 1)))))
    line = palette[y * pw * 4:(y + 1) * pw * 4]
    lut = [line[min(pw - 1, (g * pw) // 256) * 4:min(pw - 1, (g * pw) // 256) * 4 + 3] for g in range(256)]
    try:
        import numpy as np
        a = np.frombuffer(rgba, dtype=np.uint8).reshape(-1, 4).copy()
        table = np.frombuffer(b"".join(lut), dtype=np.uint8).reshape(256, 3)
        a[:, :3] = table[a[:, 1]]
        return a.tobytes()
    except ImportError:
        out = bytearray(rgba)
        for i in range(0, len(out), 4):
            out[i:i + 3] = lut[out[i + 1]]
        return bytes(out)


def threshold_alpha(rgba, ref):
    """Alpha becomes 255 where it is above the material's alpha test reference, else 0."""
    try:
        import numpy as np
        a = np.frombuffer(rgba, dtype=np.uint8).reshape(-1, 4).copy()
        a[:, 3] = np.where(a[:, 3] > ref, 255, 0)
        return a.tobytes()
    except ImportError:
        out = bytearray(rgba)
        for i in range(3, len(out), 4):
            out[i] = 255 if out[i] > ref else 0
        return bytes(out)


# --------------------------------------------------------------------------- Maya shading

class ShadingContext(object):
    """Builds and reuses viewport shaders for one import, and keeps a report.

    textured False: every shape gets the grey (or glass) material, as before textures existed.
    """

    def __init__(self, lib=None, textured=None, max_size=None, log=None):
        self.lib = lib
        self.textured = textured_default() if textured is None else bool(textured)
        self.max_size = texture_max() if max_size is None else max_size
        self.log = log or (lambda m: None)
        self.sgs = {}
        self.report = {"textured": True if self.textured else False, "shapes": 0, "textured_shapes": 0, "grey_shapes": 0,
                       "glass_shapes": 0, "materials": 0, "missing": [], "errors": [], "texture_stats": {}, "seconds": 0.0,
                       "max_size": self.max_size}

    def shading_group(self, cmds, nif, shape, grey_sg, glass_sg):
        """The shading group for a shape (and mesh settings to apply: {"double_sided"})."""
        t0 = time.time()
        self.report["shapes"] += 1
        try:
            if not self.textured or self.lib is None:
                spec = None
                eff = nif.shader_info(shape)["effect"]
                self.report["glass_shapes" if eff else "grey_shapes"] += 1
                return (glass_sg if eff else grey_sg), {}
            spec = shape_material(nif, shape, self.lib)
            for m in spec["missing"]:
                if m not in self.report["missing"]:
                    self.report["missing"].append(m)
            if spec["error"] and spec["error"] not in self.report["errors"]:
                self.report["errors"].append(spec["error"])
            if spec["glass"]:
                self.report["glass_shapes"] += 1
                if spec.get("fx"):
                    from . import weapon_assembly as wa
                    return wa._material(cmds, kind="fx"), {}
                return glass_sg, {}
            if not spec["textures"].get("diffuse") or self.lib.locate(spec["textures"]["diffuse"]) is None:
                self.report["grey_shapes"] += 1
                return grey_sg, {}
            sg = self._sg(cmds, spec)
            if sg is None:
                self.report["grey_shapes"] += 1
                return grey_sg, {}
            self.report["textured_shapes"] += 1
            return sg, {"double_sided": spec["two_sided"]}
        except Exception as e:
            msg = "%s: %s" % (shape.name, e)
            if msg not in self.report["errors"]:
                self.report["errors"].append(msg)
            self.report["grey_shapes"] += 1
            return grey_sg, {}
        finally:
            self.report["seconds"] += time.time() - t0

    def _sg(self, cmds, spec):
        key = "%s|%s|%d|%s" % (spec["key"], self.max_size, VERSION, SHADER)
        if key in self.sgs:
            return self.sgs[key]
        tag = _key(key)[:8]
        existing = [s for s in cmds.ls("fo4m_*_SG", type="shadingEngine") or []
                    if cmds.attributeQuery("fo4MaterialKey", node=s, exists=True) and cmds.getAttr(s + ".fo4MaterialKey") == key]
        if existing:
            self.sgs[key] = existing[0]
            return existing[0]
        stats = self.report["texture_stats"]
        tex = spec["textures"]
        cut = spec["alpha_test"]
        files = {}
        files["diffuse"] = prepare_texture(self.lib, tex["diffuse"], "diffuse", spec["alpha_ref"] if cut else None, self.max_size, stats,
                                           palette=spec.get("palette"))
        if files["diffuse"] is None:
            return None
        for role in ("normal", "glow"):                 # the smooth spec map has no use on a lambert
            if tex.get(role):
                try:
                    files[role] = prepare_texture(self.lib, tex[role], role, None, self.max_size, stats)
                except Exception as e:
                    self.report["errors"].append("%s: %s" % (tex[role], e))
        stem = os.path.splitext(os.path.basename(spec["key"].split("|")[-1] if spec["source"] == "nif" else spec["key"]))[0]
        stem = "".join(c if c.isalnum() else "_" for c in (stem or "mat"))[:32]
        base = "fo4m_%s_%s" % (stem, tag)
        nodes = []

        def node(kind, name, **kw):
            n = cmds.shadingNode(kind, name=name, **kw)
            nodes.append(n)
            return n

        # Lambert, diffuse 1 (clean-up pass, weapon materials). Under Viewport 2.0's default light the
        # standardSurface used before drew weapons at 0.34 to 0.40 of a lambert with the same textures
        # in a new session's ACES 1.0 SDR-video view and 0.56 to 0.60 un-tone-mapped (four weapons,
        # mean of the weapon pixels), so gun metal read as black. A lambert is also the cheaper shader.
        # The smooth spec map is not used: a blinn with 0.4 x its red channel was 8 to 28 percent
        # brighter and only added a sheen.
        shader = node("lambert", base + "_MAT", asShader=True)
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=base + "_SG")
        cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader", force=True)
        for attr, kind in (("fo4MaterialKey", "string"), ("fo4MaterialFile", "string")):
            cmds.addAttr(sg, longName=attr, dataType=kind)
        cmds.setAttr(sg + ".fo4MaterialKey", key, type="string")
        cmds.setAttr(sg + ".fo4MaterialFile", spec["material"] or "", type="string")
        cmds.addAttr(sg, longName=MAT_ATTR, attributeType="bool", defaultValue=True)
        cmds.addAttr(sg, longName="fo4MaterialNodes", attributeType="message", multi=True)
        place = node("place2dTexture", base + "_p2d", asUtility=True)
        su, sv = spec["uv_scale"]
        ou, ov = spec["uv_offset"]
        cmds.setAttr(place + ".repeatU", su)
        cmds.setAttr(place + ".repeatV", sv)
        cmds.setAttr(place + ".offsetU", ou)
        cmds.setAttr(place + ".offsetV", 1.0 - sv - ov)      # V is flipped on import
        cmds.setAttr(place + ".wrapU", bool(spec["tile"][0]))
        cmds.setAttr(place + ".wrapV", bool(spec["tile"][1]))

        def file_node(role, path, raw):
            f = node("file", "%s_%s" % (base, role), asTexture=True, isColorManaged=True)
            cmds.connectAttr(place + ".outUV", f + ".uvCoord", force=True)
            cmds.connectAttr(place + ".outUvFilterSize", f + ".uvFilterSize", force=True)
            for a in ("repeatUV", "offset", "wrapU", "wrapV"):
                cmds.connectAttr("%s.%s" % (place, a), "%s.%s" % (f, a), force=True)
            cmds.setAttr(f + ".ignoreColorSpaceFileRules", 1)
            cmds.setAttr(f + ".fileTextureName", path.replace("\\", "/"), type="string")
            # The game path this file shows, wherever it was read from (shipped, fetched, loose game file, archive).
            game = (spec.get("textures") or {}).get({"spec": "smooth_spec"}.get(role, role)) or ""
            cmds.addAttr(f, longName="fo4GamePath", dataType="string")
            cmds.setAttr(f + ".fo4GamePath", game, type="string")
            cmds.addAttr(f, longName="fo4TexRole", dataType="string")      # for Fix texture paths
            cmds.setAttr(f + ".fo4TexRole", role, type="string")
            try:
                cmds.setAttr(f + ".colorSpace", "Raw" if raw else "sRGB", type="string")
            except Exception:
                pass
            if role in AVERAGE_ROLES and tex.get(role):
                # what the file draws with textures off: the texture's mean color, not 0.5 grey
                try:
                    set_default_color(cmds, f, texture_average(self.lib, tex[role], role, spec["alpha_ref"] if cut else None,
                                                               spec.get("palette")))
                except Exception as e:
                    self.report["errors"].append("%s (mean color): %s" % (tex[role], e))
            return f

        dfile = file_node("diffuse", files["diffuse"], False)
        cmds.setAttr(shader + ".diffuse", 1.0)
        if spec["effect"]:
            # Effect shaders draw their texture unlit, tinted by the base color.
            cmds.setAttr(shader + ".color", 0.0, 0.0, 0.0, type="double3")
            tint = node("multiplyDivide", base + "_tint", asUtility=True)
            cmds.connectAttr(dfile + ".outColor", tint + ".input1", force=True)
            cmds.setAttr(tint + ".input2", *[float(c) for c in spec["base_color"]], type="double3")
            cmds.connectAttr(tint + ".output", shader + ".incandescence", force=True)
        else:
            cmds.connectAttr(dfile + ".outColor", shader + ".color", force=True)
        if files.get("normal"):
            # Kept: measured, the normal map does not darken a lambert (ratio 0.91 to 1.0 without it).
            nfile = file_node("normal", files["normal"], True)
            bump = node("bump2d", base + "_bump", asUtility=True)
            cmds.setAttr(bump + ".bumpInterp", 1)              # tangent space normals
            cmds.connectAttr(nfile + ".outAlpha", bump + ".bumpValue", force=True)
            cmds.connectAttr(bump + ".outNormal", shader + ".normalCamera", force=True)
        if files.get("glow") and spec["emit"] > 0 and not spec["effect"]:
            gfile = file_node("glow", files["glow"], False)
            glow = node("multiplyDivide", base + "_glowmul", asUtility=True)
            cmds.connectAttr(gfile + ".outColor", glow + ".input1", force=True)
            e = float(spec["emit"])
            cmds.setAttr(glow + ".input2", e, e, e, type="double3")
            cmds.connectAttr(glow + ".output", shader + ".incandescence", force=True)
        # Transparency (a lambert's is 1 - opacity). A cut-out file holds only alpha 0 and 255, which
        # Viewport 2.0's alpha cut prepass (hardwareRenderingGlobals.alphaCutPrepass, on in the rig
        # scenes) draws with depth.
        if spec["alpha_test"] or spec["alpha_blend"]:
            if spec["alpha"] < 0.999 and not spec["alpha_test"]:
                amul = node("multiplyDivide", base + "_alpha", asUtility=True)
                cmds.connectAttr(dfile + ".outAlpha", amul + ".input1X", force=True)
                cmds.setAttr(amul + ".input2X", max(0.0, float(spec["alpha"])))
                rev = node("reverse", base + "_transp", asUtility=True)
                cmds.connectAttr(amul + ".outputX", rev + ".inputX", force=True)
                for c in "RGB":
                    cmds.connectAttr(rev + ".outputX", shader + ".transparency" + c, force=True)
            else:
                cmds.connectAttr(dfile + ".outTransparency", shader + ".transparency", force=True)
        elif spec["alpha"] < 0.999:
            t = 1.0 - max(0.0, float(spec["alpha"]))
            cmds.setAttr(shader + ".transparency", t, t, t, type="double3")
        for i, n in enumerate(nodes):
            cmds.connectAttr(n + ".message", "%s.fo4MaterialNodes[%d]" % (sg, i), force=True)
        self.sgs[key] = sg
        self.report["materials"] += 1
        return sg


def delete_unused(cmds):
    """Delete the weapon tools' shading groups that no shape uses any more, with their nodes."""
    gone = 0
    for sg in cmds.ls("fo4m_*_SG", type="shadingEngine") or []:
        if not cmds.attributeQuery(MAT_ATTR, node=sg, exists=True):
            continue
        if cmds.sets(sg, q=True):
            continue
        nodes = cmds.listConnections(sg + ".fo4MaterialNodes", source=True, destination=False) or []
        cmds.delete([n for n in nodes if cmds.objExists(n)] + [sg])
        gone += 1
    return gone


# --------------------------------------------------------------------------- materials on existing meshes

PREVIOUS_ATTR = "fo4ShadingBefore"


def kept_shapes(nif, skip_shapes=()):
    """The shapes a mesh baked from a rigid NIF keeps, in file order: those with vertices, not hidden,
    not effect shaded, not skinned, not named in skip_shapes (by prefix). This is the rule the rig
    build uses for its Pip-Boy meshes (tools\\fo4rig_pipboy.read_model)."""
    out = []
    for s in nif.shapes():
        info = nif.shader_info(s)
        if not s.positions or s.flags & 1 or (info["shader"] is not None and info["shader"].type == "BSEffectShaderProperty"):
            continue
        if any((s.name or "").startswith(p) for p in skip_shapes) or s.skin_ref >= 0:
            continue
        out.append(s)
    return out


def _visible_shape(cmds, mesh):
    if cmds.nodeType(mesh) == "mesh":
        return mesh
    for s in cmds.listRelatives(mesh, shapes=True, fullPath=True, type="mesh") or []:
        if not cmds.getAttr(s + ".intermediateObject"):
            return s
    raise ValueError("%s has no mesh shape" % mesh)


def apply_nif_materials(mesh, nif_path, shapes=None, skip_shapes=(), extra_folders=(), lib=None, max_size=None):
    """Give an existing Maya mesh the game materials of the NIF it was built from. Display only.

    mesh        a mesh transform or shape (namespaced or not)
    nif_path    the source NIF: a data path ("meshes\\...") or an absolute path
    shapes      names of the NIF shapes, in the order their faces were put into the mesh; None:
                the shapes kept_shapes() keeps (minus skip_shapes)
    Faces: each shape's non-degenerate triangles, in order. When the counts do not add up to the
    mesh's faces, nothing is changed and the report says why. The mesh's shading groups before
    the change are stored on it (attribute fo4ShadingBefore) for restore_mesh_materials().
    Callable from mayapy. Returns {"mesh", "faces", "assigned": [(shape, faces, shading group)],
    "grey": [shape], "missing": [paths], "error"}.
    """
    import json as _json
    import maya.cmds as cmds
    from . import weapon_assembly as wa
    shape_node = _visible_shape(cmds, mesh)
    xf = cmds.listRelatives(shape_node, parent=True, fullPath=True)[0]
    mlib = wa.library(extra=[f for f in extra_folders if f])
    nif = mlib.nif(nif_path)
    picked = kept_shapes(nif, skip_shapes) if shapes is None else [s for name in shapes for s in nif.shapes() if s.name == name]
    counts = [len([t for t in s.triangles if len(set(t)) == 3]) for s in picked]
    nfaces = cmds.polyEvaluate(shape_node, face=True)
    report = {"mesh": xf, "faces": nfaces, "assigned": [], "grey": [], "missing": [], "error": None}
    if sum(counts) != nfaces:
        report["error"] = "the NIF's shapes have %d faces, the mesh %d: not changed" % (sum(counts), nfaces)
        return report
    if not cmds.attributeQuery(PREVIOUS_ATTR, node=xf, exists=True):
        before = []
        for sg in sorted(set(cmds.listConnections(shape_node, type="shadingEngine") or [])):
            members = cmds.sets(sg, q=True) or []
            mine = [m for m in cmds.ls(members, long=True) or [] if m.split(".")[0] in (xf, shape_node)]
            if mine:
                before.append([sg, mine])
        cmds.addAttr(xf, longName=PREVIOUS_ATTR, dataType="string")
        cmds.setAttr(xf + "." + PREVIOUS_ATTR, _json.dumps(before), type="string")
    ctx = ShadingContext(lib or asset_library(extra_folders), textured=True, max_size=max_size)
    grey = None
    start = 0
    for s, n in zip(picked, counts):
        faces = "%s.f[%d:%d]" % (shape_node, start, start + n - 1)
        start += n
        if n == 0:
            continue
        sg, _settings = ctx.shading_group(cmds, nif, s, None, None)
        if sg is None:
            report["grey"].append(s.name)
            continue
        cmds.sets(faces, edit=True, forceElement=sg)
        report["assigned"].append((s.name, n, sg))
    report["missing"] = ctx.report["missing"]
    return report


def restore_mesh_materials(mesh):
    """Put back the shading groups a mesh had before apply_nif_materials(). Returns True when it did."""
    import json as _json
    import maya.cmds as cmds
    shape_node = _visible_shape(cmds, mesh)
    xf = cmds.listRelatives(shape_node, parent=True, fullPath=True)[0]
    if not cmds.attributeQuery(PREVIOUS_ATTR, node=xf, exists=True):
        return False
    for sg, members in _json.loads(cmds.getAttr(xf + "." + PREVIOUS_ATTR) or "[]"):
        if cmds.objExists(sg):
            cmds.sets([m for m in members if cmds.objExists(m.split(".")[0])], edit=True, forceElement=sg)
    cmds.deleteAttr(xf + "." + PREVIOUS_ATTR)
    delete_unused(cmds)
    return True


# The rig's Pip-Boy meshes and the files the rig build made them from (tools\fo4rig_config_human.py).
RIG_MESH_SOURCES = {"third_person": r"meshes\pipboy\characterassets\pipboylowplayer.nif",
                    "first_person": r"meshes\pipboy\characterassets\pipboy.nif"}
RIG_MESH_SKIP = ("ScreenStealthBoy",)


def rig_meshes(namespace=""):
    """[(Maya mesh, source NIF)] of the rig's Pip-Boy meshes, from fo4RigInfo.meshVisibility
    (keys pipboyMeshes, pipboyGroup; a later rig may add pipboySources)."""
    import json as _json
    import maya.cmds as cmds
    pre = (namespace + ":") if namespace else ""
    info = pre + "fo4RigInfo"
    if not cmds.objExists(info) or not cmds.attributeQuery("meshVisibility", node=info, exists=True):
        return []
    mv = _json.loads(cmds.getAttr(info + ".meshVisibility") or "{}")
    sources = dict(RIG_MESH_SOURCES)
    sources.update(mv.get("pipboySources") or {})
    out = []
    for key, name in (mv.get("pipboyMeshes") or {}).items():
        node = pre + name
        if cmds.objExists(node) and key in sources:
            out.append((cmds.ls(node, long=True)[0], sources[key]))
    return out


def _rig_textured_meshes(namespace=""):
    """Names (without namespace) of the meshes the rig textures itself: the keys of fo4RigInfo.meshSources (rig 1.3.0)."""
    import json
    import maya.cmds as cmds
    info = ("%s:fo4RigInfo" % namespace.rstrip(":")) if namespace else "fo4RigInfo"
    try:
        if cmds.objExists(info) and cmds.attributeQuery("meshSources", node=info, exists=True):
            data = json.loads(cmds.getAttr(info + ".meshSources") or "{}")
            return set(data) if isinstance(data, dict) else set()
    except Exception:
        pass
    return set()


def texture_rig_meshes(namespace="", log=None):
    """Apply the game materials to the rig's Pip-Boy meshes (per scene, display only). Returns the reports."""
    log = log or (lambda m: None)
    reports = []
    textured = _rig_textured_meshes(namespace)
    for mesh, nif_path in rig_meshes(namespace):
        short = mesh.split("|")[-1].rsplit(":", 1)[-1]
        if short in textured:
            # Rig 1.3.0 carries its own game textures on these meshes (fo4RigInfo.meshSources): keep them.
            log("%s: textured in the rig already (fo4RigInfo.meshSources), left as it is" % short)
            continue
        rep = apply_nif_materials(mesh, nif_path, skip_shapes=RIG_MESH_SKIP)
        reports.append(rep)
        log("%s: %s" % (mesh.split("|")[-1], rep["error"] or "%d shapes textured, %d grey" % (len(rep["assigned"]), len(rep["grey"]))))
    return reports


def grey_rig_meshes(namespace=""):
    """Back to the rig's own grey materials. Returns how many meshes were restored."""
    return sum(1 for mesh, _p in rig_meshes(namespace) if restore_mesh_materials(mesh))


# --------------------------------------------------------------------------- texture paths in a scene

GAME_ATTR = "fo4GamePath"            # on every file node the ShadingContext makes: the game texture it shows


def scene_texture_nodes():
    """The file nodes of imported weapons and props (they carry fo4GamePath)."""
    import maya.cmds as cmds
    return [f for f in cmds.ls(type="file") or []
            if cmds.attributeQuery(GAME_ATTR, node=f, exists=True) and cmds.getAttr(f + "." + GAME_ATTR)]


def missing_texture_nodes():
    """scene_texture_nodes() whose file is not on disk: a cleared or moved texture cache, a toolkit installed
    elsewhere, a mod folder that moved, or a scene from another computer. Each path is checked once."""
    import maya.cmds as cmds
    seen = {}
    out = []
    for f in scene_texture_nodes():
        p = cmds.getAttr(f + ".fileTextureName") or ""
        if p not in seen:
            seen[p] = bool(p) and os.path.isfile(p)
        if not seen[p]:
            out.append(f)
    return out


FOLDERS_ATTR = "fo4ModFolders"      # on a weapon group: JSON list of the mod folders its parts were read from


def _weapon_groups(cmds):
    return cmds.ls("*.fo4WeaponId", recursive=True, objectsOnly=True) or []


def weapon_entry(cmds, grp, log=None):
    """The catalogue or library entry of a weapon group, or None. When its fo4WeaponId is gone (an entry imported
    again under a new id, such as user:scar_h_2 for user:scar_h, or a scene from another computer), the one user
    entry with the same name and the same id apart from a _<number> suffix, else the one with the same name, else
    the one with the same id apart from the suffix."""
    import re
    from . import weapon_assembly as wa
    log = log or (lambda m: None)
    wid = cmds.getAttr(grp + ".fo4WeaponId") or ""
    try:
        return wa.catalogue_entry(wid)
    except Exception:
        pass
    name = cmds.getAttr(grp + ".fo4WeaponName") if cmds.attributeQuery("fo4WeaponName", node=grp, exists=True) else ""
    base = re.sub(r"_\d+$", "", wid)
    try:
        from . import weapon_library
        cands = weapon_library.entries()
    except Exception:
        cands = []
    by_name = [e for e in cands if name and e.get("name") == name]
    by_base = [e for e in cands if wid and re.sub(r"_\d+$", "", e.get("id", "")) == base]
    for pick in ([e for e in by_name if e in by_base], by_name, by_base):
        if len(pick) == 1:
            log("Weapon %s: its id %r is not in the catalogue or your library; using your library's %r (%s)."
                % (grp, wid, pick[0]["id"], pick[0].get("name", "")))
            return pick[0]
    log("Weapon %s: its id %r is not in the catalogue or your library%s." % (
        grp, wid, " (%d entries could match by name or id, so none was picked)" % len(set(id(e) for e in by_name + by_base))
        if by_name or by_base else ""))
    return None


def _texture_root(path, game):
    """The folder a loose texture was read from: its path without the game path at its end, or None."""
    if not path or not game or not os.path.isabs(path):
        return None
    p = os.path.normpath(path)
    g = os.path.normpath(game).lstrip("\\/")
    if p.lower().endswith(os.sep + g.lower()):
        return p[:len(p) - len(g) - 1]
    return None


def recorded_mod_folders(log=None):
    """The mod folders this scene names, whether or not they exist on this computer, each once:
    [{"folder", "from", "groups", "entry"}]. Sources, in order: a weapon group's fo4ModFolders, the mod_folders of its
    library entry (weapon_entry), the folder of each loose texture a file node points at (its path less its game
    path), and the part of an absolute part NIF path (fo4NifFile) before its meshes folder."""
    import maya.cmds as cmds
    import json as _json
    out = []

    def add(folder, source, grp=None, entry=None):
        if not folder:
            return
        folder = os.path.normpath(folder)
        for r in out:
            if user_paths._same(r["folder"], folder):
                if grp and grp not in r["groups"]:
                    r["groups"].append(grp)
                r["entry"] = r["entry"] or entry
                return
        out.append({"folder": folder, "from": source, "groups": [grp] if grp else [], "entry": entry})
    for g in _weapon_groups(cmds):
        if cmds.attributeQuery(FOLDERS_ATTR, node=g, exists=True):
            try:
                for f in _json.loads(cmds.getAttr(g + "." + FOLDERS_ATTR) or "[]"):
                    add(f, "weapon group", g)
            except ValueError:
                pass
        entry = weapon_entry(cmds, g, log)
        if entry:
            for f in entry.get("mod_folders") or []:
                add(f, "library entry %s" % entry.get("id"), g, entry if entry.get("user") else None)
    ship = [os.path.normcase(os.path.abspath(f)) for f in shipped_folders() + [PACKAGED]]
    # The package's shipped copy wherever the toolkit was when the scene was made (another computer or drive).
    ship_tail = os.path.normcase(os.sep + os.path.join("maya_fo4", "data", "weapons", "textures"))
    fetched_tail = os.path.normcase(os.sep + user_paths.FETCHED)
    for f in scene_texture_nodes():
        root = _texture_root(cmds.getAttr(f + ".fileTextureName") or "", cmds.getAttr(f + "." + GAME_ATTR) or "")
        # The shipped and fetched copies are searched anyway, so they are no mod folder; a cache path has no game
        # path at its end.
        if not root:
            continue
        r = os.path.normcase(os.path.abspath(root))
        if r in ship or r.endswith(ship_tail) or r.endswith(fetched_tail):
            continue
        add(root, "texture path")
    for n in cmds.ls("*.fo4NifFile", recursive=True, objectsOnly=True) or []:
        p = cmds.getAttr(n + ".fo4NifFile") or ""
        i = p.replace("/", "\\").lower().find("\\meshes\\")
        if i > 0 and os.path.isabs(p):
            add(p[:i], "part NIF path")
    return out


def find_scene_mod_folders(log=None):
    """recorded_mod_folders() found on this computer: {"folders": [existing folders], "moved": {recorded: found},
    "missing": [recorded folders not found], "records": recorded_mod_folders()}. A folder that does not exist is
    looked for with user_paths.find_moved_folder (a remembered move, another drive, a Mod Organizer 2 mods folder)."""
    log = log or (lambda m: None)
    rep = {"folders": [], "moved": {}, "missing": [], "records": recorded_mod_folders(log)}
    for r in rep["records"]:
        found = user_paths.find_moved_folder(r["folder"])
        r["found"] = found
        if found and not user_paths._same(found, r["folder"]):
            rep["moved"][r["folder"]] = found
            log("Mod folder %s (from the %s) is not here; found it at %s." % (r["folder"], r["from"], found))
        elif not found:
            rep["missing"].append(r["folder"])
            log("Mod folder %s (from the %s) is not on this computer, and no moved copy was found." % (r["folder"], r["from"]))
        if found and not any(user_paths._same(found, x) for x in rep["folders"]):
            rep["folders"].append(found)
    return rep


def scene_mod_folders():
    """Mod folders the scene's weapons and props were read from, where they are on this computer
    (find_scene_mod_folders()["folders"])."""
    return find_scene_mod_folders()["folders"]


def _remember_folders(cmds, found, extra, fixed_any, log):
    """After a fix: remember each moved folder in the settings, point library entries at it, and record on every
    weapon group the folders it was read from, so this scene finds them next time without the library."""
    import json as _json
    from . import weapon_library
    for old, new in found["moved"].items():
        try:
            user_paths.remember_moved_folder(old, new)
        except OSError as e:
            log("Could not remember %s -> %s in the settings: %s" % (old, new, e))
    # A folder picked by the user stands in for a missing folder of the same name.
    for f in extra:
        for old in list(found["missing"]):
            if os.path.basename(os.path.normpath(old)).lower() == os.path.basename(os.path.normpath(f)).lower():
                found["moved"][old] = f
                found["missing"].remove(old)
                for r in found["records"]:
                    if user_paths._same(r["folder"], old):
                        r["found"] = f
                try:
                    user_paths.remember_moved_folder(old, f)
                except OSError:
                    pass
    seen = set()
    for r in found["records"]:
        e = r.get("entry")
        if not e or e["id"] in seen:
            continue
        seen.add(e["id"])
        fmap = {k: v for k, v in found["moved"].items() if any(user_paths._same(k, m) for m in e.get("mod_folders") or [])}
        if not fmap:
            continue
        fresh = weapon_library.get(e["id"]) or e
        fresh["mod_folders"] = [weapon_library.remap(f, fmap) for f in fresh.get("mod_folders") or []]
        if fresh.get("source_folder"):
            fresh["source_folder"] = weapon_library.remap(fresh["source_folder"], fmap)
        fresh["plugins"] = [p if os.path.isfile(p) else weapon_library.remap(p, fmap) for p in fresh.get("plugins") or []]
        try:
            weapon_library.save(fresh)
            log("Library weapon %s now points at %s." % (e["id"], ", ".join(fresh["mod_folders"])))
        except OSError as err:
            log("Could not update library weapon %s: %s" % (e["id"], err))
    if not fixed_any and not found["moved"]:
        return
    for g in _weapon_groups(cmds):
        folders = []
        for r in found["records"]:
            if r.get("found") and (g in r["groups"] or not r["groups"]) and r["from"] != "part NIF path":
                if not any(user_paths._same(r["found"], x) for x in folders):
                    folders.append(r["found"])
        for f in extra:
            if not any(user_paths._same(f, x) for x in folders):
                folders.append(f)
        if not folders:
            continue
        try:
            if not cmds.attributeQuery(FOLDERS_ATTR, node=g, exists=True):
                cmds.addAttr(g, longName=FOLDERS_ATTR, dataType="string")
            cmds.setAttr(g + "." + FOLDERS_ATTR, _json.dumps(folders), type="string")
        except Exception as err:                 # a referenced or locked group keeps what it had
            log("Could not record the mod folders on %s: %s" % (g, err))


def _texture_params(cmds, f):
    """(role, max_size, alpha_test, alpha_ref, material path) of a file node, from its name (<base>_<role>) and the
    fo4MaterialKey of its shading group ("<spec key>|<max size>|<version>|<shader>"; a NIF spec key holds the alpha
    test flag and threshold, a material key is the .bgsm/.bgem path)."""
    import re
    role = cmds.getAttr(f + ".fo4TexRole") if cmds.attributeQuery("fo4TexRole", node=f, exists=True) else ""
    if role not in ("diffuse", "normal", "glow"):
        # Nodes made before fo4TexRole: <base>_<role>, maybe with a number Maya added on a name clash; a file
        # feeding a bump2d is a normal map whatever its name.
        m = re.search(r"_(diffuse|normal|glow)\d*$", f.split("|")[-1].split(":")[-1])
        role = m.group(1) if m else "diffuse"
        if cmds.listConnections(f + ".outAlpha", type="bump2d"):
            role = "normal"
    max_size, alpha_test, ref, material = texture_max(), False, 128, None
    for sg in cmds.listConnections(f + ".message", type="shadingEngine") or []:
        if not cmds.attributeQuery("fo4MaterialKey", node=sg, exists=True):
            continue
        parts = (cmds.getAttr(sg + ".fo4MaterialKey") or "").rsplit("|", 3)
        if len(parts) != 4:
            continue
        try:
            max_size = int(parts[1])
        except ValueError:
            pass
        if parts[0].startswith("nif|"):
            p = parts[0].split("|")
            if len(p) >= 7:
                alpha_test = p[5] == "1"
                try:
                    ref = int(float(p[6]))
                except ValueError:
                    pass
        elif parts[0]:
            material = parts[0]
        break
    return role, max_size, alpha_test, ref, material


def fix_texture_paths(extra_folders=(), log=None, progress=None, remember=True):
    """Point every weapon and prop file node whose file is missing at a file that exists: the same texture found
    again (loose in a mod folder, the shipped copy, the cache) or made again in the texture cache from the game
    files, with the alpha cut-out, palette and size cap of the original import. progress(i, n) may return False to
    stop.

    The mod folders come from extra_folders, then find_scene_mod_folders(): folders the scene or its library entries
    recorded, found again when a drive letter, a Mod Organizer 2 install or a computer changed. remember=True keeps
    what was found: the move in the settings (user_paths.remember_moved_folder), the library entry's mod folders,
    and the folders on each weapon group (fo4ModFolders, saved with the scene).

    Returns {"checked", "missing", "fixed": [node], "not_found": [game path], "errors": [text], "folders": [searched
    mod folders], "moved": {recorded folder: found}, "missing_folders": [recorded folders not found]}."""
    import maya.cmds as cmds
    log = log or (lambda m: None)
    nodes = scene_texture_nodes()
    todo = [f for f in nodes if not os.path.isfile(cmds.getAttr(f + ".fileTextureName") or "")]
    report = {"checked": len(nodes), "missing": len(todo), "fixed": [], "not_found": [], "errors": [],
              "folders": [], "moved": {}, "missing_folders": []}
    if not todo:
        return report
    extra = [os.path.normpath(f) for f in extra_folders if f]
    found = find_scene_mod_folders(log)
    folders = extra + [f for f in found["folders"] if not any(user_paths._same(f, x) for x in extra)]
    report["folders"] = folders
    log("Looking for %d missing textures (mod folders: %s)." % (len(todo), ", ".join(folders) or "none"))
    lib = asset_library(folders)
    cmds.undoInfo(openChunk=True, chunkName="F4 Toolkit: Fix texture paths")
    try:
        _fix_nodes(cmds, lib, todo, report, progress)
        if remember:
            _remember_folders(cmds, found, extra, bool(report["fixed"]), log)
    finally:
        cmds.undoInfo(closeChunk=True)
    report["moved"] = dict(found["moved"])
    report["missing_folders"] = list(found["missing"])
    if report["fixed"]:
        try:
            cmds.ogs(reloadTextures=True)
        except Exception:
            pass
    return report


def _fix_nodes(cmds, lib, todo, report, progress):
    for i, f in enumerate(todo):
        if progress and progress(i, len(todo)) is False:
            break
        game = cmds.getAttr(f + "." + GAME_ATTR)
        role, max_size, alpha_test, ref, material = _texture_params(cmds, f)
        alpha_ref, palette = None, None
        try:
            if role == "diffuse":
                if material:
                    # The cut-out and palette come from the material file: without it the texture would come back
                    # plain, which looks right but is not, so it counts as not found.
                    mat = lib.material(material)
                    if mat is None:
                        if material not in report["not_found"]:
                            report["not_found"].append(material)
                        continue
                    if mat["alpha_test"]:
                        alpha_ref = mat["alpha_test_ref"]
                    t = mat["textures"]
                    if mat.get("grayscale_to_palette") and t.get("greyscale") and mat["kind"] == "bgsm":
                        palette = [t["greyscale"], float(mat.get("grayscale_to_palette_scale", 1.0))]
                        if lib.source_id(palette[0]) is None:
                            if palette[0] not in report["not_found"]:
                                report["not_found"].append(palette[0])
                            continue
                elif alpha_test:
                    alpha_ref = ref
            new = prepare_texture(lib, game, role, alpha_ref, max_size, palette=palette)
            if new and os.path.isfile(new):
                cmds.setAttr(f + ".fileTextureName", new.replace("\\", "/"), type="string")
                report["fixed"].append(f)
            elif game not in report["not_found"]:
                report["not_found"].append(game)
        except Exception as e:                   # one bad node (a locked attribute, an unreadable file) does not stop the rest
            report["errors"].append("%s (%s): %s" % (game, f, e))


def warn_missing_textures():
    """SceneOpened: say when weapon or prop textures point at missing files. Only checks files, never reads the game."""
    import maya.cmds as cmds
    try:
        n = len(missing_texture_nodes())
    except Exception:
        return
    if n:
        cmds.warning("[F4 Toolkit] %d weapon or prop texture%s in this scene point at missing files. In the toolkit's "
                     "Weapons tool press \"Fix texture paths\"." % (n, "" if n == 1 else "s"))
