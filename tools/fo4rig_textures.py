"""Game textures on the rig's display meshes, baked into the rig at build time (mayapy, stage 2).

Config: CONFIG["textures"]. Reuses the toolkit's material code by import (hax_fo4\\maya_fo4:
materials.shape_material resolves a shape's BGSM or texture set the way the game does,
materials.prepare_texture reads the texture from loose folders or the game's BA2 archives and
converts what Viewport 2.0 cannot draw: normal maps to PNG with Z rebuilt, cut-out diffuse maps,
greyscale-to-palette hair). Nothing in hax_fo4 is changed.

What this module adds for the rig build (the toolkit's apply_nif_materials covers rigid shapes
per scene with a per-user cache, which a rig file must not point at):
  * every converted file is copied into <rig folder>\\textures\\<game texture path> and the file
    nodes hold the path relative to the rig scene ("textures/actors/..."). Maya resolves a
    relative texture path against the folder of the scene file that holds the node, also when
    that scene is referenced from another folder (verified, docs\\research\\06 revision 7), so the
    rig folder can move as a whole.
  * skinned shapes (body, hands, head, head parts) are covered: the shapes come from the mesh's
    own record (fo4ShapeName or fo4ShapeNames), not from the rigid-shape rule.
  * one light network per material: lambert (diffuse 1), diffuse file, tangent space normal file
    through bump2d, transparency from diffuse alpha only for alpha materials.
    Meshes that share a material share the shading group (head rear and body use one).
  * a head part's texture set (HDPT TNAM) replaces the diffuse of its material, as in game
    (the default eyes are EyeHazel.dds, not the Eyes.BGSM default EyeBrown.dds).
Records every mesh's sources in the returned table (written to fo4RigInfo.meshSources).
"""
import json
import os
import shutil
import sys

import maya.cmds as cmds

try:
    import fo4rig_common as C
except ImportError:
    # Loaded by file path (fo4_rig_tools._sibling) with this folder not on sys.path.
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("fo4rig_common", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                        "fo4rig_common.py"))
    C = _ilu.module_from_spec(_spec)
    sys.modules["fo4rig_common"] = C
    _spec.loader.exec_module(C)

sys.path.insert(0, os.path.join(C.RIG_ROOT, "hax_fo4"))


def _libs(cfg):
    from maya_fo4 import materials as mt
    folders = [f for f in cfg["loose_folders"] if os.path.isdir(f)] + [cfg["game_data"]]
    archives = [os.path.join(cfg["game_data"], a) for a in mt.GAME_ARCHIVES]
    return mt, mt.AssetLibrary(folders, archives)


def data_path(abs_path):
    """'meshes\\...' from an absolute path below a Meshes folder."""
    p = abs_path.replace("/", "\\")
    low = p.lower()
    i = low.rfind("\\meshes\\")
    return p[i + 1:] if i >= 0 else p


def mesh_records(root):
    """[(mesh transform long name, source nif, [shape names in face order])] under the geometry root."""
    out = []
    for shape in cmds.listRelatives(root, allDescendents=True, type="mesh", fullPath=True) or []:
        if cmds.getAttr(shape + ".intermediateObject"):
            continue
        xf = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
        if not cmds.attributeQuery("fo4SourceNif", node=xf, exists=True):
            continue
        if cmds.attributeQuery("fo4ShapeNames", node=xf, exists=True):
            shapes = json.loads(cmds.getAttr(xf + ".fo4ShapeNames"))
        else:
            shapes = [cmds.getAttr(xf + ".fo4ShapeName")]
        out.append((xf, cmds.getAttr(xf + ".fo4SourceNif"), shapes))
    return out


class Builder(object):
    def __init__(self, cfg, out_root):
        self.cfg = cfg
        self.mt, self.lib = _libs(cfg)
        self.out_root = out_root
        self.tex_dir = os.path.join(out_root, cfg["folder"])
        self.cache = os.path.join(C.BUILD_WORK, "texcache")
        os.makedirs(self.cache, exist_ok=True)
        os.environ["FO4_TEXTURE_CACHE"] = self.cache
        self.sgs = {}
        self.files = {}          # (game path, role, variant) -> relative path
        self.report = {"materials": 0, "files": {}, "missing": [], "errors": [], "stats": {}}

    def _export(self, game_path, role, alpha_ref=None, palette=None):
        """Converted texture copied into the rig's texture folder; returns the relative path."""
        key = (game_path, role, alpha_ref, tuple(palette) if palette else None)
        if key in self.files:
            return self.files[key]
        produced = self.mt.prepare_texture(self.lib, game_path, role, alpha_ref, self.cfg["max_size"],
                                           self.report["stats"], palette=palette)
        if produced is None:
            self.report["missing"].append(game_path)
            self.files[key] = None
            return None
        g = self.mt.norm(game_path)
        rel_dir = os.path.dirname(g)
        stem = os.path.splitext(os.path.basename(g))[0]
        if role == "normal":
            stem += "_vp"            # Z rebuilt and Y flipped for Maya (materials.normal_rgb)
        if alpha_ref is not None:
            stem += "_cut%d" % int(alpha_ref)
        if palette:
            stem += "_pal_" + os.path.splitext(os.path.basename(self.mt.norm(palette[0])))[0]
        ext = os.path.splitext(produced)[1].lower()
        # Game texture paths start with "textures\"; the rig folder mirrors them from there.
        if rel_dir.split("\\")[0] == self.cfg["folder"].lower():
            rel_dir = rel_dir.split("\\", 1)[1] if "\\" in rel_dir else ""
        rel = os.path.join(self.cfg["folder"], rel_dir, stem + ext)
        dst = os.path.join(self.out_root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(produced, dst)
        where = self.lib.locate(game_path)
        rel_posix = rel.replace("\\", "/")
        self.files[key] = rel_posix
        self.report["files"][rel_posix] = {"game": g, "role": role, "bytes": os.path.getsize(dst),
                                           "from": (where[1] if where[0] == "file" else os.path.basename(where[1].path))}
        return rel_posix

    def _file_node(self, base, role, rel, place, raw):
        f = cmds.shadingNode("file", name="%s_%s" % (base, role), asTexture=True, isColorManaged=True)
        cmds.connectAttr(place + ".outUV", f + ".uvCoord", force=True)
        cmds.connectAttr(place + ".outUvFilterSize", f + ".uvFilterSize", force=True)
        cmds.setAttr(f + ".ignoreColorSpaceFileRules", 1)
        cmds.setAttr(f + ".fileTextureName", rel, type="string")
        cmds.setAttr(f + ".colorSpace", "Raw" if raw else "sRGB", type="string")
        return f

    def shading_group(self, spec, override_diffuse=None, label="mat"):
        tex = dict(spec["textures"])
        if override_diffuse:
            tex["diffuse"] = override_diffuse
        if not tex.get("diffuse"):
            return None, None
        cut = spec["alpha_test"]
        blend = spec["alpha_blend"] and not cut
        palette = spec.get("palette")
        key = json.dumps([tex.get("diffuse"), tex.get("normal"), cut, spec["alpha_ref"] if cut else None, blend,
                          palette, spec["uv_offset"], spec["uv_scale"], spec["two_sided"]])
        if key in self.sgs:
            return self.sgs[key]
        diffuse = self._export(tex["diffuse"], "diffuse", spec["alpha_ref"] if cut else None, palette)
        if diffuse is None:
            self.sgs[key] = (None, None)
            return None, None
        normal = None
        if tex.get("normal"):
            try:
                normal = self._export(tex["normal"], "normal")
            except Exception as e:
                self.report["errors"].append("%s: %s" % (tex["normal"], e))
        base = "fo4tex_" + "".join(ch if ch.isalnum() else "_" for ch in label)[:40]
        # Lambert, diffuse weight 1 (revision 7 follow-up): under Viewport 2.0's default light a
        # standardSurface drew the skin at 0.59 of the lambert's value (measured, chest region 90 against
        # 151 of 255), and a lambert is the cheaper shader (playblast 105.8 against 90.7 fps).
        shader = cmds.shadingNode("lambert", name=base + "_MAT", asShader=True)
        sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=base + "_SG")
        cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader", force=True)
        place = cmds.shadingNode("place2dTexture", name=base + "_p2d", asUtility=True)
        su, sv = spec["uv_scale"]
        ou, ov = spec["uv_offset"]
        cmds.setAttr(place + ".repeatU", su)
        cmds.setAttr(place + ".repeatV", sv)
        cmds.setAttr(place + ".offsetU", ou)
        cmds.setAttr(place + ".offsetV", 1.0 - sv - ov)
        d = self._file_node(base, "diffuse", diffuse, place, False)
        for a in ("repeatUV", "offset"):
            cmds.connectAttr("%s.%s" % (place, a), "%s.%s" % (d, a), force=True)
        cmds.setAttr(shader + ".diffuse", 1.0)
        cmds.connectAttr(d + ".outColor", shader + ".color", force=True)
        if normal:
            n = self._file_node(base, "normal", normal, place, True)
            for a in ("repeatUV", "offset"):
                cmds.connectAttr("%s.%s" % (place, a), "%s.%s" % (n, a), force=True)
            bump = cmds.shadingNode("bump2d", name=base + "_bump", asUtility=True)
            cmds.setAttr(bump + ".bumpInterp", 1)
            cmds.connectAttr(n + ".outAlpha", bump + ".bumpValue", force=True)
            cmds.connectAttr(bump + ".outNormal", shader + ".normalCamera", force=True)
        if cut or blend:
            # Transparency from the diffuse alpha. A cut-out file holds only 0 and 255, which Viewport
            # 2.0's alpha cut prepass (hardwareRenderingGlobals.alphaCutPrepass) draws with depth.
            cmds.connectAttr(d + ".outTransparency", shader + ".transparency", force=True)
        for attr, value in (("fo4MaterialFile", spec["material"] or ""), ("fo4MaterialKey", key)):
            cmds.addAttr(sg, longName=attr, dataType="string")
            cmds.setAttr(sg + "." + attr, value, type="string")
        rec = {"material": spec["material"], "diffuse": {"game": self.mt.norm(tex["diffuse"]), "file": diffuse},
               "alpha": "cutout" if cut else ("blend" if blend else "opaque"), "two_sided": bool(spec["two_sided"])}
        if normal:
            rec["normal"] = {"game": self.mt.norm(tex["normal"]), "file": normal}
        if palette:
            rec["palette"] = {"game": self.mt.norm(palette[0]), "row": palette[1]}
        if override_diffuse:
            rec["diffuse"]["from_texture_set"] = True
        self.sgs[key] = (sg, rec)
        self.report["materials"] += 1
        return sg, rec

    def blank_sg(self):
        if "blank" not in self.sgs:
            shader = cmds.shadingNode("lambert", name="fo4tex_blankDecal_MAT", asShader=True)
            cmds.setAttr(shader + ".transparency", 1, 1, 1, type="double3")
            sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="fo4tex_blankDecal_SG")
            cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader", force=True)
            self.sgs["blank"] = (sg, None)
        return self.sgs["blank"][0]

    def texture_mesh(self, mesh, nif_path, shapes, override=None):
        from maya_fo4 import nif_reader as nr
        nif = nr.NifFile(nif_path)
        # Material swap (MSWP) the armor addon applies, recorded on the mesh by its builder
        # (fo4rig_outfit): {base material: substitute}, compared on normalised paths.
        if cmds.attributeQuery("fo4MaterialSwap", node=mesh, exists=True):
            nif = _SwappedNif(nif, json.loads(cmds.getAttr(mesh + ".fo4MaterialSwap")), self.mt)
        by_name = {s.name: s for s in nif.shapes()}
        start = 0
        rows = []
        mesh_shape = [s for s in cmds.listRelatives(mesh, shapes=True, fullPath=True, type="mesh")
                      if not cmds.getAttr(s + ".intermediateObject")][0]
        nfaces = cmds.polyEvaluate(mesh_shape, face=True)
        counts = [len([t for t in by_name[n].triangles if len(set(t)) == 3]) for n in shapes]
        if sum(counts) != nfaces:
            raise RuntimeError("%s: shapes %r have %d faces, the mesh %d" % (mesh, shapes, sum(counts), nfaces))
        for name, n in zip(shapes, counts):
            s = by_name[name]
            spec = self.mt.shape_material(nif, s, self.lib)
            if (override or {}).get("alpha_cut") is not None:
                # A blended material drawn as a cut-out at this alpha (eyelashes): no sorting pass.
                spec["alpha_test"], spec["alpha_ref"], spec["alpha_blend"] = True, int(override["alpha_cut"]), False
            hair_palette = None
            if (override or {}).get("hair_color") and spec.get("palette"):
                # Greyscale to palette (hair): the diffuse stays greyscale and the palette row is chosen in
                # the scene by fo4rig_haircolor (View_M.hairColor), as the game picks it from the hair colour form.
                hair_palette = spec.pop("palette")
            sg, rec = self.shading_group(spec, (override or {}).get("diffuse"),
                                         label=os.path.splitext(os.path.basename(spec["material"] or name))[0])
            row = {"shape": name, "first_face": start, "faces": n, "material": spec["material"]}
            if getattr(nif, "swaps_used", None) and nif.swaps_used.get(name):
                row["materialSwap"] = nif.swaps_used[name]
            if sg:
                cmds.sets("%s.f[%d:%d]" % (mesh_shape, start, start + n - 1), edit=True, forceElement=sg)
                row["textures"] = rec
                if hair_palette:
                    row["hairPalette"] = {"game": self.mt.norm(hair_palette[0]), "materialRow": hair_palette[1], "sg": sg}
            elif spec["material"] and not spec["textures"] and not spec["missing"] and not spec["error"]:
                # A material file that exists and names no texture: the power armor's blank decal
                # placeholders (T60BodyDecal_Blank.BGSM), which paint job material swaps fill in.
                # Inferred: the game draws nothing for them, so they get a fully transparent material.
                cmds.sets("%s.f[%d:%d]" % (mesh_shape, start, start + n - 1), edit=True, forceElement=self.blank_sg())
                row["textures"] = {"material": spec["material"], "alpha": "blank"}
            else:
                row["textures"] = None
                self.report["missing"].append("%s %s: no diffuse texture" % (mesh.split("|")[-1], name))
            start += n
            rows.append(row)
        return rows


class _SwappedNif(object):
    """A NIF whose shapes' material paths go through an armor addon's material swap (MSWP BNAM -> SNAM),
    as the game applies it when it loads the addon model. Everything else is the NIF's own."""

    def __init__(self, nif, swap, mt):
        self._nif = nif
        self._mt = mt
        self._swap = {self._key(k): v for k, v in swap.items()}
        self.swaps_used = {}

    def _key(self, p):
        p = (p or "").replace("/", "\\").lower().strip()
        return p[len("materials\\"):] if p.startswith("materials\\") else p

    def __getattr__(self, a):
        return getattr(self._nif, a)

    def shader_info(self, shape):
        info = dict(self._nif.shader_info(shape))
        sub = self._swap.get(self._key(info.get("material")))
        if sub:
            self.swaps_used[shape.name] = {"base": info.get("material"), "swap": sub}
            info["material"] = sub
        return info


def build(config, out_root):
    """Texture every recorded mesh under the geometry root. Returns {mesh name: record}."""
    cfg = config["textures"]
    b = Builder(cfg, out_root)
    overrides = cfg.get("overrides", {})
    table = {}
    for mesh, nif_path, shapes in mesh_records(config["geometry"]["root"]):
        name = mesh.split("|")[-1]
        rows = b.texture_mesh(mesh, nif_path, shapes, overrides.get(name))
        # Leave the old lambert nodes (one per mesh, made by the base scene) for the clean-up below.
        table[name] = {"nif": data_path(nif_path), "nifSource": nif_path, "shapes": shapes, "faceOrder": rows}
    # Drop the grey lamberts no mesh uses any more.
    unused = []
    for sg in cmds.ls(type="shadingEngine"):
        if sg in ("initialShadingGroup", "initialParticleSE") or cmds.sets(sg, q=True):
            continue
        if sg.endswith("_matSG"):
            mats = cmds.listConnections(sg + ".surfaceShader", source=True, destination=False) or []
            unused += [sg] + mats
    if unused:
        cmds.delete(unused)
    b.report["textures_folder"] = cfg["folder"]
    return table, b.report


# Viewport 2.0 scene settings the textured rig needs (revision 7 follow-up). With the default object
# sorting, cut-out hair is drawn as transparency without depth, so inner hair cards cover outer ones in
# horizontal bands; the alpha cut prepass draws 0/255 alpha with depth (compared in GUI Maya).
VIEWPORT_SETTINGS = {"alphaCutPrepass": 1}


def viewport_settings(config=None, namespace_free=True):
    """Set the Viewport 2.0 settings on hardwareRenderingGlobals. They live in the scene: the rig
    and final scenes carry them, and a scene that references the rig gets them from
    fo4_rig_tools.viewport_settings()."""
    vals = dict(VIEWPORT_SETTINGS)
    vals.update(((config or {}).get("textures") or {}).get("viewport", {}))
    for a, v in vals.items():
        cmds.setAttr("hardwareRenderingGlobals." + a, v)
    return vals


def relative_texture_paths(ma_path, folders):
    """Rewrite file texture paths that Maya saved absolute back to paths relative to the scene.

    Maya stores the relative "textures/..." it was given, except when the relative path happens to
    resolve while the scene is built (the process's working folder or project holds a textures folder):
    then it saves the absolute path it found (seen on the staged build after the first promotion, which
    pointed every texture at the live folder). Any "<folder>/textures/..." of the given folders becomes
    "textures/...". Returns the number of paths rewritten."""
    import re as _re
    with open(ma_path, encoding="utf-8", errors="surrogateescape") as f:
        text = f.read()
    n = 0
    for folder in folders:
        pre = os.path.abspath(folder).replace("\\", "/").rstrip("/") + "/"
        pat = _re.compile(r'(setAttr "\.ftn" -type "string" ")' + _re.escape(pre), _re.IGNORECASE)
        text, k = pat.subn(lambda m: m.group(1), text)
        n += k
    if n:
        with open(ma_path + ".tmp", "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(text)
        os.replace(ma_path + ".tmp", ma_path)
    return n


def strip_external_content_metadata(ma_path):
    """Remove Maya's externalContentTable metadata from a saved .ma. Maya writes it for file
    texture nodes; a referenced file that carries metadata makes every reference load print
    "Scene-Metadata is not supported for referenced files". The table only remembers where
    the file path editor found each file; nothing reads it back. Returns the lines removed."""
    with open(ma_path, encoding="utf-8", errors="surrogateescape") as f:
        lines = f.read().split("\n")
    keep, removed, skipping = [], 0, False
    for ln in lines:
        if skipping:
            # The statement continues ("\t\t-scn;") until a line ends with ";".
            removed += 1
            skipping = not ln.rstrip().endswith(";")
            continue
        if ln.startswith("applyMetadata ") and "name externalContentTable" in ln:
            other = ln.count("\\nchannel\\nname ") + ln.count('"channel\\nname ') - 1
            if other > 0:
                raise RuntimeError("applyMetadata line holds more than the external content table; not stripped")
            removed += 1
            skipping = not ln.rstrip().endswith(";")
            continue
        if ln.startswith("dataStructure ") and "name=externalContentTable" in ln:
            removed += 1
            skipping = not ln.rstrip().endswith(";")
            continue
        keep.append(ln)
    if removed:
        with open(ma_path + ".tmp", "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write("\n".join(keep))
        os.replace(ma_path + ".tmp", ma_path)
    return removed
