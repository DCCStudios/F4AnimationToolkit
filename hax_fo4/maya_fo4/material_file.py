"""Read Fallout 4 material files: BGSM (lighting shader) and BGEM (effect shader). Read only.

    from maya_fo4 import material_file as mf
    m = mf.read_material(data)       # bytes of a .bgsm or .bgem
    m["textures"]["diffuse"], m["alpha_test"], m["two_sided"], m["uv_scale"]

The layout follows the Material Editor library (MaterialLib BaseMaterialFile, BGSM, BGEM, as
vendored in the FO4 Animation Previewer) and was checked against every weapon material of the
game and of the mods in the test run: a file must be consumed to its last byte.

Common header (both kinds):
  u32 magic ("BGSM" or "BGEM"), u32 version, u32 tile flags (bit 1 U, bit 0 V),
  f32 u offset, v offset, u scale, v scale, f32 alpha, u8 + u32 + u32 alpha blend mode,
  u8 alpha test reference, bool alpha test, bool z write, bool z test, bool screen space
  reflections, bool wetness SSR, bool decal, bool two sided, bool decal no fade,
  bool non occluder, bool refraction, bool refraction falloff, f32 refraction power,
  version < 10: bool environment mapping, f32 mask scale; else bool depth bias,
  bool grayscale to palette, version >= 6: u8 mask writes.
Strings are u32 length (with the terminating zero) and characters.
"""
import struct


class MaterialError(Exception):
    pass


class _R(object):
    def __init__(self, data):
        self.d = data
        self.p = 0

    def u8(self):
        v = self.d[self.p]
        self.p += 1
        return v

    def b(self):
        return bool(self.u8())

    def u32(self):
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def f(self):
        v = struct.unpack_from("<f", self.d, self.p)[0]
        self.p += 4
        return v

    def color(self):
        return [self.f(), self.f(), self.f()]

    def s(self):
        n = self.u32()
        if n > 1024 or self.p + n > len(self.d):
            raise MaterialError("bad string length %d at %d" % (n, self.p - 4))
        v = self.d[self.p:self.p + n]
        self.p += n
        return v.split(b"\0")[0].decode("latin-1")


BLEND = {(0, 6, 7): "unknown", (0, 0, 0): "none", (1, 6, 7): "standard", (1, 6, 0): "additive", (1, 4, 1): "multiplicative"}


def _header(r, m):
    m["version"] = r.u32()
    tile = r.u32()
    m["tile_u"], m["tile_v"] = bool(tile & 2), bool(tile & 1)
    m["uv_offset"] = [r.f(), r.f()]
    m["uv_scale"] = [r.f(), r.f()]
    m["alpha"] = r.f()
    key = (r.u8(), r.u32(), r.u32())
    m["alpha_blend_mode"] = BLEND.get(key, "other %s" % (key,))
    m["alpha_blend"] = m["alpha_blend_mode"] in ("standard", "additive", "multiplicative")
    m["alpha_test_ref"] = r.u8()
    m["alpha_test"] = r.b()
    m["z_write"], m["z_test"] = r.b(), r.b()
    m["ssr"], m["wet_ssr"] = r.b(), r.b()
    m["decal"], m["two_sided"], m["decal_no_fade"], m["non_occluder"] = r.b(), r.b(), r.b(), r.b()
    m["refraction"], m["refraction_falloff"] = r.b(), r.b()
    m["refraction_power"] = r.f()
    v = m["version"]
    if v < 10:
        m["env_mapping"] = r.b()
        m["env_mask_scale"] = r.f()
    else:
        m["depth_bias"] = r.b()
    m["grayscale_to_palette"] = r.b()
    if v >= 6:
        m["mask_writes"] = r.u8()


def _bgsm(r, m):
    v = m["version"]
    t = m["textures"]
    t["diffuse"], t["normal"], t["smooth_spec"], t["greyscale"] = r.s(), r.s(), r.s(), r.s()
    if v > 2:
        t["glow"], t["wrinkles"], t["specular"], t["lighting"], t["flow"] = r.s(), r.s(), r.s(), r.s(), r.s()
        if v >= 17:
            t["distance_field_alpha"] = r.s()
    else:
        t["envmap"], t["glow"], t["inner_layer"], t["wrinkles"], t["displacement"] = r.s(), r.s(), r.s(), r.s(), r.s()
    m["editor_alpha_ref"] = r.b()
    if v >= 8:
        m["translucency"] = r.b()
        r.b()
        r.b()
        r.color()
        r.f()
        r.f()
    else:
        m["rim_lighting"] = r.b()
        r.f()
        r.f()
        m["subsurface"] = r.b()
        r.f()
    m["specular_enabled"] = r.b()
    m["specular_color"] = r.color()
    m["specular_mult"] = r.f()
    m["smoothness"] = r.f()
    m["fresnel_power"] = r.f()
    r.f()
    r.f()
    r.f()
    if v < 10:
        r.f()
    r.f()
    r.f()
    if v > 2:
        m["pbr"] = r.b()
        if v >= 9:
            r.b()
            r.f()
    m["root_material"] = r.s()
    m["aniso_lighting"] = r.b()
    m["emit_enabled"] = r.b()
    if m["emit_enabled"]:
        m["emit_color"] = r.color()
    m["emit_mult"] = r.f()
    m["model_space_normals"] = r.b()
    m["external_emittance"] = r.b()
    if v >= 12:
        r.f()
    if v >= 13:
        r.b()
        r.f()
        r.f()
        r.f()
    if v < 8:
        r.b()
    m["receive_shadows"], m["hide_secret"], m["cast_shadows"], m["dissolve_fade"], m["assume_shadowmask"] = r.b(), r.b(), r.b(), r.b(), r.b()
    m["glowmap"] = r.b()
    if v < 7:
        r.b()
        r.b()
    m["hair"] = r.b()
    r.color()
    m["tree"], m["facegen"], m["skin_tint"], m["tessellate"] = r.b(), r.b(), r.b(), r.b()
    if v < 3:
        for _ in range(5):
            r.f()
    m["grayscale_to_palette_scale"] = r.f()
    if v >= 1:
        r.b()
    if v >= 3:
        m["terrain"] = r.b()
        if m["terrain"]:
            if v == 3:
                r.u32()
            r.f()
            r.f()
            r.f()


def _bgem(r, m):
    v = m["version"]
    t = m["textures"]
    t["diffuse"], t["greyscale"], t["envmap"], t["normal"], t["envmap_mask"] = r.s(), r.s(), r.s(), r.s(), r.s()
    if v >= 11:
        t["specular"], t["lighting"], t["glow"] = r.s(), r.s(), r.s()
    if v >= 21:
        r.s()
        r.s()
        m["glass"] = r.b()
        if m["glass"]:
            r.color()
            r.f()
            if v >= 22:
                r.f()
            r.f()
    if v >= 10:
        m["env_mapping"] = r.b()
        m["env_mask_scale"] = r.f()
    m["blood"], m["effect_lighting"], m["falloff"], m["falloff_color"], m["grayscale_to_palette_alpha"], m["soft"] = (
        r.b(), r.b(), r.b(), r.b(), r.b(), r.b())
    m["base_color"] = r.color()
    m["base_color_scale"] = r.f()
    m["falloff_angles"] = [r.f(), r.f()]
    m["falloff_opacity"] = [r.f(), r.f()]
    m["lighting_influence"] = r.f()
    r.u8()
    m["soft_depth"] = r.f()
    if v >= 11:
        m["emit_color"] = r.color()
    if v >= 15:
        r.f()
        r.f()
        r.f()
    if v >= 16:
        m["glowmap"] = r.b()
    if v >= 20:
        r.b()


JSON_TEXTURES = {"sDiffuseTexture": "diffuse", "sBaseTexture": "diffuse", "sNormalTexture": "normal", "sSmoothSpecTexture": "smooth_spec",
                 "sGreyscaleTexture": "greyscale", "sGrayscaleTexture": "greyscale", "sGlowTexture": "glow", "sEnvmapTexture": "envmap"}


def _color_hex(v, default=(1.0, 1.0, 1.0)):
    try:
        s = v.lstrip("#")
        return [int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except Exception:
        return list(default)


def read_json_material(data, path=""):
    """The JSON form the Material Editor can save (keys like bAlphaTest, sDiffuseTexture). Some mods ship it."""
    import json
    try:
        j = json.loads(bytes(data).decode("utf-8-sig"))
    except Exception as e:
        raise MaterialError("%s: not a JSON material (%s)" % (path, e))
    bgem = "sBaseTexture" in j or "bBloodEnabled" in j
    blend = (j.get("eAlphaBlendMode") or "None").lower()
    m = {"kind": "bgem" if bgem else "bgsm", "path": path, "version": -1, "json": True,
         "textures": {JSON_TEXTURES[k]: tex_path(v) for k, v in j.items() if k in JSON_TEXTURES and v and str(v).strip()},
         "tile_u": bool(j.get("bTileU", True)), "tile_v": bool(j.get("bTileV", True)),
         "uv_offset": [float(j.get("fUOffset", 0)), float(j.get("fVOffset", 0))],
         "uv_scale": [float(j.get("fUScale", 1)), float(j.get("fVScale", 1))], "alpha": float(j.get("fAlpha", 1)),
         "alpha_blend_mode": blend, "alpha_blend": blend in ("standard", "additive", "multiplicative"),
         "alpha_test_ref": int(j.get("fAlphaTestRef", 128)), "alpha_test": bool(j.get("bAlphaTest", False)),
         "two_sided": bool(j.get("bTwoSided", False)), "refraction": bool(j.get("bRefraction", False)),
         "grayscale_to_palette": bool(j.get("bGrayscaleToPaletteColor", False)),
         "grayscale_to_palette_scale": float(j.get("fGrayscaleToPaletteScale", 1)),
         "specular_mult": float(j.get("fSpecularMult", 1)), "smoothness": float(j.get("fSmoothness", 1)),
         "emit_enabled": bool(j.get("bEmitEnabled", False)), "emit_color": _color_hex(j.get("cEmittanceColor", "#ffffff")),
         "emit_mult": float(j.get("fEmittanceMult", 1)), "glowmap": bool(j.get("bGlowmap", False)),
         "base_color": _color_hex(j.get("cBaseColor", "#ffffff")), "glass": bool(j.get("bGlassEnabled", False)),
         "root_material": j.get("sRootMaterialPath", ""), "consumed": len(data), "size": len(data)}
    return m


def read_material(data, path=""):
    """A dict: kind ("bgsm" or "bgem"), version, textures {role: data path}, flags and values.
    Binary files must parse to their exact length (MaterialError otherwise). JSON material files
    (version -1, "json": True) are read too."""
    if len(data) < 8:
        raise MaterialError("%s: too short" % path)
    if bytes(data[:1]) == b"{" or bytes(data[:4]) == b"\xef\xbb\xbf{":
        return read_json_material(data, path)
    magic = bytes(data[:4])
    if magic not in (b"BGSM", b"BGEM"):
        raise MaterialError("%s: not a material file (%r)" % (path, magic))
    r = _R(data)
    r.p = 4
    m = {"kind": magic.decode().lower(), "path": path, "textures": {}}
    try:
        _header(r, m)
        (_bgsm if magic == b"BGSM" else _bgem)(r, m)
    except (struct.error, IndexError) as e:
        raise MaterialError("%s: ran past the end (%s)" % (path, e))
    m["consumed"] = r.p
    m["size"] = len(data)
    if r.p != len(data):
        raise MaterialError("%s: parsed %d of %d bytes (version %d)" % (path, r.p, len(data), m["version"]))
    m["textures"] = {k: tex_path(v) for k, v in m["textures"].items() if v and v.strip()}
    return m


def tex_path(p):
    """Normalise a texture path from a material or a NIF to 'textures\\...' lower case."""
    p = (p or "").replace("/", "\\").strip().strip("\\").lower()
    if not p:
        return ""
    i = p.find("textures\\")
    if i >= 0:
        return p[i:]
    if ":" in p:
        return p
    return "textures\\" + p


def mat_path(p):
    """Normalise a material path to 'materials\\...' lower case."""
    p = (p or "").replace("/", "\\").strip().strip("\\").lower()
    if not p:
        return ""
    i = p.find("materials\\")
    if i >= 0:
        return p[i:]
    if ":" in p:
        return p
    return "materials\\" + p
