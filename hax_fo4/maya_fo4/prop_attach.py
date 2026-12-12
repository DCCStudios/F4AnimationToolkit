"""Show an animation object (prop) NIF on the AnimObject bones of a rig, display only.

    from maya_fo4 import prop_attach as pa
    pa.set_prop_sources(plugins=[r"...\\Animated Consumables.esp"], mod_roots=[r"...\\Animated Consumables"])
    pa.attach_from_clip(r"...\\UseNukaColaCherry.hkx", namespace="")   # props of the clip's annotations
    pa.attach_prop("AnimObjectStimpak", namespace="")                  # an ANIO editor ID
    pa.attach_prop(r"meshes\\animobjects\\animobjectpsycho.nif", bone="AnimObjectR1")
    pa.refresh_visibility(namespace="")     # show and hide from the timeline bookmarks again
    pa.remove_props(namespace="")

Name to model (an ANIO editor ID, as AnimObjLoad.<name> and AnimObjDraw.<name> annotations
write it): first the ANIO records of the plugins the user added (and their masters), read at use
time with plugin_reader, so a mod's records win over the game's; then the shipped table
(data\\weapons\\anio_models.json: Fallout4.esm, the DLC masters, Immersive Animation Framework).
A name that still does not resolve gets candidates: NIFs under the added mod folders and the
user's mod folders (user setting mod_folders) whose file names are closest to it.

Which bone the prop root rides: the NIF's own "Prn" string (the engine's parent node name) when
the rig has that bone, else the bone given, else the bone that carries most of the prop's skin
weight, else AnimObjectR1. The report says which rule chose it.

Skinned shapes (a stimpak plunger, a bottle cap, a canteen top) are bound with a real skinCluster
to the rig's game bones they name, with the file's weights and its skin-to-bone matrices as the
bind pre-matrices, so every vertex lands where the game's linear blend skinning puts it. A shape
skinned to a bone the rig does not have is cut into rigid pieces instead (the earlier method).

Materials and textures are looked up in the added mod folders first, then as for weapons.

Show and hide: refresh_visibility keys each prop's visibility from the timeline bookmarks an
imported clip leaves (AnimObjLoad and AnimObjDraw show the named prop, AnimObjUnequip with a name
hides that prop, without a name hides every prop), stepped. CullWeapons and UncullWeapons hide
and show the rig's weapon mesh the same way. CullBone.<bone> and UncullBone.<bone> hide and show the
weapon parts and props that ride that bone or a bone below it (keyed on lodVisibility, which the weapon
bench leaves free). The body mesh is skinned and is not cut by bone. "Always visible" removes those keys.

Each prop is a top-level group fo4Prop_<rig>_<name>, in no set but its shading groups, and
removing it removes everything it created (skinClusters included).
"""
import difflib
import json
import os
import re

from . import nif_reader as nr
from . import weapon_assembly as wa

HERE = os.path.dirname(os.path.abspath(__file__))
ANIO_TABLE = os.path.join(HERE, "data", "weapons", "anio_models.json")
ANIMOBJECT_BONES = ("AnimObjectA", "AnimObjectB", "AnimObjectL1", "AnimObjectL2", "AnimObjectL3",
                    "AnimObjectR1", "AnimObjectR2", "AnimObjectR3")
LOAD_EVENTS = ("AnimObjLoad.", "AnimObjDraw.")
PROP_ATTR = "fo4PropDisplay"
PLUGINS_VAR = "fo4PropPlugins"           # optionVar: plugin files, separated by ";"
ROOTS_VAR = "fo4PropModRoots"            # optionVar: mod folders, separated by ";"
ALWAYS_VAR = "fo4PropAlwaysVisible"

_TABLE = {}


def anio_table():
    """The shipped table: {editor ID lower case: {"edid", "model", "plugin", ...}}."""
    if not _TABLE:
        with open(ANIO_TABLE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for edid, rec in data["anio"].items():
            _TABLE[edid.lower()] = dict(rec, edid=edid)
    return _TABLE


# --------------------------------------------------------------------------- sources the user adds

def _option(name):
    try:
        import maya.cmds as cmds
        return cmds.optionVar(q=name) if cmds.optionVar(exists=name) else ""
    except Exception:
        return ""


def prop_sources():
    """(plugins, mod folders) the user added for props (remembered per user)."""
    env_p = os.environ.get("FO4_PROP_PLUGINS", "")
    env_r = os.environ.get("FO4_PROP_MOD_ROOTS", "")
    plugins = [p for p in (env_p or _option(PLUGINS_VAR)).split(";") if p.strip()]
    roots = [p for p in (env_r or _option(ROOTS_VAR)).split(";") if p.strip()]
    return plugins, roots


def set_prop_sources(plugins=None, mod_roots=None):
    """Remember the plugins and mod folders props are looked up in. A mod folder whose plugins are
    not listed adds them."""
    import maya.cmds as cmds
    plugins = list(plugins or [])
    roots = list(mod_roots or [])
    for r in roots:
        try:
            for f in sorted(os.listdir(r)):
                p = os.path.join(r, f)
                if f.lower().endswith((".esp", ".esm", ".esl")) and p not in plugins:
                    plugins.append(p)
        except OSError:
            pass
    cmds.optionVar(stringValue=(PLUGINS_VAR, ";".join(plugins)))
    cmds.optionVar(stringValue=(ROOTS_VAR, ";".join(roots)))
    return plugins, roots


_PLUGIN_TABLES = {}


def plugin_anio(plugins):
    """{editor ID lower case: {"edid", "model", "plugin", "unload_event"}} from the ANIO records of the
    plugins and their masters (later files win, so the mod's own records override the game's)."""
    from . import plugin_reader as pr
    from . import weapon_builder as wb
    plugins = [p for p in plugins or [] if os.path.isfile(p)]
    if not plugins:
        return {}
    folders = list(wb.game_data_folders()) + [os.path.dirname(p) for p in plugins]
    order, _missing = pr.load_order_for(plugins, folders)
    key = tuple((os.path.normcase(p), os.path.getmtime(p)) for p in order)
    if key not in _PLUGIN_TABLES:
        lo = pr.LoadOrder(order, types=("ANIO",))
        table = {}
        for rec in lo.records("ANIO"):
            model = rec.get("MODL")
            unload = rec.get("BNAM")
            table[rec.edid.lower()] = {"edid": rec.edid, "model": pr.model_path(pr.zstr(model)) if model else "",
                                       "plugin": rec.plugin.name, "unload_event": pr.zstr(unload) if unload else ""}
        _PLUGIN_TABLES.clear()
        _PLUGIN_TABLES[key] = table
    return _PLUGIN_TABLES[key]


def resolve_anio(name, plugins=None, mod_roots=None):
    """{"edid", "model", "plugin", "source": "plugin" or "table"} for an ANIO editor ID, or None."""
    if plugins is None and mod_roots is None:
        plugins, mod_roots = prop_sources()
    key = (name or "").strip().lower()
    rec = plugin_anio(plugins).get(key)
    if rec and rec.get("model"):
        return dict(rec, source="plugin")
    rec = anio_table().get(key)
    if rec and rec.get("model"):
        return dict(rec, source="table")
    return None


def anio_model(edid, plugins=None, mod_roots=None):
    rec = resolve_anio(edid, plugins, mod_roots)
    return rec["model"] if rec else None


def _norm_name(s):
    s = os.path.splitext(os.path.basename(s or ""))[0].lower()
    s = re.sub(r"^(animobject|animobj|anio)", "", s)
    s = re.sub(r"(skinned|final|_1st|_1|\s)", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def candidates(name, mod_roots=None, limit=5):
    """[(score 0..1, NIF path)] under the prop mod folders and the user's mod folders (user setting
    mod_folders), closest names first. The game's own folders are not walked (too large)."""
    from . import user_paths
    if mod_roots is None:
        _p, mod_roots = prop_sources()
    folders = list(mod_roots or [])
    folders += [f for f in user_paths.location("mod_folders") if f not in folders]
    want = _norm_name(name)
    scored = {}
    for root in folders:
        for sub in ("meshes", ""):
            base = os.path.join(root, sub) if sub else root
            if not os.path.isdir(base):
                continue
            for dirpath, _dirs, files in os.walk(base):
                for f in files:
                    if f.lower().endswith(".nif"):
                        p = os.path.join(dirpath, f)
                        scored[os.path.normcase(p)] = (difflib.SequenceMatcher(None, want, _norm_name(f)).ratio(), p)
            break
    out = sorted(scored.values(), key=lambda x: -x[0])
    return [(round(s, 3), p) for s, p in out[:limit] if s > 0.3]


# --------------------------------------------------------------------------- clips

def props_from_annotations(annotations, plugins=None, mod_roots=None):
    """[{"anio", "model", "source", "event", "time", "candidates"}] for every AnimObjLoad / AnimObjDraw
    annotation, first time per ANIO."""
    if plugins is None and mod_roots is None:
        plugins, mod_roots = prop_sources()
    out, seen = [], set()
    for time, text in annotations:
        for ev in LOAD_EVENTS:
            if text.startswith(ev):
                anio = text[len(ev):].strip()
                if anio.lower() in seen:
                    continue
                seen.add(anio.lower())
                rec = resolve_anio(anio, plugins, mod_roots)
                out.append({"anio": anio, "model": rec["model"] if rec else None, "source": rec["source"] if rec else None,
                            "plugin": rec.get("plugin") if rec else None, "event": text, "time": float(time),
                            "candidates": [] if rec else candidates(anio, mod_roots)})
    return out


def props_from_clip(path, plugins=None, mod_roots=None):
    from . import hkx_backend
    clip = hkx_backend.read_clip(path)
    return props_from_annotations(clip.get("annotations") or [], plugins, mod_roots)


# --------------------------------------------------------------------------- bones

def skin_weight_by_bone(nif):
    """{bone name: summed weight} over every skinned shape of the file."""
    out = {}
    for shape in nif.shapes():
        if shape.skin_ref < 0 or not shape.weights:
            continue
        skin = nif.skin(shape)
        if not skin:
            continue
        names = skin[0]
        for w, ids in zip(shape.weights, shape.bone_indices):
            for k in range(4):
                if w[k] > 0 and ids[k] < len(names):
                    out[names[ids[k]]] = out.get(names[ids[k]], 0.0) + w[k]
    return out


def prop_bone(nif, bone=None, rig_bones=None, with_reason=False):
    """The bone a prop root goes on (see the module text). with_reason: (bone, reason)."""
    prn = (nif.string_extra.get("Prn") or "").split("|")[0]
    names = {b.lower(): b for b in (rig_bones or ANIMOBJECT_BONES)}
    if bone:
        r = (names.get(bone.lower(), bone), "the bone picked")
    elif prn and prn.lower() in names:
        r = (names[prn.lower()], "the NIF's parent node string (Prn)")
    else:
        weights = {k: v for k, v in skin_weight_by_bone(nif).items() if k.lower() in names}
        if weights:
            top = max(sorted(weights), key=lambda k: weights[k])
            r = (names[top.lower()], "the bone with most of the prop's skin weight (the NIF names no parent node)")
        else:
            r = ("AnimObjectR1", "the default (the NIF names no parent node and has no skin)")
    return r if with_reason else r[0]


def _skin_pieces(nif, shape):
    """{bone index: (bone block, positions, normals, uvs, triangles)} with vertices in that bone's space,
    each triangle on the bone that carries most of its vertices' weight (the rigid fallback)."""
    names, skin_to_bone, bones = nif.skin(shape)
    dom = []
    for vi in range(len(shape.positions)):
        w, ids = shape.weights[vi], shape.bone_indices[vi]
        k = max(range(4), key=lambda j: w[j])
        dom.append(ids[k] if ids[k] < len(bones) else 0)
    pieces = {}
    for tri in shape.triangles:
        votes = {}
        for v in tri:
            votes[dom[v]] = votes.get(dom[v], 0) + 1
        b = max(votes, key=votes.get)
        pieces.setdefault(b, []).append(tri)
    out = {}
    for b, tris in pieces.items():
        used = sorted({v for t in tris for v in t})
        remap = {v: i for i, v in enumerate(used)}
        stb = skin_to_bone[b]
        pos = [stb.apply(shape.positions[v]) for v in used]
        nrm = [stb.rotate(shape.normals[v]) for v in used] if shape.normals else []
        uvs = [shape.uvs[v] for v in used] if shape.uvs else []
        out[b] = (bones[b], pos, nrm, uvs, [tuple(remap[v] for v in t) for t in tris])
    return out


def linear_blend(nif, shape, bone_worlds):
    """Where the game puts each vertex: sum of weight * (bone world * skin-to-bone) * vertex.
    bone_worlds: {bone name: nif_reader.Transform}. For tests."""
    names, skin_to_bone, _bones = nif.skin(shape)
    mats = [bone_worlds[n] * stb if n in bone_worlds else None for n, stb in zip(names, skin_to_bone)]
    out = []
    for v, w, ids in zip(shape.positions, shape.weights, shape.bone_indices):
        acc, tot = [0.0, 0.0, 0.0], 0.0
        for k in range(4):
            if w[k] > 0 and ids[k] < len(mats) and mats[ids[k]] is not None:
                p = mats[ids[k]].apply(v)
                for a in range(3):
                    acc[a] += w[k] * p[a]
                tot += w[k]
        out.append([a / tot for a in acc] if tot > 0 else list(v))
    return out


# --------------------------------------------------------------------------- scene

def find_props(namespace=None):
    """[{group, namespace, model, bone, anio}] of the prop displays (namespace None: all rigs)."""
    cmds = wa._cmds()
    out = []
    for g in cmds.ls("fo4Prop_*", type="transform", long=True) or []:
        if not cmds.attributeQuery(PROP_ATTR, node=g, exists=True):
            continue
        ns = cmds.getAttr(g + ".fo4PropRig") or ""
        if namespace is not None and ns != (namespace or ""):
            continue
        out.append({"group": g, "namespace": ns, "model": cmds.getAttr(g + ".fo4PropModel"), "bone": cmds.getAttr(g + ".fo4PropBone"),
                    "anio": cmds.getAttr(g + ".fo4PropAnio") or ""})
    return out


def _bind_skin(cmds, om, grp, xf, joints, skin_to_bone, shape, bone_index_map):
    """skinCluster on the mesh xf with the given rig joints, the NIF's weights and bind pre-matrices."""
    import maya.api.OpenMayaAnim as oma
    sc = cmds.skinCluster(joints, xf, toSelectedBones=True, bindMethod=0, maximumInfluences=4, obeyMaxInfluences=False,
                          normalizeWeights=0, skinMethod=0, name=wa._unique(cmds, xf.split("|")[-1] + "_skin"))[0]
    for pose in cmds.listConnections(sc, type="dagPose") or []:
        if cmds.objExists(pose):
            cmds.delete(pose)
    # logical influence index of each joint
    index_of = {}
    for j in joints:
        for plug in cmds.listConnections(j + ".worldMatrix[0]", plugs=True, source=False, destination=True) or []:
            if plug.startswith(sc + ".matrix["):
                index_of[j] = int(plug.split("[")[1].rstrip("]"))
    for slot, j in enumerate(joints):
        cmds.setAttr("%s.bindPreMatrix[%d]" % (sc, index_of[j]), skin_to_bone[bone_index_map[slot]].to_rows4(), type="matrix")
    sel = om.MSelectionList()
    sel.add(sc)
    fn = oma.MFnSkinCluster(sel.getDependNode(0))
    sel2 = om.MSelectionList()
    sel2.add(xf)
    dag = sel2.getDagPath(0).extendToShape()
    comp = om.MFnSingleIndexedComponent()
    cobj = comp.create(om.MFn.kMeshVertComponent)
    comp.addElements(list(range(len(shape.positions))))
    infl = om.MIntArray([index_of[j] for j in joints])
    slot_of_bone = {b: s for s, b in enumerate(bone_index_map)}
    weights = om.MDoubleArray(len(shape.positions) * len(joints), 0.0)
    for v, (w, ids) in enumerate(zip(shape.weights, shape.bone_indices)):
        tot = sum(w[k] for k in range(4) if ids[k] in slot_of_bone and w[k] > 0) or 1.0
        for k in range(4):
            if w[k] > 0 and ids[k] in slot_of_bone:
                weights[v * len(joints) + slot_of_bone[ids[k]]] += w[k] / tot
    fn.setWeights(dag, cobj, infl, weights, False)
    wa._register(cmds, grp, sc)
    return sc


def attach_prop(model_or_anio, namespace="", bone=None, anio="", log=None, textured=None, plugins=None, mod_roots=None,
                skin="cluster"):
    """Show a prop NIF on a rig. model_or_anio: data path, absolute .nif path, or ANIO editor ID.
    plugins, mod_roots: where names, meshes, materials and textures are looked up first (None: the
    remembered prop sources). skin: "cluster" (skinCluster, default) or "split" (rigid pieces).
    textured: game textures (None: the saved choice, as in the Weapon browser). One undo step.
    Returns {"group", "bone", "bone_reason", "model", "pieces", "skinned_bones", "skin_clusters", "materials"}."""
    cmds = wa._cmds()
    import maya.api.OpenMaya as om
    log = log or (lambda m: None)
    if plugins is None and mod_roots is None:
        plugins, mod_roots = prop_sources()
    mod_roots = [r for r in (mod_roots or []) if r and os.path.isdir(r)]
    model = model_or_anio
    if not model.lower().endswith(".nif"):
        anio = anio or model_or_anio
        model = anio_model(model_or_anio, plugins, mod_roots)
        if not model:
            raise wa.AssemblyError("No ANIO record named %s in the added plugins or the game's table." % model_or_anio)
    from . import weapon_builder
    root_of_model = weapon_builder.mod_root_of(os.path.dirname(model)) if os.path.isabs(model) else None
    extra = list(mod_roots) + ([root_of_model] if root_of_model and root_of_model not in mod_roots else [])
    lib = wa.library(extra=extra)
    nif = lib.nif(model)
    rig = wa.rig_bones(namespace or "")
    rig_lower = {k.lower(): v for k, v in rig.items()}
    target, reason = prop_bone(nif, bone, list(rig.keys()), with_reason=True)
    joint = rig_lower.get(target.lower())
    if not joint:
        raise wa.AssemblyError("The rig has no bone %s for this prop." % target)
    stem = os.path.splitext(os.path.basename(model))[0]
    tag = "fo4p_%s_" % (namespace or "root")
    cmds.undoInfo(openChunk=True, chunkName="FO4 attach prop")
    try:
        grp = cmds.createNode("transform", name=wa._unique(cmds, "fo4Prop_%s_%s" % (namespace or "root", stem)), skipSelect=True)
        for attr, value in (("fo4PropRig", namespace or ""), ("fo4PropModel", model), ("fo4PropBone", target), ("fo4PropAnio", anio or "")):
            cmds.addAttr(grp, longName=attr, dataType="string")
            cmds.setAttr("%s.%s" % (grp, attr), value, type="string")
        cmds.addAttr(grp, longName=PROP_ATTR, attributeType="bool", defaultValue=True)
        cmds.addAttr(grp, longName="fo4WeaponUtility", attributeType="message", multi=True)
        sg = wa._material(cmds)
        sg_glass = wa._material(cmds, glass=True)
        shading = wa.shading_context({"mod_folders": extra}, textured, log)

        def rider(name, drive_joint):
            xf = cmds.createNode("transform", name=wa._unique(cmds, name), parent=grp, skipSelect=True)
            mm = wa._utility(cmds, grp, "multMatrix", name + "_mm")
            cmds.connectAttr(drive_joint + ".worldMatrix[0]", mm + ".matrixIn[0]")
            cmds.connectAttr(grp + ".worldInverseMatrix[0]", mm + ".matrixIn[1]")
            cmds.connectAttr(mm + ".matrixSum", xf + ".offsetParentMatrix")
            return cmds.ls(xf, long=True)[0]

        root = rider(tag + "root", joint)
        pieces, skinned, clusters = 0, set(), []
        anodes = wa._subtree(nif, nif.root(), None, model, "part")

        def make(anode, parent):
            xf = cmds.createNode("transform", name=wa._unique(cmds, tag + (anode.name or "node")), parent=parent, skipSelect=True)
            wa._set_local(cmds, xf, anode.local)
            if anode.block is not None and anode.block.flags & nr.APP_CULLED:
                cmds.setAttr(xf + ".visibility", 0)
            count = 0
            for n_, shape in anode.shapes:
                if shape.skin_ref >= 0 and shape.weights:
                    continue
                pos, nrm, uvs, tris, local = wa.mesh_data(n_, shape, anode)
                use_sg, settings = wa.shading_for(cmds, n_, shape, shading, sg, sg_glass)
                if wa.mesh_from_arrays(cmds, om, xf, tag + (shape.name or "shape"), pos, nrm, uvs, tris, local,
                                       use_sg, hidden=bool(shape.flags & nr.APP_CULLED), nif_name=shape.name, settings=settings):
                    count += 1
            for c in anode.children:
                count += make(c, xf)
            return count

        pieces += make(anodes, root)
        for shape in nif.shapes():
            if shape.skin_ref < 0 or not shape.weights:
                continue
            names, skin_to_bone, bones = nif.skin(shape)
            use_sg, settings = wa.shading_for(cmds, nif, shape, shading, sg, sg_glass)
            used = sorted({ids[k] for w, ids in zip(shape.weights, shape.bone_indices) for k in range(4) if w[k] > 0 and ids[k] < len(names)})
            rig_joints = [rig_lower.get((names[b] or "").lower()) for b in used]
            if skin == "cluster" and used and all(rig_joints):
                # The mesh stays in the file's skin space under the group at the origin; the skinCluster
                # moves each vertex by its bones as the game does.
                # No locked normals: Maya computes them on the deformed mesh, so a moving cap shades right.
                xf = wa.mesh_from_arrays(cmds, om, grp, tag + (shape.name or "skin"), shape.positions, [], shape.uvs,
                                         shape.triangles, nr.Transform(), use_sg, nif_name=shape.name, settings=settings)
                if xf:
                    xf = cmds.ls(xf, long=True)[0]
                    cmds.polySoftEdge(xf, angle=60, constructionHistory=False)
                    clusters.append(_bind_skin(cmds, om, grp, xf, rig_joints, skin_to_bone, shape, used))
                    pieces += 1
                    skinned |= {names[b] for b in used}
                continue
            for _b, (bone_block, pos, nrm, uvs, tris) in _skin_pieces(nif, shape).items():
                bj = rig_lower.get((bone_block.name or "").lower())
                if bj:
                    holder = rider(tag + (bone_block.name or "bone"), bj)
                    local = nr.Transform()
                else:
                    holder = root           # a bone the rig does not have: shown at the NIF's rest pose
                    local = nif.world(bone_block)
                if wa.mesh_from_arrays(cmds, om, holder, tag + (shape.name or "skin"), pos, nrm, uvs, tris, local, use_sg,
                                       nif_name=shape.name, settings=settings):
                    pieces += 1
                    skinned.add(bone_block.name)
        for a in ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz"):
            cmds.setAttr("%s.%s" % (grp, a), lock=True)
        cmds.setAttr(grp + ".overrideEnabled", 1)
        cmds.setAttr(grp + ".overrideDisplayType", 2)
        log("Prop %s on %s%s (%s): %d meshes%s." % (stem, (namespace + ":") if namespace else "", target, reason, pieces,
                                                    (", skinned to %s" % ", ".join(sorted(skinned))) if skinned else ""))
        mats = shading.report if shading else {"textured": False}
        if shading and mats["missing"]:
            log("Textures or materials not found (shown grey): %s" % ", ".join(mats["missing"][:6]))
        # Rig 1.4.0 hides the AnimObject control curves by default; a prop on one of those bones is what they move.
        shown = None
        if any(b.lower().startswith("animobject") for b in [target] + sorted(skinned)):
            try:
                from . import rig_utils
                shown = rig_utils.show_anim_object_controls(namespace or "")
            except Exception:
                shown = None
            if shown:
                log("AnimObject controls shown (%s = Shown), so the control that moves the prop can be seen." % shown.split("|")[-1])
        prop_control = None
        try:
            from . import weapon_control
            prop_control = weapon_control.add_prop_control(grp, namespace or "", target, log)
        except Exception as e:
            log("NOTE: the prop's control sphere was not added: %s" % e)
        return {"group": grp, "bone": target, "bone_reason": reason, "model": model, "pieces": pieces, "skinned_bones": sorted(skinned),
                "skin_clusters": clusters, "materials": mats, "anim_object_controls": shown, "control": prop_control}
    finally:
        cmds.select(clear=True)
        cmds.undoInfo(closeChunk=True)


def attach_from_clip(path, namespace="", log=None, plugins=None, mod_roots=None, timing=True, textured=None):
    """Attach every prop a clip loads by annotation, then key show and hide from the bookmarks
    (timing). Returns (attached reports, unresolved [{"anio", "candidates"}] or names)."""
    if plugins is None and mod_roots is None:
        plugins, mod_roots = prop_sources()
    done, missing = [], []
    for p in props_from_clip(path, plugins, mod_roots):
        if not p["model"]:
            missing.append(p["anio"])
            if log and p["candidates"]:
                log("No model for %s. Closest files: %s" % (p["anio"], ", ".join(os.path.basename(c[1]) for c in p["candidates"][:3])))
            continue
        if any(x["anio"].lower() == p["anio"].lower() for x in find_props(namespace or "")):
            continue
        done.append(attach_prop(p["model"], namespace=namespace, anio=p["anio"], log=log, plugins=plugins, mod_roots=mod_roots,
                                textured=textured))
    if timing and (done or find_props(namespace or "")):
        refresh_visibility(namespace, log=log)
    return done, missing


# --------------------------------------------------------------------------- show and hide

def visibility_events(bookmarks=None):
    """[(frame, kind, name)] from the timeline bookmarks: kind "show" (AnimObjLoad, AnimObjDraw),
    "hide" (AnimObjUnequip, name "" for all), "cull" or "uncull" (CullWeapons, UncullWeapons), "cullbone" or
    "uncullbone" (CullBone.<bone>, UncullBone.<bone>, name the bone)."""
    if bookmarks is None:
        from . import annotations
        bookmarks = annotations.read_bookmarks()
    out = []
    for b in bookmarks:
        text = (b["text"] or "").strip()
        head, _, rest = text.partition(".")
        name = rest.split(".")[0].strip()
        h = head.lower()
        if h in ("animobjload", "animobjdraw") and name:
            out.append((b["frame"], "show", name))
        elif h == "animobjunequip":
            out.append((b["frame"], "hide", name))
        elif h == "cullweapons":
            out.append((b["frame"], "cull", ""))
        elif h == "uncullweapons":
            out.append((b["frame"], "uncull", ""))
        elif h in ("cullbone", "uncullbone") and name:
            out.append((b["frame"], h, name))
    return sorted(out, key=lambda e: e[0])


def _key_steps(cmds, plug, steps):
    """Replace the keys on a visibility plug by stepped keys (frame, value); none: visible, no keys."""
    node, attr = plug.rsplit(".", 1)
    cmds.cutKey(node, attribute=attr, clear=True)
    if not steps:
        cmds.setAttr(plug, 1)
        return 0
    for f, v in steps:
        cmds.setKeyframe(node, attribute=attr, time=f, value=v, inTangentType="step", outTangentType="step")
    cmds.keyTangent(node, attribute=attr, outTangentType="step")
    return len(steps)


BONE_CULL_ATTR = "lodVisibility"     # keyed for CullBone: free on every node, also where the weapon bench drives visibility


def bone_cull_steps(events, bone, parents_of):
    """Stepped (frame, value) keys for what rides `bone`: hidden from a CullBone of the bone or of a bone above it
    until the UncullBone of that same bone, as the game hides a culled bone with everything below it. [] when no
    event concerns the bone. parents_of(bone lower case) gives the bones above it, lower case."""
    chain = [bone.lower()] + list(parents_of(bone.lower()))
    mine = [(f, k, n.lower()) for f, k, n in events if k in ("cullbone", "uncullbone") and n.lower() in chain]
    if not mine:
        return []
    culled = set()
    steps = [(min(f for f, _k, _n in mine) - 1, 1)]          # shown before the first event
    for f, k, n in sorted(mine, key=lambda e: e[0]):
        if k == "cullbone":
            culled.add(n)
        else:
            culled.discard(n)
        value = 0 if culled else 1
        if steps and steps[-1][0] == f:
            steps[-1] = (f, value)
        else:
            steps.append((f, value))
    return steps


def _bone_parents():
    """{bone lower case: [bones above it, nearest first, lower case]} of the third person skeleton."""
    from . import skeleton_data
    skel = skeleton_data.get("3rd")
    out = {}
    for i, name in enumerate(skel.bones):
        chain, p = [], skel.parents[i]
        while p >= 0:
            chain.append(skel.bones[p].lower())
            p = skel.parents[p]
        out[name.lower()] = chain
    return out


def refresh_visibility(namespace="", always=None, bookmarks=None, log=None):
    """Key the rig's props (and its weapon mesh) to show and hide as the bookmarks say. always=True
    (or the remembered choice) removes the keys and keeps everything visible. Returns
    {group: [(frame, value)]}."""
    cmds = wa._cmds()
    log = log or (lambda m: None)
    if always is None:
        always = bool(int(_option(ALWAYS_VAR) or 0))
    events = [] if always else visibility_events(bookmarks)
    out = {}
    for p in find_props(namespace or ""):
        name = p["anio"].lower()
        steps = []
        mine = [(f, k) for f, k, n in events if (k == "show" and n.lower() == name) or (k == "hide" and (not n or n.lower() == name))]
        if mine:
            first = min(f for f, _k in mine)
            if mine[0][1] == "show":
                steps.append((first - 1, 0))           # not there before the clip loads it
            for f, k in mine:
                steps.append((f, 1 if k == "show" else 0))
        _key_steps(cmds, p["group"] + ".visibility", steps)
        out[p["group"]] = steps
    grp = wa.find_group(namespace or "")
    if grp:
        steps = [(f, 0 if k == "cull" else 1) for f, k, _n in events if k in ("cull", "uncull")]
        if steps and steps[0][1] == 0:
            steps.insert(0, (steps[0][0] - 1, 1))            # shown before the first CullWeapons
        _key_steps(cmds, grp + ".visibility", steps)
        out[grp] = steps
    # CullBone and UncullBone: the weapon nodes and props that ride the bone or a bone below it.
    parents = _bone_parents()
    above = lambda b: parents.get(b, [])
    bone_nodes = 0
    if grp:
        for node in cmds.listRelatives(grp, allDescendents=True, type="transform", fullPath=True) or []:
            if not cmds.attributeQuery("fo4WeaponBone", node=node, exists=True):
                continue
            bone = cmds.getAttr(node + ".fo4WeaponBone") or ""
            steps = bone_cull_steps(events, bone, above)
            if steps or cmds.listConnections("%s.%s" % (node, BONE_CULL_ATTR), source=True, destination=False, type="animCurve"):
                _key_steps(cmds, "%s.%s" % (node, BONE_CULL_ATTR), steps)
            if steps:
                out[node] = steps
                bone_nodes += 1
    for p in find_props(namespace or ""):
        steps = bone_cull_steps(events, p["bone"] or "", above)
        plug = "%s.%s" % (p["group"], BONE_CULL_ATTR)
        if steps or cmds.listConnections(plug, source=True, destination=False, type="animCurve"):
            _key_steps(cmds, plug, steps)
        if steps:
            out[p["group"] + " (bone)"] = steps
            bone_nodes += 1
    if bone_nodes:
        log("CullBone and UncullBone keyed on %d weapon nodes and props." % bone_nodes)
    log("Show and hide keyed on %d props%s." % (len(find_props(namespace or "")), " and the weapon" if grp and out.get(grp) else "")
        if not always else "Props and weapon always visible (keys removed).")
    return out


def remove_props(namespace=None, group=None):
    """Remove one prop display (group) or every prop of a rig (namespace; None: all). One undo step."""
    cmds = wa._cmds()
    groups = [group] if group else [p["group"] for p in find_props(namespace)]
    cmds.undoInfo(openChunk=True, chunkName="FO4 remove props")
    try:
        for g in groups:
            wa.remove(g)
        return len(groups)
    finally:
        cmds.undoInfo(closeChunk=True)
