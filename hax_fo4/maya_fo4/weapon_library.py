"""The user weapon library: weapons made with the Weapon builder, kept outside the installed package.

    from maya_fo4 import weapon_library as wl
    wl.entries()                       # [entry], same format as the built-in catalogue
    wl.get("user:ak74m")
    wl.save(entry, thumbnail="<picture folder>/ak74m.png")   # add or update
    wl.duplicate("user:ak74m", "AK74M copy")
    wl.remove("user:ak74m")
    wl.export_entry("user:ak74m", "<share folder>/ak74m.f4weapon")
    wl.import_file("<share folder>/ak74m.f4weapon", mods_root="<your mods folder>")

Folder: user_paths.weapon_library_folder() (toolkit data folder\\weapon_library). Each weapon is
<slug>.json with its picture in thumbnails\\<slug>.png. An entry has every field the built-in
catalogue has (id, name, category, receiver, receiver_1st, sockets, default_parts, bone_nodes,
presets, status, thumbnail) and also: user (True), source_folder (the NIF folder that was
scanned), mod_folders (folders searched first for meshes, materials and textures), plugins
(plugin files read, may be empty), review (the builder's decisions: roles, excluded files,
receiver, per socket choices, pose source), created and modified dates.

An exported .f4weapon file is a zip with entry.json and thumbnail.png. Mod folders are kept as
absolute paths; on import, mods_root replaces their parent folder when they do not exist.
"""
import datetime
import json
import os
import re
import shutil
import zipfile

from . import user_paths

PREFIX = "user:"
FORMAT = 1


def folder():
    return user_paths.weapon_library_folder()


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "_", (name or "weapon").lower()).strip("_")
    return s[:48] or "weapon"


def _path(entry_id):
    return os.path.join(folder(), "%s.json" % entry_id[len(PREFIX):] if entry_id.startswith(PREFIX) else entry_id)


def entries():
    out = []
    f = folder()
    for name in sorted(os.listdir(f)):
        if not name.lower().endswith(".json"):
            continue
        try:
            with open(os.path.join(f, name), "r", encoding="utf-8") as fh:
                e = json.load(fh)
            if e.get("id", "").startswith(PREFIX):
                out.append(e)
        except Exception:
            continue
    return out


def get(entry_id):
    if not entry_id or not entry_id.startswith(PREFIX):
        return None
    p = _path(entry_id)
    if not os.path.isfile(p):
        return None
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


def unique_id(name, taken=None):
    taken = set(taken if taken is not None else (e["id"] for e in entries()))
    base = PREFIX + slug(name)
    cand, i = base, 2
    while cand in taken:
        cand = "%s_%d" % (base, i)
        i += 1
    return cand


def save(entry, thumbnail=None):
    """Add or update an entry. A missing id is made from the name. thumbnail: a PNG to copy in.
    Returns the saved entry."""
    e = dict(entry)
    if not e.get("id", "").startswith(PREFIX):
        e["id"] = unique_id(e.get("name"))
    now = datetime.datetime.now().isoformat(timespec="seconds")
    old = get(e["id"])
    e["created"] = (old or {}).get("created") or e.get("created") or now
    e["modified"] = now
    e["user"] = True
    e["format"] = FORMAT
    s = e["id"][len(PREFIX):]
    if thumbnail and os.path.isfile(thumbnail):
        os.makedirs(os.path.join(folder(), "thumbnails"), exist_ok=True)
        dest = os.path.join(folder(), "thumbnails", s + ".png")
        if os.path.normcase(os.path.abspath(thumbnail)) != os.path.normcase(os.path.abspath(dest)):
            shutil.copyfile(thumbnail, dest)
        e["thumbnail"] = "thumbnails/%s.png" % s
    tmp = _path(e["id"]) + ".part"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(e, fh, indent=1)
    os.replace(tmp, _path(e["id"]))
    return e


def remove(entry_id):
    """Delete an entry and its picture. Returns True when it existed."""
    p = _path(entry_id)
    if not os.path.isfile(p):
        return False
    e = get(entry_id) or {}
    os.remove(p)
    thumb = e.get("thumbnail")
    if thumb and not os.path.isabs(thumb):
        t = os.path.join(folder(), thumb)
        if os.path.isfile(t):
            os.remove(t)
    return True


def duplicate(entry_id, name=None):
    e = get(entry_id)
    if e is None:
        raise KeyError(entry_id)
    copy = dict(e)
    copy["name"] = name or (e["name"] + " copy")
    copy["id"] = unique_id(copy["name"])
    copy.pop("created", None)
    thumb = os.path.join(folder(), e["thumbnail"]) if e.get("thumbnail") and not os.path.isabs(e["thumbnail"]) else None
    return save(copy, thumb)


def export_entry(entry_id, path):
    """Write one weapon as a single .f4weapon file (zip: entry.json, thumbnail.png)."""
    e = get(entry_id)
    if e is None:
        raise KeyError(entry_id)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("entry.json", json.dumps(e, indent=1))
        thumb = e.get("thumbnail")
        if thumb and not os.path.isabs(thumb) and os.path.isfile(os.path.join(folder(), thumb)):
            z.write(os.path.join(folder(), thumb), "thumbnail.png")
    return path


def import_file(path, mods_root=None, replace=False):
    """Add a weapon from a .f4weapon file. Mod folders that do not exist here are looked up by
    their folder name under mods_root. replace=False gives the weapon a new id when one with its
    id exists. Returns the saved entry with "missing_folders" listing folders still not found."""
    with zipfile.ZipFile(path, "r") as z:
        e = json.loads(z.read("entry.json").decode("utf-8"))
        thumb_data = z.read("thumbnail.png") if "thumbnail.png" in z.namelist() else None
    fixed, missing = [], []
    for f in e.get("mod_folders") or []:
        if os.path.isdir(f):
            fixed.append(f)
            continue
        cand = os.path.join(mods_root, os.path.basename(os.path.normpath(f))) if mods_root else None
        if cand and os.path.isdir(cand):
            fixed.append(cand)
        else:
            fixed.append(f)
            missing.append(f)
    old_folders = e.get("mod_folders") or []
    e["mod_folders"] = fixed
    for i, f in enumerate(old_folders):
        if fixed[i] != f and e.get("source_folder", "").lower().startswith(f.lower()):
            e["source_folder"] = fixed[i] + e["source_folder"][len(f):]
    if not replace and get(e.get("id", "")):
        e["id"] = unique_id(e.get("name"))
    tmp_thumb = None
    if thumb_data:
        tmp_thumb = os.path.join(folder(), "_import_thumb.png")
        with open(tmp_thumb, "wb") as fh:
            fh.write(thumb_data)
    e.pop("thumbnail", None)
    saved = save(e, tmp_thumb)
    if tmp_thumb and os.path.isfile(tmp_thumb):
        os.remove(tmp_thumb)
    saved["missing_folders"] = missing
    return saved
